import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scholarly_access_agent import cli, evidence
from scholarly_access_agent.evidence import derive_label, derive_verdict, lint_folder, lint_record
from scholarly_access_agent.runtime import report


def rec(**fields):
    base = {"paper_id": "10.1103/PhysRevB.1.1", "title": "A paper", "version": "publisher PDF",
            "access": "fulltext_pdf", "read_via": "read_pdf", "venue_type": "journal", "evidence_role": "empirical",
            "criteria": [{"criterion": "c", "evidence": [{"pdf_page": 5, "section": "IV.A Results", "summary": "s"}]}]}
    base.update(fields)
    return base


def locs(*items):
    return [{"criterion": "c", "evidence": list(items)}]


def rules(findings, level=None):
    return {f["rule"] for f in findings if level is None or f["level"] == level}


class LabelTests(unittest.TestCase):
    def test_fulltext_with_read_via_and_locator_is_body(self):
        result = derive_label(rec())
        self.assertEqual(result["label"], "본문 확인")
        self.assertEqual(result["locator"], "§IV.A p.5")

    def test_fulltext_with_body_read_mode(self):
        record = rec(read_via=None, criteria=locs({"section": "Methods", "read_mode": "sections"}))
        self.assertEqual(derive_label(record)["label"], "본문 확인")
        self.assertEqual(derive_label(record)["locator"], "§Methods")

    def test_fulltext_terms_only_is_excerpts_and_warns(self):
        record = rec(criteria=locs({"pdf_page": 3, "read_mode": "terms"}, {"pdf_page": 4, "read_mode": "caption"}))
        self.assertEqual(derive_label(record)["label"], "발췌 확인")
        self.assertIn("fulltext_terms_only", rules(lint_record(record, "x.json"), "warning"))

    def test_fulltext_without_read_via_or_read_mode_is_not_body(self):
        self.assertEqual(derive_label(rec(access="fulltext", read_via=None))["label"], "발췌 확인")

    def test_other_access_levels(self):
        self.assertEqual(derive_label(rec(access="excerpts"))["label"], "발췌 확인")
        secondary = rec(access="secondary", read_via="citing_paper",
                        criteria=locs({"section": "II", "read_mode": "citing"}))
        self.assertEqual(derive_label(secondary)["label"], "인용 맥락만")
        self.assertEqual(derive_label(rec(access="abstract_only", criteria=[]))["label"], "초록만 확인")
        self.assertEqual(derive_label(rec(access="unavailable", criteria=[]))["label"], "미확인")
        self.assertEqual(derive_label(rec(access=None))["label"], "미확인")


