import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scholarly_access_agent import papers


def record(**extra):
    base = {
        "title": "Some paper",
        "year": 2024,
        "access": "fulltext_pdf",
        "read_via": "read_pdf",
        "criteria": [{"criterion": "method", "judgment": "uses X",
                      "evidence": [{"pdf_page": 3, "read_mode": "pages", "quote": "we use X"}]}],
    }
    base.update(extra)
    return base


class PapersIndexTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, topic, stem, data):
        folder = self.root / topic / "evidence"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{stem}.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def test_groups_same_doi_across_topics(self):
        self.put("A", "x", record(doi="10.1234/x"))
        self.put("B", "x2", record(doi="10.1234/x"))
        index = papers.build_index(self.root, today="2026-12-02")
        self.assertEqual(len(index["works"]), 1)
        self.assertEqual({r["topic"] for r in index["works"][0]["records"]}, {"A", "B"})
        self.assertEqual(index["built_on"], "2026-12-02")
        self.assertIsInstance(index["built_epoch"], float)

    def test_preprint_and_journal_join_via_journal_version(self):
        self.put("A", "pre", record(paper_id="arXiv:2401.00001", journal_version="10.1234/x"))
        self.put("B", "pub", record(doi="10.1234/x"))
        index = papers.build_index(self.root)
        self.assertEqual(len(index["works"]), 1)
        self.assertEqual(index["works"][0]["ids"]["arxiv"], ["2401.00001"])
        self.assertEqual(index["works"][0]["ids"]["doi"], ["10.1234/x"])

    def test_same_title_different_doi_stays_apart(self):
        self.put("A", "p", record(doi="10.1234/x", title="Same Title"))
        self.put("B", "q", record(doi="10.1234/y", title="same  title"))
        index = papers.build_index(self.root)
        self.assertEqual(len(index["works"]), 2)
        self.assertTrue(any(w["code"] == "same_title_different_ids" for w in index["warnings"]))

    def test_unreadable_record_listed_with_errors(self):
        self.put("A", "bad", "{not json")
        self.put("A", "ok", record(doi="10.1234/x"))
        index = papers.build_index(self.root)
        rows = [r for w in index["works"] for r in w["records"]]
        bad = next(r for r in rows if r["stem"] == "bad")
        self.assertGreaterEqual(bad["lint_errors"], 1)
        self.assertEqual(len(rows), 2)

    def test_reused_record_nests_under_root(self):
        self.put("A", "s", record(doi="10.1234/x"))
        copy = record(doi="10.1234/x", reused_from={"topic": "A", "stem": "s", "label": "본문 확인"})
        copy["criteria"][0]["evidence"][0]["copied"] = True
        copy["criteria"].append({"criterion": "new", "judgment": "j",
                                 "evidence": [{"pdf_page": 5, "read_mode": "pages"}]})
        self.put("B", "s", copy)
        index = papers.build_index(self.root)
        self.assertEqual(len(index["works"]), 1)
        records = index["works"][0]["records"]
        self.assertEqual([(r["topic"], r["stem"]) for r in records], [("A", "s")])
        self.assertFalse(records[0]["adds_reading"])
        reused = records[0]["reused"]
        self.assertEqual([(r["topic"], r["stem"]) for r in reused], [("B", "s")])
        self.assertTrue(reused[0]["adds_reading"])

    def test_read_on_falls_back_to_mtime(self):
        self.put("A", "m", record(doi="10.1234/m"))
        self.put("A", "d", record(doi="10.1234/d", read_on="2026-01-02"))
        rows = {r["stem"]: r for w in papers.build_index(self.root)["works"] for r in w["records"]}
        self.assertEqual(rows["m"]["read_on_source"], "mtime")
        self.assertRegex(rows["m"]["read_on"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(rows["d"]["read_on"], "2026-01-02")
        self.assertEqual(rows["d"]["read_on_source"], "record")

    def test_skips_papers_and_hidden_dirs(self):
        self.put("A", "x", record(doi="10.1234/x"))
        self.put("_papers", "y", record(doi="10.1234/y"))
        self.put(".git", "z", record(doi="10.1234/z"))
        index = papers.build_index(self.root)
        self.assertEqual({r["topic"] for w in index["works"] for r in w["records"]}, {"A"})

    def test_write_index_is_atomic(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = papers.write_index(self.root, papers.build_index(self.root))
        before = (out / "index.json").read_text(encoding="utf-8")
        self.put("A", "y", record(doi="10.1234/y"))
        with mock.patch.object(papers, "_write_markdown", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                papers.write_index(self.root, papers.build_index(self.root))
        self.assertEqual((out / "index.json").read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith("_papers")], ["_papers"])
        # a later good write replaces it
        papers.write_index(self.root, papers.build_index(self.root))
        self.assertEqual(len(json.loads((out / "index.json").read_text(encoding="utf-8"))["works"]), 2)

    def test_markdown_links(self):
        self.put("A", "x", record(doi="10.1234/X"))
        out = papers.write_index(self.root, papers.build_index(self.root))
        slug = papers.build_index(self.root)["works"][0]["slug"]
        self.assertEqual(slug, "10.1234-x")
        work = (out / "works" / f"{slug}.md").read_text(encoding="utf-8")
        self.assertIn("[[topics/A]]", work)
        self.assertIn("we use X", work)
        topic = (out / "topics" / "A.md").read_text(encoding="utf-8")
        self.assertIn(f"[[works/{slug}]]", topic)
        self.assertIn("A/A.html", topic)
        self.assertTrue((out / "README.md").is_file())

    def test_cli_index_json(self):
        self.put("A", "x", record(doi="10.1234/x"))
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["papers", "index", "--root", str(self.root), "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(buf.getvalue())["works"]), 1)
        self.assertTrue((self.root / "_papers" / "index.json").is_file())


if __name__ == "__main__":
    unittest.main()
