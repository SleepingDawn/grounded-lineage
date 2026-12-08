"""Find disagreeing numbers between evidence records, and check the verdicts recorded for them.

  scholarly-access-agent evidence conflicts <topic> --quantity RE [--condition RE] [--unit U] [--tol 0.1] [--log] [--json]
  scholarly-access-agent evidence conflicts <topic> --table

The search is one comparison the review's conclusions rest on, named by the agent: the
`results` whose `quantity` matches RE (and `condition`, `unit` when given) are collected
across records, and pairs from different records whose ranges do not overlap are listed
(`disagree`; `sign` when the magnitudes agree and the signs differ). Values are compared
only within one unit. It finds candidates; the verdict on each (contested, explained,
extraction_error, same_source) is the agent's, written to `<topic>/data/conflicts.json`,
which `evidence lint` checks and `--table` turns into the report's 쟁점 table.
Format: skills/snu-library-scholarly-access/references/evidence-format.md ("Conflicting results").
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from . import evidence as ev

FILE = Path("data") / "conflicts.json"
VERDICTS = ("contested", "explained", "extraction_error", "same_source")
STATUSES = ("open", "partly", "resolved")
NOTE_REQUIRED = ("explained", "same_source")
VERDICT_KO = {"contested": "상충", "explained": "설명됨", "same_source": "같은 출처"}
STATUS_KO = {"open": "미해결", "partly": "부분 해결", "resolved": "해결"}
DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", re.IGNORECASE)


def norm_unit(unit: Any) -> str:
    text = str(unit or "").replace("Å", "A").replace("Å", "A")
    return "".join(text.split())


def canonical(unit: str) -> tuple[str, float]:
    """(unit to compare in, factor): meV-based units are compared in eV."""
    if unit.startswith("meV"):
        return "eV" + unit[3:], 1e-3
    return unit, 1.0


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def interval(result: dict) -> tuple[float, float] | None:
    """(lo, hi) of a result: its stated range, else its value; None when it is not numeric."""
    lo, hi = _number(result.get("lo")), _number(result.get("hi"))
    if lo is not None and hi is not None:
        return (min(lo, hi), max(lo, hi))
    value = _number(result.get("value"))
    return (value, value) if value is not None else None


def _work(paper_id: Any) -> str:
    return DOI_PREFIX.sub("", str(paper_id or "").strip()).lower().rstrip("/")


def _records(topic: Path) -> dict[str, dict]:
    _, folder, _ = ev.resolve_folders(topic)
    out = {}
    for file in sorted(folder.glob("*.json")) if folder else []:
        data, problem = ev._load(file)
        if not problem and isinstance(data, dict):
            out[file.stem] = data
    return out


def _compare(a: dict, b: dict, tol: float) -> tuple[str, float] | None:
    (al, ah), (bl, bh) = a["range"], b["range"]
    am, bm = (al + ah) / 2, (bl + bh) / 2
    if am * bm < 0:
        big = max(abs(am), abs(bm))
        if abs(abs(am) - abs(bm)) <= tol * big:
            return "sign", round(abs(am - bm) / big, 3)
    gap = max(bl - ah, al - bh)
    scale = max(abs(al), abs(ah), abs(bl), abs(bh))
    if gap > 0 and scale > 0 and gap / scale > tol:
        return "disagree", round(gap / scale, 3)
    return None


def find_conflicts(topic: str | Path, quantity: str, condition: str | None = None, unit: str | None = None,
                   tol: float = 0.1) -> dict[str, Any]:
    topic = Path(topic).expanduser()
    q_re = re.compile(quantity, re.IGNORECASE)
    c_re = re.compile(condition, re.IGNORECASE) if condition else None
    want_unit = norm_unit(unit) if unit else None
    rows, skipped = [], []
    for key, record in _records(topic).items():
        label = ev.derive_label(record)["label"]
        for result in ev_results(record):
            if not q_re.search(str(result.get("quantity") or "")):
                continue
            if c_re and not c_re.search(str(result.get("condition") or "")):
                continue
            printed = norm_unit(result.get("unit"))
            u, factor = canonical(printed)
            if want_unit is not None and u != canonical(want_unit)[0]:
                continue
            row = {"key": key, "rid": str(result.get("id")), "quantity": result.get("quantity"),
                   "value": result.get("value"), "lo": result.get("lo"), "hi": result.get("hi"), "unit": u,
                   "unit_printed": printed, "condition": result.get("condition") or "", "label": label,
                   "work": _work(record.get("paper_id"))}
            span = interval(result)
            if span is None:
                skipped.append({**row, "reason": "value is not a number and no lo/hi"})
                continue
            rows.append({**row, "range": (span[0] * factor, span[1] * factor)})
    pairs = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if a["key"] == b["key"] or a["unit"] != b["unit"]:
                continue
            found = _compare(a, b, tol)
            if found:
                kind, gap = found
                pairs.append({"kind": kind, "gap": gap, "unit": a["unit"], "same_work": bool(a["work"]) and a["work"] == b["work"],
                              "a": _side(a), "b": _side(b)})
    pairs.sort(key=lambda p: -p["gap"])
    return {"query": {"quantity": quantity, "condition": condition, "unit": unit, "tol": tol},
            "rows": [_side(r) for r in rows], "skipped": [_side(r) | {"reason": r["reason"]} for r in skipped],
            "units": sorted({r["unit"] for r in rows}), "pairs": pairs}


def ev_results(record: dict) -> list[dict]:
    return [r for r in (record.get("results") or []) if isinstance(r, dict)]


def _side(row: dict) -> dict:
    return {k: row[k] for k in ("key", "rid", "quantity", "value", "lo", "hi", "unit_printed", "condition", "label")}


# ---------------------------------------------------------------- conflicts.json

def load(topic: Path) -> tuple[dict | None, str | None]:
    path = topic / FILE
    if not path.is_file():
        return None, None
    data, problem = ev._load(path)
    if problem:
        return None, problem
    if not isinstance(data, dict) or not isinstance(data.get("conflicts", []), list) \
            or not isinstance(data.get("checks", []), list):
        return None, "expected an object with lists `conflicts` and `checks`"
    return data, None


def lint_conflicts(topic: str | Path) -> list[dict[str, str]]:
    topic, _, _ = ev.resolve_folders(topic)
    name = FILE.as_posix()
    data, problem = load(topic)
    if problem:
        return [ev._finding("error", name, "invalid_conflicts", problem)]
    if data is None:
        return []
    records = _records(topic)
    findings = []

    def add(level: str, entry_id: str, rule: str, message: str) -> None:
        findings.append(ev._finding(level, name, rule, f"{entry_id}: {message}"))

    for n, entry in enumerate(data.get("conflicts", [])):
        if not isinstance(entry, dict):
            add("error", f"#{n + 1}", "conflict_not_an_object", "each conflict is an object")
            continue
        eid = str(entry.get("id") or f"#{n + 1}")
        verdict, status = entry.get("verdict"), entry.get("status")
        if not str(entry.get("claim") or "").strip():
            add("error", eid, "conflict_no_claim", "name the claim the sides disagree on")
        if verdict not in VERDICTS:
            add("error", eid, "conflict_bad_verdict", f"verdict {verdict!r} is not one of {', '.join(VERDICTS)}")
        if status is not None and status not in STATUSES:
            add("error", eid, "conflict_bad_status", f"status {status!r} is not one of {', '.join(STATUSES)}")
        if verdict in NOTE_REQUIRED and not str(entry.get("metric_note") or "").strip():
            add("error", eid, "conflict_without_note", f"a {verdict} verdict needs metric_note: what differs between the sides")
        if verdict == "extraction_error" and status != "resolved":
            add("warning", eid, "extraction_error_open", "fix the record's result, then set status resolved")
        sides = entry.get("sides")
        if not isinstance(sides, list) or len(sides) < 2:
            add("error", eid, "conflict_needs_two_sides", "list at least two sides")
            sides = sides if isinstance(sides, list) else []
        for side in sides:
            key = str(side.get("key")) if isinstance(side, dict) else ""
            record = records.get(key)
            if record is None:
                add("error", eid, "conflict_unknown_key", f"no evidence record {key!r}")
                continue
            known = {str(r.get("id")) for r in ev_results(record)}
            for rid in side.get("rids") or []:
                if str(rid) not in known:
                    add("error", eid, "conflict_unknown_result", f"{key} has no result {rid!r}")
            if verdict == "contested" and ev.derive_label(record)["label"] != ev.LABEL_BODY:
                add("warning", eid, "contested_side_not_fulltext",
                    f"{key} is {ev.derive_label(record)['label']}; read both sides in full text before calling it contested")
    return findings


def log_check(topic: str | Path, result: dict[str, Any]) -> Path:
    topic = Path(topic).expanduser()
    data, problem = load(topic)
    if problem:
        raise ValueError(f"{FILE.as_posix()}: {problem}")
    data = data or {"checks": [], "conflicts": []}
    data.setdefault("checks", []).append({**result["query"], "rows": len(result["rows"]), "pairs": len(result["pairs"]),
                                          "run_on": date.today().isoformat()})
    data.setdefault("conflicts", [])
    path = topic / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _cell(text: Any) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def _cite(side: dict) -> str:
    rids = [str(r) for r in side.get("rids") or []]
    return "[" + "; ".join(f"@{side['key']}#{r}" for r in rids) + "]" if rids else f"[@{side['key']}]"


def conflict_table(topic: str | Path) -> str:
    """Markdown 쟁점 table: contested first, then explained and same-source entries."""
    topic, _, _ = ev.resolve_folders(topic)
    data, problem = load(topic)
    if problem:
        raise ValueError(f"{FILE.as_posix()}: {problem}")
    records = _records(topic)
    order = {"contested": 0, "explained": 1, "same_source": 2}
    entries = sorted((e for e in (data or {}).get("conflicts", []) if isinstance(e, dict) and e.get("verdict") in order),
                     key=lambda e: (order[e["verdict"]], STATUSES.index(e["status"]) if e.get("status") in STATUSES else 0))
    lines = ["| 쟁점 | A | B | 측정 차이 | 판정 | 근거 수준 |", "|---|---|---|---|---|---|"]
    for e in entries:
        sides = [s for s in e.get("sides") or [] if isinstance(s, dict)]
        cells = [f"{_cell(s.get('says'))} {_cite(s)}".strip() for s in sides]
        levels = [f"{s.get('key')}: " + (ev.derive_label(records[s['key']])["label"] if s.get("key") in records else ev.LABEL_NONE)
                  for s in sides]
        verdict = VERDICT_KO[e["verdict"]] + (f" ({STATUS_KO[e['status']]})" if e.get("status") in STATUS_KO else "")
        lines.append("| " + " | ".join([_cell(e.get("claim")), cells[0] if cells else "", "; ".join(cells[1:]),
                                         _cell(e.get("metric_note")), verdict, " / ".join(levels)]) + " |")
    return "\n".join(lines) + "\n"


def text(result: dict[str, Any]) -> str:
    q = result["query"]
    out = [f"quantity /{q['quantity']}/" + (f", condition /{q['condition']}/" if q["condition"] else "")
           + (f", unit {q['unit']}" if q["unit"] else "") + f", tol {q['tol']}: {len(result['rows'])} values in "
           f"{len({r['key'] for r in result['rows']})} records, units {', '.join(result['units']) or '-'}"]
    if result["rows"]:
        out.append(ev._table(["record", "id", "value", "lo-hi", "unit", "condition", "label"],
                             ([r["key"], r["rid"], ev._short(r["value"], 12),
                               "-" if r["lo"] is None else f"{r['lo']}-{r['hi']}", r["unit_printed"],
                               ev._short(r["condition"], 40), r["label"]] for r in result["rows"])))
    if result["pairs"]:
        out.append("")
        out.append(ev._table(["kind", "gap", "a", "b", "same work", "condition a", "condition b"],
                             ([p["kind"], f"{p['gap']:.0%}", f"{p['a']['key']}#{p['a']['rid']}={p['a']['value']}",
                               f"{p['b']['key']}#{p['b']['rid']}={p['b']['value']}", "yes" if p["same_work"] else "",
                               ev._short(p["a"]["condition"], 30), ev._short(p["b"]["condition"], 30)]
                              for p in result["pairs"])))
    else:
        out.append("no disagreeing pairs")
    if result["skipped"]:
        out.append(f"skipped (not numeric): {', '.join(s['key'] + '#' + s['rid'] for s in result['skipped'])}")
    return "\n".join(out)
