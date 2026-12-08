import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from scholarly_access_agent import evidence
from scholarly_access_agent.conflicts import conflict_table, find_conflicts, lint_conflicts


def rec(paper_id, results, access="fulltext_pdf"):
    return {"paper_id": paper_id, "title": f"Paper {paper_id}", "version": "publisher PDF", "access": access,
            "read_via": "read_pdf", "venue_type": "journal", "evidence_role": "empirical",
            "criteria": [{"criterion": "c", "evidence": [{"pdf_page": 4, "section": "Results", "read_mode": "pages"}]}],
            "results": results}


def res(rid, quantity, value, unit, condition="", lo=None, hi=None):
    return {"id": rid, "quantity": quantity, "value": value, "lo": lo, "hi": hi, "unit": unit,
            "condition": condition, "pdf_page": 4, "section": "Table 1", "read_mode": "pages"}


class Topic:
    def __init__(self, records):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name)
        (self.path / "evidence").mkdir()
        for key, record in records.items():
            (self.path / "evidence" / f"{key}.json").write_text(json.dumps(record), encoding="utf-8")

    def conflicts(self, data):
        (self.path / "data").mkdir(exist_ok=True)
        (self.path / "data" / "conflicts.json").write_text(json.dumps(data), encoding="utf-8")

    def close(self):
        self._tmp.cleanup()


def pair_keys(result, kind=None):
    return {tuple(sorted((p["a"]["key"], p["b"]["key"]))) for p in result["pairs"] if kind in (None, p["kind"])}


class FindTests(unittest.TestCase):
    def setUp(self):
        self.topic = Topic({
            "a": rec("10.1/a", [res("mae", "force MAE (MPtrj test)", 30.0, "meV/Å", "MPtrj test split")]),
            "b": rec("10.1/b", [res("mae", "force MAE", 52.0, "meV/A", "MPtrj test split")]),
            "c": rec("10.1/c", [res("mae", "force MAE", 31.0, "meV/A", "MPtrj test split", lo=29.0, hi=33.0)]),
            "d": rec("10.1/d", [res("mae", "force MAE", 0.05, "eV/A", "MPtrj test split")]),
            "e": rec("10.1/e", [res("mae", "force MAE", "~40", "meV/A", "OC20")]),
        })

    def tearDown(self):
        self.topic.close()

    def test_flags_values_whose_ranges_do_not_overlap(self):
        result = find_conflicts(self.topic.path, quantity="force MAE")
        self.assertIn(("a", "b"), pair_keys(result, "disagree"))
        self.assertIn(("b", "c"), pair_keys(result, "disagree"))
        self.assertNotIn(("a", "c"), pair_keys(result))  # 30 lies inside c's 29-33

    def test_converts_meV_to_eV_before_comparing(self):
        result = find_conflicts(self.topic.path, quantity="force MAE")
        self.assertEqual(result["units"], ["eV/A"])
        self.assertIn(("a", "d"), pair_keys(result, "disagree"))  # 0.05 eV/A = 50 meV/A vs 30
        self.assertNotIn(("b", "d"), pair_keys(result))           # 50 vs 52: within tol

    def test_different_units_are_not_compared(self):
        topic = Topic({"p": rec("10.1/p", [res("t", "Tg", 1450, "K")]),
                       "q": rec("10.1/q", [res("t", "Tg", 1200, "C")])})
        try:
            result = find_conflicts(topic.path, quantity="Tg")
            self.assertEqual(result["pairs"], [])
            self.assertEqual(result["units"], ["C", "K"])
        finally:
            topic.close()

    def test_condition_filter_and_non_numeric_values(self):
        result = find_conflicts(self.topic.path, quantity="force MAE", condition="OC20")
        self.assertEqual([r["key"] for r in result["rows"]], [])
        self.assertEqual([s["key"] for s in result["skipped"]], ["e"])

    def test_tolerance_hides_small_gaps(self):
        result = find_conflicts(self.topic.path, quantity="force MAE", tol=0.5)
        self.assertEqual(pair_keys(result, "disagree"), set())

    def test_sign_flip_and_same_work(self):
        topic = Topic({
            "x": rec("10.1/x", [res("de", "E(m) - E(t)", 49.6, "meV/f.u.", "HfO2, PBEsol")]),
            "y": rec("https://doi.org/10.1/X", [res("de", "E(t) - E(m)", -50.0, "meV/f.u.", "HfO2")]),
        })
        try:
            result = find_conflicts(topic.path, quantity=r"E\(")
            pair = result["pairs"][0]
            self.assertEqual(pair["kind"], "sign")
            self.assertTrue(pair["same_work"])
        finally:
            topic.close()


