"""Journal discovery, date windows and source coverage."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from .cnki_review import (
    BibliographicPeer,
    CnkiAssessment,
    CnkiOverlap,
    CnkiReviewError,
    assess_cnki_overlaps,
    assess_cnki_records,
    load_reviewed_evidence,
)
from .config import (
    ChineseQueryPlan,
    WatchlistConfig,
    plan_chinese_queries,
)
from .feed_runtime import (
    SOURCE_NAME,
)
from .models import (
    WorkRecord,
)
from .official_journals import list_issues
from .report_facts import SourceCoverage
from .sources.cnki_space import CnkiIssue, CnkiRecord, CnkiScan
from .sources.wanfang import (
    WanfangDiscoveryScan,
    WanfangRecord,
    WanfangScan,
    publication_month,
)


def cnki_review_assessments(
    config: WatchlistConfig, scan: CnkiScan
) -> tuple[tuple[CnkiAssessment, ...], SourceCoverage | None]:
    path = config.cnki_space.reviewed_evidence
    if path is None:
        return (), None
    try:
        assessments = assess_cnki_records(scan.records, load_reviewed_evidence(path))
    except CnkiReviewError as error:
        return (), SourceCoverage(
            source="cnki-reviewed-evidence",
            status="failed",
            checked_at=scan.checked_at,
            detail=f"私人逐篇证据文件无法使用（{error}）；题录仍待核验。",
            detail_en=(
                f"Private reviewed evidence unavailable ({error}); metadata remains unverified."
            ),
        )
    corroborated = sum(item.status == "corroborated" for item in assessments)
    return assessments, SourceCoverage(
        source="cnki-reviewed-evidence",
        status="success",
        checked_at=scan.checked_at,
        detail=(
            f"人工核对的题录 {corroborated} 条；只核对来源明确给出的字段，"
            "不构成新论文或兴趣匹配确认。"
        ),
        detail_en=(
            f"{corroborated} bibliographies manually corroborated; this does not confirm "
            "new-paper status or interest-category membership."
        ),
    )


def load_cnki_issues(
    config: WatchlistConfig,
    *,
    window_start: datetime,
    window_end: datetime,
    checked_at: datetime,
    loader: Callable[..., CnkiScan],
    query_plan: ChineseQueryPlan | None = None,
) -> CnkiScan | None:
    if not config.cnki_space.enabled:
        return None
    first_year = window_start.astimezone(config.timezone).year
    last_year = (window_end - timedelta(microseconds=1)).astimezone(config.timezone).year
    years = tuple(range(first_year, last_year + 1))
    return scan_cnki(
        config,
        query_plan or plan_chinese_queries(config),
        years=years,
        checked_at=checked_at,
        loader=loader,
    )


def scan_cnki(
    config: WatchlistConfig,
    query_plan: ChineseQueryPlan,
    *,
    years: tuple[int | None, ...],
    checked_at: datetime,
    loader: Callable[..., CnkiScan],
) -> CnkiScan:
    if not query_plan.terms:
        return CnkiScan((), (), checked_at, "failed", 0, 0, (), ("no_usable_feed_terms",))
    try:
        return loader(
            query_plan.terms,
            years=years,
            max_pages=config.cnki_space.max_pages,
            checked_at=checked_at,
        )
    except Exception as error:  # Optional source must not abort PhilPapers.
        return CnkiScan(
            issues=(),
            records=(),
            checked_at=checked_at,
            status="failed",
            requested_pages=0,
            result_pages=0,
            incomplete_queries=(),
            failures=(f"adapter:{type(error).__name__}",),
        )


def cnki_coverage(
    scan: CnkiScan,
    *,
    recent_issues: tuple[CnkiIssue, ...] | None = None,
    missing_month: int = 0,
    outside_window: int = 0,
    weekly: bool = False,
    previously_seen: int = 0,
    query_plan: ChineseQueryPlan,
) -> SourceCoverage:
    recent_detail = (
        f"{'周报' if weekly else '即时'}窗口显示 {len(recent_issues)} 项；"
        f"缺少明确月份或日期冲突 {missing_month} 项；"
        f"月份在窗口外 {outside_window} 项；先前已列 {previously_seen} 项。"
        if recent_issues is not None
        else ""
    )
    recent_detail_en = (
        f"{'Weekly' if weekly else 'On-demand'} window shows {len(recent_issues)} issues; "
        f"{missing_month} lack an explicit month or have conflicting dates and "
        f"{outside_window} fall outside the window; {previously_seen} were already listed. "
        if recent_issues is not None
        else ""
    )
    return SourceCoverage(
        source="cnki-space-issues",
        status=scan.status,
        checked_at=scan.checked_at,
        detail=(
            f"有限题录检索：完成 {scan.result_pages}/{scan.requested_pages} 页；"
            f"期次线索 {len(scan.issues)}；截断 {len(scan.incomplete_queries)} 项；"
            f"失败 {len(scan.failures)} 项。{recent_detail}"
            f"检索词计划覆盖 {query_plan.planned_feeds}/{query_plan.selected_feeds} 个 feed，"
            f"其中 {query_plan.public_label_fallbacks} 个使用公开分类原名。"
            f"预算外检索词 {query_plan.terms_outside_budget} 项。未验证知网全库覆盖。"
        ),
        detail_en=(
            f"bounded metadata search: {scan.result_pages}/{scan.requested_pages} pages; "
            f"{len(scan.issues)} issue leads; {len(scan.incomplete_queries)} truncated scopes; "
            f"{len(scan.failures)} failed scopes. {recent_detail_en}"
            f"The query plan covers {query_plan.planned_feeds}/{query_plan.selected_feeds} feeds. "
            f"{query_plan.public_label_fallbacks} use the public category label. "
            f"{query_plan.terms_outside_budget} queries are outside the budget. "
            "Full CNKI coverage is unverified."
        ),
    )


def cnki_issues_in_window(
    issues: tuple[CnkiIssue, ...],
    *,
    window_start: datetime,
    window_end: datetime,
    timezone,
) -> tuple[tuple[CnkiIssue, ...], int, int]:
    """Keep only explicitly month-labelled issues overlapping the local window.

    Month precision cannot prove that an individual article first appeared on a
    particular day. An issue number alone supplies no month evidence.
    """

    selected: list[CnkiIssue] = []
    missing_month = 0
    outside_window = 0
    local_start = window_start.astimezone(timezone)
    local_end = window_end.astimezone(timezone)
    for issue in issues:
        month = issue.label_month
        if month is None or issue.date_conflict:
            missing_month += 1
            continue
        month_start = datetime(issue.year, month, 1, tzinfo=timezone)
        if month == 12:
            next_month = datetime(issue.year + 1, 1, 1, tzinfo=timezone)
        else:
            next_month = datetime(issue.year, month + 1, 1, tzinfo=timezone)
        if month_start < local_end and next_month > local_start:
            selected.append(issue)
        else:
            outside_window += 1
    return tuple(selected), missing_month, outside_window


def official_issues_first_reviewed_in_window(
    config: WatchlistConfig,
    window_start: datetime,
    window_end: datetime,
):
    """Report a reviewed publisher issue once, in its first local review window.

    Review time is an observation event, never a claim about publication time.
    Issue months remain separate evidence for article/date filtering elsewhere.
    """
    db_path = config.storage.state_database.parent / "official-journals.sqlite3"
    all_reviewed = list_issues(db_path, reviewed_only=True)
    first_review_by_issue = {}
    for issue in all_reviewed:
        key = issue.journal_id, issue.year, issue.issue
        reviewed_at = datetime.fromisoformat(issue.reviewed_at or issue.observed_at)
        previous = first_review_by_issue.get(key)
        if previous is None or reviewed_at < previous[0]:
            first_review_by_issue[key] = reviewed_at, issue
    selected = [
        (reviewed_at, issue)
        for reviewed_at, issue in first_review_by_issue.values()
        if window_start <= reviewed_at < window_end
    ]
    selected.sort(key=lambda item: (item[0], item[1].journal_id), reverse=True)
    return tuple(issue for _, issue in selected)


def wanfang_records_in_window(
    records: tuple[WanfangRecord, ...], *, window_start: datetime, window_end: datetime, timezone
) -> tuple[tuple[WanfangRecord, ...], int, int]:
    selected: list[WanfangRecord] = []
    missing_month = outside_window = 0
    local_start = window_start.astimezone(timezone)
    local_end = window_end.astimezone(timezone)
    for record in records:
        labelled = publication_month(record)
        if labelled is None:
            missing_month += 1
            continue
        year, month = labelled
        month_start = datetime(year, month, 1, tzinfo=timezone)
        next_month = (
            datetime(year + 1, 1, 1, tzinfo=timezone)
            if month == 12
            else datetime(year, month + 1, 1, tzinfo=timezone)
        )
        if month_start < local_end and next_month > local_start:
            selected.append(record)
        else:
            outside_window += 1
    return tuple(selected), missing_month, outside_window


def load_wanfang_discovery(
    config: WatchlistConfig,
    *,
    window_start: datetime | None,
    window_end: datetime | None,
    checked_at: datetime,
    loader: Callable[..., WanfangDiscoveryScan],
    query_plan: ChineseQueryPlan,
) -> WanfangDiscoveryScan | None:
    if not config.wanfang.discover:
        return None
    years: tuple[int | None, ...] = (None,)
    if window_start is not None and window_end is not None:
        first_year = window_start.astimezone(config.timezone).year
        last_year = (window_end - timedelta(microseconds=1)).astimezone(config.timezone).year
        years = tuple(range(first_year, last_year + 1))
    try:
        return loader(
            query_plan.terms,
            years=years,
            max_terms=config.wanfang.max_discovery_terms,
            max_pages=config.wanfang.max_discovery_pages,
            checked_at=checked_at,
            key_file=config.wanfang.key_file,
        )
    except Exception as error:
        return WanfangDiscoveryScan(
            (), checked_at, "failed", 0, 0, 0, (f"adapter:{type(error).__name__}",)
        )


def wanfang_discovery_coverage(
    scan: WanfangDiscoveryScan,
    *,
    displayed: int,
    missing_month: int,
    outside_window: int,
    previously_seen: int = 0,
) -> SourceCoverage:
    return SourceCoverage(
        source="wanfang-discovery",
        status=scan.status,
        checked_at=scan.checked_at,
        detail=(
            f"有限中文期刊题录检索：完成 {scan.result_pages}/{scan.requested_pages} 页；"
            f"候选 {len(scan.records)} 条；窗口可列 {displayed} 条；"
            f"缺少可信月份 {missing_month} 条；窗外 {outside_window} 条；"
            f"先前已列 {previously_seen} 条；"
            f"截断 {scan.incomplete_queries} 项；失败 {len(scan.failures)} 项。"
            "万方标示出版时间不等于首次发表日，未验证全库覆盖。"
        ),
        detail_en=(
            f"Bounded Chinese-journal search: {scan.result_pages}/{scan.requested_pages} pages; "
            f"{len(scan.records)} leads, {displayed} displayed, {missing_month} without a "
            f"reliable month, {outside_window} outside the window, "
            f"{previously_seen} already listed, "
            f"{scan.incomplete_queries} truncated scopes, {len(scan.failures)} failed scopes. "
            "Wanfang's publication label is not a first-publication date; "
            "full coverage is unverified."
        ),
    )


def wanfang_crosscheck(
    config: WatchlistConfig,
    records: tuple[CnkiRecord, ...],
    *,
    checked_at: datetime,
    loader: Callable[..., WanfangScan],
) -> tuple[WanfangScan | None, SourceCoverage | None]:
    if not config.wanfang.enabled:
        return None, None
    if not records:
        scan = WanfangScan((), checked_at, "success", 0, 0, 0)
    else:
        try:
            scan = loader(
                records,
                max_checks=config.wanfang.max_checks,
                checked_at=checked_at,
                key_file=config.wanfang.key_file,
            )
        except Exception as error:  # Optional source failure cannot abort PhilPapers.
            scan = WanfangScan((), checked_at, "failed", 0, len(records), 0, type(error).__name__)
    return scan, SourceCoverage(
        source="wanfang-cnki-crosscheck",
        status=scan.status,
        checked_at=checked_at,
        detail=(
            f"有限逐篇查询 {scan.attempted}/{scan.total_candidates} 条；"
            f"分页未完 {scan.incomplete} 条；"
            f"失败代码 {scan.failure or '无'}。未核对到不等于未收录；不证明首次发表。"
        ),
        detail_en=(
            f"Bounded article queries {scan.attempted}/{scan.total_candidates}; "
            f"incomplete pagination {scan.incomplete}; failure code {scan.failure or 'none'}. "
            "No match does not prove absence or first publication."
        ),
    )


def cnki_work_overlaps(scan: CnkiScan, works: dict[str, WorkRecord]) -> tuple[CnkiOverlap, ...]:
    peers = []
    for work in works.values():
        source_urls = tuple(
            source_id
            for source, source_id in work.source_ids
            if source == SOURCE_NAME and source_id.startswith("https://philpapers.org/rec/")
        )
        if not source_urls:
            continue
        year = None
        if work.publication_date is not None:
            year_text = str(work.publication_date.value)[:4]
            if year_text.isdecimal():
                year = int(year_text)
        peers.append(BibliographicPeer(work.title, work.authors, year, source_urls[0]))
    return assess_cnki_overlaps(scan.records, tuple(peers))
