# Paper Index, Evidence Reuse and ReadCube Usage Rating — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let any Claude research session find, by DOI/arXiv/OpenAlex, what earlier topics already read; copy those records into its own topic with provenance; show reused evidence distinctly in the HTML; and give each filed paper a usage star rating in the ReadCube app.

**Architecture:** Topic folders stay the source of truth. A new module `papers.py` scans the research root and rebuilds `<root>/_papers/` (JSON index + Obsidian-compatible Markdown) atomically; `papers reuse` copies a record and marks it (`reused_from`, `inherited`, `copied`). `evidence.py` gains lint rules for those marks and an anchor (`quote`) check in `verify`. The ReadCube rating needs a new write tool in readcube-mcp, kept as a patch in this repo.

**Tech Stack:** Python 3.12 stdlib, unittest; existing `evidence`, `handoff`, `trace`, `lineage/page.py`, `page.js`; readcube-mcp (pinned c801120) for the rating tool.

**Spec:** `docs/superpowers/specs/2026-12-02-paper-index-design.md`

## Global Constraints

- Test interpreter: `PYTHONUTF8=1 C:/Users/Seyong/.local/share/snu-research-agent/venv/Scripts/python.exe -m unittest tests.<module> -v` (editable install of this checkout). Desktop runs only the new/affected test modules (seconds); the full suite runs on DGX/Odin.
- `papers index` never modifies anything inside a topic folder; it writes only inside `<root>/_papers/`, one file at a time via a same-directory temp file + `os.replace`, `index.json` last; byte-identical files are not rewritten and `readcube_ratings.json` is never read or written by it. (Changed 2026-12-02 after Dropbox rename locks; was: via a temp directory + rename.)
- `quote` ≤ 200 characters (lint warning above). `quote` never feeds `derive_label`.
- Read-depth labels stay derived by `evidence.derive_label`; nothing writes a label by hand. Reuse must never raise a label above `reused_from.label` without non-`copied` locators that justify it.
- `reused_from.topic/stem` always names the original (root) record; intermediates go in `via`.
- Records without the new fields remain lint-clean (no new errors on existing topic folders).
- Korean UI copy, exact strings: `앞선 조사 기록 재사용`, `재사용`, `앞선 조사의 판단`, `· 재사용(<Topic>)`.
- ReadCube: never overwrite a rating the user set; rate only items used in a run; skip the rating step unless `set_rating` is VERIFIED.
- Do not commit until the user asks (session rule); the "Commit" steps below are staged commits to make when the user approves committing.

## Review Focus

1. Two works that share a title but carry different DOIs (journal vs. erratum) must stay separate works with a `warnings` entry, not merge. → test in Task 3.
2. A topic folder whose `evidence/` contains an unreadable JSON file must not stop `papers index`; the record appears with `lint_errors` and is excluded from reuse. → test in Task 3.
3. `papers reuse` from a record that is itself a reuse must copy from the root and fill `via`. → test in Task 4.
4. A reused record whose source file was later deleted must still lint (warning only) and keep its label via the snapshot. → test in Task 1.
5. Running `papers index` while an older `_papers/` exists must leave either the old or the new index complete, never a half-written one (temp dir + rename). → test in Task 3. (Changed 2026-12-02 after Dropbox rename locks: each file, and in particular `index.json`, is either the old or the new version, never half-written; `index.json` is written last, so a failed run keeps the previous one.)

---

### Task 1: Evidence reuse fields and lint rules

**Files:**
- Modify: `src/scholarly_access_agent/evidence.py` (new constants, `lint_record`, `lint_folder`, new `lint_reuse`)
- Test: `tests/test_evidence.py`

**Interfaces:**
- Produces: `evidence.copied_locators(record) -> list[dict]`, `evidence.fresh_locators(record) -> list[dict]` (non-`copied`), `evidence.lint_reuse(record: dict, file: str, topic: Path) -> list[dict]` (finding dicts as `_finding`), `evidence.LABEL_RANK: dict[str, int]` (미확인 0 … 본문 확인 4), `evidence.QUOTE_MAX = 200`.

