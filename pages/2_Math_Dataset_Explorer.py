import glob
import hashlib
import io
import json
import os
import re
import urllib.request
import streamlit as st
try:
from docx import Document as _DocxDocument
DOCX_AVAILABLE = True
except ImportError:
_DocxDocument = None
DOCX_AVAILABLE = False

Document = _DocxDocument

def build_fallback_word_bytes(title: str, lines: list) -> bytes:
body_html = "".join(f"<p>{line}</p>" for line in lines)
doc_html = (
    "<html><head><meta charset='utf-8'></head>"
    f"<body><h2>{title}</h2>{body_html}</body></html>"
)
return doc_html.encode("utf-8")
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from fpdf import FPDF

st.set_page_config(page_title="Math Dataset Studio", layout="wide")
st.title("Math Perfect — Final Review, QID Lookup & Export (www.mathperfect.in)")

STAGING_DIR = r"H:\MATH WEBSITE\MATH DATA SET1"
FINAL_DIR = r"H:\MATH WEBSITE\MATH DATA SET1\mathperfect_final"
os.makedirs(STAGING_DIR, exist_ok=True)
os.makedirs(FINAL_DIR, exist_ok=True)

GRADES = [
    "Class 3", "Class 4", "Class 5", "Class 6",
    "Class 7", "Class 8", "Class 9", "Class 10"
]

CHAPTER_CODES = {
    "Number System": "NUM",
    "Fractions & Decimals": "FRC",
    "Ratio & Proportion": "RAT",
    "Percentage, Profit & Loss": "PCT",
    "Mensuration": "MEN",
    "Algebra & Equations": "ALG",
    "Geometry": "GEO",
    "Data Handling": "DAT",
    "Custom...": "GEN",
}

BASE_CHAPTER_SUBTOPICS = {
    "Number System": ["Place Value & Rounding", "Factors, LCM & HCF", "Integers & Number Line", "Exponents & Powers", "Custom..."],
    "Fractions & Decimals": ["Equivalent & Comparing", "Addition & Subtraction", "Multiplication & Division", "Decimal Conversions", "Custom..."],
    "Ratio & Proportion": ["Unit Rate & Ratios", "Direct & Inverse Proportion", "Unitary Method", "Custom..."],
    "Percentage, Profit & Loss": ["Percentages & Fractions", "Cost Price, Selling Price & %", "Simple Interest & Discounts", "Custom..."],
    "Mensuration": ["Perimeter & Area", "Surface Area & Volume", "Unit Conversions", "Custom..."],
    "Algebra & Equations": ["Expressions & Simplification", "Linear Equations", "Factorization & Identities", "Custom..."],
    "Geometry": ["Lines, Angles & Triangles", "Circles & Polygons", "Coordinate & Congruence", "Custom..."],
    "Data Handling": ["Mean, Median & Mode", "Probability & Tally", "Charts & Graphs", "Custom..."],
    "Custom...": ["Custom..."]
}

LEVELS = ["Foundation", "Standard", "HOTS / Olympiad"]
BLOOM_LEVELS = ["Remember", "Understand", "Apply", "Analyze", "Evaluate"]
Q_TYPES = ["MCQ", "Short Answer", "Fill in the Blank", "Word Problem"]

DATASETS = {
    "Staged Grade Banks (Final Review)": {"type": "staged_bank", "default_grade": "Class 6"},
    "MathPerfect Final Approved Bank": {"type": "final_bank", "default_grade": "Class 6"},
    "Ages 8–11 MCQs (Elementary Math — 378 Qs)": {
        "url": "https://datasets-server.huggingface.co/rows?dataset=cais%2Fmmlu&config=elementary_mathematics&split=test&offset=0&length=100",
        "type": "mmlu",
        "default_grade": "Class 4"
    },
    "Ages 12–15 MCQs (High School Math — 270 Qs)": {
        "url": "https://datasets-server.huggingface.co/rows?dataset=cais%2Fmmlu&config=high_school_mathematics&split=test&offset=0&length=100",
        "type": "mmlu",
        "default_grade": "Class 8"
    },
    "Ages 8–14 Word Problems (GSM8K — 7,473 Qs)": {
        "url": "https://datasets-server.huggingface.co/rows?dataset=openai%2Fgsm8k&config=main&split=train&offset=0&length=100",
        "type": "gsm8k",
        "default_grade": "Class 5"
    },
    "Ages 11–15 Competition MCQs (MATH-QA — 29,837 Qs)": {
        "url": "https://datasets-server.huggingface.co/rows?dataset=regisss%2Fmath_qa&config=default&split=train&offset=0&length=100",
        "type": "math_qa",
        "default_grade": "Class 7"
    }
}

