import json, re
from pathlib import Path
import streamlit as st

st.set_page_config(page_title="Math Perfect Studio | www.mathperfect.in", page_icon="📐", layout="wide")
ROOT_DIR = Path(__file__).resolve().parent
SKIP_FILES = {"devcontainer.json", "visit_stats.json", "atlas.json", "download_stats.json", "reported_issues.json", "error_audit_report.json", "package.json", "package-lock.json"}

def normalize_grade(raw_grade, rel_path=""):
    text = f"{raw_grade} {rel_path}".strip()
    m = re.search(r"(?:grade|class|std|g|c)\s*[-_:]?\s*0*(1[0-2]|[1-9])\b", text, re.I)
    if m: return f"Grade {int(m.group(1))}"
    m2 = re.fullmatch(r"\s*0*(1[0-2]|[1-9])\s*", str(raw_grade).strip())
    if m2: return f"Grade {int(m2.group(1))}"
    return "All Grades"

def classify_tab(item, rel_lower):
    meta = " ".join(str(item.get(k, "")) for k in ("track", "portal", "source", "category", "exam", "level", "audit_note")).lower()
    if any(k in rel_lower for k in ("numina", "ai_approved_latest", "today_wip_questions")) or any(k in meta for k in ("apex", "numina", "numani", "iit", "jee", "eamcet")):
        return "Apex Olympiad"
    if "olympiad" in rel_lower or any(k in meta for k in ("olympiad", "olympic", "imo", "sof", "kangaroo", "amc")):
        return "General Olympic"
    return "Grade wise Math worksheets"

