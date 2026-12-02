"""Cross-topic paper index: one derived, regenerable view over every topic's evidence records.

Topic folders stay the source of truth; this module only reads them and writes `<root>/_papers/`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from . import evidence, handoff

INDEX_DIR = "_papers"
CARRY: tuple[str, ...] = ()  # files in the old _papers/ copied into the new one (Task 7: readcube_ratings.json)
KINDS = ("doi", "arxiv", "openalex")
CLIP = 300


# ---------------------------------------------------------------- scan

def topic_dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir()
                  if p.is_dir() and not p.name.startswith(("_", ".")) and (p / "evidence").is_dir())


def _read_on(record: Any, file: Path) -> tuple[str, str]:
    value = record.get("read_on") if isinstance(record, dict) else None
    if isinstance(value, str) and evidence.DATE_RE.fullmatch(value.strip()):
        return value.strip(), "record"
    return date.fromtimestamp(file.stat().st_mtime).isoformat(), "mtime"


def _record_row(root: Path, topic: Path, file: Path) -> tuple[dict, Any]:
    data, error = evidence._load(file)
    name = f"evidence/{file.name}"
    read_on, source = _read_on(data, file)
    row: dict[str, Any] = {
        "topic": topic.name, "stem": file.stem, "path": file.relative_to(root).as_posix(),
        "label": evidence.LABEL_NONE, "level": "metadata", "version_read": "unknown", "access": None,
        "read_on": read_on, "read_on_source": source, "criteria": [], "results": [], "locators": 0,
        "quoted_locators": 0, "locator_list": [], "lint_errors": 0, "reused": [], "adds_reading": False,
    }
    if error or not isinstance(data, dict):
        row["lint_errors"] = 1
        row["error"] = error or "record is not a JSON object"
        return row, None
    findings = evidence.lint_record(data, name) + evidence.lint_reuse(data, name, topic)
    row["lint_errors"] = sum(1 for f in findings if f["level"] == "error")
    try:
        row["label"] = evidence.derive_label(data)["label"]
        row["level"] = handoff.reading_level(data)
        row["version_read"] = evidence.version_read(data)
    except Exception:  # a malformed record must not stop the build
        row["lint_errors"] = max(row["lint_errors"], 1)
    row["access"] = data.get("access")
    row["criteria"] = [{"criterion": c.get("criterion"), "judgment": c.get("judgment")}
                       for c in data.get("criteria") or [] if isinstance(c, dict)]
    row["results"] = [{"id": r.get("id"), "quantity": r.get("quantity"), "value": r.get("value"),
                       "unit": r.get("unit"), "condition": r.get("condition"), "verified": bool(r.get("verified_by"))}
                      for r in data.get("results") or [] if isinstance(r, dict)]
    locs = evidence.locators(data)
    row["locators"] = len(locs)
    row["quoted_locators"] = sum(1 for loc in locs if loc.get("quote"))
    row["locator_list"] = [{"locator": evidence.format_locator(loc), "quote": loc.get("quote") or "",
                            "copied": bool(loc.get("copied"))} for loc in locs]
    origin = data.get("reused_from")
    if isinstance(origin, dict):
        row["reused_from"] = origin
        row["adds_reading"] = bool(evidence.fresh_locators(data))
    return row, data


def scan(root: Path) -> list[tuple[dict, Any]]:
    out = []
    for topic in topic_dirs(root):
        for file in sorted((topic / "evidence").glob("*.json")):
            out.append(_record_row(root, topic, file))
    return out


# ---------------------------------------------------------------- group

def _group(items: list[tuple[dict, Any]]) -> list[list[tuple[dict, Any]]]:
    """Union records sharing an identifier value, unless a shared id kind disagrees (different_work)."""
    owner: dict[tuple[str, str], int] = {}
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    members: dict[int, list[int]] = {i: [i] for i in range(len(items))}
    for i, (_, data) in enumerate(items):
        if not isinstance(data, dict):
            continue
        for kind, values in handoff.identifiers(data).items():
            for value in values:
                j = owner.setdefault((kind, value), i)
                a, b = find(i), find(j)
                if a == b:
                    continue
                if any(handoff.different_work(items[x][1], items[y][1])
                       for x in members[a] for y in members[b]):
                    continue
                parent[b] = a
                members[a] += members.pop(b)
    return [[items[i] for i in sorted(ids)] for ids in sorted(members.values(), key=min)]


def _norm_title(title: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(title or "").lower()).strip()


def _ids(group: list[tuple[dict, Any]]) -> dict[str, list[str]]:
    found: dict[str, set[str]] = {k: set() for k in KINDS}
    for _, data in group:
        if isinstance(data, dict):
            for kind, values in handoff.identifiers(data).items():
                found[kind] |= values
    return {k: sorted(v) for k, v in found.items()}


def _slug(ids: dict[str, list[str]], row: dict, taken: set[str]) -> tuple[str, str]:
    if ids["doi"]:
        key, base = f"doi:{ids['doi'][0]}", re.sub(r"[^a-z0-9._-]", "-", ids["doi"][0].lower())
    elif ids["arxiv"]:
        key, base = f"arxiv:{ids['arxiv'][0]}", "arxiv-" + re.sub(r"[^a-z0-9._-]", "-", ids["arxiv"][0].lower())
    elif ids["openalex"]:
        key, base = f"openalex:{ids['openalex'][0]}", "oa-" + ids["openalex"][0].upper()
    else:
        key, base = f"record:{row['topic']}/{row['stem']}", re.sub(r"[^a-z0-9._-]", "-", f"{row['topic']}-{row['stem']}".lower())
    slug, n = base, 2
    while slug.lower() in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug.lower())
    return key, slug


def build_index(root: Path, today: str | None = None) -> dict:
    root = Path(root)
    items = scan(root)
    by_origin = {(row["topic"], row["stem"]): i for i, (row, _) in enumerate(items)}
    warnings: list[dict] = []
    copies: dict[int, list[dict]] = {}
    standalone: list[tuple[dict, Any]] = []
    for row, data in items:
        origin = row.get("reused_from")
        target = by_origin.get((origin.get("topic"), origin.get("stem"))) if origin else None
        if target is not None and items[target][0] is not row:
            copies.setdefault(target, []).append(row)
        else:
            if origin:
                warnings.append({"code": "reused_source_missing", "message":
                                 f"{row['topic']}/{row['stem']} reuses {origin.get('topic')}/{origin.get('stem')}, "
                                 "which is not in the root; listed as its own record"})
            standalone.append((row, data))
    for target, rows in copies.items():  # a copy of a copy is already flattened to the root original
        items[target][0]["reused"] = sorted(rows, key=lambda r: (r["topic"], r["stem"]))
    works, taken = [], set()
    for group in _group(standalone):
        rows = [row for row, _ in group]
        ids = _ids(group)
        first = rows[0]
        key, slug = _slug(ids, first, taken)
        datas = [d for _, d in group if isinstance(d, dict)]
        works.append({
            "key": key, "ids": ids,
            "title": next((d["title"] for d in datas if d.get("title")), first["stem"]),
            "year": next((d["year"] for d in datas if d.get("year")), None),
            "slug": slug, "records": rows, "usage_rating": None, "usage_basis": [],
        })
    titles: dict[str, list[dict]] = {}
    for work in works:
        titles.setdefault(_norm_title(work["title"]), []).append(work)
    for title, same in titles.items():
        if title and len(same) > 1:
            warnings.append({"code": "same_title_different_ids", "message":
                             f"same title, different ids, kept apart: {same[0]['title']!r} -> "
                             + ", ".join(w["key"] for w in same)})
    now = time.time()
    return {"built_on": today or date.today().isoformat(), "built_epoch": now, "root": str(root),
            "works": works, "warnings": warnings}


# ---------------------------------------------------------------- render

def _clip(text: Any, limit: int = CLIP) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _topics_of(work: dict) -> list[str]:
    return sorted({r["topic"] for rec in work["records"] for r in [rec, *rec["reused"]]})


def _best_level(work: dict) -> str:
    rows = [r for rec in work["records"] for r in [rec, *rec["reused"]]]
    return max((r["level"] for r in rows), key=lambda lv: handoff.STRENGTH[lv], default="metadata")


def _work_md(work: dict) -> str:
    q = json.dumps
    lines = ["---", f"title: {q(work['title'], ensure_ascii=False)}", f"year: {q(work['year'])}",
             f"ids: {q(work['ids'])}", f"topics: {q(_topics_of(work), ensure_ascii=False)}",
             f"best_level: {_best_level(work)}", "---", "", f"# {_clip(work['title'], 200)}", ""]
    by_topic: dict[str, list[dict]] = {}
    for rec in work["records"]:
        for row in [rec, *rec["reused"]]:
            by_topic.setdefault(row["topic"], []).append(row)
    for topic in sorted(by_topic):
        lines += [f"## [[topics/{topic}]]", ""]
        for row in by_topic[topic]:
            tag = " (reused)" if row.get("reused_from") else ""
            lines.append(f"- `{row['path']}`{tag}: {row['label']} / {row['level']}, read {row['read_on']}"
                         + (f", lint errors {row['lint_errors']}" if row["lint_errors"] else "")
                         + (", adds reading" if row["adds_reading"] else ""))
            for c in row["criteria"]:
                lines.append(f"  - {c['criterion']}: {_clip(c['judgment'])}")
            for loc in row["locator_list"]:
                lines.append(f"  - locator {loc['locator']}" + (" (copied)" if loc["copied"] else "")
                             + (f" — \"{_clip(loc['quote'], 200)}\"" if loc["quote"] else ""))
        lines.append("")
    return "\n".join(lines)


def _topic_md(topic: str, works: list[dict]) -> str:
    lines = [f"# {topic}", "", f"Report: `{topic}/{topic}.html`", "", "## Works", ""]
    lines += [f"- [[works/{w['slug']}]] — {_clip(w['title'], 120)} ({w['year'] or 'n.d.'}, {_best_level(w)})"
              for w in sorted(works, key=lambda w: w["slug"])]
    return "\n".join(lines) + "\n"


README = """# Paper index

