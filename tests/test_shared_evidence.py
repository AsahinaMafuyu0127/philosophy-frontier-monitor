"""Regression boundaries for evidence shared across report modes."""

from datetime import UTC, datetime

import pytest

from philosophy_frontier_monitor.cnki_dates import _merge_date_evidence
from philosophy_frontier_monitor.evidence import compare_candidate, title_signals, type_signals
from philosophy_frontier_monitor.feed_runtime import MergedCandidate
from philosophy_frontier_monitor.identity import IdentityMatchLevel
from philosophy_frontier_monitor.issue_dates import IssueDates
from philosophy_frontier_monitor.publisher_search import PublisherSearchResult
from philosophy_frontier_monitor.report_facts import coverage_gaps, publisher_stats
from philosophy_frontier_monitor.sources.cnki_space import CnkiIssue
from philosophy_frontier_monitor.sources.openalex import OpenAlexWork

NOW = datetime(2026, 9, 7, tzinfo=UTC)


def test_conflicting_identifier_cannot_be_rescued_by_literal_title():
    candidate = MergedCandidate(
        "philpapers-rss",
        "x",
        "Ada Smith: A Theory of Time",
        "x",
        frozenset(),
        NOW,
        "hash",
        doi_hints=("10.1234/a",),
        work_type_hints=("preprint",),
    )
    work = OpenAlexWork(
        "W1",
        "10.1234/b",
        "A Theory of Time",
        ("Ada Smith",),
        None,
        "article",
        "url",
        {},
    )
    decision = compare_candidate(candidate, work)
    assert decision.level is IdentityMatchLevel.DISTINCT
    assert decision.reason == "different_doi"
    assert not title_signals(candidate)
    assert [s.raw_type for s in type_signals(candidate, work)] == ["preprint", "article"]


def test_issue_dates_keep_label_distinct_from_day_and_flag_conflicting_days():
    date = ("2026-09", "2026-10-01", "url1")
    dates = IssueDates.collect([date, date])
    assert dates.label == "2026-09" and dates.day == "2026-10-01"
    assert not dates.conflict
    issue = CnkiIssue("x", "journal", 2026, "09", None, (), (), NOW)
    assert _merge_date_evidence(issue, dates).label_month == 9
    conflict = IssueDates.collect([date, (None, "2026-10-02", "url2")])
    result = _merge_date_evidence(issue, conflict)
    assert conflict.conflict and result.date_conflict
    assert result.label_month is None and result.publication_date is None
    assert result.date_evidence_urls == ("url1", "url2")
    assert not _merge_date_evidence(issue, conflict, article_dates=True).date_conflict


@pytest.mark.parametrize(
    "status, key",
    [
        (None, "publisher_not_requested"),
        ("failed", "publisher_read_failed"),
        ("not_collected", "publisher_not_collected"),
        ("local_only", "publisher_local_only"),
    ],
)
def test_zero_hits_retain_catalogue_status(status, key):
    stats = publisher_stats(PublisherSearchResult(status) if status else None)
    assert stats[key] == 1 and stats["publisher_article_leads"] == 0
    assert bool(coverage_gaps(stats)) == (status in {"failed", "not_collected"})
    assert coverage_gaps({}) == {}
