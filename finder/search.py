"""Turn a plain sentence into a search, and rank files by exact words plus meaning."""
import calendar
import difflib
import math
import re
import threading
import time
from datetime import datetime, timedelta

from . import index

KINDS = {
    "slides": ({"pptx", "ppt"}, r"decks?|ppts?|pptx|presentations?|slides?|powerpoints?"),
    "sheets": ({"xlsx", "xls", "xlsm", "xlsb", "csv", "tsv"}, r"excels?|xlsx|spreadsheets?|workbooks?|csvs?"),
    "PDFs": ({"pdf"}, r"pdfs?"),
    "Word files": ({"docx", "doc", "rtf"}, r"docx|word (?:docs?|documents?|files?)|docs?"),
    "images": ({"png", "jpg", "jpeg", "webp", "avif", "heic", "gif"}, r"images?|photos?|pictures?|screenshots?|pics?"),
    "videos": ({"mp4", "mov", "webm", "mkv"}, r"videos?|mp4"),
    "audio": ({"mp3", "m4a", "wav"}, r"audio|recordings?|mp3"),
    "mails": ({"eml", "msg"}, r"emails?|mails?"),
    "zips": ({"zip", "rar", "7z"}, r"zips?"),
    "web pages": ({"html", "htm"}, r"html|web ?pages?"),
    "notes": ({"md", "txt"}, r"markdown|text files?"),
}
STOP = set("""a an the of on in at for to from with by about and or is are was were be been it its this that these those
i me my we our you your he she they them which what where when who how there here have has had do does did can could
would should will just only some any all one ones thing things file files document documents folder find show get give
search look looking need want please related regarding around something someone somewhere had got sent shared downloaded
download saved made called named like kind type maybe think remember not if so also more most very hey hi""".split())
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
MONTH_RE = "|".join(sorted((m for m in MONTHS if m != "may"), key=len, reverse=True))
# how much meaning counts against exact words, and how much word cover counts against word frequency
MEANING, COVER = 0.5, 0.5
SHOW = {"pdf", "pptx", "docx", "xlsx", "csv", "md", "txt"}
NARROW = re.compile(r"\b(only|just)\b", re.I)


def version_of(name):
    """'Plan Ver 11 (2).pptx' and 'plan_v3.pptx' are the same document at different times."""
    stem = index.split_name(name).lower()
    stem = re.sub(r"\b(?:copy of|copy|final|updated?|new|latest|ver(?:sion)?|v|rev)\b|\b(?:v|ver)?\d{1,2}\b", " ", stem)
    stem = re.sub(r"[^a-z]+", " ", stem).strip()
    return stem if len(stem) >= 6 else name


def _day(d):
    return d.replace(hour=0, minute=0, second=0, microsecond=0)