- [ ] **Step 1: Write the failing tests** (unittest, use the existing `rec`/`locs` helpers):
  - `test_quote_too_long_warns`: locator with `quote` of 201 chars → warning rule `quote_too_long`; 200 chars → no finding.
  - `test_inherited_without_reused_from_is_error`: criterion `{"inherited": true, ...}` on a record without `reused_from` → error `reuse_mark_without_source`.
  - `test_inherited_locator_must_be_copied`: record with `reused_from`, inherited criterion whose locator lacks `copied` → error `reuse_locator_not_copied`.
  - `test_label_ceiling_from_snapshot`: `reused_from.label = "초록만 확인"`, `access: fulltext_pdf`, only copied locators with `read_mode: pages` → error `reuse_label_above_source`.
  - `test_label_rises_with_fresh_locator`: same as above plus one non-copied locator `{"pdf_page": 3, "read_mode": "pages"}` → no `reuse_label_above_source`.
  - `test_reuse_source_missing_warns`: `reused_from` naming a non-existent `<root>/<Topic>/evidence/<stem>.json` → warning `reuse_source_missing`, no error.
  - `test_reuse_source_changed_warns`: source exists but sha256 differs from `source_sha256` → warning `reuse_source_changed`.
  - `test_existing_records_unchanged`: `lint_record(rec(), "x.json")` yields the same findings as before (no rule from this task fires).

- [ ] **Step 2: Run** `... -m unittest tests.test_evidence -v` → the new tests FAIL (unknown rules).

- [ ] **Step 3: Implement.** `lint_record` adds the `quote` length check over `locators()` and `results`. `lint_folder` calls `lint_reuse(data, name, topic)` for each evidence record. `lint_reuse`:
  - mark rules (`reused`/`inherited` need `reused_from`; their locators need `copied: true`);
  - ceiling rule: if `LABEL_RANK[derive_label(record)] > LABEL_RANK[reused_from.label]`, recompute `derive_label({**record, "criteria": [{"evidence": fresh_locators(record)}]})`; error if that rank is lower than the current one;
  - source rules: resolve the source as `topic.parent / reused_from.topic / "evidence" / f"{stem}.json"`; missing → warning, sha256 of bytes ≠ `source_sha256` → warning.

- [ ] **Step 4: Run** the module → PASS.

- [ ] **Step 5: Commit** `feat(evidence): lint reuse marks, label ceiling and quote length`

### Task 2: Anchor check in `evidence verify`

**Files:**
- Modify: `src/scholarly_access_agent/evidence.py` (`verify_folder`, new `quote_found`)
- Test: `tests/test_evidence.py`

**Interfaces:**
- Produces: `evidence.quote_found(quote: str, page_text: str) -> bool`; `verify_folder` check rows gain `"quote": "ok" | "missing" | None`.

