import html
import json
import os
import random
import re
import smtplib
from datetime import datetime
from email.message import EmailMessage

import pandas as pd
import streamlit as st
from playwright.sync_api import sync_playwright
from math_pdf_helper import inject_math_css, format_math_web, format_math_pdf

# Optional Google Sheets support (pip install gspread google-auth openpyxl)
try:
    import gspread
    from google.oauth2.service_account import Credentials
    GSPREAD_AVAILABLE = True
except ImportError:
    GSPREAD_AVAILABLE = False

st.set_page_config(
    page_title="Math Perfect Education — Worksheet Studio",
    page_icon="🏆",
    layout="wide"
)
inject_math_css()

# --- DIRECTORY & FILE SETUP ---
BASE_DIR = os.path.abspath(".")
SAVE_DIR = os.path.join(BASE_DIR, "worksheets")
DATA_DIR = os.path.join(BASE_DIR, "analytics_data")
os.makedirs(SAVE_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

EXCEL_LOG_PATH = os.path.join(DATA_DIR, "visitors_log.xlsx")
STATS_JSON_PATH = os.path.join(DATA_DIR, "visit_stats.json")

WEBMASTER_EMAIL = "matheperfecteducation@gmail.com"
SUPPORT_EMAIL = "info@mathperfect.in"

# --- SECURITY & SANITIZATION HELPERS ---
def is_english_ascii(text: str) -> bool:
    if not isinstance(text, str):
        return False
    # Allow ASCII + standard math operators, superscripts/subscripts, Greek math symbols, currency, punctuation
    for ch in text:
        code = ord(ch)
        if code < 128:
            continue
        if (
            0x00A0 <= code <= 0x024F    # Latin-1 Supplement & Extended (×, ÷, ±, °, ², ³, ½, ¼)
            or 0x0370 <= code <= 0x03FF # Greek symbols (π, θ, α, β, Δ, λ, Σ)
            or 0x2000 <= code <= 0x206F # General punctuation (–, —, ‘, ’, “, ”, …)
            or 0x2070 <= code <= 0x209F # Superscripts & Subscripts
            or 0x20A0 <= code <= 0x20CF # Currency symbols (, €, £)
            or 0x2150 <= code <= 0x218F # Number forms & fractions
            or 0x2190 <= code <= 0x2BFF # Arrows, Mathematical Operators (≤, ≥, ≠, √, ∞, ∠, △, ⊥, ∥) & Geometric Shapes
        ):
            continue
        return False
    return True

def sanitize_html_input(text: str, max_len: int = 200) -> str:
    """Prevents HTML/Script injection in Playwright PDF generation."""
    if not isinstance(text, str):
        return ""
    cleaned = text.strip()[:max_len]
    return html.escape(cleaned, quote=True)

def sanitize_spreadsheet_cell(value: str, max_len: int = 500) -> str:
    """Prevents Excel/Google Sheets Formula Injection (=, +, -, @)."""
    if not isinstance(value, str):
        return ""
    val = value.strip()[:max_len]
    if val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
        val = "'" + val
    return val

def is_valid_email(email: str) -> bool:
    pattern = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
    return bool(re.match(pattern, email.strip())) and len(email.strip()) <= 120

def is_valid_phone(phone: str) -> bool:
    if not phone.strip():
        return True  # Optional unless provided
    digits = re.sub(r"[^\d+]", "", phone.strip())
    return 7 <= len(digits) <= 16

def get_secret(key: str, default: str = "") -> str:
    """Safely fetches credentials from st.secrets or OS environment variables."""
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, default)

# --- PASSIVE VISIT COUNTER ---
def increment_and_get_visits() -> int:
    stats = {"total_visits": 0}
    if os.path.exists(STATS_JSON_PATH):
        try:
            with open(STATS_JSON_PATH, "r", encoding="utf-8") as f:
                stats = json.load(f)
        except Exception:
            stats = {"total_visits": 0}

    if "visit_counted" not in st.session_state:
        stats["total_visits"] = int(stats.get("total_visits", 0)) + 1
        st.session_state.visit_counted = True
        try:
            with open(STATS_JSON_PATH, "w", encoding="utf-8") as f:
                json.dump(stats, f, indent=2)
        except Exception:
            pass
    return stats["total_visits"]

total_visits = increment_and_get_visits()

# --- EXCEL, GOOGLE SHEETS & EMAIL LOGGING ---
def log_to_excel(name: str, phone: str, email: str, feedback: str, action: str):
    columns = ["Timestamp", "NAME", "Phone Number", "Email ID", "Feedback", "Action"]
    new_row = pd.DataFrame([{
        "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "NAME": sanitize_spreadsheet_cell(name, 100),
        "Phone Number": sanitize_spreadsheet_cell(phone, 25),
        "Email ID": sanitize_spreadsheet_cell(email, 120),
        "Feedback": sanitize_spreadsheet_cell(feedback, 1000),
        "Action": sanitize_spreadsheet_cell(action, 100)
    }])

    if os.path.exists(EXCEL_LOG_PATH):
        try:
            existing_df = pd.read_excel(EXCEL_LOG_PATH, engine="openpyxl")
            updated_df = pd.concat([existing_df, new_row], ignore_index=True)
        except Exception:
            updated_df = new_row
    else:
        updated_df = new_row

    updated_df = updated_df.reindex(columns=columns)
    updated_df.to_excel(EXCEL_LOG_PATH, index=False, engine="openpyxl")