PROOF_KEYWORDS = [
    "prove that", "show that", "theorem", "lemma", "corollary",
    "qed", "\\begin{proof}", "integral", "derivative", "eigenvalue"
]

if "hidden_qids" not in st.session_state:
    st.session_state.hidden_qids = set()

def make_stable_qid(grade, chapter, q_text):
    g_match = re.search(r"(\d+)", str(grade))
    g_code = f"G{int(g_match.group(1)):02d}" if g_match else "G00"
    c_code = CHAPTER_CODES.get(chapter, re.sub(r"[^A-Z]", "", str(chapter).upper())[:3] or "GEN")
    digest = hashlib.md5(str(q_text).strip().encode("utf-8")).hexdigest()[:6].upper()
    return f"MP-{g_code}-{c_code}-{digest}"

@st.cache_data(ttl=120)
def load_json_cached(file_path, mtime):
    """Caches parsed JSON by file modification time so disk reads happen only when a file changes."""
    if not file_path or not os.path.exists(file_path):
        return []
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []

def read_bank_fast(file_path):
    if not file_path or not os.path.exists(file_path):
        return []
    return load_json_cached(file_path, os.path.getmtime(file_path))

@st.cache_data(ttl=120)
def build_summary_and_indexes(state_token):
    """Single-pass cached scan across all 16 JSON files for report, custom chapters, and approved QIDs."""
    grade_report = []
    total_staged = 0
    total_approved = 0
    approved_qs = set()
    approved_qids = set()
    custom_chapters = set()

    for g in GRADES:
        safe_g = re.sub(r"[^A-Za-z0-9_-]+", "_", g)
        staged_path = os.path.join(STAGING_DIR, f"bank_{safe_g}.json")
        final_path = os.path.join(FINAL_DIR, f"{safe_g}_mathperfect.json")

        s_rows = read_bank_fast(staged_path)
        f_rows = read_bank_fast(final_path)

        for r in s_rows:
            ch = str(r.get("chapter", "")).strip()
            if ch and ch not in BASE_CHAPTER_SUBTOPICS:
                custom_chapters.add(ch)

        for r in f_rows:
            ch = str(r.get("chapter", "")).strip()
            if ch and ch not in BASE_CHAPTER_SUBTOPICS:
                custom_chapters.add(ch)
            q_txt = str(r.get("q", "")).strip()
            if q_txt:
                approved_qs.add(q_txt)
            if r.get("qid"):
                approved_qids.add(str(r["qid"]).strip())

        s_cnt = len(s_rows)
        a_cnt = len(f_rows)
        pct = round((a_cnt / s_cnt) * 100, 1) if s_cnt else (100.0 if a_cnt else 0.0)
        total_staged += s_cnt
        total_approved += a_cnt

        grade_report.append({
            "Grade": g,
            "Staged Qs": s_cnt,
            "Approved (mathperfect.in)": a_cnt,
            "Pending Review": max(s_cnt - a_cnt, 0),
            "Approval %": f"{pct}%",
            "Final Location": f"mathperfect_final\\{safe_g}_mathperfect.json"
        })

    base_no_custom = [c for c in BASE_CHAPTER_SUBTOPICS.keys() if c != "Custom..."]
    chapters = base_no_custom + sorted(custom_chapters) + ["Custom..."]
    return grade_report, total_staged, total_approved, approved_qs, approved_qids, chapters

def get_folder_state_token():
    tokens = []
    for folder in (STAGING_DIR, FINAL_DIR):
        for p in sorted(glob.glob(os.path.join(folder, "*.json"))):
            try:
                tokens.append((p, os.path.getmtime(p)))
            except Exception:
                pass
    return tuple(tokens)