Derived from every topic's `evidence/*.json` by `scholarly-access-agent papers index`; topic folders are the
source of truth, so edit those and rebuild rather than editing here. `index.json` is the machine index
(one entry per work, its per-topic records, read depth and results); `works/<slug>.md` has one note per work
and `topics/<Topic>.md` lists a topic's works. Before reading a candidate paper, look it up here
(`scholarly-access-agent papers lookup`) and reuse an existing record instead of re-reading it.
"""


def _write_markdown(out: Path, index: dict) -> None:
    (out / "works").mkdir()
    (out / "topics").mkdir()
    per_topic: dict[str, list[dict]] = {}
    for work in index["works"]:
        (out / "works" / f"{work['slug']}.md").write_text(_work_md(work), encoding="utf-8")
        for topic in _topics_of(work):
            per_topic.setdefault(topic, []).append(work)
    for topic, works in per_topic.items():
        (out / "topics" / f"{topic}.md").write_text(_topic_md(topic, works), encoding="utf-8")
    (out / "README.md").write_text(README, encoding="utf-8")


def write_index(root: Path, index: dict) -> Path:
    """Render into a temp dir, then swap it in. Windows cannot rename over a directory, so move the old aside."""
    root = Path(root)
    final, tmp, old = root / INDEX_DIR, root / f"{INDEX_DIR}.tmp-{os.getpid()}", root / f"{INDEX_DIR}.old-{os.getpid()}"
    for stale in (tmp, old):
        shutil.rmtree(stale, ignore_errors=True)
    try:
        tmp.mkdir(parents=True)
        (tmp / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
        _write_markdown(tmp, index)
        for name in CARRY:
            if (final / name).is_file():
                shutil.copy2(final / name, tmp / name)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    moved = final.exists()
    if moved:
        final.rename(old)
    try:
        tmp.rename(final)
    except BaseException:
        if moved:
            old.rename(final)
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return final


# ---------------------------------------------------------------- cli

def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(prog="scholarly-access-agent papers", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    idx = sub.add_parser("index", help="Rebuild <root>/_papers/ from every topic's evidence records.")
    idx.add_argument("--root", help="research root (default: SNU_RESEARCH_ROOT)")
    idx.add_argument("--json", action="store_true", help="print the index as JSON")
    args = ap.parse_args(argv)
    if args.command == "index":
        from .lineage.workspace import research_root
        root = Path(args.root) if args.root else research_root()
        if not root.is_dir():
            print(f"research root not found: {root}", file=sys.stderr)
            return 2
        index = build_index(root)
        out = write_index(root, index)
        if args.json:
            print(json.dumps(index, ensure_ascii=False, indent=1))
        else:
            records = sum(len(w["records"]) for w in index["works"])
            print(f"{len(index['works'])} works, {records} records -> {out}")
            for w in index["warnings"]:
                print(f"warning [{w['code']}]: {w['message']}")
    return 0
