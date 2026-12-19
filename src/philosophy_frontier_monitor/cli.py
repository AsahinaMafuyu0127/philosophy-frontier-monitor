"""Command-line entry points for inspecting the first working slice."""

from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import sys
from contextlib import ExitStack
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from .bibliographic_cache import BibliographicCache
from .bibliographic_reviews import load_bibliographic_reviews
from .config import WatchlistConfig, load_watchlist
from .diagnostics import diagnose_sources
from .http_retry import (
    BoundedRequestError,
    collect_request_telemetry,
    summarize_request_telemetry,
)
from .identity_reviews import load_identity_reviews
from .interest import build_interest_profile
from .journal_collection import (
    SUPPORTED as SUPPORTED_PUBLISHER_TOCS,
)
from .journal_collection import (
    check_publisher_articles,
    collect_publisher,
    import_reviewed_toc,
    issue_coverage_summary,
    measurement_summary,
    observation_summary,
    review_publisher_article,
    run_publisher_cycle,
)
from .oai_cache import OAIHarvestCache
from .official_journals import (
    CATALOG_PATH,
    DEFAULT_DB_PATH,
    catalog_as_dicts,
    distinct_issue_leads,
    list_issues,
    load_catalog,
    new_observation,
    record_issue,
    review_observed_issue,
    wechat_discovery_plan,
)
from .pipeline import (
    CatchUpError,
    OnDemandRunResult,
    WeeklyRunResult,
    establish_baseline,
    run_on_demand,
    run_weekly,
    run_weekly_catch_up,
    write_report_atomic,
)
from .publisher_search import publisher_keywords
from .release_check import audit_release
from .report_facts import coverage_gaps
from .review_feed_snapshots import load_review_feed_snapshots, serialize_feed_snapshots
from .scope_estimate import estimate_interest_scope
from .search import PaperSearchResult, SearchOptions, run_paper_search
from .search_report import render_paper_search
from .sources.philpapers_rss import discover_feed_request, fetch_feed, parse_feed
from .sources.philpapers_taxonomy import (
    fetch_and_write_taxonomy,
    import_and_write_taxonomy,
    load_credentials,
)
from .state import StateStore
from .taxonomy import expand_selected_categories, load_taxonomy, require_production_taxonomy
from .taxonomy_audit import audit_taxonomy_change
from .wechat_discovery import (
    add_candidate,
    candidate_queue,
    candidate_summary,
    discover_publisher_links,
    mark_candidate,
    normalize_post_url,
    review_candidate_issue,
)
from .weekly_audit import audit_weekly_reports
from .work_type_reviews import load_work_type_reviews, work_type_evidence_fingerprint
from .work_types import SUPPORTED_CANONICAL_WORK_TYPES


def _emit(payload: Any) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _source_failure_payload(error: BaseException) -> dict[str, Any] | None:
    """Extract one redacted bounded-request failure from an exception chain."""

    current: BaseException | None = error
    while current is not None:
        if isinstance(current, BoundedRequestError):
            if current.failure_kind == "permanent_http":
                recovery = "检查请求参数、认证、端点或站点访问条件；不要原样立即重试。"
                retry_safe = False
            elif current.failure_kind == "daily_budget_exhausted":
                recovery = "等待额度重置后重试，或检查本机是否正确提供了可用 API key。"
                retry_safe = True
            elif current.failure_kind == "transient_transport":
                recovery = "分别检查网络、DNS、TLS 与代理状态，然后重试。"
                retry_safe = True
            else:
                recovery = "按照服务端等待提示稍后重试；不要提高并发或连续立即重试。"
                retry_safe = True
            return {
                "source": current.source,
                "failure_kind": current.failure_kind,
                "attempts": current.attempts,
                "stop_reason": current.stop_reason,
                "http_status": current.status_code,
                "retry_after_seconds": current.retry_after_seconds,
                "retry_safe": retry_safe,
                "recovery": recovery,
            }
        current = current.__cause__
    return None


def _emit_pull_now_progress(stage: str, completed: int, total: int) -> None:
    """Write count-only progress to stderr without contaminating JSON stdout."""

    labels = {
        "feeds": "分类 feed",
        "oai": "PhilArchive OAI 增量记录",
        "candidates": "候选筛选",
        "doi_batch": "DOI 批量核验",
        "title_batch": "题名批量核验",
        "fallback": "逐篇退回核验",
        "complete": "即时报告",
    }
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        print(
            f"[pull-now] {labels.get(stage, stage)}：{completed}/{total}",
            file=sys.stderr,
            flush=True,
        )
    except OSError:
        # Progress is advisory; a closed stderr must not invalidate the report.
        return


def _emit_pull_now_storage_advice(*cache_paths: Path) -> None:
    """Warn that on-demand caches belong on a spacious non-system drive when possible."""

    on_windows_system_drive = any(path.resolve().drive.casefold() == "c:" for path in cache_paths)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if on_windows_system_drive:
        message = (
            "[pull-now] 存储警告：即时拉取缓存可能因上游批量元数据更新而显著增长；当前至少一个"
            "缓存位于 C:。如有其他可用磁盘，请把 storage.state_database 配置到空间充足的非系统盘，"
            "报告目录也可一并迁移。Storage warning: on-demand caches can grow substantially; "
            "place storage.state_database on a spacious non-system drive when possible."
        )
    else:
        message = (
            "[pull-now] 存储建议：即时拉取缓存可能因上游批量元数据更新而显著增长；如可选择，"
            "请避免放在空间紧张的 C:，优先使用空间充足的非系统盘。Storage advice: on-demand "
            "caches may grow during bulk upstream updates; prefer a spacious non-system drive."
        )
    try:
        print(message, file=sys.stderr, flush=True)
    except OSError:
        return


def _emit_pull_now_resource_advice(
    max_fallback_candidates: int,
    *,
    undated_quarantine_enabled: bool,
) -> None:
    """Explain the longer first-pull budget and the fully-undated scope boundary."""

    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    quarantine = (
        "完全无 feed 时间、书目年份、DOI 和明确手稿／预印本类型的 OAI 库存记录会进入"
        "私人散列隔离集合，本次不逐篇查询；以后出现上述新证据时自动重新进入核验。"
        if undated_quarantine_enabled
        else "已关闭书目缓存，无法持久保存无日期隔离集合；完全无日期记录仍可能进入逐篇核验。"
    )
    message = (
        f"[pull-now] 资源提醒：第一次拉取将优先完成隔离集合以外的候选核验，逐篇远程核验"
        f"上限为 {max_fallback_candidates}；运行时间和 OpenAlex／Crossref 请求量可能明显增加。"
        f"{quarantine} Resource advice: the first pull may take longer and use more bibliographic "
        "requests; fully undated OAI-only stock records are quarantined only when the private "
        "bibliography cache is enabled."
    )
    try:
        print(message, file=sys.stderr, flush=True)
    except OSError:
        return


def _emit_oai_page_progress(completed_pages: int, harvested_records: int) -> None:
    """Show page progress when the OAI token does not advertise a total size."""

    if completed_pages != 1 and completed_pages % 10:
        return
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        print(
            f"[oai-cache] 已完成分页：{completed_pages}；已读取记录：{harvested_records}",
            file=sys.stderr,
            flush=True,
        )
    except OSError:
        return


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_fixture() -> Path:
    return _project_root() / "tests" / "fixtures" / "philpapers_categories_small.json"


def _default_watchlist() -> Path:
    return _project_root() / "config" / "watchlist.yaml"


def _default_taxonomy_directory() -> Path:
    return _project_root() / "var" / "taxonomy"


def _default_credential_file() -> Path:
    return _project_root() / "var" / "secrets" / "philpapers-credentials.txt"


def _oai_cache_path(config: WatchlistConfig) -> Path:
    return config.storage.state_database.parent / "oai-cache.sqlite3"


def _parse_instant(value: str | None, field: str) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{field} 必须是 ISO 8601 时间，例如 2026-09-07T00:00:00Z") from error
    if parsed.tzinfo is None:
        raise ValueError(f"{field} 必须包含时区，例如 Z 或 +08:00")
    return parsed