def find_by_qid_across_all_banks(target_qid):
    needle = target_qid.strip().upper()
    if not needle:
        return []
    matches = []
    seen_q = set()
    search_files = sorted(glob.glob(os.path.join(FINAL_DIR, "*_mathperfect.json"))) + \
                   sorted(glob.glob(os.path.join(STAGING_DIR, "bank_*.json")))

    for fpath in search_files:
        is_final = FINAL_DIR in os.path.abspath(fpath)
        rows = read_bank_fast(fpath)
        for r in rows:
            q_txt = str(r.get("q", "")).strip()
            qid = str(r.get("qid") or make_stable_qid(r.get("grade", "Class 6"), r.get("chapter", "Number System"), q_txt)).upper()
            if needle in qid and q_txt not in seen_q:
                seen_q.add(q_txt)
                matches.append({
                    "qid": qid,
                    "grade": r.get("grade", "Class 6"),
                    "chapter": r.get("chapter", "Number System"),
                    "subtopic": r.get("subtopic", "Place Value & Rounding"),
                    "level": r.get("level", "Standard"),
                    "bloom": r.get("bloom", "Apply"),
                    "question_type": r.get("question_type", "MCQ" if r.get("options") else "Short Answer"),
                    "q": q_txt,
                    "options": r.get("options", []),
                    "a": str(r.get("a", "")).strip(),
                    "solution": str(r.get("solution", "")).strip(),
                    "verified": True if is_final else bool(r.get("verified", False)),
                    "source_file": fpath
                })
                if len(matches) >= 25:
                    return matches
    return matches

def remove_from_file_by_qid_or_q(file_path, target_qid=None, target_q=None):
    if not file_path or not os.path.exists(file_path):
        return 0
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            rows = json.load(f)
        before = len(rows)
        kept = [
            r for r in rows
            if not ((target_qid and str(r.get("qid", "")).strip() == target_qid.strip()) or
                    (target_q and str(r.get("q", "")).strip() == target_q.strip()))
        ]
        if len(kept) != before:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(kept, f, indent=2, ensure_ascii=False)
        return before - len(kept)
    except Exception:
        return 0

def sync_staging_record(new_item, old_grade=None, old_qid=None, old_q=None):
    if old_grade and old_grade != new_item["grade"]:
        old_safe = re.sub(r"[^A-Za-z0-9_-]+", "_", old_grade)
        remove_from_file_by_qid_or_q(os.path.join(STAGING_DIR, f"bank_{old_safe}.json"), target_qid=old_qid, target_q=old_q)

    new_safe = re.sub(r"[^A-Za-z0-9_-]+", "_", new_item["grade"])
    new_staged_path = os.path.join(STAGING_DIR, f"bank_{new_safe}.json")
    if not os.path.exists(new_staged_path):
        return

    try:
        with open(new_staged_path, "r", encoding="utf-8") as f:
            rows = json.load(f)
        updated = False
        for i, r in enumerate(rows):
            rq = str(r.get("q", "")).strip()
            rqid = str(r.get("qid", "")).strip()
            if (old_qid and rqid == old_qid) or (old_q and rq == old_q.strip()) or (rq == new_item["q"].strip()):
                rows[i] = dict(new_item)
                updated = True
                break
        if not updated and old_grade and old_grade != new_item["grade"]:
            rows.append(dict(new_item))
            updated = True
        if updated:
            with open(new_staged_path, "w", encoding="utf-8") as f:
                json.dump(rows, f, indent=2, ensure_ascii=False)
    except Exception:
        pass

