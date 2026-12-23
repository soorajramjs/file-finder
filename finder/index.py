"""Walk the folders, read what is new or changed, and keep the private index up to date."""
import hashlib
import os
import re
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from . import config, reader

SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "$recycle.bin", "site-packages", ".next"}
SKIP_EXT = {"crdownload", "download", "tmp", "ini", "lnk", "part"}
CLOUD_ONLY = 0x400000           # OneDrive placeholder: reading it would download it
CHUNK, MAX_CHUNKS = 500, 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, name TEXT, folder TEXT, ext TEXT,
  size INTEGER, mtime REAL, added REAL, status TEXT, same TEXT, embedded INTEGER DEFAULT 0);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(name, folder, body, tokenize='porter unicode61');
CREATE VIRTUAL TABLE IF NOT EXISTS vocab USING fts5vocab(words, 'row');
CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, file INTEGER, text TEXT, vec BLOB);
CREATE INDEX IF NOT EXISTS chunk_file ON chunks(file);
CREATE INDEX IF NOT EXISTS file_same ON files(same);
"""


def connect():
    config.DATA.mkdir(exist_ok=True)
    db = sqlite3.connect(config.DB, timeout=60)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def split_name(name):
    """Store_VisitsQ3-final.xlsx -> 'Store Visits Q3 final' so each word can be found."""
    stem = name.rsplit(".", 1)[0]
    stem = re.sub(r"[_\-~.+()\[\]]+", " ", stem)
    stem = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem)
    return re.sub(r"\s+", " ", stem).strip()


def walk(roots):
    for root in roots:
        for d, dirs, files in os.walk(root):
            # "Page_files" folders are leftovers of saved web pages, not documents
            dirs[:] = [x for x in dirs if x.lower() not in SKIP_DIRS and not x.startswith(".") and not x.endswith("_files")]
            for f in files:
                ext = f.rsplit(".", 1)[-1].lower() if "." in f else ""
                if f.startswith(("~$", ".")) or ext in SKIP_EXT:
                    continue
                p = os.path.join(d, f)
                try:
                    s = os.stat(p)
                except OSError:
                    continue
                yield p, f, os.path.relpath(d, root), ext, s


def _job(a):
    path, ext, size, cloud = a
    text, status = ("", "name-only") if cloud else reader.read(path, ext, size)
    if len(text) >= 200 and ext != "zip":
        same = "t" + hashlib.sha1((ext + text).encode()).hexdigest()
    elif cloud:
        same = "p" + path
    else:                       # images, videos, scans: compare the bytes
        h = hashlib.sha1()
        try:
            with open(path, "rb") as f:
                if size <= 50_000_000:
                    while b := f.read(1 << 20):
                        h.update(b)
                else:           # huge files: size plus the first and last 4 MB is enough to spot a copy
                    h.update(str(size).encode() + f.read(4 << 20))
                    f.seek(-(4 << 20), os.SEEK_END)
                    h.update(f.read())
            same = "b" + h.hexdigest()
        except OSError:
            same = "p" + path
    return text, status, same


def _results(jobs, workers):
    """Read in parallel; if a worker dies, finish the rest one by one instead of giving up."""
    done = 0
    if len(jobs) > 20:
        try:
            with ProcessPoolExecutor(workers) as pool:
                for res in pool.map(_job, jobs, chunksize=4):
                    yield res
                    done += 1
        except (BrokenProcessPool, MemoryError):
            pass
    for j in jobs[done:]:
        yield _job(j)


def _forget(db, ids):
    for i in ids:
        db.execute("DELETE FROM chunks WHERE file=?", (i,))
        db.execute("DELETE FROM words WHERE rowid=?", (i,))
        db.execute("DELETE FROM files WHERE id=?", (i,))


def update(say=print, workers=4):
    """Read new and changed files. Returns (added_or_changed, removed)."""
    db = connect()
    known = {p: (i, s, m) for i, p, s, m in db.execute("SELECT id,path,size,mtime FROM files")}
    todo, seen = [], set()
    roots = [r for r in config.folders() if r.is_dir()]   # an unplugged drive must not wipe its files from the index
    for p, f, folder, ext, s in walk(roots):
        seen.add(p)
        k = known.get(p)
        if not k or k[1] != s.st_size or abs(k[2] - s.st_mtime) > 1:
            todo.append((p, f, "" if folder == "." else folder, ext, s))
    live = tuple(str(r) + os.sep for r in roots)
    wanted = tuple(str(r) + os.sep for r in config.folders())
    gone = [v[0] for p, v in known.items() if p not in seen and (p.startswith(live) or not p.startswith(wanted))]
    _forget(db, gone)
    _forget(db, [known[t[0]][0] for t in todo if t[0] in known])
    db.commit()
    if todo:
        say(f"Reading {len(todo)} files...")
        t = time.time()
        jobs = [(p, ext, s.st_size, bool(getattr(s, "st_file_attributes", 0) & CLOUD_ONLY)) for p, _, _, ext, s in todo]
        for k, (item, res) in enumerate(zip(todo, _results(jobs, workers)), 1):
            (p, f, folder, ext, s), (text, status, same) = item, res
            # moving to a new laptop resets "created" but keeps "modified", so trust the earlier one
            added = min(getattr(s, "st_birthtime", s.st_ctime), s.st_mtime)
            i = db.execute("INSERT INTO files(path,name,folder,ext,size,mtime,added,status,same) VALUES(?,?,?,?,?,?,?,?,?)",
                           (p, f, folder, ext, s.st_size, s.st_mtime, added, status, same)).lastrowid
            db.execute("INSERT INTO words(rowid,name,folder,body) VALUES(?,?,?,?)", (i, split_name(f), split_name(folder + "."), text))
            if k % 200 == 0:
                db.commit()
                say(f"  {k}/{len(todo)} read ({time.time() - t:.0f}s)")
        db.commit()
        say(f"Read {len(todo)} files in {time.time() - t:.0f}s")
    db.close()
    return len(todo), len(gone)


def pieces(name, ext, text):
    """The parts of a file that get a meaning fingerprint: the opening, then evenly spread samples."""
    title = split_name(name)
    limit = 2 if ext in ("csv", "tsv", "xlsx", "xlsm", "json", "zip") else MAX_CHUNKS
    parts = [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)] or [""]
    if len(parts) > limit:
        parts = [parts[round(j * (len(parts) - 1) / (limit - 1))] for j in range(limit)]
    return [f"{title}\n{p}".strip() for p in parts]


def embed(say=print):
    """Give each unique file its meaning fingerprints. Repeat copies share one set."""
    import numpy as np          # here, not at the top: reader processes don't need it

    from . import meaning
    db = connect()
    rows = db.execute("""SELECT MIN(f.id) FROM files f WHERE f.same NOT IN (SELECT same FROM files WHERE embedded=1)
                         GROUP BY f.same""").fetchall()
    ids = [r[0] for r in rows]
    if ids:
        say(f"Learning the meaning of {len(ids)} unique files...")
        t = time.time()
        for k in range(0, len(ids), 64):
            batch, owner = [], []
            for i in ids[k:k + 64]:
                name, ext = db.execute("SELECT name,ext FROM files WHERE id=?", (i,)).fetchone()
                body = db.execute("SELECT body FROM words WHERE rowid=?", (i,)).fetchone()[0]
                for p in pieces(name, ext, body):
                    batch.append(p)
                    owner.append(i)
            v = meaning.encode(batch).astype(np.float16)
            db.executemany("INSERT INTO chunks(file,text,vec) VALUES(?,?,?)", [(o, b, x.tobytes()) for o, b, x in zip(owner, batch, v)])
            db.executemany("UPDATE files SET embedded=1 WHERE id=?", [(i,) for i in ids[k:k + 64]])
            db.commit()
            if (k // 64) % 4 == 3:
                say(f"  {min(k + 64, len(ids))}/{len(ids)} done ({time.time() - t:.0f}s)")
        say(f"Finished in {time.time() - t:.0f}s")
    db.close()
    return len(ids)
