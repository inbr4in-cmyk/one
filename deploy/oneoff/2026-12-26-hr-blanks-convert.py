"""One-off (owner's hiring files 26.12.2026). Holds no contract text: only the bracket placeholders it replaces."""

import re, sys, zipfile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
XS = "{http://www.w3.org/XML/1998/namespace}space"

COMMON = [  # (regex on paragraph text, field) — applied to every match in order
    (r"\[Т\.А\.Ә\. толық, жеке куәліктегідей\]", "employee_name"),
    (r"\[Ф\.И\.О\. полностью, как в удостоверении\]", "employee_name"),
    (r"\[Т\.А\.Ә\. толық\]|\[Ф\.И\.О\. полностью\]|\[полное имя как в паспорте\]", "employee_name"),
    (r"\[full name as in passport\]", "employee_name_en"),
    (r"\[«Янги шахар» / «Север» филиалы, мекенжайы\]", "branch_full_kk"),
    (r"\[филиал «Янги шахар» / «Север», адрес\]", "branch_full"),
    (r"\[«Север» / «Янги шахар»\]", "branch_name"),
    (r"\[3 ай\]", "probation_kk"), (r"\[3 месяца\]", "probation"), (r"\[3 months\]", "probation_en"),
    (r"\[100 000\]", "salary"),
    (r"\[20\]", "week_hours"),
    (r"\[часы на связи[^\]]*\]|\[байланыста болатын[^\]]*\]|\[уточните (?:время|часы)\]|\[уақытты нақтылаңыз\]|\[сағаттарын нақтылаңыз\]", "work_time"),
    (r"\[страна\]", "employee_country"), (r"\[country\]", "employee_country_en"),
    (r"\[actual start date\]", "hire_date"),
    (r"\[должность\]|\[лауазымы\]", "position"),
    (r"\[без испытательного срока / ___ месяца\]", "probation"), (r"\[сынақ мерзімінсіз / ___ ай\]", "probation_kk"),
    (r"\[оклад _+ тенге в месяц / согласно трудовому договору\]", "pay_text"), (r"\[айына _+ теңге / еңбек шартына сәйкес\]", "pay_text_kk"),
    (r"\[полный / неполный рабочий день, график\]", "work_mode"), (r"\[толық / толық емес жұмыс күні, кесте\]", "work_mode_kk"),
    (r"\[на неопределённый срок[^\]]*\]", "term"), (r"\[белгісіз мерзімге[^\]]*\]", "term_kk"),
    (r"\[Фамилия И\.О\.\]|\[Тегі А\.Ә\.\]", "employee_short"),
]

def plan(text: str, st: dict) -> list[tuple[int, int, str]]:
    reps = []
    def add(m, field):
        reps.append((m.start(), m.end(), "{{ %s }}" % field))
    # who the requisites belong to
    if re.search(r"Работодатель$", text.strip()):
        st["side"] = "employer"
    if re.search(r"Работник$", text.strip()):
        st["side"] = "employee"
    m = re.search(r"№ \[_+\], \[кем и когда выдано\]", text)
    if m:
        add(m, "employer_document" if st.get("side") == "employer" else "employee_document")
    m = re.search(r"№ \[_+\] \[дата\]", text)  # ИП registration
    if m:
        add(m, "employer_reg")
    for pat, f in ((r"(?<=ИИН: )\[_+\]", "employee_iin"), (r"(?<=регистрации: )\[_+\]", "employee_address"),
                   (r"(?<=Телефон: )\[_+\]", "employee_phone"), (r"(?<=\(IBAN\): )\[_+\]", "employee_iban")):
        for m in re.finditer(pat, text):
            add(m, f)
    # contract / order numbers and dates
    for m in re.finditer(r"\[_{3}\]|\[_{5}\]", text):
        st["no"] = st.get("no", 0) + 1
        add(m, "doc_no" if st["kind"] == "order" and st["no"] in (1, 3) else "contract_no")
    for m in re.finditer(r"\[«___» _+ 20_+ г\.\]", text):
        if st["kind"] == "order":
            st["d_ru"] = st.get("d_ru", 0) + 1
            if "ознакомлен" in st.get("prev", "") or st["d_ru"] > 3:
                reps.append((m.start(), m.end(), "«___» __________ 20___ г."))
            else:
                add(m, ["doc_date_text", "hire_date_text", "contract_date_text"][st["d_ru"] - 1])
        else:
            add(m, "doc_date_text")
    for m in re.finditer(r"\[20_+ (?:ж\.|жылғы) «___» _+\]|\[20_+ жылғы «___» _+\]", text):
        if st["kind"] == "order":
            st["d_kk"] = st.get("d_kk", 0) + 1
            if st["d_kk"] > 3:
                reps.append((m.start(), m.end(), "20___ жылғы «___» __________"))
            else:
                add(m, ["doc_date_kk", "hire_date_kk", "contract_date_kk"][st["d_kk"] - 1])
        else:
            add(m, "doc_date_kk")
    for m in re.finditer(r"\[_{12} 20__\]", text):
        add(m, "doc_date_en")
    # [дата] / [күні] / [date] / [__] by context
    for m in re.finditer(r"\[дата\]|\[күні\]|\[date\]|\[__\]", text):
        if any(a <= m.start() < b for a, b, _ in reps):
            continue
        before = text[:m.start()]
        tok = m.group(0)
        if tok == "[__]":
            add(m, "permit_no")
        elif re.search(r"(до|until) $", before):
            add(m, "permit_until")
        elif re.search(r"(Дата начала работы|басталу күні|Start date): ?$", before):
            add(m, "hire_date_kk" if tok == "[күні]" else "hire_date")
        else:  # the signature date of the consent
            add(m, "doc_date_kk" if tok == "[күні]" else "doc_date")
    for m in re.finditer(r"\[сумма\]|\[сома\]", text):
        if re.search(r"компенсац|өтемақы", text):
            add(m, "equipment_comp")
        elif re.search(r"пробный урок|сынақ сабағы", st.get("prev", "") + st.get("prev2", "")):
            add(m, "trial_rate")
        else:
            add(m, "pay_amount")
    for pat, f in COMMON:
        for m in re.finditer(pat, text):
            if not any(a <= m.start() < b for a, b, _ in reps):
                add(m, f)
    reps.sort()
    return reps