class LintTests(unittest.TestCase):
    def test_clean_record_has_no_errors_or_warnings(self):
        self.assertEqual(lint_record(rec(), "x.json"), [])

    def test_missing_ids_and_access(self):
        found = rules(lint_record(rec(paper_id="", title=None, access=None), "x.json"), "error")
        self.assertTrue({"missing_paper_id", "missing_title", "access_missing"} <= found)
        self.assertIn("access_invalid", rules(lint_record(rec(access="full"), "x.json"), "error"))

    def test_legacy_fulltext_is_warning(self):
        findings = lint_record(rec(access="fulltext"), "x.json")
        self.assertIn("access_legacy_fulltext", rules(findings, "warning"))
        self.assertEqual(rules(findings, "error"), set())

    def test_fulltext_without_locator(self):
        record = rec(criteria=locs({"summary": "no place"}))
        self.assertIn("fulltext_without_locator", rules(lint_record(record, "x.json"), "error"))

    def test_abstract_with_pdf_page(self):
        record = rec(access="abstract_only")
        self.assertIn("pdf_page_without_fulltext", rules(lint_record(record, "x.json"), "error"))

    def test_web_summary_fulltext(self):
        record = rec(access="fulltext_html", read_via="web_summary")
        self.assertIn("web_summary_fulltext", rules(lint_record(record, "x.json"), "error"))

    def test_preprint_with_journal_doi(self):
        record = rec(version="arXiv 2401.11427v2 (HTML)", access="fulltext_html", read_via="read_url")
        self.assertIn("preprint_without_reason", rules(lint_record(record, "x.json"), "error"))
        ok = dict(record, preprint_fallback_reason="access_restricted")
        self.assertNotIn("preprint_without_reason", rules(lint_record(ok, "x.json")))
        retried = dict(record, route="Fell back to arXiv. Journal retry 2026-11-23: still 403.")
        found = lint_record(retried, "x.json")
        self.assertNotIn("preprint_without_reason", rules(found))
        self.assertIn("preprint_reason_in_route", rules(found, "warning"))
        publisher = rec(version="publisher PDF (APS); journal version read, arXiv fallback not needed")
        self.assertNotIn("preprint_without_reason", rules(lint_record(publisher, "x.json")))
        arxiv_only = rec(paper_id="arXiv:2607.11384", version="preprint", access="excerpts")
        self.assertNotIn("preprint_without_reason", rules(lint_record(arxiv_only, "x.json")))

    def test_version_read_values(self):
        self.assertIn("version_read_invalid", rules(lint_record(rec(version_read="postprint"), "x.json"), "error"))
        for kind in evidence.VERSION_READ:
            self.assertNotIn("version_read_invalid", rules(lint_record(rec(version_read=kind), "x.json")), kind)

    def test_accepted_manuscript_with_journal_doi_needs_a_reason(self):
        # park2018aem, 2026-12-01: the Wiley version gave 403, the accepted manuscript was read
        record = rec(paper_id="10.1002/aelm.201800091", version_read="accepted",
                     version="accepted manuscript (Qucosa)")
        self.assertIn("non_journal_version_without_reason", rules(lint_record(record, "x.json"), "error"))
        ok = dict(record, preprint_fallback_reason="access_restricted")
        self.assertNotIn("non_journal_version_without_reason", rules(lint_record(ok, "x.json")))
        published = rec(version_read="published")
        self.assertNotIn("non_journal_version_without_reason", rules(lint_record(published, "x.json")))

    def test_version_read_inferred_from_free_text_warns_only(self):
        record = rec(paper_id="10.1002/aelm.201800091", version="accepted manuscript (postprint), Qucosa")
        found = lint_record(record, "x.json")
        self.assertIn("non_journal_version_without_reason", rules(found, "warning"))
        self.assertEqual(evidence.version_read(record), "accepted")
        self.assertEqual(evidence.version_read(rec(version="publisher PDF")), "published")
        self.assertEqual(evidence.version_read(rec(version="arXiv 2401.11427v2")), "preprint")
        self.assertEqual(evidence.version_read(rec(version="PhD thesis, OSTI scan")), "thesis")
        self.assertEqual(evidence.version_read(rec(version="")), "unknown")

    def test_version_read_conflicting_with_text_warns(self):
        record = rec(version_read="published", version="arXiv 2401.11427v2 (HTML)")
        self.assertIn("version_read_conflict", rules(lint_record(record, "x.json"), "warning"))

    def test_warnings_and_preliminary_info(self):
        found = lint_record(rec(read_via=None, venue_type=None, evidence_role=None), "x.json")
        self.assertTrue({"read_via_missing", "venue_type_missing", "evidence_role_missing"} <= rules(found, "warning"))
        self.assertIn("read_via_unknown", rules(lint_record(rec(read_via="browser"), "x.json"), "warning"))
        prelim = lint_record(rec(venue_type="conference_abstract"), "x.json")
        self.assertIn("preliminary_evidence", rules(prelim, "info"))
        self.assertIn("예비 근거", prelim[-1]["message"])
        self.assertIn("preliminary_evidence", rules(lint_record(rec(access="excerpts"), "x.json"), "info"))


class NoveltyTests(unittest.TestCase):
    def close(self, grade, access="fulltext_pdf", read_via="read_pdf"):
        return {"paper_id": f"p-{grade}", "grade": grade, "access": access, "read_via": read_via}

    def test_derivation(self):
        self.assertEqual(derive_verdict({"closest": [self.close("Exact"), self.close("High")]})[0], "not-novel")
        self.assertEqual(derive_verdict({"closest": [self.close("High"), self.close("Low")]})[0], "reframe")
        medium_web = self.close("Medium", "abstract_only", "web_summary")
        self.assertEqual(derive_verdict({"closest": [self.close("Medium"), medium_web]})[0], "provisional")
        self.assertEqual(derive_verdict({"closest": [self.close("Medium"), self.close("Low", "abstract_only")]})[0],
                         "novel")
        self.assertEqual(derive_verdict({"closest": [self.close("Medium", "fulltext_html", "web_summary")]})[0],
                         "provisional")
        self.assertEqual(derive_verdict({"closest": [self.close("unknown"), self.close("Low")]})[0], "provisional")

    def test_mismatch_is_error_and_reframed_accepted(self):
        record = {"card": "C1", "verdict": "novel",
                  "closest": [self.close("Medium", "abstract_only", "web_summary")]}
        found, row = evidence.lint_novelty(record, "C1.json")
        self.assertIn("novelty_verdict_mismatch", rules(found, "error"))
        self.assertEqual(row["derived"], "provisional")
        rewritten = {"card": "C3b", "verdict": "reframe", "reframed_from": "C3", "closest": [self.close("Medium")]}
        self.assertEqual(rules(evidence.lint_novelty(rewritten, "C3b.json")[0], "error"), set())


