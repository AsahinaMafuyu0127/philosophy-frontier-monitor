---
name: philosophy-frontier-monitor
description: Map philosophy research interests to verified PhilPapers categories, search existing papers with available citation counts, and maintain bilingual weekly or on-demand reports with Chinese journal discovery. Use for interest-based philosophy paper search, monitoring, configuration, and scheduling. Do not use for judging scholarly quality or searching books, chapters, or general bibliographies.
---

# Philosophy Frontier Monitor

Use this skill to search existing philosophy papers and maintain a transparent,
category-based watchlist for newly published papers. The researcher judges
scholarly quality and importance; available citation counts only order search results.

## Keep interpretation and decisions with the researcher

Report bibliographic facts, source links, coverage gaps and the rule that admitted or
withheld each record. Leave interpretation of a paper, its significance, its relation to
the researcher's argument and reading priorities to the researcher. Never infer a
scholarly endorsement from a category, a keyword match or a citation count.
Apply documented mechanical checks and existing confirmed decisions. For a disputed
identity, type or year, collect the conflicting fields and primary sources side by side.
Only record a new manual decision after the researcher confirms it. Leave undecided
items pending and continue the rest of the run without waiting for a response.

For an existing weekly report, use `pfm weekly-audit --run-id <id>` to compare the
file with its committed digest and inspect recorded counts. Preserve edited reports.
A missing legacy digest cannot establish a match. Use `journal_coverage_gaps` in the
audit or private queues to locate gaps. Check the corresponding source pages and
report missing fields without filling them by inference. Never sum overlapping gaps.

## Choose the requested mode

- **Search existing papers by interests or tags:** read
  [paper-search.md](references/paper-search.md) and use `pfm search`. Reuse the
  private confirmed interest configuration. Search has no new-publication gate,
  baseline requirement, or weekly catch-up side effect. Existing interests are
  enough; do not block search on an optional public-account onboarding decision.
  Only supported paper forms may enter results. Missing citation data must not
  remove a verified paper or be represented as zero.
  With year bounds, exclude records without a feed year hint before bibliographic
  lookups unless an exact, publisher-checked `--bibliographic-reviews` entry
  supplies the publication year. A `--type-reviews` entry alone never bypasses
  this date gate. The private search review queue lists these records as
  `year_review_pending`, with their source URL, title, and author; inspect
  accessible records and save only researcher-confirmed bibliography decisions before
  rerunning. Without year bounds, include all verified matching papers even when
  feed dates, year hints, or publication dates are missing; do not impose the
  default yearly-result page size or invent a recent-year window. In user
  reports, mention unresolved paper types or bibliographic identities without
  counts. Follow the individual document-review process in
  [work-type-policy.md](references/work-type-policy.md) for conflicting, unknown,
  and apparently clear but suspect source types: generate a private queue,
  inspect each accessible work, save confirmed decisions with their evidence, and rerun
  the same filters with `--type-reviews`. Confirmed results also appear in the
  private queue so an original publisher's editorial label can correct an
  OpenAlex article label. A type decision alone never establishes a DOI, year,
  or author: use the separate publisher-checked `--bibliographic-reviews` path
  in [paper-search.md](references/paper-search.md) for those facts. When a
  lookup fails, identify the result as partial rather than complete.
  Do not raise search budgets or broaden the user's category/year scope to resolve them.
- **Monitor new papers:** follow the onboarding and monitoring workflow below.
  `pull-now` remains a recent-paper request, separate from historical search.

For Chinese-journal source expansion, read
[chinese-source-expansion.md](references/chinese-source-expansion.md). When the
question concerns a journal in [official-journals.yaml](config/official-journals.yaml),
start with its editorial or publisher channel and a verified official announcement
for issue and date evidence. A verified journal account's original WeChat post is
publisher-origin issue evidence; use journal-specific timing comparisons to decide
which channel to check first, while continuing the publisher-site scan. Do not infer
universal WeChat priority from one journal or treat a search snippet or verification
page as an inspected post. See the [same-issue timing comparison](references/chinese-journal-wechat-timing.md).
CNKI Space discovery is on by default. During setup or a confirmed feed change,
derive conventional Chinese topic, author, or work names from each verified
feed label. Record them as `chinese_terms` on that feed in the private watchlist.
The query planner gives active feeds a seed term before adding variants and legacy
whole-profile terms. A feed without a Chinese term falls back to its public
category label. Explain gaps when only the label is available or the term budget
omits part of the scope. These search terms discover candidates and do not add
new categories, transmit the research description, or establish relevance by themselves.

Before each scheduled or requested weekly report through this Skill, run
`pfm journal-watch run --config config/watchlist.yaml` to refresh the supported
publisher catalogues. Keep the normal zero per-article database-check budget.
Check the per-site outcomes and use `journal-watch pending` with the same
configuration to review exact new source pages for dates. Then check the official
WeChat channel as below and prepare the CNKI and catalogue date review before
submitting the weekly report once. Look up relevant current issues or topics
in public search for accounts with no useful linked candidate. A missing link
or a blocked source is a coverage gap. Include the site and WeChat results in
the coverage summary accompanying both languages. The `pfm` report commands
read the collected and reviewed publisher evidence from the local observation store.

