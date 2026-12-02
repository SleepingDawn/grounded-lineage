"""Usage ratings for the paper index: how a paper was used in our research, computed from records only.

1-5 stars (spec 5.9). Nothing here talks to ReadCube; `plan_ratings` only decides what a later write may do,
and never overwrites a rating the user set.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from . import evidence, trace

INDEX_DIR = "_papers"
RATINGS_FILE = "readcube_ratings.json"  # item_id -> {"rating", "date"}; not regenerated, carried across reindex
_REF = re.compile(r"\[([\d,\s]+)\]")


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _cited_stems(topic: Path) -> set[str]:
    try:
        text = (topic / "README.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()
    stems: set[str] = set()
    for _, line, kind in trace._lines(text):
        if kind == "text":
            stems |= {item["key"] for _, _, items in trace.citations_in(line) for item in items}
    return stems


def _ref_numbers(data: dict) -> set[int]:
    found: set[int] = set()
    for section in ("verdict", "trends"):
        for entry in data.get(section) or []:
            points = entry.get("points") if isinstance(entry, dict) else None
            for point in points if isinstance(points, list) else []:
                for group in _REF.findall(str(point)):
                    found |= {int(n) for n in re.findall(r"\d+", group)}
    return found


def _key_evidence(topic: Path) -> dict[str, str]:
    """stem -> why it is a key source in lineage.json ("key node" or "cited in verdict/trends as [n]")."""
    data = _json(topic / "lineage.json")
    if not isinstance(data, dict):
        return {}
    refs = _ref_numbers(data)
    out: dict[str, str] = {}
    for node in data.get("nodes") or []:
        if not isinstance(node, dict) or not isinstance(node.get("evidence"), str):
            continue
        ref = node.get("ref")
        if node.get("key") is True:
            out.setdefault(node["evidence"], "key node in lineage.json")
        elif isinstance(ref, int) and not isinstance(ref, bool) and ref in refs:
            out.setdefault(node["evidence"], f"node [{ref}] cited in lineage verdict/trends")
    return out


def usage_rating(record_row: dict, topic: Path) -> tuple[int, str]:
    """(rating, basis) for one record row, read against its own topic's README.md and lineage.json."""
    topic = Path(topic)
    stem, label = record_row["stem"], record_row.get("label")
    cited = stem in _cited_stems(topic)
    key = _key_evidence(topic).get(stem)
    if label == evidence.LABEL_BODY and key:
        return 5, f"5: {label}, {key}"
    if label == evidence.LABEL_BODY and cited:
        return 4, f"4: {label}, cited [@{stem}] in report"
    if label == evidence.LABEL_EXCERPTS and cited:
        return 3, f"3: {label}, cited [@{stem}] in report"
    if label in (evidence.LABEL_SECONDARY, evidence.LABEL_ABSTRACT) and cited:
        return 2, f"2: {label}, cited [@{stem}] in report"
    return 1, "1: filed, not cited as evidence" if not cited else f"1: cited [@{stem}] but read depth {label}"


def rate_work(work: dict, root: Path) -> None:
    """Fill usage_rating / usage_basis: the max over every record, reused copies under their own topic."""
    best, basis = None, []
    for rec in work["records"]:
        for row in [rec, *rec["reused"]]:
            rating, why = usage_rating(row, Path(root) / row["topic"])
            basis.append((rating, f"{row['topic']}/{row['stem']}: {why}"))
            best = rating if best is None else max(best, rating)
    work["usage_rating"] = best
    work["usage_basis"] = [text for rating, text in sorted(basis, key=lambda b: (-b[0], b[1]))]


def _row(item: dict, doi: str, rating: int) -> dict:
    return {"item_id": item["item_id"], "doi": doi, "rating": rating}


def plan_ratings(index: dict, current: dict[str, dict], ledger: dict[str, dict]) -> dict:
    """What a ReadCube rating write may do. A rating the user changed since we set it is never overwritten."""
    cur = {str(k).lower(): v for k, v in current.items()}
    plan: dict[str, list] = {"set": [], "kept_user": [], "unchanged": [], "not_in_readcube": []}
    for work in index["works"]:
        target = work.get("usage_rating")
        if target is None:
            continue
        doi = next((d for d in work["ids"].get("doi", []) if d.lower() in cur), None)
        if doi is None:
            plan["not_in_readcube"].append({"key": work["key"], "dois": list(work["ids"].get("doi", [])),
                                            "rating": target})
            continue
        item = cur[doi.lower()]
        have, last = item.get("rating"), (ledger or {}).get(item["item_id"])
        if have is None:
            plan["set"].append(_row(item, doi, target))
        elif last is not None and have == last.get("rating"):
            plan["set" if have != target else "unchanged"].append(_row(item, doi, target))
        elif have == target:
            plan["unchanged"].append(_row(item, doi, target))
        else:
            plan["kept_user"].append({**_row(item, doi, target), "current": have})
    return plan


def load_ledger(root: Path) -> dict[str, dict]:
    data = _json(Path(root) / INDEX_DIR / RATINGS_FILE)
    return data if isinstance(data, dict) else {}


def record_ratings(root: Path, applied: list[dict], today: str) -> None:
    """Merge ratings just written to ReadCube into the ledger (item_id -> rating, date)."""
    folder = Path(root) / INDEX_DIR
    folder.mkdir(parents=True, exist_ok=True)
    ledger = load_ledger(root)
    for entry in applied:
        ledger[str(entry["item_id"])] = {"rating": entry["rating"], "date": today}
    tmp = folder / f"{RATINGS_FILE}.tmp-{os.getpid()}"
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, folder / RATINGS_FILE)
