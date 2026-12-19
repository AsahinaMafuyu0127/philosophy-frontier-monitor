"""Read Chinese sources for a time window without advancing checkpoints."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from .cnki_dates import enrich_cnki_scan_with_dates as _cnki_scan_with_dates
from .cnki_review import CnkiAssessment, CnkiOverlap
from .config import (
    WatchlistConfig,
    plan_chinese_queries,
)
from .journal_evidence import (
    cnki_coverage,
    cnki_issues_in_window,
    cnki_review_assessments,
    cnki_work_overlaps,
    load_cnki_issues,
    load_wanfang_discovery,
    wanfang_crosscheck,
    wanfang_discovery_coverage,
    wanfang_records_in_window,
)
from .models import (
    WorkRecord,
)
from .publisher_search import PublisherSearchResult, search_publisher_papers
from .report_facts import SourceCoverage, journal_stats
from .sources.cnki_space import CnkiIssue, CnkiScan
from .sources.wanfang import (
    WanfangCheck,
    WanfangDiscoveryScan,
    WanfangRecord,
    WanfangScan,
)


class JournalHistory(Protocol):
    def get_checkpoint(self, source: str) -> object | None: ...
    def known_cnki_issue_keys(
        self, keys: set[str], *, month_supported_only: bool = False
    ) -> set[str]: ...
    def known_wanfang_record_ids(self, ids: set[str]) -> set[str]: ...
    def reported_publisher_articles(self, keys: set[str]) -> set[str]: ...


@dataclass(frozen=True, slots=True)
class JournalWindow:
    coverage: tuple[SourceCoverage, ...]
    stats: dict[str, int]
    publisher: PublisherSearchResult | None
    scan: CnkiScan | None
    eligible: tuple[CnkiIssue, ...]
    displayed: tuple[CnkiIssue, ...] | None
    baseline: bool
    assessments: tuple[CnkiAssessment, ...]
    overlaps: tuple[CnkiOverlap, ...]
    checks: tuple[WanfangCheck, ...]
    discovery: WanfangDiscoveryScan | None
    discovery_window: tuple[WanfangRecord, ...]
    discovery_displayed: tuple[WanfangRecord, ...] | None
    discovery_baseline: bool


def collect_journal_window(
    config: WatchlistConfig,
    *,
    window_start: datetime,
    window_end: datetime,
    checked_at: datetime,
    works: dict[str, WorkRecord],
    publisher_query: tuple[str, ...],
    cnki_loader: Callable[..., CnkiScan],
    wanfang_loader: Callable[..., WanfangScan],
    wanfang_discovery_loader: Callable[..., WanfangDiscoveryScan],
    history: JournalHistory | None = None,
) -> JournalWindow:
    # Only weekly reports consult notification history. No writes occur here.
    coverage: tuple[SourceCoverage, ...] = ()
    cnki_query_plan = plan_chinese_queries(config)
    cnki_scan = load_cnki_issues(
        config,
        window_start=window_start,
        window_end=window_end,
        checked_at=checked_at,
        loader=cnki_loader,
        query_plan=cnki_query_plan,
    )
    cnki_baseline = (
        history is not None
        and cnki_scan is not None
        and history.get_checkpoint("cnki-space-issues") is None
    )
    cnki_window = ()
    missing_month = outside_window = 0
    if cnki_scan is not None:
        cnki_scan = _cnki_scan_with_dates(config, cnki_scan)
        cnki_window, missing_month, outside_window = cnki_issues_in_window(
            cnki_scan.issues,
            window_start=window_start,
            window_end=window_end,
            timezone=config.timezone,
        )
    if cnki_scan is None:
        cnki_report_issues = None
    elif history is None or cnki_baseline:
        cnki_report_issues = cnki_window
    else:
        known_issue_keys = history.known_cnki_issue_keys(
            {issue.key for issue in cnki_window}, month_supported_only=True
        )
        cnki_report_issues = tuple(
            issue for issue in cnki_window if issue.key not in known_issue_keys
        )
    if cnki_scan is not None:
        report_scan = replace(
            cnki_scan,
            issues=cnki_report_issues or (),
            records=tuple(record for issue in cnki_report_issues or () for record in issue.records),
        )
        coverage += (
            cnki_coverage(
                cnki_scan,
                recent_issues=cnki_report_issues or (),
                missing_month=missing_month,
                outside_window=outside_window,
                weekly=history is not None,
                previously_seen=len(cnki_window) - len(cnki_report_issues or ()),
                query_plan=cnki_query_plan,
            ),
        )
        cnki_assessments, review_coverage = cnki_review_assessments(config, report_scan)
        cnki_overlaps = cnki_work_overlaps(report_scan, works)
        wanfang_scan, wanfang_coverage = wanfang_crosscheck(
            config, report_scan.records, checked_at=checked_at, loader=wanfang_loader
        )
        if wanfang_coverage is not None:
            coverage += (wanfang_coverage,)
        if review_coverage is not None:
            coverage += (review_coverage,)
    else:
        cnki_assessments = ()
        cnki_overlaps = ()
        wanfang_scan = None
    wanfang_discovery = load_wanfang_discovery(
        config,
        window_start=window_start,
        window_end=window_end,
        checked_at=checked_at,
        loader=wanfang_discovery_loader,
        query_plan=cnki_query_plan,
    )
    wanfang_baseline = (
        wanfang_discovery is not None
        and wanfang_discovery.result_pages > 0
        and history is not None
        and history.get_checkpoint("wanfang-discovery") is None
    )
    if wanfang_discovery is not None:
        wanfang_window, wanfang_missing_month, wanfang_outside_window = wanfang_records_in_window(
            wanfang_discovery.records,
            window_start=window_start,
            window_end=window_end,
            timezone=config.timezone,
        )
        known_wanfang_ids = (
            history.known_wanfang_record_ids({record.record_id for record in wanfang_window})
            if history is not None
            else set()
        )
        wanfang_report_records = (
            wanfang_window
            if wanfang_baseline
            else tuple(
                record for record in wanfang_window if record.record_id not in known_wanfang_ids
            )
        )
        coverage += (
            wanfang_discovery_coverage(
                wanfang_discovery,
                displayed=len(wanfang_report_records),
                missing_month=wanfang_missing_month,
                outside_window=wanfang_outside_window,
                previously_seen=len(wanfang_window) - len(wanfang_report_records),
            ),
        )
    else:
        wanfang_window = ()
        wanfang_report_records = None
    publisher_papers = search_publisher_papers(
        config,
        publisher_query,
        window=(window_start, window_end),
    )
    if history is not None and publisher_papers and publisher_papers.papers:
        reported = history.reported_publisher_articles(
            {lead.key for lead in publisher_papers.papers}
        )
        publisher_papers = replace(
            publisher_papers,
            papers=tuple(lead for lead in publisher_papers.papers if lead.key not in reported),
            already_reported=len(reported),
        )

    stats = journal_stats(publisher_papers, cnki_query_plan, cnki_scan, config.cnki_space.enabled)
    stats.update(
        cnki_issue_candidates=len(cnki_scan.issues) if cnki_scan else 0,
        cnki_issue_month_unknown=missing_month,
        cnki_issue_outside_window=outside_window,
    )
    if history is None:
        stats["cnki_recent_issue_candidates"] = len(cnki_window)
    else:
        stats["cnki_window_issue_candidates"] = len(cnki_window)
        stats["cnki_new_issue_observations"] = 0 if cnki_baseline else len(cnki_report_issues or ())
    return JournalWindow(
        coverage=coverage,
        stats=stats,
        publisher=publisher_papers,
        scan=cnki_scan,
        eligible=cnki_window,
        displayed=cnki_report_issues,
        baseline=cnki_baseline,
        assessments=cnki_assessments,
        overlaps=cnki_overlaps,
        checks=wanfang_scan.checks if wanfang_scan else (),
        discovery=wanfang_discovery,
        discovery_window=wanfang_window,
        discovery_displayed=wanfang_report_records,
        discovery_baseline=wanfang_baseline,
    )