def _oai_cache_status(args: argparse.Namespace) -> int:
    config = load_watchlist(args.config)
    cache_path = _oai_cache_path(config)
    if not cache_path.is_file():
        _emit(
            {
                "ok": True,
                "operation": "oai-cache-status",
                "exists": False,
                "path": str(cache_path.resolve()),
                "database_size_bytes": 0,
                "record_events": 0,
                "coverage_intervals": 0,
                "incomplete_sessions": [],
                "state_advanced": False,
            }
        )
        return 0
    with OAIHarvestCache(cache_path) as cache:
        info = asdict(cache.inspect())
    _emit(
        {
            "ok": True,
            "operation": "oai-cache-status",
            "exists": True,
            **info,
            "state_advanced": False,
        }
    )
    return 0


def _oai_cache_prune(args: argparse.Namespace) -> int:
    if not args.confirm:
        raise ValueError("oai-cache prune 会删除指定时间以前的可重建缓存；请显式添加 --confirm。")
    cutoff = _parse_instant(args.before, "--before")
    if cutoff is None:  # pragma: no cover - argparse requires the value
        raise ValueError("--before 不能为空。")
    config = load_watchlist(args.config)
    cache_path = _oai_cache_path(config)
    if not cache_path.is_file():
        raise ValueError(f"OAI 缓存不存在：{cache_path}")
    with OAIHarvestCache(cache_path) as cache:
        result = asdict(cache.prune(cutoff))
    _emit(
        {
            "ok": True,
            "operation": "oai-cache-prune",
            "path": str(cache_path.resolve()),
            **result,
            "weekly_state_advanced": False,
            "recovery": "以后请求被清理的时间窗口时，程序会从 OAI 重新收割。",
        }
    )
    return 0