def parse_when(q, now):
    """Return (start, end, label, remaining text) or None."""
    today = _day(now)
    week = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    prev = (first - timedelta(days=1)).replace(day=1)
    fixed = [
        (r"\btoday\b", today, now, "today"),
        (r"\byesterday\b", today - timedelta(days=1), today, "yesterday"),
        (r"\bthis week\b", week, now, "this week"),
        (r"\blast week\b", week - timedelta(days=7), week, "last week"),
        (r"\bthis month\b", first, now, "this month"),
        (r"\blast month\b", prev, first, "last month"),
        (r"\bthis year\b", today.replace(month=1, day=1), now, "this year"),
        (r"\blast year\b", datetime(now.year - 1, 1, 1), datetime(now.year, 1, 1), "last year"),
        (r"\b(?:recent|recently|latest|newest)\b", today - timedelta(days=30), now, "the last 30 days"),
    ]
    for pat, a, b, label in fixed:
        if re.search(pat, q, re.I):
            return a, b, label, re.sub(pat, " ", q, flags=re.I)
    m = re.search(r"\b(?:in |over )?(?:the )?(?:last|past) (\d+) (day|week|month)s?\b", q, re.I)
    if m:
        days = int(m[1]) * {"day": 1, "week": 7, "month": 30}[m[2].lower()]
        return today - timedelta(days=days), now, f"the last {m[1]} {m[2]}s", q.replace(m[0], " ")
    m = re.search(r"\b(\d+|a|two|three|few) (day|week|month|year)s? (?:ago|back)\b", q, re.I)
    if m:
        n = {"a": 1, "two": 2, "three": 3, "few": 3}.get(m[1].lower()) or int(m[1])
        unit = {"day": 1, "week": 7, "month": 30, "year": 365}[m[2].lower()]
        mid = today - timedelta(days=n * unit)
        slack = timedelta(days=max(1, unit * 0.6))
        return mid - slack, mid + slack + timedelta(days=1), f"about {m[0]}", q.replace(m[0], " ")
    # "may" is also an ordinary word, so it needs a preposition or a year next to it
    m = (re.search(rf"\b(?:(?:in|from|around|since|during) )?({MONTH_RE})\b[ ,]*(20\d\d)?", q, re.I)
         or re.search(r"\b(?:in|from|around|since|during) (may)\b[ ,]*(20\d\d)?", q, re.I) or re.search(r"\b(may) (20\d\d)\b", q, re.I))
    if m:
        mo = MONTHS[m[1].lower()]
        y = int(m[2]) if m[2] else now.year - (mo > now.month)
        a = datetime(y, mo, 1)
        b = a + timedelta(days=calendar.monthrange(y, mo)[1])
        if m[0].lower().startswith("since"):
            b = now
        return a, b, f"{calendar.month_name[mo]} {y}", q.replace(m[0], " ")
    m = re.search(r"\b(?:in|from|during) (20\d\d)\b", q, re.I)
    if m:
        return datetime(int(m[1]), 1, 1), datetime(int(m[1]) + 1, 1, 1), m[1], q.replace(m[0], " ")
    return None


def parse(q, now=None):
    now = now or datetime.now()
    out = {"raw": q, "kind": None, "exts": None, "when": None, "span": None, "strict": bool(NARROW.search(q))}
    w = parse_when(q, now)
    if w:
        out["span"], out["when"], q = (w[0].timestamp(), w[1].timestamp()), w[2], w[3]
    for kind, (exts, pat) in KINDS.items():
        if re.search(rf"\b(?:{pat})\b", q, re.I):
            out["kind"], out["exts"] = kind, exts
            q = re.sub(rf"\b(?:{pat})\b", " ", q, flags=re.I)
            break
    words = re.findall(r"[^\W_]+(?:[.'&-][^\W_]+)*", q)
    out["terms"] = [t for t in words if t.lower() not in STOP and (len(t) > 1 or t.isdigit())]
    out["topic"] = " ".join(out["terms"])
    return out


