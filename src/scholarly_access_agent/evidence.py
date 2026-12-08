"""Lint evidence records and derive the report's read-depth labels from them.

  scholarly-access-agent evidence lint <topic folder or evidence folder> [--json]
  scholarly-access-agent evidence labels <topic folder> [--markdown | --json]
  scholarly-access-agent evidence verify <topic folder> [--record key] [--write] [--json]
  scholarly-access-agent evidence conflicts <topic folder> (--quantity RE [--condition RE] [--unit U] [--log] | --table)

How much of a paper was read is stated by the record (`access`, `read_via`, each
locator's `read_mode`), never by hand in the report. `lint` checks that these fields
agree with each other and with `version`; it also re-derives novelty verdicts
(`ideas/novelty/*.json`) from the overlap grades. `labels` prints the Korean label
(본문 확인 / 발췌 확인 / 인용 맥락만 / 초록만 확인 / 미확인) and a short locator per record.
`verify` re-reads the local PDF page (`source_file`) behind each structured result and checks
its value is printed there (local files only, no network).
Format: skills/snu-library-scholarly-access/references/evidence-format.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable

FULLTEXT = ("fulltext_pdf", "fulltext_html")
LEGACY_FULLTEXT = "fulltext"
ACCESS = FULLTEXT + ("excerpts", "secondary", "abstract_only", "unavailable")
READ_MODES = ("pages", "sections", "terms", "figure", "caption", "citing")
BODY_MODES = ("pages", "sections", "figure")
EXCERPT_MODES = ("terms", "caption")
READ_VIA = ("read_pdf", "read_url", "web_summary", "citing_paper", "manual", "none")
PRELIMINARY_VENUES = ("conference_abstract", "preprint")
# Which version of the work the reader actually read. `version` stays free text for the details.
VERSION_READ = ("published", "accepted", "submitted", "preprint", "thesis", "compilation", "unknown")
NON_JOURNAL_VERSIONS = ("accepted", "submitted", "preprint")
PRELIMINARY_ACCESS = ("excerpts", "secondary", "abstract_only")

LABEL_BODY = "본문 확인"
LABEL_EXCERPTS = "발췌 확인"
LABEL_SECONDARY = "인용 맥락만"
LABEL_ABSTRACT = "초록만 확인"
LABEL_NONE = "미확인"

# Read-depth order, lowest first: a reused record may not claim more than its source did.
LABEL_RANK = {LABEL_NONE: 0, LABEL_ABSTRACT: 1, LABEL_SECONDARY: 2, LABEL_EXCERPTS: 3, LABEL_BODY: 4}
QUOTE_MAX = 200

GRADES = {"exact": 5, "high": 4, "medium": 3, "low": 2, "none": 1}
VERDICTS = ("not-novel", "reframe", "provisional", "novel")

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+", re.IGNORECASE)
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
SECTION_ID_RE = re.compile(r"^\s*((?:[IVXLC]+|\d+|[A-Z])(?:\.[A-Za-z0-9]+)*)\b")


# ---------------------------------------------------------------- record helpers

def locators(record: dict) -> list[dict]:
    """All criteria[].evidence[] items that are objects."""
    out = []
    for criterion in record.get("criteria") or []:
        if isinstance(criterion, dict):
            out.extend(e for e in (criterion.get("evidence") or []) if isinstance(e, dict))
    return out


def copied_locators(record: dict) -> list[dict]:
    """Locators copied from another topic's record (`copied: true`)."""
    return [l for l in locators(record) if l.get("copied")]


def fresh_locators(record: dict) -> list[dict]:
    """Locators added in this topic (not `copied`)."""
    return [l for l in locators(record) if not l.get("copied")]


def _has_page(loc: dict) -> bool:
    return loc.get("pdf_page") not in (None, "", [], 0)


def _has_section(loc: dict) -> bool:
    return bool(str(loc.get("section") or "").strip())


def _is_fulltext(access: Any) -> bool:
    return access in FULLTEXT or access == LEGACY_FULLTEXT


def _journal_doi(record: dict) -> str | None:
    for key in ("journal_version", "paper_id", "doi"):
        value = record.get(key)
        if isinstance(value, str):
            match = DOI_RE.search(value)
            if match and not match.group(0).lower().startswith("10.48550/"):  # arXiv DOIs
                return match.group(0).rstrip(".,;)")
    return None


def _is_preprint_version(version: Any) -> bool:
    text = str(version or "").strip().lower()
    if not text:
        return False
    if text.startswith(("arxiv", "preprint")):
        return True
    if not re.search(r"\b(arxiv|preprint)\b", text):
        return False
    # "publisher PDF ...; arXiv fallback not needed", "Journal version via PMC ... from arXiv" are not preprint reads
    return not re.search(r"publisher|journal version (via|read)|version of record|typeset", text)


