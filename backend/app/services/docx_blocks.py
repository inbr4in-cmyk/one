"""Reads a Word file (.docx) into plain blocks: headings, paragraphs, lists, tables, links. Nothing of the file's own
look is kept (fonts, colours): the «О нас» page draws the blocks in the school's design. Pictures are not read."""
import io
import re
import zipfile
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MAX_XML = 8 * 1024 * 1024
MAX_BLOCKS = 2000
SAFE_LINK = re.compile(r"^(https?://|mailto:|tel:)", re.I)


class BadDocx(ValueError):
    pass


def _xml(z: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML:
        raise BadDocx("Файл слишком большой")
    data = z.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:  # no entity tricks: a Word file never has them
        raise BadDocx("Файл не читается")
    try:
        return ET.fromstring(data)
    except ET.ParseError as e:
        raise BadDocx("Файл не читается") from e


def _runs(p: ET.Element, links: dict[str, str]) -> list[dict]:
    out: list[dict] = []

    def add(text: str, bold: bool, italic: bool, href: str | None) -> None:
        if not text:
            return
        last = out[-1] if out else None
        if last and last.get("b", False) == bold and last.get("i", False) == italic and last.get("href") == href:
            last["text"] += text
            return
        run: dict = {"text": text}
        if bold:
            run["b"] = True
        if italic:
            run["i"] = True
        if href:
            run["href"] = href
        out.append(run)

    def on(pr: ET.Element | None, tag: str) -> bool:
        el = pr.find(W + tag) if pr is not None else None
        return el is not None and el.get(W + "val") not in ("0", "false")

    def walk(node: ET.Element, href: str | None) -> None:
        for el in node:
            if el.tag == W + "r":
                pr = el.find(W + "rPr")
                text = "".join(c.text or "" if c.tag == W + "t" else "\n" if c.tag in (W + "br", W + "cr") else "\t" if c.tag == W + "tab" else ""
                               for c in el)
                add(text, on(pr, "b"), on(pr, "i"), href)
            elif el.tag == W + "hyperlink":
                target = links.get(el.get(R + "id") or "")
                walk(el, target if target and SAFE_LINK.match(target) else None)
            elif el.tag in (W + "ins", W + "smartTag", W + "sdt", W + "sdtContent"):
                walk(el, href)

    walk(p, None)
    if out:
        out[0]["text"] = out[0]["text"].lstrip()
        out[-1]["text"] = out[-1]["text"].rstrip()
    return [r for r in out if r["text"]]


def parse(data: bytes) -> list[dict]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError) as e:
        raise BadDocx("Это не файл Word (.docx)") from e
    with z:
        doc = _xml(z, "word/document.xml")
        if doc is None:
            raise BadDocx("Это не файл Word (.docx)")
        rels = _xml(z, "word/_rels/document.xml.rels")
        styles = _xml(z, "word/styles.xml")
        numbering = _xml(z, "word/numbering.xml")
    links = {r.get("Id"): r.get("Target") for r in (rels if rels is not None else []) if r.get("TargetMode") == "External"}
    # style id → heading level, by the style's name («heading 2», «Title», «Заголовок 1»)
    heading: dict[str, int] = {}
    for st in (styles.iter(W + "style") if styles is not None else []):
        name = (st.find(W + "name").get(W + "val") if st.find(W + "name") is not None else "") or ""
        m = re.match(r"(?:heading|заголовок)\s*(\d)", name.strip().lower())
        if m:
            heading[st.get(W + "styleId")] = min(int(m.group(1)), 3)
        elif name.strip().lower() in ("title", "название", "заголовок"):
            heading[st.get(W + "styleId")] = 1
    # numId → ordered?
    ordered: dict[str, bool] = {}
    if numbering is not None:
        fmt = {}
        for a in numbering.iter(W + "abstractNum"):
            lvl = a.find(f"{W}lvl/{W}numFmt")
            fmt[a.get(W + "abstractNumId")] = lvl.get(W + "val") if lvl is not None else "bullet"
        for n in numbering.iter(W + "num"):
            ref = n.find(W + "abstractNumId")
            ordered[n.get(W + "numId")] = fmt.get(ref.get(W + "val") if ref is not None else "", "bullet") != "bullet"

    blocks: list[dict] = []

    def paragraph(p: ET.Element) -> None:
        runs = _runs(p, links)
        if not runs:
            return
        pr = p.find(W + "pPr")
        style = pr.find(W + "pStyle").get(W + "val") if pr is not None and pr.find(W + "pStyle") is not None else None
        num = pr.find(f"{W}numPr/{W}numId") if pr is not None else None
        if style in heading or (style or "").lower().startswith(("heading", "title")):
            level = heading.get(style) or (1 if (style or "").lower().startswith("title") else min(int((re.findall(r"\d", style) or ["2"])[0]), 3))
            blocks.append({"t": "h", "level": level, "text": "".join(r["text"] for r in runs)})
        elif num is not None and num.get(W + "val") not in (None, "0"):
            is_ordered = ordered.get(num.get(W + "val"), False)
            last = blocks[-1] if blocks else None
            if last and last["t"] == "list" and last["ordered"] == is_ordered:
                last["items"].append(runs)
            else:
                blocks.append({"t": "list", "ordered": is_ordered, "items": [runs]})
        else:
            blocks.append({"t": "p", "runs": runs})

    def table(t: ET.Element) -> None:
        rows = []
        for tr in t.iter(W + "tr"):
            cells = []
            for tc in tr.findall(W + "tc"):
                runs: list[dict] = []
                for p in tc.iter(W + "p"):
                    part = _runs(p, links)
                    if part and runs:
                        runs.append({"text": "\n"})
                    runs += part
                cells.append(runs)
            if any(cells):
                rows.append(cells)
        if rows:
            blocks.append({"t": "table", "rows": rows})

    body = doc.find(W + "body")
    for el in (body if body is not None else []):
        if el.tag == W + "p":
            paragraph(el)
        elif el.tag == W + "tbl":
            table(el)
        elif el.tag == W + "sdt":
            for p in el.iter(W + "p"):
                paragraph(p)
        if len(blocks) > MAX_BLOCKS:
            raise BadDocx("Файл слишком большой")
    if not blocks:
        raise BadDocx("В файле нет текста")
    return blocks
