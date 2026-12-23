"""Runs the finder on made-up files, for screenshots and for trying it out:  python tests/demo.py"""
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from finder import config, server

LEASE = """LEAVE AND LICENCE AGREEMENT
This agreement is made for the second floor flat at 14 Lake View Road.
1. Monthly rent. The licensee shall pay a monthly rent of Rs 18,500, due on the fifth of each month.
2. Deposit. A refundable deposit equal to three months of rent is held by the licensor.
3. Electricity. The electricity bill is split equally between both tenants.
4. Notice. Either side may end this agreement with sixty days of written notice.
5. Repairs. The licensor fixes plumbing and wiring. The tenants look after everything else."""
WARRANTY = """WARRANTY CARD
Front load washing machine, 7 kg
Serial number WM-4471-0098
Covered for two years from the date of purchase, and ten years on the motor.
Keep the bill with this card. Call the service desk before opening the machine."""
RECIPE = """Idli batter
Four parts rice to one part urad dal, with a spoon of fenugreek.
Soak for six hours, grind smooth, and leave overnight to ferment.
In winter, keep it in the oven with the light on."""


def pdf(path, text, landscape=False, colour=(0.1, 0.25, 0.23)):
    import pymupdf
    d = pymupdf.open()
    w, h = (960, 540) if landscape else (595, 780)
    p = d.new_page(width=w, height=h)
    head, *rest = text.split("\n")
    if landscape:
        p.draw_rect(p.rect, color=None, fill=colour)
        p.insert_textbox(pymupdf.Rect(60, 90, w - 60, 260), head, fontsize=54, fontname="hebo", color=(1, 1, 1))
        p.insert_textbox(pymupdf.Rect(60, 290, w - 60, h - 40), "\n".join(rest), fontsize=26, fontname="helv", color=(1, 1, 1), lineheight=1.4)
        return p.get_pixmap().tobytes("jpeg")
    p.draw_rect(pymupdf.Rect(0, 0, w, 14), color=None, fill=colour)
    p.insert_textbox(pymupdf.Rect(56, 70, w - 56, 150), head, fontsize=22, fontname="hebo")
    p.insert_textbox(pymupdf.Rect(56, 150, w - 56, h - 60), "\n\n".join(rest), fontsize=14, fontname="helv", lineheight=1.45)
    d.save(path)


def office(path, parts):
    with zipfile.ZipFile(path, "w") as z:
        for n, t in parts.items():
            z.writestr(n, t)


def slides(path, text, colour):
    office(path, {"ppt/slides/slide1.xml": "".join(f"<a:p><a:t>{t}</a:t></a:p>" for t in text.split("\n")), "docProps/thumbnail.jpeg": pdf(None, text, True, colour)})


def sheet(path, name, rows):
    words, body = [], ""
    for r, row in enumerate(rows, 1):
        body += f'<row r="{r}">'
        for c, v in enumerate(row):
            if isinstance(v, str):
                words.append(v)
                body += f'<c r="{chr(65 + c)}{r}" t="s"><v>{len(words) - 1}</v></c>'
            else:
                body += f'<c r="{chr(65 + c)}{r}"><v>{v}</v></c>'
        body += "</row>"
    office(path, {"xl/workbook.xml": f'<sheet name="{name}"/>', "xl/sharedStrings.xml": "".join(f"<si><t>{w}</t></si>" for w in words), "xl/worksheets/sheet1.xml": body})


def make(d):
    (d / "Flat papers").mkdir(parents=True)
    pdf(d / "1780983427091 (1).pdf", LEASE)
    pdf(d / "Flat papers" / "1780983427091.pdf", LEASE)
    pdf(d / "scan_0042.pdf", WARRANTY, colour=(0.75, 0.25, 0.18))
    slides(d / "final_FINAL_v7.pptx", "Monsoon trek\nDay 1: bus to base camp\nDay 2: ridge walk, 9 km\nDay 3: waterfall, then home", (0.1, 0.36, 0.42))
    slides(d / "final_FINAL_v6.pptx", "Monsoon trek\nDay 1: bus to base camp\nDay 2: ridge walk", (0.1, 0.36, 0.42))
    slides(d / "untitled-3.pptx", "Block print workshop\nFour Sundays in January\nInk, wood, cotton", (0.72, 0.38, 0.12))
    sheet(d / "Book1 (4).xlsx", "Flat costs", [["Month", "Rent", "Electricity", "Internet", "Paid by"], ["August", 18500, 1240, 799, "Asha"], ["September", 18500, 1105, 799, "Dev"],
                                               ["October", 18500, 980, 799, "Asha"], ["November", 18500, 860, 799, "Dev"], ["December", 18500, 790, 799, "Asha"]])
    sheet(d / "data (11).xlsx", "Plants", [["Plant", "Water every", "Light", "Bought"], ["Curry leaf", "2 days", "Full sun", "June"], ["Money plant", "5 days", "Shade", "July"], ["Tulsi", "Daily", "Full sun", "July"]])
    (d / "notes-new.md").write_text(RECIPE, "utf-8")
    (d / "setup_tool.exe").write_bytes(b"MZ")
    for k, f in enumerate(sorted(d.rglob("*.*"))):
        t = time.time() - 86400 * (k * 3 + 1)
        os.utime(f, (t, t))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        make(tmp / "Downloads")
        config.DATA, config.DB, config.PORT = tmp / "data", tmp / "data" / "index.db", 8799
        config.folders = lambda: [tmp / "Downloads"]
        server.serve()