def approve_and_save_single(item, old_grade=None, old_qid=None, old_q=None):
    os.makedirs(FINAL_DIR, exist_ok=True)
    if old_grade and old_grade != item["grade"]:
        old_safe = re.sub(r"[^A-Za-z0-9_-]+", "_", old_grade)
        remove_from_file_by_qid_or_q(os.path.join(FINAL_DIR, f"{old_safe}_mathperfect.json"), target_qid=old_qid, target_q=old_q)

    safe_grade = re.sub(r"[^A-Za-z0-9_-]+", "_", item["grade"])
    final_path = os.path.join(FINAL_DIR, f"{safe_grade}_mathperfect.json")

    existing = []
    if os.path.exists(final_path):
        try:
            with open(final_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            existing = []

    approved_item = dict(item)
    approved_item["qid"] = make_stable_qid(approved_item["grade"], approved_item["chapter"], approved_item["q"])
    approved_item["verified"] = True
    approved_item["portal"] = "www.mathperfect.in"
    approved_item.setdefault("solution", "")

    replaced = False
    for i, r in enumerate(existing):
        rq = str(r.get("q", "")).strip()
        rqid = str(r.get("qid", "")).strip()
        if (old_qid and rqid == old_qid) or (old_q and rq == old_q.strip()) or (rq == approved_item["q"].strip()):
            existing[i] = approved_item
            replaced = True
            break
    if not replaced:
        existing.append(approved_item)

    with open(final_path, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)

    sync_staging_record(approved_item, old_grade=old_grade, old_qid=old_qid, old_q=old_q)
    st.cache_data.clear()
    return final_path, len(existing), approved_item["qid"]

def save_selected_to_final(items):
    saved_msgs = []
    grouped = {}
    for it in items:
        grouped.setdefault(it["grade"], []).append(it)
    for g, g_items in grouped.items():
        total = 0
        fname = ""
        for it in g_items:
            p, total, _ = approve_and_save_single(it)
            fname = os.path.basename(p)
        saved_msgs.append(f"{g}: {total} total in {fname}")
    return saved_msgs

def parse_vertical_options(raw_opts):
    if not raw_opts:
        return []
    parts = re.split(r"(?:,\s*)?\b([a-eA-E])\s*\)", str(raw_opts))
    formatted = []
    for i in range(1, len(parts) - 1, 2):
        letter = parts[i].upper()
        val = parts[i + 1].strip().rstrip(",").strip()
        if val:
            formatted.append(f"({letter}) {val}")
    return formatted if formatted else [str(raw_opts)]

def is_school_level(q_text, a_text, filter_proofs):
    if len(q_text) < 8:
        return False
    if filter_proofs:
        combined = f"{q_text} {a_text}".lower()
        if any(bad in combined for bad in PROOF_KEYWORDS):
            return False
    return True

def build_docx(selected_items, title_text, include_answers):
    doc = Document()
    header = doc.sections[0].header
    hp = header.paragraphs[0]
    hp.text = "Math Perfect Education | Practice Worksheet"
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hp.runs[0].font.size = Pt(9)
    hp.runs[0].font.color.rgb = RGBColor(100, 100, 100)

    footer = doc.sections[0].footer
    fp = footer.paragraphs[0]
    fp.text = "www.mathperfect.in"
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.runs[0].font.size = Pt(9)
    fp.runs[0].font.color.rgb = RGBColor(100, 100, 100)

    h = doc.add_heading(title_text, level=1)
    h.alignment = WD_ALIGN_PARAGRAPH.LEFT
    doc.add_paragraph("Name: ___________________________    Class: _______    Date: ____________\n")

    for idx, item in enumerate(selected_items, 1):
        p_q = doc.add_paragraph()
        p_q.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run_num = p_q.add_run(f"Q{idx}. ")
        run_num.bold = True
        p_q.add_run(item["q"])

        for opt_line in item["options"]:
            if opt_line.strip():
                p_opt = doc.add_paragraph(opt_line.strip())
                p_opt.paragraph_format.left_indent = Pt(24)
                p_opt.paragraph_format.space_after = Pt(2)

    if include_answers:
        doc.add_page_break()
        doc.add_heading("Answer Key", level=2)
        for idx, item in enumerate(selected_items, 1):
            p_ans = doc.add_paragraph()
            p_ans.alignment = WD_ALIGN_PARAGRAPH.LEFT
            r1 = p_ans.add_run(f"Q{idx}: ")
            r1.bold = True
            p_ans.add_run(item["a"])
            if item.get("solution"):
                p_sol = doc.add_paragraph(f"Solution: {item['solution']}")
                p_sol.paragraph_format.left_indent = Pt(18)

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()

class MathPerfectPDF(FPDF):
    def header(self):
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(110, 110, 110)
        self.cell(0, 6, "Math Perfect Education", align="R", new_x="LMARGIN", new_y="NEXT")

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 9)
        self.set_text_color(100, 100, 100)
        self.cell(0, 10, f"www.mathperfect.in  |  Page {self.page_no()}", align="C")