For `search`, `pull-now`, or a weekly report invoked **through this Skill**, read
[wechat-public-discovery.md](references/wechat-public-discovery.md) and run
`pfm journal-watch wechat-discovery-plan`, `wechat-discover`, and
`wechat-candidates` before the requested mode. Use the same `--config` for the
discovery, candidate review, and catalogue import. Pass an explicitly selected user
timezone to `wechat-discover --timezone IANA_ZONE`; otherwise, if the session
supplies the user's current timezone, pass that. If neither is available, use
the user's configured watchlist timezone, then the local OS timezone. The
discovery command reserves a journal's user-local daily scan in the Git-ignored
database before requesting
its one registered publisher HTTPS page; an interrupted or concurrent call
cannot trigger another request that day. It adds direct WeChat links to a
candidate queue. Read `new_candidates` and state counts from the discovery
output first; repeated links are not new candidates. Then use the default
`wechat-candidates` active worklist (20 rows) and `--journal`, `--queue-status`,
`--limit`, and `--offset` as needed. Long-blocked posts and legacy blocks with
unknown start dates appear before pending posts; preserve their reasons and
discovery sources. Reviewed and dismissed posts require an explicit status
filter to appear. For relevant journals, search public pages in the session for
posts the publisher page did not link, queue an
exact post with `wechat-add-candidate` and its source URL, then inspect the
original post in the browser. Use `wechat-review` only after checking account
identity, full visible text, issue and stated date. Supply the observed
`--account-name`, `--announcement-on`, `--toc-complete`, and `--confirm-evidence`;
an account marked `candidate` also needs `--confirm-account-identity`. The
structured review details, issue evidence, and queue status are written in one
transaction. Missing details in old reviewed rows remain unknown. Blocking or
dismissing requires a nonempty `--reason`. Blocked and incorrect links retain their
queue status. Do not ask the user for a post URL as a prerequisite. Then run the
requested mode. If discovery or full-text review is blocked, continue and report
the coverage gap. A local scheduled CLI run may discover publisher-page links,
but cannot perform browser-assisted original-post review.
`pfm journal-watch catalog` lists the monitored
channels; `pfm journal-watch list` shows locally recorded issue evidence.
All three report modes also search the complete publisher catalogues already in
the local observation store. For a request with explicit keywords or a topic, pass
each requested term with `--publisher-keyword`. Regular runs use the same
feed-based query terms as CNKI Space. Report the matched field and the source link. The same
catalogue entry remains findable without a CNKI result. Follow the publication
date rules in [publisher-article-observation.md](references/publisher-article-observation.md).
The date-preparation script also exposes `publisher_date_reviews`, including
when CNKI returns no record. Pass the same `--publisher-keyword` options to it.
Use the exact publisher article or catalogue link to review its issue date, then
run the requested mode once.
CNKI Space and publisher catalogue discovery report Chinese leads in their own
sections. Review promising hits against the title, abstract, or original text
for topic and work type, and verify the date evidence before describing recent
publication. Explain coverage in terms of the sources and records actually read.
`pfm journal-watch run` scans all currently verified publisher
directories without article cross-checks by default. An explicit
`--max-total-checks` above zero starts bounded repeat checks;
`pfm journal-watch pending` lists automatically observed issues awaiting human
source review. After opening the exact publisher URL and checking its stated
month or announcement date, use `pfm journal-watch review` with that URL,
explicit date fields, and `--confirm-evidence`. A parsed publisher announcement
date alone remains pending until this review. Preserve the first observation;
later scans cannot downgrade it. If a different official page supplies the
date, record that page as separate evidence instead of attributing it to the
directory URL.
`journal-watch observe --status reviewed` also requires `--confirm-evidence` after
opening that exact original source. The flag records a human attestation; it cannot
automatically verify a WeChat account or full text.
`pfm journal-watch summary`
reports source-specific first hits and censored non-hits from the ignored local
store. Nine automated channels are a verified subset of the catalog; one
reads a bounded publisher-hosted PDF table of contents in memory;
unautomated journals cannot be assumed to lack new issues.
`pfm journal-watch catalog` marks each channel's TOC collection as
`automatic` or `manual`; the per-site reasons for manual status are in the
publisher observation reference.
`pfm journal-watch audit` reports per-issue publisher-record denominators,
human-reviewed research-paper and interest counts, and source query status.
Research and interest denominators remain unknown while any required manual
decision is unreviewed or uncertain. Source-specific research visibility needs
a scoped complete hit or miss for every reviewed research article in that issue;
failed, truncated, and unchecked queries remain unresolved.
`--articles` requires one exact journal/year/issue and shows each query's
fetched and reported page scope. The `classify` action records an exact
article URL and a manually checked type/interest decision in the ignored
local store; never infer these from a journal title or keyword. A complete
publisher TOC count is not a count of research papers or interested papers,
and a small sample of CNKI hits does not prove database-wide recall.
Multiweek source-arrival measurements are optional maintainer work. Ordinary
discovery uses the current catalogues without waiting for a measurement baseline.
`journal-watch check` or a `run` with a per-article budget checks CNKI.
Wanfang article cross-checks require explicit `--with-wanfang`. The ordinary
watchlist's `sources.wanfang.enabled` also defaults to false and is independent
of the journal-watch option. A private opt-in must not be copied into public
defaults or assumed for another user.
Only `reviewed` observations enter search, pull-now, or weekly issue leads.
When an official WeChat TOC appears before the registered website, open the exact
post in a browser and verify the account, issue label, any explicit month on the
cover, announcement date, and the complete title/author list. A command-line
HTTP redirect to a WeChat challenge is a source access failure, not an empty TOC;
do not automate challenge completion or infer a month from the issue number.
Record the issue with `journal-watch observe --evidence-kind official-wechat`
and the separately verified `--label-month` / `--announcement-on` fields.
For a complete browser-reviewed TOC, keep a minimal JSON file outside Git with
`journal`, `year`, `issue`, `source_url`, matching date fields,
`complete_toc: true`, `article_count`, and `articles` containing `title`
and `author`. Each entry may include `abstract` and `keywords` explicitly read for
that paper in the original post. Then use `journal-watch import-toc --input <file>
--confirm-evidence`. The importer requires an already reviewed issue with the
same URL and date evidence. It saves local publisher leads and a complete-TOC
audit denominator, but does not classify paper type, interest, institutional
affiliation, or first publication day. This is a browser-assisted path for a
known official post, not an unattended feed of an account's future posts.
Weekly reports and on-demand pulls show reviewed publisher issues in the window
of their first local review, even when the labelled issue month is earlier or
unknown. Label this as first reviewed locally, never as issued or published in
that window; retain the announcement date and issue month separately. A month
label alone must not repeat the same issue in every week of that month.
Treat an official WeChat posting date as an announcement date, not a journal
publication date, and never infer a month from monthly frequency plus issue number.
CNKI Space and Wanfang supplement publisher discovery and bibliography checks.
When the
private watchlist enables `sources.cnki_space`, `search`, `pull-now`, and
`weekly-run` perform bounded CNKI Space metadata discovery using the public
search method documented by the third-party cnki-search MCP. Its candidates and
issue observations remain separate from verified PhilPapers matches. For both
`weekly-run` and `pull-now`, show CNKI article/issue metadata candidates only when a
reviewed publisher issue/article page or the database source supports a publication
month overlapping the respective window. This also applies to the first weekly
baseline. The separate publisher issue observation section follows first local
review time and does not claim article publication in the window.
Disclose blocked or truncated searches, and do not present this limited source
as the complete CNKI KNS collection. Withhold
year-only or issue-number-only leads from that section, disclose their count,
and do not infer that zero displayed leads means no recent Chinese papers.
The month label is not an article's verified first-publication day; leave
broader historical discovery to an explicit `search` request.
Weekly reports put Chinese publisher, CNKI, and Wanfang sections before the
PhilPapers paper sections in both language versions. All three modes share the
same publisher-date evidence. Before weekly, immediate, or historical discovery
with CNKI enabled, use `.venv/Scripts/python.exe scripts/prepare_weekly_cnki.py
--config config/watchlist.yaml` for a bounded, read-only candidate list. Weekly is
the default. Use `--mode pull-now --days N` for the same immediate window, or
`--mode search` with the same `--year-from`, `--year-to`, and repeated
`--category` options as the final historical search. Keep the scope aligned with the final
command. When CNKI
lacks dates, follow the article to its publisher's official article or issue page
and verify the same title, authors, journal, year, and issue. Save explicit
`issue_label_month` (YYYY-MM) or `publication_date` (YYYY-MM-DD) with its URL and
timezone-aware review time in the private reviewed-evidence file. These optional
fields require a journal article/issue source, not a catalog record. An announcement,
page-update date, issue number, or frequency is insufficient. Missing or conflicting
months remain in coverage counts, without article titles in weekly or immediate
lists. Historical `search` retains candidates within the requested year scope,
explicitly marking unknown or conflicting months rather than calling them recent.
Both structured search results and Markdown show publisher dates and source URLs;
a month-only source stays month-only. Then run the requested `pull-now` or `search`,
or the regular weekly `catch-up` once. Do not rerun a committed successful window to correct
its presentation; preserve an original private report and amend the saved report
without changing committed checkpoints or notification history. The work-type
conflict review below uses an uncommitted first pass and an exact-window follow-up.
A formerly monthless CNKI observation remains eligible after later date corroboration.
An optional Git-ignored `sources.cnki_space.reviewed_evidence` file holds
manually checked journal or catalog bibliographies. The source page must support
the stated title, authors, journal, year, issue, and any publication-time China
affiliation. The report may label those particular fields corroborated while
keeping the record out of confirmed-new-paper totals. Exact bibliography overlap
with a PhilPapers record inspected in the same run is a review aid, not an
automatic cross-source merge or evidence of complete PhilPapers coverage.
If the private watchlist enables `sources.wanfang`, bounded calls to the
subscribed AI HUB Query endpoint check CNKI leads against Wanfang Chinese
journal metadata. Read the AppKey only from `WFDATA_APP_KEY` in the local
process environment or the configured Git-ignored `key_file`.
When `sources.wanfang.discover` is also true, use the same subscribed Query
endpoint for independently discovered Chinese-journal metadata in all three
modes. Keep its term and page limits, report truncation, and separate these
leads from verified papers. In `pull-now`, display only a source-labelled
publication month overlapping the rolling window; reject year-only and
January-first placeholder dates as insufficient month evidence. The source
date may describe an issue and never by itself proves first publication.
Weekly discovery first creates a bounded record-ID baseline; later reports
show only previously unseen IDs in the eligible window. The private subscription
may have trial quota, so do not silently increase discovery limits.
An absent key, a failed query, incomplete pagination, or no same-title result
must be disclosed and must never become an absence claim. Matching bibliography
does not establish a first publication date or confirmed interest-category match.

