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
    return all(ord(ch) < 128 for ch in text)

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
                    width="stretch"
                )
    elif admin_pwd:
        st.error("Invalid Webmaster Password")

def classify_grade(row):
    text = row["problem"].lower()
    length = len(row["problem"])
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


def _mp_format_math_html(raw: str) -> str:
    import html, re
    if not raw:
        return ""
    s = html.unescape(str(raw))

    def _inner_text(fragment: str) -> str:
        t = re.sub(r"<[^>]+>", " ", fragment)
        return re.sub(r"\s+", " ", t).strip()

    def _two_children(fragment: str):
        # Extract top-level child elements inside a MathML tag
        children = []
        depth = 0
        start = None
        tag_pat = re.compile(r"<(/?)([a-zA-Z0-9]+)([^>]*)>")
        for m in tag_pat.finditer(fragment):
            is_close = bool(m.group(1))
            tname = m.group(2).lower()
            attrs = m.group(3)
            self_close = attrs.rstrip().endswith("/")
            if tname in ("math", "semantics", "annotation", "annotation-xml"):
                continue
            if not is_close and not self_close:
                if depth == 0:
                    start = m.start()
                depth += 1
            elif is_close:
                depth -= 1
                if depth == 0 and start is not None:
                    children.append(fragment[start : m.end()])
                    start = None
        if len(children) >= 2:
            return children[0], children[1]
        # Fallback to leaf tokens if nested structure wasn't matched
        leaves = re.findall(r"<(?:mn|mi|mo|mtext)[^>]*>(.*?)</(?:mn|mi|mo|mtext)>", fragment, flags=re.S | re.I)
        if len(leaves) >= 2:
            return leaves[0], leaves[1]
        return None, None

    # Iteratively convert innermost MathML fractions, superscripts, subscripts, and roots
    for _ in range(8):
        changed = False

        def _sub_frac(m):
            nonlocal changed
            c1, c2 = _two_children(m.group(1))
            if c1 is not None and c2 is not None:
                changed = True
                num = _mp_format_math_html(c1)
                den = _mp_format_math_html(c2)
                return (
                    f"<span style='display:inline-block;vertical-align:middle;text-align:center;line-height:1.15;margin:0 2px;'>"
                    f"<span style='display:block;border-bottom:1px solid #111;padding:0 4px;'>{num}</span>"
                    f"<span style='display:block;padding:0 4px;'>{den}</span>"
                    f"</span>"
                )
            return m.group(0)

        s_next = re.sub(r"<mfrac[^>]*>((?:(?!<mfrac).)*?)</mfrac>", _sub_frac, s, flags=re.S | re.I)
        if s_next != s:
            s = s_next

        def _sub_sup(m):
            nonlocal changed
            c1, c2 = _two_children(m.group(1))
            if c1 is not None and c2 is not None:
                changed = True
                base = _mp_format_math_html(c1)
                exp = _mp_format_math_html(c2)
                return f"{base}<sup style='font-size:72%;line-height:0;'>{exp}</sup>"
            return m.group(0)

        s_next = re.sub(r"<msup[^>]*>((?:(?!<msup).)*?)</msup>", _sub_sup, s, flags=re.S | re.I)
        if s_next != s:
            s = s_next

        def _sub_sub(m):
            nonlocal changed
            c1, c2 = _two_children(m.group(1))
            if c1 is not None and c2 is not None:
                changed = True
                base = _mp_format_math_html(c1)
                sub = _mp_format_math_html(c2)
                return f"{base}<sub style='font-size:72%;line-height:0;'>{sub}</sub>"
            return m.group(0)

        s_next = re.sub(r"<msub[^>]*>((?:(?!<msub).)*?)</msub>", _sub_sub, s, flags=re.S | re.I)
        if s_next != s:
            s = s_next

        def _sub_sqrt(m):
            nonlocal changed
            changed = True
            rad = _mp_format_math_html(m.group(1))
            return f"&#8730;(<span style='border-top:1px solid #111;padding:0 2px;'>{rad}</span>)"

        s_next = re.sub(r"<msqrt[^>]*>((?:(?!<msqrt).)*?)</msqrt>", _sub_sqrt, s, flags=re.S | re.I)
        if s_next != s:
            s = s_next

        if not changed:
            break

    # Convert LaTeX fractions/roots if mixed in
    for _ in range(4):
        s = re.sub(
            r"\\[dt]?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}",
            lambda m: (
                f"<span style='display:inline-block;vertical-align:middle;text-align:center;line-height:1.15;margin:0 2px;'>"
                f"<span style='display:block;border-bottom:1px solid #111;padding:0 4px;'>{m.group(1).strip()}</span>"
                f"<span style='display:block;padding:0 4px;'>{m.group(2).strip()}</span>"
                f"</span>"
            ),
            s,
        )
    s = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r"&#8730;(\1)", s)

    # Strip outer MathML wrapper/layout tags while keeping HTML formatting tags
    s = re.sub(r"</?(?:math|semantics|mrow|mstyle|mpadded|menclose|mfenced)[^>]*>", "", s, flags=re.I)
    s = re.sub(r"</?(?:mi|mn|mo|mtext)[^>]*>", "", s, flags=re.I)

    for k, v in {
        r"\times": "&times;",
        r"\div": "&divide;",
        r"\pm": "&plusmn;",
        r"\leq": "&le;",
        r"\geq": "&ge;",
        r"\neq": "&ne;",
        r"\pi": "&pi;",
        "$$": "",
        "$": "",
    }.items():
        s = s.replace(k, v)
    return s

