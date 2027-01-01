"""Word template → filled PDF for the student contract (owner's ТЗ 15.12.2026, «Шаблон договора One English.docx»).

The template is uploaded by the owner through the platform (it never lives in the code). Fields are written in it as
{{ name }}. The document is read paragraph by paragraph (headings, numbered points, bullets, bold runs, tables) and laid
out again with PyMuPDF's Story, so no office program is needed on the server.
"""
import html
import io
import re
import zipfile
from xml.etree import ElementTree as ET

import pymupdf

from app.services.study_reference import ASSETS

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % W_NS
FIELD = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
KNOWN = {
    "contract_no", "contract_date_text", "customer_name", "customer_iin", "customer_document", "customer_address",
    "customer_phone", "customer_relation", "customer_signature", "consent_on_behalf", "student_name", "student_birth_date",
    "branch_name", "branch_address", "level_name", "format_name", "group_schedule", "package_name", "lessons_count",
    "lesson_minutes", "list_price", "discount_amount", "total_amount", "course_amount", "book_text", "book_clause",
    "first_lesson_date", "end_date", "photo_yes", "photo_no", "addendum_no", "addendum_date_text",
}
BLANK = "____________________"


class TemplateError(ValueError):
    pass


def _read(raw: bytes) -> tuple[ET.Element, dict[tuple[str, str], tuple[str, str]]]:
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        body = ET.fromstring(z.read("word/document.xml")).find(f"{W}body")
        numbering = ET.fromstring(z.read("word/numbering.xml")) if "word/numbering.xml" in z.namelist() else None
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise TemplateError("Это не файл Word (.docx)") from e
    if body is None:
        raise TemplateError("В файле нет текста")
    fmt: dict[tuple[str, str], tuple[str, str]] = {}
    if numbering is not None:
        abstract = {}
        for a in numbering.findall(f"{W}abstractNum"):
            levels = {}
            for lvl in a.findall(f"{W}lvl"):
                nf, lt = lvl.find(f"{W}numFmt"), lvl.find(f"{W}lvlText")
                levels[lvl.get(f"{W}ilvl")] = (nf.get(f"{W}val") if nf is not None else "decimal",
                                               lt.get(f"{W}val") if lt is not None else "%1.")
            abstract[a.get(f"{W}abstractNumId")] = levels
        for n in numbering.findall(f"{W}num"):
            a = n.find(f"{W}abstractNumId")
            for ilvl, v in abstract.get(a.get(f"{W}val") if a is not None else "", {}).items():
                fmt[(n.get(f"{W}numId"), ilvl)] = v
    return body, fmt


def fields(raw: bytes) -> set[str]:
    body, _ = _read(raw)
    return set(FIELD.findall("".join(t.text or "" for t in body.iter(f"{W}t"))))


def check(raw: bytes) -> list[str]:
    """Unknown fields of an uploaded template (empty list = fine)."""
    found = fields(raw)
    if "contract_no" not in found:
        raise TemplateError("В шаблоне нет поля {{ contract_no }}: это не шаблон договора")
    return sorted(found - KNOWN)


def _runs(p: ET.Element, values: dict[str, str]) -> str:
    out = []
    for r in p.iter(f"{W}r"):
        rpr = r.find(f"{W}rPr")
        bold = rpr is not None and rpr.find(f"{W}b") is not None and rpr.find(f"{W}b").get(f"{W}val") not in ("0", "false")
        italic = rpr is not None and rpr.find(f"{W}i") is not None and rpr.find(f"{W}i").get(f"{W}val") not in ("0", "false")
        text = []
        for el in r:
            if el.tag == f"{W}t":
                text.append(el.text or "")
            elif el.tag == f"{W}tab":
                text.append("\t")
            elif el.tag in (f"{W}br", f"{W}cr"):
                text.append("\n")
        s = "".join(text)
        if not s:
            continue
        parts, last = [], 0
        for m in FIELD.finditer(s):
            parts.append(html.escape(s[last:m.start()]))
            parts.append(html.escape(values.get(m.group(1)) or BLANK).replace("\n", "<br/>"))
            last = m.end()
        parts.append(html.escape(s[last:]))
        h = "".join(parts).replace("\n", "<br/>").replace("\t", " &#160;&#160;&#160; ")
        if bold:
            h = f"<b>{h}</b>"
        if italic:
            h = f"<i>{h}</i>"
        out.append(h)
    return "".join(out)