For an explicit search, do not execute the monitoring workflow's automatic
catch-up instruction. Search does not change subscriptions, weekly state, or caches.

## Completed weekly windows

Both a weekly preview and a committed weekly run require a window that has ended
at execution time. The default selects the latest completed week; it does not
search for an uncommitted window. If that week already succeeded, inspect the
existing report or verify duplicate rejection. Wait for the next complete week;
never move the boundary into the future to obtain a fresh acceptance run.
`pull-now` keeps its rolling window ending at the request instant; historical
search keeps its independent bibliography-year filters.

For weekly acceptance, save execution timestamps, report bytes, and logical
SQLite content summaries before and after submission and duplicate rejection.
Equal table counts do not prove unchanged records. Formal runs cannot use
`--review-queue-file`; generate a preview queue with `--dry-run`, and audit the
formal result without attaching that earlier queue. A zero-result run tests
window submission, but does not exercise nonzero notification writes.

## Installation and runtime root

For installation, environment setup, or first deployment, read
[installation.md](references/installation.md) or its English version,
[installation.en.md](references/installation.en.md). Treat the directory containing
this `SKILL.md` as the skill root. Run the platform-specific `pfm` executable
from that root (`.venv\\Scripts\\pfm.exe` on Windows or `.venv/bin/pfm` on
macOS/Linux); do not assume the user's current working directory is the skill
root. If the virtual environment is absent, guide the user through `uv sync`
and `pfm doctor` before any live run. Do not overwrite an existing private
watchlist, state database, taxonomy snapshot, or report while installing or
updating.