def render_mathjax_pdf(html_content: str, footer_text: str) -> bytes:
    html_content = _mp_format_math_html(html_content)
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

@st.cache_data
def load_data():
    import glob, json
    parquet_path = os.path.join(BASE_DIR, "numina_filtered.parquet")
    if os.path.exists(parquet_path):
        df = pd.read_parquet(parquet_path).copy()
        if 'problem' in df.columns and 'solution' in df.columns:
            df = df[df['problem'].apply(is_english_ascii) & df['solution'].apply(is_english_ascii)].reset_index(drop=True)
        df["id"] = df.index + 1
        if 'Grade' not in df.columns:
            df["Grade"] = df["grade"].astype(str) if 'grade' in df.columns else df.apply(classify_grade, axis=1)
        if 'Topic' not in df.columns:
            if 'chapter' in df.columns:
                df["Topic"] = df["chapter"].astype(str)
            elif 'problem' in df.columns:
                df["Topic"] = df["problem"].apply(classify_topic)
            else:
                df["Topic"] = "General"
        return df

    rows = []
    seen_q = set()
    json_files = sorted(glob.glob(os.path.join(BASE_DIR, "data", "mathperfect_final", "*.json"))) + \
                 sorted(glob.glob(os.path.join(BASE_DIR, "data", "staged", "*.json")))
    for p in json_files:
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                for r in data:
                    q_txt = str(r.get("q") or r.get("problem") or "").strip()
                    if not q_txt or q_txt in seen_q:
                        continue
                    seen_q.add(q_txt)
                    opts = r.get("options", [])
                    opt_block = ("\n" + "\n".join(opts)) if opts else ""
                    ans_txt = str(r.get("a") or r.get("answer") or "").strip()
                    sol_txt = str(r.get("solution") or "").strip()
                    full_sol = f"Answer: {ans_txt}" + (f"\n\n{sol_txt}" if sol_txt else "")
                    rows.append({
                        "qid": r.get("qid", ""),
                        "problem": q_txt + opt_block,
                        "solution": full_sol,
                        "Grade": str(r.get("grade", "Class 6")),
                        "Topic": str(r.get("chapter", "Number System")),
                        "Subtopic": str(r.get("subtopic", "")),
                        "Level": str(r.get("level", "Standard")),
                    })
        except Exception:
            pass

    if not rows:
        rows = [
            {"qid": "MP-G06-NUM-0001", "problem": "What is 15 + 27?", "solution": "Answer: 42", "Grade": "Class 6", "Topic": "Number System", "Subtopic": "", "Level": "Foundation"},
            {"qid": "MP-G07-ALG-0002", "problem": "Solve for x: 2x + 6 = 18", "solution": "Answer: x = 6\n\nSubtract 6 from both sides to get 2x = 12, then divide by 2.", "Grade": "Class 7", "Topic": "Algebra", "Subtopic": "Linear Equations", "Level": "Foundation"},
        ]

    df = pd.DataFrame(rows)
    df = df[df['problem'].apply(is_english_ascii) & df['solution'].apply(is_english_ascii)].reset_index(drop=True)
    df["id"] = df.index + 1
    return df

