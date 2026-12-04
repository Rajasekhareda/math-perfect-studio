from math_pdf_helper import inject_math_css, format_math_web, format_math_pdf
import streamlit as st

def is_english_ascii(text):
    if not isinstance(text, str):
        return False
    # Block Cyrillic, Chinese, or any non-ASCII script
    return all(ord(ch) < 128 for ch in text)

import pandas as pd
import os
import random
from datetime import datetime
from playwright.sync_api import sync_playwright

st.set_page_config(
    page_title="Math Perfect Education â€” Worksheet Studio",
    page_icon="ðŸ†",
    layout="wide"
)
inject_math_css()

BASE_DIR = "."
SAVE_DIR = os.path.join(BASE_DIR, "worksheets")
os.makedirs(SAVE_DIR, exist_ok=True)

# Cinematic & Glossy CSS Theme
st.markdown("""
<style>
    .stApp {
        background: linear-gradient(135deg, #0b1120 0%, #111827 50%, #1e1b4b 100%);
        color: #f8fafc;
    }
    .hero-banner {
        background: linear-gradient(120deg, #1e3a8a 0%, #4338ca 45%, #7c3aed 100%);
        border: 1px solid rgba(255, 255, 255, 0.18);
        border-radius: 16px;
        padding: 22px 28px;
        margin-bottom: 20px;
        box-shadow: 0 12px 32px rgba(67, 56, 202, 0.35);
    }
    .hero-title { font-size: 1.95rem; font-weight: 800; color: #ffffff; margin: 0; letter-spacing: -0.5px; }
    .hero-sub { font-size: 1rem; color: #e0e7ff; margin-top: 4px; }
    .quote-pill {
        display: inline-block; margin-top: 10px; padding: 5px 14px;
        background: rgba(15, 23, 42, 0.45); border-left: 4px solid #fbbf24;
        border-radius: 8px; font-style: italic; color: #fef3c7; font-size: 0.9rem;
    }
    .stat-card {
        background: rgba(30, 41, 59, 0.72); backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.2); border-radius: 12px;
        padding: 14px 18px; text-align: center; box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25);
    }
    .stat-num { font-size: 1.5rem; font-weight: 800; color: #38bdf8; }
    .stat-lbl { font-size: 0.8rem; color: #cbd5e1; text-transform: uppercase; letter-spacing: 0.6px; }
    .problem-box {
        background: rgba(30, 41, 59, 0.85); border: 1px solid rgba(99, 102, 241, 0.3);
        border-left: 5px solid #38bdf8; border-radius: 12px;
        padding: 12px 18px; margin-bottom: 8px;
    }
    .badge-id { background: #1e293b; color: #38bdf8; border: 1px solid #38bdf8; padding: 3px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 700; margin-right: 6px; }
    .badge-grade { background: rgba(124, 58, 237, 0.25); color: #ddd6fe; border: 1px solid #8b5cf6; padding: 3px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 600; margin-right: 6px; }
    .badge-topic { background: rgba(16, 185, 129, 0.2); color: #a7f3d0; border: 1px solid #10b981; padding: 3px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 600; }
    .stTabs [data-baseweb="tab-list"] { gap: 10px; background: rgba(15, 23, 42, 0.6); padding: 6px; border-radius: 12px; }
    .stTabs [data-baseweb="tab"] { padding: 10px 20px; border-radius: 8px; font-weight: 700; color: #cbd5e1; }
    .stTabs [aria-selected="true"] { background: linear-gradient(90deg, #2563eb, #7c3aed) !important; color: #ffffff !important; }
</style>
""", unsafe_allow_html=True)

MOTIVATIONAL_QUOTES = [
    "âœ¨ \"Pure mathematics is, in its way, the poetry of logical ideas.\" â€” Albert Einstein",
    "ðŸš€ \"Every Olympiad champion started by solving one challenging problem at a time.\"",
    "ðŸ† \"Consistency beats talent when talent doesn't practice daily. Keep sharpening your mind!\"",
    "ðŸ’¡ \"Mathematics is not about memorizing formulasâ€”it's about training your mind to think.\""
]

if "daily_quote" not in st.session_state:
    st.session_state.daily_quote = random.choice(MOTIVATIONAL_QUOTES)

def classify_grade(row):
    text = row["problem"].lower()
    length = len(row["problem"])
    if any(w in text for w in ["derivative", "integral", "limit", "logarithm", "complex", "matrix", "induction"]):
        return "ðŸŽ“ Grade 11â€“12 (Senior)"
    elif any(w in text for w in ["polynomial", "quadratic", "trigonometry", "sin", "cos", "circle", "probability"]) or length > 220:
        return "ðŸ“˜ Grade 9â€“10 (High School)"
    else:
        return "ðŸŒ± Grade 6â€“8 (Foundation)"

