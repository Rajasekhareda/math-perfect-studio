import datetime
import io
import json
import os
import re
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

st.set_page_config(page_title="Math Perfect Worksheets", layout="wide")
st.title("Math Perfect — Practice Worksheet Generator (www.mathperfect.in)")
st.caption("Browse & download printable K–10 practice worksheets. Found a typo? Note the Question ID (QID) and report it below.")

# Works both locally (H:\MATH WEBSITE\MATH DATA SET1 or ./data) and when deployed to Hugging Face
BASE_DATA_DIRS = [
    r"H:\MATH WEBSITE\MATH DATA SET1",
    os.path.join(os.getcwd(), "data"),
]

GRADES = [
    "Class 3", "Class 4", "Class 5", "Class 6",
    "Class 7", "Class 8", "Class 9", "Class 10"
]

STATS_PATH = os.path.join(os.getcwd(), "data", "download_stats.json")
REPORTS_PATH = os.path.join(os.getcwd(), "data", "reported_issues.json")
os.makedirs(os.path.dirname(STATS_PATH), exist_ok=True)

def load_stats():
    if os.path.exists(STATS_PATH):
        try:
            with open(STATS_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"total_worksheets": 0, "total_questions_downloaded": 0, "by_grade": {}}

def record_download(grade, question_count, fmt):
    stats = load_stats()
    stats["total_worksheets"] = int(stats.get("total_worksheets", 0)) + 1
    stats["total_questions_downloaded"] = int(stats.get("total_questions_downloaded", 0)) + int(question_count)
    by_g = stats.setdefault("by_grade", {})
    by_g[grade] = int(by_g.get(grade, 0)) + int(question_count)
    stats["last_updated"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    stats["last_format"] = fmt
    with open(STATS_PATH, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)

def save_user_report(qid, grade, issue_text):
    reports = []
    if os.path.exists(REPORTS_PATH):
        try:
            with open(REPORTS_PATH, "r", encoding="utf-8") as f:
                reports = json.load(f)
        except Exception:
            reports = []
    reports.append({
        "qid": qid,
        "grade": grade,
        "issue": issue_text.strip(),
        "reported_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    with open(REPORTS_PATH, "w", encoding="utf-8") as f:
        json.dump(reports, f, indent=2, ensure_ascii=False)

@st.cache_data(ttl=120)
def load_grade_questions(grade):
    """Loads approved mathperfect_final questions first, then fills with staged questions without duplicates."""
    safe_g = re.sub(r"[^A-Za-z0-9_-]+", "_", grade)
    combined = []
    seen_q = set()

    candidate_files = []
    for root in BASE_DATA_DIRS:
        candidate_files.append((os.path.join(root, "mathperfect_final", f"{safe_g}_mathperfect.json"), True))
        candidate_files.append((os.path.join(root, "staged", f"bank_{safe_g}.json"), False))
        candidate_files.append((os.path.join(root, f"bank_{safe_g}.json"), False))

    for fpath, is_approved in candidate_files:
        if not os.path.exists(fpath):
            continue
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                rows = json.load(f)
            for r in rows:
                q_txt = str(r.get("q", "")).strip()
                if not q_txt or q_txt in seen_q:
                    continue
                seen_q.add(q_txt)
                item = dict(r)
                item["verified"] = True if is_approved else bool(r.get("verified", False))
                combined.append(item)
        except Exception:
            pass
    return combined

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
    fp.text = "www.mathperfect.in  |  Report question issues using QID"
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
        p_q.add_run(f"{item['q']}  [{item.get('qid', '')}]")

        for opt_line in item.get("options", []):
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
            r1 = p_ans.add_run(f"Q{idx} ({item.get('qid', '')}): ")
            r1.bold = True
            p_ans.add_run(item.get("a", ""))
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
        pdf.multi_cell(pdf.epw, 6, safe_latin(f"Q{idx}. {item['q']}  [{item.get('qid', '')}]"))
        for opt_line in item.get("options", []):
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
            pdf.multi_cell(pdf.epw, 6, safe_latin(f"Q{idx} ({item.get('qid', '')}): {item.get('a', '')}"))
            if item.get("solution"):
                pdf.set_x(pdf.l_margin + 6)
                pdf.multi_cell(pdf.epw - 6, 6, safe_latin(f"Solution: {item['solution']}"))
            pdf.ln(1)

    return bytes(pdf.output())

# --- Top Usage & Download Counter Banner ---
stats = load_stats()
m1, m2, m3 = st.columns(3)
m1.metric("Total Questions Downloaded", f"{stats.get('total_questions_downloaded', 0):,}")
m2.metric("Total Worksheets Generated", f"{stats.get('total_worksheets', 0):,}")
m3.metric("Portal", "www.mathperfect.in")

st.divider()

# --- User Filters ---
f1, f2, f3, f4 = st.columns([1.3, 1.5, 1.3, 1.4])
with f1:
    chosen_grade = st.selectbox("Select Grade", GRADES, index=3)

all_grade_qs = load_grade_questions(chosen_grade)
available_chapters = sorted({str(r.get("chapter", "Number System")) for r in all_grade_qs})

with f2:
    chap_choice = st.selectbox("Chapter", ["All"] + available_chapters)
with f3:
    lvl_choice = st.selectbox("Difficulty Level", ["All", "Foundation", "Standard", "HOTS / Olympiad"])
with f4:
    q_count = st.number_input("Questions in Worksheet", min_value=5, max_value=40, value=10, step=5)

k_col1, k_col2 = st.columns([2.5, 1.5])
with k_col1:
    search_kw = st.text_input("Search Topic or Keyword", placeholder="e.g. fraction, perimeter, ratio")
with k_col2:
    start_idx = st.number_input("Page Offset", min_value=0, max_value=max(len(all_grade_qs), 0), value=0, step=10)

matched = []
for row in all_grade_qs[start_idx:]:
    if chap_choice != "All" and row.get("chapter") != chap_choice:
        continue
    if lvl_choice != "All" and row.get("level") != lvl_choice:
        continue
    if search_kw and search_kw.lower() not in f"{row.get('q','')} {row.get('subtopic','')} {row.get('qid','')}".lower():
        continue
    matched.append(row)
    if len(matched) >= q_count:
        break

st.caption(f"Showing {len(matched)} of {len(all_grade_qs):,} available questions for **{chosen_grade}**.")

# --- Worksheet Header & User Selection ---
h_col1, h_col2, h_col3 = st.columns([3, 1.2, 1.5])
with h_col1:
    ws_heading = st.text_input("Worksheet Title", value=f"{chosen_grade} Mathematics Practice Worksheet")
with h_col2:
    include_ans = st.checkbox("Include Answer Key", value=True)
with h_col3:
    select_all = st.checkbox("Select All Shown", value=True)

chosen_for_download = []

for idx, item in enumerate(matched, 1):
    qid = item.get("qid", f"Q-{idx}")
    badge = "✅ Verified" if item.get("verified") else "🟡 Community Review"
    with st.container(border=True):
        c_chk, c_txt = st.columns([0.05, 0.95])
        with c_chk:
            picked = st.checkbox("Pick", value=select_all, key=f"u_pick_{qid}_{idx}", label_visibility="collapsed")
        with c_txt:
            st.markdown(
                f"**Q{idx}.** {qid} • {item.get('chapter', '')} • {item.get('subtopic', '')} • "
                f"{item.get('level', '')} • {badge}"
            )
            st.markdown(item.get("q", ""))
            for opt in item.get("options", []):
                st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;{opt}")

            with st.expander("Report an Error on This Question"):
                err_note = st.text_input(
                    "Describe the issue (e.g., typo in options or wrong answer)",
                    key=f"rep_txt_{qid}_{idx}"
                )
                if st.button("Submit Error Report", key=f"rep_btn_{qid}_{idx}"):
                    if err_note.strip():
                        save_user_report(qid, chosen_grade, err_note)
                        st.success(f"Reported {qid}! Admin can look up this exact QID to fix it.")
                    else:
                        st.warning("Please enter a short description of the error first.")

        if picked:
            chosen_for_download.append(item)

# --- Sidebar Download Panel with Live Question Count Tracking ---
st.sidebar.header("Download Worksheet")
st.sidebar.write(f"**Selected Questions:** {len(chosen_for_download)}")
st.sidebar.write(f"**Total Questions Downloaded (All Time):** {stats.get('total_questions_downloaded', 0):,}")

if chosen_for_download:
    if st.sidebar.button("Prepare Printable Word & PDF", width="stretch"):
        st.session_state["pub_docx"] = build_docx(chosen_for_download, ws_heading, include_ans)
        st.session_state["pub_pdf"] = build_pdf(chosen_for_download, ws_heading, include_ans)
        st.session_state["pub_count"] = len(chosen_for_download)
        st.session_state["pub_grade"] = chosen_grade

    if st.session_state.get("pub_docx") and st.session_state.get("pub_pdf"):
        cnt_ready = st.session_state.get("pub_count", len(chosen_for_download))
        grd_ready = st.session_state.get("pub_grade", chosen_grade)

        st.sidebar.download_button(
            label=f"Download Word (.docx) — {cnt_ready} Qs",
            data=st.session_state["pub_docx"],
            file_name=f"MathPerfect_{grd_ready.replace(' ', '_')}_Worksheet.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            on_click=record_download,
            args=(grd_ready, cnt_ready, "DOCX"),
            width="stretch"
        )
        st.sidebar.download_button(
            label=f"Download PDF (.pdf) — {cnt_ready} Qs",
            data=st.session_state["pub_pdf"],
            file_name=f"MathPerfect_{grd_ready.replace(' ', '_')}_Worksheet.pdf",
            mime="application/pdf",
            on_click=record_download,
            args=(grd_ready, cnt_ready, "PDF"),
            width="stretch"
        )
else:
    st.sidebar.info("Select at least one question to generate a worksheet.")