try:
    df = load_data()
except Exception as _load_err:
    st.error(f"load_data() failed: {type(_load_err).__name__}: {_load_err}")
    df = pd.DataFrame([
        {
            "qid": "MP-G06-NUM-0001",
            "problem": "What is 15 + 27?",
            "solution": "Answer: 42",
            "Grade": "Class 6",
            "Topic": "Number System",
            "Subtopic": "Addition",
            "Level": "Foundation",
            "id": 1,
        }
    ])

# Branded Hero Banner
st.markdown(f"""
<div class="hero-banner">
    <div class="hero-title">🏆 Math Perfect Education — Worksheet Studio</div>
    <div class="hero-sub">Grade-Wise Problem Bank • Step-by-Step Solutions • Branded Printable PDFs (www.mathperfect.in)</div>
    <div class="quote-pill">{st.session_state.daily_quote}</div>
</div>
""", unsafe_allow_html=True)

# Top Filter Controls & Live Metrics (Includes Passive Visit Counter)
col_f1, col_f2, col_f3, col_m1, col_m2, col_m3 = st.columns([2, 2, 2, 1.1, 1.1, 1.1])
with col_f1:
    selected_grade = st.selectbox("🎯 Grade Level", ["All Grades"] + sorted(df["Grade"].unique()))
with col_f2:
    selected_topic = st.selectbox("🧭 Math Domain", ["All Topics"] + sorted(df["Topic"].unique()))
with col_f3:
    search = st.text_input("🔎 Search Concept", placeholder="e.g., triangle, prime, quadratic...")

filtered = df.copy()
if selected_grade != "All Grades":
    filtered = filtered[filtered["Grade"] == selected_grade]
if selected_topic != "All Topics":
    filtered = filtered[filtered["Topic"] == selected_topic]
if search:
    # regex=False prevents ReDoS (Regular Expression Denial of Service) attacks
    filtered = filtered[filtered["problem"].str.contains(search, case=False, na=False, regex=False)]

with col_m1:
    st.markdown(f"<div class='stat-card'><div class='stat-num'>{len(filtered)}</div><div class='stat-lbl'>Matching</div></div>", unsafe_allow_html=True)
with col_m2:
    st.markdown(f"<div class='stat-card'><div class='stat-num' style='color:#fbbf24;'>{len(st.session_state.ws_ids)}</div><div class='stat-lbl'>Worksheet</div></div>", unsafe_allow_html=True)
with col_m3:
    st.markdown(f"<div class='stat-card'><div class='stat-num' style='color:#34d399;'>{total_visits}</div><div class='stat-lbl'>Site Visits</div></div>", unsafe_allow_html=True)

st.write("")

tab1, tab2, tab3 = st.tabs([
    "🏆 Apex Olympiad Studio",
    "🚧 Today's Questions (Work in Progress)",
    "📚 General & Worksheet Questions",
])