def safe_latin(text):
    replacements = {
        "\u2212": "-", "\u2013": "-", "\u2014": "-",
        "\u00d7": "x", "\u00f7": "/", "\u2264": "<=", "\u2265": ">=",
        "\u2260": "!=", "\u03c0": "pi", "\u221a": "sqrt", "\u00b2": "^2", "\u00b3": "^3",
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'
    }
    s = str(text)
    for k, v in replacements.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")

def build_pdf(selected_items, title_text, include_answers):
    pdf = MathPerfectPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "B", 15)
    pdf.multi_cell(pdf.epw, 9, safe_latin(title_text))
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(pdf.epw, 7, "Name: _________________________   Class: _______   Date: ____________")
    pdf.ln(4)

    for idx, item in enumerate(selected_items, 1):
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "", 11)
        pdf.multi_cell(pdf.epw, 6, safe_latin(f"Q{idx}. {item['q']}"))
        for opt_line in item["options"]:
            if opt_line.strip():
                pdf.set_x(pdf.l_margin + 8)
                pdf.multi_cell(pdf.epw - 8, 6, safe_latin(opt_line.strip()))
        pdf.ln(3)

    if include_answers:
        pdf.add_page()
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 13)
        pdf.multi_cell(pdf.epw, 9, "Answer Key")
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 11)
        for idx, item in enumerate(selected_items, 1):
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, 6, safe_latin(f"Q{idx}: {item['a']}"))
            if item.get("solution"):
                pdf.set_x(pdf.l_margin + 6)
                pdf.multi_cell(pdf.epw - 6, 6, safe_latin(f"Solution: {item['solution']}"))
            pdf.ln(1)

    return bytes(pdf.output())

# Single cached pass for report, chapters, and approved lookup
grade_report, total_staged, total_approved, approved_q_set, approved_qid_set, CHAPTERS = build_summary_and_indexes(
    get_folder_state_token()
)
overall_pct = round((total_approved / total_staged) * 100, 1) if total_staged else 0.0

with st.container(border=True):
    st.subheader(f"Work Status & All-Grades Report — {overall_pct}% Complete ({total_approved:,} / {total_staged:,})")
    bar_c, stat_c1, stat_c2 = st.columns([2.5, 1, 1])
    with bar_c:
        st.progress(min(overall_pct / 100.0, 1.0))
        st.caption(f"**{overall_pct}%** approved into mathperfect_final ({total_approved:,} approved / {total_staged:,} staged)")
    with stat_c1:
        st.metric("Staged Qs", f"{total_staged:,}")
    with stat_c2:
        st.metric("Approved Qs", f"{total_approved:,}")

    st.dataframe(grade_report, width="stretch", hide_index=True)

if st.session_state.get("last_commit_msg"):
    st.success(st.session_state["last_commit_msg"])

if st.session_state.get("last_commit_msg"):
    st.success(st.session_state["last_commit_msg"])

# --- Direct Question ID (QID) Error-Report Lookup Bar ---
qid_search = st.text_input(
    "Quick Find by Question ID (QID) — searches across ALL Grades",
    placeholder="Paste exact or partial QID e.g. MP-G06-FRC-A1B2C3"
)

# --- Top Source & Filter Controls ---
col1, col2, col3, col4 = st.columns([2.4, 1, 1, 1.6])
with col1:
    source_choice = st.selectbox("Select Source", list(DATASETS.keys()))
with col2:
    offset = st.number_input("Start / Offset", min_value=0, max_value=29000, value=0, step=10)
with col3:
    limit = st.number_input("Show Count", min_value=5, max_value=50, value=10, step=5)
with col4:
    keyword = st.text_input("Search Keyword", placeholder="e.g. fraction, angle, area")

ds_info = DATASETS[source_choice]
ds_type = ds_info["type"]
default_grade = ds_info["default_grade"]

filtered = []
active_file_path = None

if qid_search.strip():
    filtered = find_by_qid_across_all_banks(qid_search)
    st.info(f"QID Lookup Mode: showing {len(filtered)} matching question(s) across all grade banks for {qid_search.strip()}.")