def _version_from_text(version: Any) -> str:
    text = str(version or "").strip().lower()
    if not text:
        return "unknown"
    if _is_preprint_version(text):
        return "preprint"
    if re.search(r"accepted|postprint|author'?s? (accepted )?manuscript|\baam\b", text):
        return "accepted"
    if re.search(r"\bsubmitted\b", text):
        return "submitted"
    if re.search(r"thesis|dissertation", text):
        return "thesis"
    if re.search(r"publisher|version of record|journal|typeset|\bvor\b", text):
        return "published"
    return "unknown"


def version_read(record: dict) -> str:
    """The version read, from `version_read` when valid, else inferred from the free-text `version`."""
    value = record.get("version_read")
    if value in VERSION_READ:
        return value
    return _version_from_text(record.get("version"))


def _route_has_dated_journal_retry(route: Any) -> bool:
    text = str(route or "")
    for match in DATE_RE.finditer(text):
        window = text[max(0, match.start() - 60): match.end() + 60].lower()
        if "journal" in window and re.search(r"retr(y|ied|ies)|re-?tried|attempt", window):
            return True
    return False


def short_section(section: str, limit: int = 28) -> str:
    section = " ".join(str(section).split())
    match = SECTION_ID_RE.match(section)
    if match:
        return match.group(1)
    return section if len(section) <= limit else section[: limit - 1].rstrip() + "…"


def format_locator(loc: dict | None) -> str:
    if not loc:
        return ""
    parts = []
    if _has_section(loc):
        parts.append("§" + short_section(loc["section"]))
    if _has_page(loc):
        page = loc["pdf_page"]
        parts.append(f"p.{'-'.join(map(str, page)) if isinstance(page, list) else page}")
    return " ".join(parts)


# ---------------------------------------------------------------- labels

def is_preliminary(record: dict) -> bool:
    """예비 근거: a conference abstract, preprint or working paper, or an item not read in full
    (term excerpts, citation context, abstract only, unavailable). A conclusion may not rest on these alone."""
    if str(record.get("venue_type") or "") in PRELIMINARY_VENUES + ("working_paper",):
        return True
    if str(record.get("access") or "") in PRELIMINARY_ACCESS + ("unavailable",):
        return True
    return derive_label(record)["label"] in (LABEL_SECONDARY, LABEL_ABSTRACT, LABEL_NONE)


def derive_label(record: dict) -> dict[str, str]:
    """{"label", "locator", "basis"} for one evidence record."""
    access = record.get("access")
    read_via = record.get("read_via")
    locs = locators(record)
    first = next((l for l in locs if _has_page(l) or _has_section(l)), locs[0] if locs else None)
    if _is_fulltext(access):
        body = [l for l in locs if l.get("read_mode") in BODY_MODES]
        if not body and read_via in ("read_pdf", "read_url"):
            body = [l for l in locs if not l.get("read_mode") and (_has_page(l) or _has_section(l))]
        if body:
            basis = "read_mode " + body[0]["read_mode"] if body[0].get("read_mode") else f"locator + read_via {read_via}"
            return {"label": LABEL_BODY, "locator": format_locator(body[0]), "basis": basis}
        modes = {l.get("read_mode") for l in locs}
        if locs and modes <= set(EXCERPT_MODES):
            basis = "all locators read_mode terms/caption"
        elif read_via not in ("read_pdf", "read_url"):
            basis = f"no read_mode and read_via {read_via or 'missing'}: whole-passage reading not shown"
        else:
            basis = "no locator read as pages/sections/figure"
        return {"label": LABEL_EXCERPTS, "locator": format_locator(first), "basis": basis}
    if access == "excerpts":
        return {"label": LABEL_EXCERPTS, "locator": format_locator(first), "basis": "access excerpts"}
    if access == "secondary":
        return {"label": LABEL_SECONDARY, "locator": format_locator(first), "basis": "access secondary"}
    if access == "abstract_only":
        return {"label": LABEL_ABSTRACT, "locator": "", "basis": "access abstract_only"}
    return {"label": LABEL_NONE, "locator": "", "basis": f"access {access or 'missing'}"}


# ---------------------------------------------------------------- lint

def _finding(level: str, file: str, rule: str, message: str) -> dict[str, str]:
    return {"level": level, "file": file, "rule": rule, "message": message}