def log_to_google_sheet(name: str, phone: str, email: str, feedback: str, action: str) -> tuple[bool, str]:
    sheet_url = get_secret("GOOGLE_SHEET_URL")
    sa_json_str = get_secret("GCP_SERVICE_ACCOUNT_JSON")
    sa_file_path = get_secret("GCP_SERVICE_ACCOUNT_FILE", os.path.join(DATA_DIR, "service_account.json"))

    if not GSPREAD_AVAILABLE or not sheet_url:
        return False, "Google Sheet URL not configured yet."

    try:
        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive"
        ]
        if sa_json_str:
            creds_dict = json.loads(sa_json_str)
            creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
        elif os.path.exists(sa_file_path):
            creds = Credentials.from_service_account_file(sa_file_path, scopes=scopes)
        else:
            return False, "Service account credentials not found."

        client = gspread.authorize(creds)
        sheet = client.open_by_url(sheet_url).sheet1

        # Ensure exact requested headers exist on row 1
        expected_headers = ["NAME", "Phone Number", "Email ID", "Feedback", "Timestamp", "Action"]
        first_row = sheet.row_values(1)
        if not first_row:
            sheet.append_row(expected_headers)

        sheet.append_row([
            sanitize_spreadsheet_cell(name, 100),
            sanitize_spreadsheet_cell(phone, 25),
            sanitize_spreadsheet_cell(email, 120),
            sanitize_spreadsheet_cell(feedback, 1000),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            sanitize_spreadsheet_cell(action, 100)
        ])
        return True, "Logged to Google Sheet"
    except Exception as e:
        return False, f"Google Sheet sync skipped: {e}"

def send_webmaster_email(subject: str, body: str, attach_excel: bool = True) -> tuple[bool, str]:
    smtp_user = get_secret("SMTP_EMAIL", WEBMASTER_EMAIL)
    smtp_pass = get_secret("SMTP_APP_PASSWORD")
    if not smtp_pass:
        return False, "SMTP_APP_PASSWORD not set in secrets/environment."

    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = smtp_user
        msg["To"] = WEBMASTER_EMAIL
        msg.set_content(body)

        if attach_excel and os.path.exists(EXCEL_LOG_PATH):
            with open(EXCEL_LOG_PATH, "rb") as f:
                msg.add_attachment(
                    f.read(),
                    maintype="application",
                    subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    filename="visitors_log.xlsx"
                )

        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return True, "Webmaster notified via email."
    except Exception as e:
        return False, f"Email notification skipped: {e}"

def record_visitor_activity(name: str, phone: str, email: str, feedback: str, action: str):
    log_to_excel(name, phone, email, feedback, action)
    log_to_google_sheet(name, phone, email, feedback, action)

    email_subject = f"[Math Perfect Webmaster] {action} — {name}"
    email_body = (
        f"Math Perfect Education — Visitor & Worksheet Activity\n"
        f"-----------------------------------------------------\n"
        f"Action      : {action}\n"
        f"Timestamp   : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Total Visits: {total_visits}\n"
        f"NAME        : {name}\n"
        f"Phone Number: {phone or 'Not Provided'}\n"
        f"Email ID    : {email}\n"
        f"Feedback    : {feedback or 'None'}\n\n"
        f"Updated Excel log is attached."
    )
    send_webmaster_email(email_subject, email_body, attach_excel=True)