# --- TAB 1: GRADE-WISE BANK (FREE TO BROWSE) ---
with tab1:
    c1, c2, c3 = st.columns([3, 1.3, 1.3])
    with c1:
        st.caption("Browse freely and select problems to build a custom Math Perfect Education practice sheet.")
    with c2:
        if st.button("⚡ Quick-Pick 5 Problems", type="primary", width="stretch"):
            picks = filtered["id"].sample(min(5, len(filtered))).tolist()
            for pid in picks:
                if pid not in st.session_state.ws_ids:
                    st.session_state.ws_ids.append(pid)
            st.rerun()
    with c3:
        if st.button("🎯 Quick-Pick 10 Problems", width="stretch"):
            picks = filtered["id"].sample(min(10, len(filtered))).tolist()
            for pid in picks:
                if pid not in st.session_state.ws_ids:
                    st.session_state.ws_ids.append(pid)
            st.rerun()

    page_size = 8
    total_pages = max(1, (len(filtered) - 1) // page_size + 1)
    page = st.number_input("📄 Page", min_value=1, max_value=total_pages, value=1)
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
            with st.expander("💡 Reveal Step-by-Step Solution"):
                st.markdown(format_math_web(row["solution"]))
        with col_right:
            st.write("")
            st.write("")
            if row["id"] in st.session_state.ws_ids:
                if st.button("✅ Selected", key=f"rm_{row['id']}", width="stretch"):
                    st.session_state.ws_ids.remove(row["id"])
                    st.rerun()
            else:
                if st.button("➕ Add", key=f"ad_{row['id']}", width="stretch"):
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
            if st.button("🗑️ Clear Worksheet", width="stretch"):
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

                submitted_reg = st.form_submit_button("✅ Unlock PDF Studio", type="primary", width="stretch")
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
                ans_html = "<div style='page-break-before: always;'></div><h2 class='ans-title'>ANSWER KEY & STEP-BY-STEP SOLUTIONS</h2><div style='background:#fff8e1;border:1px solid #f59e0b;padding:8px 12px;margin-bottom:12px;font-size:12px;'><strong>Notice:</strong> If you find any error in a question or solution, note its <strong>Q ID</strong> below and submit an error report at <strong>www.mathperfect.in</strong>.</div>"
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
                if st.button("🚀 Generate & Auto-Save Branded PDF to H:\\numina-math\\worksheets", type="primary", width="stretch"):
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
                        width="stretch"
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
    submit_fb = st.form_submit_button("📨 Send Feedback", width="stretch")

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


# --- MATHML & FRACTION CLEANER FOR PDF EXPORT ---
def _mp_clean_math_for_pdf(text: str) -> str:
    import html, re
    if not text:
        return ""
    s = html.unescape(str(text))

    # Convert common MathML fractions <mfrac><num>...</num><den>...</den></mfrac> -> (num/den)
    def _repl_mfrac(m):
        inner = m.group(1)
        parts = re.findall(r"<(?:mn|mi|mo|mtext|mrow)[^>]*>(.*?)</(?:mn|mi|mo|mtext|mrow)>", inner, flags=re.S | re.I)
        if len(parts) >= 2:
            num = re.sub(r"<[^>]+>", "", parts[0]).strip()
            den = re.sub(r"<[^>]+>", "", parts[1]).strip()
            return f"({num}/{den})" if (" " in num or " " in den) else f"{num}/{den}"
        return re.sub(r"<[^>]+>", " ", inner).strip()

    s = re.sub(r"<mfrac[^>]*>(.*?)</mfrac>", _repl_mfrac, s, flags=re.S | re.I)

    # Convert MathML superscripts <msup><base>x</base><exp>2</exp></msup> -> x^(2)
    def _repl_msup(m):
        parts = re.findall(r"<(?:mn|mi|mo|mtext|mrow)[^>]*>(.*?)</(?:mn|mi|mo|mtext|mrow)>", m.group(1), flags=re.S | re.I)
        if len(parts) >= 2:
            b = re.sub(r"<[^>]+>", "", parts[0]).strip()
            e = re.sub(r"<[^>]+>", "", parts[1]).strip()
            sup_map = {"0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹"}
            if e in sup_map:
                return f"{b}{sup_map[e]}"
            return f"{b}^({e})"
        return re.sub(r"<[^>]+>", "", m.group(1)).strip()

    s = re.sub(r"<msup[^>]*>(.*?)</msup>", _repl_msup, s, flags=re.S | re.I)

    # Convert MathML square roots <msqrt>...</msqrt> -> √(...)
    s = re.sub(
        r"<msqrt[^>]*>(.*?)</msqrt>",
        lambda m: f"√({re.sub(r'<[^>]+>', '', m.group(1)).strip()})",
        s,
        flags=re.S | re.I,
    )

    # Strip remaining MathML / HTML tags cleanly
    s = re.sub(r"<[^>]+>", " ", s)

    # Convert LaTeX fractions \frac{a}{b}, \dfrac{a}{b}, \tfrac{a}{b} -> a/b
    for _ in range(3):
        s = re.sub(
            r"\\[dt]?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}",
            lambda m: f"({m.group(1).strip()}/{m.group(2).strip()})"
            if (" " in m.group(1).strip() or " " in m.group(2).strip())
            else f"{m.group(1).strip()}/{m.group(2).strip()}",
            s,
        )

    # Convert LaTeX \sqrt{x} -> √(x) and common operators
    s = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r"√(\1)", s)
    replacements = {
        r"\times": "×",
        r"\div": "÷",
        r"\pm": "±",
        r"\leq": "≤",
        r"\geq": "≥",
        r"\neq": "≠",
        r"\approx": "≈",
        r"\pi": "π",
        r"\degree": "°",
        r"^\circ": "°",
        r"\left": "",
        r"\right": "",
        "$$": "",
        "$": "",
    }
    for k, v in replacements.items():
        s = s.replace(k, v)

    s = re.sub(r"\s+", " ", s).strip()
    return s


