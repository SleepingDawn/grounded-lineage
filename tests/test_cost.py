import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scholarly_access_agent import cost


def run(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cost.main(list(argv))
    return code, json.loads(buf.getvalue())


class CostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = str(Path(self.tmp.name) / ".cost" / "ledger.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_deep_costs_more_than_default_and_roles_sum_to_total(self):
        _, d = run("--ledger", self.ledger, "estimate", "--playbook", "status")
        _, deep = run("--ledger", self.ledger, "estimate", "--playbook", "status", "--preset", "deep")
        self.assertGreater(deep["total_tokens"], d["total_tokens"])
        self.assertEqual(sum(d["by_role"].values()), d["total_tokens"])
        self.assertEqual(d["calibrated_stages"], "0/4")
        self.assertIsNone(d["plan_pct_per_mtok"])

    def test_topics_adds_topic_stages_and_skip_status_drops_review(self):
        _, full = run("--ledger", self.ledger, "estimate", "--playbook", "topics")
        _, only = run("--ledger", self.ledger, "estimate", "--playbook", "topics", "--skip-status", "--records", "20")
        self.assertIn("read", full["stages"])
        self.assertIn("novelty_read", full["stages"])
        self.assertNotIn("read", only["stages"])
        self.assertLess(only["total_tokens"], full["total_tokens"])
        self.assertEqual(full["topic"]["records"], full["counts"]["read"])

    def test_overrides_replace_preset_counts(self):
        _, out = run("--ledger", self.ledger, "estimate", "--playbook", "status", "--read", "10", "--pdf", "2")
        self.assertEqual(out["counts"]["read"], 10)
        self.assertEqual(out["counts"]["pdf"], 2)

    def test_cap_shrinks_figures_and_pdfs_before_reading(self):
        _, base = run("--ledger", self.ledger, "estimate", "--playbook", "status")
        cap = base["total_tokens"] - 20_000
        _, out = run("--ledger", self.ledger, "estimate", "--playbook", "status", "--cap-tokens", str(cap))
        self.assertFalse(out["fits"])
        reduced = out["reduced"]
        self.assertTrue(reduced["fits"])
        self.assertLessEqual(reduced["total_tokens"], cap)
        self.assertEqual(reduced["counts"]["read"], 22)  # figures/PDFs absorbed the cut
        self.assertLess(reduced["counts"]["figures"] + reduced["counts"]["pdf"], 15)

    def test_topics_cap_shrinks_topic_stages_before_reading(self):
        _, base = run("--ledger", self.ledger, "estimate", "--playbook", "topics")
        cap = base["total_tokens"] - 150_000
        _, out = run("--ledger", self.ledger, "estimate", "--playbook", "topics", "--cap-tokens", str(cap))
        red = out["reduced"]
        self.assertTrue(red["fits"])
        self.assertEqual(red["counts"]["figures"], 0)
        self.assertLess(red["topic"]["cells"], 10)
        self.assertEqual(red["topic"]["rounds"], 3)  # novelty rounds never shrink
        _, only = run("--ledger", self.ledger, "estimate", "--playbook", "topics", "--skip-status",
                      "--records", "20", "--cap-tokens", "200000")
        self.assertIsNone(only["reduced"]["counts"])
        self.assertGreaterEqual(only["reduced"]["topic"]["cards"], 3)

    def test_record_calibrates_later_estimates(self):
        _, base = run("--ledger", self.ledger, "estimate", "--playbook", "status")
        est = base["stages"]["read"]["tokens"]
        for i in range(3):
            run("--ledger", self.ledger, "record", "--run", f"r{i}", "--stage", "read",
                "--tokens", str(est * 2), "--estimated", str(est), "--plan-pct", "4")
        _, after = run("--ledger", self.ledger, "estimate", "--playbook", "status")
        self.assertEqual(after["stages"]["read"]["factor"], 2.0)
        self.assertEqual(after["stages"]["read"]["calibrated_runs"], 3)
        self.assertAlmostEqual(after["stages"]["read"]["tokens"], est * 2, delta=1000)
        self.assertIsNotNone(after["plan_pct_per_mtok"])
        self.assertIn("plan_pct_estimate", after)

    def test_remaining_pct_caps_at_half_once_rate_is_known(self):
        run("--ledger", self.ledger, "record", "--run", "r", "--stage", "read",
            "--tokens", "1000000", "--estimated", "1000000", "--plan-pct", "10")
        _, out = run("--ledger", self.ledger, "estimate", "--playbook", "status", "--remaining-pct", "10")
        self.assertEqual(out["cap_tokens"], 500_000)

    def test_cap_pct_without_rate_explains_instead_of_guessing(self):
        _, out = run("--ledger", self.ledger, "estimate", "--playbook", "status", "--cap-pct", "20")
        self.assertNotIn("cap_tokens", out)
        self.assertIn("cap_note", out)

    def test_smallest_of_all_convertible_caps_wins(self):
        run("--ledger", self.ledger, "record", "--run", "r", "--stage", "read",
            "--tokens", "100000", "--estimated", "100000", "--plan-pct", "10")
        for cap_tokens, cap_pct, remaining_pct, expected in (
            (200000, 5, 30, 50000),
            (25000, 5, 30, 25000),
            (200000, 5, 4, 20000),
            (200000, 0, 30, 0),
        ):
            with self.subTest(expected=expected):
                code, out = run("--ledger", self.ledger, "estimate", "--playbook", "status",
                                "--cap-tokens", str(cap_tokens), "--cap-pct", str(cap_pct),
                                "--remaining-pct", str(remaining_pct))
                self.assertEqual(code, 0)
                self.assertEqual(out["cap_tokens"], expected)
                self.assertEqual(out["cap_sources"], {"cap_tokens": cap_tokens, "cap_pct": cap_pct * 10000,
                                                      "half_remaining_pct": remaining_pct * 5000})
                self.assertEqual(out["reduced"]["fits"], out["reduced"]["total_tokens"] <= expected)

    def test_explicit_cap_survives_missing_conversion_with_notice(self):
        _, out = run("--ledger", self.ledger, "estimate", "--playbook", "status",
                     "--cap-tokens", "200000", "--cap-pct", "5", "--remaining-pct", "30")
        self.assertEqual(out["cap_tokens"], 200000)
        self.assertEqual(out["cap_sources"], {"cap_tokens": 200000})
        self.assertEqual(out["unconverted_caps"], ["cap_pct", "half_remaining_pct"])
        self.assertIn("cap_note", out)
        _, stopped = run("--ledger", self.ledger, "estimate", "--playbook", "status",
                         "--cap-pct", "5", "--remaining-pct", "0")
        self.assertEqual(stopped["cap_tokens"], 0)
        self.assertEqual(stopped["unconverted_caps"], ["cap_pct"])

    def test_invalid_caps_are_rejected(self):
        for arg, value in (("--cap-tokens", "-1"), ("--cap-pct", "nan"), ("--remaining-pct", "101")):
            with self.subTest(arg=arg):
                code, out = run("--ledger", self.ledger, "estimate", "--playbook", "status", arg, value)
                self.assertEqual(code, 1)
                self.assertFalse(out["ok"])

    def test_estimate_reads_existing_ledger_and_leaves_both_topic_states_untouched(self):
        topic = Path(self.tmp.name) / "existing-topic"
        topic.mkdir()
        (topic / "README.md").write_text("Existing review", encoding="utf-8")
        run("--ledger", self.ledger, "record", "--run", "r", "--stage", "read",
            "--tokens", "100000", "--plan-pct", "10")
        root = Path(self.tmp.name)
        before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        with patch("socket.create_connection", side_effect=AssertionError("network during dry run")), \
             patch("socket.getaddrinfo", side_effect=AssertionError("DNS during dry run")):
            for ledger in (self.ledger, str(root / "fresh-topic" / ".cost" / "ledger.jsonl")):
                code, _ = run("--ledger", ledger, "estimate", "--playbook", "status",
                              "--cap-tokens", "200000", "--cap-pct", "5")
                self.assertEqual(code, 0)
        after = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(after, before)
        self.assertFalse((root / "fresh-topic").exists())

    def test_report_sums_one_run_and_rejects_unknown_stage(self):
        run("--ledger", self.ledger, "record", "--run", "A", "--stage", "read", "--tokens", "100", "--estimated", "50")
        run("--ledger", self.ledger, "record", "--run", "A", "--stage", "locate", "--tokens", "30")
        run("--ledger", self.ledger, "record", "--run", "B", "--stage", "read", "--tokens", "999")
        _, rep = run("--ledger", self.ledger, "report", "--run", "A")
        self.assertEqual(rep["measured_tokens"], 130)
        self.assertEqual(rep["estimated_tokens"], 50)
        code, err = run("--ledger", self.ledger, "record", "--run", "A", "--stage", "nope", "--tokens", "1")
        self.assertEqual(code, 1)
        self.assertFalse(err["ok"])


if __name__ == "__main__":
    unittest.main()
