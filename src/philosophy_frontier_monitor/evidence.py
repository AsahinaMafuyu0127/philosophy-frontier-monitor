"""Common evidence extracted from feed records and bibliographic metadata."""

from __future__ import annotations

import re

from .feed_runtime import MergedCandidate
from .identity import IdentityDecision, IdentityMatchLevel, compare_bibliographic_identity
from .sources.crossref import CrossrefWork
from .sources.openalex import OpenAlexWork
from .sources.philpapers_rss import split_display_bibliography
from .work_types import WorkTypeSignal

EXPLICIT_UNSUPPORTED_TITLE_HINTS = (
    (
        "book-review",
        re.compile(
            r"""
            ^\s*[\[(]?\s*(?:
                (?:book\s+)?reviews?(?:\s+essay)?(?:\s+of\b|\s*:)
                |rezension(?:\s+(?:zu|von)\b|\s*:)
                |compte\s+rendu(?:\s+de\b|\s*:)
                |reseña(?:\s+de\b|\s*:)
                |recensione(?:\s+di\b|\s*:)
                |resenha(?:\s+de\b|\s*:)
                |书评\s*[:：]
            )
            """,
            re.I | re.X,
        ),
    ),
)


def compare_candidate(
    candidate: MergedCandidate, work: OpenAlexWork | CrossrefWork
) -> IdentityDecision:
    if candidate.doi_hints and work.doi and work.doi not in candidate.doi_hints:
        return IdentityDecision(IdentityMatchLevel.DISTINCT, "different_doi", ("doi",))
    display = split_display_bibliography(candidate.display_title)
    return compare_bibliographic_identity(
        display.title,
        display.author_text,
        work.title,
        work.authors,
        shared_identifier=work.doi is not None and work.doi in candidate.doi_hints,
    )


def title_signals(candidate: MergedCandidate) -> tuple[WorkTypeSignal, ...]:
    display = split_display_bibliography(candidate.display_title)
    return tuple(
        WorkTypeSignal(
            "philpapers-title-label", kind, candidate.source_id, "explicit-bibliographic-label"
        )
        for kind, pattern in EXPLICIT_UNSUPPORTED_TITLE_HINTS
        if pattern.search(display.title)
    )


def type_signals(
    candidate: MergedCandidate,
    *records: OpenAlexWork | CrossrefWork | None,
) -> tuple[WorkTypeSignal, ...]:
    signals = [
        WorkTypeSignal(
            "philpapers-rss-description", hint, candidate.source_id, "explicit-feed-label"
        )
        for hint in candidate.work_type_hints
    ]
    signals.extend(
        WorkTypeSignal(
            "philarchive-oai",
            hint,
            candidate.oai_record_ids[0] if candidate.oai_record_ids else None,
            "structured-oai-dc-type",
        )
        for hint in candidate.oai_work_type_hints
    )
    for record in records:
        if record is None or not record.work_type:
            continue
        if isinstance(record, OpenAlexWork):
            signals.append(WorkTypeSignal("openalex", record.work_type, record.openalex_id))
        else:
            signals.append(WorkTypeSignal("crossref", record.work_type, record.doi))
    return tuple(signals)