def _doctor(args: argparse.Namespace) -> int:
    checks: list[dict[str, Any]] = []
    network_telemetry: dict[str, Any] | None = None
    if args.expected_openalex_requests < 0:
        raise ValueError("--expected-openalex-requests 不能是负数。")
    if args.feeds_config and not args.live:
        raise ValueError("--feeds-config 需要与 --live 一起使用。")
    feed_config = load_watchlist(args.feeds_config) if args.feeds_config else None

    version_ok = (3, 12) <= sys.version_info[:2] < (3, 14)
    checks.append(
        {
            "check": "python",
            "status": "pass" if version_ok else "fail",
            "detail": platform.python_version(),
        }
    )

    root = _project_root()
    for relative in ("SKILL.md", "agents/openai.yaml", "pyproject.toml"):
        path = root / relative
        checks.append(
            {
                "check": relative,
                "status": "pass" if path.is_file() and path.stat().st_size else "fail",
                "detail": str(path),
            }
        )

    try:
        yaml.safe_load((root / "agents" / "openai.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        checks.append({"check": "openai-yaml", "status": "fail", "detail": str(error)})
    else:
        checks.append({"check": "openai-yaml", "status": "pass", "detail": "valid YAML"})

    taxonomy_path = feed_config.taxonomy_path if feed_config is not None else Path(args.taxonomy)
    try:
        snapshot = load_taxonomy(taxonomy_path)
    except (OSError, ValueError, KeyError) as error:
        checks.append({"check": "taxonomy", "status": "fail", "detail": str(error)})
    else:
        mode = "offline fixture" if snapshot.fixture else "production snapshot"
        checks.append(
            {
                "check": "taxonomy",
                "status": "pass",
                "detail": f"{snapshot.category_count} categories; {mode}",
            }
        )

    try:
        with StateStore(":memory:") as store:
            store.has_notification("doctor", "doctor")
    except Exception as error:  # pragma: no cover - defensive diagnostic boundary
        checks.append({"check": "sqlite", "status": "fail", "detail": str(error)})
    else:
        checks.append({"check": "sqlite", "status": "pass", "detail": "schema initialized"})

    if args.live:
        selected_sources = tuple(
            dict.fromkeys(args.source or ("philpapers", "philarchive", "openalex", "crossref"))
        )
        with collect_request_telemetry() as events:
            checks.extend(
                item.as_dict()
                for item in diagnose_sources(
                    selected_sources,
                    category_url=args.category_url,
                    configured_feeds=(feed_config.feeds if feed_config is not None else None),
                )
            )
        network_telemetry = summarize_request_telemetry(events)

    payload: dict[str, Any] = {
        "ok": all(item["status"] == "pass" for item in checks),
        "checks": checks,
        "state_mutated": False,
    }
    if network_telemetry is not None:
        payload["network_telemetry"] = network_telemetry
        if args.expected_openalex_requests:
            openalex = network_telemetry["sources"].get("OpenAlex", {})
            remaining = openalex.get("rate_limit_remaining")
            if remaining is None:
                payload["openalex_budget_check"] = {
                    "status": "unknown",
                    "expected_requests": args.expected_openalex_requests,
                    "detail": "服务端未返回可解析的剩余额度头；不能据此承诺宽范围拉取可完成。",
                }
            elif remaining < args.expected_openalex_requests:
                payload["openalex_budget_check"] = {
                    "status": "warn",
                    "expected_requests": args.expected_openalex_requests,
                    "remaining": remaining,
                    "detail": "显式剩余额度小于预计请求数；应缩小范围或等待额度重置。",
                }
            else:
                payload["openalex_budget_check"] = {
                    "status": "pass",
                    "expected_requests": args.expected_openalex_requests,
                    "remaining": remaining,
                }

    _emit(payload)
    return 0 if all(item["status"] == "pass" for item in checks) else 1


def _profile(args: argparse.Namespace) -> int:
    snapshot = load_taxonomy(args.taxonomy)
    research = (
        Path(args.research_file).read_text(encoding="utf-8").strip()
        if args.research_file
        else args.research
    )
    profile = build_interest_profile(research, snapshot)
    _emit(
        {
            "profile_id": profile.profile_id,
            "version": profile.version,
            "original_text": profile.original_text,
            "taxonomy_snapshot_id": profile.taxonomy_snapshot_id,
            "taxonomy_is_fixture": snapshot.fixture,
            "selected_categories": [asdict(item) for item in profile.selected_categories],
            "expanded_category_ids": sorted(profile.expanded_category_ids),
            "ambiguous_candidates": [asdict(item) for item in profile.ambiguous_candidates],
        }
    )
    return 0


def _scope_estimate(args: argparse.Namespace) -> int:
    """Count a proposed additive taxonomy expansion without fetching or mutation."""

    config_path = Path(args.config) if args.config else None
    config = (
        load_watchlist(config_path) if config_path is not None and config_path.is_file() else None
    )
    taxonomy_path = Path(args.taxonomy) if args.taxonomy else None
    if taxonomy_path is None and config is not None:
        taxonomy_path = config.taxonomy_path
    if taxonomy_path is None:
        raise ValueError("需要 --taxonomy，或者一个实际存在且含 taxonomy.path 的 --config。")

    snapshot = load_taxonomy(taxonomy_path)
    current_expanded = frozenset()
    if config is not None:
        current_expanded = expand_selected_categories(
            snapshot,
            {item.category_id: item.include_descendants for item in config.confirmed_categories},
        )

    estimate = estimate_interest_scope(
        snapshot,
        {category_id: args.include_descendants for category_id in dict.fromkeys(args.category_id)},
        current_expanded_category_ids=current_expanded,
    )
    _emit(
        {
            "ok": True,
            "operation": "scope-estimate",
            "taxonomy_snapshot_id": snapshot.snapshot_id,
            "compared_with_existing_config": config is not None,
            **estimate.to_dict(),
            "state_advanced": False,
            "network_accessed": False,
        }
    )
    return 0


def _onboarding_status(args: argparse.Namespace) -> int:
    """Report first-dialogue needs without exposing research text or profile URLs."""

    config_path = Path(args.config)
    if not config_path.is_file():
        _emit(
            {
                "ok": True,
                "operation": "onboarding-status",
                "profile_exists": False,
                "needs_research_direction": True,
                "needs_philpapers_account_decision": True,
                "onboarding_complete": False,
            }
        )
        return 0

    config = load_watchlist(config_path)
    _emit(
        {
            "ok": True,
            "operation": "onboarding-status",
            "profile_exists": True,
            "needs_research_direction": False,
            "needs_philpapers_account_decision": (not config.onboarding.account_decision_recorded),
            "onboarding_complete": config.onboarding.complete,
            "philpapers_account_decision": config.onboarding.philpapers_account_decision,
            "authorized_scopes": config.onboarding.authorized_scopes,
            "public_profile_url_recorded": config.onboarding.public_profile_url is not None,
        }
    )
    return 0


def _feed(args: argparse.Namespace) -> int:
    request = discover_feed_request(args.category_url)
    payload: dict[str, Any] = {
        "category_page_url": request.category_page_url,
        "category_id": request.category_id,
        "category_slug": request.category_slug,
        "feed_generation_url": request.feed_url,
        "method": request.method,
    }
    if args.fetch:
        entries = parse_feed(fetch_feed(request))
        payload["entry_count"] = len(entries)
        payload["sample"] = [asdict(item) for item in entries[: args.sample]]
        payload["date_warning"] = (
            "Feed appearance can evidence recent PhilPapers arrival, not a publication date; "
            "old-work checks remain required."
        )
    _emit(payload)
    return 0


def _taxonomy_fetch(args: argparse.Namespace) -> int:
    credentials = load_credentials(credential_file=args.credential_file)
    result = fetch_and_write_taxonomy(args.output_directory, credentials)
    _emit(
        {
            "ok": True,
            "operation": "taxonomy-fetch",
            "snapshot_path": str(result.path),
            "snapshot_id": result.snapshot_id,
            "retrieved_at": result.retrieved_at,
            "category_count": result.category_count,
            "source_content_hash": result.source_content_hash,
            "credential_values_logged": False,
            "next_step": (
                "已有正式 taxonomy 时，先用 pfm taxonomy-audit 比较当前快照与 snapshot_path；"
                "首次设置按 README 完成配置与基线。"
            ),
        }
    )
    return 0


def _taxonomy_import(args: argparse.Namespace) -> int:
    result = import_and_write_taxonomy(
        args.input,
        args.output_directory,
    )
    _emit(
        {
            "ok": True,
            "operation": "taxonomy-import",
            "snapshot_path": str(result.path),
            "snapshot_id": result.snapshot_id,
            "retrieved_at": result.retrieved_at,
            "category_count": result.category_count,
            "source_content_hash": result.source_content_hash,
            "input_retained": True,
            "next_step": (
                "已有正式 taxonomy 时，先用 pfm taxonomy-audit 比较当前快照与 snapshot_path；"
                "首次设置按 README 完成配置与基线。"
            ),
        }
    )
    return 0


def _taxonomy_audit(args: argparse.Namespace) -> int:
    config = load_watchlist(args.config)
    old = load_taxonomy(args.old)
    new = load_taxonomy(args.new)
    configured = load_taxonomy(config.taxonomy_path)
    if configured.snapshot_id != old.snapshot_id or configured.content_hash != old.content_hash:
        raise ValueError(
            "--old 必须是当前私人配置 taxonomy.path 实际指向的快照；审计命令不会猜测比较基线。"
        )
    if not args.allow_development_fixture:
        require_production_taxonomy(old)
        require_production_taxonomy(new)
    audit = audit_taxonomy_change(old, new, config)
    if audit.activation_ready:
        next_step = (
            "新 taxonomy 未改变当前兴趣范围；如决定启用，仍须更新 taxonomy.path，"
            "增加 interest.version 并填写新的 effective_from。"
        )
    else:
        next_step = (
            "不要启用新 taxonomy；先审查 tracked_impacts 与 feed 覆盖变化。"
            "程序没有执行任何分类迁移或配置修改。"
        )
    _emit(
        {
            "ok": True,
            "operation": "taxonomy-audit",
            **audit.to_dict(),
            "state_advanced": False,
            "next_step": next_step,
        }
    )
    return 0


def _release_check(args: argparse.Namespace) -> int:
    audit = audit_release(args.project_root, private_config=args.private_config)
    _emit(
        {
            "ok": True,
            "operation": "release-check",
            **audit.to_dict(),
            "state_advanced": False,
            "next_step": (
                "发布技术闸门和需要维护者决定的事项均已完成。"
                if audit.release_ready
                else "先处理 blocker_codes；许可证和私密安全报告渠道只在维护者明确选择后补充。"
            ),
        }
    )
    return 0 if audit.release_ready else 1


def _weekly_audit(args: argparse.Namespace) -> int:
    storage = load_watchlist(args.config).storage
    if not storage.state_database.is_file():
        raise ValueError("no weekly database to audit")
    with StateStore(storage.state_database, preview=True) as state:
        reports = audit_weekly_reports(state, storage.report_directory, args.run_id)
    ok = all(row["report_status"] in {"verified", "no_recorded_digest"} for row in reports)
    _emit({"operation": "weekly-audit", "ok": ok, "reports": reports, "state_advanced": False})
    return 0 if ok else 1


def _baseline(args: argparse.Namespace) -> int:
    config = load_watchlist(args.config)
    with (
        collect_request_telemetry() as events,
        StateStore(config.storage.state_database) as state,
    ):
        result = establish_baseline(
            config,
            state,
            allow_development_fixture=args.allow_development_fixture,
        )
    _emit(
        {
            "ok": True,
            "operation": "baseline",
            "state_database": str(config.storage.state_database),
            "feed_count": result.feed_count,
            "feed_entry_count": result.feed_entry_count,
            "unique_source_records": result.unique_source_records,
            "completed_at": result.completed_at,
            "meaning": "当前条目已记为历史基线，不会作为新论文推送。",
            "network_telemetry": summarize_request_telemetry(events),
        }
    )
    return 0


def _review_queue_path(value: str, config: WatchlistConfig) -> Path:
    path = Path(value).resolve()
    private_root = config.storage.state_database.parent.resolve()
    if not path.is_relative_to(private_root) or path.suffix.casefold() != ".json":
        raise ValueError("review file must be JSON inside the private state directory")
    return path


def _write_review_queue(path: Path, result: OnDemandRunResult | WeeklyRunResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "journal_coverage_gaps": coverage_gaps(result.stats),
        "window_start": result.window_start.isoformat(),
        "window_end": result.window_end.isoformat(),
        "items": [
            {
                **asdict(item),
                "identity_review_pairs": [
                    {**asdict(comparison), "evidence_fingerprint": fingerprint}
                    for comparison, fingerprint in zip(
                        item.identity_comparisons, item.identity_fingerprints, strict=True
                    )
                ],
            }
            for item in result.human_review_items
        ],
    }
    if isinstance(result, OnDemandRunResult):
        payload["feed_snapshots"] = serialize_feed_snapshots(result.feed_snapshots)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    temporary.replace(path)


def _weekly_run(args: argparse.Namespace) -> int:
    config = load_watchlist(args.config)
    publisher_terms = tuple(args.publisher_keyword or ())
    publisher_keywords(config, publisher_terms)
    if args.review_queue_file and not args.dry_run:
        raise ValueError("weekly review queue requires --dry-run before a committed run")
    review_queue_path = (
        _review_queue_path(args.review_queue_file, config) if args.review_queue_file else None
    )
    type_reviews = (
        load_work_type_reviews(_review_queue_path(args.type_reviews, config))
        if args.type_reviews
        else None
    )
    identity_reviews = (
        load_identity_reviews(_review_queue_path(args.identity_reviews, config))
        if args.identity_reviews
        else None
    )
    if not config.storage.state_database.is_file():
        raise ValueError(f"状态库不存在：{config.storage.state_database}；请先运行 pfm baseline。")
    window_start = _parse_instant(args.window_start, "--window-start")
    window_end = _parse_instant(args.window_end, "--window-end")
    cache_path = _oai_cache_path(config)
    with collect_request_telemetry() as events, ExitStack() as stack:
        state = stack.enter_context(StateStore(config.storage.state_database, preview=args.dry_run))
        oai_cache = (
            None
            if args.no_oai_cache
            else stack.enter_context(
                OAIHarvestCache(cache_path, page_progress=_emit_oai_page_progress)
            )
        )
        result = run_weekly(
            config,
            state,
            window_start=window_start,
            window_end=window_end,
            dry_run=args.dry_run,
            show_recently_changed=args.show_recently_changed,
            publisher_terms=publisher_terms,
            type_reviews=type_reviews,
            identity_reviews=identity_reviews,
            **({"oai_loader": oai_cache.load_window} if oai_cache is not None else {}),
        )
    if review_queue_path:
        _write_review_queue(review_queue_path, result)
    payload: dict[str, Any] = {
        "ok": True,
        "operation": "weekly-run",
        "dry_run": result.dry_run,
        "run_id": result.run_id,
        "started_at": result.started_at,
        "completed_at": result.completed_at,
        "window_start": result.window_start,
        "window_end": result.window_end,
        "report_path": str(result.report_path) if result.report_path else None,
        "stats": result.stats,
        "review_queue_path": str(review_queue_path) if review_queue_path else None,
        "network_telemetry": summarize_request_telemetry(
            events,
            circuit_skipped=result.stats.get("bibliographic_source_circuit_skips", 0),
        ),
        "oai_cache_path": None if args.no_oai_cache else str(cache_path.resolve()),
    }
    if result.dry_run:
        payload["report_markdown"] = result.report_markdown
        payload["state_warning"] = "dry-run 未写周报文件或周报状态库。"
    _emit(payload)
    return 0


def _deliver_on_demand_report(
    result: OnDemandRunResult,
    config: WatchlistConfig,
    delivery: str,
) -> dict[str, Any]:
    """Return either inline Markdown or a private report-file reference."""

    common: dict[str, Any] = {
        "report_delivery": delivery,
        "report_character_count": len(result.report_markdown),
    }
    if delivery == "inline":
        return {
            **common,
            "report_markdown": result.report_markdown,
            "report_path": None,
            "on_demand_report_file_written": False,
        }
    if delivery == "file":
        local_end = result.window_end.astimezone(config.timezone)
        request_suffix = result.request_id.rsplit(":", 1)[-1]
        filename = f"on-demand-{local_end:%Y%m%dT%H%M%S%z}-{request_suffix}.md"
        report_path = write_report_atomic(
            config.storage.report_directory,
            filename,
            result.report_markdown,
        )
        return {
            **common,
            "report_markdown": None,
            "report_path": str(report_path),
            "on_demand_report_file_written": True,
        }
    raise ValueError(f"unsupported on-demand report delivery: {delivery}")


def _pull_now(args: argparse.Namespace) -> int:
    config = load_watchlist(args.config)
    as_of = _parse_instant(args.as_of, "--as-of")
    if as_of is not None and as_of > datetime.now(UTC):
        raise ValueError("--as-of cannot be in the future")
    review_queue_path = (
        _review_queue_path(args.review_queue_file, config) if args.review_queue_file else None
    )
    type_reviews = (
        load_work_type_reviews(_review_queue_path(args.type_reviews, config))
        if args.type_reviews
        else None
    )
    identity_reviews = (
        load_identity_reviews(_review_queue_path(args.identity_reviews, config))
        if args.identity_reviews
        else None
    )
    if (
        (args.type_reviews or args.identity_reviews)
        and as_of is not None
        and not args.review_queue_input
    ):
        raise ValueError("exact-window review requires --review-queue-input")
    if args.review_queue_input and as_of is None:
        raise ValueError("--review-queue-input requires --as-of")
    reviewed_feed_snapshots = (
        load_review_feed_snapshots(
            _review_queue_path(args.review_queue_input, config),
            config,
            window_end=as_of,
        )
        if args.review_queue_input and as_of is not None
        else None
    )
    if (
        as_of is not None
        and reviewed_feed_snapshots is None
        and abs((datetime.now(UTC) - as_of).total_seconds()) > 60
    ):
        print(
            "[pull-now] 历史 --as-of 未提供首次 feed 快照：来源到达时间只是回溯窗口投影，"
            "不能当作该时刻实际观察。 Historical --as-of without a saved feed inventory "
            "cannot establish source arrival at that time.",
            file=sys.stderr,
        )
    cache_path = config.storage.state_database.parent / "bibliography-cache.sqlite3"
    oai_cache_path = _oai_cache_path(config)
    _emit_pull_now_storage_advice(cache_path, oai_cache_path)
    _emit_pull_now_resource_advice(
        args.max_fallback_candidates,
        undated_quarantine_enabled=not args.no_bibliography_cache,
    )
    with collect_request_telemetry() as events, ExitStack() as stack:
        bibliography_cache = (
            None
            if args.no_bibliography_cache
            else stack.enter_context(BibliographicCache(cache_path))
        )
        oai_cache = (
            None
            if args.no_oai_cache
            else stack.enter_context(
                OAIHarvestCache(oai_cache_path, page_progress=_emit_oai_page_progress)
            )
        )
        result = run_on_demand(
            config,
            now=as_of,
            lookback_days=args.days,
            max_candidates=args.max_candidates,
            max_fallback_candidates=args.max_fallback_candidates,
            bibliography_cache=bibliography_cache,
            allow_development_fixture=args.allow_development_fixture,
            progress=_emit_pull_now_progress,
            show_recently_changed=args.show_recently_changed,
            publisher_terms=tuple(args.publisher_keyword or ()),
            type_reviews=type_reviews,
            identity_reviews=identity_reviews,
            reviewed_feed_snapshots=reviewed_feed_snapshots,
            **({"oai_loader": oai_cache.load_window} if oai_cache is not None else {}),
        )
    if review_queue_path:
        _write_review_queue(review_queue_path, result)
    delivery_payload = _deliver_on_demand_report(result, config, args.report_delivery)
    _emit(
        {
            "ok": True,
            "operation": "pull-now",
            "mode": "on_demand",
            "request_id": result.request_id,
            "window_start": result.window_start,
            "window_end": result.window_end,
            "stats": result.stats,
            "review_queue_path": str(review_queue_path) if review_queue_path else None,
            "network_telemetry": summarize_request_telemetry(
                events,
                circuit_skipped=result.stats.get("bibliographic_source_circuit_skips", 0),
            ),
            **delivery_payload,
            "state_database_required": False,
            "state_advanced": False,
            "weekly_notifications_written": False,
            "weekly_overlap_allowed": True,
            "bibliography_cache_path": (
                None if args.no_bibliography_cache else str(cache_path.resolve())
            ),
            "bibliography_cache_is_weekly_state": False,
            "bibliography_cache_updated": (
                result.stats["bibliography_cache_writes"] > 0
                or result.stats["bibliography_cache_scheduling_writes"] > 0
                or result.stats["bibliography_cache_quarantine_writes"] > 0
            ),
            "oai_cache_path": (None if args.no_oai_cache else str(oai_cache_path.resolve())),
            "oai_cache_is_weekly_state": False,
            "oai_cache_updated": result.stats["oai_cache_refresh_windows"] > 0,
        }
    )
    return 0


def _search_official_issues(
    db_path: Path, year_from: int | None, year_to: int | None
) -> tuple[tuple, str]:
    try:
        issues = distinct_issue_leads(
            tuple(
                issue
                for issue in list_issues(db_path, reviewed_only=True)
                if (year_from is None or issue.year >= year_from)
                and (year_to is None or issue.year <= year_to)
            )
        )
    except (OSError, ValueError, sqlite3.DatabaseError):
        return (), "failed"
    return issues, "local_only"


def _search(args: argparse.Namespace) -> int:
    config = load_watchlist(args.config)
    review_queue_path = (
        _review_queue_path(args.review_queue_file, config) if args.review_queue_file else None
    )
    type_reviews = (
        load_work_type_reviews(_review_queue_path(args.type_reviews, config))
        if args.type_reviews
        else None
    )
    bibliographic_reviews = (
        load_bibliographic_reviews(_review_queue_path(args.bibliographic_reviews, config))
        if args.bibliographic_reviews
        else None
    )
    identity_reviews = (
        load_identity_reviews(_review_queue_path(args.identity_reviews, config))
        if args.identity_reviews
        else None
    )
    options = SearchOptions(
        category_ids=tuple(args.category or ()),
        match=args.match,
        year_from=args.year_from,
        year_to=args.year_to,
        work_types=tuple(args.work_type or ()),
        limit=args.limit,
        offset=args.offset,
        max_candidates=args.max_candidates,
        max_fallbacks=args.max_fallbacks,
        publisher_terms=tuple(args.publisher_keyword or ()),
    )
    with collect_request_telemetry() as events:
        result = run_paper_search(
            config,
            options=options,
            progress=_emit_search_progress,
            type_reviews=type_reviews,
            bibliographic_reviews=bibliographic_reviews,
            identity_reviews=identity_reviews,
        )
    if review_queue_path:
        _write_search_review_queue(review_queue_path, result)
    official_issues, official_issue_status = _search_official_issues(
        config.storage.state_database.parent / "official-journals.sqlite3",
        args.year_from,
        args.year_to,
    )
    report = render_paper_search(
        result,
        official_issues=official_issues,
        official_issue_status=official_issue_status,
    )
    _emit(
        {
            "ok": True,
            "operation": "search",
            **asdict(result),
            "report_markdown": report,
            "official_issue_leads": len(official_issues),
            "official_issue_status": official_issue_status,
            "review_queue_path": str(review_queue_path) if review_queue_path else None,
            "network_telemetry": summarize_request_telemetry(events),
            "state_advanced": False,
            "weekly_notifications_written": False,
        }
    )
    return 0


def _write_search_review_queue(path: Path, result: PaperSearchResult) -> None:
    """Store unresolved evidence and visible confirmed results for source review."""

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "journal_coverage_gaps": coverage_gaps(result.stats),
        "mode": "search",
        "queried_at": result.queried_at.isoformat(),
        "items": [
            {
                "record_url": record.review_record_url,
                "title": record.review_title,
                "source_author": record.review_author,
                "source_urls": record.source_urls,
                "reason": "year_review_pending",
                "work_type_evidence": [],
                "evidence_fingerprint": None,
            }
            for record in result.year_review_candidates
        ]
        + [
            {
                "record_url": record.review_record_url,
                "title": record.review_title,
                "source_urls": record.source_urls,
                "reason": record.reason,
                "work_type_evidence": [asdict(evidence) for evidence in record.work_type_evidence],
                "evidence_fingerprint": record.evidence_fingerprint,
                "identity_review_pairs": [
                    {**asdict(comparison), "evidence_fingerprint": fingerprint}
                    for comparison, fingerprint in zip(
                        record.identity_comparisons, record.identity_fingerprints, strict=True
                    )
                ],
            }
            for record in result.unconfirmed_records
            if record.reason in {"type_unverified", "identity_unverified"}
            and record.review_record_url
        ]
        + [
            {
                "record_url": url,
                "title": title,
                "source_urls": item.source_urls,
                "reason": "confirmed_type",
                "work_type_evidence": [asdict(evidence) for evidence in item.type_evidence],
                "evidence_fingerprint": work_type_evidence_fingerprint(item.type_evidence),
            }
            for item in result.items
            for url, title in item.source_titles
        ],
    }
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _wechat_user_timezone(args: argparse.Namespace) -> ZoneInfo | None:
    """An explicit user zone wins, then the watchlist, then the OS local zone."""
    if args.timezone is not None:
        try:
            return ZoneInfo(args.timezone)
        except ZoneInfoNotFoundError as error:
            raise ValueError(f"unknown timezone: {args.timezone}") from error
    if Path(args.config).is_file():
        return load_watchlist(args.config).timezone
    return None


def _journal_watch(args: argparse.Namespace) -> int:
    catalog_path = Path(args.catalog)
    if args.action == "wechat-discovery-plan":
        _emit({
            "ok": True, "operation": "journal-watch",
            "wechat_discovery_plan": wechat_discovery_plan(catalog_path),
            "network_queries": 0,
            "evidence_status": "unverified_until_original_post_review",
        })
        return 0
    config_path = Path(args.config)
    if args.db is not None:
        db_path = Path(args.db)
    elif args.action != "catalog" and config_path.is_file():
        db_path = load_watchlist(config_path).storage.state_database.parent / DEFAULT_DB_PATH.name
    else:
        db_path = DEFAULT_DB_PATH
    if args.action == "wechat-discover":
        user_timezone = _wechat_user_timezone(args)
        scans = discover_publisher_links(
            db_path, catalog_path=catalog_path, journal_id=args.journal,
            user_timezone=user_timezone,
        )
        new_candidates = [candidate for scan in scans for candidate in scan["new_candidates"]]
        _emit({
            "ok": True, "operation": "journal-watch",
            "scans": [
                {**{key: value for key, value in scan.items() if key != "new_candidates"},
                 "new_candidates_count": len(scan["new_candidates"])}
                for scan in scans
            ],
            "timezone": user_timezone.key if user_timezone is not None else "system-local",
            "new_candidates": new_candidates, "new_candidates_count": len(new_candidates),
            "candidate_summary": candidate_summary(db_path, args.journal),
            "evidence_status": "unverified_until_original_post_review",
        })
        return 0
    if args.action == "wechat-candidates":
        _emit({
            "ok": True, "operation": "journal-watch",
            **candidate_queue(db_path, args.journal, queue_status=args.queue_status,
                              limit=args.limit, offset=args.offset),
            "network_queries": 0,
        })
        return 0
    if args.action == "wechat-add-candidate":
        if not all((args.journal, args.evidence_url, args.source_url)):
            raise ValueError("wechat-add-candidate requires journal, evidence URL and source URL")
        candidate = add_candidate(
            db_path, args.journal, args.evidence_url, args.source_url,
            catalog_path=catalog_path,
        )
        _emit({"ok": True, "operation": "journal-watch", "candidate": candidate})
        return 0
    if args.action in {"wechat-block", "wechat-dismiss"}:
        if not args.journal or not args.evidence_url:
            raise ValueError(f"{args.action} requires --journal and --evidence-url")
        candidate = mark_candidate(
            db_path, args.journal, args.evidence_url,
            status="blocked" if args.action == "wechat-block" else "dismissed",
            note=args.reason,
        )
        _emit({"ok": True, "operation": "journal-watch", "candidate": candidate})
        return 0
    if args.action == "wechat-review":
        if not all((args.journal, args.year, args.issue, args.evidence_url)):
            raise ValueError("wechat-review requires journal, year, issue and candidate URL")
        if not args.confirm_evidence:
            raise ValueError(
                "wechat-review requires --confirm-evidence after reading the original post"
            )
        journal = next(
            (item for item in load_catalog(catalog_path) if item.id == args.journal), None,
        )
        if journal is None or journal.wechat_account is None:
            raise ValueError("journal has no registered WeChat account")
        if journal.wechat_identity_status == "candidate" and not args.confirm_account_identity:
            raise ValueError("candidate account requires --confirm-account-identity")
        evidence_url = normalize_post_url(args.evidence_url)
        if evidence_url is None:
            raise ValueError("invalid WeChat post URL")
        issue = new_observation(
            args.journal, args.year, args.issue, evidence_url, "official-wechat",
            label_month=args.label_month, issue_published_on=args.issue_published_on,
            announcement_on=args.announcement_on, status="reviewed",
            catalog_path=catalog_path,
        )
        reviewed = review_candidate_issue(
            db_path, issue,
            note=args.reason or "original post and account identity inspected in session",
            confirmed=True,
            catalog_path=catalog_path,
            account_display_name=args.account_name, toc_complete=args.toc_complete,
        )
        _emit({
            "ok": True, "operation": "journal-watch", "issue": asdict(issue),
            "candidate": reviewed,
        })
        return 0
    if args.action == "catalog":
        journals = catalog_as_dicts(catalog_path)
        for journal in journals:
            journal["toc_collection"] = (
                "automatic" if journal["id"] in SUPPORTED_PUBLISHER_TOCS else "manual"
            )
        _emit({"ok": True, "operation": "journal-watch", "journals": journals})
        return 0
    if args.action == "list":
        _emit(
            {
                "ok": True,
                "operation": "journal-watch",
                "issues": [asdict(issue) for issue in list_issues(db_path)],
            }
        )
        return 0
    if args.action == "pending":
        _emit(
            {
                "ok": True,
                "operation": "journal-watch",
                "pending": [
                    asdict(issue) for issue in list_issues(db_path) if issue.status == "pending"
                ],
            }
        )
        return 0
    if args.action == "review":
        if not all((args.journal, args.year, args.issue, args.evidence_url)):
            raise ValueError("review requires journal, year, issue and exact evidence URL")
        if not args.confirm_evidence:
            raise ValueError("review requires --confirm-evidence after inspecting the source")
        journal = next(
            (item for item in load_catalog(catalog_path) if item.id == args.journal), None,
        )
        if (journal is not None and journal.wechat_identity_status == "candidate"
                and not args.confirm_account_identity):
            raise ValueError("candidate account requires --confirm-account-identity")
        reviewed = review_observed_issue(
            db_path,
            args.journal,
            args.year,
            args.issue,
            args.evidence_url,
            label_month=args.label_month,
            issue_published_on=args.issue_published_on,
            announcement_on=args.announcement_on,
            catalog_path=catalog_path,
        )
        _emit({"ok": True, "operation": "journal-watch", "issue": asdict(reviewed)})
        return 0
    if args.action == "import-toc":
        if not args.input or not args.confirm_evidence:
            raise ValueError("import-toc requires --input and --confirm-evidence")
        result = import_reviewed_toc(
            Path(args.input),
            db_path,
            catalog_path=catalog_path,
        )
        _emit({"ok": True, "operation": "journal-watch", "toc": result})
        return 0
    if args.action == "scan":
        if not args.journal:
            raise ValueError("scan requires --journal")
        result = collect_publisher(
            args.journal, db_path, catalog_path=catalog_path, max_pages=args.max_pages
        )
        _emit({"ok": True, "operation": "journal-watch", "scan": result})
        return 0
    if args.action == "check":
        if not args.journal:
            raise ValueError("check requires --journal")
        key_file = Path(args.key_file) if args.with_wanfang and args.key_file else None
        if args.with_wanfang and key_file is None and Path(args.config).is_file():
            key_file = load_watchlist(Path(args.config)).wanfang.key_file
        result = check_publisher_articles(
            args.journal,
            db_path,
            catalog_path=catalog_path,
            max_checks=args.max_checks,
            min_interval_hours=args.min_interval_hours,
            with_wanfang=args.with_wanfang,
            key_file=key_file,
        )
        _emit({"ok": True, "operation": "journal-watch", "check": result})
        return 0
    if args.action == "run":
        key_file = Path(args.key_file) if args.with_wanfang and args.key_file else None
        if args.with_wanfang and key_file is None and Path(args.config).is_file():
            key_file = load_watchlist(Path(args.config)).wanfang.key_file
        result = run_publisher_cycle(
            db_path,
            catalog_path=catalog_path,
            total_checks=args.max_total_checks,
            checks_per_site=args.max_checks_per_site,
            min_interval_hours=args.min_interval_hours,
            with_wanfang=args.with_wanfang,
            key_file=key_file,
        )
        _emit({"ok": True, "operation": "journal-watch", "cycle": result})
        return 0
    if args.action == "summary":
        _emit(
            {
                "ok": True,
                "operation": "journal-watch",
                "measurements": measurement_summary(db_path, args.journal),
                "observations": observation_summary(db_path, args.journal),
            }
        )
        return 0
    if args.action == "audit":
        if args.articles and not all((args.journal, args.year, args.issue)):
            raise ValueError("article-level audit requires journal, year and issue")
        _emit(
            {
                "ok": True,
                "operation": "journal-watch",
                "issue_coverage": issue_coverage_summary(
                    db_path,
                    journal_id=args.journal,
                    year=args.year,
                    issue=args.issue,
                    include_articles=args.articles,
                ),
            }
        )
        return 0
    if args.action == "classify":
        if not all(
            (
                args.journal,
                args.year,
                args.issue,
                args.title,
                args.article_url,
                args.work_type,
                args.interest,
            )
        ):
            raise ValueError("classify requires exact article, work type and interest decision")
        if not args.confirm_evidence:
            raise ValueError("classify requires --confirm-evidence after source review")
        result = review_publisher_article(
            db_path,
            args.journal,
            args.year,
            args.issue,
            args.title,
            args.article_url,
            work_type=args.work_type,
            interest=args.interest,
            basis_url=args.basis_url,
            catalog_path=catalog_path,
        )
        _emit({"ok": True, "operation": "journal-watch", "article_review": result})
        return 0
    if not all((args.journal, args.year, args.issue, args.evidence_url, args.evidence_kind)):
        raise ValueError("observe requires journal, year, issue, evidence URL and evidence kind")
    if args.status == "reviewed" and not args.confirm_evidence:
        raise ValueError(
            "reviewed observation requires --confirm-evidence after inspecting the source"
        )
    if args.status == "reviewed" and args.evidence_kind == "official-wechat":
        journal = next(
            (item for item in load_catalog(catalog_path) if item.id == args.journal), None,
        )
        if (journal is not None and journal.wechat_identity_status == "candidate"
                and not args.confirm_account_identity):
            raise ValueError("candidate account requires --confirm-account-identity")
    issue = new_observation(
        args.journal,
        args.year,
        args.issue,
        args.evidence_url,
        args.evidence_kind,
        label_month=args.label_month,
        issue_published_on=args.issue_published_on,
        announcement_on=args.announcement_on,
        status=args.status,
        catalog_path=catalog_path,
    )
    record_issue(db_path, issue, catalog_path=catalog_path)
    saved = next(
        item
        for item in list_issues(db_path)
        if item.journal_id == issue.journal_id
        and item.year == issue.year
        and item.issue == issue.issue
        and item.evidence_url == issue.evidence_url
    )
    _emit({"ok": True, "operation": "journal-watch", "issue": asdict(saved)})
    return 0


def _emit_search_progress(stage: str, completed: int, total: int) -> None:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    print(f"[search:{stage}] {completed}/{total}", file=sys.stderr, flush=True)


def _catch_up(args: argparse.Namespace) -> int:
    config = load_watchlist(args.config)
    if not config.storage.state_database.is_file():
        raise ValueError(f"状态库不存在：{config.storage.state_database}；请先运行 pfm baseline。")
    as_of = _parse_instant(args.as_of, "--as-of")
    if as_of is not None and as_of > datetime.now(UTC):
        raise ValueError("--as-of cannot be in the future")
    publisher_terms = tuple(args.publisher_keyword or ())
    publisher_keywords(config, publisher_terms)
    cache_path = _oai_cache_path(config)
    with collect_request_telemetry() as events, ExitStack() as stack:
        state = stack.enter_context(StateStore(config.storage.state_database, preview=args.dry_run))
        oai_cache = (
            None
            if args.no_oai_cache
            else stack.enter_context(
                OAIHarvestCache(cache_path, page_progress=_emit_oai_page_progress)
            )
        )
        schema_backup_created = state.last_schema_backup is not None
        try:
            result = run_weekly_catch_up(
                config,
                state,
                now=as_of,
                dry_run=args.dry_run,
                max_windows=args.max_windows,
                show_recently_changed=args.show_recently_changed,
                publisher_terms=publisher_terms,
                **({"oai_loader": oai_cache.load_window} if oai_cache is not None else {}),
            )
        except CatchUpError as error:
            source_failure = _source_failure_payload(error)
            _emit(
                {
                    "ok": False,
                    "operation": "catch-up",
                    "error_type": type(error.__cause__).__name__,
                    "error": str(error),
                    "failed_window": error.failed_window,
                    "completed_windows": [
                        (item.window_start, item.window_end) for item in error.completed_runs
                    ],
                    "interest_profile_registered": error.profile_snapshot_registered,
                    "schema_backup_created": schema_backup_created,
                    "state_advanced": (
                        (
                            bool(error.completed_runs)
                            or error.profile_snapshot_registered
                            or schema_backup_created
                        )
                        and not args.dry_run
                    ),
                    "retry_safe": True,
                    "network_telemetry": summarize_request_telemetry(events),
                    "oai_cache_path": (None if args.no_oai_cache else str(cache_path.resolve())),
                    **({"source_failure": source_failure} if source_failure is not None else {}),
                }
            )
            return 1

    completed = [
        {
            "run_id": item.run_id,
            "window_start": item.window_start,
            "window_end": item.window_end,
            "report_path": str(item.report_path) if item.report_path else None,
            "stats": item.stats,
            **({"report_markdown": item.report_markdown} if item.dry_run else {}),
        }
        for item in result.completed_runs
    ]
    _emit(
        {
            "ok": True,
            "operation": "catch-up",
            "status": result.plan.status,
            "dry_run": result.dry_run,
            "as_of": result.plan.as_of,
            "latest_due_window": result.plan.latest_due_window,
            "missing_window_count": len(result.plan.missing_windows),
            "completed_windows": completed,
            "interest_profile_registered": result.profile_snapshot_registered,
            "schema_backup_created": schema_backup_created,
            "state_advanced": (
                (bool(completed) or result.profile_snapshot_registered or schema_backup_created)
                and not result.dry_run
            ),
            "network_telemetry": summarize_request_telemetry(
                events,
                circuit_skipped=sum(
                    item.stats.get("bibliographic_source_circuit_skips", 0)
                    for item in result.completed_runs
                ),
            ),
            "oai_cache_path": None if args.no_oai_cache else str(cache_path.resolve()),
        }
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pfm", description="Philosophy Frontier Monitor")
    subparsers = parser.add_subparsers(dest="command", required=True)

    audit = subparsers.add_parser("weekly-audit", help="check stored weekly reports read-only")
    audit.add_argument("--config", default=str(_default_watchlist()))
    audit.add_argument("--run-id", help="restrict the audit to one committed run")
    audit.set_defaults(handler=_weekly_audit)

    journal_watch = subparsers.add_parser(
        "journal-watch",
        help="inspect the curated publisher catalog and record reviewed issue evidence",
    )
    journal_watch.add_argument(
        "action",
        choices=(
            "catalog",
            "wechat-discovery-plan",
            "wechat-discover",
            "wechat-candidates",
            "wechat-add-candidate",
            "wechat-block",
            "wechat-dismiss",
            "wechat-review",
            "list",
            "pending",
            "review",
            "observe",
            "import-toc",
            "scan",
            "check",
            "run",
            "summary",
            "audit",
            "classify",
        ),
    )
    journal_watch.add_argument("--catalog", default=str(CATALOG_PATH))
    journal_watch.add_argument("--db", help="override the observation database beside weekly state")
    journal_watch.add_argument("--input", help="reviewed complete TOC JSON")
    journal_watch.add_argument("--journal")
    journal_watch.add_argument("--year", type=int)
    journal_watch.add_argument("--issue")
    journal_watch.add_argument("--title")
    journal_watch.add_argument("--article-url")
    journal_watch.add_argument("--basis-url")
    journal_watch.add_argument("--work-type", choices=("research", "other", "uncertain"))
    journal_watch.add_argument(
        "--interest", choices=("relevant", "irrelevant", "uncertain", "unreviewed")
    )
    journal_watch.add_argument("--articles", action="store_true")
    journal_watch.add_argument("--evidence-url")
    journal_watch.add_argument("--source-url")
    journal_watch.add_argument(
        "--queue-status", choices=("active", "all", "pending", "blocked", "reviewed", "dismissed"),
        default="active", help="WeChat worklist filter; active includes pending and blocked",
    )
    journal_watch.add_argument(
        "--limit", type=int, default=20, help="WeChat worklist page size (1..100)",
    )
    journal_watch.add_argument("--offset", type=int, default=0, help="WeChat worklist page offset")
    journal_watch.add_argument(
        "--account-name", help="account display name read on the original post",
    )
    journal_watch.add_argument(
        "--toc-complete", action="store_true",
        help="attest that the complete original TOC was read",
    )
    journal_watch.add_argument(
        "--evidence-kind", choices=("journal-site", "publisher-site", "official-wechat")
    )
    journal_watch.add_argument("--label-month")
    journal_watch.add_argument("--issue-published-on")
    journal_watch.add_argument("--announcement-on")
    journal_watch.add_argument("--status", choices=("pending", "reviewed"), default="pending")
    journal_watch.add_argument("--confirm-evidence", action="store_true")
    journal_watch.add_argument("--confirm-account-identity", action="store_true")
    journal_watch.add_argument("--reason")
    journal_watch.add_argument("--max-pages", type=int, default=3)
    journal_watch.add_argument("--max-checks", type=int, default=5)
    journal_watch.add_argument("--min-interval-hours", type=int, default=24)
    journal_watch.add_argument("--max-total-checks", type=int, default=0)
    journal_watch.add_argument("--max-checks-per-site", type=int, default=2)
    journal_watch.add_argument(
        "--with-wanfang",
        action="store_true",
        help="also query Wanfang for each checked article; off by default",
    )
    journal_watch.add_argument("--key-file")
    journal_watch.add_argument("--config", default="config/watchlist.yaml")
    journal_watch.add_argument(
        "--timezone", help="user IANA timezone for WeChat discovery (overrides watchlist)",
    )
    journal_watch.set_defaults(handler=_journal_watch)

    doctor = subparsers.add_parser("doctor", help="validate the local project and optional feed")
    doctor.add_argument("--taxonomy", default=str(_default_fixture()))
    doctor.add_argument(
        "--live",
        action="store_true",
        help="run read-only DNS, TLS, HTTP and response-contract checks for runtime sources",
    )
    doctor.add_argument(
        "--source",
        action="append",
        choices=("philpapers", "philarchive", "openalex", "crossref"),
        help="with --live, limit checks to this source; repeat for several sources",
    )
    doctor.add_argument(
        "--expected-openalex-requests",
        type=int,
        default=0,
        help=(
            "compare an explicit request estimate with a returned OpenAlex remaining-budget header"
        ),
    )
    doctor.add_argument("--category-url", default="https://philpapers.org/browse/plato-theaetetus")
    doctor.add_argument(
        "--feeds-config",
        help="with --live, read each configured PhilPapers feed without reporting private URLs",
    )
    doctor.set_defaults(handler=_doctor)

    profile = subparsers.add_parser("profile", help="map research text to verified categories")
    research_input = profile.add_mutually_exclusive_group(required=True)
    research_input.add_argument("--research")
    research_input.add_argument(
        "--research-file", help="UTF-8 text file; recommended for Chinese text on older consoles"
    )
    profile.add_argument("--taxonomy", default=str(_default_fixture()))
    profile.set_defaults(handler=_profile)

    scope_estimate = subparsers.add_parser(
        "scope-estimate",
        help="estimate feed breadth and resource implications before expanding interests",
    )
    scope_estimate.add_argument(
        "--category-id",
        action="append",
        required=True,
        help="verified PhilPapers category ID; repeat to estimate several additions",
    )
    scope_estimate.add_argument(
        "--include-descendants",
        action="store_true",
        help="expand every requested category to all active descendants",
    )
    scope_estimate.add_argument(
        "--config",
        default=str(_default_watchlist()),
        help="existing watchlist used only to calculate the net addition",
    )
    scope_estimate.add_argument(
        "--taxonomy",
        help="taxonomy snapshot; defaults to taxonomy.path from an existing config",
    )
    scope_estimate.set_defaults(handler=_scope_estimate)

    feed = subparsers.add_parser("feed", help="discover and optionally read a category RSS feed")
    feed.add_argument("--category-url", required=True)
    feed.add_argument("--fetch", action="store_true")
    feed.add_argument("--sample", type=int, default=1)
    feed.set_defaults(handler=_feed)

    taxonomy_fetch = subparsers.add_parser(
        "taxonomy-fetch",
        help="fetch and validate the authenticated full PhilPapers taxonomy",
    )
    taxonomy_fetch.add_argument(
        "--output-directory",
        default=str(_default_taxonomy_directory()),
        help="private ignored directory for the normalized snapshot",
    )
    taxonomy_fetch.add_argument(
        "--credential-file",
        default=str(_default_credential_file()),
        help="private ignored credential file; environment variables take precedence",
    )
    taxonomy_fetch.set_defaults(handler=_taxonomy_fetch)

    taxonomy_import = subparsers.add_parser(
        "taxonomy-import",
        help="validate and import an official JSON file downloaded in a browser",
    )
    taxonomy_import.add_argument("--input", required=True)
    taxonomy_import.add_argument(
        "--output-directory",
        default=str(_default_taxonomy_directory()),
        help="private ignored directory for the normalized snapshot",
    )
    taxonomy_import.set_defaults(handler=_taxonomy_import)

    taxonomy_audit = subparsers.add_parser(
        "taxonomy-audit",
        help="compare verified taxonomy snapshots and report watchlist impact without mutation",
    )
    taxonomy_audit.add_argument("--old", required=True)
    taxonomy_audit.add_argument("--new", required=True)
    taxonomy_audit.add_argument("--config", default=str(_default_watchlist()))
    taxonomy_audit.add_argument(
        "--allow-development-fixture",
        action="store_true",
        help="tests only; production audits require two complete taxonomy snapshots",
    )
    taxonomy_audit.set_defaults(handler=_taxonomy_audit)

    release_check = subparsers.add_parser(
        "release-check",
        help="audit public-release privacy and packaging readiness without mutation",
    )
    release_check.add_argument(
        "--project-root",
        default=str(_project_root()),
        help="project directory whose prospective public surface will be checked",
    )
    release_check.add_argument(
        "--private-config",
        help=(
            "optional local watchlist used only to detect exact profile duplication; "
            "values are never emitted"
        ),
    )
    release_check.set_defaults(handler=_release_check)

    oai_cache = subparsers.add_parser(
        "oai-cache",
        help="inspect or prune the private recoverable OAI harvest cache",
    )
    oai_cache_actions = oai_cache.add_subparsers(dest="oai_cache_action", required=True)
    oai_cache_status = oai_cache_actions.add_parser(
        "status",
        help="show count-only coverage, size and interrupted-session state",
    )
    oai_cache_status.add_argument("--config", default=str(_default_watchlist()))
    oai_cache_status.set_defaults(handler=_oai_cache_status)
    oai_cache_prune = oai_cache_actions.add_parser(
        "prune",
        help="delete rebuildable OAI cache data older than an explicit UTC cutoff",
    )
    oai_cache_prune.add_argument("--config", default=str(_default_watchlist()))
    oai_cache_prune.add_argument(
        "--before",
        required=True,
        help="timezone-aware ISO 8601 cutoff; older cache data becomes a future fetch gap",
    )
    oai_cache_prune.add_argument(
        "--confirm",
        action="store_true",
        help="confirm deletion of rebuildable cache data; weekly state remains untouched",
    )
    oai_cache_prune.set_defaults(handler=_oai_cache_prune)

    onboarding_status = subparsers.add_parser(
        "onboarding-status",
        help="report first-dialogue setup needs without printing private profile content",
    )
    onboarding_status.add_argument("--config", default=str(_default_watchlist()))
    onboarding_status.set_defaults(handler=_onboarding_status)

    baseline = subparsers.add_parser(
        "baseline",
        help="record current category-feed contents as pre-existing history",
    )
    baseline.add_argument("--config", default=str(_default_watchlist()))
    baseline.add_argument(
        "--allow-development-fixture",
        action="store_true",
        help=(
            "development only; write a fixture baseline that can support later dry runs, "
            "never a live weekly run"
        ),
    )
    baseline.set_defaults(handler=_baseline)

    weekly = subparsers.add_parser(
        "weekly-run",
        help="collect new feed records, check old-work evidence, and render a weekly report",
    )
    weekly.add_argument("--config", default=str(_default_watchlist()))
    weekly.add_argument(
        "--type-reviews",
        help="private JSON decisions bound to inspected source-type evidence",
    )
    weekly.add_argument(
        "--identity-reviews",
        help="private pair-specific decisions bound to external bibliography evidence",
    )
    weekly.add_argument(
        "--review-queue-file",
        help="write all human-review candidates to an ignored private JSON file",
    )
    weekly.add_argument("--dry-run", action="store_true")
    weekly.add_argument("--window-start")
    weekly.add_argument("--window-end")
    weekly.add_argument(
        "--no-oai-cache",
        action="store_true",
        help="disable the private cross-run OAI harvest cache",
    )
    weekly.add_argument(
        "--show-recently-changed",
        action="store_true",
        help="render the recently-changed section expanded instead of collapsed by default",
    )
    weekly.set_defaults(handler=_weekly_run)

    pull_now = subparsers.add_parser(
        "pull-now",
        help="immediately verify and report matching papers from a rolling recent window",
    )
    pull_now.add_argument("--config", default=str(_default_watchlist()))
    pull_now.add_argument(
        "--as-of",
        help="timezone-aware window end; exact review follow-up also needs --review-queue-input",
    )
    pull_now.add_argument(
        "--type-reviews",
        help="private JSON decisions bound to inspected source-type evidence",
    )
    pull_now.add_argument(
        "--identity-reviews",
        help="private pair-specific decisions bound to external bibliography evidence",
    )
    pull_now.add_argument(
        "--review-queue-file",
        help="write all human-review candidates to an ignored private JSON file",
    )
    pull_now.add_argument(
        "--review-queue-input",
        help="reuse the first pass's private feed inventory for an exact-window follow-up",
    )
    pull_now.add_argument(
        "--days",
        type=int,
        default=7,
        help="rolling local-time lookback window; allowed range 1-31 days",
    )
    pull_now.add_argument(
        "--max-candidates",
        type=int,
        default=1000,
        help="stop before bibliographic lookups when the candidate set exceeds this limit",
    )
    pull_now.add_argument(
        "--max-fallback-candidates",
        type=int,
        default=300,
        help=(
            "maximum candidates that may require remote individual old-work lookups after "
            "DOI/title batches; the higher default aims to finish all non-quarantined candidates "
            "on a first pull, while fresh-cache candidates do not consume slots"
        ),
    )
    pull_now.add_argument(
        "--allow-development-fixture",
        action="store_true",
        help="development only; production pulls require a complete taxonomy snapshot",
    )
    pull_now.add_argument(
        "--no-bibliography-cache",
        action="store_true",
        help=(
            "disable the separate private exact-lookup cache; does not change weekly "
            "notification or checkpoint state"
        ),
    )
    pull_now.add_argument(
        "--no-oai-cache",
        action="store_true",
        help="disable the private cross-run OAI harvest cache",
    )
    pull_now.add_argument(
        "--report-delivery",
        choices=("inline", "file"),
        default="inline",
        help=(
            "inline returns full Markdown in JSON; file writes the full report to the private "
            "report directory and returns only its path and statistics"
        ),
    )
    pull_now.add_argument(
        "--show-recently-changed",
        action="store_true",
        help=(
            "render the recently-changed section expanded instead of collapsed by default; "
            "useful before conversion to Word or PowerPoint"
        ),
    )
    pull_now.set_defaults(handler=_pull_now)

    search = subparsers.add_parser(
        "search",
        help="search existing papers by configured interests with optional citation data",
    )
    search.add_argument("--config", default=str(_default_watchlist()))
    search.add_argument(
        "--category", action="append", help="temporarily select an active category ID"
    )
    search.add_argument("--match", choices=("any", "all"), default="any")
    search.add_argument("--year-from", type=int)
    search.add_argument("--year-to", type=int)
    search.add_argument(
        "--work-type", action="append", choices=sorted(SUPPORTED_CANONICAL_WORK_TYPES)
    )
    search.add_argument(
        "--limit", type=int, help="result limit (default: all without year bounds, otherwise 20)"
    )
    search.add_argument("--offset", type=int, default=0)
    search.add_argument("--max-candidates", type=int, default=1000)
    search.add_argument("--max-fallbacks", type=int, default=100)
    search.add_argument(
        "--review-queue-file",
        help="write unresolved and confirmed type evidence in the private state directory",
    )
    search.add_argument(
        "--type-reviews", help="read private evidence-bound document-review decisions"
    )
    search.add_argument(
        "--bibliographic-reviews",
        help="read private publisher-checked DOI, author, and publication-year decisions",
    )
    search.add_argument(
        "--identity-reviews",
        help="read private pair-specific external bibliography decisions",
    )
    search.set_defaults(handler=_search)

    catch_up = subparsers.add_parser(
        "catch-up",
        help="detect and run every due missing weekly window in chronological order",
    )
    catch_up.add_argument("--config", default=str(_default_watchlist()))
    catch_up.add_argument("--dry-run", action="store_true")
    catch_up.add_argument(
        "--as-of",
        help="diagnostic ISO 8601 time; normal scheduled runs use the current time",
    )
    catch_up.add_argument(
        "--max-windows",
        type=int,
        default=8,
        help="fail before collection when more missing windows require review",
    )
    catch_up.add_argument(
        "--no-oai-cache",
        action="store_true",
        help="disable the private cross-run OAI harvest cache",
    )
    catch_up.add_argument(
        "--show-recently-changed",
        action="store_true",
        help="render the recently-changed section expanded instead of collapsed by default",
    )
    catch_up.set_defaults(handler=_catch_up)
    for mode in (weekly, pull_now, search, catch_up):
        mode.add_argument(
            "--publisher-keyword",
            action="append",
            help="search publisher titles, keywords and abstracts; repeat for alternatives",
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (OSError, RuntimeError, ValueError) as error:
        source_failure = _source_failure_payload(error)
        payload = {
            "ok": False,
            "operation": args.command,
            "error_type": type(error).__name__,
            "error": str(error),
            "state_advanced": False,
        }
        if source_failure is not None:
            payload["source_failure"] = source_failure
        _emit(payload)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
