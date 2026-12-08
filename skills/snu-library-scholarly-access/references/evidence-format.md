# Evidence record
Use a Markdown table for readers; keep JSON when reproducibility/export is requested. Minimal record:

```json
{"paper_id":"DOI/arXiv/URL", "title":"...", "version":"publisher/preprint/version/unknown", "version_read":"published/accepted/submitted/preprint/thesis/compilation/unknown", "discovered_by":[{"query":"...", "source":"...", "date":"YYYY-MM-DD"}], "access":"fulltext_pdf/fulltext_html/excerpts/secondary/abstract_only/unavailable", "read_via":"read_pdf/read_url/web_summary/citing_paper/manual/none", "journal_version":"DOI or none_found", "preprint_fallback_reason":"null/unavailable/access_restricted/tool_error/supplement",  "venue_type":"journal/conference_paper/conference_abstract/thesis/preprint/working_paper/report/book", "indexing":"SSCI/SCIE/KCI/Scopus/none/unknown", "evidence_role":"empirical/model/review/context", "criteria":[{"criterion":"...", "judgment":"met/not_met/unknown", "reason":"...", "evidence":[{"source_url":"...", "pdf_page":3, "section":"Methods", "read_mode":"pages/sections/terms/figure/caption/citing", "summary":"..."}]}], "limitations":[]}
```

**How much was read — `access` and `read_mode` decide the report label; never write the label by hand.**

| `access` | Meaning | Label (`scholarly-access-agent evidence labels`) |
|---|---|---|
| `fulltext_pdf` / `fulltext_html` with a locator read as `pages`, `sections` or `figure` | the passages behind each judgment were read whole | **본문 확인** |
| `excerpts` (or fulltext whose locators are only `terms`/`caption`) | only term-located passages or captions were read | **발췌 확인** |
| `secondary` | the paper itself was not read; its content comes from a paper that cites it (`read_via: citing_paper`, locator in the citing paper) | **인용 맥락만** |
| `abstract_only` | abstract or landing page only | **초록만 확인** |
| `unavailable` | nothing read | **미확인** |

`read_pdf(terms=…)` and `read_url(terms=…)` locate; they do not read a range. A judgment resting on them is `read_mode: terms` until the page or section is read whole. Run `scholarly-access-agent evidence lint <topic folder>` before writing the report: it rejects records whose access, locators, read_via and version disagree, and derives novelty verdicts (topic-scout) from the overlap grades.

**Numbers go in `results`.** Every number a report may cite is stored once, structured, where it was read:

```json
"source_file": "pdfs/PhysRevB.89.144303.pdf",
"results": [{"id": "gk300", "quantity": "kappa (Green-Kubo, classical)", "value": 2.1, "lo": 1.9, "hi": 2.3,
             "unit": "W/mK", "condition": "BKS, 300 K", "pdf_page": 9, "section": "Table II", "read_mode": "pages",
             "verified_by": null}]
```

The same shape holds in any engineering field, e.g. `{"id": "fl300", "quantity": "fatigue life", "value": 1.2e6, "unit": "cycles", "condition": "Ti-6Al-4V, 300 MPa, R = 0.1, as-built", ...}` or `{"id": "eff1k", "quantity": "peak efficiency", "value": 98.7, "unit": "%", "condition": "GaN half-bridge, 1 kW, 400 V", ...}`.

`value` is the number as printed (a range may be a string, "14-24"); `lo`/`hi` an uncertainty or range when given; `condition` what the number depends on (temperature, size, method, sample). A number you computed from the paper's numbers (a ratio, a difference) is not a result of that paper: write it in the report as your own calculation with its inputs cited. `source_file` (path inside the topic folder) lets `scholarly-access-agent evidence verify <topic folder> --write` re-read the page and confirm each value is printed there; it records `verified_by`.

