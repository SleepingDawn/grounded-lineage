import json
import tempfile
import unittest
from pathlib import Path


class SkillHandoffTests(unittest.TestCase):
    def test_install_status_detects_mixed_versions_and_is_read_only(self):
        from scholarly_access_agent.installer import inspect_installation

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source" / "research-lineage"
            installed = root / "codex" / "research-lineage"
            for d in (source, installed):
                (d / "references").mkdir(parents=True)
            (source / "SKILL.md").write_text("new\n", encoding="utf-8")
            (source / "references/a.md").write_text("new\n", encoding="utf-8")
            (installed / "SKILL.md").write_text("old\n", encoding="utf-8")
            (installed / "references/local-runtime.md").write_text("client-only", encoding="utf-8")
            row = inspect_installation(source, installed)
            self.assertEqual(row["status"], "drift")
            self.assertEqual(row["missing"], ["references/a.md"])
            self.assertEqual(row["changed"], ["SKILL.md"])
            self.assertNotEqual(row["source_version"], row["installed_version"])
            self.assertEqual((installed / "SKILL.md").read_text(encoding="utf-8"), "old\n")

    def test_handoff_reuses_only_matching_read_versions_and_stops_overstatement(self):
        from scholarly_access_agent.handoff import review_handoff

        with tempfile.TemporaryDirectory() as tmp:
            topic = Path(tmp)
            (topic / "evidence").mkdir()
            (topic / "README.md").write_text("# Fixture", encoding="utf-8")
            record = dict(paper_id="https://doi.org/10.5555/expected", title="Expected paper",
                          access="abstract_only", read_via="manual", version="journal",
                          version_read="published", venue_type="journal", criteria=[], limitations=[])
            (topic / "evidence/a.json").write_text(json.dumps(record), encoding="utf-8")
            lineage = {
                "meta": {"mode": "topic"}, "axes": [], "lanes": [{"question": "What is known?"}],
                "nodes": [{"id": "a", "url": "https://doi.org/10.5555/expected", "evidence": "a"}],
                "rows": [{"node": "a", "level": "fulltext"}],
            }
            (topic / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")
            handoff = review_handoff(topic)
            self.assertFalse(handoff["ok"])
            self.assertIn("evidence_level_overstated", [x["code"] for x in handoff["problems"]])
            self.assertEqual(handoff["lineage"]["questions"], ["What is known?"])
            lineage["rows"][0]["level"] = "abstract"
            lineage["nodes"][0]["url"] = "https://doi.org/10.5555/other"
            (topic / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")
            self.assertIn("evidence_paper_mismatch", [x["code"] for x in review_handoff(topic)["problems"]])
            lineage["nodes"][0]["url"] = "https://doi.org/10.5555/expected"
            (topic / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")
            handoff = review_handoff(topic)
            self.assertTrue(handoff["ok"])
            self.assertEqual(handoff["records"][0]["key"], "a")
            self.assertEqual(handoff["records"][0]["level"], "abstract")

            for binding in ({"url": "https://doi.org/10.5555/expected"}, {"openalex": "W123"}):
                lineage["nodes"][0]["openalex"] = "W123"
                lineage["rows"][0] = {**binding, "level": "fulltext"}
                (topic / "lineage.json").write_text(json.dumps(lineage), encoding="utf-8")
                self.assertIn("evidence_level_overstated", [x["code"] for x in review_handoff(topic)["problems"]])

            (topic / "evidence/bad.json").write_text("[]", encoding="utf-8")
            handoff = review_handoff(topic)
            self.assertFalse(handoff["ok"])
            self.assertIn("not_an_object", [x["code"] for x in handoff["problems"]])
            self.assertEqual([r["key"] for r in handoff["records"]], ["a"])

    def test_topic_report_can_require_evidence_keys_without_breaking_legacy_trace(self):
        from scholarly_access_agent.trace import trace_report

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ideas.md"
            path.write_text("# Ideas\n\nAn unsupported citation [999].\n\nA [1](foo.md) link or `[2]` index.",
                            encoding="utf-8")
            self.assertTrue(trace_report(path)["ok"])
            trace = trace_report(path, require_evidence_keys=True)
            self.assertFalse(trace["ok"])
            self.assertEqual([f["rule"] for f in trace["findings"]], ["numbered_citation"])

    def test_preprint_alias_and_journal_doi_can_identify_one_work(self):
        from scholarly_access_agent.handoff import different_work

        record = {"paper_id": "arXiv:2401.12345v2", "journal_version": "10.5555/journal"}
        self.assertFalse(different_work({"url": "https://doi.org/10.48550/arXiv.2401.12345"}, record))
        self.assertFalse(different_work({"url": "https://doi.org/10.5555/JOURNAL?tracking=1"}, record))
        self.assertTrue(different_work({"url": "https://doi.org/10.5555/another"}, record))

    def test_lineage_does_not_render_linked_citation_only_record_as_full_text(self):
        from scholarly_access_agent.handoff import lineage_evidence_problems

        with tempfile.TemporaryDirectory() as tmp:
            topic = Path(tmp)
            (topic / "evidence").mkdir()
            data = dict(paper_id="10.5555/example", title="A paper", access="fulltext_pdf",
                        read_via="citing_paper", version="journal", venue_type="journal", limitations=[],
                        criteria=[{"criterion": "method", "judgment": "met", "evidence": [
                            {"pdf_page": 2, "read_mode": "pages", "source_url": "https://example.org/citing"}]}])
            (topic / "evidence/cited.json").write_text(json.dumps(data), encoding="utf-8")
            lineage = {"nodes": [{"id": "n", "evidence": "cited"}]}
            self.assertIn("evidence_read_route_mismatch",
                          [x["code"] for x in lineage_evidence_problems(lineage, topic)])
