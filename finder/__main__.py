import argparse
import json
import sys


def main():
    a = argparse.ArgumentParser(prog="finder", description="Find files by what's inside them.")
    a.add_argument("cmd", choices=["index", "serve", "ask", "status", "test", "setup"])
    a.add_argument("text", nargs="*")
    a.add_argument("--open", action="store_true", help="open the browser too")
    a.add_argument("--words-only", action="store_true", help="skip meaning matching")
    o = a.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    say = lambda s: print(s, flush=True)
    from . import config, index
    if o.cmd == "setup":
        from . import meaning
        if not meaning.model_dir():
            say("Downloading the meaning model once (about 130 MB)...")
            meaning.download()
        say("Model ready. From now on everything runs offline.")
    elif o.cmd == "index":
        new, gone = index.update(say)
        if not o.words_only:
            index.embed(say)
        say(f"{new} new or changed, {gone} removed.")
    elif o.cmd == "status":
        db = index.connect()
        n, u, e = db.execute("SELECT COUNT(*),COUNT(DISTINCT same),SUM(embedded) FROM files").fetchone()
        say(f"{n} files, {u} unique, {e} with meaning fingerprints, index {config.DB.stat().st_size / 1e6:.0f} MB")
        for r in db.execute("SELECT status,COUNT(*) FROM files GROUP BY status ORDER BY 2 DESC"):
            say(f"  {r[0]}: {r[1]}")
    elif o.cmd == "serve":
        from .server import serve
        serve(o.open)
    else:
        from .search import Finder
        f = Finder(meaning=not o.words_only)
        if o.cmd == "ask":
            r = f.ask(" ".join(o.text))
            say(r["say"])
            for x in r["results"]:
                say(f"{x['score']:.2f}  {x['name']}  [{x['where'] or 'Downloads'} · {x['date']} · {x['copies']} copies]\n      {x['snippet'][:160]}")
        else:                   # test: a JSON list of {"ask": "...", "want": "part of the file name"}
            cases = json.loads(open(o.text[0], encoding="utf-8").read())
            top1 = top5 = 0
            for c in cases:
                names = [[x["name"], *x["others"]] for x in f.ask(c["ask"])["results"][:5]]
                rank = next((k for k, g in enumerate(names, 1) if any(c["want"].lower() in n.lower() for n in g)), 0)
                top1 += rank == 1
                top5 += rank > 0
                say(f"{'#' + str(rank) if rank else 'MISS':>5}  {c['ask']}  ->  {c['want']}")
            say(f"\nFirst place: {top1}/{len(cases)}   Top 5: {top5}/{len(cases)}")


if __name__ == "__main__":
    main()
