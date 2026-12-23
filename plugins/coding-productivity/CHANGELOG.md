# Changelog

## 0.17.0

### Added

- The GitHub or GitLab token can optionally be kept in the macOS login keychain. Leave `GITHUB_TOKEN` / `GITLAB_TOKEN` empty and save it with `scripts/token_store.py store github|gitlab [--url URL]`. A token written in `.coding-productivity.env` works as before and wins over the keychain. Setup no longer prints the token it detects.
- `GITHUB_TOKEN` / `GITLAB_TOKEN` can hold a 1Password secret reference (`op://vault/item/field`), read with the `op` command-line tool when an extraction starts. `OP_ACCOUNT` picks the account when there are several. A scheduled run needs a 1Password service account.
- Setup asks where to keep the token: macOS keychain, 1Password or the settings file.

## 0.16.3

### Fixed

- GitLab extraction dropped the last day of a range. `get_commits` passed `--until 2026-11-30` to GitLab as is, and GitLab reads a bare date as midnight, so commits of 30 November were never listed; a monthly run bounded by the month's last day lost that day every month. A bare date now means the end of that day (`T23:59:59Z`), as the GitHub client already did. A full timestamp is passed unchanged.

## 0.16.2

Three extraction gaps lost real commits. Found on a production dataset: four repos added mid-month had no history for that month, a developer's commits were missing, and one GitLab run stored commits without their diffs.

### Fixed

- The bot filter dropped people with a GitHub or GitLab privacy address. `is_bot()` treated any email containing "noreply" as a bot, so `255112225+aamoni@users.noreply.github.com`, a real developer, was dropped at extraction. An address on `users.noreply.<host>` is now a person unless it contains `[bot]`, is in `BOT_EMAILS`, or is renovate's `29139614+` id. Bare service addresses (`noreply@github.com`, `noreply@anthropic.com`, `no-reply@...`) stay bots.
- A repo added to `REPOS` got no history. With no stored commits and no checkpoint, it started from the latest commit of the whole store, so a repo added mid-month skipped that month and everything before it, and the run only said "No commits in date range". It now starts from its full history (SHA dedup handles overlap). `watermark.resolve()` no longer takes `store_latest`.
- A failed fetch lost commits silently. `extract_github.py` skipped a commit when `get_commit_detail` returned nothing (retries exhausted on a connection error or 5xx). `extract_gitlab.py` stored a commit without diffs when `get_commit_diff` failed, because a failed request and an empty diff both returned `[]`; this happened during a DNS outage. `get_commit_diff` now returns `None` on failure and `[]` only for an empty diff. A commit whose fetch fails is retried once at the end of the repo's commit pass; if it still fails the repo fails, keeping its checkpoint (GitHub drops the resume position so the next run does not skip past it), and the next run stores what is missing.
- The extractors now exit non-zero when a repo failed. `extract_github.py` swallowed the repo error and exited 0, so a runner counted the month as done. `extract_gitlab.py` stopped the whole run on the first error; a failed project is now reported, the others still run, and the exit code is 1.

## 0.16.1

Incremental extraction no longer loses history after an interrupted run, and `rebase` reads its inputs in bulk on BigQuery.

### Fixed

- An interrupted extraction made the next incremental run skip history without an error. The start date was the latest commit in the whole store, so after a run that stopped once some repos had stored today's commits, every other repo started from today too. On a GitHub dataset of 26 repos, a run stopped after the fourth repo made the next one skip October 1-29 for the other 22. `extract_github.py` and `extract_gitlab.py` now start each repo from its own latest stored commit (GitHub matched on `project_path`, GitLab on `project_id`). A repo with no stored commits falls back to the store's latest commit, as before, and the run says so.
- A repo interrupted mid-run resumes the window that run used. Its checkpoint now records `run_since`, kept across the phase saves that follow, because a partly stored repo's latest commit says nothing about the older commits still missing. A checkpoint left by an earlier version has no window; the run says so and asks for an explicit `--since`.

### Changed

- `rebase` read each commit and its diffs with two queries, one after the other, so on BigQuery a 48k-commit rebase spent days building batch requests before submitting any. Commits and diffs are now read in chunks of 250 through a list parameter (`dialect.in_list_param`), eight chunks at a time on BigQuery and serially on DuckDB. Measured: 2,000 commits with 7,459 diffs read in 4 s on BigQuery.

### Added

