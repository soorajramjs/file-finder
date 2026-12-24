"""Run with: python -m unittest discover tests   (uses made-up files in a temp folder)"""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from finder import config, index, reader, search, server

NOW = datetime(2026, 12, 23, 15, 0)


def office(path, parts):
    with zipfile.ZipFile(path, "w") as z:
        for n, t in parts.items():
            z.writestr(n, t)


class Sentences(unittest.TestCase):
    def test_kind_and_topic(self):
        p = search.parse("that deck on sachet pricing", NOW)
        self.assertEqual((p["kind"], p["topic"]), ("slides", "sachet pricing"))

    def test_dates(self):
        for q, a, b in [("report from last month", (2026, 11, 1), (2026, 12, 1)), ("sales in march", (2026, 3, 1), (2026, 4, 1)),
                        ("sales in march 2025", (2025, 3, 1), (2025, 4, 1)), ("bills yesterday", (2026, 12, 22), (2026, 12, 23)),
                        ("tax papers from 2024", (2024, 1, 1), (2025, 1, 1))]:
            s = search.parse(q, NOW)["span"]
            self.assertEqual([datetime.fromtimestamp(x) for x in s], [datetime(*a), datetime(*b)], q)

    def test_may_is_a_word_too(self):
        self.assertIsNone(search.parse("what may cause dandruff", NOW)["span"])
        self.assertEqual(search.parse("invoice from may", NOW)["when"], "May 2026")

    def test_versions(self):
        same = {search.version_of(n) for n in ("Trek plan Ver 11 (2).pptx", "trek_plan_v3.pptx", "Trek plan FINAL.pdf")}
        self.assertEqual(len(same), 1)
        self.assertNotEqual(search.version_of("1780983427091.pdf"), search.version_of("1757482211827.pdf"))

    def test_punctuation_is_harmless(self):
        for q in ['"', "a OR b NEAR(", "50% off *", "", "???", "name:x -y"]:
            search.parse(q, NOW)


