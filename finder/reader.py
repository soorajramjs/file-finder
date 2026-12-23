"""Pull plain text out of one file. Office files are zips of XML, so they are read directly."""
import email
import email.policy
import html
import re
import zipfile

MAX_CHARS = 200_000             # per file: plenty for search, keeps the index small
MAX_BYTES = 200_000_000         # bigger files are matched by name only
PLAIN = {"csv", "tsv", "txt", "md", "json", "py", "gs", "js", "css", "kml", "ipynb", "log", "xml", "yaml", "yml", "sql"}
OFFICE = {"docx", "pptx", "xlsx", "xlsm"}
READABLE = PLAIN | OFFICE | {"pdf", "html", "htm", "eml", "zip"}


def _part(z, name, cap=4_000_000):
    with z.open(name) as f:     # capped, so a huge or hostile zip can't fill memory
        return f.read(cap).decode("utf-8", "ignore")


def _tags(xml, tag):
    return [html.unescape(t) for t in re.findall(rf"<(?:x:)?{tag}(?: [^>]*)?>([^<]*)</(?:x:)?{tag}>", xml)]


def _number(name):
    return int((re.findall(r"\d+", name) or ["0"])[-1])


def _office(path, ext):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if ext == "docx":
            paras = _part(z, "word/document.xml", 20_000_000).split("</w:p>")
            return "\n".join("".join(_tags(p, "w:t")) for p in paras)
        if ext == "pptx":
            slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=_number)
            notes = sorted((n for n in names if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", n)), key=_number)
            out = []
            for n in slides + notes:
                out.append("\n".join("".join(_tags(p, "a:t")) for p in _part(z, n).split("</a:p>")))
            return "\n".join(out)
        sheets = [html.unescape(s) for s in re.findall(r'<(?:x:)?sheet [^>]*?name="([^"]*)"', _part(z, "xl/workbook.xml"))]
        cells = _tags(_part(z, "xl/sharedStrings.xml"), "t") if "xl/sharedStrings.xml" in names else []
        if not cells:           # some exporters write the text inside the sheet instead
            for n in sorted((n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=_number)[:5]:
                cells += _tags(_part(z, n), "t")
        return "Sheets: " + ", ".join(sheets) + "\n" + " | ".join(cells)


def _strip_html(s):
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", s)
    return html.unescape(re.sub(r"<[^>]+>", " ", s))


def _decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "ignore")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        # a cut-off last character is fine; anything earlier means an older Windows encoding
        return raw.decode("utf-8-sig", "ignore") if e.start > len(raw) - 5 else raw.decode("cp1252", "ignore")


def read(path, ext, size):
    """Return (text, status). status: ok | empty | locked | error | name-only"""
    if ext not in READABLE or size > MAX_BYTES:
        return "", "name-only"
    try:
        if ext == "pdf":
            import pymupdf
            pymupdf.TOOLS.mupdf_display_errors(False)
            with pymupdf.open(path) as d:
                if d.needs_pass:
                    return "", "locked"
                out, n = [], 0
                for page in d:
                    out.append(page.get_text())
                    n += len(out[-1])
                    if n > MAX_CHARS:
                        break
            text = "\n".join(out)
        elif ext in OFFICE:
            with open(path, "rb") as f:
                if f.read(4) == b"\xd0\xcf\x11\xe0":    # password or company-label protected
                    return "", "locked"
            text = _office(path, ext)
        elif ext == "zip":
            with zipfile.ZipFile(path) as z:
                text = "Contains: " + "\n".join(z.namelist()[:2000])
        elif ext == "eml":
            with open(path, "rb") as f:
                m = email.message_from_binary_file(f, policy=email.policy.default)
            body = m.get_body(("plain", "html"))
            text = f"{m['subject']}\nFrom {m['from']} to {m['to']}\n" + (_strip_html(body.get_content()) if body else "")
        else:
            with open(path, "rb") as f:
                text = _decode(f.read(MAX_CHARS * 2))
            if ext in ("html", "htm"):
                text = _strip_html(text)
    except Exception:           # one bad file must never stop the crawl
        return "", "error"
    text = re.sub(r"[ \t\r\f\v\x00]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()[:MAX_CHARS]
    return text, ("ok" if len(text) >= 30 else "empty")