- [ ] **Step 1: Write the failing tests:**
  - `test_quote_found_normalizes`: `quote_found("thermal con-\nductivity of 2.1 W/mK", "… thermal conductivity of 2.1 W/mK …")` is True (hyphen line break, whitespace, NFKC ligature `ﬁ`→`fi` also covered by a second assert).
  - `test_quote_found_rejects_absent`: unrelated text → False.
  - `test_verify_reports_quote_status`: patch `_page_text` (as existing verify tests do) to return a page containing one locator's quote and not another's; rows show `quote: "ok"` / `"missing"`; overall `ok` turns False when a quote is missing.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `quote_found` (NFKC, drop soft hyphens and `-\n`, collapse whitespace, casefold, substring). In `verify_folder`, for every checked item with a `quote`, set `row["quote"]` and count `missing` quotes in the summary as `quote_missing`; `ok` requires `quote_missing == 0`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(evidence): verify checks stored quotes on the PDF page`

### Task 3: `papers index`

**Files:**
- Create: `src/scholarly_access_agent/papers.py`
- Modify: `src/scholarly_access_agent/cli.py` (register `papers` like `evidence`: `add_parser("papers", add_help=False)` + `if argv[:1] == ["papers"]` delegation)
- Test: `tests/test_papers.py` (temp research root fixture with 2–3 topic folders)

**Interfaces:**
- Consumes: `handoff.identifiers`, `handoff.different_work`, `handoff.reading_level`, `evidence.derive_label`, `evidence._load`, `evidence.lint_record`, `lineage.workspace` root resolution (`SNU_RESEARCH_ROOT`).
- Produces:
  - `papers.build_index(root: Path, today: str | None = None) -> dict` (the `index.json` object: `{"built_on", "root", "works": [...], "warnings": [...]}`)
  - `papers.write_index(root: Path, index: dict) -> Path` (writes `_papers/` atomically, returns its path; changed 2026-12-02 after Dropbox rename locks to `write_index(root, index, stats=None)`, writing in place one file at a time, `stats` gets written/unchanged/removed/warnings)
  - work object: `{"key", "ids": {"doi", "arxiv", "openalex"}, "title", "year", "slug", "records": [...], "usage_rating": int|null, "usage_basis": [...]}`
  - record object: `{"topic", "stem", "path", "label", "level", "version_read", "access", "read_on", "read_on_source", "criteria": [{"criterion", "judgment"}], "results": [{"id", "quantity", "value", "unit", "condition", "verified"}], "locators", "quoted_locators", "lint_errors", "reused": [<record objects of copies>], "adds_reading"}`
  - CLI: `scholarly-access-agent papers index [--root DIR] [--json]`

- [ ] **Step 1: Write the failing tests:**
  - `test_groups_same_doi_across_topics`: topics A and B each hold a record with DOI `10.1/x` → one work, two records.
  - `test_preprint_and_journal_join_via_journal_version`: A's record has arXiv id + `journal_version: 10.1/x`, B's has DOI `10.1/x` → one work.
  - `test_same_title_different_doi_stays_apart` (Review Focus 1): two works, `warnings` contains `same_title_different_ids`.
  - `test_unreadable_record_listed_with_errors` (Review Focus 2): bad JSON file → record listed with `lint_errors ≥ 1`, build does not raise.
  - `test_reused_record_nests_under_root`: B's record has `reused_from: {topic: A, stem: s}` → appears only inside A's record `reused`; a non-copied locator sets `adds_reading: true`.
  - `test_read_on_falls_back_to_mtime`: no `read_on` → `read_on_source == "mtime"`.
  - `test_skips_papers_and_hidden_dirs`: `_papers/` and `.git/` are not scanned as topics.
  - `test_write_index_is_atomic` (Review Focus 5): patch the Markdown writer to raise midway → previous `_papers/index.json` still loads and is unchanged. (Changed 2026-12-02 after Dropbox rename locks: replaced by `test_render_failure_writes_nothing`, `test_non_lock_error_is_not_retried_and_keeps_previous_index_json` and `test_persistent_lock_raises_keeps_previous_index_json_and_leaves_no_tmp`.)
  - `test_markdown_links`: `works/<slug>.md` contains `[[topics/A]]`; `topics/A.md` contains `[[works/<slug>]]` and `A/A.html`; `README.md` exists.
- [ ] **Step 2: Run** `... -m unittest tests.test_papers -v` → FAIL (module missing).
- [ ] **Step 3: Implement** `build_index` (topics = root children with `evidence/`, excluding names starting `_` or `.`; union-find over identifiers, with `different_work` vetoing a merge) and `write_index` (render into `<root>/_papers.tmp-<pid>`, then rename the old `_papers` aside, rename the new in, delete the old; superseded 2026-12-02 after Dropbox rename locks by per-file in-place writes, see Global Constraints and spec §5.2). Slug: DOI lowercased with non `[a-z0-9._-]` → `-`, else `arxiv-<id>`, else `oa-<W…>`, suffix `-2…` on collision. `usage_rating` stays `null` here (Task 7 fills it).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(papers): cross-topic paper index`

### Task 4: `papers lookup` and `papers reuse`

**Files:**
- Modify: `src/scholarly_access_agent/papers.py`
- Test: `tests/test_papers.py`

