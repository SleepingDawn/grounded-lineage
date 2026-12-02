import json
import os
import tempfile
import time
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

    def age(self, path, hours=2):
        old = time.time() - hours * 3600
        os.utime(path, (old, old))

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

    def test_malformed_but_valid_json_is_listed(self):
        self.put("A", "c", record(doi="10.1234/c", criteria=5))
        self.put("A", "r", record(doi="10.1234/r", results=5))
        self.put("A", "root", record(doi="10.1234/o"))
        self.put("B", "t", record(doi="10.1234/o", reused_from={"topic": ["A"], "stem": "root"}))
        index = papers.build_index(self.root)
        rows = {r["stem"]: r for w in index["works"] for r in w["records"]}
        for stem in ("c", "r", "t"):
            self.assertGreaterEqual(rows[stem]["lint_errors"], 1, stem)
        self.assertEqual(len(rows), 4)

    def test_vetoed_merge_gives_unique_keys_and_warning(self):
        self.put("A", "p", record(doi="10.1234/a", paper_id="arXiv:2401.00001"))
        self.put("A", "m", record(paper_id="arXiv:2401.00001", journal_version="10.1234/b"))
        self.put("A", "r", record(doi="10.1234/a", openalex="W1"))
        index = papers.build_index(self.root)
        keys = [w["key"] for w in index["works"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertGreaterEqual(len(index["works"]), 2)
        self.assertTrue(any(w["code"] == "merge_vetoed" for w in index["warnings"]))

    def test_key_prefers_journal_doi_in_any_scan_order(self):
        for first, second in (("A", "B"), ("B", "A")):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for topic, data in ((first, record(paper_id="arXiv:2401.00001", journal_version="10.1234/j",
                                                   doi="10.48550/arXiv.2401.00001")),
                                    (second, record(doi="10.1234/j"))):
                    (root / topic / "evidence").mkdir(parents=True)
                    (root / topic / "evidence" / "s.json").write_text(json.dumps(data), encoding="utf-8")
                work = papers.build_index(root)["works"]
                self.assertEqual(len(work), 1)
                self.assertEqual((work[0]["key"], work[0]["slug"]), ("doi:10.1234/j", "10.1234-j"))

    def test_swap_failure_restores_old_and_cleans_tmp(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = papers.write_index(self.root, papers.build_index(self.root))
        before = (out / "index.json").read_text(encoding="utf-8")
        orig = Path.rename

        def fail_new(self, target):
            if self.name.startswith("_papers.tmp"):
                raise OSError("no")
            return orig(self, target)

        def fail_aside(self, target):
            if self.name == "_papers":
                raise OSError("no")
            return orig(self, target)

        for fake in (fail_new, fail_aside):
            with mock.patch.object(Path, "rename", fake), self.assertRaises(OSError):
                papers.write_index(self.root, papers.build_index(self.root))
            self.assertEqual((out / "index.json").read_text(encoding="utf-8"), before)
            self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith("_papers")], ["_papers"])

    def test_orphaned_old_index_is_restored_not_deleted(self):
        self.put("A", "x", record(doi="10.1234/x"))
        orphan = self.root / "_papers.old-1-2"
        orphan.mkdir()
        (orphan / "index.json").write_text('{"orphan": true}', encoding="utf-8")
        self.age(orphan)
        orig = Path.rename

        def fail_new(self, target):
            if self.name.startswith("_papers.tmp"):
                raise OSError("no")
            return orig(self, target)

        with mock.patch.object(Path, "rename", fail_new), self.assertRaises(OSError):
            papers.write_index(self.root, papers.build_index(self.root))
        self.assertEqual((self.root / "_papers" / "index.json").read_text(encoding="utf-8"), '{"orphan": true}')

    def test_carry_file_survives_from_old_dir(self):
        orphan = self.root / "_papers.old-1-2"
        orphan.mkdir()
        (orphan / "keep.json").write_text("{}", encoding="utf-8")
        self.age(orphan)
        self.put("A", "x", record(doi="10.1234/x"))
        with mock.patch.object(papers, "CARRY", ("keep.json",)):
            out = papers.write_index(self.root, papers.build_index(self.root))
        self.assertTrue((out / "keep.json").is_file())
        self.assertFalse(orphan.exists())

    def test_only_stale_temp_dirs_are_removed(self):
        self.put("A", "x", record(doi="10.1234/x"))
        fresh, old = self.root / "_papers.tmp-111", self.root / "_papers.tmp-222"
        fresh.mkdir()
        old.mkdir()
        self.age(old)
        papers.write_index(self.root, papers.build_index(self.root))
        self.assertTrue(fresh.exists())
        self.assertFalse(old.exists())

    def test_fresh_old_dir_is_not_restored_or_deleted(self):
        self.put("A", "x", record(doi="10.1234/x"))
        fresh = self.root / "_papers.old-1-2"
        fresh.mkdir()
        (fresh / "index.json").write_text('{"fresh": true}', encoding="utf-8")
        out = papers.write_index(self.root, papers.build_index(self.root))
        self.assertTrue(fresh.exists())
        self.assertIn("works", json.loads((out / "index.json").read_text(encoding="utf-8")))

    def test_dir_vanishing_during_scan_does_not_raise(self):
        ghost = self.root / "_papers.old-9-9"
        ghost.mkdir()
        real_stat = Path.stat

        def vanish(self, *a, **k):
            if self.name == ghost.name:
                raise FileNotFoundError(self.name)
            return real_stat(self, *a, **k)

        with mock.patch.object(Path, "stat", vanish):
            self.assertEqual(papers._recover(self.root), [])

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


class PapersLookupReuseTest(unittest.TestCase):
    setUp = PapersIndexTest.setUp
    put = PapersIndexTest.put

    def built(self):
        papers.write_index(self.root, papers.build_index(self.root))

    def test_lookup_accepts_doi_url_arxiv_openalex(self):
        self.put("A", "d", record(doi="10.1234/X"))
        self.put("A", "p", record(paper_id="arXiv:2206.07697"))
        self.put("A", "o", record(openalex="W123"))
        self.built()
        out = papers.lookup(self.root, ["https://doi.org/10.1234/X", "arXiv:2206.07697", "W123", "10.9999/none"])
        found = [r["found"] for r in out["results"]]
        self.assertEqual(found, [True, True, True, False])
        self.assertIsNone(out["results"][3]["work"])
        self.assertEqual(out["results"][0]["work"]["records"][0]["stem"], "d")
        self.assertFalse(out["stale"])

    def test_lookup_sorts_records_by_level_then_date(self):
        self.put("A", "weak", {"title": "t", "doi": "10.1234/x", "access": "abstract_only", "criteria": []})
        self.put("B", "old", record(doi="10.1234/x", read_on="2026-01-01"))
        self.put("C", "new", record(doi="10.1234/x", read_on="2026-06-01"))
        self.built()
        stems = [r["stem"] for r in papers.lookup(self.root, ["10.1234/x"])["results"][0]["work"]["records"]]
        self.assertEqual(stems, ["new", "old", "weak"])

    def test_lookup_flags_stale_index(self):
        path = self.put("A", "x", record(doi="10.1234/x"))
        self.built()
        later = time.time() + 120
        os.utime(path, (later, later))
        self.assertTrue(papers.lookup(self.root, ["10.1234/x"])["stale"])
        self.assertFalse(papers.lookup(self.root, ["10.1234/x"], rebuild=True)["stale"])

    def test_lookup_without_index_is_stale(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = papers.lookup(self.root, ["10.1234/x"])
        self.assertTrue(out["stale"])
        self.assertTrue(out["results"][0]["found"])

    def reuse_source(self, **extra):
        self.put("A", "a", record(doi="10.1234/x", paper_id="10.1234/x", read_on="2026-05-05", source_file="pdfs/a.pdf",
                                  results=[{"id": "r1", "quantity": "q", "value": 1, "unit": "u", "pdf_page": 3}], **extra))
        (self.root / "B").mkdir(exist_ok=True)
        return self.root / "B"

    def test_reuse_marks_copy(self):
        into = self.reuse_source()
        path = papers.reuse(self.root, "A/a", into, today="2026-12-02")
        self.assertEqual(path, into / "evidence" / "a.json")
        src = json.loads((self.root / "A" / "evidence" / "a.json").read_text(encoding="utf-8"))
        copy = json.loads(path.read_text(encoding="utf-8"))
        origin = copy["reused_from"]
        self.assertEqual(set(origin), {"topic", "stem", "read_on", "copied_on", "source_sha256", "label", "via"})
        self.assertEqual((origin["topic"], origin["stem"], origin["read_on"], origin["copied_on"], origin["via"]),
                         ("A", "a", "2026-05-05", "2026-12-02", []))
        import hashlib
        self.assertEqual(origin["source_sha256"],
                         hashlib.sha256((self.root / "A" / "evidence" / "a.json").read_bytes()).hexdigest())
        self.assertTrue(all(c["inherited"] for c in copy["criteria"]))
        self.assertTrue(all(e["copied"] for c in copy["criteria"] for e in c["evidence"]))
        self.assertEqual(copy["results"], src["results"])
        self.assertNotIn("inherited", src["criteria"][0])
        from scholarly_access_agent import evidence
        report = evidence.lint_folder(into)
        self.assertEqual([f for f in report["findings"] if f["level"] == "error"], [])

    def test_reuse_rewrites_source_file(self):
        into = self.reuse_source()
        copy = json.loads(papers.reuse(self.root, "A/a", into).read_text(encoding="utf-8"))
        self.assertEqual(copy["source_file"], "../A/pdfs/a.pdf")

    def test_reuse_with_new_stem(self):
        into = self.reuse_source()
        self.assertEqual(papers.reuse(self.root, "A/a", into, stem="renamed").name, "renamed.json")

    def test_reuse_follows_to_root(self):
        into_b = self.reuse_source()
        papers.reuse(self.root, "A/a", into_b, today="2026-12-01")
        (self.root / "C").mkdir()
        path = papers.reuse(self.root, "B/a", self.root / "C", today="2026-12-02")
        copy = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((copy["reused_from"]["topic"], copy["reused_from"]["stem"]), ("A", "a"))
        self.assertEqual(copy["reused_from"]["via"], ["B/a"])
        self.assertEqual(copy["reused_from"]["copied_on"], "2026-12-02")
        self.assertEqual(copy["source_file"], "../A/pdfs/a.pdf")
        from scholarly_access_agent import evidence
        self.assertEqual([f for f in evidence.lint_folder(self.root / "C")["findings"] if f["level"] == "error"], [])

    def test_reuse_refuses_existing_target(self):
        into = self.reuse_source()
        existing = self.put("B", "a", {"keep": "me"})
        with self.assertRaisesRegex(papers.ReuseError, "already exists"):
            papers.reuse(self.root, "A/a", into)
        self.assertEqual(json.loads(existing.read_text(encoding="utf-8")), {"keep": "me"})

    def test_reuse_refuses_source_with_lint_errors(self):
        self.put("A", "bad", "{not json")
        (self.root / "B").mkdir()
        with self.assertRaises(papers.ReuseError):
            papers.reuse(self.root, "A/bad", self.root / "B")
        self.put("A", "inv", record(version_read="bogus"))
        with self.assertRaisesRegex(papers.ReuseError, "lint"):
            papers.reuse(self.root, "A/inv", self.root / "B")
        self.assertFalse((self.root / "B" / "evidence").exists())

    def test_reuse_refuses_missing_source_and_bad_name(self):
        (self.root / "B").mkdir()
        with self.assertRaisesRegex(papers.ReuseError, "not found"):
            papers.reuse(self.root, "A/none", self.root / "B")
        with self.assertRaisesRegex(papers.ReuseError, "<Topic>/<stem>"):
            papers.reuse(self.root, "nostem", self.root / "B")

    def test_reuse_refuses_into_outside_root(self):
        self.reuse_source()
        other = self.root / "B" / "nested"
        other.mkdir()
        with self.assertRaisesRegex(papers.ReuseError, "directly under"):
            papers.reuse(self.root, "A/a", other)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(papers.ReuseError, "directly under"):
            papers.reuse(self.root, "A/a", Path(tmp))

    def test_reuse_via_is_root_outward_over_two_hops(self):
        into_b = self.reuse_source()
        data = json.loads((self.root / "A" / "evidence" / "a.json").read_text(encoding="utf-8"))
        # legacy chain A <- X <- B: B's reused_from names the root and lists X as a hop
        papers.reuse(self.root, "A/a", into_b, today="2026-12-01")
        path = into_b / "evidence" / "a.json"
        rec = json.loads(path.read_text(encoding="utf-8"))
        rec["reused_from"]["via"] = ["X/a"]
        path.write_text(json.dumps(rec), encoding="utf-8")
        (self.root / "C").mkdir()
        out = json.loads(papers.reuse(self.root, "B/a", self.root / "C").read_text(encoding="utf-8"))
        self.assertEqual(out["reused_from"]["via"], ["X/a", "B/a"])
        self.assertEqual(out["reused_from"]["topic"], "A")

    def test_lookup_reports_every_matching_work(self):
        self.put("D", "d", record(doi="10.1234/x", paper_id="arXiv:2401.00001"))
        self.put("F", "f", record(doi="10.1234/x", openalex="W77"))
        self.put("E", "e", record(paper_id="arXiv:2401.00002", openalex="W77"))
        self.built()
        row = papers.lookup(self.root, ["W77", "10.1234/x"])["results"][0]
        self.assertTrue(row["found"])
        self.assertTrue(row["ambiguous"])
        stems = sorted(r["stem"] for w in [row["work"], *row["also"]] for r in w["records"])
        self.assertEqual(stems, ["d", "e", "f"])
        single = papers.lookup(self.root, ["10.1234/x"])["results"][0]
        self.assertEqual(single["also"], [])
        self.assertNotIn("ambiguous", single)

    def test_cli_lookup_missing_file_exits_2(self):
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stderr
        err = io.StringIO()
        with redirect_stderr(err):
            code = cli_main(["papers", "lookup", "--file", str(self.root / "nope.txt"), "--root", str(self.root)])
        self.assertEqual(code, 2)
        self.assertIn("cannot read --file", err.getvalue())

    def test_cli_lookup_and_reuse(self):
        into = self.reuse_source()
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stdout, redirect_stderr
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["papers", "lookup", "10.1234/x", "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(buf.getvalue())["results"][0]["found"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["papers", "reuse", "A/a", "--into", str(into), "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertTrue((into / "evidence" / "a.json").is_file())
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = cli_main(["papers", "reuse", "A/a", "--into", str(into), "--root", str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn("already exists", err.getvalue())


if __name__ == "__main__":
    unittest.main()
