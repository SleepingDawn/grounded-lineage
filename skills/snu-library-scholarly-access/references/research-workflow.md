# Research workflow
For a reading list or a question about what one named paper says, use the Quick preset (Quick searches, below). For trends, distinguish established directions from recent individual claims. For systematic reviews, record database coverage, full queries, date, counts and exclusion reasons; ranked web search alone is not exhaustive.

Log each query, source, date, and candidate DOI/arXiv ID/URL. Normalize DOI case and resolver prefixes. Merge exact identifiers; title similarity alone needs author/year verification. Keep preprint versions and publication versions linked but separate; do not silently transfer page or section evidence between versions.

**Version priority (journal first).** If a peer-reviewed journal version exists, it is the version to read and cite: try PMC/Europe PMC (`read_url`), then the publisher page, open access or subscription (`download_pdf` → `read_pdf`), subject to access-and-auth.md; the per-publisher route is in publisher-routes.md. Fall back to the arXiv/preprint only when the journal version is unavailable, access-restricted, or retrieval fails, and record the reason (`access restriction` vs `tool error`). A preprint may still be read to supplement content missing from the journal version (e.g., an appendix); mark such evidence as preprint. Sub-agents must follow the same priority and report which version they read.

**Earlier readings (paper index).** Before downloading or reading any candidate, look the shortlist up in one call: `scholarly-access-agent papers lookup --file <ids.txt>` (DOI, arXiv or OpenAlex ids; `--rebuild` when it reports `stale`; `ambiguous` means more than one work matched, so check the title). Take the record with the highest reading level. Skip a hit that already has a record in this topic: reusing it again would duplicate it. If a hit's `also` list or its records show a nested copy with `adds_reading: true`, note that `reuse` copies from the original and drops that copy's fresh locators: read those locators from the copy itself instead of re-reading the paper. On a hit with no lint errors run `scholarly-access-agent papers reuse <Topic>/<stem> --into <this topic folder>` and follow the reuse rules in [evidence-format.md](evidence-format.md) (`--into` must be the topic folder directly under the research root); read only what those rules still require. Log in the search log which ids were looked up, which were found and how many records were reused (research-pilot also logs that count in `run.jsonl` as `{"event": "reuse", "count": n}`).

## Source quality

- **What carries a conclusion.** Summary bullets, verdicts and the current answers of a topic report rest on peer-reviewed items (`venue_type` journal or full conference paper in fields where proceedings are refereed), read in full text. Conference abstracts and talks, preprints, working papers, theses and anything read only as an abstract may appear, but only marked **예비 근거** (preliminary) in their own row or block, never alone behind a number in the summary.
- **Recent work.** Show the newest studies (last ~2 years) explicitly, because readers want them, in a "최신·예비 근거" block when they are not yet peer-reviewed or were read only as abstracts. Do not drop a strong recent journal article to make room for it, and do not promote an abstract to fill the "recent" slot.
- **Role.** Only `empirical`/`model`/`review` items answer a question. `context` items (governance, history, critique) go in a context paragraph, not in an evidence table.
- **Korean setting.** When the question concerns Korea (a Korean city, policy or dataset), search Korean sources as their own route: KCI (kci.go.kr), RISS, DBpia and ScienceON, with Korean keywords, and prefer KCI-listed (등재/등재후보) journal articles. A conference talk or proceedings abstract is used only when no journal article covers the point, marked 예비 근거. Write titles and authors as printed (Hangul) with the romanisation in parentheses.
- **Metadata check before delivery.** Run `scholarly-access-agent refs check <topic folder>/evidence` (Crossref by DOI): it compares title, year, first author, venue and item type with each record and suggests `venue_type`. Fix every mismatch; records without a DOI (many Korean items) are listed for a manual KCI/RISS check. It also asks OpenAlex about each DOI: a `retracted` record is not evidence (remove it, or say it was retracted where it must be mentioned), and a journal flagged with h-index < 10 and 2-year citedness < 0.5 needs a manual check of its indexing (Scopus/WoS) and editorial board before anything rests on it; young journals look like this too, so it is a prompt, not a verdict. Papers found only by web search get the same check; they are where predatory or hijacked journals most often come in.

## Tiers and budgets
State the budget at the start (which preset, with its numbers) and report what was actually spent. When more than about 15 papers will be read, run `scholarly-access-agent cost estimate --playbook status` (with `--read`/`--pdf` set to the planned counts) first and give the user the estimate with the budget; after the run, `cost record --run <Topic>-YYYYMMDD-HHMM --stage read --tokens <summed sub-agent tokens>` so later estimates are calibrated.