def classify_topic(text):
    t = text.lower()
    if any(w in t for w in ["triangle", "circle", "angle", "polygon", "area", "radius"]): return "ðŸ“ Geometry"
    if any(w in t for w in ["prime", "divisible", "integer", "gcd", "mod", "digit", "factor"]): return "ðŸ”¢ Number Theory"
    if any(w in t for w in ["polynomial", "inequality", "equation", "root", "sequence", "function"]): return "ðŸ§® Algebra"
    if any(w in t for w in ["probability", "ways", "subset", "combinations", "arrange"]): return "ðŸŽ² Combinatorics"
    return "âš¡ General Olympiad"

def format_math_html(text):
    if not isinstance(text, str):
        return ""
    return text.replace("\n", "<br>")

def render_mathjax_pdf(html_content: str, footer_text: str) -> bytes:
    """Executes MathJax and renders A4 PDF with a repeating gray footer on every page."""
    footer_template = f"""
    <div style="width: 100%; font-family: 'Segoe UI', Arial, sans-serif; font-size: 8.5pt; color: #64748b;
                border-top: 1px solid #cbd5e1; padding-top: 4px; margin: 0 14mm;
                display: flex; justify-content: space-between; align-items: center;">
        <span>{footer_text}</span>
        <span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span>
    </div>
    """
    with sync_playwright() as p:
        exec_path = "/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None; browser = p.chromium.launch(headless=True, executable_path=exec_path, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page()
        page.set_content(html_content, wait_until="networkidle")
        page.wait_for_function("() => window.MathJax && window.MathJax.startup && window.MathJax.startup.promise")
        page.evaluate("() => window.MathJax.typesetPromise()")
        page.wait_for_timeout(400)
        pdf_bytes = page.pdf(
            format="A4",
            margin={"top": "14mm", "bottom": "18mm", "left": "14mm", "right": "14mm"},
            print_background=True,
            display_header_footer=True,
            header_template="<div></div>",
            footer_template=footer_template
        )
        browser.close()
        return pdf_bytes

@st.cache_data
def load_data():
    df = pd.read_parquet(os.path.join(BASE_DIR, "numina_filtered.parquet")).copy()
    df = df[df['problem'].apply(is_english_ascii) & df['solution'].apply(is_english_ascii)].reset_index(drop=True)
    df["id"] = df.index + 1
    df["Grade"] = df.apply(classify_grade, axis=1)
    df["Topic"] = df["problem"].apply(classify_topic)
    return df

df = load_data()

if "ws_ids" not in st.session_state:
    st.session_state.ws_ids = []

# Branded Hero Banner (Clean, fast, no image loading)
st.markdown(f"""
<div class="hero-banner">
    <div class="hero-title">ðŸ† Math Perfect Education â€” Worksheet Studio</div>
    <div class="hero-sub">Grade-Wise Problem Bank â€¢ Step-by-Step Solutions â€¢ Branded Printable PDFs (www.mathperfect.in)</div>
    <div class="quote-pill">{st.session_state.daily_quote}</div>
</div>
""", unsafe_allow_html=True)

# Top Filter Controls & Live Metrics
col_f1, col_f2, col_f3, col_m1, col_m2 = st.columns([2, 2, 2, 1.2, 1.2])
with col_f1:
    selected_grade = st.selectbox("ðŸŽ¯ Grade Level", ["All Grades"] + sorted(df["Grade"].unique()))
with col_f2:
    selected_topic = st.selectbox("ðŸ§­ Math Domain", ["All Topics"] + sorted(df["Topic"].unique()))
with col_f3:
    search = st.text_input("ðŸ”Ž Search Concept", placeholder="e.g., triangle, prime, quadratic...")

filtered = df.copy()
if selected_grade != "All Grades":
    filtered = filtered[filtered["Grade"] == selected_grade]
if selected_topic != "All Topics":
    filtered = filtered[filtered["Topic"] == selected_topic]
if search:
    filtered = filtered[filtered["problem"].str.contains(search, case=False, na=False)]

with col_m1:
    st.markdown(f"<div class='stat-card'><div class='stat-num'>{len(filtered)}</div><div class='stat-lbl'>Matching</div></div>", unsafe_allow_html=True)