class FolderAndCliTests(unittest.TestCase):
    def make_topic(self, root: Path, bad=True):
        (root / "evidence").mkdir()
        (root / "ideas" / "novelty").mkdir(parents=True)
        (root / "evidence" / "good.json").write_text(json.dumps(rec()), encoding="utf-8")
        (root / "evidence" / "abs.json").write_text(
            json.dumps(rec(access="abstract_only", criteria=[], title="Abstract paper")), encoding="utf-8")
        if bad:
            (root / "evidence" / "broken.json").write_text("{not json", encoding="utf-8")
        (root / "ideas" / "novelty" / "C1.json").write_text(json.dumps(
            {"card": "C1", "verdict": "novel", "closest": [{"paper_id": "x", "grade": "Low",
                                                            "access": "fulltext_pdf", "read_via": "read_pdf"}]}),
            encoding="utf-8")

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["evidence", *args])
        return code, out.getvalue()

    def test_lint_folder_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.make_topic(root)
            result = lint_folder(root)
            self.assertEqual(result["summary"]["errors"], 1)
            self.assertIn("invalid_json", rules(result["findings"], "error"))
            self.assertEqual(result["summary"]["novelty_records"], 1)
            code, text = self.run_cli("lint", str(root), "--json")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(text)["summary"]["errors"], 1)
            code, text = self.run_cli("lint", str(root / "evidence"))
            self.assertEqual(code, 1)
            self.assertIn("invalid_json", text)
            (root / "evidence" / "broken.json").unlink()
            self.assertEqual(self.run_cli("lint", str(root))[0], 0)
            self.assertEqual(self.run_cli("lint", str(root / "missing"))[0], 2)

    def test_labels_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.make_topic(root, bad=False)
            code, text = self.run_cli("labels", str(root), "--markdown")
            self.assertEqual(code, 0)
            self.assertIn("| good.json | A paper | 본문 확인 | §IV.A p.5 | journal |", text)
            self.assertIn("초록만 확인", text)
            code, text = self.run_cli("labels", str(root))
            self.assertEqual(code, 0)
            self.assertIn("본문 확인", text)

    def test_labels_origin_column(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.make_topic(root, bad=False)
            data = json.loads((root / "evidence" / "good.json").read_text(encoding="utf-8"))
            data["reused_from"] = {"topic": "A", "stem": "good", "read_on": "2026-11-20",
                                   "copied_on": "2026-12-01", "label": "본문 확인", "via": []}
            (root / "evidence" / "copy.json").write_text(json.dumps(data), encoding="utf-8")
            rows = {r["file"]: r for r in evidence.labels_folder(root)}
            self.assertEqual(rows["good.json"]["origin"], "direct")
            self.assertEqual(rows["copy.json"]["origin"], "reused:A")
            code, text = self.run_cli("labels", str(root), "--markdown")
            self.assertIn("reused:A", text)


class RenderHookTests(unittest.TestCase):
    def fake_render(self, *args, **kwargs):
        return {"ok": True, "engine": "reportlab", "warnings": ["no_korean_font"]}

    def test_render_adds_lint_summary(self):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(report, "_render_reportlab", side_effect=self.fake_render):
            root = Path(directory)
            (root / "evidence").mkdir()
            (root / "evidence" / "bad.json").write_text(json.dumps(rec(access="full")), encoding="utf-8")
            (root / "ideas").mkdir()
            for md in (root / "report.md", root / "ideas" / "README.md"):
                md.write_text("# Report\n\ntext\n", encoding="utf-8")
                result = report.render_report(md, engine="reportlab")
                self.assertTrue(result["ok"])
                self.assertEqual(result["warnings"][0], "no_korean_font")
                self.assertTrue(any(w.startswith("evidence_lint error: evidence/bad.json access_invalid")
                                    for w in result["warnings"]))
                self.assertTrue(result["warnings"][-1].startswith("evidence_lint: 1 errors, 0 warnings"))
                self.assertIn("scholarly-access-agent evidence lint", result["warnings"][-1])

    def test_render_without_evidence_or_with_lint_crash(self):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(report, "_render_reportlab", side_effect=self.fake_render):
            md = Path(directory) / "report.md"
            md.write_text("# Report\n", encoding="utf-8")
            self.assertEqual(report.render_report(md, engine="reportlab")["warnings"], ["no_korean_font"])
            (Path(directory) / "evidence").mkdir()
            with mock.patch.object(evidence, "lint_folder", side_effect=RuntimeError("boom")):
                result = report.render_report(md, engine="reportlab")
            self.assertTrue(result["ok"])
            self.assertEqual(result["warnings"][-1], "evidence_lint_failed: RuntimeError")


class ReuseLintTests(unittest.TestCase):
    def reused(self, source_label="초록만 확인", sha="0" * 64, **fields):
        base = rec(reused_from={"topic": "Src", "stem": "p1", "read_on": "2026-01-01", "copied_on": "2026-02-01",
                                "source_sha256": sha, "label": source_label, "via": "papers reuse"})
        base.update(fields)
        return base

    def lint(self, record, topic=None):
        if topic is not None:
            return evidence.lint_reuse(record, "x.json", topic)
        with tempfile.TemporaryDirectory() as tmp:
            return evidence.lint_reuse(record, "x.json", Path(tmp) / "Topic")

    def test_quote_too_long_warns(self):
        long = rec(criteria=locs({"pdf_page": 5, "quote": "a" * 201}))
        self.assertIn("quote_too_long", rules(lint_record(long, "x.json"), "warning"))
        ok = rec(criteria=locs({"pdf_page": 5, "quote": "a" * evidence.QUOTE_MAX}))
        self.assertNotIn("quote_too_long", rules(lint_record(ok, "x.json")))

    def test_quote_too_long_in_results_warns(self):
        record = rec(results=[{"quantity": "q", "value": 1, "unit": "", "pdf_page": 5, "quote": "a" * 201}])
        self.assertIn("quote_too_long", rules(lint_record(record, "x.json"), "warning"))

    def test_inherited_without_reused_from_is_error(self):
        record = rec(criteria=[{"criterion": "c", "inherited": True, "evidence": [{"pdf_page": 5, "copied": True}]}])
        self.assertIn("reuse_mark_without_source", rules(self.lint(record), "error"))

    def test_inherited_locator_must_be_copied(self):
        record = self.reused(source_label="본문 확인",
                             criteria=[{"criterion": "c", "inherited": True, "evidence": [{"pdf_page": 5}]}])
        self.assertIn("reuse_locator_not_copied", rules(self.lint(record), "error"))

    def test_label_ceiling_from_snapshot(self):
        record = self.reused(criteria=locs({"pdf_page": 5, "read_mode": "pages", "copied": True}))
        self.assertIn("reuse_label_above_source", rules(self.lint(record), "error"))

    def test_label_rises_with_fresh_locator(self):
        record = self.reused(criteria=locs({"pdf_page": 5, "read_mode": "pages", "copied": True},
                                           {"pdf_page": 3, "read_mode": "pages"}))
        self.assertNotIn("reuse_label_above_source", rules(self.lint(record)))
        self.assertEqual([l["pdf_page"] for l in evidence.fresh_locators(record)], [3])
        self.assertEqual([l["pdf_page"] for l in evidence.copied_locators(record)], [5])

    def test_ceiling_not_bypassed_by_access_floor(self):
        a = self.reused(source_label="인용 맥락만",
                        criteria=locs({"pdf_page": 5, "read_mode": "terms", "copied": True}))
        self.assertIn("reuse_label_above_source", rules(self.lint(a), "error"))
        b = self.reused(criteria=locs({"section": "2 Methods", "copied": True}))
        self.assertIn("reuse_label_above_source", rules(self.lint(b), "error"))
        c = self.reused(source_label="인용 맥락만", criteria=locs({"section": "2 Methods", "copied": True}))
        self.assertIn("reuse_label_above_source", rules(self.lint(c), "error"))

    def test_ceiling_at_excerpts_label(self):
        record = self.reused(source_label="발췌 확인",
                             criteria=locs({"pdf_page": 5, "read_mode": "pages", "copied": True}))
        self.assertIn("reuse_label_above_source", rules(self.lint(record), "error"))
        fresh = self.reused(source_label="발췌 확인",
                            criteria=locs({"pdf_page": 5, "read_mode": "pages", "copied": True},
                                          {"pdf_page": 6, "read_mode": "pages"}))
        self.assertNotIn("reuse_label_above_source", rules(self.lint(fresh)))
        at = self.reused(source_label="발췌 확인", criteria=locs({"pdf_page": 5, "read_mode": "terms", "copied": True}))
        self.assertNotIn("reuse_label_above_source", rules(self.lint(at)))

    def test_snapshot_label_invalid_is_error(self):
        for label in (None, "", "nonsense"):
            record = self.reused(criteria=locs({"pdf_page": 5, "copied": True}))
            record["reused_from"]["label"] = label
            self.assertIn("reuse_label_snapshot_invalid", rules(self.lint(record), "error"))

    def test_unnamed_source_warns(self):
        record = self.reused(source_label="본문 확인")
        del record["reused_from"]["stem"]
        self.assertIn("reuse_source_unnamed", rules(self.lint(record), "warning"))

    def test_source_hash_missing_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "Src" / "evidence"
            src.mkdir(parents=True)
            (src / "p1.json").write_bytes(b"{}")
            record = self.reused(source_label="본문 확인")
            del record["reused_from"]["source_sha256"]
            found = self.lint(record, Path(tmp) / "Topic")
        self.assertIn("reuse_source_hash_missing", rules(found, "warning"))
        self.assertNotIn("reuse_source_changed", rules(found))

    def test_reuse_source_missing_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            findings = self.lint(self.reused(source_label="본문 확인"), Path(tmp) / "Topic")
        self.assertIn("reuse_source_missing", rules(findings, "warning"))
        self.assertEqual(rules(findings, "error"), set())

    def test_reuse_source_changed_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "Src" / "evidence"
            src.mkdir(parents=True)
            data = b'{"paper_id": "x"}'
            (src / "p1.json").write_bytes(data)
            topic = Path(tmp) / "Topic"
            same = self.lint(self.reused(source_label="본문 확인", sha=hashlib.sha256(data).hexdigest()), topic)
            diff = self.lint(self.reused(source_label="본문 확인"), topic)
        self.assertNotIn("reuse_source_changed", rules(same))
        self.assertIn("reuse_source_changed", rules(diff, "warning"))

    def test_existing_records_unchanged(self):
        self.assertEqual(lint_record(rec(), "x.json"), [])
        self.assertEqual(self.lint(rec()), [])

    def test_lint_folder_runs_reuse_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            topic = Path(tmp) / "Topic"
            (topic / "evidence").mkdir(parents=True)
            record = self.reused(criteria=locs({"pdf_page": 5, "read_mode": "pages", "copied": True}))
            (topic / "evidence" / "a.json").write_text(json.dumps(record), encoding="utf-8")
            found = rules(lint_folder(topic)["findings"])
        self.assertTrue({"reuse_label_above_source", "reuse_source_missing"} <= found)


class QuoteAnchorTests(unittest.TestCase):
    def test_quote_found_normalizes(self):
        page = "… thermal conductivity of 2.1 W/mK …"
        self.assertTrue(evidence.quote_found("thermal con-\nductivity of 2.1 W/mK", page))
        self.assertTrue(evidence.quote_found("figure of merit", "The \ufb01gure of  merit"))
        self.assertTrue(evidence.quote_found("soft\u00adhyphen", "SOFTHYPHEN"))

    def test_quote_found_rejects_absent(self):
        self.assertFalse(evidence.quote_found("glass transition at 500 K", "thermal conductivity of 2.1 W/mK"))
        self.assertFalse(evidence.quote_found("", "anything"))

    def test_verify_reports_quote_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "evidence").mkdir()
            (root / "pdfs").mkdir()
            (root / "pdfs" / "p.pdf").write_bytes(b"%PDF")
            record = rec(source_file="pdfs/p.pdf", criteria=locs(
                {"pdf_page": 1, "section": "A", "summary": "s", "quote": "thermal con-\nductivity of 2.1"},
                {"pdf_page": 1, "section": "B", "summary": "s", "quote": "never printed here"},
                {"pdf_page": 1, "section": "C", "summary": "s"}))
            record["results"] = [{"id": "k", "quantity": "kappa", "value": 2.1, "unit": "W/mK", "pdf_page": 1,
                                  "quote": "kappa = 2.1"}]
            (root / "evidence" / "p.json").write_text(json.dumps(record), encoding="utf-8")
            page = "The thermal conductivity of 2.1 W/mK; kappa = 2.1 here."
            with mock.patch.object(evidence, "_page_text", return_value=page):
                result = evidence.verify_folder(root)
            quotes = {(r["kind"], r["id"]): r["quote"] for r in result["checks"]}
            self.assertEqual(quotes[("result", "k")], "ok")
            self.assertEqual(quotes[("locator", "§A p.1")], "ok")
            self.assertEqual(quotes[("locator", "§B p.1")], "missing")
            self.assertIsNone(quotes[("locator", "§C p.1")])
            self.assertEqual(result["summary"]["quote_missing"], 1)
            self.assertFalse(result["ok"])
            with mock.patch.object(evidence, "_page_text", return_value=page + " never printed here"):
                self.assertTrue(evidence.verify_folder(root)["ok"])


if __name__ == "__main__":
    unittest.main()