**Interfaces:**
- Consumes: `build_index`, `write_index` (Task 3); `evidence.derive_label`, `evidence.lint_record`.
- Produces:
  - `papers.lookup(root: Path, ids: list[str], rebuild: bool = False) -> dict` → `{"stale": bool, "results": [{"query", "found", "work"}]}`, records sorted by `STRENGTH[level]` desc then `read_on` desc.
  - `papers.reuse(root: Path, source: str, into: Path, stem: str | None = None, today: str | None = None) -> Path` (`source` = `"<Topic>/<stem>"`; raises `ReuseError` with a message on refusal)
  - CLI: `papers lookup <id>... [--file F] [--rebuild] [--root DIR]`, `papers reuse <Topic>/<stem> --into <folder> [--stem S] [--root DIR]` (JSON output; exit 1 on refusal)

- [ ] **Step 1: Write the failing tests:**
  - `test_lookup_accepts_doi_url_arxiv_openalex`: `https://doi.org/10.1/X`, `arXiv:2206.07697`, `W123` each resolve; unknown id → `found: false`.
  - `test_lookup_flags_stale_index`: touch an evidence file after building → `stale: true`; with `rebuild=True` → `stale: false`.
  - `test_reuse_marks_copy`: resulting file has `reused_from` with `topic, stem, read_on, copied_on, source_sha256, label, via: []`; every criterion `inherited: true`; every locator `copied: true`; `results` unchanged; and `evidence.lint_folder(into)` reports no errors.
  - `test_reuse_rewrites_source_file`: `source_file: "pdfs/a.pdf"` → `"../A/pdfs/a.pdf"`.
  - `test_reuse_follows_to_root` (Review Focus 3): reuse C ← B where B was reused from A → `reused_from.topic == "A"`, `via == ["B/<stem>"]`.
  - `test_reuse_refuses_existing_target` and `test_reuse_refuses_source_with_lint_errors` → `ReuseError`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** both; `stale` = any `evidence/*.json` mtime newer than `index.json`'s `built_on` timestamp (store an epoch alongside `built_on`).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(papers): lookup and reuse with provenance`

### Task 5: Reuse shown in HTML and reference labels

**Files:**
- Modify: `src/scholarly_access_agent/lineage/page.py` (`slim_record`), `src/scholarly_access_agent/lineage/assets/page.js` (panel), `src/scholarly_access_agent/lineage/assets/page.css` (outline badge), `src/scholarly_access_agent/trace.py` (`references_table`), `src/scholarly_access_agent/evidence.py` (`labels_folder` gains `origin`)
- Test: `tests/test_lineage.py`, `tests/test_trace.py`, `tests/test_evidence.py`

**Interfaces:**
- Produces: `slim_record` output gains `"reuse": {"topic", "read_on"} | None`, each `crit` item gains `"k": "reused" | "inherited" | ""`, each `at` item gains `"cp": bool`; `labels_folder` rows gain `"origin": "direct" | "reused:<Topic>"`.

- [ ] **Step 1: Write the failing tests:**
  - `test_slim_record_reuse_fields` (test_lineage): reused record → `reuse == {"topic": "A", "read_on": "2026-11-20"}`, inherited criterion `k == "inherited"`, copied locator `cp is True`; plain record → `reuse is None`.
  - `test_page_js_reuse_copy` (test_lineage, string test on built page like existing page tests): page contains `앞선 조사 기록 재사용` and `앞선 조사의 판단`.
  - `test_references_table_marks_reuse` (test_trace): basis cell ends with `· 재사용(A)` for a reused record and is unchanged otherwise.
  - `test_labels_origin_column` (test_evidence).
- [ ] **Step 2: Run** the three modules → FAIL.
- [ ] **Step 3: Implement.** page.js: when `r.reuse`, add row `row(dl, '앞선 조사 기록 재사용', r.reuse.topic + ' · ' + r.reuse.read_on)` after `근거 수준`; give the badge an `reused` class (CSS: transparent fill, 1.5px stroke in the label color); render `k === 'inherited'` criteria in a collapsed `<details>` headed `앞선 조사의 판단`; append ` · 재사용` to locators with `cp`.
- [ ] **Step 4: Run** → PASS. Then rebuild one real map read-only to eyeball it: `scholarly-access-agent lineage page <scratch copy of a topic with one reused record>` (do not write into existing topic folders).
- [ ] **Step 5: Commit** `feat(page): show reused evidence distinctly`

