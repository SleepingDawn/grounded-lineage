"""Cross-topic paper index: one derived, regenerable view over every topic's evidence records.

Topic folders stay the source of truth; this module only reads them and writes `<root>/_papers/`.
"""
from __future__ import annotations

import argparse
import hashlib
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
from .papers_ratings import INDEX_DIR, RatingsError, RATINGS_FILE, plan_ratings, rate_work, record_ratings, load_ledger, usage_rating  # noqa: F401

CARRY: tuple[str, ...] = (RATINGS_FILE,)  # files in the old _papers/ copied into the new one
KINDS = ("doi", "arxiv", "openalex")
CLIP = 300
STALE_SECONDS = 3600  # temp/old dirs younger than this may belong to a concurrent run
RENAME_ATTEMPTS = 14  # directory renames retry on Windows file locks (Dropbox, antivirus, indexer)
RENAME_DELAY = 0.1  # first backoff in seconds; doubles up to RENAME_DELAY_MAX (about 29 s per rename)
RENAME_DELAY_MAX = 3.2  # Dropbox can hold a just-written folder for tens of seconds


def rename_wait_budget(attempts: int = RENAME_ATTEMPTS, delay: float = RENAME_DELAY) -> float:
    """Total seconds _rename_retry sleeps when every attempt hits a lock."""
    total = 0.0
    for _ in range(attempts - 1):
        total += delay
        delay = min(delay * 2, RENAME_DELAY_MAX)
    return total


LOCK_MESSAGE = ("could not swap _papers into place (Windows file lock: Dropbox/antivirus holding the new "
                f"folder) after retrying each rename for about {rename_wait_budget():.0f} s; rerun in a moment")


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
        row["unreadable"] = True  # not a record at all: kept out of the works, listed under index["unreadable"]
        return row, None
    try:
        _fill_row(row, data, name, topic)
    except Exception as exc:  # valid JSON but malformed: list it with an error, never stop the build
        row = {k: row[k] for k in ("topic", "stem", "path", "read_on", "read_on_source")} | {
            "label": evidence.LABEL_NONE, "level": "metadata", "version_read": "unknown", "access": None,
            "criteria": [], "results": [], "locators": 0, "quoted_locators": 0, "locator_list": [],
            "lint_errors": 1, "reused": [], "adds_reading": False,
            "error": f"{type(exc).__name__}: {exc}"}
        return row, None
    return row, data


def _fill_row(row: dict, data: dict, name: str, topic: Path) -> None:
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


def scan(root: Path, skipped: list[Path] | None = None) -> list[tuple[dict, Any]]:
    """Every topic's records; a file that vanishes between listing and reading is skipped (and noted in `skipped`)."""
    out = []
    for topic in topic_dirs(root):
        for file in sorted((topic / "evidence").glob("*.json")):
            try:
                out.append(_record_row(root, topic, file))
            except OSError:
                if skipped is not None:
                    skipped.append(file)
    return out


# ---------------------------------------------------------------- group

def _group(items: list[tuple[dict, Any]], vetoes: list[tuple[str, str, dict, dict]] | None = None
           ) -> list[list[tuple[dict, Any]]]:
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
                    if vetoes is not None:
                        vetoes.append((kind, value, items[j][0], items[i][0]))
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


def _preferred_id(ids: dict[str, list[str]], group: list[tuple[dict, Any]], row: dict) -> tuple[str, str]:
    """(key, slug base): journal DOI, other DOI, arXiv, OpenAlex, else the record; independent of scan order."""
    journal = sorted({d for _, data in group if isinstance(data, dict)
                      for d in [evidence._journal_doi(data)] if d and d.lower() in ids["doi"]})
    dois = journal or [d for d in ids["doi"] if not d.startswith("10.48550/")] or ids["doi"]
    clean = lambda text: re.sub(r"[^a-z0-9._-]", "-", text.lower())  # noqa: E731
    if dois:
        return f"doi:{dois[0]}", clean(dois[0])
    if ids["arxiv"]:
        return f"arxiv:{ids['arxiv'][0]}", "arxiv-" + clean(ids["arxiv"][0])
    if ids["openalex"]:
        return f"openalex:{ids['openalex'][0]}", "oa-" + ids["openalex"][0].upper()
    return f"record:{row['topic']}/{row['stem']}", clean(f"{row['topic']}-{row['stem']}")