`version_read` names the version you actually read: `published` (version of record), `accepted` (accepted or author manuscript, postprint, PMC author manuscript), `submitted`, `preprint`, `thesis`, `compilation` (a handbook or review table quoting the value), `unknown`. Keep the details (repository, ID) in the free-text `version`. `evidence lint` checks the value, warns when it contradicts the `version` text, and requires `preprint_fallback_reason` whenever an `accepted`, `submitted` or `preprint` version was read for a work with a journal DOI (an error when `version_read` is set, a warning when it is inferred from `version`).

`venue_type` is what the item is, not where you read it (a journal article read on arXiv is still `journal` with `version: preprint`). `indexing` comes from the journal's listing (Web of Science, Scopus, KCI), checked once per journal; `unknown` when not checked. `evidence_role`: `empirical` measures or estimates the effect asked about, `model` derives it, `review` summarises others, `context` (history, governance, critique, commentary) explains the setting but is not evidence for an effect. Author names: as printed; Korean authors in Hangul with the romanised form the paper uses in parentheses, e.g. `이도경 (Lee, Dokyung)`.

PDF page means one-based file page, not printed journal pagination. For HTML full text cite the section name returned by `read_url` (and arXiv version). Mark `read_via: web_summary` when only a model-written page summary was seen; it is a locator, not body evidence. Record source version and exact file used. Cite only evidence actually read. Prefer concise paraphrases over long excerpts. A fulltext record may still have unknown criteria. Retrieval/term matches alone never set a criterion to met. Evidence in a preprint cannot be attributed to an unread publisher version.

**Conflicting results.** Verdicts on disagreeing results live in `<topic>/data/conflicts.json`. Its `checks` list is written by `evidence conflicts --log`; you write `conflicts`, one entry per judged pair or group:

```json
{"checks": [{"quantity": "force MAE", "condition": "MPtrj", "unit": null, "tol": 0.1, "rows": 9, "pairs": 2, "run_on": "2026-12-08"}],
 "conflicts": [{"id": "k1", "claim": "force MAE of model M on the MPtrj test split", "verdict": "contested", "status": "open",
                "metric_note": "same split and model; the second paper re-evaluated with a newer checkpoint",
                "sides": [{"key": "kim2025", "rids": ["fmae"], "says": "30 meV/Å"},
                          {"key": "lee2026", "rids": ["fmae_re"], "says": "52 meV/Å"}]}]}
```

- `verdict`: `contested`, `explained`, `extraction_error` or `same_source`.
- `status`: `open`, `partly` or `resolved`.
- `metric_note`: what differs between the sides, or why they are comparable. It is required for `explained` and `same_source`.
- `sides`: at least two. Each side names an evidence key, the `results` ids it rests on, and what that side says.

`evidence lint` rejects unknown keys or result ids, and warns when a `contested` side is not read in full text (본문 확인) or an `extraction_error` is still open.

**Anchors, dates and reuse.** `quote` (optional, on a locator or a `results` entry): the passage as printed, verbatim, at most 200 characters; write it for every `pages`/`sections`/`figure` locator and result. `evidence verify` looks for it on the PDF page; it never affects the label. `read_on` (`YYYY-MM-DD`): the day the paper was read; write it in every new record. A record made by `papers reuse` carries `reused_from` {topic, stem, read_on, copied_on, source_sha256, label, via} (the original record, never a copy of a copy), `inherited: true` on each copied criterion (the earlier topic's judgment) and `copied: true` on each copied locator. `evidence lint` checks all of it.

**Reusing a record (`papers reuse`).**
1. Facts (methods, conditions, `results`, locators, quotes) are used without re-reading. A result with no `verified_by` must pass `evidence verify` before a report cites it; if its PDF is missing, do not cite it.
2. Judgments are made for the new question. An `inherited` criterion is not evidence for it (only its locators' facts may be cited).
3. Same question as an inherited criterion: drop `inherited`, set `reused: true`, keep judgment and locators, and add the reason to `reason`. Different question: read only the located page or section, then write a new criterion with new locators (no `copied`, no `reused`).
4. Reading depth is inherited and never raised by reuse alone: a higher label or `access` needs new, non-copied locators that read it (`reuse_label_above_source`).
5. A report labels a reused source "· 재사용(<Topic>)" after its read-depth label (`evidence labels` shows `origin`).