For an English command-oriented workflow after installation, read
[usage.en.md](references/usage.en.md).

## First-dialogue onboarding

At the first substantive interaction, run the read-only `pfm onboarding-status`
against the private watchlist when available, then follow
[first-dialogue-onboarding.md](references/first-dialogue-onboarding.md). If no
private profile exists, the same reply must tell the user that monitoring needs
their natural-language research direction and ask them to provide it. It must
also separately ask whether they want to provide a PhilPapers or PhilPeople
public profile URL and authorize read-only use of publicly displayed
self-declared interests. This applies whether the user asks how the skill works
or directly asks to create a scheduled report.

Account evidence is optional. State that declining or deferring does not reduce
the text-only monitoring workflow. Never ask for a password, cookie, session
token, recovery code, or API key, and never treat taxonomy credentials as
account authorization. A general yes to public-profile inspection does not
authorize public bibliographies, reading lists, or My Works; explain and obtain
the relevant explicit scope before reading each of those sources.

Do not repeat completed onboarding on later conversations. A legacy profile
already supplies the research direction, so ask only for the missing account
decision. Persist the eventual decision and scopes only in the Git-ignored
private watchlist. Do not create a user-specific production subscription,
baseline, or scheduler until the research direction has been mapped to real
taxonomy categories and the user has confirmed the active set. Refusal of
account access is not a reason to stop that mapping.

## Required inputs

Obtain or reuse:

- the researcher's natural-language research direction;
- the reporting weekday and local delivery time; detect the timezone as described
  below. Default to Monday at 08:00 only when no schedule has been specified;
- any explicitly requested category exclusions.

Do not require the user to know PhilPapers category names in advance.

### Local time and final scheduling confirmation