elif ds_type in ("staged_bank", "final_bank"):
    f_col1, f_col2, f_col3, f_col4 = st.columns([1.4, 1.4, 1.3, 1.5])
    with f_col1:
        chosen_grade = st.selectbox("Grade", GRADES, index=2)
    with f_col2:
        chap_filter = st.selectbox("Filter Chapter", ["All"] + CHAPTERS)
    with f_col3:
        lvl_filter = st.selectbox("Filter Level", ["All"] + LEVELS)
    with f_col4:
        status_filter = st.selectbox(
            "Approval Filter",
            ["All (Green & Red)", "Not Approved Only", "Approved Only"]
        )

    safe_g = re.sub(r"[^A-Za-z0-9_-]+", "_", chosen_grade)
    if ds_type == "staged_bank":
        active_file_path = os.path.join(STAGING_DIR, f"bank_{safe_g}.json")
    else:
        active_file_path = os.path.join(FINAL_DIR, f"{safe_g}_mathperfect.json")

    bank_rows = read_bank_fast(active_file_path)
    sliced = bank_rows[offset : offset + 150]

    for row in sliced:
        q = str(row.get("q", "")).strip()
        g = row.get("grade", chosen_grade)
        ch = row.get("chapter", "Number System")
        qid = row.get("qid") or make_stable_qid(g, ch, q)
        if qid in st.session_state.hidden_qids:
            continue

        is_approved = (
            ds_type == "final_bank"
            or bool(row.get("verified", False))
            or (q in approved_q_set)
            or (qid in approved_qid_set)
        )

        if status_filter == "Not Approved Only" and is_approved:
            continue
        if status_filter == "Approved Only" and not is_approved:
            continue

        opts = row.get("options", [])
        a = str(row.get("a", "")).strip()
        sol = str(row.get("solution", "")).strip()
        sub = row.get("subtopic", "Place Value & Rounding")
        lvl = row.get("level", "Standard")
        blm = row.get("bloom", "Apply")
        qt = row.get("question_type", "MCQ" if opts else "Short Answer")

        if chap_filter != "All" and ch != chap_filter:
            continue
        if lvl_filter != "All" and lvl != lvl_filter:
            continue
        if keyword and keyword.lower() not in f"{qid} {q} {ch} {sub} {lvl} {blm} {qt} {a}".lower():
            continue

        filtered.append({
            "qid": qid, "grade": g, "chapter": ch, "subtopic": sub,
            "level": lvl, "bloom": blm, "question_type": qt,
            "q": q, "options": opts, "a": a, "solution": sol,
            "verified": is_approved, "source_file": active_file_path
        })
        if len(filtered) >= limit:
            break
else:
    filter_proofs = st.checkbox("Hide college/proof questions", value=True)
    url = ds_info["url"].replace("offset=0", f"offset={offset}")

    @st.cache_data(ttl=600)
    def fetch_rows(api_url):
        req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    try:
        data = fetch_rows(url)
    except Exception as e:
        st.error(f"Could not fetch this dataset ({e}).")
        st.stop()

    raw_rows = data.get("rows", [])
    letters = ["A", "B", "C", "D"]

    for row_wrap in raw_rows:
        row = row_wrap.get("row", {})
        if ds_type == "mmlu":
            q = str(row.get("question", "")).strip()
            choices = row.get("choices", [])
            opts = [f"({letters[i]}) {choices[i]}" for i in range(min(len(choices), 4))]
            ans_idx = row.get("answer", 0)
            ans_letter = letters[ans_idx] if isinstance(ans_idx, int) and ans_idx < 4 else str(ans_idx)
            ans_val = choices[ans_idx] if isinstance(ans_idx, int) and ans_idx < len(choices) else ""
            a = f"({ans_letter}) {ans_val}"
            qt_def = "MCQ"
        elif ds_type == "math_qa":
            q = str(row.get("Problem", "")).strip()
            opts = parse_vertical_options(row.get("options", ""))
            correct = str(row.get("correct", "")).upper()
            a = f"({correct})"
            qt_def = "MCQ"
        else:
            q = str(row.get("question", "")).strip()
            opts = []
            full_a = str(row.get("answer", ""))
            a = full_a.split("####")[-1].strip() if "####" in full_a else full_a
            qt_def = "Word Problem"

        if not is_school_level(q, a, filter_proofs):
            continue
        if keyword and keyword.lower() not in q.lower():
            continue

        qid = make_stable_qid(default_grade, "Number System", q)
        if qid in st.session_state.hidden_qids:
            continue
        is_approved = (q in approved_q_set) or (qid in approved_qid_set)
        filtered.append({
            "qid": qid,
            "grade": default_grade,
            "chapter": "Number System",
            "subtopic": "Place Value & Rounding",
            "level": "Standard",
            "bloom": "Apply",
            "question_type": qt_def,
            "q": q,
            "options": opts,
            "a": a,
            "solution": "",
            "verified": is_approved,
            "source_file": None
        })
        if len(filtered) >= limit:
            break