def _unique(base: str, taken: set[str], sep: str) -> str:
    name, n = base, 2
    while name.lower() in taken:
        name, n = f"{base}{sep}{n}", n + 1
    taken.add(name.lower())
    return name


def build_index(root: Path, today: str | None = None) -> dict:
    root = Path(root)
    built_epoch = time.time()  # taken before the scan: a record written during it still reads as newer
    skipped: list[Path] = []
    scanned = scan(root, skipped)
    items = [(row, data) for row, data in scanned if not row.get("unreadable")]
    unreadable = [{"topic": row["topic"], "stem": row["stem"], "path": row["path"], "error": row["error"]}
                  for row, _ in scanned if row.get("unreadable")]
    by_origin = {(row["topic"], row["stem"]): i for i, (row, _) in enumerate(items)}
    warnings: list[dict] = []
    for file in skipped:
        warnings.append({"code": "record_vanished", "message":
                         f"{file.relative_to(root).as_posix()} disappeared while the index was being built; skipped"})
    for topic in sorted({u["topic"] for u in unreadable}):
        files = [u for u in unreadable if u["topic"] == topic]
        warnings.append({"code": "unreadable_records", "message":
                         f"{topic}: {len(files)} evidence file(s) cannot be read ("
                         + ", ".join(f"{u['path']}: {u['error']}" for u in files)
                         + "); their papers are not searchable by lookup/reuse until fixed"})
    copies: dict[int, list[dict]] = {}
    standalone: list[tuple[dict, Any]] = []
    for row, data in items:
        origin = row.get("reused_from")
        ref = (origin.get("topic"), origin.get("stem")) if origin else None
        target = by_origin.get(ref) if ref and all(isinstance(v, str) for v in ref) else None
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
    works, slugs, keys, vetoes = [], set(), set(), []
    for group in _group(standalone, vetoes):
        rows = [row for row, _ in group]
        ids = _ids(group)
        first = min(rows, key=lambda r: (r["topic"], r["stem"]))
        key, base = _preferred_id(ids, group, first)
        key, slug = _unique(key, keys, "#"), _unique(base, slugs, "-")
        datas = [d for _, d in group if isinstance(d, dict)]
        works.append({
            "key": key, "ids": ids,
            "title": next((d["title"] for d in datas if d.get("title")), first["stem"]),
            "year": next((d["year"] for d in datas if d.get("year")), None),
            "slug": slug, "records": rows, "usage_rating": None, "usage_basis": [],
        })
        rate_work(works[-1], root)
    seen = set()
    for kind, value, left, right in vetoes:
        names = sorted({f"{left['topic']}/{left['stem']}", f"{right['topic']}/{right['stem']}"})
        if (kind, value, *names) not in seen:
            seen.add((kind, value, *names))
            warnings.append({"code": "merge_vetoed", "message":
                             f"{', '.join(names)} share {kind} {value} but other ids differ; kept as separate works"})
    titles: dict[str, list[dict]] = {}
    for work in works:
        titles.setdefault(_norm_title(work["title"]), []).append(work)
    for title, same in titles.items():
        same = [w for w in same if any(w["ids"].values())]  # id-less records have only their stem as a title
        if title and len(same) > 1:
            warnings.append({"code": "same_title_different_ids", "message":
                             f"same title, different ids, kept apart: {same[0]['title']!r} -> "
                             + ", ".join(w["key"] for w in same)})
    return {"built_on": today or date.today().isoformat(), "built_epoch": built_epoch, "root": str(root),
            "works": works, "unreadable": unreadable, "warnings": warnings}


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


