"""Validate and summarize local evidence when a review feeds another skill."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import evidence
from .resolve import arxiv_from

LEVELS = dict(zip((evidence.LABEL_NONE, evidence.LABEL_ABSTRACT, evidence.LABEL_SECONDARY,
                   evidence.LABEL_EXCERPTS, evidence.LABEL_BODY),
                  ("metadata", "abstract", "secondary", "excerpts", "fulltext")))
STRENGTH = {"metadata": 0, "abstract": 1, "secondary": 1, "excerpts": 2, "fulltext": 3}
STEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")


def identifiers(record):
    found = {}
    for name in ("paper_id", "journal_version", "doi", "url", "openalex"):
        value = str(record.get(name) or "").strip().lower()
        try:
            arxiv = arxiv_from(value.removeprefix("arxiv:").removeprefix("doi:"))
            if value.startswith(("http://", "https://")):
                parts = urlsplit(value)
                value = parts.netloc + unquote(parts.path)
        except ValueError:
            continue
        if arxiv:
            found.setdefault("arxiv", set()).add(arxiv)
        doi = evidence.DOI_RE.search(value)
        if doi:
            found.setdefault("doi", set()).add(doi.group().rstrip(".,;)"))
        oa = re.fullmatch(r"(?:openalex\.org/)?(w\d+)", value.rstrip("/"))
        if oa:
            found.setdefault("openalex", set()).add(oa[1])
    return found


def different_work(left, right):
    a, b = identifiers(left), identifiers(right)
    common = a.keys() & b.keys()
    return bool(common) and not any(a[k] & b[k] for k in common)


def reading_level(record):
    return LEVELS[evidence.derive_label(record)["label"]]


def load_records(topic, keys=None):
    records, problems = {}, []
    folder = topic / "evidence"
    files = folder.glob("*.json") if keys is None else (
        folder / f"{key}.json" for key in keys if (folder / f"{key}.json").is_file())
    for file in sorted(files):
        record, error = evidence._load(file)
        label = f"evidence/{file.name}"
        if error:
            problems.append({"code": "invalid_json", "location": label, "message": error})
            continue
        bad = [f for f in evidence.lint_record(record, label) if f["level"] == "error"]
        if bad:
            problems.extend({"code": f["rule"], "location": label, "message": f["message"]} for f in bad)
        elif (record.get("read_via") in ("citing_paper", "web_summary", "none")
              and reading_level(record) in ("fulltext", "excerpts")):
            problems.append({"code": "evidence_read_route_mismatch", "location": label,
                             "message": "the recorded reading route does not support direct text evidence"})
        else:
            records[file.stem] = record
    return records, problems


def rows_for_node(rows, node):
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("node") == node.get("id") and row.get("node"):
            yield row
        elif not row.get("node") and any(node.get(key) and row.get(key) == node[key] for key in ("openalex", "url")):
            yield row


def lineage_evidence_problems(lineage, topic, records=None, *, require_records=False):
    """Reject identifiable mismatches and inflated read levels in linked rows."""
    nodes = [n for n in lineage.get("nodes") or [] if isinstance(n, dict)]
    problems = []
    if records is None:
        keys = {n["evidence"] for n in nodes
                if isinstance(n.get("evidence"), str) and STEM.fullmatch(n["evidence"])}
        records, problems = load_records(topic, keys)
    rows = lineage.get("rows") or []
    for node in nodes:
        key = node.get("evidence")
        if not isinstance(key, str) or not STEM.fullmatch(key):
            continue
        record = records.get(key)
        nid = node.get("id", key)
        if record is None:
            if require_records:
                problems.append({"code": "evidence_record_unavailable", "location": nid,
                                 "message": f"evidence/{key}.json is missing or invalid"})
            continue
        if different_work(node, record):
            problems.append({"code": "evidence_paper_mismatch", "location": nid,
                             "message": f"evidence/{key}.json identifies a different paper"})
            continue
        level = reading_level(record)
        for row in rows_for_node(rows, node):
            if different_work(row, record):
                problems.append({"code": "evidence_paper_mismatch", "location": nid,
                                 "message": f"row and evidence/{key}.json identify different papers"})
            if STRENGTH.get(str(row.get("level")), 0) > STRENGTH[level]:
                problems.append({"code": "evidence_level_overstated", "location": nid,
                                 "message": f"row says {row['level']}; evidence/{key}.json supports {level}"})
            row_version, read_version = evidence.version_read(row), evidence.version_read(record)
            if "unknown" not in (row_version, read_version) and row_version != read_version:
                problems.append({"code": "evidence_version_mismatch", "location": nid,
                                 "message": f"row and evidence/{key}.json name different versions read"})
    return problems


def review_handoff(topic):
    topic = Path(topic)
    records, problems = load_records(topic)
    if not records:
        problems.append({"code": "review_evidence_missing", "location": "evidence/",
                         "message": "no usable evidence records in this review"})
    path = topic / "lineage.json"
    L, error = evidence._load(path) if path.exists() else ({}, None)
    if error or not isinstance(L, dict):
        problems.append({"code": "invalid_lineage", "location": path.name,
                         "message": error or "expected an object"})
        L = {}
    lineage_problems = []
    if L and (not isinstance(L.get("meta", {}), dict) or any(
            not isinstance(L.get(k, []), list) for k in ("nodes", "rows", "lanes", "axes"))):
        lineage_problems.append({"code": "invalid_lineage", "location": path.name,
                                 "message": "expected object metadata and list-valued map sections"})
        L = {}
    lineage_problems.extend(lineage_evidence_problems(L, topic, records, require_records=True))
    problems.extend(lineage_problems)
    summary = {}
    if L:
        mode = (L.get("meta") or {}).get("mode", "lineage")
        summary = {"valid": not lineage_problems, "mode": mode, "axes": L.get("axes") or [],
                   "questions": [l["question"] for l in L.get("lanes") or []
                                 if isinstance(l, dict) and l.get("question")],
                   "gaps": L.get("limits") or []}
    return {"ok": not problems, "problems": problems, "lineage": summary,
            "records": [{"key": key, "paper_id": r.get("paper_id"), "title": r.get("title"),
                         "version_read": evidence.version_read(r), "level": reading_level(r),
                         "locators": list(dict.fromkeys(filter(None, map(evidence.format_locator, evidence.locators(r)))))}
                        for key, r in records.items()]}