st.divider()

exp_col1, exp_col2, exp_col3 = st.columns([3, 1.2, 1.8])
with exp_col1:
    ws_title = st.text_input("Worksheet Heading", value="Math Perfect Practice Worksheet")
with exp_col2:
    include_ans = st.checkbox("Include Answer Key", value=True)
with exp_col3:
    select_all = st.checkbox("Select All Visible Questions", value=True)

selected_questions = []

for idx, entry in enumerate(filtered, 1):
    uid = f"{ds_type}_{offset}_{idx}_{entry['qid']}"
    is_app = bool(entry.get("verified"))
    status_badge = "✅ :green[**APPROVED**]" if is_app else "🔴 :red[**NOT APPROVED**]"
    has_sol = " | 📝 Has Solution" if entry.get("solution") else ""

    with st.container(border=True):
        top_chk, top_meta, top_app, top_del = st.columns([0.04, 0.72, 0.13, 0.11])
        with top_chk:
            picked = st.checkbox("Select", value=select_all, key=f"pick_{uid}", label_visibility="collapsed")
        with top_meta:
            st.markdown(
                f"{status_badge} | **{idx}.** **{entry['qid']}** | "
                f"**Grade:** {entry['grade']} | "
                f"**Chapter:** {entry['chapter']} | "
                f"**Subtopic:** {entry['subtopic']} | "
                f"**Level:** {entry['level']} | "
                f"**Bloom:** {entry['bloom']} | "
                f"**Type:** {entry['question_type']}{has_sol}"
            )
        with top_app:
            approve_btn_label = "Update Saved" if is_app else "Approve & Save"
            approve_clicked = st.button(approve_btn_label, key=f"app_{uid}", width="stretch")
        with top_del:
            delete_clicked = st.button("Delete", key=f"del_{uid}", width="stretch")

        st.markdown(entry["q"])
        if entry["options"]:
            for opt in entry["options"]:
                st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;{opt}")
        st.caption(f"Answer: {entry['a']}")
        if entry.get("solution"):
            st.caption(f"Solution: {entry['solution']}")

        with st.expander("Edit Parameters, Question, Options, Answer & Optional Solution"):
            p1, p2, p3 = st.columns(3)
            with p1:
                g_idx = GRADES.index(entry["grade"]) if entry["grade"] in GRADES else 2
                grade_val = st.selectbox("Grade", GRADES, index=g_idx, key=f"gr_{uid}")
            with p2:
                card_chapters = list(CHAPTERS)
                if entry["chapter"] and entry["chapter"] not in card_chapters:
                    card_chapters.insert(-1, entry["chapter"])
                c_idx = card_chapters.index(entry["chapter"]) if entry["chapter"] in card_chapters else 0
                selected_chap = st.selectbox("Chapter", card_chapters, index=c_idx, key=f"ch_{uid}")
                if selected_chap == "Custom...":
                    custom_ch_input = st.text_input("Type New Chapter Name", value="", placeholder="e.g. Trigonometry", key=f"ch_txt_{uid}")
                    chap_val = custom_ch_input.strip() if custom_ch_input.strip() else "General Math"
                else:
                    chap_val = selected_chap
            with p3:
                sub_options = list(BASE_CHAPTER_SUBTOPICS.get(chap_val, ["Custom..."]))
                if entry["subtopic"] and entry["subtopic"] not in sub_options:
                    sub_options.insert(0, entry["subtopic"])
                s_idx = sub_options.index(entry["subtopic"]) if entry["subtopic"] in sub_options else 0
                selected_sub = st.selectbox("Subtopic", sub_options, index=s_idx, key=f"sub_{uid}")
                if selected_sub == "Custom...":
                    custom_sub_input = st.text_input("Type New Subtopic Name", value="", placeholder="e.g. Heights & Distances", key=f"sub_txt_{uid}")
                    sub_val = custom_sub_input.strip() if custom_sub_input.strip() else "General"
                else:
                    sub_val = selected_sub

            p4, p5, p6 = st.columns(3)
            with p4:
                l_idx = LEVELS.index(entry["level"]) if entry["level"] in LEVELS else 1
                level_val = st.selectbox("Level", LEVELS, index=l_idx, key=f"lvl_{uid}")
            with p5:
                b_idx = BLOOM_LEVELS.index(entry["bloom"]) if entry["bloom"] in BLOOM_LEVELS else 2
                bloom_val = st.selectbox("Bloom's Level", BLOOM_LEVELS, index=b_idx, key=f"blm_{uid}")
            with p6:
                qt_idx = Q_TYPES.index(entry["question_type"]) if entry["question_type"] in Q_TYPES else 0
                qtype_val = st.selectbox("Question Type", Q_TYPES, index=qt_idx, key=f"qt_{uid}")

            edited_q = st.text_area("Question Text", value=entry["q"], key=f"eq_{uid}", height=75)
            edited_opts_str = st.text_area(
                "MCQ Options (one per line)",
                value="\n".join(entry["options"]),
                key=f"eo_{uid}",
                height=90
            )
            edited_a = st.text_input("Answer", value=entry["a"], key=f"ea_{uid}")
            edited_sol = st.text_area(
                "Solution / Step-by-Step Explanation (Optional — leave blank or update anytime)",
                value=entry.get("solution", ""),
                key=f"esol_{uid}",
                height=75
            )

        current_item = {
            "qid": make_stable_qid(grade_val, chap_val, edited_q.strip()),
            "grade": grade_val,
            "chapter": chap_val,
            "subtopic": sub_val,
            "level": level_val,
            "bloom": bloom_val,
            "question_type": qtype_val,
            "portal": "www.mathperfect.in",
            "q": edited_q.strip(),
            "options": [line.strip() for line in edited_opts_str.splitlines() if line.strip()],
            "a": edited_a.strip(),
            "solution": edited_sol.strip(),
            "verified": True
        }

        if approve_clicked:
            dest_file, total_in_dest, new_qid = approve_and_save_single(
                current_item,
                old_grade=entry["grade"],
                old_qid=entry["qid"],
                old_q=entry["q"]
            )
            st.session_state["last_commit_msg"] = (
                f"Committed {new_qid} ({current_item['grade']} | {current_item['chapter']}) "
                f"to {dest_file} — Total in grade file: {total_in_dest} Qs"
            )
            st.rerun()

        if delete_clicked:
            target_file = entry.get("source_file") or active_file_path
            if target_file:
                remove_from_file_by_qid_or_q(target_file, target_qid=entry["qid"], target_q=entry["q"])
            st.cache_data.clear()
            st.session_state.hidden_qids.add(entry["qid"])
            st.rerun()

        if picked:
            selected_questions.append(current_item)