# --- 3-TABS SETUP V3: APEX OLYMPIAD | TODAYS QUESTIONS (WIP) | WORKSHEET & GENERAL QUESTIONS ---
def _mp_get_admin_passcode() -> str:
    import os
    try:
        if "admin_passcode" in st.secrets:
            return str(st.secrets["admin_passcode"])
    except Exception:
        pass
    return os.environ.get("MATHPERFECT_ADMIN_PASSCODE", "MP-ADMIN-2026")

def _mp_load_dataset_pool(include_locked_second_dataset: bool = False):
    if not bool(st.session_state.get('mp_admin_unlocked', False)):
        return []
    import glob, json, os
    pool = []
    seen = set()
    dirs = [
        os.path.join(BASE_DIR, "data", "mathperfect_final"),
        BASE_DIR,
    ]
    if include_locked_second_dataset:
        dirs.insert(1, r"H:\MATH WEBSITE\MATH DATA SET1")
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for p in sorted(glob.glob(os.path.join(d, "*.json"))):
            fname = os.path.basename(p).lower()
            if (not include_locked_second_dataset) and any(k in (p.lower() + " " + fname) for k in ("maths-grade-school", "math data set1", "pt-sk")):
                continue
            try:
                if os.path.getsize(p) > 35 * 1024 * 1024:
                    continue
                with open(p, "r", encoding="utf-8", errors="ignore") as fh:
                    data = json.load(fh)
            except Exception:
                continue
            rows = data if isinstance(data, list) else (data.get("questions") or data.get("items") or data.get("data") or [])
            if not isinstance(rows, list):
                continue
            for idx, r in enumerate(rows):
                if not isinstance(r, dict):
                    continue
                q_txt = str(r.get("q") or r.get("question") or r.get("problem") or "").strip()
                if not q_txt:
                    continue
                qid = str(r.get("qid") or r.get("id") or f"{fname}-{idx}")
                key = (qid, q_txt[:100].lower())
                if key in seen:
                    continue
                seen.add(key)
                item = dict(r)
                item.setdefault("qid", qid)
                item.setdefault("_file", fname)
                pool.append(item)
    return pool