- `scripts/lib/watermark.py`: the per-repo start date (`latest_commit`, `resolve`). `checkpoint.load(..., quiet=True)` reads a checkpoint without the resume message.

## 0.16.0

`analyze` now runs on the BigQuery backend, buckets months by commit date, and the pseudonymization key can be read as hex. Found by migrating two real BigQuery datasets (a GitLab and a GitHub one) from an earlier pipeline into the plugin.

### Fixed

- `analyze.py` sent DuckDB-only SQL, so on BigQuery `monthly_trends` failed with "A valid date part name is required but found c.authored_date" and no query ran. Every query `analyze` sends (monthly trends, period comparison, author table, merge velocity, categories, code efficiency, the identity load, the dedupe-adjusted CTEs and summary, the single-model guard) now executes on both backends, verified against the two datasets. What differed: `date_trunc('month', x)` (BigQuery: `DATETIME_TRUNC(DATETIME(x), MONTH)`, naive timestamps on both so output and JSON match), `EXTRACT(EPOCH ...)` for time to merge (BigQuery: `TIMESTAMP_DIFF`), `COUNT(*) FILTER (WHERE ...)` (now `SUM(CASE WHEN ...)`, valid on both) and string date parameters compared with TIMESTAMP columns (now cast).
- `code_efficiency` reported 0% merged additions for every month whenever `mr_commits.project_id` and the merge request's `project_id` were the same platform id (data imported from another pipeline). The join matched only an `owner/name` slug against the short project name; it now also matches equal `project_id`. On the two datasets one of the two datasets reads 44% for June 2026 where it read 0%.
- The `developers` skill's retroactive merge decoded `PSEUDONYMIZATION_KEY` as hex while extraction used its UTF-8 bytes, so it would have rewritten hashes with a different key than the data was hashed with. It now uses `Config.PSEUDONYMIZATION_KEY`.

### Added

- `scripts/lib/dialect.py`: the SQL that differs between DuckDB and BigQuery (month truncation, time between timestamps, conditional count, timestamp parameters) in one place, and `Storage.dialect` (`"duckdb"` / `"bigquery"`). New queries go through it.
- Config `DATE_FIELD`: `committed_date` (default) or `authored_date`. It buckets commits into months and applies `--since` / `--until` in every `analyze` query that works on commits (monthly trends, period comparison with its active days, author table, categories, code efficiency, dedupe summary, single-model guard, people counts). A commit with no `committed_date` falls back to its authored date. `validate` rejects other values. Merge velocity still buckets by the MR's `created_at`. The identity load reads the whole dataset, as before.
- Config `PSEUDONYMIZATION_KEY_FORMAT`: `text` (default, the UTF-8 bytes of the key string, as in every earlier version) or `hex` (`bytes.fromhex`). For data hashed by a pipeline that hex-decoded its key: the same 64 characters give two different keys, so hashes never matched. `Config.PSEUDONYMIZATION_KEY` is the single place the string becomes bytes, so extraction hashing, generic-name hashes, `IDENTITY_MERGES` / `IDENTITY_NO_MERGE` pseudonym matching and the mapping file follow it. Invalid hex fails with an error that does not print the key; `validate` reports it.
- `scripts/import_aliases.py` and a `developers` skill action, "Import aliases": loads a CSV of `original_email,canonical_email` into `IDENTITY_MERGES`. Equal pairs are skipped; values that are empty, contain `,` or `:`, or map an alias that is already merged elsewhere are refused and listed by CSV line number. Valid pairs are written; exit code 1 if any was refused; `--dry-run`.

### Upgrade notes

- **The month a commit belongs to can change.** `DATE_FIELD` defaults to `committed_date`; earlier versions bucketed by `authored_date`. For repos with rebases and cherry-picks, monthly totals move by a few percent per month (a commit authored on the 30th and rebased on the 2nd moves to the next month). Set `DATE_FIELD=authored_date` to reproduce figures published before 0.16.0, and say which field a report used. `validate` references produced before 0.16.0 can differ for the same reason.
- `PSEUDONYMIZATION_KEY_FORMAT` defaults to `text`, so existing installs hash exactly as before. Set `hex` only for data hashed from a hex-decoded key, and never change it on a dataset that already holds hashes made with the other format.
- No change to the lines definition (productivity = score x max(additions, 1)) or the scoring prompt.

## 0.15.0