class Crawl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        base = Path(cls.tmp.name)
        cls.d = base / "Downloads"
        cls.d.mkdir()
        cls.saved = config.DATA, config.DB, config.folders
        config.DATA, config.DB, config.folders = base / "data", base / "data" / "i.db", lambda: [cls.d]
        long = "Monsoon umbrella demand rises along the coast. " * 8
        (cls.d / "1780983427091.md").write_text(long, "utf-8")
        (cls.d / "1780983427091 (1).md").write_text(long, "utf-8")
        office(cls.d / "scan_final.docx", {"word/document.xml": "<w:p><w:t>Landlord agreement for the Kochi flat &amp; garage</w:t></w:p>"})
        office(cls.d / "Deck.pptx", {"ppt/slides/slide1.xml": '<a:p><a:t>Biscuit launch</a:t><a:t> plan for spring</a:t></a:p>'})
        office(cls.d / "Book1.xlsx", {"xl/workbook.xml": '<sheet name="Rents" sheetId="1"/>', "xl/sharedStrings.xml": "<si><t>Tenant ledger</t></si>"})
        office(cls.d / "Prefixed.xlsx", {"xl/workbook.xml": '<x:sheet name="A"/>', "xl/sharedStrings.xml": "<x:si><x:t>Parrot census totals</x:t></x:si>"})
        (cls.d / "broken.pdf").write_bytes(b"%PDF-1.4 nonsense")
        (cls.d / "locked.xlsx").write_bytes(b"\xd0\xcf\x11\xe0" + b"0" * 500)
        (cls.d / "tool.exe").write_bytes(b"MZ")
        (cls.d / "half.crdownload").write_bytes(b"x")
        index.update(lambda s: None)
        cls.f = search.Finder(meaning=False)

    @classmethod
    def tearDownClass(cls):
        config.DATA, config.DB, config.folders = cls.saved
        cls.tmp.cleanup()

    def first(self, q, **k):
        r = self.f.ask(q, **k)["results"]
        return r[0]["name"] if r else None

    def test_finds_by_contents(self):
        self.assertEqual(self.first("landlord agreement kochi"), "scan_final.docx")
        self.assertEqual(self.first("biscuit launch"), "Deck.pptx")
        self.assertEqual(self.first("tenant ledger"), "Book1.xlsx")
        self.assertEqual(self.first("parrot census"), "Prefixed.xlsx")

    def test_copies_are_grouped(self):
        r = self.f.ask("umbrella demand")["results"]
        self.assertEqual((len(r), r[0]["copies"]), (1, 2))

    def test_more_results(self):
        few, all_ = self.f.ask("agreement plan ledger", limit=1), self.f.ask("agreement plan ledger", limit=50)
        self.assertEqual(len(few["results"]), 1)
        self.assertEqual(few["total"], len(all_["results"]))
        self.assertEqual(few["results"][0]["id"], all_["results"][0]["id"])

    def test_spelling(self):
        self.assertEqual(self.first("biscut launch"), "Deck.pptx")

    def test_follow_up_narrows(self):
        a = self.f.ask("agreement plan ledger")
        self.assertGreater(len(a["results"]), 1)
        b = self.f.ask("only the pdfs", before=a["context"])
        self.assertTrue(b["narrowed"])
        self.assertEqual(b["results"], [])
        c = self.f.ask("just excel", before=json.loads(json.dumps(a["context"])))
        self.assertEqual([x["ext"] for x in c["results"]], ["xlsx"])

    def test_bad_files_dont_stop_it(self):
        s = {f["name"]: f["status"] for f in self.f.files.values()}
        self.assertEqual((s["broken.pdf"], s["locked.xlsx"], s["tool.exe"]), ("error", "locked", "name-only"))
        self.assertNotIn("half.crdownload", s)

    def test_new_changed_and_deleted(self):
        p = self.d / "later.txt"
        p.write_text("walrus " * 40)
        self.assertEqual(index.update(lambda s: None), (1, 0))
        p.write_text("penguin " * 50)
        os.utime(p, (time.time() + 9, time.time() + 9))
        self.assertEqual(index.update(lambda s: None), (1, 0))
        self.f.refresh()
        self.assertEqual((self.first("penguin"), self.first("walrus")), ("later.txt", None))
        p.unlink()
        self.assertEqual(index.update(lambda s: None), (0, 1))
        self.assertEqual(index.update(lambda s: None), (0, 0))

    def test_server_only_answers_its_own_page(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.f))
        port, was = srv.server_address[1], config.PORT
        config.PORT = port
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        opened, real_open, real_popen = [], getattr(os, "startfile", None), server.subprocess.Popen
        os.startfile = lambda p: opened.append(("open", p))
        server.subprocess.Popen = lambda c: opened.append(("show", c))

        def call(method, path, body=None, **h):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.request(method, path, body, h)
            r = c.getresponse()
            return r.status, r.read()
        try:
            good = {"X-Token": server.TOKEN}
            self.assertEqual(call("POST", "/api/ask", '{"text":"biscuit"}')[0], 403)
            self.assertEqual(call("POST", "/api/ask", '{"text":"biscuit"}', Host="evil.example", **good)[0], 403)
            self.assertEqual(call("GET", "/", Host="evil.example")[0], 403)
            self.assertEqual(call("GET", "/../config.example.json")[0], 404)
            self.assertIn(b"Deck.pptx", call("POST", "/api/ask", '{"text":"biscuit"}', **good)[1])
            ids = {f["name"]: f["id"] for f in self.f.files.values()}
            call("POST", "/api/open", json.dumps({"id": ids["Deck.pptx"]}), **good)
            call("POST", "/api/open", json.dumps({"id": ids["tool.exe"]}), **good)
            self.assertEqual([o[0] for o in opened], ["open", "show"])      # programs are never launched
            self.assertEqual(call("POST", "/api/open", '{"id":99999}', **good)[0], 404)
            self.assertEqual(call("POST", "/api/quit", "{}")[0], 403)
        finally:
            server.subprocess.Popen, config.PORT = real_popen, was
            if real_open:
                os.startfile = real_open
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