st.sidebar.header("MathPerfect Final Bank & Export")
st.sidebar.caption(f"Final Folder: {FINAL_DIR}")
st.sidebar.write(f"**Selected Questions:** {len(selected_questions)}")

if selected_questions:
    if st.sidebar.button("Approve & Save Selected to mathperfect_final", width="stretch"):
        msgs = save_selected_to_final(selected_questions)
        for m in msgs:
            st.sidebar.success(m)
        st.rerun()

    # Lazy generation: only build Word/PDF bytes when user clicks "Prepare Word & PDF Export"
    if st.sidebar.button("Prepare Word (.docx) & PDF Export", width="stretch"):
        st.session_state["ready_docx"] = build_docx(selected_questions, ws_title, include_ans)
        st.session_state["ready_pdf"] = build_pdf(selected_questions, ws_title, include_ans)

    if st.session_state.get("ready_docx") and st.session_state.get("ready_pdf"):
        st.sidebar.download_button(
            label="Download Word (.docx)",
            data=st.session_state["ready_docx"],
            file_name="Math_Perfect_Worksheet.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            width="stretch"
        )
        st.sidebar.download_button(
            label="Download PDF (.pdf)",
            data=st.session_state["ready_pdf"],
            file_name="Math_Perfect_Worksheet.pdf",
            mime="application/pdf",
            width="stretch"
        )
else:
    st.sidebar.info("Check at least one question to approve or export.")


