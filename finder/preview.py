"""A small picture of a file, made only when a result is shown. Nothing is saved to disk."""
import csv
import html
import io
import re
import threading
import zipfile
from functools import lru_cache

from . import reader

LOCK = threading.Lock()         # the PDF library handles one page at a time
PICTURES = {"png", "jpg", "jpeg", "gif", "bmp"}
WIDE = 900                      # pixels


def _pdf(path, terms, find):
    import pymupdf
    with LOCK, pymupdf.open(path) as d:
        if d.needs_pass or not len(d):
            return None
        best, page = 0, 0
        if find and terms:      # show the page that has most of the words, not just the cover
            for n in range(min(40, len(d))):
                t = d[n].get_text().lower()
                hits = sum(w in t for w in terms)
                if hits > best:
                    best, page = hits, n
        p = d[page]
        if find:
            for w in terms:
                for r in p.search_for(w)[:12]:
                    p.draw_rect(r, color=None, fill=(1, 0.88, 0.2), fill_opacity=0.45, overlay=True)
        z = min(4, WIDE / max(1, p.rect.width))
        return {"png": p.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False).tobytes("png"), "page": page + 1, "pages": len(d)}


def _picture(data):
    import pymupdf
    with LOCK, pymupdf.open(stream=data) as d:
        p = d[0]
        z = min(1, WIDE / max(1, p.rect.width))
        pix = p.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        return {"png": pix.tobytes("png"), "bare": pix.color_topusage()[0] > 0.99}


def _column(ref):
    n = 0
    for c in re.match(r"[A-Z]*", ref)[0]:
        n = n * 26 + ord(c) - 64
    return n - 1


def _sheet(path):
    """The top-left corner of the first sheet."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        first = "xl/worksheets/sheet1.xml"
        if first not in names:
            return None
        xml = reader._part(z, first, 400_000)
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in re.findall(r"<(?:x:)?si>(.*?)</(?:x:)?si>", reader._part(z, "xl/sharedStrings.xml", 2_000_000), re.S):
                shared.append("".join(reader._tags(si, "t")))
    rows = []
    for row in re.findall(r"<(?:x:)?row [^>]*?(?<!/)>(.*?)</(?:x:)?row>", xml, re.S)[:14]:
        cells = [""] * 6
        for attrs, body in re.findall(r"<(?:x:)?c ([^>]*?)(?<!/)>(.*?)</(?:x:)?c>", row, re.S):
            ref, v = re.search(r'\br="([A-Z]+)', attrs), re.search(r"<(?:x:)?v>([^<]*)<", body)
            col = _column(ref[1]) if ref else 99
            if col > 5:
                continue
            if 't="s"' in attrs and v:
                cells[col] = shared[int(v[1])] if int(v[1]) < len(shared) else ""
            else:
                cells[col] = html.unescape(v[1]) if v else "".join(reader._tags(body, "t"))
        if any(cells):
            rows.append([c[:40] for c in cells])
    return {"rows": rows} if rows else None


@lru_cache(maxsize=80)
def make(path, ext, size, mtime, terms, find):
    """Return {"png"} | {"rows"} | {"lines"} | {}. mtime is only there so an edited file isn't served stale."""
    if size > reader.MAX_BYTES:
        return {}
    try:
        if ext == "pdf":
            return _pdf(path, terms, find) or {}
        if ext in PICTURES:
            with open(path, "rb") as f:
                return _picture(f.read())
        if ext in ("pptx", "docx"):
            with zipfile.ZipFile(path) as z:
                thumb = next((n for n in z.namelist() if n.lower() in ("docprops/thumbnail.jpeg", "docprops/thumbnail.jpg", "docprops/thumbnail.png")), None)
                if thumb and ext == "pptx":
                    pic = _picture(z.read(thumb))
                    if not pic["bare"]:     # decks made by software often carry an empty white thumbnail
                        return pic
        if ext in ("xlsx", "xlsm"):
            return _sheet(path) or {}
        if ext in ("csv", "tsv"):
            with open(path, "rb") as f:
                text = reader._decode(f.read(60_000))
            rows = [[c[:40] for c in r[:6]] for r in csv.reader(io.StringIO(text), delimiter="\t" if ext == "tsv" else ",") if any(r)]
            return {"rows": rows[:14]}
        if ext in reader.READABLE:
            lines = [x[:160] for x in reader.read(path, ext, size)[0].split("\n") if x.strip()]
            return {"lines": lines[:16]} if lines else {}
    except Exception:           # a preview is a nicety; the result still shows without one
        pass
    return {}