**Revising an earlier report.** Do not read everything again. Move the previous README, report file and evidence into `archive/`. Records already in the current format stay as they are. Older records are converted (one record per paper) where their locators allow it, and re-read only where they do not. Then read only: (1) papers new since the last version, (2) preprints whose journal version has since appeared (`resolve` each one), (3) records whose criteria were `unknown` or whose access was `unavailable`, and (4) claims the previous version is suspected of getting wrong. The change log says what was reused, converted and re-read.

| Tier | Purpose | Tool | Default (trend review) | Deep | Context cost |
| --- | --- | --- | --- | --- | --- |
| 1 Screen | relevance from metadata | native search, publisher/arXiv abstract pages | 50–100 candidates | 150–250 candidates | ~100–300 tokens each |
| 1b Expand | papers the search missed | `lineage expand` on central seeds | 3–5 seeds, top 40 | 5–8 seeds, top 80 | ~100–300 tokens each |
| 2 Text | locate and read evidence | `read_url` outline → `terms` → `sections` | 15–30 papers | 40–60 papers | ~1–4k tokens each |
| 3 PDF | paywalled, page citation, broken HTML | `download_pdf` → `read_pdf` | ≤ 10 papers | ≤ 30 papers | ~2–6k tokens each |
| 4 Figures | figure decides the claim | `image_url` / page image | ≤ 5 figures | ≤ 15 figures | ~1–2k tokens each |

**Choosing the preset.** Use **Quick** when the request is a reading list or one claim, as defined in Quick searches below. Use **Deep** when the user asks for maximum or exhaustive effort in any wording ("최대로", "철저히", "깊게", "빠짐없이", "max effort", "thorough", "exhaustive"). Everything else, including any request for synthesis, comparison, status or trends, is **Default**. Numbers the user gives override any preset, tier by tier. Under Deep:
- Tier 2–3 reading always goes to sub-agents (below), whatever the count.
- Before recording a paper as `초록만 확인` or `미확인` after `blocked`, `login_required`, `no_pdf_found` or `unsupported_domain`, try every open-copy route in publisher-routes.md (PMC/Europe PMC, HAL, repository, arXiv/preprint).
- Stop on three, not two, successive query refinements without new relevant evidence (Searching and stopping).

**Citation expansion (Tier 1b).** Ranked web search misses central papers that use other wording and favours what is visible on the web. In every review except a quick search, once Tier 1 has a first shortlist, pick 3–5 seeds (Deep: 5–8): the most central peer-reviewed papers or reviews for the question, not simply the most cited. Run

`scholarly-access-agent lineage expand <seed DOIs> --known <topic>/evidence --since <first year in scope> --out <topic>/data/expansion.json` (add `--known` for any other file listing screened DOIs, `--top 80` under Deep)

It takes one hop: each seed's references and up to 40 of its citing papers (half most-cited, half newest), ranked by `score` = `links` (how many seeds a paper connects to) plus a small citations-per-year bonus; already screened papers (DOI, arXiv ID, OpenAlex ID or title) are hidden. Screen the new rows like other Tier 1 candidates: `links` ≥ 2 marks a paper several seeds depend on or build on; a high `cites_per_year` among citing papers marks recent follow-up work. Log the run as a query (source `OpenAlex expand`, seeds, date), and in the report say how many shortlisted papers came only from expansion. Skip it for a quick factual search; if OpenAlex is unavailable (exit code 3 = daily quota), say so and continue. Questions about origins and branches use `research-lineage`, which collects a much larger citation corpus.

**Measured search (Tier 1c).** Every review except a quick search measures its main queries instead of judging coverage by feel. `lineage expand --out <topic>/data/expansion.json` also saves the fetched neighbourhood as `<topic>/data/corpus.json` (unless a lineage corpus is already there); on it:

- Freeze an independent gold set first when two reviews of the topic exist: `scholarly-access-agent lineage gold freeze <topic>/data --from-file gold.txt` (papers on the topic both reviews cite).
- Test the 2–4 main queries in one call: `scholarly-access-agent lineage query-test <topic>/data '<q1>' '<q2>' --label q1 --label q2 --drop-blocks --focus '<topic regex>'`. It reports precision (share of the top results citing the field's core papers, independent of wording), recall on the gold, novelty (in-field results not yet collected; SATURATED below 10% at precision ≥ 50%), when the gold covers other years than the results (`gold era`), and query blocks flagged `ANCHOR` (dropping them reveals many on-topic works: one community's name for the concept; rewrite by what the work does). Describe concepts by function, not only by the topic's name, and test the blocks in pairs too.
- Before writing, run `scholarly-access-agent evidence coverage <topic>` (offline; add `--era-focus origin` or `current` when the question is about one era only). It summarises the measured search and warns when the read records miss the field's recent work or its foundations (works cited by several seeds), listing the unread candidates. Citing papers in the expansion are sampled half newest, so the field's recent share there is high by construction; the warning fires on the read records, not on that share.