def _mp_build_clean_worksheet_pdf(items: list, title: str = "Math Perfect Practice Worksheet") -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    def _safe_latin(txt: str) -> str:
        cleaned = _mp_clean_math_for_pdf(txt)
        # Map Unicode math symbols cleanly if core font is latin-1
        unicode_fallbacks = {
            "×": "x",
            "÷": "/",
            "±": "+/-",
            "≤": "<=",
            "≥": ">=",
            "≠": "!=",
            "≈": "~=",
            "√": "sqrt",
            "π": "pi",
            "°": " deg",
            "⁰": "^0",
            "¹": "^1",
            "²": "^2",
            "³": "^3",
            "⁴": "^4",
            "⁵": "^5",
            "⁶": "^6",
            "⁷": "^7",
            "⁸": "^8",
            "⁹": "^9",
            "–": "-",
            "—": "-",
            "’": "'",
            "“": '"',
            "”": '"',
        }
        for u, asc in unicode_fallbacks.items():
            cleaned = cleaned.replace(u, asc)
        return cleaned.encode("latin-1", errors="replace").decode("latin-1")

    # Header
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 10, _safe_latin(title), ln=True, align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, "www.mathperfect.in", ln=True, align="C")
    pdf.ln(4)

    # Student Question Section — NO Q ID printed here
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Questions", ln=True)
    pdf.ln(2)

    for idx, it in enumerate(items, start=1):
        pdf.set_font("Helvetica", "B", 10)
        q_body = _safe_latin(it.get("q", ""))
        pdf.multi_cell(0, 6, f"Q{idx}. {q_body}")
        opts = it.get("options") or []
        if isinstance(opts, list) and opts:
            pdf.set_font("Helvetica", "", 10)
            for opt_i, opt_val in enumerate(opts):
                label = chr(65 + opt_i) if opt_i < 26 else str(opt_i + 1)
                pdf.multi_cell(0, 5, f"    ({label}) {_safe_latin(str(opt_val))}")
        pdf.ln(2)

    # Answer Key Section — Includes top error-report banner + Q ID per item
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "Answer Key & Solutions", ln=True)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(
        0,
        5,
        "Notice: If you find any error or discrepancy in a question or answer, please note its Q ID below and submit an error report at www.mathperfect.in.",
    )
    pdf.ln(3)

    for idx, it in enumerate(items, start=1):
        qid_str = _safe_latin(str(it.get("qid") or "N/A"))
        ans_str = _safe_latin(str(it.get("a") or "Answer not provided."))
        pdf.set_font("Helvetica", "B", 10)
        pdf.multi_cell(0, 6, f"Q{idx}. [Q ID: {qid_str}]")
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 5, f"Answer: {ans_str}")
        pdf.ln(2)

    pdf.set_y(-15)
    pdf.set_font("Helvetica", "I", 8)
    pdf.cell(0, 10, "Generated by Math Perfect Education - www.mathperfect.in", align="C")
    raw_out = pdf.output(dest="S")
    return bytes(raw_out) if isinstance(raw_out, (bytes, bytearray)) else raw_out.encode("latin-1")

if "mp_admin_unlocked" not in st.session_state:
    st.session_state.mp_admin_unlocked = False

if "mp_worksheet_items" not in st.session_state:
    st.session_state.mp_worksheet_items = []

_is_admin_unlocked = bool(st.session_state.get("mp_admin_unlocked", False))
_pool_3t = (
    _mp_load_dataset_pool(include_locked_second_dataset=True)
    if _is_admin_unlocked
    else []
)