### Task 6: Skill and pilot procedures

**Files:**
- Modify: `skills/snu-library-scholarly-access/references/evidence-format.md`, `.../references/research-workflow.md`, `.../references/readcube.md`, `skills/research-pilot/SKILL.md`, `skills/research-pilot/playbooks/{lineage,status,topics,novelty,calculation}.md`, `skills/research-topic-scout/SKILL.md`, `README.md`
- Test: `tests/test_skill_handoff.py` (existing doc-consistency tests must still pass)

- [ ] **Step 1:** evidence-format.md — document `quote` (≤200 chars, verbatim, for pages/sections/figure locators), `read_on`, `reused_from`, `inherited`, `reused`, `copied`, and the reuse rules of spec §5.5 in five lines.
- [ ] **Step 2:** research-workflow.md — before downloading or reading candidates: `papers lookup --file <ids>`; on a hit `papers reuse`, then §5.5; log lookups and reuse counts in the search log.
- [ ] **Step 3:** research-pilot — each playbook's read step starts with the lookup; final step runs `papers index` (next to ReadCube filing); `run.jsonl` gets `{"event": "reuse", "count": n}`; method note states "재사용으로 읽지 않은 편수". `cost estimate` unchanged.
- [ ] **Step 4:** research-topic-scout — novelty check consults `papers lookup` for related works read under other topics.
- [ ] **Step 5:** README.md — one paragraph on `_papers/` and the three commands.
- [ ] **Step 6: Run** `... -m unittest tests.test_skill_handoff -v` → PASS.
- [ ] **Step 7: Commit** `docs(skills): consult and rebuild the paper index`

### Task 7: Usage rating computation and rating plan

**Files:**
- Modify: `src/scholarly_access_agent/papers.py`
- Test: `tests/test_papers.py`