State in the method section what was measured: queries tested, precision, recall and its gold, saturation or not, and any anchor or era warning left standing.

Deep reads more of what is accessible; it never widens access. Bot checks, `login_required` and publisher AI-use restrictions (access-and-auth.md) apply unchanged.

Keep `max_chars` small (4–8k) for term searches and raise it only for the sections you must read whole. Prefer one `sections` call over repeated term calls once you know where the evidence is.

## Quick searches
Quick has two kinds. Decide which before the first search.

| Kind | The request | Screen | Read in full text | PDF | Figures |
| --- | --- | --- | --- | --- | --- |
| **Reading list** | papers to read or what exists: "논문 몇 개 찾아줘", "뭐 읽으면 돼", "find papers on X", "what should I read" | 20–30 candidates, rank 5–15 | 0 | 0 | 0 |
| **One claim** | what a named paper (or two or three) says or whether it reports something: "이 논문에 X 나와?", "cutoff가 몇이야?", "does paper P report Q?" | ≤ 10 | 1–3 papers, only the sections that answer | ≤ 3 | ≤ 2 |

Quick runs no citation expansion, measured search, `evidence coverage`, `cost estimate` or sub-agents. It still runs `papers lookup` on the candidates and reuses earlier records (Earlier readings). In a one-claim check, version priority and the access rules apply unchanged.

**Search rounds.** Before the first search, rate retrieval difficulty from 1 to 10 and write it in the search log. 1 is a paper named by title. 10 is a concept whose name differs between communities. After the initial round, the difficulty caps the follow-up rounds:

| Difficulty | Follow-up rounds |
| --- | --- |
| 1–3 | 0 |
| 4–7 | 1 |
| 8–10 | 2 |

The cap is a ceiling, not a target: stop once the list or the answer is solid. Each follow-up round targets one concrete missing thing: an acronym, method, material system, benchmark, venue or title phrase. Several queries for that one gap count as one round. Rewording an earlier query is not a round. The date window and inclusion criteria stay fixed across all rounds.

**Query wording.** Build keyword queries from terms in the user's request or in earlier results. Search an acronym as written, and add its expansion only after a result shows that expansion. When a query mixes an acronym with other words, run one more query in the same round made only of the acronym and method names (`SevenNet MPtrj` beside `SevenNet MPtrj cutoff radius training set`). Rank or cite only papers that a search or `resolve` returned in this run, never one recalled from memory.

**Reading-list reply.** Answer in chat with a ranked list of 5–15 papers. Each entry gives:
1. rank, first author and year, and title;
2. venue, or "preprint" with its journal DOI when one exists;
3. a DOI or arXiv link;
4. one line, taken from the title or abstract, on why it is on the list;
5. the label **초록만 확인**.

Close with one line giving the difficulty, the rounds used, and the fact that no paper was read in full text. A reading list makes no topic folder, no HTML report and no ReadCube entries: its papers were screened, not used. Offer in one line to check the top papers as one-claim reads, or to run a Default review.

**One-claim reply.** Answer in chat. Put the answer first: yes or no, or the value with its unit. Then, for each passage the answer rests on, give:
- the citation (author–year [n], section or page);
- the version read;
- the access label;
- the level tag.

"Not reported" needs the sections that would hold the answer read, in the main text and the SI. A term search with no hits is not enough. When those sections were not read, the answer is **미확인**, with what was searched.

Record each paper read in the shared topic folder `Quick-checks` under the research root. Create it with `scholarly-access-agent lineage init Quick-checks --no-lineage` (safe to rerun) and give it a row in `<root>/README.md` the first time. Write one evidence record per paper and run `evidence lint`, so later reviews find the reading through the paper index. File the paper in the ReadCube list `snu-research-agent/Quick-checks` with its note. Make no HTML unless the user asks.

**Leaving Quick.** If the user follows up with synthesis or comparison, or the capped rounds left the list thin, say so and offer a Default review. That review reuses the Quick search log and records.

