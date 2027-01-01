"""The certificate PDF (owner's approved layout, 17.12.2026): the layout is the picture the school approved with the
fields cleared; the values are written on top with the same fonts (Cormorant Garamond, Montserrat; OFL) and a QR code
made here that opens the certificate's check page on the school's site. One A4 landscape page."""
import io
from functools import lru_cache
from pathlib import Path

import pymupdf
import segno

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "certificate"
W, H = 842.25, 595.5
NAVY = (11 / 255, 42 / 255, 109 / 255)
RED = (200 / 255, 16 / 255, 46 / 255)
GREY = (70 / 255, 78 / 255, 98 / 255)
WHITE = (1, 1, 1)
FONTS = {"name": "CormorantGaramond-MediumItalic", "serif": "CormorantGaramond-Regular", "serif_b": "CormorantGaramond-SemiBold",
         "bold": "Montserrat-Bold", "semi": "Montserrat-SemiBold", "med": "Montserrat-Medium"}


@lru_cache
def _font(key: str) -> pymupdf.Font:
    return pymupdf.Font(fontfile=str(ASSETS / "fonts" / f"{FONTS[key]}.ttf"))


@lru_cache
def _background() -> bytes:
    return (ASSETS / "background.jpg").read_bytes()


def _text(tw: pymupdf.TextWriter, x: float, y: float, text: str, key: str, size: float, align: str = "center",
          spacing: float = 0.0) -> float:
    """Write one line with its baseline at y; x is its centre (or left / right edge). Returns the width."""
    font = _font(key)
    width = font.text_length(text, fontsize=size) + spacing * max(len(text) - 1, 0)
    left = x - width / 2 if align == "center" else x - width if align == "right" else x
    if spacing:
        for ch in text:
            tw.append((left, y), ch, font=font, fontsize=size)
            left += font.text_length(ch, fontsize=size) + spacing
    else:
        tw.append((left, y), text, font=font, fontsize=size)
    return width


def _fit(text: str, key: str, size: float, max_width: float) -> float:
    width = _font(key).text_length(text, fontsize=size)
    return size if width <= max_width else max(size * max_width / width, 12)


def render(d: dict, verify_url: str, site: str) -> bytes:
    """d: the certificate's data (student_name, level_name, level_code, test_date, auto_score, manual_score, score,
    max_score, pass_mark, next_level, teacher_name, issue_date, branch_name)."""
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    page.insert_image(page.rect, stream=_background())

    def write(fn, color):
        tw = pymupdf.TextWriter(page.rect)
        fn(tw)
        tw.write_text(page, color=color)

    name = d.get("student_name") or ""
    write(lambda tw: _text(tw, W / 2, 230, name, "name", _fit(name, "name", 36, 460)), NAVY)

    # level and its code in a red pill, centred together
    level = (d.get("level_name") or "").upper()
    code = d.get("level_code") or ""
    lsize, sp = 22.5, 3.2
    lw = _font("bold").text_length(level, fontsize=lsize) + sp * max(len(level) - 1, 0)
    cw = _font("bold").text_length(code, fontsize=12.5) + 20 if code else 0
    left = W / 2 - (lw + (14 + cw if code else 0)) / 2
    write(lambda tw: _text(tw, left, 302, level, "bold", lsize, "left", sp), NAVY)
    if code:
        x0 = left + lw + 14
        page.draw_rect(pymupdf.Rect(x0, 283.5, x0 + cw, 304.5), color=RED, fill=RED, radius=0.5)
        write(lambda tw: _text(tw, x0 + cw / 2, 298.3, code, "bold", 12.5), WHITE)

    write(lambda tw: _text(tw, 716, 331, f"Test date: {d.get('test_date', '')}", "semi", 10.2, "right"), WHITE)
    for x, value in ((175.5, d.get("auto_score", 0)), (298, d.get("manual_score", 0)), (544, d.get("pass_mark", 60))):
        write(lambda tw, x=x, value=value: _text(tw, x, 376, str(value), "bold", 20), NAVY)
    write(lambda tw: _text(tw, 421, 376, f"{d.get('score', 0)} / {d.get('max_score', 100)}", "bold", 19.5), RED)

    nxt = d.get("next_level")
    if nxt:
        a, b = "and is promoted to ", nxt
        wa, wb = _font("serif").text_length(a, fontsize=16.3), _font("serif_b").text_length(b, fontsize=16.5)
        x = W / 2 - (wa + wb) / 2
        write(lambda tw: _text(tw, x, 412, a, "serif", 16.3, "left"), GREY)
        write(lambda tw: _text(tw, x + wa, 412, b, "serif_b", 16.5, "left"), RED)

    teacher = d.get("teacher_name") or ""
    write(lambda tw: _text(tw, 197, 537.5, teacher, "med", _fit(teacher, "med", 10.3, 175)), GREY)
    write(lambda tw: _text(tw, 354.5, 554.5, f"Date of issue: {d.get('issue_date', '')}", "med", 9.3), GREY)
    write(lambda tw: _text(tw, 496, 554.5, f"{d.get('branch_name') or ''} Branch, Shymkent", "med", 9.3), GREY)
    write(lambda tw: _text(tw, 645.5, 537.5, f"Language School · {site}", "med", 9.4), GREY)

    qr = io.BytesIO()
    segno.make(verify_url, error="m").save(qr, kind="png", scale=10, border=0, dark="#0b2a6d")
    page.insert_image(pymupdf.Rect(611, 442, 679, 510), stream=qr.getvalue())
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out


def merge(pdfs: list[bytes]) -> bytes:
    doc = pymupdf.open()
    for p in pdfs:
        with pymupdf.open(stream=p, filetype="pdf") as one:
            doc.insert_pdf(one)
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out