def _topic_md(topic: str, works: list[dict], unreadable: list[dict] | None = None) -> str:
    lines = [f"# {topic}", "", f"Report: `{topic}/{topic}.html`", "", "## Works", ""]
    lines += [f"- [[works/{w['slug']}]] — {_clip(w['title'], 120)} ({w['year'] or 'n.d.'}, {_best_level(w)})"
              for w in sorted(works, key=lambda w: w["slug"])]
    if unreadable:
        lines += ["", "## Unreadable evidence files", "",
                  "Not in the index (not searchable by lookup/reuse) until fixed:", ""]
        lines += [f"- `{u['path']}`: {_clip(u['error'], 200)}" for u in unreadable]
    return "\n".join(lines) + "\n"


README = """# Paper index

Derived from every topic's `evidence/*.json` by `scholarly-access-agent papers index`; topic folders are the
source of truth, so edit those and rebuild rather than editing here. `index.json` is the machine index
(one entry per work, its per-topic records, read depth and results); `works/<slug>.md` has one note per work
and `topics/<Topic>.md` lists a topic's works. An evidence file that cannot be read (bad JSON, not a JSON object)
is not a work: it is listed under `unreadable` in `index.json` and on its topic page, and its paper cannot be
found by lookup or reuse until the file is fixed. Before reading a candidate paper, look it up here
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
    broken: dict[str, list[dict]] = {}
    for item in index.get("unreadable") or []:
        broken.setdefault(item["topic"], []).append(item)
        per_topic.setdefault(item["topic"], [])
    for topic, works in per_topic.items():
        (out / "topics" / f"{topic}.md").write_text(_topic_md(topic, works, broken.get(topic)), encoding="utf-8")
    (out / "README.md").write_text(README, encoding="utf-8")


def _stale(root: Path, pattern: str) -> list[tuple[float, Path]]:
    """Dirs matching pattern whose mtime is older than STALE_SECONDS, newest first; vanished dirs are skipped.
    Younger ones may belong to a concurrent run and are left alone."""
    out = []
    try:
        found = list(root.glob(pattern))
    except OSError:
        return out
    for path in found:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if time.time() - mtime > STALE_SECONDS:
            out.append((mtime, path))
    return sorted(out, reverse=True)


def _is_lock_error(exc: BaseException) -> bool:
    """A transient Windows lock: PermissionError, or OSError with winerror 5 (access denied) / 32 (sharing violation)."""
    if isinstance(exc, PermissionError):
        return True
    return sys.platform == "win32" and isinstance(exc, OSError) and getattr(exc, "winerror", None) in (5, 32)


def _rename_retry(src: Path, dst: Path, attempts: int = RENAME_ATTEMPTS, delay: float = RENAME_DELAY) -> None:
    """src.rename(dst), retrying lock errors with doubling backoff; anything else, or the last failure, re-raises."""
    for attempt in range(1, attempts + 1):
        try:
            src.rename(dst)
            return
        except OSError as exc:
            if not _is_lock_error(exc) or attempt == attempts:
                raise
        time.sleep(delay)
        delay = min(delay * 2, RENAME_DELAY_MAX)


def _recover(root: Path) -> list[Path]:
    """Drop stale temp dirs; restore an orphaned old index when _papers is missing. Returns old dirs left."""
    for _, stale in _stale(root, f"{INDEX_DIR}.tmp-*"):
        shutil.rmtree(stale, ignore_errors=True)
    olds = [p for _, p in _stale(root, f"{INDEX_DIR}.old-*")]
    if olds and not (root / INDEX_DIR).exists():
        try:
            _rename_retry(olds[0], root / INDEX_DIR)
            olds.pop(0)
        except OSError:
            pass  # vanished or taken by a concurrent run; carry from it only if it still exists
    return olds


def _fresh_olds(root: Path, stale: list[Path]) -> list[Path]:
    """Old-index dirs younger than STALE_SECONDS (possibly a concurrent run's), newest first. Reading a carry
    file from one is harmless; restoring or deleting one is not, so only the stale ones get that."""
    out = []
    try:
        found = [p for p in root.glob(f"{INDEX_DIR}.old-*") if p not in stale]
    except OSError:
        return out
    for path in found:
        try:
            out.append((path.stat().st_mtime, path))
        except OSError:
            continue
    return [p for _, p in sorted(out, reverse=True)]


def _carry(name: str, sources: list[Path], tmp: Path, live: Path | None = None) -> None:
    """Copy `name` from the first source dir that has it; a carry file is never silently dropped.

    A source that vanishes meanwhile (FileNotFoundError) is skipped. Any other OSError (PermissionError on another
    run's delete-pending _papers.old-*) on the `live` dir aborts, since it holds the current copy; on other sources
    it is remembered and the next source is tried. If no source delivered the file and one failed, that error is
    raised rather than swapping without the file."""
    failure: OSError | None = None
    for folder in sources:
        file = folder / name
        try:
            if file.is_file():
                shutil.copy2(file, tmp / name)
                return
        except FileNotFoundError:
            continue
        except OSError as exc:
            if folder == live:
                raise
            failure = failure or exc
    if failure is not None:
        raise failure


def write_index(root: Path, index: dict) -> Path:
    """Render into a temp dir, then swap it in. Windows cannot rename over a directory, so move the old aside."""
    root = Path(root)
    final, tmp = root / INDEX_DIR, root / f"{INDEX_DIR}.tmp-{os.getpid()}"
    old = root / f"{INDEX_DIR}.old-{os.getpid()}-{time.time_ns()}"
    leftovers = _recover(root)
    try:
        tmp.mkdir(parents=True)
        (tmp / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
        _write_markdown(tmp, index)
        for name in CARRY:
            _carry(name, [final, *leftovers, *_fresh_olds(root, leftovers)], tmp, live=final)
        moved = final.exists()
        if moved:
            _rename_retry(final, old)
            try:  # a renamed dir keeps its old mtime (NTFS): refresh it so a concurrent run sees it as live
                os.utime(old)
            except OSError:
                pass
        try:
            _rename_retry(tmp, final)
        except BaseException:
            if moved:
                _rename_retry(old, final)
            raise
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    for dead in [old, *leftovers]:
        shutil.rmtree(dead, ignore_errors=True)
    return final


# ---------------------------------------------------------------- lookup

class IndexLockError(OSError):
    """Writing the rebuilt index failed on a Windows file lock (lookup --rebuild)."""


def _load_index(root: Path, rebuild: bool) -> tuple[dict, bool]:
    path = root / INDEX_DIR / "index.json"
    if not rebuild and path.is_file():
        try:
            index = json.loads(path.read_text(encoding="utf-8"))
            epoch = float(index["built_epoch"])
            newest = max((f.stat().st_mtime for t in topic_dirs(root) for f in (t / "evidence").glob("*.json")),
                         default=0.0)
            return index, newest > epoch
        except (OSError, ValueError, KeyError, TypeError):
            pass  # unreadable index: treat as missing
    index = build_index(root)
    if rebuild:
        try:
            write_index(root, index)
        except OSError as exc:
            if _is_lock_error(exc):
                raise IndexLockError(str(exc)) from exc  # only the index write gets the lock message
            raise
        return index, False
    return index, True  # no usable index: answered from a fresh in-memory build, nothing written


def _sort_records(work: dict) -> dict:
    ordered = sorted(work["records"], key=lambda r: r["read_on"], reverse=True)
    ordered.sort(key=lambda r: handoff.STRENGTH.get(r["level"], 0), reverse=True)
    return {**work, "records": ordered}


def lookup(root: Path, ids: list[str], rebuild: bool = False) -> dict:
    """Find the work for each id (DOI, DOI URL, arXiv, OpenAlex); `stale` = index missing or older than a record."""
    root = Path(root)
    index, stale = _load_index(root, rebuild)
    results = []
    for query in ids:
        text = str(query).strip()
        found = handoff.identifiers({"paper_id": text, "doi": text, "url": text, "openalex": text})
        hits = [w for w in index["works"]
                if any(v in w["ids"].get(k, []) for k, vs in found.items() for v in vs)]
        row = {"query": query, "found": bool(hits), "work": _sort_records(hits[0]) if hits else None,
               "also": [_sort_records(w) for w in hits[1:]]}
        if hits[1:]:
            row["ambiguous"] = True  # merge was vetoed: the id belongs to more than one work
        results.append(row)
    return {"stale": stale, "results": results}


# ---------------------------------------------------------------- reuse

class ReuseError(Exception):
    """A reuse request that was refused; the message says why."""


def _source_record(root: Path, topic: str, stem: str) -> tuple[Path, dict]:
    file = root / topic / "evidence" / f"{stem}.json"
    if not file.is_file():
        raise ReuseError(f"source record {topic}/{stem} not found ({file})")
    data, error = evidence._load(file)
    if error or not isinstance(data, dict):
        raise ReuseError(f"source record {topic}/{stem} is unreadable (lint error): {error or 'not a JSON object'}")
    name = f"{stem}.json"
    errors = [f for f in evidence.lint_record(data, name) + evidence.lint_reuse(data, name, file.parent.parent)
              if f["level"] == "error"]
    if errors:
        raise ReuseError(f"source record {topic}/{stem} has {len(errors)} lint error(s), fix them first: "
                         + "; ".join(f"{f['rule']}: {f['message']}" for f in errors[:3]))
    return file, data


def reuse(root: Path, source: str, into: Path, stem: str | None = None, today: str | None = None) -> Path:
    """Copy `<Topic>/<stem>` into `<into>/evidence/` with provenance; always from the root original."""
    root, into = Path(root), Path(into)
    topic, _, name = source.partition("/")
    if not topic or not name or "/" in name:
        raise ReuseError(f"source must look like <Topic>/<stem>, got {source!r}")
    file, data = _source_record(root, topic, name)
    via: list[str] = []
    for _ in range(20):  # follow reused_from to the original; each hop passed through goes into via
        origin = data.get("reused_from")
        if not isinstance(origin, dict):
            break
        if not all(isinstance(origin.get(k), str) and origin[k] for k in ("topic", "stem")):
            raise ReuseError(f"{topic}/{name} has a reused_from without topic/stem, cannot find the original")
        via = [*(v for v in origin.get("via") or [] if isinstance(v, str)), f"{topic}/{name}", *via]  # root-outward
        topic, name = origin["topic"], origin["stem"]
        file, data = _source_record(root, topic, name)
    else:
        raise ReuseError(f"{source} has a reused_from chain that does not end")
    new_stem = stem or name
    if not handoff.STEM.fullmatch(new_stem):
        raise ReuseError(f"invalid stem {new_stem!r}")
    if not into.is_dir():
        raise ReuseError(f"target topic folder not found: {into}")
    if into.resolve().parent != root.resolve():
        raise ReuseError(f"{into} is not a topic folder directly under the research root {root}; "
                         "the copy's reused_from could not be verified")
    target = into / "evidence" / f"{new_stem}.json"
    if target.exists():
        raise ReuseError(f"{target} already exists; refusing to overwrite (pick another --stem)")
    copy = json.loads(json.dumps(data))
    for criterion in copy.get("criteria") or []:
        if isinstance(criterion, dict):
            criterion["inherited"] = True
            for loc in criterion.get("evidence") or []:
                if isinstance(loc, dict):
                    loc["copied"] = True
    if copy.get("source_file") and not os.path.isabs(str(copy["source_file"])):
        pdf = (file.parent.parent / str(copy["source_file"])).resolve()
        try:
            copy["source_file"] = Path(os.path.relpath(pdf, into.resolve())).as_posix()
        except ValueError:  # different drive: keep the original text
            pass
    copy["reused_from"] = {
        "topic": topic, "stem": name, "read_on": _read_on(data, file)[0],
        "copied_on": today or date.today().isoformat(),
        "source_sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
        "label": evidence.derive_label(data)["label"], "via": via}
    (into / "evidence").mkdir(exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8") as fh:  # 'x': never overwrite, even if it appeared meanwhile
            fh.write(json.dumps(copy, ensure_ascii=False, indent=2) + "\n")
    except FileExistsError:
        raise ReuseError(f"{target} already exists; refusing to overwrite (pick another --stem)") from None
    return target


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
    lk = sub.add_parser("lookup", help="Find the work (and its records) for DOI/arXiv/OpenAlex ids.")
    lk.add_argument("ids", nargs="*", help="DOI, DOI URL, arXiv id or OpenAlex W id")
    lk.add_argument("--file", help="text file with one id per line")
    lk.add_argument("--rebuild", action="store_true", help="rebuild the index first")
    lk.add_argument("--root", help="research root (default: SNU_RESEARCH_ROOT)")
    ru = sub.add_parser("reuse", help="Copy an evidence record into a topic with provenance.")
    ru.add_argument("source", help="<Topic>/<stem> of the record to copy")
    ru.add_argument("--into", required=True, help="target topic folder")
    ru.add_argument("--stem", help="stem for the copy (default: the source stem)")
    ru.add_argument("--root", help="research root (default: SNU_RESEARCH_ROOT)")
    rp = sub.add_parser("ratings-plan", help="Plan ReadCube usage ratings against the ratings now in ReadCube.")
    rp.add_argument("--current", required=True, help="JSON file: DOI -> {item_id, rating or null}")
    rp.add_argument("--root", help="research root (default: SNU_RESEARCH_ROOT)")
    rr = sub.add_parser("ratings-record", help="Record ratings that were written to ReadCube.")
    rr.add_argument("--applied", required=True, help="JSON file: list of {item_id, rating}")
    rr.add_argument("--root", help="research root (default: SNU_RESEARCH_ROOT)")
    args = ap.parse_args(argv)
    from .lineage.workspace import research_root
    root = Path(args.root) if args.root else research_root()
    if not root.is_dir():
        print(f"research root not found: {root}", file=sys.stderr)
        return 2
    if args.command in ("ratings-plan", "ratings-record"):
        path = Path(args.current if args.command == "ratings-plan" else args.applied)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"cannot read {path}: {exc}", file=sys.stderr)
            return 2
        try:
            if args.command == "ratings-plan":
                print(json.dumps(plan_ratings(build_index(root), data, load_ledger(root)), ensure_ascii=False, indent=1))
            else:
                n = record_ratings(root, data, date.today().isoformat())
                print(f"recorded {n} ratings -> {root / INDEX_DIR / RATINGS_FILE}")
        except RatingsError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.command == "lookup":
        ids = list(args.ids)
        if args.file:
            try:
                ids += [ln.strip() for ln in Path(args.file).read_text(encoding="utf-8").splitlines() if ln.strip()]
            except (OSError, UnicodeDecodeError) as exc:
                print(f"cannot read --file {args.file}: {exc}", file=sys.stderr)
                return 2
        if not ids:
            print("give at least one id or --file", file=sys.stderr)
            return 2
        try:
            result = lookup(root, ids, rebuild=args.rebuild)
        except IndexLockError as exc:
            print(f"{LOCK_MESSAGE}: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=1))
    elif args.command == "reuse":
        try:
            target = reuse(root, args.source, Path(args.into), stem=args.stem)
        except ReuseError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({"copied": str(target), "source": args.source}, ensure_ascii=False, indent=1))
    elif args.command == "index":
        index = build_index(root)
        try:
            out = write_index(root, index)
        except OSError as exc:
            if not _is_lock_error(exc):
                raise
            print(f"{LOCK_MESSAGE}: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(index, ensure_ascii=False, indent=1))
        else:
            records = sum(len(w["records"]) for w in index["works"])
            bad = len(index.get("unreadable") or [])
            print(f"{len(index['works'])} works, {records} records"
                  + (f", {bad} unreadable" if bad else "") + f" -> {out}")
            for w in index["warnings"]:
                print(f"warning [{w['code']}]: {w['message']}")
    return 0
