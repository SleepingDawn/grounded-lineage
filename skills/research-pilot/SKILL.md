---
name: research-pilot
description: Use when the user wants a literature review or research-topic recommendation run end to end with little supervision — "알아서 조사해줘", "현황 조사부터 주제 추천까지", "자동으로", "run the whole research pipeline", "추천대로 자동" — when they ask what a research run will cost before it starts (예행, dry run, 비용만 먼저), or when they ask to resume an interrupted research run.
---

# Research pilot

## Overview

One entry point that picks a playbook, runs the research skills in order, and stops at most twice for the user with a recommended option first. The pilot estimates the budget, applies the run's cap when planning each stage, and records measurable usage. The research skills do the work.

**REQUIRED SUB-SKILLS:** snu-library-scholarly-access (all reading, access rules, reports) and, for topics, research-topic-scout. Models and efforts: snu-library `references/research-models.md`; the `<research root>/research-pilot.md` settings file overrides them.

## Dry run

Handle a dry run (예행, "비용만", `--dry-run`) before entering any execution playbook or resuming a run. Select the playbook for the estimate from the request. Use the request, local settings and prior run metadata already on disk.

Use the read-only `scholarly-access-agent cost estimate` command for status and topics. For lineage and novelty, use the estimator counts in the corresponding playbook's Estimate step without running its other steps. For a new lineage with no local seed, leave seed selection pending and estimate from the planned reading allowance. For a calculation dry run, estimate compute from the supplied or already-local inputs and mark missing parameters as assumptions or unknowns.

Keep the project and ledger read-only. Skip searches, seed lookup, external access probes, paper retrieval, folder setup, archiving, run logs, settings updates and rendering. Report the plan, estimated budget, applicable cap and unresolved inputs, then end the turn. Auto-recommend applies only to execution.

## Route

| Request | Playbook |
| --- | --- |
| field status, trends, literature review, "what is known about X" | [playbooks/status.md](playbooks/status.md) |
| research topics, gaps, next project, "what should I work on" | [playbooks/topics.md](playbooks/topics.md) |
| resume, "이어서" | the playbook named in the topic folder's `run.jsonl`; continue after its last logged step (`event: done` means finished) |
| where a concept came from, how it branched, what is mainstream now; the research flow of a topic (연구 흐름) | [playbooks/lineage.md](playbooks/lineage.md) |
| is this one idea new, has someone done X | [playbooks/novelty.md](playbooks/novelty.md) |
| turn a recommended topic or a paper's method into calculations | [playbooks/calculation.md](playbooks/calculation.md) |

For execution, follow the selected playbook. When two readings are plausible and the choice is reversible, pick one and state it briefly before continuing.

## Research priorities

For literature work, rank plans by **factual accuracy and quality of synthesis, then budget, then elapsed time**. Compare cost after establishing comparable evidence and synthesis, and time after cost. Apply the user's cap throughout. Use [references/research-quality.md](references/research-quality.md) to plan decisive evidence, review the synthesis before delivery, and decide what can be reported if scope needs to shrink.

## Settings

`<research root>/research-pilot.md`, where the research root is `SNU_RESEARCH_ROOT` (default `~/Documents/research`). Create it when the user first answers a settings or profile question at checkpoint ①; until then, defaults apply:

```markdown
checkpoints: ask            # ask | auto-recommend
cap_pct: 30                 # optional per-run cap, % of the 5-hour plan limit
cap_tokens: 1500000         # optional per-run cap in tokens (works without get_usage)
roles:                      # optional overrides of research-models.md
  reader: opus @high
profile:                    # used by topics; reused every run
  compute: <clusters, GPUs, allocation>
  data: <datasets or results the user already has>
  direction: <advisor or group direction>
  horizon: <e.g. 6 months>
  exclude: <topics to avoid>
```

## Checkpoints

A playbook stops only at its checkpoints, never elsewhere: not for reversible choices, not for routine access failures (record them and move on). The exceptions are the access rules in snu-library (login renewal is the user's: when a tool result carries `user_action_required` or a reader reports `LOGIN_EXPIRED`, tell the user in your next message with the re-login command and recommend renewing now, without stopping the run) and the budget stop in [references/cost.md](references/cost.md).

At a checkpoint, show what was decided and the numbers, then offer:
1. **추천대로 진행 (Recommended)** — the pilot's recommendation, stated concretely;
2. one or two real alternatives;
3. the user's own input (free text).

In Claude Code use AskUserQuestion with the recommendation first; elsewhere a numbered list where 1 is the recommendation.

**Auto-recommend.** When the settings say `checkpoints: auto-recommend`, or the user said "추천대로 자동", "끝까지 자동", "auto" for this run, take option 1 at every checkpoint without asking: post the checkpoint summary as a short status message (what was chosen, the numbers) and keep going, log it as `auto` in `run.jsonl`, and mark it in the final report's method note ("checkpoint ② auto-accepted: axes …"). When a run makes two reports (review + topics), the marks and the cost totals go in the last one.

## Run log

`<Topic>/run.jsonl`, one JSON object per line: `{"ts", "run", "playbook", "step", "event": "start|checkpoint|stage|degrade|stop|reuse|done", ...}`. Checkpoints record the options and the choice (`user` or `auto`); stages record the cost-ledger entry. A resumed run reads it to find its place. Run id: `<Topic>-YYYYMMDD-HHMM`. After each paper-index lookup, log `{"event": "reuse", "count": n}` (records reused from earlier topics); the final report's method note states the total as "재사용으로 읽지 않은 편수". It is measured, so `cost estimate` and the dry run do not include it (a dry run does not search or look up).

## Sub-agents

Every sub-agent's brief begins with the output of `scholarly-access-agent pack reader`, pasted unchanged, then the shared task line, then the part that differs (papers, folder, allowance) — the brief layout, launch order and file handback in snu-library `research-workflow.md` ("Delegating reading"). Pass the role's model and effort explicitly. [worker.md](worker.md) adds the pilot-specific rules.

## Fresh session

The main agent's every tool call re-reads the session's whole context. When a run would start in a session already holding a long conversation (over ~100k tokens of context), say once that the same run costs several times less in a fresh session, offer to continue there (with the topic folder and settings it needs), and continue here if the user prefers.

## Stage handoff

A topics run that first builds its review is two stages. When the review stage ends with the main context above ~100k tokens, log `event: handoff` in `run.jsonl` (next step, settings, folder) and offer to continue in a fresh session ("research-pilot 이어서 <Topic>"): the evidence records, the log and the settings file carry everything the next stage needs. Under auto-recommend, take the handoff when the client can start a session; otherwise continue and say once that it costs more.

## Judge steps in the main agent

When the session runs on the `judge` row's model or stronger (Opus), the main agent may do `judge` work itself (verdicts, ranking, feasibility, critique) instead of spawning a sub-agent; record it under the same stage and say so in the method note.

## Budget

Estimate before spending, measure each stage, shrink before exceeding: [references/cost.md](references/cost.md). The estimate is shown at checkpoint ①; spent vs remaining at checkpoint ② and in the report.