## Delegating reading to sub-agents
When the Tier 2–3 list exceeds about 15 papers, split it into batches of 4–6 papers per sub-agent. Dispatch only after citation expansion (Tier 1b) and the measured search (Tier 1c) are finished: a paper they surface after the batches are out costs one more serial batch. Before dispatching, run the session preflight (`doctor` with `probe_url`, publisher-routes.md) so subscription papers do not end at the abstract, and `scholarly-access-agent resolve <DOI>` for each paper so the brief carries its route instead of a locator agent finding it.

**Brief layout (prompt caching).** Caching matches identical prompt prefixes only, so every brief has the same opening bytes:
1. the output of `scholarly-access-agent pack reader`, unchanged (same text, same order, nothing inserted);
2. one fixed line of shared task context (question and criteria — identical across the batches of a run);
3. last, the part that differs: this batch's papers with their `resolve` routes, output folder, allowance.

Readers then need no other skill file, and every brief after the first reuses the cached prefix.

**Launch order.** A cache entry is readable only once the first request using it has started responding; briefs sent at the same moment all pay in full. Launch the first batch, wait until it has made its first tool call, then launch the rest together.

**Handback through files.** Readers write their evidence records into `<topic>/evidence/` and return at most 10 lines (paths, counts, blocked items). The main agent reads the records through `evidence lint`, `evidence labels` and `report trace`, not by pasting them into its context: everything in the main context is re-read on every later call. Sub-agents must not write the synthesis. The main agent merges records, resolves version conflicts, spot-checks the 3–5 numbers the conclusion rests on (`scholarly-access-agent evidence verify <topic folder> --write` for records with a local `source_file`; otherwise `read_url`/`read_pdf`, noted in the record's `verified_by`), then writes the synthesis with citation keys (report-pdf.md) and runs `report trace`. Sub-agents follow the same access rules; delegation never relaxes them.

## Models and reasoning effort
Sub-agent judgments (is this a method the study used, which version was read) become report evidence, and the main agent re-checks only a few numbers, so readers run as strong as the main agent.

Every agent's model and effort come from [research-models.md](research-models.md): the main agent is `main`, Tier 2–3 readers are `reader` (opus, `high`), and agents that only find candidates, resolve DOIs, find open copies or fetch pages are `locator` (sonnet, `medium`). Pass the row explicitly at every spawn.

## Searching and stopping
Search question variants and competing results. For trends use current-year/preprint coverage alongside recent peer-reviewed evidence. Screen titles/abstracts, then inspect the shortlist's main Methods/Results and relevant supplements. Record what was actually read. Term results are locators, not a quality score.

Stop at the requested scope/budget or when two successive query refinements (three under the Deep preset) yield no new relevant evidence. With measured queries (Tier 1c), a query that reaches novelty < 10% at precision ≥ 50% is the stronger stopping signal; a low novelty with low precision means off-topic results, not saturation. Keep plausible unread papers explicitly marked. Never equate inability to access with exclusion for scientific reasons.

**Conflicting results (Default and Deep; not Quick).** Before writing, check the numbers the conclusions rest on against the other records:
1. From the field checks, name the 3–8 comparisons the summary and section answers rest on, e.g. a model's force MAE on one test split, a property of one material at one temperature.
2. Run each comparison once: `scholarly-access-agent evidence conflicts <topic> --quantity '<regex>' [--condition '<regex>'] [--unit <unit>] --log`. It lists the matching `results` across records and the pairs whose ranges do not overlap: `disagree`, or `sign` when only the sign differs. meV is compared in eV. `--log` records the check in `data/conflicts.json` for the method section.
3. Judge every flagged pair (`main`, or the `judge` row) against the field checks, and write the verdict into `data/conflicts.json` (evidence-format.md, "Conflicting results"):
   - `explained`: the sides differ in condition, method, metric, split or sign convention; name the difference.
   - `contested`: comparable setups that still disagree. Read both sides in full text before you call it contested.
   - `extraction_error`: the record holds a wrong value. Fix it from the page, then set `status: resolved`.
   - `same_source`: one side only quotes the other.
4. `evidence lint` checks the file. `evidence conflicts <topic> --table` prints the 쟁점 table for the report (report-pdf.md).
5. The method section says which comparisons were checked and how many pairs got each verdict.

Synthesize by supported theme, limitations and conflicting evidence. Link original sources and identify preprints. For comparisons hold question, cutoff date and candidate budget fixed; distinguish coverage, body support, corrections and runtime. A single comparison is not a general accuracy benchmark.