Identity resolution at analysis time, a threshold for "active" developers, a repo coverage check and a README "Limits" section. On a real dataset (pseudonymized) 47 developers were counted where the true number was 44: two people committed from two emails each, and a non-person account called "Root" was counted. Until now only the interactive `developers` skill merged identities, so `run` and `analyze` never fixed this.

### Added

- `scripts/lib/identity.py`: `analyze` resolves stored `(author_name, author_email)` pairs into people. Two emails used with one author name are one person, and one email used with two names is one person (union-find over stored values, so it works on pseudonymized data). Generic names (`GENERIC_NAMES` in `lib/dedup.py`) never link anything; with anonymization on, the hashed form of each generic name is compared too. `IDENTITY_MERGES` is applied first.
- Config `IDENTITY_AUTO_MERGE` (default `true`; `false` leaves only `IDENTITY_MERGES`), `IDENTITY_NO_MERGE` (`email1:email2` pairs never joined; real emails or the stored values) and `MIN_ACTIVE_COMMITS` (default 1). `validate` rejects `MIN_ACTIVE_COMMITS` below 1 and malformed `IDENTITY_NO_MERGE`.
- `analyze` prints `identity:` lines: the automatic merges it applied (stored names and emails, commit counts) and the non-person accounts it excluded, with the `IDENTITY_NO_MERGE` line that undoes a merge. They go to stderr for json and csv output.
- `MIN_ACTIVE_COMMITS` above 1 adds `active_developers` and `productivity_per_active_developer` (`lines_per_active_developer` when nothing is scored) to monthly trends: people with at least that many commits in the month, and their productivity per person. The columns appear only above 1, so default output is unchanged.
- `lib/coverage.py`: with an explicit `REPOS`, `extract_github.py` and `extract_gitlab.py` list the org (GitHub owners in `REPOS`) or group (the group that directly holds each configured project, subgroups included) once and warn about active repos not in `REPOS` and configured repos that are archived. Warning only; extraction is unchanged and `--repo` / `--project` skip it. `GitHubClient.list_repos(org, include_archived=False)` and the GitLab project listing and resolution now carry an `archived` flag.
- README "Limits" section (deleted lines score zero, low weight of config, docs and translations with the real caps, productivity = score x lines, anyone with a commit counts, identity matching, merge flows comparable since 0.14.0), and sections on developer identities and repo coverage.

### Changed

- Non-person accounts (every stored name generic, such as `root`) are removed from every `analyze` query through the excluded-developers filter, commits and productivity included, as bots are. Bots were already dropped at extraction; this covers what is already stored. A person who has used a generic name on an email that also carries a real name is not excluded.
- `unique_authors` (monthly trends, period comparison) counts people, not emails. The author table has one row per person, under its most-used stored name and email, and is sorted and limited by person. Identities are resolved over the whole dataset (REPOS and `EXCLUDED_DEVELOPERS` applied, dates not), so one person keeps one identity across periods.
- With anonymization on, the merge report shows pseudonyms, not names, and says so; `/coding-productivity:developers` resolves them locally. `run` now relays the repo coverage warnings and the `identity:` lines, and its summary shows the number of merged identities.
- `period_comparison` keys the per-period people counts by the period label, not by row position, so the result no longer depends on the order the database returns the two rows. The SQL `unique_authors` columns are `NULL` placeholders filled per person afterwards.
- The `IDENTITY_NO_MERGE` example in the report pairs two emails that differ by more than case.
- The excluded-developers clause is NULL-safe: commits with no author email are no longer dropped whenever `EXCLUDED_DEVELOPERS` is set.

### Upgrade notes

- Developer counts and the author table can go down after upgrading. That is the fix, not a regression; re-read published figures. Set `IDENTITY_AUTO_MERGE=false` to get only explicit merges and the non-person exclusion.
- Two different people who share an author name are merged until you list their emails in `IDENTITY_NO_MERGE`. The same goes for a shared non-generic email (team mailbox, CI address).
- `validate` references produced before 0.15.0 counted emails in `unique_authors`; it now counts people. Regenerate the reference, or set `IDENTITY_AUTO_MERGE=false` to compare.
- New datasets still store accounts such as `root`; they are excluded at analysis time.

## 0.14.0

Duplicate-work detection. On real data (a GitLab org and a GitHub org, all branches) the same work was counted several times and the duplicate share grew over time, inflating trends: a board-level "+70%" became "+60%" once duplicates were removed. Five rules, validated by hand on that data, now find them.

