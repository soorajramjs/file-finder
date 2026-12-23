"""Settings. Copy config.example.json to config.json to change them."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"            # the private index lives here; .gitignore keeps it off GitHub
DB = DATA / "index.db"
MODEL = "BAAI/bge-small-en-v1.5"
PORT = 8765


def folders():
    f = ROOT / "config.json"
    if f.exists():
        return [Path(p).expanduser() for p in json.loads(f.read_text("utf-8"))["folders"]]
    return [Path.home() / "Downloads"]
