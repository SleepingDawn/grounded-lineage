# Budget: estimate, measure, shrink, learn

Tokens are the unit of the estimate. Plan-limit percent is what the user actually runs out of, so the cap is in percent once a conversion is known; other sessions on the same account also move the percent, and only the Claude desktop app can read it (`get_usage`).

All commands are `scholarly-access-agent cost …` (executable path in this skill's `references/local-runtime.md` when installed).

## Before spending

1. **Remaining limit.** With `get_usage`: remaining = 100 − the 5-hour window's `percentUsed`; note the weekly windows too. Without a live usage reading, leave the remaining percentage unset unless the user supplies it. A configured percentage can still be used with a calibrated rate already in the ledger.
2. **Estimate, one per run.** `scholarly-access-agent cost estimate --playbook <status|topics> [--preset deep] [--remaining-pct R] [--cap-pct C] [--cap-tokens T]`. The topics estimate includes the review stages unless `--skip-status` is given; `--records N` (the review's evidence-record count) goes with `--skip-status` only.
3. **The cap.** Pass the starting limits together. The estimator applies the smallest token-equivalent value in `cap_sources`: explicit `cap_tokens`, configured `cap_pct`, and half of `remaining_pct` at the start. A positive percentage needs a calibrated rate from the ledger. When a rate is unavailable, `unconverted_caps` and `cap_note` identify unresolved percentage limits, and any explicit token cap still applies. Zero is an applicable limit. Keep the original constraints and accumulated spending for the whole run.
4. **Show it at checkpoint ①:** tokens by stage and role, "보정 중 (n/m 단계)" while stages are uncalibrated, and the cap and how it was set. If the estimate exceeds the cap, recommend reduced counts only when `reduced.fits` is true. If they still exceed it, show the shortfall and stop before starting a research batch.

## While running

- **Measure each stage.** Sub-agent stages: sum `subagent_tokens` from the Agent results. Main-agent stages: the growth of `get_usage` → `context.tokensUsed` over the stage, with `--note context-delta`. It is a lower bound: every main-agent tool call re-reads the whole session context, so in a long session the real cost of a main stage is many times its context growth (a first real run in a ~350k-token session measured 15% of the 5-hour limit for ~380k recorded tokens). Prefer the plan-% change for main stages when it is readable, and start research runs in a fresh session. A negative delta (compaction) is recorded as 0 with `--note compacted`. Plan-% change over the stage when readable.
- **Record it:** `scholarly-access-agent cost record --run <id> --stage <stage> --tokens <n> --estimated <stage estimate> --model <model actually used, e.g. fable for a Fable main session> [--plan-pct <delta>] [--note …]`. One record per stage: a stage with both a sub-agent and main-agent part (e.g. `gap_check`) records their sum. Stages: `plan_screen`, `locate`, `read`, `synthesize`, `matrix`, `gap_check`, `cards`, `novelty_search`, `novelty_read`, `feasibility`, `critique`, `report`; setup, the estimate and checkpoint ① are counted in `plan_screen` (or `matrix` when the review already exists); checkpoint ② in `gap_check`; ranking and the readiness gate in `critique`.
- **Resolve a missing rate in-run.** Once a stage records both tokens and plan-% change, rerun the estimate with the original token and percentage inputs, including the original remaining percentage. Apply the new minimum without raising a numeric cap already in force. Continue counting spending from the start. A calibrated conversion is still an estimate; when actual usage is unavailable, report it as unmeasured.
- **Budget rule, before each batch or stage:** if spent so far + the remaining stages' estimate exceeds the cap, re-run `cost estimate` with the remaining counts and `--cap-tokens <max(0, cap − spent)>`. Continue with the `reduced` counts only when they fit (order: figures, PDFs, empty cells checked, cards, shortlist, papers read, screened; novelty search rounds never drop below three; a reduced card count overrides research-topic-scout's 5–8). Log `event: degrade` with old and new counts.
- **Allowances in briefs.** Split the current (possibly reduced) counts evenly across the reader batches: each brief names its papers and its share of PDFs and figures. Locators get fixed allowances: 2–3 searches per empty cell; 3–5 novelty rounds per card.
- **Stop rule:** when the 5-hour window has under 10% left, any weekly window over 95%, or `reduced` cannot fit at its floors (5 papers read, 20 screened, 3 cards, 3 cells): finish the current batch, write what exists, log `event: stop` with the next step, and tell the user how to resume ("research-pilot 이어서 <Topic>"). If the 5-hour window resets during a run, the cap stays as set at the start; only the stop rule reads the new window.

## After the run

`scholarly-access-agent cost report --run <id>` prints estimated vs measured per stage and the calibration the next estimate will use (median measured/estimated per stage over the last 10 runs). Put the totals in the final report's method note.

Ledger: `<research root>/.cost/ledger.jsonl`, shared by all topics so every run improves the next estimate.