**Interfaces:**
- Consumes: `trace.citations_in` (report keys), topic `README.md` (report source), `lineage.json` (`nodes[].key`, `nodes[].evidence`, `nodes[].ref`, `verdict[].points`, `trends[].points`).
- Produces:
  - `papers.usage_rating(record_row: dict, topic: Path) -> tuple[int, str]` — rating and basis per spec §5.9: 5 = 본문 확인 and (key node's evidence stem, or node whose `ref` number `[n]` appears in a verdict/trends point); 4 = 본문 확인 and cited `[@stem]` in README.md; 3 = 발췌 확인 and cited; 2 = 인용 맥락만/초록만 확인 and cited; 1 = otherwise. A work's `usage_rating` = max over its records (reused copies count under their own topic).
  - `papers.plan_ratings(index: dict, current: dict[str, dict], ledger: dict[str, dict]) -> dict` — `current` maps DOI → `{"item_id", "rating"}` (from ReadCube); `ledger` maps item_id → `{"rating", "date"}`; returns `{"set": [{"item_id", "doi", "rating"}], "kept_user": [...], "unchanged": [...], "not_in_readcube": [...]}`.
  - `papers.record_ratings(root: Path, applied: list[dict], today: str) -> None` — merges into `<root>/_papers/readcube_ratings.json`.
  - CLI: `papers ratings-plan --current <json> [--root DIR]`, `papers ratings-record --applied <json> [--root DIR]`.
  - Note: `write_index` must carry `readcube_ratings.json` across the atomic swap (it is not regenerated). (Superseded 2026-12-02 after Dropbox rename locks: there is no swap; `write_index` never reads, copies or writes the ledger, apart from the one-time legacy cleanup that copies one in from a `_papers.old-*`/`_papers.tmp-*` dir when `_papers/` has none.)

- [ ] **Step 1: Write the failing tests:**
  - `test_usage_rating_levels`: five fixtures, one per rating level, asserting the exact number and that the basis names the condition.
  - `test_work_rating_is_max_over_topics`.
  - `test_plan_never_overwrites_user_rating`: current rating 2, ledger says 4 → `kept_user`; current empty → `set`; current equals ledger and target differs → `set`; current equals target → `unchanged`.
  - `test_ratings_ledger_survives_reindex`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(papers): usage rating and ReadCube rating plan`

### Task 8: ReadCube rating contract discovery (needs the user)

**Files:**
- Create: `docs/superpowers/notes/2026-12-xx-readcube-rating-contract.md` (findings only)

This task produces facts, not code. Stop and report if any step fails.

- [ ] **Step 1:** Ask the user to set a star rating (e.g. 3) on one item in the "Claude API Test" collection in the ReadCube app, and to say which item.
- [ ] **Step 2:** `readcube_get_paper` on that item; record the `user_data` key and value type/range (and whether half stars exist).
- [ ] **Step 3:** Find the app's write call for rating the same way readcube-mcp found `set_notes` (its `docs/reverse-engineering-report.md` method: search the app's frontend chunk for the user_data key next to `/items/` paths). Record method, host, path, body contract, source URL and offset.
- [ ] **Step 4:** Write the note: key, range, endpoint, body, source. If no endpoint is found, record that and stop the ReadCube part of the plan here (Tasks 9–10 wait); Tasks 1–7 stand on their own.

### Task 9: readcube-mcp `set_rating` patch and installer

**Files:**
- Create: `patches/readcube-mcp/0001-set-rating.patch` (against c8011208)
- Modify: `scripts/install_all.py` (`setup_readcube`: apply patches after checkout; `READCUBE_NEEDED` unchanged; add `"set_rating"` to the verify step's checks), `tests/test_installer.py`
- Patch content (in readcube-mcp): `readcube_client/endpoints.json` entry `set_rating` (from Task 8, `verification: "UNVERIFIED"`); `client.set_rating(collection_id, item_id, rating: int, **kwargs)` via `_write`, rejecting values outside the range found in Task 8; MCP tool `readcube_set_rating(collection_id, item_id, rating, authorized=False, dry_run=False)`; a `set_rating` write/readback/restore check in `scripts/verify_api.py` in the test collection.

- [ ] **Step 1: Write the failing installer tests:** `test_patches_applied_after_checkout` (mock `run`; after clone+checkout, `git apply` is called for each `patches/readcube-mcp/*.patch` in name order); `test_patch_failure_warns_and_continues` (apply returns non-zero → warning recorded in `STATUS["readcube"]`, setup still returns the path).
- [ ] **Step 2: Run** `... -m unittest tests.test_installer -v` → FAIL.
- [ ] **Step 3:** Write the patch in a scratch clone of readcube-mcp at c8011208; run that repo's own tests for client and server (`tests/test_client.py`, `tests/test_fast_writes.py`); export with `git format-patch`. Implement the installer change (`git apply --check` then `git apply`; skip already-applied patches via `git apply --reverse --check`).
- [ ] **Step 4: Run** installer tests → PASS.
- [ ] **Step 5:** With the user's go-ahead, apply the patch to the installed readcube-mcp, restart the MCP client, run the verify step against the "Claude API Test" collection, and confirm `readcube_capabilities` shows `set_rating` VERIFIED.
- [ ] **Step 6: Commit** `feat(readcube): set_rating patch for readcube-mcp, applied by the installer`

### Task 10: Rating step in ReadCube filing

**Files:**
- Modify: `skills/snu-library-scholarly-access/references/readcube.md`

- [ ] **Step 1:** After filing step 7, add: (a) skip unless `set_rating` is VERIFIED (say why); (b) `papers index`, then read each filed item's current rating with `readcube_get_paper`, write `current.json`; (c) `papers ratings-plan --current current.json`; (d) `readcube_set_rating` for each `set` entry; (e) `papers ratings-record` with what succeeded; (f) report counts: set / kept user rating / unchanged / not in ReadCube.
- [ ] **Step 2:** Dry run on one finished topic (e.g. Amorphous-structure-lineage) with `dry_run=true` on the tool; show the user the planned ratings before any real write.
- [ ] **Step 3: Commit** `docs(readcube): usage rating step in filing`
