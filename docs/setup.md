# Setup guide

You need Windows and Python 3.11 or newer.

1. **Install the four libraries:** `pip install -r requirements.txt`
2. **Get the meaning model:** `python -m finder setup`. It uses a copy already on the computer if there is one. If not, it downloads about 130 MB, once. After these two steps, nothing goes online.
3. **Start it:** double-click `Find my files.bat`, or run `python -m finder serve --open`.

Close the black window to stop it.

## Choosing folders

It reads Downloads by default. To change that, copy `config.example.json` to `config.json` and edit the list:

```json
{ "folders": ["~/Downloads", "D:/Papers"] }
```

OneDrive files that are online-only are matched by name, so the crawl never downloads them.

## From the command line

| Command | What it does |
|---|---|
| `python -m finder index` | Read new and changed files now |
| `python -m finder ask "rent agreement"` | Search without the window |
| `python -m finder status` | How many files are indexed, and how many couldn't be read |
| `python -m finder test data/my_test.json` | Score it on your own list of hard-to-find files |

The test file is a list like `[{"ask": "what I'd type", "want": "part of the right file's name"}]`. Keep it in `data/` so it stays private.

## Starting again

Close the finder, delete the `data` folder, and start it. Your own files are never changed.

## Checking the code

`python -m unittest discover tests` uses made-up files in a temporary folder.

`python tests/demo.py` opens the finder on made-up files at http://127.0.0.1:8799, separate from your own index.