# --- CINEMATIC & GLOSSY CSS THEME ---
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
        padding: 14px 12px; text-align: center; box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25);
    }
    .stat-num { font-size: 1.45rem; font-weight: 800; color: #38bdf8; }
    .stat-lbl { font-size: 0.75rem; color: #cbd5e1; text-transform: uppercase; letter-spacing: 0.6px; }
    .problem-box {
        background: rgba(30, 41, 59, 0.85); border: 1px solid rgba(99, 102, 241, 0.3);
        border-left: 5px solid #38bdf8; border-radius: 12px;
        padding: 12px 18px; margin-bottom: 8px;
    }
    .gate-card {
        background: rgba(30, 41, 59, 0.9);
        border: 1px solid rgba(56, 189, 248, 0.45);
        border-radius: 14px;
        padding: 20px;
        margin-bottom: 18px;
    }
    .feedback-card {
        background: rgba(15, 23, 42, 0.82);
        border: 1px solid rgba(139, 92, 246, 0.4);
        border-radius: 14px;
        padding: 20px;
        margin-top: 28px;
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
    "✨ \"Pure mathematics is, in its way, the poetry of logical ideas.\" — Albert Einstein",
    "🚀 \"Every Olympiad champion started by solving one challenging problem at a time.\"",
    "🏆 \"Consistency beats talent when talent doesn't practice daily. Keep sharpening your mind!\"",
    "💡 \"Mathematics is not about memorizing formulas—it's about training your mind to think.\""
]

if "daily_quote" not in st.session_state:
    st.session_state.daily_quote = random.choice(MOTIVATIONAL_QUOTES)

# Session state for visitor registration
for key, default in [
    ("visitor_verified", False),
    ("visitor_name", ""),
    ("visitor_email", ""),
    ("visitor_phone", ""),
    ("ws_ids", []),
    ("feedback_submitted", False)
]:
    if key not in st.session_state:
        st.session_state[key] = default

# --- SIDEBAR: WEBMASTER ADMIN CONTROLS ---
with st.sidebar:
    st.markdown("### 🔐 Webmaster Portal")
    st.caption(f"Support: **{SUPPORT_EMAIL}**")
    admin_pwd = st.text_input("Admin Password", type="password", placeholder="Enter webmaster password")
    configured_admin_pwd = get_secret("WEBMASTER_PASSWORD")

    if configured_admin_pwd and admin_pwd == configured_admin_pwd:
        st.success("Authenticated as Webmaster")
        st.metric("Total Site Visits", total_visits)
        if os.path.exists(EXCEL_LOG_PATH):
            with open(EXCEL_LOG_PATH, "rb") as f:
                st.download_button(
                    label="📊 Download Visitors Excel",
                    data=f.read(),
                    file_name="visitors_log.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True
                )
    elif admin_pwd:
        st.error("Invalid Webmaster Password")

def classify_grade(row):
    src_tag = str(row.get("source", "")).lower()
    m = re.search(r"grade\s*0?(\d+)", src_tag)
    if m:
        g = int(m.group(1))
        if 1 <= g <= 5:
            return "🧸 Grade 1–5 (Primary)"
        elif 6 <= g <= 8:
            return "🌱 Grade 6–8 (Foundation)"
        elif 9 <= g <= 10:
            return "📘 Grade 9–10 (High School)"
        elif 11 <= g <= 12:
            return "🎓 Grade 11–12 (Senior)"
    text = str(row["problem"]).lower()
    length = len(str(row["problem"]))
    if any(w in text for w in ["derivative", "integral", "limit", "logarithm", "complex", "matrix", "induction"]):
        return "🎓 Grade 11–12 (Senior)"
    elif any(w in text for w in ["polynomial", "quadratic", "trigonometry", "sin", "cos", "circle", "probability"]) or length > 220:
        return "📘 Grade 9–10 (High School)"
    else:
        return "🌱 Grade 6–8 (Foundation)"

def classify_topic(text):
    t = text.lower()
    if any(w in t for w in ["triangle", "circle", "angle", "polygon", "area", "radius"]): return "📐 Geometry"
    if any(w in t for w in ["prime", "divisible", "integer", "gcd", "mod", "digit", "factor"]): return "🔢 Number Theory"
    if any(w in t for w in ["polynomial", "inequality", "equation", "root", "sequence", "function"]): return "🧮 Algebra"
    if any(w in t for w in ["probability", "ways", "subset", "combinations", "arrange"]): return "🎲 Combinatorics"
    return "⚡ General Olympiad"

def format_math_html(text):
    if not isinstance(text, str):
        return ""
    return text.replace("\n", "<br>")

def render_mathjax_pdf(html_content: str, footer_text: str) -> bytes:
    """Executes MathJax and renders A4 PDF with a repeating gray footer on every page."""
    safe_footer = sanitize_html_input(footer_text, 150)
    footer_template = f"""
    <div style="width: 100%; font-family: 'Segoe UI', Arial, sans-serif; font-size: 8.5pt; color: #64748b;
                border-top: 1px solid #cbd5e1; padding-top: 4px; margin: 0 14mm;
                display: flex; justify-content: space-between; align-items: center;">
        <span>{safe_footer}</span>
        <span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span>
    </div>
    """
    with sync_playwright() as p:
        exec_path = "/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None
        browser = p.chromium.launch(
            headless=True,
            executable_path=exec_path,
            args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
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


def build_worksheet_docx(ws_df, brand_title, sub_title, space_label, include_solutions=True):
    from io import BytesIO
    from docx import Document
    from docx.shared import Pt, Inches, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.7)
        section.bottom_margin = Inches(0.7)
        section.left_margin = Inches(0.75)
        section.right_margin = Inches(0.75)
        footer = section.footer
        fp = footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fr = fp.add_run(f"{brand_title}  |  www.mathperfect.in")
        fr.font.size = Pt(9)
        fr.font.color.rgb = RGBColor(100, 116, 139)

    h1 = doc.add_paragraph()
    h1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = h1.add_run(brand_title)
    r1.bold = True
    r1.font.size = Pt(16)
    r1.font.color.rgb = RGBColor(30, 58, 138)

    h2 = doc.add_paragraph()
    h2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = h2.add_run(sub_title)
    r2.bold = True
    r2.font.size = Pt(12)

    meta_p = doc.add_paragraph("Name: _____________________________     Class / Sec: __________     Date: ______________")
    meta_p.paragraph_format.space_after = Pt(12)

    blank_lines = 1
    if "1.5" in space_label:
        blank_lines = 4
    elif "2.5" in space_label:
        blank_lines = 7
    elif "3.5" in space_label:
        blank_lines = 10
    elif "4.5" in space_label:
        blank_lines = 13

    for idx, (_, row) in enumerate(ws_df.iterrows(), 1):
        qp = doc.add_paragraph()
        qp.paragraph_format.keep_with_next = True
        qr_num = qp.add_run(f"Q{idx}. ")
        qr_num.bold = True
        qr_num.font.size = Pt(11)
        clean_q = re.sub(r"\$+", "", str(row["problem"])).strip()
        qr_txt = qp.add_run(clean_q)
        qr_txt.font.size = Pt(11)
        for _ in range(blank_lines):
            doc.add_paragraph("")

    if include_solutions:
        doc.add_page_break()
        sh = doc.add_paragraph()
        sh.alignment = WD_ALIGN_PARAGRAPH.CENTER
        sr = sh.add_run("ANSWER KEY & STEP-BY-STEP SOLUTIONS")
        sr.bold = True
        sr.font.size = Pt(14)
        sr.font.color.rgb = RGBColor(30, 58, 138)

        for idx, (_, row) in enumerate(ws_df.iterrows(), 1):
            sol_raw = str(row.get("solution", "")).strip()
            if not sol_raw:
                continue
            sp = doc.add_paragraph()
            sp.alignment = WD_ALIGN_PARAGRAPH.LEFT
            sr_num = sp.add_run(f"Q{idx} Solution: ")
            sr_num.bold = True
            sr_num.font.size = Pt(10.5)
            clean_s = re.sub(r"\$+", "", sol_raw).strip()
            sr_txt = sp.add_run(clean_s)
            sr_txt.font.size = Pt(10.5)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()

@st.cache_data
def load_data():
    import glob, json
    pq_path = os.path.join(BASE_DIR, "numina_filtered.parquet")
    frames = []

    if os.path.exists(pq_path) and os.path.getsize(pq_path) > 1024:
        try:
            frames.append(pd.read_parquet(pq_path).copy())
        except Exception:
            pass

    data_dir = os.path.join(BASE_DIR, "data")
    atlas_path = os.path.join(data_dir, "atlas.json")
    chapter_meta = {}
    if os.path.exists(atlas_path):
        try:
            with open(atlas_path, "r", encoding="utf-8-sig") as af:
                atlas = json.load(af)
            for g_label, g_info in atlas.get("grades", {}).items():
                for ch in g_info.get("chapters", []):
                    cid = str(ch.get("chapter_id") or ch.get("code") or ch.get("id") or "")
                    if cid:
                        chapter_meta[cid] = {
                            "grade": g_label,
                            "chapter_name": ch.get("chapter_name") or ch.get("title") or ch.get("name") or cid,
                        }
        except Exception:
            pass

    json_rows = []
    if os.path.isdir(data_dir):
        for fp in sorted(glob.glob(os.path.join(data_dir, "**", "*.json"), recursive=True)):
            bn = os.path.basename(fp).lower()
            if "backup_" in fp or bn.startswith("stage_") or bn == "atlas.json":
                continue
            try:
                with open(fp, "r", encoding="utf-8-sig") as jf:
                    payload = json.load(jf)
            except Exception:
                continue
            q_list = payload if isinstance(payload, list) else payload.get("questions", []) if isinstance(payload, dict) else []
            rel_folder = os.path.basename(os.path.dirname(fp)).lower()
            file_cls_m = re.search(r"class[-_ ]?0?(\d+)", bn, re.IGNORECASE)
            file_cls_num = int(file_cls_m.group(1)) if file_cls_m else None
            for q in q_list:
                if not isinstance(q, dict):
                    continue
                q_text = str(q.get("question_text") or q.get("question") or q.get("problem") or "").strip()
                if not q_text:
                    continue
                cid = str(q.get("chapter_id") or q.get("code") or "").strip()
                meta = chapter_meta.get(cid, {})
                raw_grade = str(q.get("grade") or meta.get("grade") or "").strip()
                g_m = re.search(r"(?:grade|class|g)\s*0?(\d+)", raw_grade, re.IGNORECASE)
                if not g_m and cid:
                    g_m = re.search(r"^(?:C|G)0?(\d+)[-\s_]", cid, re.IGNORECASE)
                cls_num = int(g_m.group(1)) if g_m else file_cls_num
                grade_lbl = f"G{cls_num}" if cls_num else raw_grade
                ch_lbl = str(q.get("chapter_name") or meta.get("chapter_name") or cid).strip()
                sol_text = str(q.get("solution") or q.get("answer") or "").strip()
                src_tag = f"mathperfect_{rel_folder}"
                if grade_lbl:
                    src_tag += f" | {grade_lbl}"
                if ch_lbl:
                    src_tag += f" | {ch_lbl}"
                json_rows.append({"source": src_tag, "problem": q_text, "solution": sol_text})

    if json_rows:
        frames.append(pd.DataFrame(json_rows))

    if not frames:
        return pd.DataFrame(columns=["id", "source", "problem", "solution", "Grade", "Topic"])

    df = pd.concat(frames, ignore_index=True)
    df["solution"] = df["solution"].fillna("")
    df["_norm_q"] = df["problem"].astype(str).str.strip().str.lower()
    df = df[df["_norm_q"] != ""].drop_duplicates(subset=["_norm_q"], keep="last").drop(columns=["_norm_q"])
    df = df[df["problem"].apply(is_english_ascii) & df["solution"].apply(is_english_ascii)].reset_index(drop=True)
    df["id"] = df.index + 1
    def classify_bank(row):
        s = str(row.get("source", "")).lower()
        if "mathperfect_textbook" in s:
            return "Textbook"
        if "mathperfect_olympiad" in s:
            return "Olympiad"
        return "NuminaMath"

    def extract_class_label(row):
        s = str(row.get("source", ""))
        m = re.search(r"(?:Class|Grade|\bG)\s*0?(\d+)", s, re.IGNORECASE)
        if m:
            return f"G{int(m.group(1))}"
        g_txt = str(row.get("Grade", ""))
        if "11–12" in g_txt or "11-12" in g_txt:
            return "G11–G12"
        if "9–10" in g_txt or "9-10" in g_txt:
            return "G9–G10"
        if "6–8" in g_txt or "6-8" in g_txt:
            return "G6–G8"
        if "1–5" in g_txt or "1-5" in g_txt:
            return "G1–G5"
        return g_txt or "General"

    def extract_chapter_label(row):
        parts = [p.strip() for p in str(row.get("source", "")).split("|") if p.strip()]
        return parts[2] if len(parts) >= 3 else "All Chapters"

    df["Grade"] = df.apply(classify_grade, axis=1)
    df["Topic"] = df["problem"].apply(classify_topic)
    df["Bank_Type"] = df.apply(classify_bank, axis=1)
    df["Class_Label"] = df.apply(extract_class_label, axis=1)
    df["Chapter_Label"] = df.apply(extract_chapter_label, axis=1)
    return df

df = load_data()

# Branded Hero Banner
st.markdown(f"""
<div class="hero-banner">
    <div class="hero-title">🏆 Math Perfect Education — Worksheet Studio</div>
    <div class="hero-sub">Grade-Wise Problem Bank • Step-by-Step Solutions • Branded Printable PDFs (www.mathperfect.in)</div>
    <div class="quote-pill">{st.session_state.daily_quote}</div>
</div>
""", unsafe_allow_html=True)

numina_all = df[df["Bank_Type"] == "NuminaMath"]
tb_all = df[df["Bank_Type"] == "Textbook"]
oly_all = df[df["Bank_Type"] == "Olympiad"]

st.info("🚧 **Work in Progress:** The **Textbook Question Bank** and **Olympiad Bank** are actively being expanded with new chapters across Grades 1–12. In the meantime, explore the full **High Level Olympiad** bank or pick from the currently available chapters!")

bank_choice = st.radio(
    "🗂️ Select Question Bank",
    [
        f"🚀 High Level Olympiad ({len(numina_all)})",
        f"📖 Textbook Bank ({len(tb_all)})",
        f"🏆 Olympiad Bank ({len(oly_all)})"
    ],
    horizontal=True,
    label_visibility="collapsed"
)

if bank_choice.startswith("📖"):
    active_mode = "tb"
    base_bank = tb_all.copy()
    all_g_codes = [f"G{i}" for i in range(1, 13)]
    present_g = sorted(base_bank["Class_Label"].unique().tolist(), key=lambda x: int(re.sub(r"\D", "", x) or 99))
    g_options = ["All Grades (G1–G12)"] + all_g_codes + [g for g in present_g if g not in all_g_codes]
    col_f1, col_f2, col_f3, col_m1, col_m2, col_m3 = st.columns([1.8, 2.2, 2, 1.1, 1.1, 1.1])
    with col_f1:
        sel_g = st.selectbox("🎯 Grade (G1–G12)", g_options, key="sel_g_tb")
    if sel_g != "All Grades (G1–G12)":
        base_bank = base_bank[base_bank["Class_Label"] == sel_g]
    with col_f2:
        ch_opts = ["All Chapters"] + sorted(base_bank["Chapter_Label"].unique().tolist())
        sel_ch = st.selectbox("📑 Chapter", ch_opts, key="sel_ch_tb")
    if sel_ch != "All Chapters":
        base_bank = base_bank[base_bank["Chapter_Label"] == sel_ch]
    with col_f3:
        search = st.text_input("🔎 Search Concept", placeholder="e.g., G2, G8, fraction, area...", key="q_tb")
    if search:
        base_bank = base_bank[
            base_bank["problem"].str.contains(search, case=False, na=False, regex=False)
            | base_bank["Class_Label"].str.contains(search, case=False, na=False, regex=False)
            | base_bank["Chapter_Label"].str.contains(search, case=False, na=False, regex=False)
        ]
    filtered = base_bank
    selected_grade = sel_g if sel_g != "All Grades (G1–G12)" else "All Grades"

elif bank_choice.startswith("🏆"):
    active_mode = "oly"
    base_bank = oly_all.copy()
    all_g_codes = [f"G{i}" for i in range(1, 13)]
    present_g = sorted(base_bank["Class_Label"].unique().tolist(), key=lambda x: int(re.sub(r"\D", "", x) or 99))
    g_options = ["All Grades (G1–G12)"] + all_g_codes + [g for g in present_g if g not in all_g_codes]
    col_f1, col_f2, col_f3, col_m1, col_m2, col_m3 = st.columns([1.8, 2.2, 2, 1.1, 1.1, 1.1])
    with col_f1:
        sel_g = st.selectbox("🎯 Grade (G1–G12)", g_options, key="sel_g_oly")
    if sel_g != "All Grades (G1–G12)":
        base_bank = base_bank[base_bank["Class_Label"] == sel_g]
    with col_f2:
        selected_topic = st.selectbox("🧭 Math Domain", ["All Topics"] + sorted(base_bank["Topic"].unique().tolist()), key="top_oly")
    if selected_topic != "All Topics":
        base_bank = base_bank[base_bank["Topic"] == selected_topic]
    with col_f3:
        search = st.text_input("🔎 Search Concept", placeholder="e.g., G8, prime, geometry...", key="q_oly")
    if search:
        base_bank = base_bank[
            base_bank["problem"].str.contains(search, case=False, na=False, regex=False)
            | base_bank["Class_Label"].str.contains(search, case=False, na=False, regex=False)
        ]
    filtered = base_bank
    selected_grade = sel_g if sel_g != "All Grades (G1–G12)" else "All Grades"

else:
    active_mode = "numina"
    base_bank = numina_all.copy()
    col_f1, col_f2, col_f3, col_m1, col_m2, col_m3 = st.columns([2, 2, 2, 1.1, 1.1, 1.1])
    grade_choices = ["All Grades", "🌱 Grade 6–8 (Foundation)", "📘 Grade 9–10 (High School)", "🎓 Grade 11–12 (Senior)"]
    if not base_bank.empty:
        extra_g = [g for g in sorted(base_bank["Grade"].unique().tolist()) if g not in grade_choices]
        grade_choices += extra_g
    with col_f1:
        selected_grade = st.selectbox("🎯 Grade Level", grade_choices, key="sel_g_num")
    with col_f2:
        selected_topic = st.selectbox("🧭 Math Domain", ["All Topics"] + sorted(base_bank["Topic"].unique().tolist()), key="top_num")
    with col_f3:
        search = st.text_input("🔎 Search Concept", placeholder="e.g., G9, G10, G11, G12, triangle...", key="q_num")
    filtered = base_bank
    if selected_grade != "All Grades":
        filtered = filtered[filtered["Grade"] == selected_grade]
    if selected_topic != "All Topics":
        filtered = filtered[filtered["Topic"] == selected_topic]
    if search:
        q_up = search.strip().upper()
        if re.fullmatch(r"G([1-9]|1[0-2])", q_up):
            g_num = int(q_up[1:])
            if g_num <= 8:
                filtered = filtered[filtered["Grade"].str.contains("6–8|6-8", na=False)]
            elif g_num <= 10:
                filtered = filtered[filtered["Grade"].str.contains("9–10|9-10", na=False)]
            else:
                filtered = filtered[filtered["Grade"].str.contains("11–12|11-12", na=False)]
        else:
            filtered = filtered[filtered["problem"].str.contains(search, case=False, na=False, regex=False)]

with col_m1:
    st.metric("MATCHING", len(filtered))
with col_m2:
    st.metric("WORKSHEET", len(st.session_state.ws_ids))
with col_m3:
    st.metric("SITE VISITS", total_visits)

st.write("")

tab1, tab2, tab3 = st.tabs([
    f"📚 Browse Bank ({len(filtered)})",
    f"📝 Active Worksheet ({len(st.session_state.ws_ids)})",
    "🖨️ Branded PDF & DOCX Studio"
])

with tab1:
    if filtered.empty:
        if active_mode == "numina" and numina_all.empty:
            st.warning("High Level Olympiad bank has 0 rows on the cloud container right now. Switch to **📖 Textbook Bank** or **🏆 Olympiad Bank**, or re-sync `numina_filtered.parquet` into Git without LFS.")
        else:
            st.info("No problems match this grade/filter yet. Choose **All Grades** or another grade code (`G1`–`G12`) above.")
    else:
        c1, c2, c3 = st.columns([3, 1.3, 1.3])
        with c1:
            st.caption("Browse freely and select problems to build a custom Math Perfect Education worksheet.")
        with c2:
            if st.button("⚡ Quick-Pick 5 Problems", key=f"qp5_{active_mode}", type="primary", use_container_width=True):
                picks = filtered["id"].sample(min(5, len(filtered))).tolist()
                for pid in picks:
                    if pid not in st.session_state.ws_ids:
                        st.session_state.ws_ids.append(pid)
                st.rerun()
        with c3:
            if st.button("🎯 Quick-Pick 10 Problems", key=f"qp10_{active_mode}", use_container_width=True):
                picks = filtered["id"].sample(min(10, len(filtered))).tolist()
                for pid in picks:
                    if pid not in st.session_state.ws_ids:
                        st.session_state.ws_ids.append(pid)
                st.rerun()

        per_page = 10
        total_pages = max(1, (len(filtered) - 1) // per_page + 1)
        page_key = f"pg_{active_mode}_{selected_grade}_{len(filtered)}"
        page = st.number_input("📄 Page", min_value=1, max_value=total_pages, value=1, step=1, key=page_key)
        start_idx = (page - 1) * per_page
        page_df = filtered.iloc[start_idx:start_idx + per_page]

        for _, row in page_df.iterrows():
            is_numina = (row["Bank_Type"] == "NuminaMath")
            badge_1 = row["Grade"] if is_numina else row["Class_Label"]
            badge_2 = row["Topic"] if is_numina else row["Chapter_Label"]
            st.markdown(f"""
            <div class="problem-box">
                <span class="badge-id">#{row['id']}</span>
                <span class="badge-grade">{badge_1}</span>
                <span class="badge-topic">{badge_2}</span>
            </div>
            """, unsafe_allow_html=True)
            st.markdown(format_math_web(row["problem"]))
            if str(row.get("solution", "")).strip():
                with st.expander("💡 Reveal Step-by-Step Solution"):
                    st.markdown(format_math_web(row["solution"]))
            in_ws = row["id"] in st.session_state.ws_ids
            btn_label = "✅ Added to Worksheet" if in_ws else "➕ Add"
            if st.button(btn_label, key=f"add_{active_mode}_{row['id']}", disabled=in_ws):
                st.session_state.ws_ids.append(row["id"])
                st.rerun()
            st.divider()

# --- TAB 2: ACTIVE WORKSHEET ---
with tab2:
    if not st.session_state.ws_ids:
        st.info("🌟 Your worksheet is empty. Go to **📚 Grade-Wise Bank** and click **+ Add** or **⚡ Quick-Pick 5 Problems**.")
    else:
        col_top1, col_top2 = st.columns([4, 1])
        with col_top1:
            st.subheader(f"📋 Curated Set ({len(st.session_state.ws_ids)} Questions • {len(st.session_state.ws_ids)*5} Marks)")
        with col_top2:
            if st.button("🗑️ Clear Worksheet", use_container_width=True):
                st.session_state.ws_ids = []
                st.rerun()

        ws_df = df[df["id"].isin(st.session_state.ws_ids)]
        for idx, (_, r) in enumerate(ws_df.iterrows(), 1):
            c_q, c_b = st.columns([6, 1])
            with c_q:
                st.markdown(f"**Q{idx}.** `{r['Grade']}` • `{r['Topic']}`")
                st.markdown(format_math_web(r["problem"]))
            with c_b:
                if st.button("❌ Remove", key=f"del_{r['id']}"):
                    st.session_state.ws_ids.remove(r["id"])
                    st.rerun()
            st.divider()

# --- TAB 3: GATED BRANDED PDF STUDIO & AUTO-SAVE ---
with tab3:
    if not st.session_state.ws_ids:
        st.warning("Add at least one problem from **📚 Grade-Wise Bank** to build and save your Math Perfect Education PDF worksheet.")
    else:
        # Gate PDF creation behind Name & Email registration
        if not st.session_state.visitor_verified:
            st.markdown("""
            <div class="gate-card">
                <h3 style="margin-top:0; color:#38bdf8;">🔐 Unlock Worksheet Generator & PDF Download</h3>
                <p style="color:#cbd5e1; margin-bottom:0;">
                    Browsing the problem bank is completely free! To generate and download branded printable worksheets,
                    please enter your details below.
                </p>
            </div>
            """, unsafe_allow_html=True)

            with st.form("visitor_registration_form"):
                reg_col1, reg_col2, reg_col3 = st.columns(3)
                with reg_col1:
                    in_name = st.text_input("👤 Full Name *", placeholder="e.g., Aarav Sharma")
                with reg_col2:
                    in_email = st.text_input("📧 Email ID *", placeholder="e.g., parent@example.com")
                with reg_col3:
                    in_phone = st.text_input("📱 Phone Number (Optional)", placeholder="e.g., +91 9876543210")

                submitted_reg = st.form_submit_button("✅ Unlock PDF Studio", type="primary", use_container_width=True)
                if submitted_reg:
                    if not in_name.strip() or len(in_name.strip()) < 2:
                        st.error("Please enter your valid Name.")
                    elif not is_valid_email(in_email):
                        st.error("Please enter a valid Email ID.")
                    elif not is_valid_phone(in_phone):
                        st.error("Please enter a valid Phone Number (7–15 digits).")
                    else:
                        st.session_state.visitor_name = in_name.strip()
                        st.session_state.visitor_email = in_email.strip()
                        st.session_state.visitor_phone = in_phone.strip()
                        st.session_state.visitor_verified = True

                        record_visitor_activity(
                            name=st.session_state.visitor_name,
                            phone=st.session_state.visitor_phone,
                            email=st.session_state.visitor_email,
                            feedback="",
                            action="Unlocked Worksheet Studio"
                        )
                        st.rerun()

        if st.session_state.visitor_verified:
            st.success(f"Welcome, **{st.session_state.visitor_name}** ({st.session_state.visitor_email})! PDF Studio is unlocked.")
            st.subheader("🎨 Branded Worksheet Layout & Footer Settings")
            col_m1, col_m2, col_m3 = st.columns(3)
            with col_m1:
                brand_name = st.text_input("🏫 Brand / Academy Name", value="MATH PERFECT EDUCATION")
                worksheet_sub = st.text_input("📘 Worksheet Title / Grade", value=f"Practice Worksheet — {selected_grade.split(' ', 1)[-1] if selected_grade != 'All Grades' else 'Grades 8–10'}")
            with col_m2:
                work_space = st.select_slider(
                    "✍️ Student Solving Space",
                    options=["None (0 in - Questions Only)", "Compact (1.5 in)", "Standard (2.5 in)", "Large (3.5 in)", "Half-Page (4.5 in)"],
                    value="Standard (2.5 in)"
                )
                box_style = st.selectbox("📐 Solving Area Style", ["Clean Dashed Box", "Solid Bordered Box", "Clean Open Whitespace"])
            with col_m3:
                footer_note = st.text_input("🔻 Bottom Footer Text (Gray, Size 3)", value="Math Perfect Education  |  Visit www.mathperfect.in")
                include_ans = st.checkbox("📖 Append Answer Key (New Page)", value=True)
                show_marks = st.checkbox("🏅 Show Marks Box [  / 5 ]", value=True)
                custom_filename = st.text_input("💾 PDF File Prefix", value="MathPerfect_Worksheet")

            # Escape user inputs before injecting into HTML template (XSS Protection)
            safe_brand_name = sanitize_html_input(brand_name, 120)
            safe_worksheet_sub = sanitize_html_input(worksheet_sub, 150)
            safe_footer_note = sanitize_html_input(footer_note, 150)

            space_map = {"None (0 in - Questions Only)": 0, "Compact (1.5 in)": 110, "Standard (2.5 in)": 180, "Large (3.5 in)": 250, "Half-Page (4.5 in)": 320}
            space_px = space_map[work_space]
            ws_df = df[df["id"].isin(st.session_state.ws_ids)]

            q_blocks_html = ""
            for idx, (_, r) in enumerate(ws_df.iterrows(), 1):
                clean_topic = sanitize_html_input(r['Topic'].split(" ", 1)[-1], 60)
                marks_html = "<span class='marks'>[    / 5 Marks ]</span>" if show_marks else ""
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
                        <div class='ans-q-label'>Question {idx} — Step-by-Step Solution:</div>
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
                    <div class="title">{safe_brand_name}</div>
                    <div class="sub-title">{safe_worksheet_sub}</div>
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
                    <font size="3" color="#64748b">{safe_footer_note}</font>
                </div>
            </body>
            </html>"""

            # Strict path traversal & filename sanitization
            raw_prefix = os.path.basename(custom_filename)
            safe_prefix = "".join(c for c in raw_prefix if c.isalnum() or c in ("_", "-"))[:50] or "MathPerfect_Worksheet"

            col_act1, col_act2 = st.columns(2)
            with col_act1:
                if st.button("🚀 Generate & Auto-Save Branded PDF to H:\\numina-math\\worksheets", type="primary", use_container_width=True):
                    with st.spinner("Typesetting Math Perfect Education PDF with equations & branded footer..."):
                        pdf_bytes = render_mathjax_pdf(master_html, footer_note)
                        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                        filename = f"{safe_prefix}_{timestamp}.pdf"
                        saved_path = os.path.join(SAVE_DIR, filename)
                        with open(saved_path, "wb") as f:
                            f.write(pdf_bytes)
                        st.session_state["last_pdf_bytes"] = pdf_bytes
                        st.session_state["last_pdf_name"] = filename

                        record_visitor_activity(
                            name=st.session_state.visitor_name,
                            phone=st.session_state.visitor_phone,
                            email=st.session_state.visitor_email,
                            feedback="",
                            action=f"Generated PDF ({len(ws_df)} Qs)"
                        )
                        st.success(f"✅ Branded PDF automatically saved to: `{saved_path}`")

            with col_act2:
                if "last_pdf_bytes" in st.session_state:
                    st.download_button(
                        label=f"📥 Download Branded PDF ({st.session_state['last_pdf_name']})",
                        data=st.session_state["last_pdf_bytes"],
                        file_name=st.session_state["last_pdf_name"],
                        mime="application/pdf",
                        use_container_width=True
                    )
                    docx_bytes = build_worksheet_docx(
                        ws_df,
                        brand_name,
                        worksheet_sub,
                        work_space,
                        include_solutions=True
                    )
                    st.download_button(
                        label="📝 Download Editable Word (.docx)",
                        data=docx_bytes,
                        file_name=st.session_state["last_pdf_name"].replace(".pdf", ".docx"),
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        use_container_width=True
                    )
                else:
                    st.info("👈 Click **Generate & Auto-Save Branded PDF** to render equations and save to `H:\\numina-math\\worksheets`.")

            st.markdown("### 📄 Live Branded Sheet Preview")
            st.html(master_html)

# --- FEEDBACK & CONTACT SECTION (BEFORE LEAVING) ---
st.markdown(f"""
<div class="feedback-card">
    <h4 style="margin:0 0 6px 0; color:#e0e7ff;">💬 Visitor Feedback & Direct Communication</h4>
    <p style="margin:0; color:#cbd5e1; font-size:0.92rem;">
        Have questions, custom worksheet requests, or suggestions before leaving?
        Write to us directly at <strong><a href="mailto:{SUPPORT_EMAIL}" style="color:#38bdf8; text-decoration:none;">{SUPPORT_EMAIL}</a></strong>
        or leave your feedback below:
    </p>
</div>
""", unsafe_allow_html=True)

with st.form("visitor_feedback_form"):
    fb_c1, fb_c2, fb_c3 = st.columns(3)
    with fb_c1:
        fb_name = st.text_input("NAME *", value=st.session_state.visitor_name, placeholder="Your Name")
    with fb_c2:
        fb_phone = st.text_input("Phone Number", value=st.session_state.visitor_phone, placeholder="Your Phone Number")
    with fb_c3:
        fb_email = st.text_input("Email ID *", value=st.session_state.visitor_email, placeholder="Your Email ID")

    fb_text = st.text_area("Feedback / Message *", placeholder="Share your experience or request...", height=90)
    submit_fb = st.form_submit_button("📨 Send Feedback", use_container_width=True)

    if submit_fb:
        if st.session_state.feedback_submitted:
            st.info("Thank you! Your feedback has already been recorded for this session.")
        elif not fb_name.strip() or not is_valid_email(fb_email) or not fb_text.strip():
            st.error("Please provide your Name, a valid Email ID, and your Feedback message.")
        elif not is_valid_phone(fb_phone):
            st.error("Please enter a valid Phone Number.")
        else:
            record_visitor_activity(
                name=fb_name.strip(),
                phone=fb_phone.strip(),
                email=fb_email.strip(),
                feedback=fb_text.strip(),
                action="Submitted Visitor Feedback"
            )
            st.session_state.feedback_submitted = True
            st.success(f"✅ Thank you, {fb_name.strip()}! Your feedback has been logged and sent to {SUPPORT_EMAIL} / Webmaster.")

