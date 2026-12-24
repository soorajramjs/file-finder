"""A tiny web server that only this computer can reach."""
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config, index, preview
from .search import Finder

TOKEN = secrets.token_urlsafe(24)       # stops other websites from talking to this server
WEB = config.ROOT / "web"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}
# opening these would run a program, so they only ever get "Show in folder"
RUNS = {"exe", "msi", "bat", "cmd", "com", "ps1", "vbs", "js", "jse", "wsf", "hta", "scr", "reg", "lnk", "apk", "jar", "py", "pyw",
        "url", "cpl", "msc", "appinstaller", "msix", "iso", "winmd", "skill", ""}
state = {"busy": "", "last": 0}
crawling = threading.Lock()


def crawl(finder):
    if not crawling.acquire(blocking=False):
        return
    def say(s):
        state["busy"] = s.strip()
    try:
        say("Checking Downloads for new files...")
        new, gone = index.update(say)
        if new or gone:
            finder.refresh()            # findable by words straight away
        if index.embed(say) or new or gone:
            finder.refresh()
        state["last"] = time.time()
    except Exception as e:
        print("Crawl failed:", e, flush=True)
    finally:
        state["busy"] = ""
        crawling.release()


def background(finder):
    finder.warm()
    while True:
        crawl(finder)
        time.sleep(600)


def make_handler(finder):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            return self.headers.get("Host", "") in (f"127.0.0.1:{config.PORT}", f"localhost:{config.PORT}")

        def do_GET(self):
            if not self.local():
                return self.send(403, {"error": "local only"})
            name = self.path.split("?")[0].lstrip("/") or "index.html"
            f = WEB / name
            if "/" in name or "\\" in name or ".." in name or ":" in name or not f.is_file() or f.suffix not in TYPES:
                return self.send(404, {"error": "not found"})
            body = f.read_bytes()
            if name == "index.html":
                body = body.replace(b"{{TOKEN}}", TOKEN.encode())
            self.send(200, body, TYPES[f.suffix])

        def do_POST(self):
            if not self.local() or not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
                return self.send(403, {"error": "local only"})
            try:
                n = int(self.headers.get("Content-Length", 0))
                d = json.loads(self.rfile.read(min(n, 100_000)) or b"{}")
                if self.path == "/api/ask":
                    return self.send(200, finder.ask(str(d["text"])[:500], d.get("before"), min(200, max(1, int(d.get("limit", 9))))))
                if self.path == "/api/status":
                    return self.send(200, {"files": len(finder.files), "unique": len(finder.groups), "ready": finder.ready, **state})
                if self.path == "/api/refresh":
                    threading.Thread(target=crawl, args=(finder,), daemon=True).start()
                    return self.send(200, {"ok": True})
                if self.path == "/api/quit":
                    self.send(200, {"ok": True})
                    return threading.Thread(target=self.server.shutdown, daemon=True).start()
                if self.path == "/api/recent":
                    return self.send(200, finder.recent())
                if self.path == "/api/preview":
                    f = finder.files.get(int(d["id"]))
                    if not f or f["status"] == "locked" or not os.path.exists(f["path"]) or os.stat(f["path"]).st_file_attributes & index.CLOUD_ONLY:
                        return self.send(200, {})
                    terms = tuple(str(t).lower()[:60] for t in d.get("terms", [])[:12])
                    p = preview.make(f["path"], f["ext"], f["size"], f["mtime"], terms, bool(d.get("find")))
                    if "png" in p:
                        return self.send(200, p["png"], "image/png")
                    return self.send(200, p)
                if self.path in ("/api/open", "/api/show"):
                    f = finder.files.get(int(d["id"]))      # only files in the index, never a path from the page
                    if not f or not os.path.exists(f["path"]):
                        return self.send(404, {"error": "That file has moved or been deleted."})
                    if self.path == "/api/open" and f["ext"] not in RUNS:
                        os.startfile(f["path"])
                    else:
                        subprocess.Popen(f'explorer /select,"{f["path"]}"')
                    return self.send(200, {"ok": True})
                self.send(404, {"error": "not found"})
            except Exception as e:
                print("Request failed:", repr(e), flush=True)
                self.send(500, {"error": "Something went wrong. The window running the finder has the details."})
    return H


def replace_running():
    """If a copy is already open, ask it to stop, so starting again always gives the current version."""
    base = f"http://127.0.0.1:{config.PORT}"
    try:
        page = urllib.request.urlopen(base + "/", timeout=3).read().decode("utf-8", "ignore")
    except OSError:
        return True                     # nothing is running
    token = re.search(r'name="token" content="([^"]+)"', page)
    if not token:
        return False                    # some other program is using this port
    try:
        urllib.request.urlopen(urllib.request.Request(base + "/api/quit", b"{}", {"X-Token": token[1]}), timeout=3)
    except OSError:
        return False
    for _ in range(50):
        time.sleep(0.1)
        try:
            urllib.request.urlopen(base + "/icon.svg", timeout=1).close()
        except OSError:
            return True
    return False


def serve(open_browser=False):
    url = f"http://127.0.0.1:{config.PORT}/"
    stuck = f"Couldn't start: an older copy, or another program, is using port {config.PORT}. Close its window and try again."
    if not replace_running():
        raise SystemExit(stuck)
    ThreadingHTTPServer.allow_reuse_address = False     # two copies must never share the port
    finder = Finder()
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", config.PORT), make_handler(finder))
    except OSError:
        raise SystemExit(stuck)
    threading.Thread(target=background, args=(finder,), daemon=True).start()
    print("File finder is running at", url, "- close this window to stop it.", flush=True)
    if open_browser:
        webbrowser.open(url)
    srv.serve_forever()
    srv.server_close()
    print("Stopped, because a newer copy was started.", flush=True)
