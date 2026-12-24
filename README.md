<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
    <img src="docs/assets/banner-light.svg" alt="File Finder: find a file by what's inside it, not what it's called" width="100%">
  </picture>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-14645a?style=flat-square" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-14211f?style=flat-square&logo=python&logoColor=white" alt="Python 3.11 or newer">
  <img src="https://img.shields.io/badge/runs-on%20my%20laptop-14645a?style=flat-square" alt="Runs on my laptop">
  <img src="https://img.shields.io/badge/AI%20key-none-ffe03d?style=flat-square" alt="No AI key">
</p>

<p align="center">
  <b>Ask for a file the way you remember it.</b><br>
  It reads your Downloads folder once, then finds things by what's inside them.<br>
  No Claude, no ChatGPT, no account. Your laptop does all the work.
</p>

<p align="center">
  <a href="#no-ai-account-needed">No AI account needed</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#what-you-get">What you get</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="docs/setup.md">Setup guide</a>
</p>

<br>

## What is this

My Downloads folder has over 2,500 files. Many have names like `1780983427091 (1).pdf`, so searching by name gets me nowhere.

File Finder is a small chat window. I type what I remember, like *"that deck on the trek, from last month"*, and it shows the likeliest files first, with the line that matched. One click opens the file or its folder.

It finds files. It doesn't summarise them, and it can't make one up.

## Why it exists

The name of a file is often the thing I've forgotten. What was in it is the thing I remember.

It also had to be private. These are personal and work files, so nothing is uploaded and there's no AI service behind it.

## No AI account needed

You don't need Claude, ChatGPT or an API key, and there's nothing to pay for.

- **Your laptop builds the index.** Open the finder and it starts reading your Downloads folder by itself.
- **Your files stay with you.** The index is saved in a `data/` folder on your own computer. I can't see your files, and you can't see mine.
- **It works offline.** Setup goes online to fetch the libraries and a small meaning model (about 130 MB). After that, it doesn't need the internet.
- **The long wait is once.** My 2,600 files took a little over a minute to read and about 16 minutes to learn by meaning. After that, it only reads what's new or changed.

## Caveats

- **The index is sensitive.** `data/` holds text from every file it reads. It's in `.gitignore`; keep it there, and don't put it in a synced folder.
- **No reading of pictures yet.** Photos and scanned PDFs are matched by name only.
- **Long files are sampled for meaning.** Word search covers up to 200,000 characters per file. Meaning search looks at the opening and a few spots after it.
- **English works best.** The meaning model is English-only. Word search works in any language that puts spaces between words.
- **Windows only for now.** Opening files and folders uses Windows commands.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/how-it-works-dark.svg">
    <img src="docs/assets/how-it-works-light.svg" alt="Files are read once into a private index; each question searches it by words and by meaning" width="100%">
  </picture>
</p>

A "meaning fingerprint" is a list of 384 numbers. Texts about similar things get similar numbers, so *"home rental contract"* can find a file that only says *"lease agreement"*. The numbers come from [bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5), a small open model that runs on the laptop.

## What you get

| | |
|---|---|
| **Search inside files** | PDF, Word, PowerPoint, Excel, CSV, text, web pages, saved mails, and the file list inside zips |
| **Best match first** | Nine files to start with, a count of how many there are, and a button for more |
| **Plain sentences** | Understands file types ("deck", "excel") and dates ("yesterday", "in March", "two weeks ago") |
| **Follow-ups** | "only PDFs" or "from last month" narrows the last search |
| **Copies and versions grouped** | `report (1).pdf` and `Report ver 3.pdf` share one slot instead of crowding out everything else |
| **Spelling help** | A word that appears in no file is swapped for the closest one that does, and it tells you |
| **Keeps up** | Checks for new, changed and deleted files every 10 minutes while it's open |
| **Careful by design** | Only this computer can reach it. Programs are never launched, only shown in their folder |
| **Page previews** | See the page, slide or sheet before you open it. For a PDF, it shows the page that matched, with your words highlighted |

## Screenshots

These use made-up files. `python tests/demo.py` gives you the same ones to play with.

**A search by meaning.** None of these files says "contract".

<img src="docs/assets/screenshot-search.jpg" alt="Searching for home rental contract finds a licence agreement, shown as a page preview with the word rent highlighted" width="100%">

**Follow-ups narrow the last search.** "Hiking itinerary" finds the trek deck without sharing a word with it.

<img src="docs/assets/screenshot-follow-up.jpg" alt="Three questions in the chat, with two versions of a monsoon trek deck on the right" width="100%">

**The opening screen** shows what landed most recently.

<img src="docs/assets/screenshot-home.jpg" alt="Six recent files laid out as papers on a green cutting mat" width="100%">

## Run it

```
pip install -r requirements.txt
python -m finder setup
```

Then double-click **Find my files.bat**. The first crawl takes a while; word search works before it finishes. More in the [setup guide](docs/setup.md).

## Files that matter

| | |
|---|---|
| `finder/reader.py` | Pulls text out of each file type |
| `finder/index.py` | Walks the folder and keeps the index current |
| `finder/meaning.py` | Runs the meaning model with plain numpy |
| `finder/search.py` | Understands the sentence and ranks the files |
| `finder/server.py` | The local-only web server |
| `finder/preview.py` | Draws the page previews, only when a result is shown |
| `web/` | The chat window |
| `tests/demo.py` | Runs it on made-up files, so you can try it safely |

## License

[MIT](LICENSE) for this code. It reads PDFs with [PyMuPDF](https://pymupdf.readthedocs.io), which has its own AGPL licence; check that before building a closed product on top.
