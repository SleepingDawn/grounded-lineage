"""Open-repository PDF routes (qucosa, DSpace 7) and bot pages served with HTTP 200."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scholarly_access_agent.providers.snu.login import PageSnapshot, detect_bot_challenge
from scholarly_access_agent.providers.snu.proxy import SnuProxyProvider
from scholarly_access_agent.resolve import dspace_bitstream
from scholarly_access_agent.runtime import pdf as pdf_mod
from scholarly_access_agent.runtime.pdf import derive_candidates_from_source

UUID = "e3e41293-182b-4a96-9155-8d7e77c9a016"
ITEM = f"https://repository.example.edu/items/{UUID}"
# Only the words the fetch report gave (title/heading text unknown): "Bot Detection", "Access Denied".
NCSU_LIKE_BLOCK = (b"<html><head><title>NC State University Libraries</title></head><body><h1>Bot Detection</h1>"
                   b"<p>Access Denied. Error code b3728715388cb593.</p></body></html>")


class QucosaDeriveTests(unittest.TestCase):
    def test_qucosa_record_page_maps_to_first_attachment(self):
        # Observed 2026-12-01: the record page builds its "Volltext (PDF)" link client-side.
        for url in ("https://tud.qucosa.de/id/qucosa%3A80499", "https://tud.qucosa.de/id/qucosa:80499/"):
            hrefs = [c.href for c in derive_candidates_from_source(url, url)]
            self.assertEqual(hrefs, ["https://tud.qucosa.de/api/qucosa%3A80499/attachment/ATT-0/"], url)

    def test_other_qucosa_paths_derive_nothing(self):
        url = "https://tud.qucosa.de/landing-page/https%3A%2F%2Fexample"
        self.assertEqual(derive_candidates_from_source(url, url), [])


class Dspace7ItemTests(unittest.TestCase):
    def test_items_uuid_page_is_resolved_through_rest(self):
        responses = {
            f"https://repository.example.edu/server/api/core/items/{UUID}":
                {"_links": {"bundles": {"href": f"https://repository.example.edu/server/api/core/items/{UUID}/bundles"}}},
            f"https://repository.example.edu/server/api/core/items/{UUID}/bundles": {"_embedded": {"bundles": [
                {"name": "ORIGINAL", "_links": {"bitstreams": {"href": "https://repository.example.edu/orig"}}}]}},
            "https://repository.example.edu/orig": {"_embedded": {"bitstreams": [
                {"name": "etd.pdf", "_links": {"content": {"href": "https://repository.example.edu/bs/1/content"}}}]}},
        }
        self.assertEqual(dspace_bitstream(ITEM, responses.get), "https://repository.example.edu/bs/1/content")

    def test_download_pdf_uses_the_bitstream_for_an_items_page(self):
        calls = []

        def fake_lookup(url, timeout_seconds):
            calls.append(url)
            return "https://repository.example.edu/bs/1/content", False

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pdf_mod, "_dspace7_pdf_url", side_effect=fake_lookup), \
                mock.patch.object(pdf_mod, "_download_pdf_direct",
                                  return_value=pdf_mod._failure(provider=SnuProxyProvider(), source_url=ITEM,
                                                                download_dir=Path(d), status="downloaded",
                                                                reason="ok", message="stub")) as direct, \
                mock.patch.object(SnuProxyProvider, "supports_url", return_value=True):
            pdf_mod.download_pdf(ITEM, download_dir=Path(d))
        self.assertEqual(calls, [ITEM])
        self.assertEqual(direct.call_args.args[1], "https://repository.example.edu/bs/1/content")

    def test_rest_answering_with_a_bot_page_is_reported_blocked(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pdf_mod, "_dspace7_pdf_url", return_value=(None, True)), \
                mock.patch.object(SnuProxyProvider, "supports_url", return_value=True):
            result = pdf_mod.download_pdf(ITEM, download_dir=Path(d)).to_dict()
        self.assertEqual((result["status"], result["reason"]), ("blocked", "bot_challenge"))

    def test_lookup_classifies_an_html_bot_page(self):
        fetched = pdf_mod._FetchResult(url=ITEM, headers={"content-type": "text/html"}, body=NCSU_LIKE_BLOCK)
        with mock.patch.object(pdf_mod, "_fetch", return_value=fetched):
            self.assertEqual(pdf_mod._dspace7_pdf_url(ITEM, timeout_seconds=5), (None, True))

    def test_non_dspace_paths_are_not_looked_up(self):
        self.assertEqual(pdf_mod._dspace7_pdf_url("https://example.org/items/not-a-uuid", timeout_seconds=5),
                         (None, False))


class BotPageWithStatus200Tests(unittest.TestCase):
    def test_bot_detection_title_is_a_challenge(self):
        snap = PageSnapshot(url=ITEM, title="Bot Detection", body_text="Access Denied")
        self.assertEqual(detect_bot_challenge(snap).reason, "bot_challenge")

    def test_access_denied_alone_is_not_a_challenge(self):
        self.assertFalse(detect_bot_challenge(PageSnapshot(url=ITEM, title="Access denied",
                                                           body_text="You do not have a subscription")).required)

    def test_direct_pdf_url_answering_with_bot_page_is_blocked_not_download_failed(self):
        fetched = pdf_mod._FetchResult(url=ITEM + "/content", headers={"content-type": "text/html"},
                                       body=NCSU_LIKE_BLOCK)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pdf_mod, "_try_load_playwright", return_value=None), \
                mock.patch.object(pdf_mod, "_fetch", return_value=fetched):
            result = pdf_mod._download_pdf_direct(ITEM, ITEM + "/content", SnuProxyProvider(), Path(d), 5).to_dict()
        self.assertEqual((result["status"], result["reason"]), ("blocked", "bot_challenge"))

    def test_direct_pdf_url_answering_with_ordinary_html_stays_download_failed(self):
        fetched = pdf_mod._FetchResult(url=ITEM + "/content", headers={"content-type": "text/html"},
                                       body=b"<html><title>Item page</title><body>Thesis record</body></html>")
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pdf_mod, "_try_load_playwright", return_value=None), \
                mock.patch.object(pdf_mod, "_fetch", return_value=fetched):
            result = pdf_mod._download_pdf_direct(ITEM, ITEM + "/content", SnuProxyProvider(), Path(d), 5).to_dict()
        self.assertEqual(result["reason"], "download_failed")


if __name__ == "__main__":
    unittest.main()