with t_today_wip:
    st.subheader("Today's Questions - Work in Progress (Admin Only)")
    st.info("Work in Progress: Today's dataset pipeline is actively being curated and remains Admin-gated.")

    unlocked_now = bool(st.session_state.get("mp_admin_unlocked", False))

    if not unlocked_now:
        code_in = st.text_input("Admin Passcode", type="password", key="mp_admin_code_input")
        if st.button("Unlock WIP Questions", key="mp_unlock_btn"):
            if code_in == _mp_get_admin_passcode():
                st.session_state.mp_admin_unlocked = True
                st.rerun()
            else:
                st.error("Invalid Admin passcode.")
    else:
        wip_pool = _mp_load_dataset_pool(include_locked_second_dataset=True)
        top_a, top_b = st.columns([4, 1])
        with top_a:
            st.success(f"Admin unlocked (WIP) - {len(wip_pool):,} dataset items staged.")
        with top_b:
            if st.button("Lock Tab", key="mp_lock_btn"):
                st.session_state.mp_admin_unlocked = False
                st.rerun()

        today_q = st.text_input("Filter WIP dataset questions", key="today_admin_filter").strip().lower()
        vis_today = [
            r for r in wip_pool
            if not today_q
            or today_q in str(r.get("q", "")).lower()
            or today_q in str(r.get("qid", "")).lower()
        ]

        for i, r in enumerate(vis_today[:20]):
            qid = str(r.get("qid", f"WIP-{i+1}"))
            q_text = str(r.get("q", ""))
            ans_text = str(r.get("answer", ""))
            with st.container(border=True):
                c1, c2 = st.columns([5, 1])
                with c1:
                    st.markdown(f"**{qid}** - {q_text}")
                    if ans_text:
                        st.caption(f"Answer: {ans_text}")
                with c2:
                    if st.button("Add to WS", key=f"add_ws_wip_{i}_{qid}"):
                        ws_items = st.session_state.setdefault("mp_worksheet_items", [])
                        if not any(x.get("qid") == r.get("qid") and x.get("q") == r.get("q") for x in ws_items):
                            ws_items.append(r)
                            st.toast("Added to Worksheet")

with t_general:
    st.subheader(f"📚 General Questions ({len(_pool_3t):,} available) & Worksheet PDF Export")
    if st.session_state.mp_worksheet_items:
        st.success(f"Active Worksheet Queue: **{len(st.session_state.mp_worksheet_items)}** questions (PDF hides Q IDs on questions and includes Q IDs + error report notice on the Answer Key)")
        ws_title = st.text_input("Worksheet Title", value="Math Perfect Practice Worksheet", key="mp_ws_pdf_title")
        col_dl, col_clr = st.columns([3, 1])
        with col_dl:
            try:
                pdf_bytes = _mp_build_clean_worksheet_pdf(st.session_state.mp_worksheet_items, title=ws_title)
                st.download_button(
                    "⬇️ Download Clean PDF (No QID on Questions | QID + Report Notice in Answer Key)",
                    data=pdf_bytes,
                    file_name="mathperfect_worksheet.pdf",
                    mime="application/pdf",
                    key="mp_dl_clean_pdf",
                )
            except Exception as pdf_err:
                st.error(f"PDF export error: {pdf_err}")
        with col_clr:
            if st.button("Clear Worksheet", key="mp_clear_ws_v3"):
                st.session_state.mp_worksheet_items = []
                st.rerun()

    gen_q = st.text_input("Search all general questions or Q ID", key="mp_general_search").strip().lower()
    gen_grade = st.text_input("Filter by Grade / Class (optional)", key="mp_general_grade").strip().lower()
    vis_gen = [
        r for r in _pool_3t
        if (not gen_q or gen_q in str(r.get("q", "")).lower() or gen_q in str(r.get("qid", "")).lower())
        and (not gen_grade or gen_grade in str(r.get("grade", "")).lower() or gen_grade in str(r.get("class", "")).lower())
    ]
    st.write(f"Showing **{len(vis_gen):,}** general questions")
    for i, r in enumerate(vis_gen[:25]):
        with st.container(border=True):
            c1, c2 = st.columns([5, 1])
            with c1:
                st.markdown(f"**{r.get('qid', '')}** [{r.get('grade', 'General')} • {r.get('chapter', 'Practice')}] — {_mp_clean_math_for_pdf(r.get('q', ''))}")
                if r.get("a"):
                    with st.expander("Answer / Solution"):
                        st.write(_mp_clean_math_for_pdf(r.get("a", "")))
            with c2:
                if st.button("Add to WS", key=f"add_ws_gen_{i}_{r.get('qid', i)}"):
                    if not any(x.get("qid") == r.get("qid") and x.get("q") == r.get("q") for x in st.session_state.mp_worksheet_items):
                        st.session_state.mp_worksheet_items.append(r)
                        st.toast("Added to Worksheet")
