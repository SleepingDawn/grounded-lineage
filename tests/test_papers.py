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

    def test_unreadable_record_is_not_a_work_but_is_listed_and_warned(self):
        self.put("A", "bad", "{not json")
        self.put("A", "legacy", [record(doi="10.1234/legacy")])
        self.put("A", "ok", record(doi="10.1234/x"))
        index = papers.build_index(self.root)
        rows = [r for w in index["works"] for r in w["records"]]
        self.assertEqual([r["stem"] for r in rows], ["ok"])
        self.assertEqual(sorted(u["stem"] for u in index["unreadable"]), ["bad", "legacy"])
        legacy = next(u for u in index["unreadable"] if u["stem"] == "legacy")
        self.assertEqual(set(legacy), {"topic", "stem", "path", "error"})
        self.assertEqual(legacy["path"], "A/evidence/legacy.json")
        self.assertIn("not a JSON object", legacy["error"])
        warns = [w for w in index["warnings"] if w["code"] == "unreadable_records"]
        self.assertEqual(len(warns), 1)  # one per topic
        self.assertIn("A/evidence/legacy.json", warns[0]["message"])
        self.assertIn("A/evidence/bad.json", warns[0]["message"])
        self.assertIn("not searchable", warns[0]["message"])

    def test_unreadable_record_markdown_and_cli_count(self):
        self.put("A", "legacy", [record(doi="10.1234/legacy")])
        self.put("A", "ok", record(doi="10.1234/x"))
        self.put("B", "only_bad", "{nope")
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["papers", "index", "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("1 works, 1 records, 2 unreadable", buf.getvalue())
        self.assertIn("warning [unreadable_records]", buf.getvalue())
        topic = (self.root / "_papers" / "topics" / "A.md").read_text(encoding="utf-8")
        self.assertIn("Unreadable evidence files", topic)
        self.assertIn("A/evidence/legacy.json", topic)
        self.assertTrue((self.root / "_papers" / "topics" / "B.md").is_file())
        self.assertIn("unreadable", (self.root / "_papers" / "README.md").read_text(encoding="utf-8"))

    def test_lookup_of_unreadable_papers_id_is_not_found(self):
        self.put("A", "legacy", [record(doi="10.1234/legacy")])
        self.put("A", "ok", record(doi="10.1234/x"))
        out = papers.lookup(self.root, ["10.1234/legacy", "10.1234/x"], rebuild=True)
        self.assertEqual([r["found"] for r in out["results"]], [False, True])

    def test_id_less_records_do_not_trigger_same_title_warning(self):
        self.put("A", "p", record(title="Same Title"))
        self.put("B", "p", record(title="Same Title"))
        index = papers.build_index(self.root)
        self.assertFalse(any(w["code"] == "same_title_different_ids" for w in index["warnings"]))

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

    # ------------------------------------------------ in-place writes (changed 2026-12-02 after Dropbox rename locks)

    def files(self, folder=None):
        """relative path -> (bytes, st_mtime_ns) for every file under _papers/."""
        folder = folder or self.root / "_papers"
        return {p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in sorted(folder.rglob("*")) if p.is_file()}

    def tmp_files(self):
        return [p.relative_to(self.root).as_posix() for p in self.root.rglob("*.tmp-*")]

    def spy_replace(self):
        """Patch os.replace to record each target, in order, and still replace."""
        orig, order = os.replace, []

        def spy(src, dst, *a, **k):
            order.append(Path(dst).relative_to(self.root / "_papers").as_posix())
            return orig(src, dst, *a, **k)

        return mock.patch.object(papers.os, "replace", spy), order

    def flaky_replace(self, error, fails, name="index.json"):
        """os.replace that raises `error` when the target is named `name` (every time if fails is None)."""
        orig, calls = os.replace, []

        def fake(src, dst, *a, **k):
            if Path(dst).name == name:
                calls.append(Path(dst))
                if fails is None or len(calls) <= fails:
                    raise error
            return orig(src, dst, *a, **k)

        return mock.patch.object(papers.os, "replace", fake), calls

    def build(self, stats=None):
        return papers.write_index(self.root, papers.build_index(self.root), stats=stats)

    def test_second_build_without_changes_writes_nothing(self):
        for path in (self.put("A", "x", record(doi="10.1234/x")), self.put("B", "y", record(doi="10.1234/y"))):
            self.age(path)  # records older than the first build, as on a real root
        first = {}
        self.build(first)
        self.assertEqual((first["written"], first["unchanged"]), (6, 0))  # README, 2 topics, 2 works, index.json
        before = self.files()
        patch, order = self.spy_replace()
        stats = {}
        with patch:
            self.build(stats)  # a fresh build_index: new built_epoch, same content
        self.assertEqual(order, [])
        self.assertEqual((stats["written"], stats["unchanged"], stats["removed"]), (0, len(before), 0))
        self.assertEqual(self.files(), before)

    def test_changed_record_rewrites_only_affected_files_index_json_last(self):
        for path in (self.put("A", "x", record(doi="10.1234/x", title="Old title")),
                     self.put("A", "y", record(doi="10.1234/y")), self.put("B", "z", record(doi="10.1234/z"))):
            self.age(path)
        self.build()
        before = self.files()
        self.put("A", "x", record(doi="10.1234/x", title="New title"))
        patch, order = self.spy_replace()
        stats = {}
        with patch:
            self.build(stats)
        self.assertEqual(sorted(order), ["index.json", "topics/A.md", "works/10.1234-x.md"])
        self.assertEqual(order[-1], "index.json")  # the commit point readers rely on comes after all Markdown
        self.assertEqual(stats["written"], 3)
        after = self.files()
        for name in ("README.md", "topics/B.md", "works/10.1234-y.md", "works/10.1234-z.md"):
            self.assertEqual(after[name], before[name], name)
        self.assertIn("New title", after["works/10.1234-x.md"][0].decode("utf-8"))

    def test_untouched_record_newer_than_index_rewrites_index_json(self):
        path = self.put("A", "x", record(doi="10.1234/x"))
        self.age(path, hours=2)
        out = self.build()
        index = json.loads((out / "index.json").read_text(encoding="utf-8"))
        index["built_epoch"] = time.time() - 3 * 3600  # an index built before the record's last edit
        (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
        self.assertTrue(papers.lookup(self.root, ["10.1234/x"])["stale"])
        patch, order = self.spy_replace()
        with patch:
            self.build()
        self.assertEqual(order, ["index.json"])  # a fresh built_epoch, so lookup stops reporting stale
        self.assertFalse(papers.lookup(self.root, ["10.1234/x"])["stale"])

    def test_stale_pages_removed_other_files_kept(self):
        self.put("A", "x", record(doi="10.1234/x"))
        gone = self.put("A", "y", record(doi="10.1234/y"))
        self.put("B", "z", record(doi="10.1234/z"))
        out = self.build()
        (out / "mine.txt").write_text("keep", encoding="utf-8")
        (out / "works" / "notes.txt").write_text("keep", encoding="utf-8")
        gone.unlink()
        for f in (self.root / "B" / "evidence").iterdir():
            f.unlink()
        (self.root / "B" / "evidence").rmdir()
        stats = {}
        self.build(stats)
        self.assertFalse((out / "works" / "10.1234-y.md").exists())
        self.assertFalse((out / "works" / "10.1234-z.md").exists())
        self.assertFalse((out / "topics" / "B.md").exists())
        self.assertTrue((out / "works" / "10.1234-x.md").is_file())
        self.assertEqual(stats["removed"], 3)
        self.assertEqual((out / "mine.txt").read_text(encoding="utf-8"), "keep")
        self.assertEqual((out / "works" / "notes.txt").read_text(encoding="utf-8"), "keep")

    def test_locked_stale_page_is_a_warning_not_a_failure(self):
        self.put("A", "x", record(doi="10.1234/x"))
        gone = self.put("A", "y", record(doi="10.1234/y"))
        out = self.build()
        gone.unlink()
        real = Path.unlink

        def unlink(path, *a, **k):
            if path.name == "10.1234-y.md":
                raise PermissionError(13, "Access denied")
            return real(path, *a, **k)

        stats = {}
        with mock.patch.object(Path, "unlink", unlink):
            self.build(stats)
        self.assertTrue((out / "works" / "10.1234-y.md").exists())
        self.assertEqual(len(stats["warnings"]), 1)
        self.assertIn("10.1234-y.md", stats["warnings"][0])
        self.assertEqual(len(json.loads((out / "index.json").read_text(encoding="utf-8"))["works"]), 1)

    def test_ratings_ledger_is_never_opened_by_write_index(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        papers.record_ratings(self.root, [{"item_id": "i1", "rating": 4}], "2026-12-02")
        ledger = out / papers.RATINGS_FILE
        old = time.time() - 7200
        os.utime(ledger, (old, old))
        before = (ledger.read_bytes(), ledger.stat().st_mtime_ns)
        self.put("A", "y", record(doi="10.1234/y"))  # so this build really writes files

        def guard(real):
            def call(*a, **k):
                for arg in a[:2]:
                    if isinstance(arg, (str, os.PathLike)) and os.fspath(arg).endswith(papers.RATINGS_FILE):
                        raise AssertionError(f"write_index touched the ledger: {real.__name__}{a}")
                return real(*a, **k)
            return call

        import builtins
        import io
        import shutil
        patches = [mock.patch.object(builtins, "open", guard(builtins.open)),
                   mock.patch.object(io, "open", guard(io.open))]
        patches += [mock.patch.object(os, n, guard(getattr(os, n)))
                    for n in ("replace", "rename", "link", "unlink", "remove", "utime")]
        patches += [mock.patch.object(shutil, n, guard(getattr(shutil, n))) for n in ("copy2", "copyfile", "move")]
        stats = {}
        for p in patches:
            p.start()
        try:
            self.build(stats)
        finally:
            for p in reversed(patches):
                p.stop()
        self.assertGreater(stats["written"], 0)
        self.assertEqual((ledger.read_bytes(), ledger.stat().st_mtime_ns), before)

    def test_ratings_ledger_survives_many_rebuilds_byte_identical(self):
        self.put("A", "x", record(doi="10.1234/x"))
        self.build()
        papers.record_ratings(self.root, [{"item_id": "i1", "rating": 4}], "2026-12-02")
        ledger = self.root / "_papers" / papers.RATINGS_FILE
        before = ledger.read_bytes()
        for n in range(3):
            self.put("A", f"r{n}", record(doi=f"10.1234/r{n}"))
            self.build()
        self.assertEqual(ledger.read_bytes(), before)

    def test_replace_retries_on_permission_error(self):
        self.put("A", "x", record(doi="10.1234/x"))
        patch, calls = self.flaky_replace(PermissionError(13, "Access denied"), fails=2)
        with patch, mock.patch.object(papers.time, "sleep") as sleep:
            out = self.build()
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(len(json.loads((out / "index.json").read_text(encoding="utf-8"))["works"]), 1)
        self.assertEqual(self.tmp_files(), [])

    def test_persistent_lock_raises_keeps_previous_index_json_and_leaves_no_tmp(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        before = (out / "index.json").read_bytes()
        self.put("A", "y", record(doi="10.1234/y"))
        patch, calls = self.flaky_replace(PermissionError(13, "Access denied"), fails=None)
        with patch, mock.patch.object(papers.time, "sleep") as sleep:
            with self.assertRaises(papers.IndexLockError) as caught:
                self.build()
        self.assertIsInstance(caught.exception, PermissionError)
        self.assertEqual(Path(caught.exception.filename), out / "index.json")
        self.assertEqual(len(calls), papers.REPLACE_ATTEMPTS)
        self.assertEqual(sleep.call_count, papers.REPLACE_ATTEMPTS - 1)
        self.assertEqual((out / "index.json").read_bytes(), before)
        self.assertEqual(self.tmp_files(), [])

    def test_planned_replace_wait_is_about_thirty_seconds(self):
        planned = papers.replace_wait_budget()
        self.assertTrue(25 <= planned <= 35, planned)
        self.put("A", "x", record(doi="10.1234/x"))
        patch, _ = self.flaky_replace(PermissionError(13, "Access denied"), fails=None)
        with patch, mock.patch.object(papers.time, "sleep") as sleep:
            with self.assertRaises(PermissionError):
                self.build()
        slept = [c.args[0] for c in sleep.call_args_list]
        self.assertEqual(slept[0], 0.1)  # exponential start unchanged
        self.assertAlmostEqual(sum(slept), planned)  # what the loop really sleeps is what is announced

    def test_non_lock_error_is_not_retried_and_keeps_previous_index_json(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        before = (out / "index.json").read_bytes()
        self.put("A", "y", record(doi="10.1234/y"))
        patch, calls = self.flaky_replace(FileNotFoundError(2, "gone"), fails=None, name="10.1234-y.md")
        with patch, mock.patch.object(papers.time, "sleep") as sleep:
            with self.assertRaises(FileNotFoundError):
                self.build()
        self.assertEqual(len(calls), 1)
        sleep.assert_not_called()
        self.assertEqual((out / "index.json").read_bytes(), before)  # Markdown failed, so no new commit point
        self.assertEqual(self.tmp_files(), [])
        self.build()  # a later good write completes it
        self.assertEqual(len(json.loads((out / "index.json").read_text(encoding="utf-8"))["works"]), 2)

    def test_render_failure_writes_nothing(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        before = self.files()
        self.put("A", "y", record(doi="10.1234/y"))
        with mock.patch.object(papers, "_topic_md", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.build()
        self.assertEqual(self.files(out), before)

    def test_cli_index_reports_files_written_and_unchanged(self):
        self.age(self.put("A", "x", record(doi="10.1234/x")))
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stdout
        lines = []
        for _ in range(2):
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["papers", "index", "--root", str(self.root)]), 0)
            lines.append(buf.getvalue().splitlines()[0])
        self.assertIn("1 works, 1 records -> ", lines[0])
        self.assertIn("(4 files written, 0 unchanged)", lines[0])
        self.assertIn("(0 files written, 4 unchanged)", lines[1])

    def test_cli_index_lock_message_names_the_file(self):
        self.put("A", "x", record(doi="10.1234/x"))
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stderr, redirect_stdout
        patch, _ = self.flaky_replace(PermissionError(13, "Access denied"), fails=None)
        out, err = io.StringIO(), io.StringIO()
        with patch, mock.patch.object(papers.time, "sleep"), redirect_stdout(out), redirect_stderr(err):
            code = cli_main(["papers", "index", "--root", str(self.root)])
        self.assertEqual(code, 1)
        text = err.getvalue()
        self.assertIn(f"could not write {self.root / '_papers' / 'index.json'}", text)
        self.assertIn(f"about {papers.replace_wait_budget():.0f} s", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(len(text.strip().splitlines()), 1)
        self.assertEqual(out.getvalue(), "")

    # ------------------------------------------------ one-time migration from the folder-swap design

    def leftover(self, name, ledger=None, index=None, hours=None):
        folder = self.root / name
        folder.mkdir()
        if ledger is not None:
            (folder / papers.RATINGS_FILE).write_text(ledger, encoding="utf-8")
        if index is not None:
            (folder / "index.json").write_text(index, encoding="utf-8")
        if hours:
            for path in folder.iterdir():
                self.age(path, hours)
            self.age(folder, hours)
        return folder

    def test_legacy_old_dir_is_restored_when_papers_is_missing(self):
        self.put("A", "x", record(doi="10.1234/x"))
        self.leftover("_papers.old-1-2", ledger='{"i1": 1}', index='{"orphan": true}', hours=2)
        out = self.build()
        self.assertEqual((out / papers.RATINGS_FILE).read_text(encoding="utf-8"), '{"i1": 1}')
        self.assertIn("works", json.loads((out / "index.json").read_text(encoding="utf-8")))
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith("_papers")], ["_papers"])

    def test_legacy_ledger_is_copied_in_newest_first(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        self.leftover("_papers.old-1-2", ledger='{"from": "old"}', hours=3)
        tmp = self.leftover("_papers.tmp-9", ledger='{"from": "tmp"}', hours=2)
        self.build()
        self.assertEqual((out / papers.RATINGS_FILE).read_text(encoding="utf-8"), '{"from": "tmp"}')
        self.assertFalse((self.root / "_papers.old-1-2").exists())
        self.assertFalse(tmp.exists())  # both older than an hour, and the ledger is now safe in _papers
        self.assertEqual(self.tmp_files(), [])

    def test_legacy_ledger_never_overwrites_an_existing_ledger(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        (out / papers.RATINGS_FILE).write_text('{"mine": 1}', encoding="utf-8")
        self.leftover("_papers.old-1-2", ledger='{"from": "old"}')  # fresh: newer than ours
        self.build()
        self.assertEqual((out / papers.RATINGS_FILE).read_text(encoding="utf-8"), '{"mine": 1}')

    def test_fresh_old_dir_is_not_restored_or_deleted_but_its_ledger_is_copied(self):
        self.put("A", "x", record(doi="10.1234/x"))
        fresh = self.leftover("_papers.old-1-2", ledger='{"i1": 1}', index='{"fresh": true}')
        out = self.build()
        self.assertTrue(fresh.exists())  # may belong to a concurrent run of the old version
        self.assertEqual((fresh / "index.json").read_text(encoding="utf-8"), '{"fresh": true}')
        self.assertIn("works", json.loads((out / "index.json").read_text(encoding="utf-8")))
        self.assertEqual((out / papers.RATINGS_FILE).read_text(encoding="utf-8"), '{"i1": 1}')

    def test_only_leftover_dirs_older_than_an_hour_are_removed(self):
        self.put("A", "x", record(doi="10.1234/x"))
        self.build()
        fresh = [self.leftover("_papers.tmp-111"), self.leftover("_papers.old-3-4")]
        stale = [self.leftover("_papers.tmp-222", hours=2), self.leftover("_papers.old-5-6", hours=2)]
        self.build()
        self.assertTrue(all(p.exists() for p in fresh))
        self.assertFalse(any(p.exists() for p in stale))

    def test_stale_dir_holding_the_only_ledger_is_kept_when_the_copy_fails(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        stuck = self.leftover("_papers.old-1-2", ledger='{"i1": 1}', hours=2)
        real = Path.read_bytes

        def read_bytes(path):
            if path.parent == stuck:
                raise PermissionError(13, "Access denied")
            return real(path)

        with mock.patch.object(Path, "read_bytes", read_bytes):
            self.build()  # never fatal
        self.assertFalse((out / papers.RATINGS_FILE).exists())
        self.assertTrue((stuck / papers.RATINGS_FILE).is_file())  # not deleted with the leftovers
        self.build()  # next run copies it in and then removes the leftover
        self.assertEqual((out / papers.RATINGS_FILE).read_text(encoding="utf-8"), '{"i1": 1}')
        self.assertFalse(stuck.exists())

    def test_stray_tmp_files_older_than_an_hour_are_removed(self):
        self.put("A", "x", record(doi="10.1234/x"))
        out = self.build()
        old = [out / "index.json.tmp-1-1", out / "works" / "w.md.tmp-1-2", out / "topics" / "A.md.tmp-1-3"]
        young = out / "topics" / "B.md.tmp-1-4"
        for path in [*old, young]:
            path.write_text("x", encoding="utf-8")
        for path in old:
            self.age(path)
        self.build()
        self.assertFalse(any(p.exists() for p in old))
        self.assertTrue(young.exists())

    def test_leftover_vanishing_during_cleanup_does_not_raise(self):
        ghost = self.root / "_papers.old-9-9"
        ghost.mkdir()
        real_stat = Path.stat

        def vanish(self, *a, **k):
            if self.name == ghost.name:
                raise FileNotFoundError(self.name)
            return real_stat(self, *a, **k)

        with mock.patch.object(Path, "stat", vanish):
            papers._migrate_legacy(self.root)

    def test_vanished_record_is_skipped_with_warning(self):
        self.put("A", "x", record(doi="10.1234/x"))
        gone = self.put("A", "y", record(doi="10.1234/y"))
        real_stat = Path.stat

        def stat(self, *a, **k):
            if self.name == gone.name:
                raise FileNotFoundError(self.name)
            return real_stat(self, *a, **k)

        with mock.patch.object(Path, "stat", stat):
            index = papers.build_index(self.root)
        self.assertEqual([r["stem"] for w in index["works"] for r in w["records"]], ["x"])
        self.assertTrue(any(w["code"] == "record_vanished" and "y.json" in w["message"] for w in index["warnings"]))

    def test_built_epoch_is_taken_before_the_scan(self):
        self.put("A", "x", record(doi="10.1234/x"))
        order = []
        real_scan, real_time = papers.scan, time.time

        def scan(*a, **k):
            order.append("scan")
            return real_scan(*a, **k)

        def clock():
            order.append("time")
            return real_time()

        with mock.patch.object(papers, "scan", scan), mock.patch.object(papers.time, "time", clock):
            papers.build_index(self.root)
        self.assertLess(order.index("time"), order.index("scan"))

    def test_cli_help_lists_every_papers_subcommand(self):
        from scholarly_access_agent.cli import build_parser
        group = next(a for a in build_parser()._actions if getattr(a, "choices", None) and "papers" in a.choices)
        help_text = next(c.help for c in group._choices_actions if c.dest == "papers")
        for name in ("index", "lookup", "reuse", "ratings-plan", "ratings-record"):
            self.assertIn(name, help_text)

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

    def test_cli_lookup_lock_message_only_for_the_index_write(self):
        self.put("A", "d", record(doi="10.1234/x"))
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stderr, redirect_stdout
        err = io.StringIO()
        with mock.patch.object(papers, "write_index", side_effect=PermissionError(13, "Access denied")):
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = cli_main(["papers", "lookup", "10.1234/x", "--rebuild", "--root", str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn("could not write the _papers index (Windows file lock", err.getvalue())
        locked = papers.IndexLockError(13, "Access denied", str(self.root / "_papers" / "topics" / "A.md"))
        err = io.StringIO()
        with mock.patch.object(papers, "write_index", side_effect=locked):
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = cli_main(["papers", "lookup", "10.1234/x", "--rebuild", "--root", str(self.root)])
        self.assertEqual(code, 1)
        self.assertIn(f"could not write {self.root / '_papers' / 'topics' / 'A.md'}", err.getvalue())
        with mock.patch.object(papers, "build_index", side_effect=PermissionError(13, "unrelated")):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with self.assertRaises(PermissionError):
                    cli_main(["papers", "lookup", "10.1234/x", "--rebuild", "--root", str(self.root)])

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


class PapersRatingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, topic, stem, data):
        folder = self.root / topic / "evidence"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stem}.json").write_text(json.dumps(data), encoding="utf-8")

    def report(self, topic, text):
        (self.root / topic).mkdir(parents=True, exist_ok=True)
        (self.root / topic / "README.md").write_text(text, encoding="utf-8")

    def lineage(self, topic, data):
        (self.root / topic).mkdir(parents=True, exist_ok=True)
        (self.root / topic / "lineage.json").write_text(json.dumps(data), encoding="utf-8")

    def rate(self, topic, stem):
        index = papers.build_index(self.root)
        row = next(r for w in index["works"] for rec in w["records"] for r in [rec, *rec["reused"]]
                   if r["topic"] == topic and r["stem"] == stem)
        return papers.usage_rating(row, self.root / topic)

    def test_usage_rating_levels(self):
        self.put("T", "five", record(doi="10.1234/five"))
        self.put("T", "five_b", record(doi="10.1234/fiveb"))
        self.put("T", "four", record(doi="10.1234/four"))
        self.put("T", "three", record(doi="10.1234/three", access="excerpts"))
        self.put("T", "two", record(doi="10.1234/two", access="abstract_only"))
        self.put("T", "one", record(doi="10.1234/one"))
        self.report("T", "Text [@four, p.3] and [@three; @two#r1]\n```\n[@one]\n```\n")
        self.lineage("T", {"nodes": [{"key": True, "evidence": "five", "ref": 1},
                                     {"key": False, "evidence": "five_b", "ref": 2}],
                           "verdict": [{"points": ["Main finding [2]."]}], "trends": []})
        for stem, number, word in [("five", 5, "key"), ("five_b", 5, "verdict"), ("four", 4, "본문 확인"),
                                   ("three", 3, "발췌 확인"), ("two", 2, "초록만 확인"), ("one", 1, "not cited")]:
            rating, basis = self.rate("T", stem)
            self.assertEqual(rating, number, stem)
            self.assertIn(word, basis, stem)

    def test_cited_in_any_combined_part_counts(self):
        self.put("T", "a", record(doi="10.1234/a"))
        self.put("T", "n", record(doi="10.1234/n", access="excerpts"))
        self.put("T", "c", record(doi="10.1234/c", access="abstract_only"))
        self.report("T", "No citations here.\n")
        (self.root / "T" / "ideas").mkdir()
        (self.root / "T" / "ideas" / "README.md").write_text("Idea [@a, p.3]\n", encoding="utf-8")
        (self.root / "T" / "ideas" / "novelty-x.md").write_text("Novel [@n]\n", encoding="utf-8")
        (self.root / "T" / "ideas" / "calc-y.md").write_text("Plan [@c]\n", encoding="utf-8")
        for stem, number in (("a", 4), ("n", 3), ("c", 2)):
            self.assertEqual(self.rate("T", stem)[0], number, stem)

    def test_cited_record_with_lint_errors_says_so(self):
        data = record(doi="10.1234/a")
        data.pop("access")  # no readable depth: label 미확인 and lint errors
        self.put("T", "a", data)
        self.report("T", "Cited [@a]\n")
        rating, basis = self.rate("T", "a")
        self.assertEqual(rating, 1)
        self.assertRegex(basis, r"cited \[@a\] but record has \d+ lint error")

    def test_missing_report_and_lineage_mean_not_cited(self):
        self.put("T", "a", record(doi="10.1234/a"))
        self.assertEqual(self.rate("T", "a")[0], 1)

    def test_trends_point_with_ref_gives_five(self):
        self.put("T", "a", record(doi="10.1234/a"))
        self.lineage("T", {"nodes": [{"key": False, "evidence": "a", "ref": 7}], "verdict": [],
                           "trends": [{"points": ["rising [3, 7]"]}]})
        self.assertEqual(self.rate("T", "a")[0], 5)

    def test_work_rating_is_max_over_topics(self):
        self.put("A", "a", record(doi="10.1234/x", access="abstract_only"))
        self.put("B", "b", record(doi="10.1234/x"))
        self.report("A", "cited [@a]")
        self.report("B", "cited [@b]")
        work = papers.build_index(self.root)["works"][0]
        self.assertEqual(work["usage_rating"], 4)
        self.assertTrue(any("B/b" in line for line in work["usage_basis"]))

    def test_reused_copy_counts_under_its_own_topic(self):
        self.put("A", "s", record(doi="10.1234/x"))
        self.put("B", "s", record(doi="10.1234/x", reused_from={"topic": "A", "stem": "s", "label": "본문 확인"}))
        self.report("B", "cited [@s]")
        work = papers.build_index(self.root)["works"][0]
        self.assertEqual(work["usage_rating"], 4)
        self.assertTrue(any("B/s" in line for line in work["usage_basis"]))

    def make_index(self, rating, *dois):
        return {"works": [{"key": f"doi:{dois[0]}", "ids": {"doi": list(dois), "arxiv": [], "openalex": []},
                           "usage_rating": rating}]}

    def test_plan_never_overwrites_user_rating(self):
        idx = self.make_index(3, "10.1234/x")
        cur = lambda rating: {"10.1234/x": {"item_id": "i1", "rating": rating}}  # noqa: E731
        ledger = {"i1": {"rating": 4, "date": "2026-01-01"}}
        plan = papers.plan_ratings(idx, cur(2), ledger)
        self.assertEqual([x["item_id"] for x in plan["kept_user"]], ["i1"])
        self.assertFalse(plan["set"])
        plan = papers.plan_ratings(idx, cur(None), ledger)
        self.assertEqual(plan["set"], [{"item_id": "i1", "doi": "10.1234/x", "rating": 3}])
        plan = papers.plan_ratings(idx, cur(4), ledger)  # equals ledger, target differs
        self.assertEqual(plan["set"], [{"item_id": "i1", "doi": "10.1234/x", "rating": 3}])
        plan = papers.plan_ratings(idx, cur(3), {})  # equals target, no ledger
        self.assertEqual([x["item_id"] for x in plan["unchanged"]], ["i1"])
        plan = papers.plan_ratings(idx, cur(3), {"i1": {"rating": 3, "date": "d"}})
        self.assertEqual([x["item_id"] for x in plan["unchanged"]], ["i1"])
        plan = papers.plan_ratings(idx, cur(5), {})  # user rating, no ledger entry
        self.assertEqual([x["item_id"] for x in plan["kept_user"]], ["i1"])

    def test_plan_matches_any_doi_case_insensitively_and_skips_unrated(self):
        idx = self.make_index(2, "10.1234/a", "10.1234/b")
        idx["works"].append({"key": "doi:10.1234/n", "ids": {"doi": ["10.1234/n"], "arxiv": [], "openalex": []},
                             "usage_rating": None})
        idx["works"].append({"key": "doi:10.1234/m", "ids": {"doi": ["10.1234/m"], "arxiv": [], "openalex": []},
                             "usage_rating": 1})
        plan = papers.plan_ratings(idx, {"10.1234/B": {"item_id": "i9", "rating": None},
                                         "10.1234/n": {"item_id": "i8", "rating": None}}, {})
        self.assertEqual([x["item_id"] for x in plan["set"]], ["i9"])
        self.assertEqual([x["key"] for x in plan["not_in_readcube"]], ["doi:10.1234/m"])
        self.assertEqual(sum(len(v) for v in plan.values()), 2)

    def test_ratings_ledger_survives_reindex(self):
        self.put("A", "x", record(doi="10.1234/x"))
        papers.write_index(self.root, papers.build_index(self.root))
        papers.record_ratings(self.root, [{"item_id": "i1", "rating": 4}], "2026-12-02")
        papers.record_ratings(self.root, [{"item_id": "i2", "rating": 1}], "2026-12-03")
        papers.write_index(self.root, papers.build_index(self.root))
        ledger = json.loads((self.root / "_papers" / "readcube_ratings.json").read_text(encoding="utf-8"))
        self.assertEqual(ledger, {"i1": {"rating": 4, "date": "2026-12-02"},
                                  "i2": {"rating": 1, "date": "2026-12-03"}})

    def test_cli_ratings_plan_and_record(self):
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stdout
        self.put("A", "x", record(doi="10.1234/x"))
        cur = self.root / "cur.json"
        cur.write_text(json.dumps({"10.1234/x": {"item_id": "i1", "rating": None}}), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["papers", "ratings-plan", "--current", str(cur), "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue())["set"][0]["rating"], 1)
        app = self.root / "app.json"
        app.write_text(json.dumps([{"item_id": "i1", "rating": 1}]), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            code = cli_main(["papers", "ratings-record", "--applied", str(app), "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("i1", (self.root / "_papers" / "readcube_ratings.json").read_text(encoding="utf-8"))

    def test_plan_one_decision_per_item_with_max_target(self):
        self.put("A", "a", record(doi="10.1234/x", paper_id="arXiv:2401.00001"))
        self.put("B", "b", record(doi="10.1234/y", paper_id="arXiv:2401.00001"))
        self.put("C", "c", record(doi="10.1234/x", paper_id="arXiv:2401.00002"))
        self.report("A", "[@a]")
        self.report("C", "[@c]")
        index = papers.build_index(self.root)
        self.assertEqual(len(index["works"]), 2)
        plan = papers.plan_ratings(index, {"10.1234/x": {"item_id": "i1", "rating": None}}, {})
        self.assertEqual(plan["set"], [{"item_id": "i1", "doi": "10.1234/x", "rating": 4}])
        index["works"][0]["usage_rating"], index["works"][1]["usage_rating"] = 2, 5
        plan = papers.plan_ratings(index, {"10.1234/x": {"item_id": "i1", "rating": None}}, {})
        self.assertEqual([r["rating"] for r in plan["set"]], [5])

    def test_plan_int_item_id_matches_ledger(self):
        idx = self.make_index(3, "10.1234/x")
        plan = papers.plan_ratings(idx, {"10.1234/x": {"item_id": 7, "rating": 2}}, {"7": {"rating": 2, "date": "d"}})
        self.assertEqual(plan["set"], [{"item_id": "7", "doi": "10.1234/x", "rating": 3}])

    def test_plan_matches_arxiv_doi_and_every_item(self):
        idx = self.make_index(4, "10.1234/x")
        idx["works"][0]["ids"]["arxiv"] = ["2401.00001"]
        plan = papers.plan_ratings(idx, {"10.48550/arXiv.2401.00001": {"item_id": "i1", "rating": None},
                                         "10.1234/x": {"item_id": "i2", "rating": None}}, {})
        self.assertEqual(sorted(r["item_id"] for r in plan["set"]), ["i1", "i2"])
        self.assertFalse(plan["not_in_readcube"])

    def test_record_skips_failed_and_validates(self):
        n = papers.record_ratings(self.root, [{"item_id": "a", "rating": 3}, {"item_id": "b", "rating": 3, "ok": False},
                                              {"item_id": "c", "rating": 3, "error": "x"}], "2026-12-02")
        self.assertEqual(n, 1)
        ledger = papers.load_ledger(self.root)
        self.assertEqual(list(ledger), ["a"])
        for bad in ([{"item_id": "d", "rating": 0}], [{"item_id": "d", "rating": 2.5}], [{"rating": 2}], "x"):
            with self.assertRaises(papers.RatingsError):
                papers.record_ratings(self.root, bad, "2026-12-02")
        self.assertEqual(list(papers.load_ledger(self.root)), ["a"])

    def test_null_error_counts_as_success(self):
        n = papers.record_ratings(self.root, [{"item_id": "a", "rating": 3, "error": None},
                                              {"item_id": "b", "rating": 3, "error": "boom"}], "2026-12-02")
        self.assertEqual(n, 1)
        self.assertEqual(list(papers.load_ledger(self.root)), ["a"])

    def test_corrupt_ledger_is_refused_not_replaced(self):
        folder = self.root / "_papers"
        folder.mkdir()
        (folder / "readcube_ratings.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(papers.RatingsError):
            papers.record_ratings(self.root, [{"item_id": "a", "rating": 3}], "2026-12-02")
        self.assertEqual((folder / "readcube_ratings.json").read_text(encoding="utf-8"), "{broken")
        self.assertEqual([p.name for p in folder.iterdir()], ["readcube_ratings.json"])

    def test_cli_rejects_bad_input_with_exit_2(self):
        from scholarly_access_agent.cli import main as cli_main
        import io
        from contextlib import redirect_stderr
        bad = self.root / "bad.json"
        for command, flag, content in [("ratings-record", "--applied", {"a": 1}),
                                       ("ratings-record", "--applied", [{"rating": 3}]),
                                       ("ratings-plan", "--current", [1]),
                                       ("ratings-plan", "--current", {"10.1234/x": {"rating": None}})]:
            bad.write_text(json.dumps(content), encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                code = cli_main(["papers", command, flag, str(bad), "--root", str(self.root)])
            self.assertEqual(code, 2, content)
            self.assertIn("refused", err.getvalue())
        folder = self.root / "_papers"
        folder.mkdir()
        (folder / "readcube_ratings.json").write_text("[", encoding="utf-8")
        bad.write_text("{}", encoding="utf-8")
        err = io.StringIO()
        with redirect_stderr(err):
            code = cli_main(["papers", "ratings-plan", "--current", str(bad), "--root", str(self.root)])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