@st.cache_data(show_spinner=False)
def load_all_questions():
    questions, seen = [], set()
    skip_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__", "_archived_pages"}
    json_files = sorted(p for p in ROOT_DIR.rglob("*.json") if not any(part in skip_dirs for part in p.parts) and p.name.lower() not in SKIP_FILES)
    for jf in json_files:
        try:
            raw = json.loads(jf.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        items = raw if isinstance(raw, list) else (next((v for v in raw.values() if isinstance(v, list)), []) if isinstance(raw, dict) else [])
        rel_path = str(jf.relative_to(ROOT_DIR))
        rel_lower = rel_path.replace("\\", "/").lower()
        for idx, item in enumerate(items):
            if not isinstance(item, dict): continue
            q_text = str(item.get("q") or item.get("question_text") or item.get("cleaned_question_latex") or item.get("question") or "").strip()
            if not q_text: continue
            raw_grade = item.get("grade") or item.get("grade_level") or ""
            dedup = (q_text[:160].lower(), str(raw_grade))
            if dedup in seen: continue
            seen.add(dedup)
            qid = str(item.get("qid") or item.get("id") or f"{rel_path}:{idx}")
            grade = normalize_grade(raw_grade, rel_lower)
            chapter = str(item.get("chapter") or item.get("subject_topic") or item.get("topic") or "General Mathematics").strip()
            subtopic = str(item.get("subtopic") or item.get("topic") or chapter).strip()
            difficulty = str(item.get("level") or item.get("difficulty") or item.get("difficulty_level") or "Standard").strip().title()
            options = item.get("options") or item.get("cleaned_options") or []
            if isinstance(options, dict): options = [f"{k}: {v}" for k, v in options.items()]
            elif not isinstance(options, list): options = []
            answer = str(item.get("a") or item.get("answer") or item.get("verified_correct_answer") or "").strip()
            solution = str(item.get("solution") or item.get("concise_solution") or item.get("verbose_solution") or item.get("independent_derivation") or "").strip()
            questions.append({"id": qid, "category": classify_tab(item, rel_lower), "grade": grade, "chapter": chapter, "subtopic": subtopic, "difficulty": difficulty, "question": q_text, "options": options, "answer": answer, "solution": solution})
    return questions

def build_pdf_bytes(title, selected_items, include_solutions):
    import textwrap
    from fpdf import FPDF
    def clean(s):
        repl = {"\u00d7": "x", "\u00f7": "/", "\u2212": "-", "\u2013": "-", "\u2014": "-", "\u2264": "<=", "\u2265": ">=", "\u2260": "!=", "\u03c0": "pi", "\u221a": "sqrt", "\u00b2": "^2", "\u00b3": "^3", "\u00b0": " deg", "\u2019": chr(39), "\u2018": chr(39), "\u201c": chr(34), "\u201d": chr(34), "\u2022": "-"}
        for k, v in repl.items():
            s = s.replace(k, v)
        s = s.encode("latin-1", errors="replace").decode("latin-1")
        wrapped = []
        for line in s.splitlines() or [""]:
            wrapped.extend(textwrap.wrap(line, width=90, break_long_words=True) or [""])
        return chr(10).join(wrapped)
    pdf = FPDF()
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(pdf.epw, 10, clean(title)[:90], new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(pdf.epw, 7, "www.mathperfect.in  |  Name: ______________________   Date: ____________", new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.ln(4)
    for idx, q in enumerate(selected_items, 1):
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 11)
        g_txt, c_txt = q["grade"], q["chapter"]
        pdf.multi_cell(pdf.epw, 6, clean(f"Q{idx}. [{g_txt} | {c_txt}]"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "", 11)
        pdf.multi_cell(pdf.epw, 6, clean(q["question"]), new_x="LMARGIN", new_y="NEXT")
        for oi, opt in enumerate(q["options"]):
            lbl = chr(65 + oi) if oi < 26 else str(oi + 1)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, 6, clean(f"   ({lbl}) {opt}"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
    if include_solutions:
        pdf.add_page()
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(pdf.epw, 10, "Answer Key & Justified Solutions", new_x="LMARGIN", new_y="NEXT", align="C")
        pdf.ln(3)
        for idx, q in enumerate(selected_items, 1):
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Helvetica", "B", 10)
            ans_val = q["answer"] or "See solution"
            pdf.multi_cell(pdf.epw, 6, clean(f"Q{idx}. Answer: {ans_val}"), new_x="LMARGIN", new_y="NEXT")
            if q["solution"]:
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Helvetica", "", 10)
                sol_val = q["solution"]
                pdf.multi_cell(pdf.epw, 6, clean(f"Solution: {sol_val}"), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
    out = pdf.output()
    return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")

if "worksheet_cart" not in st.session_state:
    st.session_state.worksheet_cart = []

all_questions = load_all_questions()
st.title("Math Perfect Studio")
st.caption("www.mathperfect.in  |  Grade-Wise Curriculum Worksheets, General Olympic & Apex Olympiad")

tabs_list = ["Grade wise Math worksheets", "General Olympic", "Apex Olympiad"]
counts = {t: sum(1 for q in all_questions if q["category"] == t) for t in tabs_list}
m1, m2, m3, m4 = st.columns(4)
m1.metric("Total Verified Questions", f"{len(all_questions):,}")
m2.metric("1. Grade wise Math worksheets", f"{counts['Grade wise Math worksheets']:,}")
m3.metric("2. General Olympic", f"{counts['General Olympic']:,}")
m4.metric("3. Apex Olympiad", f"{counts['Apex Olympiad']:,}")

with st.sidebar:
    st.header("Worksheet Builder")
    cart = st.session_state.worksheet_cart
    st.metric("Selected Questions", len(cart))
    ws_title = st.text_input("Worksheet Title", value="Math Perfect Practice Worksheet")
    include_sol = st.checkbox("Include Answer Key & Solutions", value=True)
    if st.button("Clear Worksheet", use_container_width=True):
        st.session_state.worksheet_cart = []
        st.rerun()
    if cart:
        st.download_button("Download PDF Worksheet", data=build_pdf_bytes(ws_title, cart, include_sol), file_name="math_perfect_worksheet.pdf", mime="application/pdf", use_container_width=True, type="primary")
        st.divider()
        for i, item in enumerate(cart):
            g_lbl = item["grade"]
            q_prev = item["question"][:70]
            st.caption(f"**{i+1}.** [{g_lbl}] {q_prev}...")
            if st.button("Remove", key=f"rm_{i}_{item['id']}"):
                st.session_state.worksheet_cart.pop(i)
                st.rerun()
    else:
        st.info("Your worksheet is empty. Click **+ Add** or **Quick-Pick 5 Problems** in any tab.")

def render_tab(category_label, prefix):
    cat_items = [q for q in all_questions if q["category"] == category_label]
    grade_options = ["All Grades"] + [f"Grade {g}" for g in range(1, 13)]
    c1, c2, c3, c4 = st.columns([1.2, 1.6, 1.2, 2.0])
    sel_grade = c1.selectbox("Grade (1-12)", grade_options, key=f"{prefix}_grade")
    scoped = cat_items if sel_grade == "All Grades" else [q for q in cat_items if q["grade"] == sel_grade]
    chapters = ["All Chapters"] + sorted({q["chapter"] for q in scoped if q["chapter"]})
    sel_chapter = c2.selectbox("Chapter / Topic", chapters, key=f"{prefix}_chapter")
    if sel_chapter != "All Chapters":
        scoped = [q for q in scoped if q["chapter"] == sel_chapter]
    diffs = ["All Levels"] + sorted({q["difficulty"] for q in scoped if q["difficulty"]})
    sel_diff = c3.selectbox("Difficulty", diffs, key=f"{prefix}_diff")
    if sel_diff != "All Levels":
        scoped = [q for q in scoped if q["difficulty"] == sel_diff]
    kw = c4.text_input("Search Keyword", placeholder="Search topic, formula, or keyword...", key=f"{prefix}_kw").strip().lower()
    if kw:
        scoped = [q for q in scoped if kw in q["question"].lower() or kw in q["chapter"].lower() or kw in q["subtopic"].lower()]
    b1, b2, b3 = st.columns([2.3, 1.4, 1.3])
    b1.success(f"**{category_label}**: **{len(scoped):,}** matching questions (Total in tab: **{len(cat_items):,}**)")
    if b2.button("Quick-Pick 5 Problems", key=f"{prefix}_qp5", use_container_width=True):
        existing = {x["id"] for x in st.session_state.worksheet_cart}
        added = 0
        for q in scoped:
            if q["id"] not in existing:
                st.session_state.worksheet_cart.append(q)
                existing.add(q["id"])
                added += 1
                if added == 5: break
        st.rerun()
    per_page = b3.selectbox("Show", [15, 30, 50], key=f"{prefix}_pp")
    if not scoped:
        st.warning("No questions match this filter combination. Select All Grades or clear the search box.")
        return
    cart_ids = {x["id"] for x in st.session_state.worksheet_cart}
    for idx, q in enumerate(scoped[:per_page], 1):
        with st.container(border=True):
            hl, hr = st.columns([4.6, 1.0])
            hl.markdown(f"**#{idx}** | `{q['grade']}` | **{q['chapter']}** | _{q['difficulty']}_")
            added = q["id"] in cart_ids
            if hr.button("Added" if added else "+ Add", key=f"{prefix}_add_{idx}_{q['id']}", disabled=added, use_container_width=True):
                st.session_state.worksheet_cart.append(q)
                st.rerun()
            st.markdown(q["question"])
            if q["options"]:
                cols = st.columns(min(4, max(1, len(q["options"]))))
                for oi, opt in enumerate(q["options"]):
                    lbl = chr(65 + oi) if oi < 26 else str(oi + 1)
                    cols[oi % len(cols)].markdown(f"**({lbl})** {opt}")
            if q["answer"] or q["solution"]:
                with st.expander("View Answer & Solution"):
                    if q["answer"]: st.markdown(f"**Answer:** {q['answer']}")
                    if q["solution"]: st.markdown(f"**Solution:** {q['solution']}")

t1, t2, t3 = st.tabs(["1. Grade wise Math worksheets", "2. General Olympic", "3. Apex Olympiad"])
with t1: render_tab("Grade wise Math worksheets", "t_grade")
with t2: render_tab("General Olympic", "t_olympic")
with t3: render_tab("Apex Olympiad", "t_apex")