class Finder:
    def __init__(self, meaning=True):
        self.db = index.connect()
        self.db.close()
        self.lock = threading.Lock()
        self.meaning, self.vecs, self.stamp = meaning, None, None
        self.ready = False
        self.refresh()

    def refresh(self):
        """Load what the index knows into memory. Cheap enough to call after every crawl."""
        import numpy as np
        db = index.connect()
        files = {}
        for r in db.execute("SELECT id,path,name,folder,ext,size,mtime,added,status,same FROM files"):
            files[r[0]] = dict(zip("id path name folder ext size mtime added status same".split(), r))
        groups = {}
        for f in files.values():
            groups.setdefault(f["same"], []).append(f)
        for g in groups.values():
            g.sort(key=lambda f: -f["added"])
        owners, blobs = [], []
        if self.meaning:
            for i, o, v in db.execute("SELECT id,file,vec FROM chunks"):
                owners.append((i, files[o]["same"] if o in files else None))
                blobs.append(v)
        vecs = np.frombuffer(b"".join(blobs), dtype=np.float16).reshape(len(blobs), -1).astype(np.float32) if blobs else None
        vocab = {t: d for t, d in db.execute("SELECT term,doc FROM vocab") if len(t) > 3 and t.isalpha()}
        db.close()
        with self.lock:
            self.files, self.groups, self.owners, self.vecs, self.vocab = files, groups, owners, vecs, vocab

    def warm(self):
        if self.meaning and self.vecs is not None:
            from . import meaning
            meaning.encode(["warm up"])
        self.ready = True

    def _fix(self, db, terms):
        """Spelling: swap a word that appears in no file for the closest one that does."""
        fixed, notes = [], []
        for t in terms:
            hit = db.execute("SELECT 1 FROM words WHERE words MATCH ? LIMIT 1", (f'"{t}"',)).fetchone()
            near = [] if hit or len(t) < 4 or not t.isalpha() else difflib.get_close_matches(t.lower(), self.vocab, n=5, cutoff=0.78)
            if near:
                # closest spelling, leaning towards words you use often and that start the same way
                best = max(near, key=lambda w: difflib.SequenceMatcher(None, t.lower(), w).ratio()
                           + 0.05 * min(4, math.log(1 + self.vocab[w])) + 0.1 * (w[0] == t[0].lower()))
                notes.append((t, best))
                fixed.append(best)
            else:
                fixed.append(t)
        return fixed, notes

    def recent(self, n=6):
        """The newest few documents, for the opening screen."""
        with self.lock:
            files, groups = self.files, self.groups
        yes = lambda f: True
        docs = sorted((g for g in groups.values() if g[0]["status"] == "ok" and g[0]["ext"] in SHOW), key=lambda g: -g[0]["added"])
        db = index.connect()
        try:
            return [self._card(db, g, 1, None, None, yes, yes) for g in docs[:n]]
        finally:
            db.close()

    def ask(self, q, before=None, limit=9):
        t0 = time.time()
        p = parse(q)
        narrowed = False
        if not p["terms"] and before and before.get("terms"):   # "only the pdfs", "from last month": refine the last search
            narrowed = True
            for k in ("terms", "topic"):
                p[k] = before[k]
            for k in ("kind", "exts"):
                p[k] = p[k] or before.get(k)
            if not p["span"]:
                p["span"], p["when"] = before.get("span"), before.get("when")
            p["strict"] = True
        if p["exts"]:
            p["exts"] = set(p["exts"])
        with self.lock:
            files, groups, owners, vecs = self.files, self.groups, self.owners, self.vecs
        db = index.connect()
        try:
            r = self._search(db, p, files, groups, owners, vecs, limit)
        finally:
            db.close()
        r["narrowed"], r["ms"] = narrowed, round((time.time() - t0) * 1000)
        r["context"] = {k: (sorted(p[k]) if isinstance(p[k], set) else p[k]) for k in ("terms", "topic", "kind", "exts", "when", "span")}
        r["say"] = self._say(p, r)
        return r

    def _search(self, db, p, files, groups, owners, vecs, limit):
        import numpy as np
        in_kind = lambda f: not p["exts"] or f["ext"] in p["exts"]
        in_span = lambda f: not p["span"] or p["span"][0] <= f["added"] < p["span"][1] or p["span"][0] <= f["mtime"] < p["span"][1]
        fits = lambda same: any(in_kind(f) and in_span(f) for f in groups[same])
        if not p["terms"]:      # nothing but a type or a date: list the newest
            found = [s for s in groups if fits(s)] if (p["exts"] or p["span"]) else []
            found.sort(key=lambda s: -groups[s][0]["added"])
            return {"results": [self._card(db, groups[s], 1, None, None, in_kind, in_span) for s in found[:limit]],
                    "total": len(found), "fixes": [], "strong": True}
        terms, fixes = self._fix(db, p["terms"])
        match = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
        words = {}
        rows = db.execute("SELECT rowid,bm25(words,8.0,2.0,1.0) FROM words WHERE words MATCH ? ORDER BY 2 LIMIT 600", (match,)).fetchall()
        for i, s in rows:
            if i in files:
                same = files[i]["same"]
                words[same] = max(words.get(same, (0, 0)), (-s, i))
        # how many of the asked-for words a file has, rarer words counting more
        total, has, weights = max(1, len(files)), {}, 0
        for t in dict.fromkeys(x.lower() for x in terms):
            hits = {files[i]["same"] for (i,) in db.execute("SELECT rowid FROM words WHERE words MATCH ?", (f'"{t}"',)) if i in files}
            w = float(np.log(1 + total / (1 + len(hits))))
            weights += w
            for s in hits:
                has[s] = has.get(s, 0) + w
        top = max((v[0] for v in words.values()), default=0) or 1
        mean, piece = {}, {}
        if vecs is not None and self.meaning:
            from . import meaning
            v = meaning.encode(["Represent this sentence for searching relevant passages: " + p["topic"]])[0]
            sims = vecs @ v
            for k in np.argsort(-sims)[:800]:
                cid, same = owners[k]
                if same in groups and same not in mean:
                    mean[same], piece[same] = float(sims[k]), cid
        learned = {o for _, o in owners}
        scored = []
        for same in set(words) | set(mean):
            w = (1 - COVER) * words.get(same, (0,))[0] / top + COVER * has.get(same, 0) / (weights or 1)
            m = min(1, max(0, (mean.get(same, 0) - 0.45) / 0.35))
            if same not in learned:     # not fingerprinted yet: judge it on words, don't mark it down
                m = min(w, 0.5)
            score = ((1 - MEANING) * w + MEANING * m) if vecs is not None else w
            kind_ok, date_ok = any(map(in_kind, groups[same])), any(map(in_span, groups[same]))
            if p["strict"] and not fits(same):
                continue
            score += (0.3 if p["exts"] and kind_ok else 0) + (0.15 if p["span"] and date_ok else 0)
            scored.append((score, has.get(same, 0) / (weights or 1), m, same))
        scored.sort(reverse=True)
        scored = [s for s in scored if s[0] >= 0.4 * scored[0][0]]      # drop the weak tail, so the count means something
        # versions of one document share a place in the list; the best match leads
        lead, kept, seen = {}, [], set()
        for s in scored:
            v = version_of(groups[s[3]][0]["name"])
            seen.add(v)
            if v in lead:
                lead[v].extend(groups[s[3]])
            elif len(kept) < limit:
                lead[v] = []
                kept.append((*s, v))
        out = []
        for score, cover, m, same, v in kept:
            hit = words.get(same)
            out.append(self._card(db, groups[same], score, (hit[1], match) if hit else None, piece.get(same), in_kind, in_span, lead[v]))
        strong = bool(scored) and any(c >= 0.6 or m >= 0.55 for _, c, m, _ in scored[:5])
        return {"results": out, "total": len(seen), "fixes": fixes, "strong": strong, "marks": terms}

    def _card(self, db, group, score, hit, piece, in_kind, in_span, versions=()):
        # of the repeat copies, lead with the newest one that fits what was asked
        f = next((x for x in group if in_kind(x) and in_span(x)), group[0])
        snippet = ""
        if hit:
            snippet = db.execute("SELECT snippet(words,2,char(1),char(2),' … ',28) FROM words WHERE words MATCH ? AND rowid=?", (hit[1], hit[0])).fetchone()[0]
        if "\x01" not in snippet and piece:
            text = db.execute("SELECT text FROM chunks WHERE id=?", (piece,)).fetchone()
            snippet = text[0].split("\n", 1)[-1][:220] if text else snippet
        others = [x for x in group if x["id"] != f["id"]] + sorted(versions, key=lambda x: -x["added"])
        when = lambda x: datetime.fromtimestamp(x["added"]).strftime("%d %b %Y").lstrip("0")
        return {"id": f["id"], "name": f["name"], "ext": f["ext"], "where": f["folder"], "date": when(f), "size": f["size"],
                "score": round(score, 3), "snippet": re.sub(r"\s+", " ", snippet).strip(), "status": f["status"], "copies": len(group), "versions": len(versions),
                "others": [x["name"] for x in others],
                "twins": [{"id": x["id"], "name": x["name"], "date": when(x), "size": x["size"]} for x in others[:12]]}

    def _say(self, p, r):
        n = len(r["results"])
        bits = [p["kind"] or "files"]
        if p["topic"]:
            bits.append(f"about “{p['topic']}”")
        if p["when"]:
            bits.append(f"from {p['when']}")
        what = " ".join(bits)
        if not p["terms"] and not p["exts"] and not p["span"]:
            return "Tell me anything you remember: a topic, a name inside it, the type, or roughly when you got it."
        if not n:
            return f"I couldn't find any {what}."
        fix = "".join(f" I read “{a}” as “{b}”." for a, b in r["fixes"])
        if not p["terms"]:
            return f"{r['total']} {what}. Newest first."
        return ("Closest " if r["strong"] else "No clear match. These are the nearest ") + what + "." + fix