def lint_record(record: Any, file: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    err = lambda rule, msg: out.append(_finding("error", file, rule, msg))  # noqa: E731
    warn = lambda rule, msg: out.append(_finding("warning", file, rule, msg))  # noqa: E731
    if not isinstance(record, dict):
        err("not_an_object", "record is not a JSON object")
        return out
    for key in ("paper_id", "title"):
        if not str(record.get(key) or "").strip():
            err(f"missing_{key}", f"{key} is missing")

    access = record.get("access")
    read_via = record.get("read_via")
    locs = locators(record)
    if access in (None, ""):
        err("access_missing", f"access is missing (one of {', '.join(ACCESS)})")
    elif access == LEGACY_FULLTEXT:
        warn("access_legacy_fulltext", "ambiguous: say fulltext_pdf/fulltext_html, or excerpts")
    elif access not in ACCESS:
        err("access_invalid", f"access {access!r} is not one of {', '.join(ACCESS)}")

    if _is_fulltext(access) and not any(_has_page(l) or _has_section(l) for l in locs):
        err("fulltext_without_locator", f"access {access} but no locator has pdf_page or section")
    if access in ("abstract_only", "unavailable") and any(_has_page(l) for l in locs):
        err("pdf_page_without_fulltext", f"access {access} but locators cite pdf_page")
    if read_via == "web_summary" and _is_fulltext(access):
        err("web_summary_fulltext", "read_via web_summary is a model-written summary, not full text")

    if _is_preprint_version(record.get("version")):
        doi = _journal_doi(record)
        reason = record.get("preprint_fallback_reason")
        has_reason = reason is not None and str(reason).strip().lower() not in ("", "null", "none")
        if doi and not has_reason:
            if _route_has_dated_journal_retry(record.get("route")):
                warn("preprint_reason_in_route", f"preprint read with journal DOI {doi}; set "
                     "preprint_fallback_reason (route documents a dated journal retry)")
            else:
                err("preprint_without_reason", f"version is a preprint but the record has journal DOI {doi} "
                    "and no preprint_fallback_reason")

    out.extend(_lint_version_read(record, file))

    if read_via in (None, ""):
        warn("read_via_missing", f"read_via is missing (one of {', '.join(READ_VIA)})")
    elif read_via not in READ_VIA:
        warn("read_via_unknown", f"read_via {read_via!r} is not one of {', '.join(READ_VIA)}")
    for key in ("venue_type", "evidence_role"):
        if not record.get(key):
            warn(f"{key}_missing", f"{key} is missing")
    bad_modes = sorted({str(l["read_mode"]) for l in locs if l.get("read_mode") not in (None, *READ_MODES)})
    if bad_modes:
        warn("read_mode_unknown", f"read_mode {', '.join(bad_modes)} not one of {', '.join(READ_MODES)}")
    if (access in FULLTEXT and locs and all(l.get("read_mode") in EXCERPT_MODES for l in locs)):
        warn("fulltext_terms_only", "all locators are read_mode terms/caption: access should be excerpts")

    out.extend(lint_results(record, file))

    long_quotes = [x for x in locs + [r for r in record.get("results") or [] if isinstance(r, dict)]
                   if len(str(x.get("quote") or "")) > QUOTE_MAX]
    if long_quotes:
        warn("quote_too_long", f"{len(long_quotes)} quote(s) longer than {QUOTE_MAX} characters: "
             "quote the shortest span that carries the point")

    venue = record.get("venue_type")
    if venue in PRELIMINARY_VENUES or access in PRELIMINARY_ACCESS:
        why = f"venue_type {venue}" if venue in PRELIMINARY_VENUES else f"access {access}"
        out.append(_finding("info", file, "preliminary_evidence", f"예비 근거 only ({why})"))
    return out


def lint_reuse(record: Any, file: str, topic: Path) -> list[dict[str, str]]:
    """Rules for records that copy another topic's evidence (`reused_from`, `inherited`/`reused`, `copied`)."""
    out: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return out
    err = lambda rule, msg: out.append(_finding("error", file, rule, msg))  # noqa: E731
    warn = lambda rule, msg: out.append(_finding("warning", file, rule, msg))  # noqa: E731
    origin = record.get("reused_from")
    origin = origin if isinstance(origin, dict) else None
    for criterion in record.get("criteria") or []:
        if not isinstance(criterion, dict) or not (criterion.get("inherited") or criterion.get("reused")):
            continue
        name = str(criterion.get("criterion") or "?")
        if origin is None:
            err("reuse_mark_without_source", f"criterion {name!r} is marked inherited/reused but the record "
                "has no reused_from")
        elif any(isinstance(e, dict) and not e.get("copied") for e in criterion.get("evidence") or []):
            err("reuse_locator_not_copied", f"criterion {name!r} is marked inherited/reused but a locator "
                "lacks copied: true")
    if origin is None:
        return out

    ceiling = LABEL_RANK.get(str(origin.get("label") or ""))
    if ceiling is None:
        err("reuse_label_snapshot_invalid", f"reused_from.label {origin.get('label')!r} is not one of "
            f"{', '.join(LABEL_RANK)}: the label ceiling cannot be checked")
    else:
        label = derive_label(record)["label"]
        if LABEL_RANK[label] > ceiling:
            fresh = fresh_locators(record)
            # access alone gives fulltext a floor, so a rise needs a locator added in this topic
            fresh_label = derive_label({**record, "criteria": [{"evidence": fresh}]})["label"] if fresh else None
            if fresh_label is None or LABEL_RANK[fresh_label] < LABEL_RANK[label]:
                err("reuse_label_above_source", f"label {label} but the source was read as "
                    f"{origin['label']} and no fresh locator supports more")

    stem, source_topic = origin.get("stem"), origin.get("topic")
    if not stem or not source_topic:
        warn("reuse_source_unnamed", "reused_from lacks topic or stem: the source record cannot be checked")
        return out
    source = topic.parent / str(source_topic) / "evidence" / f"{stem}.json"
    if not source.is_file():
        warn("reuse_source_missing", f"source record {source_topic}/evidence/{stem}.json not found")
    elif not origin.get("source_sha256"):
        warn("reuse_source_hash_missing", "reused_from.source_sha256 is missing: cannot tell whether the "
             "source changed")
    elif hashlib.sha256(source.read_bytes()).hexdigest() != origin.get("source_sha256"):
        warn("reuse_source_changed", f"source record {source_topic}/evidence/{stem}.json changed since it "
             "was copied (source_sha256 differs)")
    return out


def _lint_version_read(record: dict, file: str) -> list[dict[str, str]]:
    """`version_read` names the version read; journal-first needs a reason for any other version."""
    out: list[dict[str, str]] = []
    explicit = record.get("version_read")
    if explicit not in (None, "") and explicit not in VERSION_READ:
        out.append(_finding("error", file, "version_read_invalid",
                            f"version_read {explicit!r} is not one of {', '.join(VERSION_READ)}"))
        return out
    if explicit not in (None, ""):
        from_text = _version_from_text(record.get("version"))
        if from_text not in ("unknown", explicit):
            out.append(_finding("warning", file, "version_read_conflict",
                                f"version_read {explicit!r} but version text reads as {from_text!r}"))
    kind = version_read(record)
    # Preprint reads keep their own rule (preprint_without_reason) when inferred from the text.
    if kind not in NON_JOURNAL_VERSIONS or (kind == "preprint" and explicit in (None, "")):
        return out
    doi = _journal_doi(record)
    reason = record.get("preprint_fallback_reason")
    if doi and (reason is None or str(reason).strip().lower() in ("", "null", "none")):
        level = "error" if explicit else "warning"
        out.append(_finding(level, file, "non_journal_version_without_reason",
                            f"{kind} version read but the record has journal DOI {doi}; set "
                            "preprint_fallback_reason (unavailable/access_restricted/tool_error/supplement)"))
    return out


def lint_results(record: dict, file: str) -> list[dict[str, str]]:
    """Structured `results`: quantity, value, unit ("" allowed) and a pdf_page or section each."""
    out: list[dict[str, str]] = []
    items = record.get("results")
    if items is None:
        return out
    if not isinstance(items, list):
        return [_finding("error", file, "results_not_a_list", "results must be a list of objects")]
    seen: set[str] = set()
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            out.append(_finding("error", file, "result_not_an_object", f"results[{index}] is not an object"))
            continue
        name = f"result {item.get('id') or f'#{index}'}"
        err = lambda rule, msg: out.append(_finding("error", file, rule, f"{name}: {msg}"))  # noqa: E731
        if not str(item.get("quantity") or "").strip():
            err("result_missing_quantity", "quantity is missing")
        value = item.get("value")
        if value is None or (isinstance(value, str) and not value.strip()):
            err("result_missing_value", "value is missing")
        elif isinstance(value, bool) or not isinstance(value, (int, float, str)):
            err("result_value_invalid", "value must be a number or a string such as \"14-24\"")
        if not isinstance(item.get("unit"), str):
            err("result_missing_unit", 'unit is missing (use "" for dimensionless)')
        if not (_has_page(item) or _has_section(item)):
            err("result_without_locator", "no pdf_page or section")
        rid = item.get("id")
        if rid not in (None, ""):
            if str(rid) in seen:
                err("result_duplicate_id", f"id {rid} is used twice")
            seen.add(str(rid))
        if item.get("read_mode") not in (None, *READ_MODES):
            out.append(_finding("warning", file, "read_mode_unknown",
                                f"{name}: read_mode {item['read_mode']} not one of {', '.join(READ_MODES)}"))
    if items:
        label = derive_label(record)["label"]
        if label not in (LABEL_BODY, LABEL_EXCERPTS):
            out.append(_finding("warning", file, "results_without_reading",
                                f"{len(items)} result(s) in a record labelled {label}: numbers need the body "
                                "or an excerpt read"))
    return out


def derive_verdict(record: dict) -> tuple[str, str]:
    """Novelty verdict from the closest papers' grades: (verdict, reason)."""
    closest = [c for c in (record.get("closest") or []) if isinstance(c, dict)]
    if not closest:
        return "provisional", "no closest papers graded"
    graded = [(GRADES.get(str(c.get("grade") or "").strip().lower(), 0), c) for c in closest]
    if any(g == GRADES["exact"] for g, _ in graded):
        return "not-novel", "a closest paper is graded Exact"
    if any(g == GRADES["high"] for g, _ in graded):
        return "reframe", "a closest paper is graded High"
    unverified = [c for g, c in graded if g == 0]
    if unverified:
        return "provisional", f"{unverified[0].get('paper_id', '?')} has no grade (unverified)"
    top = max(g for g, _ in graded)
    for g, c in graded:
        if g == top and (not _is_fulltext(c.get("access")) or c.get("read_via") == "web_summary"):
            return "provisional", (f"highest-graded paper {c.get('paper_id', '?')} not read in full "
                                   f"(access {c.get('access')}, read_via {c.get('read_via')})")
    return "novel", "all closest papers Medium or lower, highest-graded read in full"


def lint_novelty(record: Any, file: str) -> tuple[list[dict[str, str]], dict[str, Any]]:
    out: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return [_finding("error", file, "not_an_object", "record is not a JSON object")], {}
    derived, reason = derive_verdict(record)
    stored = str(record.get("verdict") or "").strip().lower()
    row = {"file": file, "card": record.get("card"), "stored": stored or None, "derived": derived, "reason": reason}
    for c in record.get("closest") or []:
        if isinstance(c, dict) and c.get("access") == LEGACY_FULLTEXT:
            out.append(_finding("warning", file, "access_legacy_fulltext",
                                f"{c.get('paper_id', '?')}: ambiguous: say fulltext_pdf/fulltext_html, or excerpts"))
    if not stored:
        out.append(_finding("error", file, "novelty_verdict_missing", f"verdict missing; derived {derived} ({reason})"))
    elif stored != derived:
        if stored == "reframe" and record.get("reframed_from"):
            out.append(_finding("warning", file, "novelty_reframed",
                                f"stored reframe accepted for a rewritten card; derived {derived} ({reason})"))
        else:
            out.append(_finding("error", file, "novelty_verdict_mismatch",
                                f"stored {stored} but derived {derived} ({reason})"))
    elif derived == "reframe" and record.get("reframed_from"):
        out.append(_finding("warning", file, "novelty_second_high",
                            "rewritten card graded High again: a second High makes it not-novel"))
    return out, row


def _load(path: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def resolve_folders(path: str | Path) -> tuple[Path, Path | None, Path | None]:
    """(topic, evidence dir, novelty dir) for a topic folder or an evidence folder."""
    path = Path(path).expanduser()
    if (path / "evidence").is_dir():
        topic, evidence = path, path / "evidence"
    elif path.is_dir() and (path.name == "evidence" or any(
            '"paper_id"' in f.read_text(encoding="utf-8", errors="replace") for f in path.glob("*.json"))):
        topic, evidence = path.parent, path
    else:
        topic, evidence = path, None
    novelty = topic / "ideas" / "novelty"
    return topic, evidence, novelty if novelty.is_dir() else None


def lint_folder(path: str | Path) -> dict[str, Any]:
    topic, evidence, novelty = resolve_folders(path)
    findings: list[dict[str, str]] = []
    novelty_rows: list[dict[str, Any]] = []
    records = 0
    for folder, kind in ((evidence, "evidence"), (novelty, "novelty")):
        if folder is None:
            continue
        for file in sorted(folder.glob("*.json")):
            name = file.relative_to(topic).as_posix() if file.is_relative_to(topic) else file.name
            data, problem = _load(file)
            if problem:
                findings.append(_finding("error", name, "invalid_json", problem))
                continue
            if kind == "evidence":
                records += 1
                findings.extend(lint_record(data, name))
                findings.extend(lint_reuse(data, name, topic))
                source = data.get("source_file") if isinstance(data, dict) else None
                if source and not (topic / str(source)).is_file():
                    findings.append(_finding("warning", name, "source_file_missing",
                                             f"source_file {source} not found in the topic folder"))
            else:
                found, row = lint_novelty(data, name)
                findings.extend(found)
                if row:
                    novelty_rows.append(row)
    from .conflicts import lint_conflicts
    findings.extend(lint_conflicts(topic))
    counts = {level: sum(1 for f in findings if f["level"] == level) for level in ("error", "warning", "info")}
    return {
        "ok": counts["error"] == 0 and evidence is not None,
        "topic": str(topic),
        "evidence_folder": str(evidence) if evidence else None,
        "summary": {"records": records, "novelty_records": len(novelty_rows), "errors": counts["error"],
                    "warnings": counts["warning"], "info": counts["info"]},
        "findings": findings,
        "novelty": novelty_rows,
    }


def _origin(data: dict) -> str:
    source = data.get("reused_from")
    return f"reused:{source['topic']}" if isinstance(source, dict) and source.get("topic") else "direct"


def labels_folder(path: str | Path) -> list[dict[str, Any]]:
    topic, evidence, _ = resolve_folders(path)
    rows = []
    for file in sorted(evidence.glob("*.json")) if evidence else []:
        data, problem = _load(file)
        if problem or not isinstance(data, dict):
            rows.append({"file": file.name, "title": "", "label": LABEL_NONE, "locator": "",
                         "basis": "unreadable record", "venue_type": None, "version": None,
                         "origin": "direct"})
            continue
        rows.append({"file": file.name, "title": _short(data.get("title"), 50), **derive_label(data),
                     "venue_type": data.get("venue_type"), "version": _short(data.get("version"), 40),
                     "origin": _origin(data)})
    return rows


def _page_text(pdf: Path, pages: list[int], cache: dict[int, str]) -> str:
    from scholarly_access_agent.runtime.reader import read_pdf

    for page in pages:
        if page not in cache:
            result = read_pdf(str(pdf), pages=str(page), max_chars=24000)
            if not result.get("ok"):
                raise ValueError(str(result.get("status") or "unreadable PDF"))
            cache[page] = " ".join(str(p.get("text") or "") for p in result.get("passages") or [])
    return " ".join(cache[p] for p in pages)


def _squash(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = re.sub(r"-\s*\n\s*", "", text)
    return " ".join(text.split()).casefold()


def quote_found(quote: str, page_text: str) -> bool:
    """True when `quote` is printed in `page_text` (NFKC, soft hyphens, line-break hyphens, whitespace, case ignored)."""
    needle = _squash(quote)
    return bool(needle) and needle in _squash(page_text)


def _targets(item: dict, fields: tuple[str, ...]) -> list[tuple[str, float]]:
    from scholarly_access_agent.trace import _prose, number_tokens

    out = []
    for field in fields:
        value = item.get(field)
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            out.append((str(value), float(value)))
        elif field == "summary":  # prose: skip Table/Fig/section numbers
            out.extend(number_tokens(_prose(str(value))))
        else:
            out.extend(number_tokens(str(value), strict=False))
    return out


# Thousands grouped with a space, thin space or no-break space, as many journals print them ("33 496 171").
SPACED_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:[     ]\d{3})+(?![\d.,]\d)")


def _page_numbers(text: str) -> list[float]:
    """Numbers printed on a page, plus each space-grouped run read as one number."""
    from scholarly_access_agent.trace import number_tokens

    found = [v for _, v in number_tokens(text, strict=False)]
    found += [float(re.sub(r"\D", "", m.group(0))) for m in SPACED_THOUSANDS.finditer(text)]
    return found


def verify_folder(path: str | Path, record: str | None = None, write: bool = False,
                  today: str | None = None) -> dict[str, Any]:
    """Re-read each result's (and page locator's) PDF page from `source_file`; check its numbers are printed there.

    Local files only. With `write`, each checked result gets
    verified_by = {"date", "method": "read_pdf p.N", "ok"}.
    """
    from datetime import date

    from scholarly_access_agent.trace import _pages, values_match

    topic, evidence, _ = resolve_folders(path)
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    written: list[str] = []
    today = today or date.today().isoformat()
    files = sorted(evidence.glob("*.json")) if evidence else []
    if record:
        files = [f for f in files if f.stem == record]
        if not files:
            notes.append(f"{record}: no evidence/{record}.json")
    for file in files:
        data, problem = _load(file)
        if problem or not isinstance(data, dict):
            notes.append(f"{file.stem}: skipped (unreadable record)")
            continue
        source = data.get("source_file")
        if not source:
            notes.append(f"{file.stem}: skipped (no source_file)")
            continue
        pdf = (topic / str(source)).resolve()
        if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
            notes.append(f"{file.stem}: skipped (source_file {source} not found)")
            continue
        cache: dict[int, str] = {}
        changed = False
        checks = [("result", r, ("value", "lo", "hi")) for r in data.get("results") or [] if isinstance(r, dict)]
        checks += [("locator", l, ("summary",)) for l in locators(data) if _has_page(l)]
        for kind, item, fields in checks:
            name = str(item.get("id") or "") if kind == "result" else format_locator(item)
            pages = sorted(_pages(item.get("pdf_page")))
            row = {"record": file.stem, "kind": kind, "id": name, "pages": pages, "values": [], "missing": [], "quote": None}
            if not pages:
                rows.append({**row, "status": "skipped", "reason": "no pdf_page"})
                continue
            targets = _targets(item, fields)
            try:
                text = _page_text(pdf, pages, cache)
            except ValueError as exc:
                rows.append({**row, "status": "error", "reason": str(exc)})
                continue
            if item.get("quote"):
                row["quote"] = "ok" if quote_found(str(item["quote"]), text) else "missing"
            found = _page_numbers(text)
            missing = [w for w, v in targets if not any(values_match(w, v, f) for f in found)]
            row.update(values=[w for w, _ in targets], missing=missing)
            if not targets:
                status = "no_numbers" if kind == "locator" else "missing"
            else:
                status = "missing" if missing else "ok"
            rows.append({**row, "status": status})
            if write and kind == "result":
                span = f"{pages[0]}-{pages[-1]}" if len(pages) > 1 else str(pages[0])
                item["verified_by"] = {"date": today, "method": f"read_pdf p.{span}", "ok": status == "ok"}
                changed = True
        if changed:
            file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            written.append(file.name)
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("ok", "missing", "no_numbers", "skipped", "error")}
    counts["quote_missing"] = sum(1 for r in rows if r.get("quote") == "missing")
    return {"ok": counts["missing"] == 0 and counts["error"] == 0 and counts["quote_missing"] == 0, "topic": str(topic),
            "evidence_folder": str(evidence) if evidence else None, "summary": counts,
            "checks": rows, "notes": notes, "written": written}


def summary_line(result: dict[str, Any], folder: str | Path) -> str:
    s = result["summary"]
    return (f"evidence_lint: {s['errors']} errors, {s['warnings']} warnings, {s['info']} info "
            f"(run `scholarly-access-agent evidence lint {folder}`)")


# ---------------------------------------------------------------- output

def _short(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _table(headers: list[str], rows: Iterable[list[str]]) -> str:
    rows = [[str(c) for c in r] for r in rows]
    widths = [max([_width(h)] + [_width(r[i]) for r in rows]) for i, h in enumerate(headers)]
    line = lambda cells: "  ".join(c + " " * (w - _width(c)) for c, w in zip(cells, widths)).rstrip()  # noqa: E731
    return "\n".join([line(headers), line(["-" * w for w in widths])] + [line(r) for r in rows])


def _cell(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|")


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(prog="scholarly-access-agent evidence", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    lint = sub.add_parser("lint", help="Check evidence (and novelty) records; exit 1 on any error.")
    lint.add_argument("path", help="topic folder or its evidence/ folder")
    lint.add_argument("--json", action="store_true", help="print JSON instead of a table")
    lab = sub.add_parser("labels", help="Derived read-depth label and locator per evidence record.")
    lab.add_argument("path", help="topic folder or its evidence/ folder")
    fmt = lab.add_mutually_exclusive_group()
    fmt.add_argument("--markdown", action="store_true", help="print a Markdown pipe table for a report")
    fmt.add_argument("--json", action="store_true", help="print JSON")
    ver = sub.add_parser("verify", help="Re-read each result's PDF page from source_file and check its value "
                                        "is printed there; exit 1 when one is missing.")
    ver.add_argument("path", help="topic folder or its evidence/ folder")
    ver.add_argument("--record", help="only this record (evidence file stem)")
    ver.add_argument("--write", action="store_true", help="store verified_by on each checked result")
    ver.add_argument("--json", action="store_true", help="print JSON")
    cov = sub.add_parser("coverage", help="Was the search measured, and do the read records cover both recent and "
                                          "foundational work? (offline; warnings only)")
    cov.add_argument("path", help="topic folder")
    cov.add_argument("--era-focus", choices=("both", "origin", "current"), default="both",
                     help="the era the question asks about; only switches off the warning for the other era")
    cov.add_argument("--json", action="store_true", help="print JSON")
    handoff = sub.add_parser("handoff", help="Validate a review and list reusable evidence for the next skill (JSON).")
    handoff.add_argument("path", help="topic folder")
    con = sub.add_parser("conflicts", help="Results that disagree between records for one named comparison "
                                           "(offline), or the 쟁점 table from data/conflicts.json.")
    con.add_argument("path", help="topic folder")
    what = con.add_mutually_exclusive_group(required=True)
    what.add_argument("--quantity", help="regex on results' quantity (case-insensitive)")
    what.add_argument("--table", action="store_true", help="print the Markdown 쟁점 table from data/conflicts.json")
    con.add_argument("--condition", help="regex on results' condition (case-insensitive)")
    con.add_argument("--unit", help="only this unit (Å and A are the same)")
    con.add_argument("--tol", type=float, default=0.1,
                     help="relative gap below which non-overlapping values still agree (default 0.1)")
    con.add_argument("--log", action="store_true", help="append this check to data/conflicts.json")
    con.add_argument("--json", action="store_true", help="print JSON")
    a = ap.parse_args(argv)

    if not Path(a.path).expanduser().is_dir():
        print(f"not a folder: {a.path}", file=sys.stderr)
        return 2
    if a.command == "handoff":
        from .handoff import review_handoff

        result = review_handoff(Path(a.path).expanduser())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if a.command == "conflicts":
        from . import conflicts
        try:
            if a.table:
                print(conflicts.conflict_table(Path(a.path).expanduser()), end="")
                return 0
            result = conflicts.find_conflicts(a.path, a.quantity, a.condition, a.unit, a.tol)
            if a.log:
                result["logged_to"] = str(conflicts.log_check(a.path, result))
        except (re.error, ValueError) as exc:
            print(f"conflicts: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=1) if a.json else conflicts.text(result))
        return 0
    if a.command == "coverage":
        from .coverage import coverage, text
        res = coverage(Path(a.path).expanduser(), a.era_focus)
        print(json.dumps(res, ensure_ascii=False, indent=1) if a.json else text(res))
        return 0
    if a.command == "lint":
        result = lint_folder(a.path)
        if a.json:
            print(json.dumps(result, ensure_ascii=False, indent=1))
        else:
            if result["evidence_folder"] is None:
                print(f"no evidence/ folder found under {a.path}")
            if result["findings"]:
                print(_table(["level", "file", "rule", "message"],
                             ([f["level"], f["file"], f["rule"], f["message"]] for f in result["findings"])))
            if result["novelty"]:
                print()
                print(_table(["novelty", "stored", "derived", "reason"],
                             ([r["file"], r["stored"] or "-", r["derived"], r["reason"]] for r in result["novelty"])))
            print()
            s = result["summary"]
            print(f"{s['errors']} errors, {s['warnings']} warnings, {s['info']} info in {s['records']} evidence "
                  f"and {s['novelty_records']} novelty records")
        return 0 if result["summary"]["errors"] == 0 and result["evidence_folder"] else 1

    if a.command == "verify":
        result = verify_folder(a.path, record=a.record, write=a.write)
        if a.json:
            print(json.dumps(result, ensure_ascii=False, indent=1))
        else:
            if result["checks"]:
                print(_table(["status", "record", "kind", "id", "page", "values", "missing / reason"],
                             ([r["status"], r["record"], r["kind"], r["id"] or "-",
                               ",".join(map(str, r["pages"])) or "-", " ".join(r["values"]) or "-",
                               " ".join(r["missing"]) or r.get("reason", "")] for r in result["checks"])))
            for note in result["notes"]:
                print(f"note: {note}")
            if result["written"]:
                print(f"wrote verified_by to {', '.join(result['written'])}")
            s = result["summary"]
            print(f"{s['ok']} ok, {s['missing']} missing, {s['error']} errors, {s['skipped']} skipped, "
                  f"{s['no_numbers']} locators without numbers, {s['quote_missing']} quotes missing")
        return 0 if result["ok"] else 1

    rows = labels_folder(a.path)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    elif a.markdown:
        print("| 파일 | 제목 | 확인 수준 | 위치 | venue_type | version | origin |")
        print("|---|---|---|---|---|---|---|")
        for r in rows:
            print("| " + " | ".join(_cell(r[k]) for k in ("file", "title", "label", "locator", "venue_type", "version", "origin"))
                  + " |")
    else:
        print(_table(["file", "title", "label", "locator", "venue_type", "version", "origin"],
                     ([r["file"], r["title"], r["label"], r["locator"], r["venue_type"] or "-", r["version"],
                       r["origin"]]
                      for r in rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