def to_html(raw: bytes, values: dict[str, str]) -> str:
    body, fmt = _read(raw)
    counters: dict[str, list[int]] = {}
    out = []
    for el in body:
        if el.tag == f"{W}p":
            ppr = el.find(f"{W}pPr")
            style = ppr.find(f"{W}pStyle").get(f"{W}val") if ppr is not None and ppr.find(f"{W}pStyle") is not None else ""
            jc = ppr.find(f"{W}jc").get(f"{W}val") if ppr is not None and ppr.find(f"{W}jc") is not None else ""
            num = ppr.find(f"{W}numPr") if ppr is not None else None
            text = _runs(el, values)
            if not text.strip() and num is None:
                out.append('<p class="gap">&#160;</p>')
                continue
            prefix, cls = "", ""
            if num is not None and num.find(f"{W}numId") is not None:
                nid = num.find(f"{W}numId").get(f"{W}val")
                ilvl = num.find(f"{W}ilvl").get(f"{W}val") if num.find(f"{W}ilvl") is not None else "0"
                kind, lvl_text = fmt.get((nid, ilvl), ("bullet", "•"))
                lv = int(ilvl)
                if kind == "bullet":
                    prefix, cls = ("•" if lvl_text in ("●", "", "\uf0b7") else lvl_text), f"bul l{lv}"
                else:
                    c = counters.setdefault(nid, [0] * 9)
                    c[lv] += 1
                    for k in range(lv + 1, 9):
                        c[k] = 0
                    prefix = lvl_text
                    for k in range(9):
                        prefix = prefix.replace(f"%{k + 1}", str(c[k]))
                    cls = f"num l{lv}"
            if style.lower().startswith("heading1") or style == "1":
                out.append(f'<h1>{html.escape(prefix)} {text}</h1>' if prefix else f"<h1>{text}</h1>")
            elif style.lower().startswith("heading"):
                out.append(f"<h2>{text}</h2>")
            elif prefix:
                out.append(f'<p class="{cls}">{html.escape(prefix)}&#160;{text}</p>')
            else:
                align = {"center": "center", "both": "justify", "right": "right"}.get(jc, "left")
                out.append(f'<p style="text-align:{align}">{text}</p>')
        elif el.tag == f"{W}tbl":
            rows = []
            for tr in el.findall(f"{W}tr"):
                cells = []
                for tc in tr.findall(f"{W}tc"):
                    cells.append("<td>" + "<br/>".join(_runs(p, values) for p in tc.findall(f"{W}p")) + "</td>")
                rows.append("<tr>" + "".join(cells) + "</tr>")
            out.append('<table>' + "".join(rows) + "</table>")
    return "\n".join(out)


CSS = """
* { font-family: serif; font-size: 10.5pt; line-height: 1.3; }
p { margin: 0 0 3pt 0; text-align: justify; }
p.gap { margin: 0; font-size: 6pt; }
p.num { margin-left: 0; }
p.bul { margin-left: 18pt; text-align: left; }
h1 { font-size: 11pt; font-weight: bold; margin: 8pt 0 4pt 0; text-align: center; }
h2 { font-size: 11pt; font-weight: bold; margin: 10pt 0 6pt 0; text-align: center; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 6pt 0; }
td { border: 0.5pt solid #555; padding: 3pt 4pt; vertical-align: top; }
"""


def render(raw: bytes, values: dict[str, str], header: str = "") -> bytes:
    body_html = to_html(raw, values)
    fonts = ASSETS / "fonts"
    arch = pymupdf.Archive(str(fonts))
    css = CSS + ("@font-face {font-family: serif; src: url(LiberationSerif-Regular.ttf);}"
                 "@font-face {font-family: serif; src: url(LiberationSerif-Bold.ttf); font-weight: bold;}")
    story = pymupdf.Story(html=f"<body>{body_html}</body>", user_css=css, archive=arch)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    page_rect = pymupdf.paper_rect("a4")
    where = page_rect + (56, 50, -48, -50)
    more = True
    while more:
        dev = writer.begin_page(page_rect)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    doc = pymupdf.open("pdf", buf.getvalue())
    font = str(fonts / "LiberationSerif-Regular.ttf")
    for i, page in enumerate(doc):
        page.insert_font(fontname="r", fontfile=font)
        page.insert_text((56, page_rect.height - 24), f"{header}   стр. {i + 1} из {doc.page_count}".strip(), fontname="r",
                         fontsize=8, color=(0.4, 0.4, 0.4))
    return doc.tobytes(garbage=3, deflate=True)
