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

from . import combine, evidence, trace

INDEX_DIR = "_papers"
RATINGS_FILE = "readcube_ratings.json"  # item_id -> {"rating", "date"}; not regenerated, carried across reindex
_REF = re.compile(r"\[([\d,\s]+)\]")


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _cited_stems(topic: Path) -> set[str]:
    """Citation keys in every part of the combined report page (README, ideas/README, novelty, calc plans)."""
    stems: set[str] = set()
    for part in combine.default_parts(Path(topic)):
        try:
            text = part.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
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
    """(rating, basis) for one record row, read against its own topic's report parts and lineage.json."""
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
    if not cited:
        return 1, "1: filed, not cited as evidence"
    errors = record_row.get("lint_errors") or 0
    if errors:
        return 1, f"1: cited [@{stem}] but record has {errors} lint error{'s' if errors != 1 else ''}"
    return 1, f"1: cited [@{stem}] but read depth {label}"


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


class RatingsError(ValueError):
    """Bad ratings input or an unreadable ledger; the message says what to fix."""


_ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(.+)$")


def _matches(work: dict, key: str) -> bool:
    if key in {d.lower() for d in work["ids"].get("doi", [])}:
        return True
    m = _ARXIV_DOI.match(key)
    return bool(m) and m.group(1) in {a.lower() for a in work["ids"].get("arxiv", [])}


def check_current(current: Any) -> dict[str, dict]:
    if not isinstance(current, dict):
        raise RatingsError("--current must be a JSON object: DOI -> {item_id, rating}")
    for doi, item in current.items():
        if not isinstance(item, dict) or item.get("item_id") in (None, ""):
            raise RatingsError(f"--current entry {doi!r} needs an item_id")
    return current


def plan_ratings(index: dict, current: dict[str, dict], ledger: dict[str, dict]) -> dict:
    """What a ReadCube rating write may do. One decision per ReadCube item; a rating the user changed since we
    set it is never overwritten. An item matching several works takes the highest target."""
    cur = {str(k).lower(): v for k, v in check_current(current).items()}
    ledger = ledger or {}
    plan: dict[str, list] = {"set": [], "kept_user": [], "unchanged": [], "not_in_readcube": []}
    items: dict[str, dict] = {}  # item_id -> {"item", "doi", "target"}, in first-seen order
    for work in index["works"]:
        target = work.get("usage_rating")
        if target is None:
            continue
        hits = [k for k in cur if _matches(work, k)]
        if not hits:
            plan["not_in_readcube"].append({"key": work["key"], "dois": list(work["ids"].get("doi", [])),
                                            "rating": target})
        for k in hits:
            item_id = str(cur[k]["item_id"])
            slot = items.setdefault(item_id, {"item": cur[k], "doi": k, "target": target})
            slot["target"] = max(slot["target"], target)
    for item_id, slot in items.items():
        target, have, last = slot["target"], slot["item"].get("rating"), ledger.get(item_id)
        row = {"item_id": item_id, "doi": slot["doi"], "rating": target}
        if have is None:
            plan["set"].append(row)
        elif last is not None and have == last.get("rating"):
            plan["set" if have != target else "unchanged"].append(row)
        elif have == target:
            plan["unchanged"].append(row)
        else:
            plan["kept_user"].append({**row, "current": have})
    return plan


def load_ledger(root: Path) -> dict[str, dict]:
    path = Path(root) / INDEX_DIR / RATINGS_FILE
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RatingsError(f"{path} exists but cannot be read ({exc}); fix or move it, it is not overwritten") from exc
    if not isinstance(data, dict):
        raise RatingsError(f"{path} is not a JSON object; fix or move it, it is not overwritten")
    return data


def check_applied(applied: Any) -> list[dict]:
    """Entries safe to record: failed writes (ok false / error) are dropped, malformed entries refuse the call."""
    if not isinstance(applied, list):
        raise RatingsError("--applied must be a JSON list of {item_id, rating}")
    good = []
    for entry in applied:
        if not isinstance(entry, dict) or entry.get("item_id") in (None, ""):
            raise RatingsError(f"--applied entry needs an item_id: {entry!r}")
        if entry.get("ok") is False or entry.get("error"):
            continue
        rating = entry.get("rating")
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
            raise RatingsError(f"--applied entry {entry['item_id']!r} needs an integer rating 1-5, got {rating!r}")
        good.append(entry)
    return good


def record_ratings(root: Path, applied: list[dict], today: str) -> int:
    """Merge ratings just written to ReadCube into the ledger; returns how many were recorded."""
    good = check_applied(applied)
    ledger = load_ledger(root)  # refuses a corrupt ledger before anything is written
    folder = Path(root) / INDEX_DIR
    folder.mkdir(parents=True, exist_ok=True)
    for entry in good:
        ledger[str(entry["item_id"])] = {"rating": entry["rating"], "date": today}
    tmp = folder / f"{RATINGS_FILE}.tmp-{os.getpid()}"
    try:
        tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, folder / RATINGS_FILE)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return len(good)