class LintTests(unittest.TestCase):
    def setUp(self):
        self.topic = Topic({
            "a": rec("10.1/a", [res("mae", "force MAE", 30.0, "meV/A")]),
            "b": rec("10.1/b", [res("mae", "force MAE", 52.0, "meV/A")], access="abstract_only"),
        })

    def tearDown(self):
        self.topic.close()

    def entry(self, **fields):
        base = {"id": "k1", "claim": "MPtrj force MAE of model M", "verdict": "contested", "status": "open",
                "metric_note": "same split, same model", "sides": [
                    {"key": "a", "rids": ["mae"], "says": "30 meV/A"},
                    {"key": "b", "rids": ["mae"], "says": "52 meV/A"}]}
        base.update(fields)
        return base

    def rules(self, data, level=None):
        self.topic.conflicts(data)
        return {f["rule"] for f in lint_conflicts(self.topic.path) if level in (None, f["level"])}

    def test_no_file_no_findings(self):
        self.assertEqual(lint_conflicts(self.topic.path), [])

    def test_unknown_key_or_result_is_an_error(self):
        bad = self.entry(sides=[{"key": "a", "rids": ["nope"], "says": "x"}, {"key": "zz", "rids": ["mae"], "says": "y"}])
        self.assertTrue({"conflict_unknown_result", "conflict_unknown_key"} <= self.rules({"conflicts": [bad]}, "error"))

    def test_contested_side_not_read_in_full_text_warns(self):
        self.assertIn("contested_side_not_fulltext", self.rules({"conflicts": [self.entry()]}, "warning"))

    def test_explained_needs_a_metric_note(self):
        self.assertIn("conflict_without_note", self.rules({"conflicts": [self.entry(verdict="explained", metric_note="")]}, "error"))

    def test_bad_verdict_status_and_one_side(self):
        found = self.rules({"conflicts": [self.entry(verdict="maybe", status="done", sides=self.entry()["sides"][:1])]}, "error")
        self.assertTrue({"conflict_bad_verdict", "conflict_bad_status", "conflict_needs_two_sides"} <= found)

    def test_open_extraction_error_warns(self):
        self.assertIn("extraction_error_open", self.rules({"conflicts": [self.entry(verdict="extraction_error")]}, "warning"))

    def test_lint_folder_includes_conflict_findings(self):
        self.topic.conflicts({"conflicts": [self.entry(sides=[{"key": "zz", "rids": [], "says": ""}] * 2)]})
        result = evidence.lint_folder(self.topic.path)
        self.assertIn("conflict_unknown_key", {f["rule"] for f in result["findings"]})
        self.assertFalse(result["ok"])


class TableAndCliTests(unittest.TestCase):
    def test_table_cites_results_and_labels(self):
        topic = Topic({"a": rec("10.1/a", [res("mae", "force MAE", 30.0, "meV/A")]),
                       "b": rec("10.1/b", [res("mae", "force MAE", 52.0, "meV/A")], access="abstract_only")})
        try:
            topic.conflicts({"conflicts": [
                {"id": "k1", "claim": "MPtrj force MAE", "verdict": "contested", "status": "open", "metric_note": "same split",
                 "sides": [{"key": "a", "rids": ["mae"], "says": "30"}, {"key": "b", "rids": ["mae"], "says": "52"}]},
                {"id": "k2", "claim": "other", "verdict": "explained", "metric_note": "different split",
                 "sides": [{"key": "a", "rids": ["mae"], "says": "30"}, {"key": "b", "rids": ["mae"], "says": "52"}]}]})
            table = conflict_table(topic.path)
            self.assertIn("[@a#mae]", table)
            self.assertIn("초록만 확인", table)
            self.assertIn("MPtrj force MAE", table)
            self.assertIn("different split", table)  # explained entries listed with their explanation
            self.assertLess(table.index("MPtrj force MAE"), table.index("different split"))
        finally:
            topic.close()

    def test_cli_log_appends_the_check(self):
        topic = Topic({"a": rec("10.1/a", [res("mae", "force MAE", 30.0, "meV/A")]),
                       "b": rec("10.1/b", [res("mae", "force MAE", 52.0, "meV/A")])})
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = evidence.main(["conflicts", str(topic.path), "--quantity", "force MAE", "--log"])
            self.assertEqual(code, 0)
            self.assertIn("disagree", out.getvalue())
            data = json.loads((topic.path / "data" / "conflicts.json").read_text(encoding="utf-8"))
            self.assertEqual(data["checks"][0]["quantity"], "force MAE")
            self.assertEqual(data["checks"][0]["pairs"], 1)
            self.assertEqual(data.get("conflicts", []), [])
        finally:
            topic.close()


if __name__ == "__main__":
    unittest.main()