Interpret an unqualified time such as "早上八点" as 08:00 in the user's local
timezone. Detect it from the current session's user timezone first; when absent,
read the user's local OS timezone (Windows: `Get-TimeZone`; Linux: `timedatectl
show --property=Timezone --value`; macOS: the `/etc/localtime` zoneinfo target).
An explicit user-selected reporting zone takes precedence. A cloud/container
host's timezone, UI language, or a UTC offset alone does not establish the user's
timezone. Use a valid IANA zone for the watchlist; Windows zone names need a
verified IANA mapping, including daylight-saving rules.

Do not ask for the timezone during interest collection or when the user states
the delivery time. Prepare the schedule, then include the detected zone together
with the weekday and time in the final task-creation confirmation, for example:
"每周一早上 8:00，按检测到的北京时间（Asia/Shanghai）执行。" Reuse an existing
confirmation of that exact schedule; do not add another approval step. If the
user's zone cannot be determined reliably, resolve it in that same final
confirmation, before creating the task. Read
[monitoring-policy.md](references/monitoring-policy.md#52-默认调度与错过运行)
for existing schedules and configuration consistency.

## Workflow

1. Before a production profile or live run, require a complete authenticated
   PhilPapers taxonomy snapshot. If it is absent, direct the user to obtain an
   API ID and API key from PhilPapers. Accept either the local environment
   variables `PHILPAPERS_API_ID` and `PHILPAPERS_API_KEY`, or a labelled private
   credential file under the Git-ignored `var/secrets/` directory, then run
   `pfm taxonomy-fetch`. Never ask the user to paste either value into the
   conversation. If Cloudflare challenges the API client, have the user save
   the same official JSON response in a private browser session and validate it
   with `pfm taxonomy-import`; do not impersonate a browser or reuse cookies to
   bypass the challenge.
   If a selected category page is challenged but its ordinary browser page
   presents an `RSS feed` control, the user may generate the official link there
   and save it as `official_rss_url` beside that category's `url` in the private,
   Git-ignored watchlist. Validate that the link's host, category ID, slug,
   unfiltered scope and RSS parameters match the confirmed category. The official
   page may generate `sort=cat` or `sort=pubYear`; ordering affects which records
   appear first in a bounded feed and does not establish a publication date.
   Historical catch-up uses the private link only for the matching category ID
   and page URL, without storing it in the past profile. This link is an optional
   direct feed entrypoint, not a replacement for the taxonomy or
   a way to solve or bypass a challenge. Never paste its opaque `dg` value into
   public files or logs. If a required category remains challenged and no
   verified link is available, stop the complete `pull-now` or weekly run.
   Before scheduled catch-up, run `pfm doctor --live --source philpapers
   --feeds-config config/watchlist.yaml` to check each configured feed without
   changing state or exposing the private link. A permanent 403 or contract
   failure requires source review before retrying; an upstream link can change
   again despite a successful earlier check.
2. When a new taxonomy snapshot is obtained, retain the old file and run
   `pfm taxonomy-audit` before changing the private watchlist. Read
   [taxonomy-lifecycle.md](references/taxonomy-lifecycle.md). Never infer a
   category migration from name similarity, and never activate a new snapshot
   while the audit is `review_required` or `blocked`.
3. Read [interest-tag-matching.md](references/interest-tag-matching.md) and
   [interest-inference-policy.md](references/interest-inference-policy.md)
   before creating or changing an interest profile.
4. Interpret the research description in adaptive mode. Use limited exploratory
   inference when the description is broad; use minimal inference when it
   already identifies a text, proposition, controversy, comparison, or clear
   exclusions. Do not classify the user as a novice or expert.
5. Keep confirmed categories and reasoned proposals separate. Resolve every
   proposal against the installed taxonomy, explain its relation and likely
   breadth, and ask the user whether to accept, reject, or defer it. A proposal
   never becomes an active feed until the user confirms it.
   Before activating a parent category with descendants, run the read-only
   `pfm scope-estimate` and follow
   [resource-and-scope-warnings.md](references/resource-and-scope-warnings.md).
   Report the expanded and net-new feed counts. An addition of 11 or more feeds
   requires a resource warning and explicit confirmation; an addition above 50
   must also offer narrower child branches. Do not invent an exact token number:
   deterministic taxonomy expansion is local, while API work, report length,
   and model context depend on the later candidate count.
6. Use PhilPapers account evidence only with explicit authorization. Preserve
   the difference between self-declared interests, public bibliographies,
   to-read items, and automatically attributed My Works. Never ask for a
   password or browser cookie.
7. Read [monitoring-policy.md](references/monitoring-policy.md) and
   [date-and-version-semantics.md](references/date-and-version-semantics.md)
   before collecting papers.
   Weekly and on-demand delivery must use the same freshness, old-work,
   republication, bibliographic-identity, supported-work-type, and category-set
   gates. On-demand batching and fallback budgets are performance mechanisms,
   not a separate evidence policy.
8. The public stable contract includes the baseline, weekly run, missed-run
   catch-up, and user-requested `pull-now` workflow. The immediate mode remains
   opt-in, read-only, and resource-bounded: broad profiles and upstream bulk OAI
   metadata changes can still require many requests and substantial private disk
   space. Before every immediate pull, advise the user to keep the state database
   and adjacent caches off a space-constrained Windows `C:` drive when another
   spacious local drive is available. Do not move existing private files without
   authorization. Explain those conditions, and obtain explicit agreement before
   raising either safety limit. Then run `pfm pull-now --config
   config/watchlist.yaml`. This separate, read-only mode has a default window
   of the seven rolling local days ending at the request time;
   `--days` may select 1 through 31 days. It requires a verified production
   taxonomy and configured feeds, but does not require a weekly baseline or
   state database. Read every configured feed, use feed timestamps or an
   in-memory bibliography-year and early-work-status hints to bound and
   prioritize candidates. When `sources.philarchive_oai.enabled` is true,
   use the private cross-run `oai-cache.sqlite3` by default, fetch only uncovered
   intervals, overlap PhilArchive's second-granularity datestamp by one second,
   follow every `resumptionToken`, filter the exact half-open window locally,
   and join only by the shared PhilPapers/PhilArchive `/rec/` key. Persist each
   successful page and its successor token atomically; resume an interrupted
   gap from that checkpoint. If a token has expired or the server returns
   `badResumptionToken`, discard only that gap's staging and restart its original
   window. Register cache coverage only after complete pagination and atomic
   promotion; `--no-oai-cache` may disable it. Use `pfm oai-cache status` for
   count-only inspection. Use `pfm oai-cache prune --before <ISO-8601> --confirm`
   only when the user explicitly asks to remove old cache material.
   Keep the OAI header
   datestamp separate from `dc:date`; it proves a source-record change, never a
   publication date. For feed records lacking both timestamp and year, a
   successful complete OAI harvest may retain only records changed in the
   window. Report the excluded count and the open-access-only coverage limit.
   Do not add paywalled or per-record PhilPapers scraping merely to chase the
   remaining fully undated, non-open records.
   With the default private bibliographic cache enabled, place an OAI stock
   record in the date-evidence-insufficient quarantine set only when it has no
   feed timestamp, no feed or OAI bibliographic year, no DOI, and no explicit
   manuscript, working-paper, preprint, accepted-manuscript, or forthcoming
   type. Store only a namespace-prefixed hash of the PhilPapers source ID plus
   first/last-seen times, refresh membership for at most 365 days, and disclose
   only the current count in an ordinary pull. Do not send these records through
   title or individual bibliographic lookup, the per-run remote-verification
   deferral count, or human review.
   Membership is neither an old-work nor relevance judgment. Automatically
   remove a record and verify it when any excluded signal later appears, and
   disclose that a genuinely new manuscript lacking every signal may be absent.
   Honor `--no-bibliography-cache`; without the private cache, do not pretend the
   persistent set exists.
   If OAI fails, do not use absence as exclusion evidence: retain the wider
   candidate set and disclose the source failure. Before any OpenAlex/Crossref
   batch or fallback,
   recognize only explicit bibliographic-form labels for unsupported reviews
   (`Review of`, `Book Review`, `Rezension`, `Compte rendu`, `Reseña`,
   `Recensione`, `Resenha`, or `书评：`) at the start of the actual title. Mark
   them locally as `book-review` and let the shared supported-work-type gate reject
   them without a retry; do not infer unsupported type from topic, venue,
   writing style, author reputation, or a merely critical argument. Treat
   Crossref and OpenAlex as optional bibliographic
   evidence and old-work detectors, not mandatory gatekeepers. If neither has
   indexed a candidate, a new PhilPapers alert entry may still be emitted as
   `confirmed_source_arrival` after the old-work check completes; preserve its
   PhilPapers record ID, do not invent a publication date, and label the report
   as recent source arrival. Include manuscripts, working papers, preprints,
   author-accepted manuscripts, and forthcoming articles when they satisfy the
   same arrival and old-work rules.
   When Crossref or OpenAlex returns a structured work type, apply
   [references/work-type-policy.md](references/work-type-policy.md). Preserve
   source-specific type evidence, distinguish OpenAlex `book-review` from its
   `review` article type, and withhold supported-versus-unsupported conflicts
   or unknown controlled values instead of defaulting them to `article`.
   Treat this as a provisional classification, not the end of the investigation.
   When the report has work-type conflicts, Codex must gather evidence for the complete
   review queue itself, prioritizing candidates with publication or arrival
   evidence inside the requested seven-day window. Run `pull-now` with
   `--review-queue-file` in the private state directory, or `weekly-run --dry-run`
   with that option before committing a weekly report. Open each conflicting
   PhilPapers/PhilArchive record and, where available, the actual manuscript,
   paper, or publisher page. Verify identity and inspect enough of the work
   (title page, body, structure, references and source designation) to document
   the source labels for a supported paper form, manuscript/preprint, or an excluded
   book, chapter, abstract, review, dataset, etc. Do not infer type solely from
   a file extension, an abstract using the word "paper", or a database label.
   Group unresolved records for the researcher. If neither the work
   nor sufficiently specific primary bibliographic evidence is accessible,
   leave that item unresolved and state the precise evidence gap.
   Save each researcher-confirmed decision in a Git-ignored private JSON file in the
   schema of [references/work-type-policy.md](references/work-type-policy.md),
   using the queue's exact PhilPapers URL, title and evidence fingerprint.
   Re-run `pull-now` with `--as-of` equal to the initial queue's `window_end`,
   `--review-queue-input` pointing to the initial queue, and `--type-reviews`
   pointing to the decisions. The private queue preserves the exact first-pass
   category-feed inventory, so the second pass does not re-fetch and backdate
   a changed RSS feed. A historical `--as-of` supplied on the first pass cannot
   reconstruct a feed that was not saved at that earlier time; label such a
   result as a retrospective projection, not observed historical arrival.
   For weekly work, use the same
   explicit window in a final `weekly-run --dry-run` to confirm the result,
   then make the authorized committed run once. Compare the second queue with
   the first for changed evidence; source changes invalidate old decisions
   unless the private review explicitly lists that second, already-inspected
   evidence fingerprint as described in the work-type policy.
   Reassess dates independently: a document review settles work form only and
   must never turn an archive upload date into a publication date or relax the
   seven-day gate. Report how many conflicts were resolved, still lack source
   evidence, and qualified for the paper list.
   Batch DOI and normalized-title candidates through OpenAlex, then use bounded
   Crossref/OpenAlex individual lookup for unresolved fallbacks. Compare
   bibliographic identity by a hierarchy of shared identifiers, compatible
   author renderings, diacritic-insensitive spelling, title content tokens, and
   high-confidence orthographic similarity. Do not reduce identity to literal
   title or surname equality. A cross-language title pair without a shared
   identifier remains `review_required`; the agent may inspect the two works
   and present source evidence for the researcher to decide. Keep the pair separate
   until the researcher confirms the relationship.
   When a specific Crossref or OpenAlex record triggers semantic identity
   review, write `--review-queue-file` inside the private state directory and
   inspect its `identity_review_pairs`: source, external record ID, title,
   authors, DOI, date, comparison reason, and evidence fingerprint. Open the
   PhilPapers record, external record and available publisher evidence and
   present the exact pair for review. Only the researcher may resolve a disputed
   pair as `equivalent` or `distinct`. Save the confirmed decision with its
   evidence URLs and note in a private `schema_version: 1` JSON file, following
   [the pair-review policy](references/identity-review-policy.md), then rerun
   `weekly-run`, `pull-now`, or `search` with `--identity-reviews`. For an exact
   pull-now follow-up, also reuse the first window's `--as-of` and
   `--review-queue-input`. An accepted identity decision only affects the
   comparison; run the ordinary date, work-type, category and freshness gates.
   Never infer the final status from a review queue item or a model's semantic
   guess. If the pair's fingerprint changes, inspect the new evidence again.
   When the fallback count exceeds the configured maximum, treat that
   maximum as a budget for candidates that really require remote individual
   lookups: resolve every fresh-cache hit without spending a slot, then
   prioritize never-attempted candidates before rotating older completed
   attempts. Keep only a hash of the PhilPapers record ID and the last completed
   attempt time for 31 days; transport failures and circuit-skipped candidates
   must not be marked completed. Reconcile each OpenAlex DOI and title batch
   against its declared result count, fetching later pages only when needed and
   stopping after three pages. Treat an incomplete or inconsistent batch as a
   source failure, not a complete identity comparison or a negative lookup.
   Report the affected coverage rather than pretending it was checked.
   Anonymous OpenAlex access is suitable for casual use; if repeated
   requests exhaust its daily budget, accept `OPENALEX_API_KEY` from the local
   process environment without printing or persisting it.
   Never read or write weekly notification history, retry state, run history,
   or checkpoints in this mode. Repeated on-demand pulls and a later weekly
   report may therefore contain the same paper; this is intentional. Do not
   silently turn an explicit on-demand request into `weekly-run` or `catch-up`.
   Show count-only progress for feed loading, OAI harvesting, candidate selection, DOI/title
   batches, and individual fallbacks; never include paper titles, descriptions,
   query URLs, or credentials in progress output.
   Reuse bounded HTTP connection pools across category feeds and individual
   bibliographic fallbacks. Read [source-catalog.md](references/source-catalog.md)
   before attributing a delay or omission to a provider. A source limitation may
   qualify completeness or timeliness, but it never excuses silent partial runs,
   fabricated dates, unsafe retries, or credential exposure.
   For 408, 429, selected 5xx, and transport failures, follow
   [source-retry-policy.md](references/source-retry-policy.md): use bounded
   exponential backoff, honor a short `Retry-After`, never wait beyond the run
   budget or retry a permanent 4xx, and open a per-run source circuit after the
   bounded attempt limit. A candidate-specific permanent 4xx affects that
   candidate only and must not disable the source for later candidates; a later
   source-wide failure may still open the circuit. Report the source, failure class, coverage impact, and
   safe retry time without URLs, query text, response bodies, or credentials.
   Before attributing a failed run to a provider, use `pfm doctor --live` (or
   narrow it with repeated `--source`) to distinguish DNS, TLS, HTTP, and
   response-contract failures. Diagnostics must remain read-only. Preserve
   only numeric rate-limit headers and aggregate counters in network telemetry;
   distinguish first-attempt success, retry success, long Retry-After deferral,
   and circuit-skipped work. If a broad pull has an explicit request estimate,
   compare it with a server-reported OpenAlex remainder and warn when the
   remainder is insufficient or unavailable rather than promising completion.
   Report both conservative logical-request upper bounds and post-run network
   telemetry; do not describe either as an exact bill because retries and
   provider pricing remain external. Before network access, warn that the first
   pull may take longer while it checks all non-quarantined candidates covered
   by the default 300-fallback budget. With the default 1000-candidate and
   300-fallback limits, the current DOI/title/fallback plan permits at most 510
   OpenAlex and 300 Crossref logical requests before bounded retry attempts.
   By default, use the separate private bibliographic cache for per-DOI
   OpenAlex batch results, positive per-title OpenAlex batch candidates, and
   individual Crossref/OpenAlex fallbacks. DOI and individual positive metadata
   expire after 24 hours; successful DOI or individual `not_found` results
   expire after 15 minutes. Positive title-batch candidates expire after one
   hour, and empty title-batch results are never cached, so newly indexed work
   is not hidden by an ambiguous OR query. Never cache transport failures or
   semantic-review outcomes. Every cache hit must still pass the current
   freshness, identity, and category gates. The cache must not read, write, or
   suppress weekly notifications; honor `--no-bibliography-cache` when the user
   declines local caching. The separate hashed fallback-attempt log only orders
   which deferred candidate receives the next remote slot; it is not a negative
   bibliographic result and must never suppress a candidate or a notification.
   After any successful title-batch call, a separate hashed per-title attempt
   marker may live for one hour. It says only "this title was just included in
   a batch"—never "OpenAlex has no such work". A repeated pull skips the same
   batch request and sends the still-unresolved candidate through the bounded,
   rotating individual queue instead. Do not write this marker after a failed
   or circuit-skipped batch.
   In the on-demand report, lead with the count of matched `confirmed_new` works,
   followed by matched `confirmed_source_arrival` works. Expose the per-run
   count as `remote_verification_not_reached` and label it "not reached by
   remote verification in this run", never as a backlog:
   it is a per-run budget boundary, not accumulated user work. Keep that count,
   human review, automatic retry, and the count-only undated set as secondary
   coverage qualifications; do not hide them or make them the headline result.
   In both weekly and on-demand reports, divide matching works into three fixed
   sections in this order: `recently published`, `recently arrived`, and
   `recently changed`, with a horizontal divider between sections. Sort the
   first by publication-date evidence newest first, and the latter two by
   recent-availability or OAI-change evidence newest first. Keep
   `recently changed` behind a visible Markdown show/hide control that is closed
   by default; use `--show-recently-changed` only when the user asks for it to
   start expanded, including before a Word or PowerPoint conversion. Place
   source coverage immediately after the complete matching-paper block and
   before verification-deferral or retry details. Never treat an OAI record
   change as a publication date.
   Full inline Markdown can itself consume substantial model context. When the
   measured candidate count, a previous report, or a deliberately raised safety
   limit indicates a long result, explain `--report-delivery file` before the
   run. Use it only after the user chooses file delivery: it writes the complete
   report to the private report directory while stdout contains only the path,
   character count, and statistics. The default remains `inline`, and file
   delivery must never create weekly notification or checkpoint state.
9. Before the first weekly run, fetch every configured category feed completely
   and establish one baseline. Baseline entries are prior history and must not
   be emitted as newly published papers. When the user later confirms new
   categories, establish an incremental baseline only for feeds that do not
   already have one; preserve all existing feed checkpoints.
10. On later runs, collect every configured feed completely, merge category
   evidence, and send only previously unseen or explicitly retryable records to
   the old-work and identity checks. Use external publication dates when they
   exist, but do not postpone a newly available PhilPapers manuscript merely
   because Crossref or OpenAlex has not indexed it.
11. Match only by deterministic set intersection after the newness gate passes.
12. Deduplicate works and suppress already-notified works using persistent local
   state. Keep unresolved bibliography/date cases in the bounded retry queue.
13. Write the factual weekly bibliography successfully before committing source
   records, notifications, run history, and all feed checkpoints in one SQLite
   transaction.
14. Persist every active interest version as an immutable local runtime snapshot.
    Store only the confirmed and expanded category sets, exclusions, category
    feeds, taxonomy identifier, effective time, and schedule semantics needed
    to replay matching. Do not duplicate the researcher's free-text description,
    unconfirmed proposals, rationales, or account evidence in SQLite. During
    catch-up, select the last profile effective at each window's scheduled
    delivery time; stop before network access if that profile, its taxonomy, or
    compatible schedule semantics are unavailable.
15. Enable an external weekly scheduler only after a manual baseline, dry run,
    live run, and failure-recovery test have all passed. The default schedule is
    Monday 08:00 in the user's automatically detected timezone. Confirm the
    timezone only as part of the final schedule review described above, then
    ensure the task and watchlist use the same schedule semantics.
    If that run is missed because the
    computer or Codex is unavailable, the desired contract is to run at the
    later opportunity when Codex can run. No login-instant guarantee is required.
    Do not assume a scheduler provides missed-run replay: on every later
    ordinary invocation, run `pfm catch-up` to inspect successful windows and
    process any due gap before non-urgent work. An explicit `pull-now` request
    remains separate: deliver it without consuming or silently replacing the
    due weekly run, then report any weekly gap separately. This command uses `schedule.local_time`,
    processes multiple missing windows chronologically, and stops for review
    before collecting when the default eight-window safety limit is exceeded.
    Do not interrupt explicitly identified high-priority work; run
    concurrently when safe or defer to the next available opportunity. On
    failure, notify the user in Codex with the cause and affected coverage.
    Do not replace this with repeated ad hoc `weekly-run` calls or silently
    process only the most recent week.
16. Before preparing a public repository, read
    [release-readiness.md](references/release-readiness.md) and run
    `pfm release-check`. Treat credentials, the private watchlist, runtime state,
    reports, and complete taxonomy snapshots as private. The check is read-only:
    do not initialize Git, choose a license, create a remote repository, or
    publish anything without the user's corresponding decision or authorization.

## Non-negotiable invariants

- Never invent a PhilPapers category or present a model-generated keyword as an
  official category.
- Never use an inferred or account-derived proposal in weekly matching before
  the user confirms it.
- Never silently activate a broad descendant expansion. Estimate its net-new
  category-feed scope first, warn at the documented boundary, and obtain
  explicit confirmation before changing the watchlist or establishing baselines.
- Never treat an OAI datestamp, indexing time, recategorization time, or feed
  appearance as proof of formal publication. A current PhilPapers alert may
  instead support the narrower `confirmed_source_arrival` status only after the
  old-work check finds no earlier-work evidence.
- Never substitute semantic similarity, quality scoring, author reputation,
  journal prestige, citation counts, or a hidden ranking model for category-set
  intersection.
- Never download or retain full text by default.
- Never report a partial source run as complete. State failed sources and the
  affected coverage explicitly.
- Never advance a feed checkpoint when collection, report writing, or the final
  state transaction fails. A retry may fetch duplicate records; deduplication
  must make that safe.
- Never run a live weekly report with the bundled incomplete taxonomy fixture.
- Never describe feed timestamps or local observation times as publication
  dates. They may support recent source arrival, which must be labelled
  separately from `confirmed_new` publication evidence.
- Never retain or expose a feed description used to extract an on-demand year
  or DOI hint. These deterministic hints are request-cost bounds, not
  publication dates or report fields.
- Never write an authenticated taxonomy response, credential-bearing URL, API
  ID, or API key to a snapshot, log, report, fixture, or version control.
- Never expose a private research profile, credentials, or local state in logs
  or reports.

## Reference routing

- Read [metadata-model.md](references/metadata-model.md) when changing stored
  fields, identifiers, evidence records, or report contracts.
- Read [taxonomy-lifecycle.md](references/taxonomy-lifecycle.md) before comparing,
  activating, migrating, retaining, or deleting taxonomy snapshots.
- Read [source-catalog.md](references/source-catalog.md) before adding or
  changing a remote source.
- Read [security-and-privacy.md](references/security-and-privacy.md) before
  changing network access, logging, retention, configuration, or automation.
- Read [release-readiness.md](references/release-readiness.md) before initializing
  Git, selecting tracked files, preparing a public package, or publishing.
- Read [interest-inference-policy.md](references/interest-inference-policy.md)
  when deciding inference depth, using account evidence, or presenting
  cross-branch category proposals.
- Read [resource-and-scope-warnings.md](references/resource-and-scope-warnings.md)
  before activating descendants, enumerating a large taxonomy branch, raising
  on-demand safety limits, or asking the model to process a large result set.
- Read [first-dialogue-onboarding.md](references/first-dialogue-onboarding.md)
  before prompting a new user, recording a PhilPapers account decision, changing
  an authorization scope, or handling consent withdrawal.

If a required taxonomy, feed, or publication-date source is unavailable, keep
the affected record in an explicit unresolved state. Do not guess in order to
complete a report.