with col_m2:
    st.markdown(f"<div class='stat-card'><div class='stat-num' style='color:#fbbf24;'>{len(st.session_state.ws_ids)}</div><div class='stat-lbl'>In Worksheet</div></div>", unsafe_allow_html=True)

st.write("")

tab1, tab2, tab3 = st.tabs([
    f"ðŸ“š Grade-Wise Bank ({len(filtered)})",
    f"ðŸ“ Active Worksheet ({len(st.session_state.ws_ids)})",
    "ðŸ–¨ï¸ Branded PDF Studio & Auto-Save"
])

# --- TAB 1: GRADE-WISE BANK ---
with tab1:
    c1, c2, c3 = st.columns([3, 1.3, 1.3])
    with c1:
        st.caption("Select problems to build a custom Math Perfect Education practice sheet.")
    with c2:
        if st.button("âš¡ Quick-Pick 5 Problems", type="primary", use_container_width=True):
            picks = filtered["id"].sample(min(5, len(filtered))).tolist()
            for pid in picks:
                if pid not in st.session_state.ws_ids:
                    st.session_state.ws_ids.append(pid)
            st.rerun()
    with c3:
        if st.button("ðŸŽ¯ Quick-Pick 10 Problems", use_container_width=True):
            picks = filtered["id"].sample(min(10, len(filtered))).tolist()
            for pid in picks:
                if pid not in st.session_state.ws_ids:
                    st.session_state.ws_ids.append(pid)
            st.rerun()

    page_size = 8
    total_pages = max(1, (len(filtered) - 1) // page_size + 1)
    page = st.number_input("ðŸ“„ Page", min_value=1, max_value=total_pages, value=1)
    subset = filtered.iloc[(page - 1) * page_size : page * page_size]

    for _, row in subset.iterrows():
        col_left, col_right = st.columns([5.2, 1])
        with col_left:
            st.markdown(f"""
            <div class="problem-box">
                <span class="badge-id">#{row['id']}</span>
                <span class="badge-grade">{row['Grade']}</span>
                <span class="badge-topic">{row['Topic']}</span>
            </div>
            """, unsafe_allow_html=True)
            st.markdown(format_math_web(row["problem"]))
            with st.expander("ðŸ’¡ Reveal Step-by-Step Solution"):
                st.markdown(format_math_web(row["solution"]))
        with col_right:
            st.write("")
            st.write("")
            if row["id"] in st.session_state.ws_ids:
                if st.button("âœ… Selected", key=f"rm_{row['id']}", use_container_width=True):
                    st.session_state.ws_ids.remove(row["id"])
                    st.rerun()
            else:
                if st.button("âž• Add", key=f"ad_{row['id']}", use_container_width=True):
                    st.session_state.ws_ids.append(row["id"])
                    st.rerun()
        st.divider()

# --- TAB 2: ACTIVE WORKSHEET ---
with tab2:
    if not st.session_state.ws_ids:
        st.info("ðŸŒŸ Your worksheet is empty. Go to **ðŸ“š Grade-Wise Bank** and click **+ Add** or **âš¡ Quick-Pick 5 Problems**.")
    else:
        col_top1, col_top2 = st.columns([4, 1])
        with col_top1:
            st.subheader(f"ðŸ“‹ Curated Set ({len(st.session_state.ws_ids)} Questions â€¢ {len(st.session_state.ws_ids)*5} Marks)")
        with col_top2:
            if st.button("ðŸ—‘ï¸ Clear Worksheet", use_container_width=True):
                st.session_state.ws_ids = []
                st.rerun()

        ws_df = df[df["id"].isin(st.session_state.ws_ids)]
        for idx, (_, r) in enumerate(ws_df.iterrows(), 1):
            c_q, c_b = st.columns([6, 1])
            with c_q:
                st.markdown(f"**Q{idx}.** `{r['Grade']}` â€¢ `{r['Topic']}`")
                st.markdown(format_math_web(r["problem"]))
            with c_b:
                if st.button("âŒ Remove", key=f"del_{r['id']}"):
                    st.session_state.ws_ids.remove(r["id"])
                    st.rerun()
            st.divider()

# --- TAB 3: BRANDED PDF STUDIO & AUTO-SAVE ---
with tab3:
    if not st.session_state.ws_ids:
        st.warning("Add at least one problem to build and save your Math Perfect Education PDF worksheet.")
    else:
        st.subheader("ðŸŽ¨ Branded Worksheet Layout & Footer Settings")
        col_m1, col_m2, col_m3 = st.columns(3)
        with col_m1:
            brand_name = st.text_input("ðŸ« Brand / Academy Name", value="MATH PERFECT EDUCATION")
            worksheet_sub = st.text_input("ðŸ“˜ Worksheet Title / Grade", value=f"Practice Worksheet â€” {selected_grade.split(' ', 1)[-1] if selected_grade != 'All Grades' else 'Grades 8â€“10'}")
        with col_m2:
            work_space = st.select_slider(
                "âœï¸ Student Solving Space",
                options=["Compact (1.5 in)", "Standard (2.5 in)", "Large (3.5 in)", "Half-Page (4.5 in)"],
                value="Standard (2.5 in)"
            )
            box_style = st.selectbox("ðŸ“ Solving Area Style", ["Clean Dashed Box", "Solid Bordered Box", "Clean Open Whitespace"])
        with col_m3:
            footer_note = st.text_input("ðŸ”» Bottom Footer Text (Gray, Size 3)", value="Math Perfect Education  |  Visit www.mathperfect.in")
            include_ans = st.checkbox("ðŸ“– Append Answer Key (New Page)", value=True)
            show_marks = st.checkbox("ðŸ… Show Marks Box [  / 5 ]", value=True)
            custom_filename = st.text_input("ðŸ’¾ PDF File Prefix", value="MathPerfect_Worksheet")

        space_map = {"Compact (1.5 in)": 110, "Standard (2.5 in)": 180, "Large (3.5 in)": 250, "Half-Page (4.5 in)": 320}
        space_px = space_map[work_space]
        ws_df = df[df["id"].isin(st.session_state.ws_ids)]

        q_blocks_html = ""
        for idx, (_, r) in enumerate(ws_df.iterrows(), 1):
            clean_topic = r['Topic'].split(" ", 1)[-1]
            marks_html = "<span class='marks'>[ Â Â  / 5 Marks ]</span>" if show_marks else ""
            if box_style == "Solid Bordered Box":
                box_css = f"height:{space_px}px; border:1px solid #94a3b8; border-radius:4px; margin-top:8px;"
                box_label = "<div style='font-size:8.5pt; color:#64748b; padding:4px 8px;'>Workspace & Step-by-Step Solution:</div>"
            elif box_style == "Clean Dashed Box":
                box_css = f"height:{space_px}px; border:1px dashed #94a3b8; border-radius:4px; margin-top:8px;"
                box_label = "<div style='font-size:8.5pt; color:#64748b; padding:4px 8px;'>Show your working steps clearly below:</div>"
            else:
                box_css = f"height:{space_px}px; margin-top:8px;"
                box_label = ""

            q_blocks_html += f"""
            <div class="question-item">
                <div class="q-header">
                    <span><strong>Q{idx}.</strong> <span class="topic-pill">[{clean_topic}]</span></span>
                    {marks_html}
                </div>
                <div class="q-text">{format_math_html(r['problem'])}</div>
                <div style="{box_css}">{box_label}</div>
            </div>
            """

        ans_html = ""
        if include_ans:
            ans_html = "<div style='page-break-before: always;'></div><h2 class='ans-title'>ANSWER KEY & STEP-BY-STEP SOLUTIONS</h2>"
            for idx, (_, r) in enumerate(ws_df.iterrows(), 1):
                ans_html += f"""
                <div class='ans-item'>
                    <div class='ans-q-label'>Question {idx} â€” Step-by-Step Solution:</div>
                    <div class='ans-body'>{format_math_html(r['solution'])}</div>
                </div>
                """

        master_html = f"""<!DOCTYPE html>
        <html>
        <head>
        <meta charset="utf-8">
        <script>
        window.MathJax = {{
            tex: {{
                inlineMath: [['$', '$'], ['\\\\(', '\\\\)']],
                displayMath: [['$$', '$$'], ['\\\\[', '\\\\]']],
                processEscapes: true
            }},
            svg: {{ fontCache: 'global' }}
        }};
        </script>
        <script src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-svg.js"></script>
        <style>
            @page {{ size: A4; margin: 14mm 14mm 18mm 14mm; }}
            body {{
                font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
                background: #ffffff;
                color: #0f172a;
                max-width: 780px;
                margin: 0 auto;
                padding: 16px;
                line-height: 1.38;
                font-size: 13.5px;
            }}
            .header-box {{
                border: 2px solid #1e3a8a;
                border-radius: 8px;
                padding: 12px 16px;
                margin-bottom: 20px;
            }}
            .title {{
                font-size: 18px;
                font-weight: 800;
                color: #1e3a8a;
                letter-spacing: 0.6px;
                text-align: center;
            }}
            .sub-title {{
                font-size: 13px;
                font-weight: 600;
                color: #334155;
                text-align: center;
            }}
            .motto {{
                font-size: 11px;
                font-style: italic;
                text-align: center;
                color: #64748b;
                margin: 3px 0 8px 0;
            }}
            .meta-grid {{
                display: flex;
                justify-content: space-between;
                border-top: 1px solid #cbd5e1;
                padding-top: 7px;
                font-size: 12.5px;
            }}
            .question-item {{
                margin-bottom: 18px;
                page-break-inside: avoid;
            }}
            .q-header {{
                display: flex;
                justify-content: space-between;
                font-size: 13.5px;
                margin-bottom: 5px;
            }}
            .topic-pill {{
                background: #eff6ff;
                padding: 2px 8px;
                border-radius: 10px;
                font-size: 11px;
                color: #1d4ed8;
                font-weight: 600;
            }}
            .q-text {{
                text-align: justify;
                text-align-last: left;
            }}
            .ans-title {{
                border-bottom: 2px solid #1e3a8a;
                color: #1e3a8a;
                padding-bottom: 6px;
                font-size: 16px;
                text-align: left;
                margin-bottom: 14px;
            }}
            .ans-item {{
                margin-bottom: 10px; border-bottom: 1px solid #e2e8f0; padding-bottom: 8px;
                page-break-inside: avoid;
            }}
            .ans-q-label {{
                font-weight: 700;
                color: #1e3a8a;
                margin-bottom: 5px;
                text-align: left;
            }}
            .ans-body {{
                text-align: justify;
                text-align-last: left;
                line-height: 1.65;
                font-size: 13px;
            }}
            .preview-footer {{
                margin-top: 28px;
                padding-top: 8px;
                border-top: 1px solid #cbd5e1;
                text-align: center;
                color: #64748b;
                font-size: 11.5px;
            }}
            mjx-container[display="true"] {{
                margin: 8px 0 !important;
                text-align: left !important;
            }}
        </style>
        </head>
        <body>
            <div class="header-box">
                <div class="title">{brand_name}</div>
                <div class="sub-title">{worksheet_sub}</div>
                <div class="motto">"Every problem solved is a step closer to mastery. Think clearly, write neatly."</div>
                <div class="meta-grid">
                    <span><strong>Questions:</strong> {len(ws_df)}</span>
                    <span><strong>Max Marks:</strong> {len(ws_df)*5}</span>
                    <span><strong>Website:</strong> www.mathperfect.in</span>
                </div>
                <div class="meta-grid" style="margin-top:8px;">
                    <span><strong>Student Name:</strong> ____________________________________</span>
                    <span><strong>Date:</strong> _______________</span>
                </div>
            </div>
            {q_blocks_html}
            {ans_html}
            <div class="preview-footer">
                <font size="3" color="#64748b">{footer_note}</font>
            </div>
        </body>
        </html>"""

        safe_prefix = "".join(c for c in custom_filename if c.isalnum() or c in ("_", "-")) or "MathPerfect_Worksheet"

        col_act1, col_act2 = st.columns(2)
        with col_act1:
            if st.button("ðŸš€ Generate & Auto-Save Branded PDF to H:\\numina-math\\worksheets", type="primary", use_container_width=True):
                with st.spinner("Typesetting Math Perfect Education PDF with equations & branded footer..."):
                    pdf_bytes = render_mathjax_pdf(master_html, footer_note)
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    saved_path = os.path.join(SAVE_DIR, f"{safe_prefix}_{timestamp}.pdf")
                    with open(saved_path, "wb") as f:
                        f.write(pdf_bytes)
                    st.session_state["last_pdf_bytes"] = pdf_bytes
                    st.session_state["last_pdf_name"] = f"{safe_prefix}_{timestamp}.pdf"
                    st.success(f"âœ… Branded PDF automatically saved to: `{saved_path}`")

        with col_act2:
            if "last_pdf_bytes" in st.session_state:
                st.download_button(
                    label=f"ðŸ“¥ Download Branded PDF ({st.session_state['last_pdf_name']})",
                    data=st.session_state["last_pdf_bytes"],
                    file_name=st.session_state["last_pdf_name"],
                    mime="application/pdf",
                    use_container_width=True
                )
            else:
                st.info("ðŸ‘ˆ Click **Generate & Auto-Save Branded PDF** to render equations and save to `H:\\numina-math\\worksheets`.")

        st.markdown("### ðŸ“„ Live Branded Sheet Preview")
        st.html(master_html)

