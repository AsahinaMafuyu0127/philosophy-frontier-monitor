"""Load confirmed feeds and normalize snapshots for all retrieval modes."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import unquote, urlparse, urlunparse

import httpx

from .config import (
    FeedConfig,
    WatchlistConfig,
)
from .http_retry import BoundedRequestError
from .models import (
    InferenceRelation,
    InterestProfile,
    MappingSource,
    ProposalStatus,
    ProposedCategory,
    SelectedCategory,
    TaxonomySnapshot,
)
from .normalize import normalize_doi, normalize_title
from .sources.philpapers_rss import (
    DEFAULT_USER_AGENT as PHILPAPERS_USER_AGENT,
)
from .sources.philpapers_rss import (
    FeedEntry,
    direct_feed_request,
    discover_feed_request,
    fetch_feed,
    parse_feed,
)
from .taxonomy import expand_selected_categories, load_taxonomy, require_production_taxonomy
from .work_type_reviews import (
    ReviewedWorkType,
)

SOURCE_NAME = "philpapers-rss"


RECORD_PATH = re.compile(r"/rec/(?!\.{1,2}/?$)[A-Za-z0-9._~-]+/?")


FEED_YEAR_HINT = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")


FEED_DOI_HINT = re.compile(r"https?://(?:dx\.)?doi\.org/[^\s\"'<>?&]+", re.IGNORECASE)


FEED_WORK_TYPE_HINTS = (
    ("author-accepted-manuscript", re.compile(r"\bauthor(?:'s)? accepted manuscript\b", re.I)),
    ("working-paper", re.compile(r"\bworking[ -]paper\b", re.I)),
    ("submitted-manuscript", re.compile(r"\b(?:submitted|unpublished) manuscript\b", re.I)),
    ("preprint", re.compile(r"\bpre[ -]?print\b", re.I)),
    ("manuscript", re.compile(r"\bmanuscript\b", re.I)),
    ("forthcoming-article", re.compile(r"\b(?:forthcoming|to appear)\b", re.I)),
)


class PipelineError(RuntimeError):
    """Raised when a run cannot safely claim complete coverage."""


@dataclass(frozen=True, slots=True)
class FeedSnapshot:
    feed_key: str
    category_id: str
    category_url: str
    checked_at: datetime
    content_hash: str
    entries: tuple[FeedEntry, ...]


@dataclass(frozen=True, slots=True)
class MergedCandidate:
    source: str
    source_id: str
    display_title: str
    stable_url: str
    category_ids: frozenset[str]
    observed_at: datetime
    raw_hash: str
    feed_dates: tuple[datetime, ...] = ()
    feed_year_hints: tuple[int, ...] = ()
    doi_hints: tuple[str, ...] = ()
    work_type_hints: tuple[str, ...] = ()
    oai_datestamps: tuple[datetime, ...] = ()
    oai_year_hints: tuple[int, ...] = ()
    oai_record_ids: tuple[str, ...] = ()
    oai_work_type_hints: tuple[str, ...] = ()
    type_review: ReviewedWorkType | None = None


FeedLoader = Callable[[FeedConfig, datetime], FeedSnapshot]


ProgressReporter = Callable[[str, int, int], None]


def load_runtime(
    config: WatchlistConfig,
    *,
    now: datetime,
    allow_development_fixture: bool,
) -> tuple[TaxonomySnapshot, InterestProfile]:
    snapshot = load_taxonomy(config.taxonomy_path)
    if (snapshot.fixture or not snapshot.complete) and not (
        allow_development_fixture and config.allow_fixture_for_dry_run
    ):
        require_production_taxonomy(snapshot)

    selected: list[SelectedCategory] = []
    expansion_flags: dict[str, bool] = {}
    for configured in config.confirmed_categories:
        category = snapshot.categories.get(configured.category_id)
        if category is None or not category.active:
            raise PipelineError(
                f"configured category is missing or inactive: {configured.category_id}"
            )
        if category.category_name != configured.category_name:
            raise PipelineError(
                "configured category name does not match taxonomy: "
                f"{configured.category_id} is {category.category_name!r}, "
                f"not {configured.category_name!r}"
            )
        expansion_flags[configured.category_id] = configured.include_descendants
        selected.append(
            SelectedCategory(
                category_id=configured.category_id,
                category_name=configured.category_name,
                mapping_source=MappingSource.USER_SELECTED,
                evidence="用户已确认的 watchlist 分类",
                original_fragment=configured.category_name,
                include_descendants=configured.include_descendants,
            )
        )

    for category_id in config.excluded_category_ids:
        category = snapshot.categories.get(category_id)
        if category is None or not category.active:
            raise PipelineError(f"excluded category is missing or inactive: {category_id}")

    proposed: list[ProposedCategory] = []
    for configured in config.proposed_categories:
        category = snapshot.categories.get(configured.category_id)
        if category is None or not category.active:
            raise PipelineError(
                f"proposed category is missing or inactive: {configured.category_id}"
            )
        if category.category_name != configured.category_name:
            raise PipelineError(
                "proposed category name does not match taxonomy: "
                f"{configured.category_id} is {category.category_name!r}, "
                f"not {configured.category_name!r}"
            )
        proposed.append(
            ProposedCategory(
                category_id=configured.category_id,
                category_name=configured.category_name,
                relation=InferenceRelation(configured.relation),
                rationale=configured.rationale,
                evidence_sources=configured.evidence_sources,
                breadth_note=configured.breadth_note,
                status=ProposalStatus(configured.status),
            )
        )

    expanded_ids = expand_selected_categories(snapshot, expansion_flags)
    configured_feed_ids = {feed.category_id for feed in config.feeds}
    missing_feeds = expanded_ids.difference(configured_feed_ids)
    extra_feeds = configured_feed_ids.difference(expanded_ids)
    if missing_feeds or extra_feeds:
        raise PipelineError(
            "feed categories must exactly cover the expanded interest set; "
            f"missing={sorted(missing_feeds)}, extra={sorted(extra_feeds)}"
        )

    for feed in config.feeds:
        category = snapshot.categories[feed.category_id]
        if category.category_name != feed.category_name:
            raise PipelineError(
                f"feed category name mismatch for {feed.category_id}: "
                f"{feed.category_name!r} != {category.category_name!r}"
            )

    profile = InterestProfile(
        profile_id=config.profile_id,
        version=config.profile_version,
        created_at=now,
        effective_from=config.profile_effective_from or now,
        original_text=config.original_text,
        taxonomy_snapshot_id=snapshot.snapshot_id,
        selected_categories=tuple(selected),
        expanded_category_ids=expanded_ids,
        excluded_category_ids=config.excluded_category_ids,
        proposed_categories=tuple(proposed),
        inference_mode=config.inference_mode,
    )
    return snapshot, profile


def load_philpapers_feed(
    feed: FeedConfig,
    checked_at: datetime,
    *,
    client: httpx.Client | None = None,
) -> FeedSnapshot:
    request = (
        direct_feed_request(feed.url, feed.category_id, feed.official_rss_url)
        if feed.official_rss_url is not None
        else discover_feed_request(feed.url, client=client)
    )
    if request.category_id != feed.category_id:
        raise PipelineError(
            f"PhilPapers page {feed.url} resolved to cId={request.category_id}, "
            f"expected {feed.category_id}"
        )
    xml_text = fetch_feed(request, client=client)
    return FeedSnapshot(
        feed_key=feed.feed_key,
        category_id=feed.category_id,
        category_url=feed.url,
        checked_at=checked_at,
        content_hash="sha256:" + hashlib.sha256(xml_text.encode("utf-8")).hexdigest(),
        entries=parse_feed(xml_text),
    )


def _canonical_record_url(value: str) -> str:
    parsed = urlparse(value.strip())
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"philpapers.org", "www.philpapers.org"}
        or RECORD_PATH.fullmatch(parsed.path) is None
    ):
        raise PipelineError("feed entry does not contain an allowed PhilPapers /rec/ URL")
    path = parsed.path.rstrip("/")
    return urlunparse(("https", "philpapers.org", path, "", "", ""))


def candidate_hash(
    source_id: str,
    display_title: str,
    category_ids: frozenset[str],
) -> str:
    value = "\x1f".join((source_id, display_title, *sorted(category_ids)))
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _parse_feed_date(value: str | None) -> datetime | None:
    """Parse a feed timestamp only for bounded candidate selection.

    This timestamp is never accepted as proof of publication newness.  A
    selected candidate must still be resolved against Crossref/OpenAlex.
    """

    if value is None or not value.strip():
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _parse_feed_year_hint(description: str | None) -> int | None:
    """Extract one bibliography year without retaining or exposing description text."""

    if description is None:
        return None
    match = FEED_YEAR_HINT.search(description[:512])
    return int(match.group()) if match is not None else None


def _parse_feed_doi_hint(description: str | None) -> str | None:
    """Extract a validated DOI URL without retaining remote description text."""

    if description is None:
        return None
    decoded = unquote(unescape(description[:4096]))
    match = FEED_DOI_HINT.search(decoded)
    if match is None:
        return None
    return normalize_doi(match.group())


def _parse_feed_work_type_hint(description: str | None) -> str | None:
    """Extract only an explicit early-work status from the bibliography prefix."""

    if description is None:
        return None
    prefix = unescape(description[:512])
    for work_type, pattern in FEED_WORK_TYPE_HINTS:
        if pattern.search(prefix):
            return work_type
    return None


def merge_feed_snapshots(snapshots: tuple[FeedSnapshot, ...]) -> tuple[MergedCandidate, ...]:
    """Merge the same PhilPapers record across category feeds."""

    merged: dict[str, MergedCandidate] = {}
    for snapshot in snapshots:
        for entry in snapshot.entries:
            source_id = _canonical_record_url(entry.link)
            current = merged.get(source_id)
            if current is None:
                feed_date = _parse_feed_date(entry.published_text)
                year_hint = _parse_feed_year_hint(entry.description)
                doi_hint = _parse_feed_doi_hint(entry.description)
                work_type_hint = _parse_feed_work_type_hint(entry.description)
                merged[source_id] = MergedCandidate(
                    source=SOURCE_NAME,
                    source_id=source_id,
                    display_title=entry.title,
                    stable_url=source_id,
                    category_ids=frozenset({snapshot.category_id}),
                    observed_at=snapshot.checked_at,
                    raw_hash="",
                    feed_dates=(feed_date,) if feed_date is not None else (),
                    feed_year_hints=(year_hint,) if year_hint is not None else (),
                    doi_hints=(doi_hint,) if doi_hint is not None else (),
                    work_type_hints=(work_type_hint,) if work_type_hint is not None else (),
                )
                continue
            if normalize_title(current.display_title) != normalize_title(entry.title):
                raise PipelineError(f"conflicting titles for PhilPapers record {source_id}")
            feed_date = _parse_feed_date(entry.published_text)
            year_hint = _parse_feed_year_hint(entry.description)
            doi_hint = _parse_feed_doi_hint(entry.description)
            work_type_hint = _parse_feed_work_type_hint(entry.description)
            merged[source_id] = replace(
                current,
                category_ids=current.category_ids.union({snapshot.category_id}),
                observed_at=max(current.observed_at, snapshot.checked_at),
                feed_dates=tuple(
                    sorted(
                        set(current.feed_dates).union(
                            {feed_date} if feed_date is not None else set()
                        )
                    )
                ),
                feed_year_hints=tuple(
                    sorted(
                        set(current.feed_year_hints).union(
                            {year_hint} if year_hint is not None else set()
                        )
                    )
                ),
                doi_hints=tuple(
                    sorted(
                        set(current.doi_hints).union({doi_hint} if doi_hint is not None else set())
                    )
                ),
                work_type_hints=tuple(
                    sorted(
                        set(current.work_type_hints).union(
                            {work_type_hint} if work_type_hint is not None else set()
                        )
                    )
                ),
            )

    completed = []
    for candidate in merged.values():
        completed.append(
            replace(
                candidate,
                raw_hash=candidate_hash(
                    candidate.source_id,
                    candidate.display_title,
                    candidate.category_ids,
                ),
            )
        )
    return tuple(sorted(completed, key=lambda item: item.source_id))


def bibliographic_error_opens_circuit(error: Exception) -> bool:
    """Keep candidate-specific permanent HTTP failures from disabling a source."""

    cause = error.__cause__
    return not (isinstance(cause, BoundedRequestError) and cause.failure_kind == "permanent_http")


def load_all_feeds(
    config: WatchlistConfig,
    *,
    checked_at: datetime,
    loader: FeedLoader,
    feeds: tuple[FeedConfig, ...] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> tuple[FeedSnapshot, ...]:
    selected_feeds = config.feeds if feeds is None else feeds
    loaded_snapshots: list[FeedSnapshot] = []
    total = len(selected_feeds)

    def load_selected(active_loader: FeedLoader) -> None:
        for index, feed in enumerate(selected_feeds, start=1):
            loaded_snapshots.append(active_loader(feed, checked_at))
            if progress is not None:
                progress(index, total)

    if loader is load_philpapers_feed:
        # Reuse one connection pool for page discovery, feed generation, and
        # all configured categories. This changes transport cost, not evidence.
        with httpx.Client(
            headers={"User-Agent": PHILPAPERS_USER_AGENT},
            follow_redirects=True,
            timeout=30,
        ) as client:
            load_selected(
                lambda feed, observed_at: load_philpapers_feed(
                    feed,
                    observed_at,
                    client=client,
                )
            )
    else:
        load_selected(loader)
    snapshots = tuple(loaded_snapshots)
    expected_keys = {feed.feed_key for feed in selected_feeds}
    actual_keys = {snapshot.feed_key for snapshot in snapshots}
    if actual_keys != expected_keys:
        raise PipelineError("feed loader did not return exactly the configured feeds")
    snapshots_by_key = {snapshot.feed_key: snapshot for snapshot in snapshots}
    for feed in selected_feeds:
        loaded = snapshots_by_key[feed.feed_key]
        if (
            loaded.category_id != feed.category_id
            or loaded.category_url != feed.url
            or loaded.checked_at.tzinfo is None
        ):
            raise PipelineError(f"feed loader returned inconsistent metadata for {feed.feed_key}")
    return snapshots
