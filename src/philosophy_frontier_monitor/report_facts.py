"""Shared facts for Markdown, CLI output and private run audits."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from .config import ChineseQueryPlan
from .identity import IdentityComparison
from .models import (
    DateValue,
    FreshnessStatus,
    MatchDecision,
    MatchRecord,
    WorkRecord,
    WorkTypeEvidence,
)
from .publisher_search import PublisherSearchResult
from .sources.cnki_space import CnkiScan


@dataclass(frozen=True, slots=True)
class SourceCoverage:
    source: str
    status: str
    checked_at: datetime
    detail: str
    detail_en: str | None = None


@dataclass(frozen=True, slots=True)
class HumanReviewItem:
    title: str
    author_text: str | None
    stable_url: str | None
    reason_code: str
    work_type_evidence: tuple[WorkTypeEvidence, ...] = ()
    evidence_fingerprint: str | None = None
    publication_date: DateValue | None = None
    identity_comparisons: tuple[IdentityComparison, ...] = ()
    identity_fingerprints: tuple[str, ...] = ()


def _date_value_timestamp(value: date | datetime | str | None) -> float | None:
    if isinstance(value, datetime):
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return aware.astimezone(UTC).timestamp()
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=UTC).timestamp()
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        aware = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        return aware.astimezone(UTC).timestamp()
    return None


def _report_sort_timestamp(work: WorkRecord, *, publication_first: bool) -> float:
    evidence = work.publication_date if publication_first else work.availability_date
    if evidence is not None:
        timestamp = _date_value_timestamp(evidence.value)
        if timestamp is not None:
            return timestamp
    return work.observed_at.astimezone(UTC).timestamp()


def _sorted_match_group(
    pairs: list[tuple[MatchRecord, WorkRecord]],
    *,
    publication_first: bool,
) -> list[tuple[MatchRecord, WorkRecord]]:
    return sorted(
        pairs,
        key=lambda pair: (
            -_report_sort_timestamp(pair[1], publication_first=publication_first),
            pair[1].title.casefold(),
            pair[1].work_id,
        ),
    )


def _group_notifying_matches(
    notifying: tuple[MatchRecord, ...],
    works: dict[str, WorkRecord],
) -> tuple[
    list[tuple[MatchRecord, WorkRecord]],
    list[tuple[MatchRecord, WorkRecord]],
    list[tuple[MatchRecord, WorkRecord]],
]:
    published: list[tuple[MatchRecord, WorkRecord]] = []
    arrived: list[tuple[MatchRecord, WorkRecord]] = []
    changed: list[tuple[MatchRecord, WorkRecord]] = []
    for match in notifying:
        work = works.get(match.work_id)
        if work is None:
            raise ValueError(f"missing WorkRecord for match {match.match_id}")
        pair = (match, work)
        if work.freshness_status is FreshnessStatus.CONFIRMED_NEW:
            published.append(pair)
        elif work.freshness_event == "recently_changed_in_philarchive_oai":
            changed.append(pair)
        else:
            arrived.append(pair)
    return (
        _sorted_match_group(published, publication_first=True),
        _sorted_match_group(arrived, publication_first=False),
        _sorted_match_group(changed, publication_first=False),
    )


@dataclass(frozen=True, slots=True)
class ReportFacts:
    selected_names: tuple[str, ...]
    notifying: tuple[MatchRecord, ...]
    published: tuple[tuple[MatchRecord, WorkRecord], ...]
    arrived: tuple[tuple[MatchRecord, WorkRecord], ...]
    changed: tuple[tuple[MatchRecord, WorkRecord], ...]
    coverage_ok: bool

    @classmethod
    def build(cls, profile, matches, works, coverage, publisher) -> ReportFacts:
        notifying = tuple(item for item in matches if item.decision is MatchDecision.NOTIFY)
        published, arrived, changed = _group_notifying_matches(notifying, works)
        complete = (
            any(item.status == "success" for item in coverage)
            and all(item.status in {"success", "local_only"} for item in coverage)
            and (
                publisher is None
                or (publisher.status == "local_only" and not publisher.incomplete_issues)
            )
        )
        return cls(
            tuple(item.category_name for item in profile.selected_categories),
            notifying,
            tuple(published),
            tuple(arrived),
            tuple(changed),
            complete,
        )


def publisher_stats(result: PublisherSearchResult | None) -> dict[str, int]:
    """Separate an unavailable catalogue from a completed query with zero hits."""
    status = result.status if result else "not_requested"
    return {
        "publisher_article_leads": len(result.papers) if result else 0,
        "publisher_not_requested": int(status == "not_requested"),
        "publisher_not_collected": int(status == "not_collected"),
        "publisher_read_failed": int(status == "failed"),
        "publisher_local_only": int(status == "local_only"),
        **{
            "publisher_" + key: getattr(result, key) if result else 0
            for key in (
                "searched_issues",
                "searched_articles",
                "with_article_text",
                "incomplete_issues",
                "missing_or_conflicting_dates",
                "outside_window",
                "already_reported",
            )
        },
    }


def journal_stats(
    publisher: PublisherSearchResult | None,
    plan: ChineseQueryPlan,
    scan: CnkiScan | None,
    enabled: bool,
) -> dict[str, int]:
    return {
        **publisher_stats(publisher),
        "cnki_disabled": int(not enabled),
        "cnki_no_terms": int(enabled and not plan.terms),
        "cnki_selected_feeds": plan.selected_feeds,
        "cnki_planned_feeds": plan.planned_feeds,
        "cnki_terms_outside_budget": plan.terms_outside_budget,
        "cnki_requested_pages": scan.requested_pages if scan else 0,
        "cnki_result_pages": scan.result_pages if scan else 0,
        "cnki_incomplete_queries": len(scan.incomplete_queries) if scan else 0,
        "cnki_failures": len(scan.failures) if scan else 0,
        "cnki_source_failed": int(enabled and (scan is None or scan.status == "failed")),
    }


def coverage_gaps(stats: dict[str, int]) -> dict[str, int]:
    """Expose only recorded gaps. An absent field in an older run is not a zero."""
    return {
        key: stats[key]
        for key in (
            "publisher_not_collected",
            "publisher_read_failed",
            "publisher_incomplete_issues",
            "publisher_missing_or_conflicting_dates",
            "cnki_no_terms",
            "cnki_terms_outside_budget",
            "cnki_incomplete_queries",
            "cnki_failures",
            "cnki_source_failed",
            "cnki_issue_month_unknown",
            "cnki_date_month_unknown",
            "cnki_date_conflicts",
        )
        if stats.get(key)
    }