### Added

- `dedupe` skill and `scripts/dedupe.py`, added to the `run` pipeline after scoring. Rules: **merge** (two or more parents, second parent in the table, whatever the title), **squash** (single-parent squash/merge commit of a merged MR/PR whose branch commits cover at least 80% of its lines), **promotion** (merge/squash commit of an MR/PR from a long-lived source branch such as staging or develop), **copy** (same project, author, title and per-file changed-line content as an earlier commit; a title plus line-count signature gave 477 false positives, so content is used) and **moved code** (added lines of at least 25 characters that first appeared in a different file; lines found in 20 or more files are boilerplate). The first four exclude commits, the fifth discounts files.
- Tables `duplicate_commits(commit_sha, why, rules_version)`, `file_moved_share(commit_sha, file_path, qualifying_lines, moved_lines, moved_share, rules_version)` (rows for files with moved lines only) and `dedupe_runs` (completion marker of the last run). All three are rebuilt wholesale on every run; `rules_version` is `DEDUPE_RULES_VERSION` in `scripts/lib/duplicate_work.py`, where all thresholds live.
- `merge_requests.merge_commit_sha` and `squash_commit_sha` (nullable), filled by `extract_github.py` (`merge_commit_sha`) and `extract_gitlab.py` (`merge_commit_sha`, `squash_commit_sha`) for merged MRs only. `create_tables` adds them to existing DuckDB and BigQuery tables.
- `Storage.iter_query` (rows streamed page by page) and `Storage.replace_table` (replace a table's contents: one transaction on DuckDB, a `WRITE_TRUNCATE` load job on BigQuery).
- `analyze.py --require-dedupe`.

### Changed

- `analyze.py` excludes `duplicate_commits` from every commit-based query and, in every productivity metric, recomputes commit productivity from the active series' file scores times `1 - moved_share` (for files with `moved_share >= 0.5`), after deduplicating file rows per `(commit_sha, file_path)`. A commit with no file rows keeps its stored total. Unscored lines-changed metrics get the same exclusion and discount; `code_efficiency` gets the exclusion only. `merge_velocity` is unchanged.
- `analyze.py` prints `excluded: N commits (merge a / squash b / promotion c / copy d), moved-code discount X% of productivity` for the selected range (stdout for tables, stderr for json and csv), warns when `dedupe` has never run or is out of date, and proceeds without exclusions.
- Merge requests are matched to their commits by `(project, iid)` where project is the GitLab project id or the GitHub `owner/name` from `web_url`, never the short name alone (iids restart in every project). A `merge_commit_sha` that is one of the MR's own commits (a fast-forward head) is not treated as a duplicate.
- Implemented in Python on top of `Storage`, not per-backend SQL, so DuckDB and BigQuery behave the same and the rules are testable offline. `diffs` is streamed twice (fingerprints are 64-bit ints) and never loaded whole.

### Fixed

- GitHub extractor: the PR dedup query and the `mr_id` lookup filtered `merge_requests` on `project_path`, a column that does not exist, and the error was swallowed. PRs were never deduplicated and `mr_commits.mr_id` was always empty. Both now use the real columns (`mr_id` comes from the PR row itself), and query errors are no longer swallowed.
- Re-extraction no longer double-inserts merge requests on either platform (GitLab never deduplicated at all). An MR is stored again only when it is new, changed (`updated_at` or `state`) or has gained a merge/squash sha its stored row lacks; GitLab MR-commit links already stored are not added again. Rows are still never updated: a changed MR is a newer version. Every reader takes the version with the latest `extracted_at` per `mr_id` (`lib/merge_requests.py`): `merge_velocity` and `code_efficiency` in `analyze.py` (the latter joined `merge_requests` to commits, so duplicate MR rows multiplied its additions), and `dedupe`, so stores that were already duplicated read correctly.
- GitLab extraction with `--full` and no `--since`/`--until` compared a string with None (`since` and `until` are now optional bounds, and so is `until` on an incremental run, which failed the same way).
- Promotion rule: a squash commit from a branch named like a long-lived one (a fork PR from `main`, a GitLab fork MR from `master`) was excluded even when none of its own commits were stored, so the only copy of that work was dropped. Promotion now needs at least one of the MR's own commits in the table.
- Squash rule: merges of the base branch into the MR no longer count towards the 80% coverage, so a merge-from-base can't stand in for missing branch commits.
- GitLab extractor writes an MR's commit links before the MR row, at both flush sites. A failed link insert used to leave the MR stored without links, and the next run skipped it as unchanged.
- GitHub extractor fetches a PR's commits whenever it stores the PR (new, or changed since it was first extracted open, so its commit list may have grown) and writes the missing links before the PR row. A failed fetch or link insert leaves the PR unstored, so the next run retries it; links are matched case-insensitively on the repo. PR and link lookups are scoped by the PR's URL, so two same-named repos of different owners no longer share PRs or links (matched exactly on owner/name: `_` in a repo name is not a wildcard).
- `analyze`'s stale-dedupe check compared a row count with the distinct-sha count `dedupe` records, so a store holding a sha twice warned on every run. Both sides now count distinct shas.
- `extract` offers `/coding-productivity:dedupe` in its next-step menu, and `dedupe` asks via `AskUserQuestion` before re-extracting.

### Upgrade notes

- Run `/coding-productivity:dedupe` (or `scripts/dedupe.py`) once, then after every extraction. Until then `analyze` warns and numbers are unchanged.
- Merge requests extracted before 0.14 have NULL shas, so the squash and promotion rules find nothing for them until the period is extracted again (`extract --since ... --until ...`, plus `--full` on GitHub). Re-extraction now stores such an MR once more, with its sha, and nothing else; the merge, copy and moved-code rules work on existing data.
- Trends computed before and after the first dedupe run are not comparable; recompute any figure you published.

## 0.13.0

The scoring model is now a measuring instrument: one series = one model. Model upgrades used to change the score scale silently (the scorer auto-discovered "the latest Haiku" at run time; on 150 real commits Haiku 5.5 scored 0.74x Haiku 4.5, and the ratio differed by period), so trends that crossed a model change were inflated. Switching models now means a full rescore (rebase), never splicing.

### Added

- `calibrate` skill and `scripts/calibrate.py`: rescore a deterministic, month-stratified sample with the current and a candidate model (no writes to score tables), report mean weighted_score and total_productivity ratios, Pearson, Spearman and median absolute difference overall and per quarter, and give a verdict (COMPARABLE or REBASE REQUIRED) against the test-retest noise band. Logs tokens and estimates the cost of a full rebase.
- `rebase` skill and `scripts/rebase.py`: rescore all commits through the Message Batches API into versioned tables `commit_scores_v{N}` / `file_scores_v{N}` (chunked by bytes, resumable, `custom_id` index map in a state file), retry failures through the synchronous scorer, report per-month counts, and only then switch the active series. Old tables are never modified.
- Provenance columns `scorer_model` (the `response.model` the API returned) and `prompt_version` (12 hex of sha256 over system prompt, user-prompt template, model, thinking config, effort and the post-processing logic: score caps, auto-score patterns, diff and message cut lengths, valid categories, `SCORING_LOGIC_VERSION`; `max_tokens` is not part of it because raising it only rescues truncated answers) on `commit_scores` and `file_scores`.
- `scoring_meta` table: append-only log of scoring series; the active series is the latest `active` row (the unversioned tables are the legacy series 1).
- Config: `SCORING_MODEL` (required when `SCORING_ENABLED=true`), `SCORING_EFFORT` (default `medium`), `SCORING_MAX_TOKENS` (default 16000).
- `analyze.py` refuses a date range that contains more than one distinct `scorer_model`, or NULL plus non-NULL unless `--allow-legacy-null` is passed.

### Changed

- The scorer no longer auto-discovers a model. It uses `SCORING_MODEL` and prints a WARNING (never a switch) when a newer Haiku exists, pointing at `calibrate`.
- Requests to non-`claude-haiku-4*` models send `thinking={"type": "adaptive"}` and `output_config={"effort": ...}` explicitly; Haiku 4.x gets neither. The answer is read from the first `text` block (5.x models return a thinking block first, which crashed `content[0].text`).
- `stop_reason` of `refusal` or `max_tokens` counts as a failed attempt and is retried; failures are logged per month at the end of a run. So does an answer from a model other than the configured one (`model_mismatch`).
- Model output is validated: `files` must be a list of objects with a string `path` and a finite numeric `score` (clamped to 0-1); `flags` is flattened to strings. A violation is `invalid_json` (retried). One malformed batch result no longer stops the rest of a batch.
- Only models known to accept adaptive thinking plus `effort` (Haiku 5.x, Sonnet 4.6/5.x, Opus 4.6+/5.x, Fable, Mythos) or known to take neither (Haiku 4.x) are accepted; any other `SCORING_MODEL` is a startup error instead of 400s mid-rebase.
- A missing `references/commit_scoring_prompt.md` is an error; there is no built-in fallback prompt.
- `score_commits.py` refuses to append scores from a model other than the active series' model, and from a different `prompt_version` unless `--allow-prompt-change` is passed. Continuing a series whose scores carry no recorded model needs `--legacy-model MODEL` once (it must equal `SCORING_MODEL`); that is recorded as a v1 `scoring_meta` row so the strict check applies afterwards.
- `analyze.py` also refuses ranges with more than one `prompt_version`, and treats a missing `prompt_version` as legacy.
- Declaring a legacy series records the run's `prompt_version` in the v1 `scoring_meta` row, so the `--allow-prompt-change` gate applies to it from the next run.
- A file path listed twice in the model's answer keeps only its first valid entry (counted with the other dropped entries), so a commit's `total_lines` is the sum of its distinct changed files and file rows are unique per `(commit_sha, file_path)`. Real data: about 0.8% of file rows on Haiku 4.5 and 1.4% on Haiku 5.5 were repeats, which counted those files' lines twice and biased the series by model. This changes scoring logic: `SCORING_LOGIC_VERSION` is now 2, so `prompt_version` changes and existing series need `--allow-prompt-change` or a rebase.
- A malformed file entry in the model's answer (null or missing score, non-object, bad path) is dropped and counted; the rest of the commit is kept. The commit is rejected (retried) only if `files` itself is malformed or no valid entry remains.
- `commit_scores.diff_chars` (nullable, added by the same migration) records the per-file diff cap actually sent: retries send 2,000 or 1,000 characters under the same `prompt_version`, so the level is recorded rather than hashed.
- `rebase`: an API refusal for billing or credit reasons aborts at once without bisecting or marking commits failed (re-run to resume); HTTP 413 is treated like 400 for bisection; the 10-in-a-row abort message mentions billing and quota.
- `analyze.py`, `score`, `report` and `analyze` skills read the active series' tables.
- `create_tables` migrates existing DuckDB and BigQuery tables by adding missing columns (old rows keep NULL). BigQuery queries now resolve unqualified table names against the configured dataset, translate the plugin's `$name` placeholders to `@name` query parameters (typed; lists become array parameters), and streaming inserts retry with backoff (2 to 120 s, about 4 minutes in total) while a just-created table or column is not yet visible. Date-range parameters are still sent as STRING, and the analysis SQL still uses DuckDB functions, so BigQuery remains unverified end to end.
- `scoring_meta` lookups treat only "table does not exist" as "legacy series"; any other error (network, quota, permissions) propagates instead of silently pointing writes at the legacy tables.
- `rebase`: results are written and the state saved every 25 commits in the synchronous fallback (a killed run keeps its work and the next run converges); file rows are written before the commit row, which is the completion marker (a crash leaves the commit unscored, not half-visible; orphan file rows from such a crash are possible and are not read by analysis); a batch the API rejects (400) is bisected, the offending requests go to the synchronous path, and ten rejections in a row abort with the API's message.
- Shared scoring logic moved to `scripts/lib/scoring.py`; the Anthropic SDK (`anthropic>=1.13`) is imported lazily.

### Upgrade notes

- Set `SCORING_MODEL` in `.coding-productivity.env`. For existing scores, use the model that produced them (they carry no recorded model); `/coding-productivity:setup` asks.
- Scores written before this version have NULL `scorer_model`. The first run after upgrading appends rows with a recorded model, so analysis of a range that spans both needs `--allow-legacy-null` (if the model is the same) or a rebase.

## 0.1.0 (Unreleased)

Initial release.

### Skills

- `setup` - Interactive configuration wizard
- `extract` - Run extraction pipeline (GitHub/GitLab)
- `score` - AI-powered commit scoring via Claude Haiku
- `analyze` - Interactive productivity analysis
- `report` - Generate executive summary markdown
- `connect` - Connect to existing BigQuery dataset (read-only)
- `developers` - Developer roster management (bots, dedup, exclusions)
- `validate` - Compare results against reference dataset