TRE = re.compile(r"(<w:t(?: [^>]*)?>)(.*?)(</w:t>)", re.S)
PRE = re.compile(r"<w:p[ >].*?</w:p>", re.S)
from xml.sax.saxutils import escape, unescape

def apply_para(px, reps):
    parts = list(TRE.finditer(px))
    texts = [unescape(m.group(2)) for m in parts]
    spans, pos = [], 0
    for t in texts:
        spans.append((pos, pos + len(t))); pos += len(t)
    for a, b, new in reversed(reps):
        hit = [i for i, (s, e) in enumerate(spans) if s < e and not (e <= a or s >= b)]
        for k, i in enumerate(hit):
            s, e = spans[i]
            lo, hi = max(a, s) - s, min(b, e) - s
            texts[i] = texts[i][:lo] + (new if k == 0 else "") + texts[i][hi:]
    out, last = [], 0
    for m, t in zip(parts, texts):
        tag = m.group(1)
        if 'xml:space' not in tag:
            tag = tag[:-1] + ' xml:space="preserve">'
        out.append(px[last:m.start()]); out.append(tag + escape(t) + m.group(3)); last = m.end()
    out.append(px[last:])
    return "".join(out), "".join(texts)

def convert(src, dst, kind):
    zin = zipfile.ZipFile(src)
    xml = zin.read("word/document.xml").decode("utf-8")
    st = {"kind": kind}
    left = []
    def sub(m):
        px = m.group(0)
        text = "".join(unescape(t.group(2)) for t in TRE.finditer(px))
        reps = plan(text, st)
        st["prev2"] = st.get("prev", "")
        st["prev"] = text
        if reps:
            px, new = apply_para(px, reps)
        else:
            new = text
        left.extend(re.findall(r"\[[^\]]{1,80}\]", new))
        return px
    out = PRE.sub(sub, xml).encode("utf-8")
    zout = zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED)
    for i in zin.infolist():
        zout.writestr(i, out if i.filename == "word/document.xml" else zin.read(i.filename))
    zout.close()
    return left

CODES = [("ielts", "ielts"), ("носител", "native"), ("офис", "office"), ("методист", "methodist"), ("продаж", "sales"),
         ("видеограф", "video"), ("smm", "smm"), ("таргет", "target"), ("уборщ", "cleaner"), ("приказ", "order"),
         ("преподават", "teacher")]


if __name__ == "__main__":
    # python3 2026-12-26-hr-blanks-convert.py SRC_DIR DST_DIR: the school's .docx blanks (bracket placeholders) become
    # {{ field }} templates named <code>.docx for `python -m app.jobs hr-templates-preview|fix DST_DIR`.
    import os
    src_dir, dst_dir = sys.argv[1:3]
    os.makedirs(dst_dir, exist_ok=True)
    done = set()
    for name in sorted(os.listdir(src_dir)):
        if not name.lower().endswith(".docx") or name.startswith("~$"):
            continue
        low = name.lower()
        code = next((c for k, c in CODES if k in low), None)
        if code is None or code in done:
            print("пропущен:", name)
            continue
        done.add(code)
        left = convert(os.path.join(src_dir, name), os.path.join(dst_dir, code + ".docx"), "order" if code == "order" else "contract")
        print(f"{code}.docx <- {name}; осталось скобок: {len(left)}")
    print("готово:", len(done), "из 11")
