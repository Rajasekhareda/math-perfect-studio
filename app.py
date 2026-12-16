"""Math Perfect Studio | www.mathperfect.in"""

import base64
import hashlib
import hmac
import html
import io
import json
import math
import os
import re
import time
from datetime import date
from pathlib import Path

import streamlit as st
import ziamath
from fpdf import FPDF
from PIL import Image
from datetime import datetime
from github_sync import (
    github_configured,
    list_github_json_files,
    pull_json_from_github,
    push_json_to_github,
)
try:
    from ai_cleaner_engine import clean_question_batch, strip_option_prefix
except Exception as _ai_imp_err:
    _AI_CLEANER_ERR = str(_ai_imp_err)

    def strip_option_prefix(opt: str) -> str:
        return re.sub(r"^(?:option\s*)?\(?[A-Da-d1-4]\s*[).:\-]\s*", "", str(opt).strip(), flags=re.I).strip()

    def clean_question_batch(*args, **kwargs):
        raise RuntimeError(f"AI Cleaner unavailable: {_AI_CLEANER_ERR}")

# Plain SVG paths, which the PDF library can draw.
ziamath.config.svg2 = False

# ---------------------------------------------------------------------------
# Settings & Constants
# ---------------------------------------------------------------------------
SITE = "www.mathperfect.in"
ROOT_DIR = Path(__file__).resolve().parent

MAJOR_TABS = ["Admin", "Teacher", "Student"]
CAT_ICONS = {"Grade wise Math worksheets": "🏅", "General Olympic": "🛡️", "Apex Olympiad": "👑"}
CAT_LABELS = {
    "Grade wise Math worksheets": "General (Grade-wise)",
    "General Olympic": "Olympiad",
    "Apex Olympiad": "APx (Apex Olympiad)",
}
QUESTION_CATEGORIES = list(CAT_ICONS.keys())
RAW_DATA_FOLDERS = ["mathperfect final", "Numina", "Olympiad", "TextBook"]
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".streamlit", "user_data", "waste", ".devcontainer"}

NO_GRADE = "Grade not specified"
PAGE_SIZE = 5
DIFFICULTY_ORDER = ["Easy", "Basic", "Standard", "Medium", "Moderate", "Hard", "Advanced"]
BLOOM_ORDER = ["Remember", "Remembering", "Understand", "Understanding", "Apply", "Applying",
               "Analyze", "Analyse", "Analyzing", "Evaluate", "Evaluating", "Create", "Creating"]
FILTERS = [("grade", "Grade"), ("chapter", "Chapter"), ("topic", "Topic"),
           ("difficulty", "Difficulty Level"), ("bloom", "Bloom's Taxonomy Level")]

SETTINGS_FILE = ROOT_DIR / "user_data" / "settings.json"
DEFAULT_ADMIN_PASSWORD = "MathPerfect@2026"   # change it in Admin > Passwords
DEFAULT_ORG = "MathPerfect"

# ---------------------------------------------------------------------------
# Saved Settings (organisation, logo, passwords)
# ---------------------------------------------------------------------------
def load_settings():
    try: return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception: return {}

def save_settings(**changes):
    settings = load_settings()
    settings.update(changes)
    try:
        SETTINGS_FILE.parent.mkdir(exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(settings), encoding="utf-8")
        return True
    except OSError:
        return False

def hash_password(password, salt=None):
    salt = salt or os.urandom(16).hex()
    return salt + ":" + hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()

def configured_secret(name):
    try: value = st.secrets.get(name, "")
    except Exception: value = ""   # no secrets file
    return str(value or os.environ.get(name, ""))

def check_password(role, entered):
    """Secrets/environment first, then the password saved by the admin, then the admin default."""
    fixed = configured_secret(f"{role.upper()}_PASSWORD")
    if fixed: return hmac.compare_digest(entered.encode(), fixed.encode())
    saved = load_settings().get(f"{role}_hash")
    if saved: return hmac.compare_digest(hash_password(entered, saved.split(":")[0]), saved)
    return role == "admin" and entered == DEFAULT_ADMIN_PASSWORD

def has_password(role):
    return role == "admin" or bool(configured_secret(f"{role.upper()}_PASSWORD") or load_settings().get(f"{role}_hash"))

def saved_logo():
    data = load_settings().get("logo", "")
    return base64.b64decode(data) if data else b""

def read_logo(upload):
    """PNG bytes of an uploaded logo, or None if the file is not a usable image."""
    try:
        image = Image.open(upload).convert("RGBA")
        image.thumbnail((600, 600))
        out = io.BytesIO()
        image.save(out, "PNG")
        return out.getvalue()
    except Exception:
        return None

def branding_inputs(prefix):
    """Ask for the organisation name and logo used on a PDF."""
    name = st.text_input("Name of the organisation / school", load_settings().get("org_name", DEFAULT_ORG), key=f"{prefix}_org")
    upload = st.file_uploader("Logo (PNG or JPG)", type=["png", "jpg", "jpeg"], key=f"{prefix}_logo")
    logo = saved_logo()
    if upload is not None:
        logo = read_logo(upload)
        if logo is None:
            st.error("That file is not a readable image.")
            logo = b""
    elif logo:
        st.caption("The saved logo will be used.")
    return name.strip() or DEFAULT_ORG, logo

# ---------------------------------------------------------------------------
# Question Bank
# ---------------------------------------------------------------------------
def first_value(item, *keys):
    for key in keys:
        value = item.get(key)
        if value is not None and value != "" and value != [] and value != {}: return value
    return ""

# A single backslash in JSON turns "\frac" into a form-feed + "rac" (and similar).
# These patterns restore such commands in memory only; the JSON files are never changed.
LATEX_REPAIRS = [
    (re.compile(r"\x0c(?=rac|orall)"), r"\\f"),
    (re.compile(r"\x08(?=eta|ar\b|ar\{|egin|inom)"), r"\\b"),
    (re.compile(r"\t(?=imes|heta|ext\{|riangle|an\b|au\b)"), r"\\t"),
    (re.compile(r"\r(?=ight|ho\b|angle)"), r"\\r"),
]

def clean_text(value):
    s = str(value)
    for pattern, repl in LATEX_REPAIRS:
        s = pattern.sub(repl, s)
    return re.sub(r"<br\s*/?>", "\n", s, flags=re.I).strip()

def normalize_grade(raw_grade, rel_path=""):
    text = f"{raw_grade} {rel_path}".strip()
    match = re.search(r"(?<![a-z])(?:grade|class|std|g|c)\s*[-_:]?\s*0*(1[0-2]|[1-9])(?!\d)", text, re.I)
    if not match: match = re.fullmatch(r"\s*0*(1[0-2]|[1-9])\s*", str(raw_grade))
    return f"Grade {int(match.group(1))}" if match else NO_GRADE

def classify_tab(item, rel_lower):
    meta = " ".join(str(item.get(k, "")) for k in ("track", "portal", "source", "category", "exam", "level")).lower()
    if any(k in rel_lower for k in ("numina", "ai_approved_latest")) or any(k in meta for k in ("apex", "numina", "iit", "jee")): return "Apex Olympiad"
    if "olympiad" in rel_lower or any(k in meta for k in ("olympiad", "olympic", "imo")): return "General Olympic"
    return "Grade wise Math worksheets"

def parse_options(raw):
    """Return [(key, text)] in display order."""
    if isinstance(raw, dict):
        pairs = [(str(k).strip(), raw[k]) for k in sorted(raw, key=lambda k: str(k).strip().upper())]
    elif isinstance(raw, list):
        pairs = [(str(o.get("key") or o.get("label") or "") if isinstance(o, dict) else "", o) for o in raw]
    else:
        return []
    out = []
    for key, opt in pairs:
        if isinstance(opt, dict): opt = opt.get("text", opt.get("value", ""))
        if opt is None or not str(opt).strip(): continue
        out.append((key.strip(), clean_text(opt)))
    return out

def _norm(s):
    return re.sub(r"\s+|\$|\\\(|\\\)|\\\[|\\\]", "", str(s)).rstrip(".")

def resolve_answer(options, answer, raw_options):
    """Index of the correct option, or None if the answer cannot be matched without guessing."""
    if len(options) < 2: return None
    texts = [t for _, t in options]

    # 1. Option explicitly flagged as correct
    if isinstance(raw_options, list):
        flagged = [o for o in raw_options if isinstance(o, dict) and (o.get("is_correct") or o.get("correct")) is True]
        if len(flagged) == 1:
            target = clean_text(flagged[0].get("text", flagged[0].get("value", "")))
            if target in texts: return texts.index(target)

    ans = str(answer).strip()
    if not ans: return None

    # 2. Answer is the option text (exact, then case-insensitive if unambiguous)
    for fold in (lambda s: s, str.lower):
        hits = [i for i, t in enumerate(texts) if fold(_norm(t)) == fold(_norm(ans))]
        if len(hits) == 1: return hits[0]

    # 3. Answer is the option's own key, or a letter such as "B", "(b)", "Option C", "B) 12"
    keys = [k.lower().strip("().") for k, _ in options]
    token = re.fullmatch(r"(?:option|ans(?:wer)?)?\s*[:\-]?\s*\(?([A-Za-z0-9])\)?[.)]?", ans, re.I)
    rest = ""
    if not token:
        token = re.match(r"(?:option\s*)?\(?([A-Ha-h])[).:]\s+(.*)", ans, re.I | re.S)
        rest = token.group(2) if token else ""
    if not token: return None
    letter = token.group(1).lower()
    index = None
    if letter in keys:
        index = keys.index(letter)
    elif letter.isalpha():
        position = ord(letter) - ord("a")
        if position < len(texts): index = position
    if index is not None and rest and _norm(rest).lower() not in _norm(texts[index]).lower():
        return None
    return index

@st.cache_resource(show_spinner="Loading question banks...")
def load_all_questions():
    questions, seen, bad_files, file_report = [], set(), [], []
    def _is_public_bank_file(p: Path) -> bool:
        parts = p.relative_to(ROOT_DIR).parts[:-1]
        if any(part in SKIP_DIRS for part in parts):
            return False
        # Ignore uncleaned raw staging folders under data/<folder>; only load data/approved/... or root JSONs
        if len(parts) >= 2 and parts[0].lower() == "data" and parts[1] in RAW_DATA_FOLDERS:
            return False
        return True

    json_files = sorted(p for p in ROOT_DIR.rglob("*.json") if _is_public_bank_file(p))
    for path in json_files:
        try: raw = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
        except Exception as error:
            bad_files.append(f"{path.relative_to(ROOT_DIR)}: {error}")
            continue
        items = raw if isinstance(raw, list) else next((v for v in raw.values() if isinstance(v, list)), []) if isinstance(raw, dict) else []
        rel_lower = str(path.relative_to(ROOT_DIR)).replace("\\", "/").lower()
        entry = {"File": str(path.relative_to(ROOT_DIR)), "Records": len(items), "Loaded": 0,
                 "Repeats skipped": 0, "No question text": 0, "Quiz MCQs": 0, "Grades": set()}
        file_report.append(entry)
        for item in items:
            if not isinstance(item, dict):
                entry["No question text"] += 1
                continue
            text = clean_text(first_value(item, "q", "question_text", "question"))
            if not text:
                entry["No question text"] += 1
                continue
            raw_grade = first_value(item, "grade", "grade_level")
            raw_options = first_value(item, "options", "cleaned_options")
            options = parse_options(raw_options)
            grade = normalize_grade(raw_grade, rel_lower)
            category = classify_tab(item, rel_lower)
            dedup = (text.lower(), grade, category, json.dumps([t for _, t in options]))
            if dedup in seen:
                entry["Repeats skipped"] += 1
                continue
            seen.add(dedup)
            answer = clean_text(first_value(item, "a", "answer", "verified_correct_answer"))
            chapter = str(first_value(item, "chapter", "subject_topic", "topic") or "General Mathematics").strip()
            topic = str(first_value(item, "topic", "subtopic", "sub_topic")).strip()
            questions.append({
                "uid": hashlib.sha1("|".join(dedup).encode("utf-8", "replace")).hexdigest()[:16],
                "category": category,
                "grade": grade,
                "chapter": chapter,
                "topic": "" if topic == chapter else topic,
                "difficulty": str(first_value(item, "level", "difficulty") or "Standard").strip().title(),
                "bloom": str(first_value(item, "bloom", "bloom_level", "blooms_level", "bloom_taxonomy",
                                         "blooms_taxonomy", "blooms", "cognitive_level")).strip().title(),
                "question": text,
                "options": [t for _, t in options],
                "correct": resolve_answer(options, answer, raw_options),
                "answer": answer,
                "solution": clean_text(first_value(item, "solution", "concise_solution", "explanation")),
            })
            entry["Loaded"] += 1
            entry["Quiz MCQs"] += int(is_mcq(questions[-1]))
            entry["Grades"].add(grade)
    for entry in file_report:
        entry["Grades"] = ", ".join(sort_values("grade", entry["Grades"]))
    by_tab = {tab: [q for q in questions if q["category"] == tab] for tab in QUESTION_CATEGORIES}
    return questions, by_tab, bad_files, file_report

def is_mcq(q):
    return q["correct"] is not None

def sort_values(field, values):
    order = {"difficulty": DIFFICULTY_ORDER, "bloom": BLOOM_ORDER}.get(field)
    def key(v):
        if order: return (order.index(v) if v in order else len(order), 0, v)
        number = re.search(r"\d+", v) if field == "grade" else None
        return (0, int(number.group()) if number else 99, v.lower())
    return sorted(values, key=key)

# ---------------------------------------------------------------------------
# Mathematics Parsing (shared by web and PDF)
# ---------------------------------------------------------------------------
MATH_RE = re.compile(
    r"\$\$(?P<d1>.+?)\$\$"
    r"|\\\[(?P<d2>.+?)\\\]"
    r"|(?P<env>\\begin\{(?P<name>[a-zA-Z]+\*?)\}.+?\\end\{(?P=name)\})"
    r"|\\\((?P<i1>.+?)\\\)"
    r"|(?<![\\$])\$(?!\s)(?P<i2>(?:\\.|[^$\\])+?)(?<!\s)\$(?!\d)",
    re.S,
)

def _brace_tokens(text):
    """Split on spaces, but never inside { }."""
    tokens, current, depth = [], "", 0
    for ch in text:
        if ch == "{": depth += 1
        elif ch == "}": depth = max(depth - 1, 0)
        if ch.isspace() and depth == 0:
            if current: tokens.append(current)
            tokens.append(ch)
            current = ""
        else:
            current += ch
    if current: tokens.append(current)
    return tokens

def _is_mathy(token):
    core = token.strip(".,;:?!")
    if not core: return False
    if re.search(r"\\[a-zA-Z]+|\^|_\{", core): return True
    return bool(re.fullmatch(r"[\d\s+\-*/=<>().,|\[\]{}]+|\(?-?\d*[a-zA-Z]\)?", core))

def _bare_segments(text):
    """Find LaTeX written without $ delimiters, e.g. 'Solve \\frac{x}{2} = 4'."""
    if not re.search(r"\\[a-zA-Z]+|\^|_\{", text): return [("text", text)]
    segments, plain, run = [], "", []

    def flush():
        nonlocal plain, run
        tail = ""
        while run and run[-1].isspace(): tail = run.pop() + tail
        body = "".join(run)
        if re.search(r"\\[a-zA-Z]+|\^|_\{", body):
            punct = re.search(r"[.,;:?!]+$", body)
            end = punct.group() if punct else ""
            if end: body = body[:-len(end)]
            if plain: segments.append(("text", plain))
            segments.append(("inline", body))
            plain = end + tail
        else:
            plain += body + tail
        run = []

    for token in _brace_tokens(text):
        if (run if token.isspace() else _is_mathy(token)):
            run.append(token)
        else:
            flush()
            plain += token
    flush()
    if plain: segments.append(("text", plain))
    return segments

def split_math(text):
    """[(kind, content)] where kind is 'text', 'inline' or 'display'."""
    segments, position = [], 0
    for match in MATH_RE.finditer(str(text)):
        if match.start() > position: segments += _bare_segments(text[position:match.start()])
        display = match.group("d1") or match.group("d2") or match.group("env")
        if display: segments.append(("display", display.strip()))
        else: segments.append(("inline", (match.group("i1") or match.group("i2")).strip()))
        position = match.end()
    if position < len(text): segments += _bare_segments(text[position:])
    return segments

def screen_math(text):
    """Markdown with KaTeX delimiters, safe to pass to Streamlit."""
    out = []
    for kind, content in split_math(str(text)):
        if kind == "inline":
            out.append(f"${content}$")
        elif kind == "display":
            out.append(f"\n\n$$\n{content}\n$$\n\n")
        else:
            escaped = content.replace("\\$", "$").replace("\\\\", "\n")
            escaped = re.sub(r"([\\`*_\[\]#<>~|$])", r"\\\1", escaped)
            escaped = re.sub(r"(?m)^(\s*\d+)\.(?=\s)", r"\1\\.", escaped)
            escaped = re.sub(r"(?m)^(\s*)([-+])(?=\s)", r"\1\\\2", escaped)
            out.append(escaped.replace("\n", "  \n"))
    return "".join(out).strip()

# ---------------------------------------------------------------------------
# PDF Generation
# ---------------------------------------------------------------------------
PDF_REPLACEMENTS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
    "\u2026": "...", "\u2022": "-", "\u00a0": " ", "\u20b9": "Rs. ", "\t": " ", "\r": "",
})
INDIGO, GREEN, RED, BLACK, GREY = (45, 35, 120), (20, 125, 60), (190, 35, 35), (20, 20, 20), (105, 105, 120)

@st.cache_data(show_spinner=False, max_entries=3000)
def math_svg(latex, size, display, color):
    """(svg, x, y, width, height) with x/y measured from the text baseline; None if unsupported."""
    try:
        latex = re.sub(r"\{(align|gather|equation)\}", r"{\1*}", latex)  # no equation numbers
        hex_color = "#%02x%02x%02x" % color
        svg = ziamath.Latex(latex, size=size, color=hex_color, inline=not display).svg()
        if "merror" in svg: return None
        box = re.search(r'viewBox="([^"]+)"', svg).group(1)
        x, y, w, h = (float(v) for v in box.split())
        return svg, x, y, w, h
    except Exception:
        return None

class WorksheetPDF(FPDF):
    def __init__(self, org=DEFAULT_ORG, logo=b""):
        super().__init__(unit="pt", format="A4")
        self.org, self.logo = org, logo
        self.set_margins(42.5, 34, 42.5)   # 15 mm sides
        self.set_auto_page_break(auto=True, margin=50)
        self.failed_math = []

    def header(self):
        top = self.t_margin
        if self.logo:
            self.image(io.BytesIO(self.logo), x=self.l_margin, y=top, w=46, h=46, keep_aspect_ratio=True)
        self.set_xy(self.l_margin, top + 4)
        self.set_text_color(*INDIGO)
        name = self.org.translate(PDF_REPLACEMENTS).encode("latin-1", "replace").decode("latin-1")
        size = 17
        self.set_font("Helvetica", "B", size)
        while self.get_string_width(name) > self.epw - 110 and size > 9:
            size -= 1
            self.set_font("Helvetica", "B", size)
        self.cell(self.epw, 22, name, align="C", new_x="LMARGIN", new_y="NEXT")
        self.set_font("Helvetica", "", 10)
        self.set_text_color(*GREY)
        self.cell(self.epw, 14, SITE, align="C", link=f"https://{SITE}", new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(*INDIGO)
        self.set_line_width(1.5)
        self.line(self.l_margin, top + 52, self.w - self.r_margin, top + 52)
        self.set_y(top + 64)

    def footer(self):
        self.set_y(-34)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*GREY)
        self.cell(self.epw, 12, f"Page {self.page_no()} of {{nb}}", align="C")

    def ensure(self, height):
        if self.get_y() + height > self.h - self.b_margin: self.add_page()

    def rich(self, text, size=12, style="", indent=0, color=BLACK, align="L", prefix="", label="", width=None):
        """Wrapped text with properly typeset mathematics on the same baseline."""
        self.set_font("Helvetica", style, size)
        width = width or self.epw - indent
        line, used = [], 0.0

        def emit():
            nonlocal line, used
            if not line: return
            ascent = max([size * 0.9] + [-item[3] for item in line if item[0] == "math"])
            descent = max([size * 0.3] + [item[3] + item[5] for item in line if item[0] == "math"])
            self.ensure(ascent + descent + 3)
            top = self.get_y()
            baseline = top + ascent
            x = self.l_margin + indent + ((width - used) / 2 if align == "C" else 0)
            self.set_font("Helvetica", style, size)
            self.set_text_color(*color)
            nonlocal label
            if label:   # question number / option letter hangs left of the text
                self.text(self.l_margin + indent - 24, baseline, label)
                label = ""
            for item in line:
                if item[0] == "text":
                    self.text(x, baseline, item[1])
                    x += item[2]
                else:
                    _, svg, off_x, off_y, w, h, advance = item
                    self.image(io.BytesIO(svg.encode("utf-8")), x=x + 1, y=baseline + off_y, w=w, h=h)
                    x += advance
            self.set_y(top + ascent + descent + 3)
            line, used = [], 0.0

        def add_word(word):
            nonlocal used
            w = self.get_string_width(word)
            if used + w > width and line and word.strip(): emit()
            if not line and not word.strip(): return
            while w > width and len(word) > 1:  # very long unbroken string
                cut = max(1, int(len(word) * width / w) - 1)
                line.append(("text", word[:cut], self.get_string_width(word[:cut])))
                emit()
                word = word[cut:]
                w = self.get_string_width(word)
            line.append(("text", word, w))
            used += w

        def add_math(latex, display):
            nonlocal used
            result = math_svg(latex, size, display, color)
            if result is None:
                self.failed_math.append(latex)
                add_word(f"[formula could not be rendered: {latex}]".encode("latin-1", "replace").decode("latin-1"))
                return
            svg, x, y, w, h = result
            if w > width:
                scale = width / w
                x, y, w, h = x * scale, y * scale, width, h * scale
            if (display and line) or used + w > width: emit()
            line.append(("math", svg, x, y, w, h, w + 2))
            used += w + 2
            if display: emit()

        for word in re.split(r"(\s+)", prefix):
            if word: add_word(word)
        for kind, content in split_math(str(text)):
            if kind != "text":
                add_math(content, kind == "display")
                continue
            content = content.replace("\\$", "$").replace("\\\\", "\n").translate(PDF_REPLACEMENTS)
            for part in re.split(r"(\n|\s+|[^\x00-\xff]+|[²³¹]+)", content):
                if not part: continue
                if part == "\n": emit()
                elif part.isspace():
                    for _ in range(part.count("\n")): emit()
                    add_word(" ")
                elif part[0] in "\u00b2\u00b3\u00b9":  # superscript digits
                    add_math("{}^{" + part.translate(str.maketrans("\u00b2\u00b3\u00b9", "231")) + "}", False)
                elif ord(part[0]) > 255: add_math(part, False)  # Greek letters, operators, etc.
                else: add_word(part)
        emit()

    def options(self, options, indent=24):
        """Short options sit two to a row; long ones get a line each."""
        short = all(len(o) <= 28 and "\n" not in o and "\\begin" not in o for o in options)
        if not short:
            for i, option in enumerate(options):
                self.rich(option, indent=indent + 24, label=f"({option_label(i)})")
            return
        half = (self.epw - indent) / 2
        for start in range(0, len(options), 2):
            self.ensure(40)
            top, bottom = self.get_y(), self.get_y()
            for column, option in enumerate(options[start:start + 2]):
                self.set_y(top)
                self.rich(option, indent=indent + 24 + column * half, width=half - 32,
                          label=f"({option_label(start + column)})")
                bottom = max(bottom, self.get_y())
            self.set_y(bottom)

    def bar(self, label, correct, total):
        self.ensure(20)
        y = self.get_y()
        self.set_font("Helvetica", "", 12)
        self.set_text_color(*BLACK)
        self.text(self.l_margin, y + 11, label[:30].encode("latin-1", "replace").decode("latin-1"))
        x, full = self.l_margin + 160, self.epw - 240
        share = correct / total if total else 0
        self.set_fill_color(225, 90, 90)
        self.rect(x, y + 2, full, 11, style="F")
        if share:
            self.set_fill_color(40, 160, 80)
            self.rect(x, y + 2, full * share, 11, style="F")
        self.text(x + full + 8, y + 11, f"{correct}/{total}  ({share:.0%})")
        self.set_y(y + 19)

    def radar(self, title, stats):
        radius = 85
        self.ensure(2 * radius + 70)
        self.rich(title, size=12, style="B", align="C", color=INDIGO)
        cx, cy = self.w / 2, self.get_y() + radius + 22
        count = len(stats)
        def point(i, share):
            angle = -math.pi / 2 + 2 * math.pi * i / count
            return (cx + radius * share * math.cos(angle), cy + radius * share * math.sin(angle))
        self.set_draw_color(190, 190, 205)
        self.set_line_width(0.6)
        for ring in (0.25, 0.5, 0.75, 1.0):
            self.polygon([point(i, ring) for i in range(count)], style="D")
        self.set_font("Helvetica", "", 12)
        self.set_text_color(*BLACK)
        for i, (label, (correct, total)) in enumerate(stats.items()):
            self.line(cx, cy, *point(i, 1))
            caption = f"{label[:18]} {correct / total:.0%}".encode("latin-1", "replace").decode("latin-1")
            x, y = point(i, 1.16)
            w = self.get_string_width(caption)
            self.text(x - w * (0.5 - 0.5 * math.cos(-math.pi / 2 + 2 * math.pi * i / count)), y + 3, caption)
        self.set_draw_color(123, 104, 238)
        self.set_line_width(2)
        self.polygon([point(i, c / t) for i, (c, t) in enumerate(stats.values())], style="D")
        self.set_y(cy + radius + 30)

def breakdown(rows, field):
    """{level: (correct, total)} from the student's actual responses."""
    stats = {}
    for q, chosen in rows:
        label = q[field] or "Not tagged"
        correct, total = stats.get(label, (0, 0))
        stats[label] = (correct + (chosen == q["correct"]), total + 1)
    return {k: stats[k] for k in sort_values(field, stats)}

def radar_source(rows):
    """A radar needs at least 3 axes; use the first breakdown that has them."""
    for field, title in (("bloom", "Bloom's Taxonomy"), ("difficulty", "Difficulty"), ("chapter", "Chapter")):
        stats = breakdown(rows, field)
        if 3 <= len(stats) <= 8 and "Not tagged" not in stats: return title, stats
    return None

def fmt_time(seconds):
    return f"{seconds // 60:02d}:{seconds % 60:02d}"

def option_label(i):
    return chr(65 + i) if i < 26 else str(i + 1)

def joined(values, limit=6):
    unique = list(dict.fromkeys(v for v in values if v))
    return ", ".join(unique[:limit]) + (f" (+{len(unique) - limit} more)" if len(unique) > limit else "")

@st.cache_data(show_spinner=False, max_entries=50)
def build_pdf(title, items, include_solutions, org=DEFAULT_ORG, logo=b""):
    pdf = WorksheetPDF(org, logo)
    pdf.add_page()
    pdf.rich(title, size=15, style="B", align="C")
    pdf.ln(8)
    pdf.rich("Name: ______________________________  |  Date: ______________")
    pdf.ln(4)
    pdf.rich(f"Grade: {joined(q['grade'] for q in items)}  |  Chapter: {joined((q['chapter'] for q in items), 3)}")
    pdf.ln(14)
    for number, q in enumerate(items, 1):
        pdf.ensure(90)
        pdf.rich(q["question"], indent=24, label=f"{number}.")
        pdf.ln(3)
        pdf.options(q["options"])
        pdf.ln(12)
    if include_solutions:
        pdf.add_page()
        pdf.rich("Answer Key & Solutions", size=15, style="B", align="C", color=INDIGO)
        pdf.ln(12)
        for number, q in enumerate(items, 1):
            pdf.ensure(60)
            prefix, answer = "Answer: ", q["answer"] or "Not provided"
            if is_mcq(q): prefix, answer = f"Answer: ({option_label(q['correct'])})  ", q["options"][q["correct"]]
            pdf.rich(answer, style="B", indent=24, label=f"{number}.", prefix=prefix)
            if q["solution"]:
                pdf.ln(2)
                pdf.rich(q["solution"], indent=24, prefix="Solution: ")
            pdf.ln(10)
    return bytes(pdf.output()), list(pdf.failed_math)

@st.cache_data(show_spinner=False, max_entries=50)
def build_report(details, rows, category, elapsed, include_solutions, org=DEFAULT_ORG, logo=b""):
    pdf = WorksheetPDF(org, logo)
    pdf.add_page()
    total = len(rows)
    correct = sum(chosen == q["correct"] for q, chosen in rows)
    skipped = sum(chosen is None for _, chosen in rows)

    pdf.rich("Performance Report", size=19, style="B", align="C", color=INDIGO)
    pdf.ln(8)
    for label, value in details.items():
        if value: pdf.rich(f"{label}: {value}")
    pdf.rich(f"Grade: {joined(q['grade'] for q, _ in rows)}")
    pdf.rich(f"Assessment category: {category}")
    pdf.rich(f"Chapter(s): {joined(q['chapter'] for q, _ in rows)}")
    if any(q["topic"] for q, _ in rows):
        pdf.rich(f"Topic(s): {joined(q['topic'] for q, _ in rows)}")
    pdf.ln(8)
    pdf.rich(f"Score: {correct} / {total}   ({correct / total:.0%})", size=15, style="B", color=GREEN)
    pdf.rich(f"Total questions: {total}   Correct: {correct}   Incorrect: {total - correct - skipped}"
             f"   Unanswered: {skipped}   Time taken: {fmt_time(elapsed)}")
    pdf.ln(10)

    pdf.rich("Question-by-question result", size=13, style="B", color=INDIGO)
    if total <= 10:
        for number, (q, chosen) in enumerate(rows, 1):
            pdf.bar(f"Question {number}", int(chosen == q["correct"]), 1)
    else:
        pdf.bar("Overall", correct, total)
        for field, heading in (("difficulty", "Difficulty-level performance"), ("bloom", "Bloom's Taxonomy performance")):
            stats = breakdown(rows, field)
            pdf.ln(8)
            pdf.ensure(60)
            pdf.rich(heading, size=13, style="B", color=INDIGO)
            if set(stats) == {"Not tagged"}:
                pdf.rich("These questions carry no tag for this analysis.", color=GREY)
                continue
            for label, (c, t) in stats.items(): pdf.bar(label, c, t)
        radar = radar_source(rows)
        if radar:
            pdf.ln(10)
            pdf.radar(f"{radar[0]} radar", radar[1])

    pdf.ln(10)
    pdf.ensure(100)
    pdf.rich("Detailed review", size=13, style="B", color=INDIGO)
    for number, (q, chosen) in enumerate(rows, 1):
        pdf.ensure(90)
        status, color = ("Correct", GREEN) if chosen == q["correct"] else (("Unanswered", GREY) if chosen is None else ("Incorrect", RED))
        pdf.rich(f"Q{number}.  {status}", style="B", color=color)
        pdf.rich(q["question"])
        pdf.options(q["options"], indent=0)
        if chosen is None: pdf.rich("Your answer: Not answered", color=color)
        else: pdf.rich(q["options"][chosen], color=color, prefix=f"Your answer: ({option_label(chosen)})  ")
        if include_solutions:
            pdf.rich(q["options"][q["correct"]], color=GREEN, prefix=f"Correct answer: ({option_label(q['correct'])})  ")
            if q["solution"]: pdf.rich(f"Solution: {q['solution']}")
        pdf.ln(9)
    return bytes(pdf.output()), list(pdf.failed_math)

# ---------------------------------------------------------------------------
# UI & CSS
# ---------------------------------------------------------------------------
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Nunito+Sans:wght@400;600;700;800&family=Poppins:wght@600;700;800&display=swap');
.stApp { background: linear-gradient(180deg, #EEF2FF 0%, #F8FAFF 320px); color: #1F2A44; }
.stApp, .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button, .stApp [data-baseweb="select"] {
    font-family: 'Nunito Sans', 'Segoe UI', sans-serif; }
.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button p,
.stApp [data-testid="stCaptionContainer"] p, .stApp [data-testid="stMetricLabel"] p { font-size: 12pt !important; }
.stApp [data-testid="stWidgetLabel"] p { color: #1F2A44; font-weight: 700; }
[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 2rem; max-width: 1220px; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4 { font-family: 'Poppins', 'Segoe UI', sans-serif; color: #1E1B4B; }
.stApp h2 { font-size: 18pt !important; } .stApp h3 { font-size: 15pt !important; } .stApp h4 { font-size: 13pt !important; }

.hero { background: linear-gradient(110deg, #312E81, #4F46E5 55%, #0EA5E9); border-radius: 18px; padding: 18px 26px;
        display: flex; align-items: center; gap: 16px; margin-bottom: 8px; box-shadow: 0 10px 26px rgba(49,46,129,.28); }
.hero img { height: 56px; width: 56px; object-fit: contain; background: #fff; border-radius: 12px; padding: 4px; }
.hero-title { font-family: 'Poppins', sans-serif; font-weight: 800; font-size: 22pt; color: #fff; line-height: 1.3; }
.hero-sub { color: #E0E7FF; font-size: 12pt; }
.banner { border-radius: 14px; padding: 14px 20px; color: #fff; margin: 6px 0 12px; }
.banner b { font-family: 'Poppins', sans-serif; font-size: 16pt; display: block; }
.banner span { font-size: 12pt; opacity: .95; }
.teacher { background: linear-gradient(100deg, #0F766E, #14B8A6); }
.admin { background: linear-gradient(100deg, #1E1B4B, #6D28D9); }
.student { background: linear-gradient(100deg, #C2410C, #F59E0B); }
.tiles { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 14px; }
.tile { flex: 1; min-width: 140px; border-radius: 14px; padding: 12px 16px; color: #fff; }
.tile strong { display: block; font-size: 20pt; font-family: 'Poppins', sans-serif; }
.pill { display: inline-block; border-radius: 20px; padding: 2px 12px; margin: 0 6px 6px 0; font-size: 12pt; font-weight: 700; }

/* Main navigation */
.stApp [data-testid="stTab"] { background: #fff; border: 1px solid #C7D2FE; border-radius: 30px; padding: 6px 26px; margin-right: 8px; }
.stApp [data-testid="stTab"] p { color: #312E81; font-weight: 800; }
.stApp [data-testid="stTab"][aria-selected="true"] { background: #4F46E5; border-color: #4F46E5; box-shadow: 0 6px 16px rgba(79,70,229,.35); }
.stApp [data-testid="stTab"][aria-selected="true"] p { color: #fff; }

/* Cards */
[class*="st-key-card_"], [class*="st-key-picked_"], .st-key-filters, .st-key-worksheet, .st-key-results,
.st-key-setup, .st-key-login, [class*="st-key-panel_"] {
    background: #fff; border-radius: 16px; padding: 18px 20px; border: 1px solid #E0E7FF;
    box-shadow: 0 6px 18px rgba(30,27,75,.08); }
[class*="st-key-card_"] { border-left: 7px solid #6366F1; }
[class*="st-key-picked_"] { background: #F0FDF4; border: 2px solid #16A34A; border-left-width: 7px; }
.st-key-filters { background: #ECFEFF; border-color: #A5F3FC; }
.st-key-worksheet { background: #FFF7ED; border: 2px solid #FDBA74; }
.st-key-login { max-width: 460px; margin: auto; }

/* Text boxes and dropdowns: always white */
.stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"], .stApp [data-baseweb="input"] input,
.stApp [data-baseweb="select"] > div, .stApp [data-testid="stNumberInput"] input,
.stApp [data-testid="stTextInput"] input, .stApp [data-testid="stNumberInputContainer"],
.stApp [data-testid="stTextInputRootElement"], .stApp [data-testid="stFileUploaderDropzone"],
.stApp [data-testid="stSelectbox"] [role="group"], .stApp [data-testid="stMultiSelect"] [role="group"],
.stApp [data-testid="stSelectbox"] input, .stApp [data-testid="stMultiSelect"] input,
.stApp [data-testid="stNumberInput"] button {
    background-color: #fff !important; color: #1F2A44 !important; }
.stApp [data-testid="stTextInputRootElement"], .stApp [data-testid="stNumberInputContainer"],
.stApp [data-testid="stSelectbox"] [role="group"], .stApp [data-testid="stMultiSelect"] [role="group"] { border: 1.5px solid #A5B4FC !important; }
[data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"], [role="option"] { background-color: #fff !important; color: #1F2A44 !important; }

/* Buttons */
.stApp .stButton button, .stApp .stDownloadButton button, .stApp [data-testid="stFormSubmitButton"] button {
    background: #4F46E5; border: 0; border-radius: 10px; font-weight: 800; transition: .2s; }
.stApp .stButton button p, .stApp .stDownloadButton button p, .stApp [data-testid="stFormSubmitButton"] button p { color: #fff; }
.stApp .stButton button:hover, .stApp .stDownloadButton button:hover { filter: brightness(1.12); transform: translateY(-1px); }
.stApp .stButton button:disabled { opacity: .4; transform: none; }
.stApp .stDownloadButton button { background: #16A34A; }
.stApp .st-key-cat_0 button { background: #2563EB; }
.stApp .st-key-cat_1 button { background: #0D9488; }
.stApp .st-key-cat_2 button { background: #7C3AED; }
.stApp [class*="st-key-cat_"] button[kind="primary"] { border: 3px solid #FACC15; box-shadow: 0 0 18px #FACC15; }

/* Live quiz arena */
.st-key-arena { background: radial-gradient(circle at top, #3730A3, #0B1030 75%); border: 3px solid #FACC15;
    border-radius: 20px; padding: 22px; box-shadow: 0 12px 34px rgba(11,16,48,.45); }
.st-key-arena p, .st-key-arena label, .st-key-arena [data-testid="stWidgetLabel"] p, .st-key-arena .katex { color: #fff; }
.st-key-arena [data-testid="stRadio"], .st-key-arena [data-testid="stRadio"] > div,
.st-key-arena [role="radiogroup"], .st-key-arena [role="radiogroup"] > * { width: 100%; }
.st-key-arena [role="radiogroup"] { gap: 10px; }
.st-key-arena [data-testid="stProgressBarTrack"] { background-color: #3730A3; }
.st-key-arena [data-testid="stProgressBarTrack"] > div { background-color: #FACC15; }
.st-key-arena [role="radiogroup"] label { background: #1E1B4B; border: 2px solid #818CF8; border-radius: 40px;
    padding: 12px 20px; margin: 0; width: 100%; }
.st-key-arena [role="radiogroup"] label:hover { border-color: #FACC15; }
.st-key-arena [role="radiogroup"] label:has(input:checked) { background: #4F46E5; border-color: #FACC15; box-shadow: 0 0 16px #FACC15; }
.kbc-chips { display: flex; flex-wrap: wrap; gap: 10px; justify-content: center; margin-bottom: 6px; }
.kbc-chip { border: 2px solid #FACC15; border-radius: 30px; padding: 5px 16px; color: #FACC15; font-weight: 700; font-size: 12pt; }
.kbc-timer { font-size: 22pt; font-weight: 800; color: #FACC15; text-align: center; }
.st-key-qbox { border: 2px solid #FACC15; border-radius: 40px; padding: 18px 28px; text-align: center; background: #111640; }
.st-key-qbox p { font-size: 15pt !important; font-weight: 700; }

/* Result bars */
.bar-row { display: flex; align-items: center; gap: 10px; margin: 6px 0; font-size: 12pt; }
.bar-label { width: 30%; font-weight: 700; }
.bar-track { flex: 1; background: #EF4444; border-radius: 8px; overflow: hidden; height: 18px; }
.bar-fill { background: #16A34A; height: 100%; }
.bar-value { width: 110px; text-align: right; }

@media (max-width: 640px) { .hero-title { font-size: 17pt; } .st-key-arena { padding: 12px; } .st-key-qbox { border-radius: 18px; padding: 12px; } }
</style>
"""

def render_header():
    settings = load_settings()
    logo = settings.get("logo", "")
    image = f"<img src='data:image/png;base64,{logo}' alt='logo'>" if logo else ""
    org = settings.get("org_name", "")
    subtitle = f"{org}  ·  {SITE}" if org and org != DEFAULT_ORG else f"Worksheets · Live quizzes · Reports  ·  {SITE}"
    st.markdown(f"<div class='hero'>{image}<div><div class='hero-title'>Math Perfect Studio</div>"
                f"<div class='hero-sub'>{html.escape(subtitle)}</div></div></div>", unsafe_allow_html=True)

def banner(kind, title, subtitle):
    st.markdown(f"<div class='banner {kind}'><b>{title}</b><span>{subtitle}</span></div>", unsafe_allow_html=True)

def tiles(entries):
    cells = "".join(f"<div class='tile' style='background:{color}'><strong>{value}</strong>{label}</div>"
                    for label, value, color in entries)
    st.markdown(f"<div class='tiles'>{cells}</div>", unsafe_allow_html=True)

def tag_pills(q, picked):
    colors = {"Easy": ("#DCFCE7", "#166534"), "Medium": ("#FEF3C7", "#92400E"), "Hard": ("#FEE2E2", "#991B1B")}
    tags = [("✅ Selected", ("#16A34A", "#fff"))] if picked else []
    tags += [(q["grade"], ("#E0E7FF", "#312E81")), (q["chapter"], ("#CFFAFE", "#155E75")),
             (q["topic"], ("#F3E8FF", "#6B21A8")), (q["difficulty"], colors.get(q["difficulty"], ("#E2E8F0", "#334155"))),
             (q["bloom"], ("#FCE7F3", "#9D174D"))]
    st.markdown("".join(f"<span class='pill' style='background:{bg};color:{fg}'>{html.escape(t)}</span>"
                        for t, (bg, fg) in tags if t), unsafe_allow_html=True)

def bars_html(stats):
    rows = []
    for label, (correct, total) in stats.items():
        share = correct / total if total else 0
        rows.append(f"<div class='bar-row'><div class='bar-label'>{html.escape(label)}</div>"
                    f"<div class='bar-track'><div class='bar-fill' style='width:{share:.0%}'></div></div>"
                    f"<div class='bar-value'>{correct}/{total} · {share:.0%}</div></div>")
    return "".join(rows)

def radar_svg(stats):
    count, cx, cy, radius = len(stats), 230, 170, 110
    def point(i, share):
        angle = -math.pi / 2 + 2 * math.pi * i / count
        return cx + radius * share * math.cos(angle), cy + radius * share * math.sin(angle)
    def poly(shares, style):
        points = " ".join("%.1f,%.1f" % point(i, s) for i, s in enumerate(shares))
        return f"<polygon points='{points}' style='{style}'/>"
    parts = [poly([ring] * count, "fill:none;stroke:#9fb4bd") for ring in (.25, .5, .75, 1)]
    parts.append(poly([c / t for c, t in stats.values()], "fill:rgba(123,104,238,.45);stroke:#4B37C9;stroke-width:3"))
    for i, (label, (correct, total)) in enumerate(stats.items()):
        x, y = point(i, 1.2)
        anchor = "middle" if abs(x - cx) < 5 else ("start" if x > cx else "end")
        parts.append(f"<text x='{x:.0f}' y='{y:.0f}' text-anchor='{anchor}' font-size='14' fill='#06232B'>"
                     f"{html.escape(label[:18])} {correct / total:.0%}</text>")
    return f"<svg viewBox='0 0 460 340' style='width:100%;max-width:520px;display:block;margin:auto'>{''.join(parts)}</svg>"

# ---------------------------------------------------------------------------
# State Management
# ---------------------------------------------------------------------------
def init_state():
    defaults = {
        "cart": [], "verified_teacher": None, "t_page": {}, "t_signature": {}, "t_category": QUESTION_CATEGORIES[0],
        "filter_store": {}, "teacher_unlocked": False, "home_tab": MAJOR_TABS[0],
        "quiz_active": False, "quiz_submitted": False, "quiz_qs": [], "quiz_idx": 0, "quiz_answers": {},
        "admin_unlocked": False, "quiz_start_time": 0.0, "quiz_elapsed": 0, "quiz_category": "", "quiz_grade": "",
        "confirm_submit": False, "report": None,
    }
    for key, value in defaults.items(): st.session_state.setdefault(key, value)

def add_to_cart(questions):
    existing = {q["uid"] for q in st.session_state.cart}
    for q in questions:
        if q["uid"] not in existing:
            st.session_state.cart.append(q)
            existing.add(q["uid"])

def remove_from_cart(uid):
    st.session_state.cart = [q for q in st.session_state.cart if q["uid"] != uid]

def move_in_cart(index, step):
    cart, target = st.session_state.cart, index + step
    if 0 <= target < len(cart): cart[index], cart[target] = cart[target], cart[index]

def clear_cart():
    st.session_state.cart = []

def set_value(name, value):
    st.session_state[name] = value

def set_page(category, page):
    st.session_state.t_page[category] = page

# ---------------------------------------------------------------------------
# Teacher Portal
# ---------------------------------------------------------------------------
def save_filter(key):
    st.session_state.filter_store[key] = st.session_state[key]

def cascading_filters(pool, category):
    """Each filter only offers values that exist after the filters before it."""
    missing = []
    with st.container(key="filters"):
        columns = st.columns(len(FILTERS))
        for column, (field, label) in zip(columns, FILTERS):
            options = sort_values(field, {q[field] for q in pool if q[field]})
            if not options:
                missing.append(label)
                continue
            key = f"flt_{category}_{field}"
            st.session_state[key] = [v for v in st.session_state.filter_store.get(key, []) if v in options]
            selected = column.multiselect(label, options, key=key, placeholder="All", on_change=save_filter, args=(key,))
            if selected: pool = [q for q in pool if q[field] in selected]
        if missing:
            st.caption(f"Not shown because these questions have no such tag: {', '.join(missing)}.")
    return pool

def question_card(q, number):
    picked = any(item["uid"] == q["uid"] for item in st.session_state.cart)
    with st.container(key=f"{'picked' if picked else 'card'}_{q['uid']}"):
        tag_pills(q, picked)
        st.markdown(f"**Q{number}.** " + screen_math(q["question"]))
        for i, option in enumerate(q["options"]):
            st.markdown(f"({option_label(i)}) " + screen_math(option))
        if q["solution"] or q["answer"]:
            with st.expander("👩‍🏫 Teacher Selection Space: answer and solution"):
                if is_mcq(q):
                    st.markdown(f"**Answer:** ({option_label(q['correct'])}) " + screen_math(q["options"][q["correct"]]))
                elif q["answer"]:
                    st.markdown("**Answer:** " + screen_math(q["answer"]))
                if q["solution"]: st.markdown("**Solution:** " + screen_math(q["solution"]))
                if q["options"] and not is_mcq(q):
                    st.warning("The stored answer does not match exactly one option, so this question is left out of the quiz.")
        if picked:
            st.button("✖ Remove from Worksheet", key=f"rm_{q['uid']}", on_click=remove_from_cart, args=(q["uid"],))
        else:
            st.button("+ Add to Worksheet", key=f"add_{q['uid']}", on_click=add_to_cart, args=([q],))

def worksheet_panel():
    cart = st.session_state.cart
    with st.container(key="worksheet"):
        st.markdown("<h3>Your Worksheet</h3>", unsafe_allow_html=True)
        st.write(f"Selected: **{len(cart)}**")
        if not cart:
            st.caption("Add questions from the list. Your selection stays when you change filters or categories.")
            return
        with st.expander("Review and reorder selected questions"):
            for i, q in enumerate(cart):
                st.markdown(f"**{i + 1}.** " + screen_math(q["question"]))
                up, down, remove = st.columns(3)
                up.button("↑", key=f"up_{q['uid']}", on_click=move_in_cart, args=(i, -1), disabled=i == 0)
                down.button("↓", key=f"down_{q['uid']}", on_click=move_in_cart, args=(i, 1), disabled=i == len(cart) - 1)
                remove.button("✖", key=f"del_{q['uid']}", on_click=remove_from_cart, args=(q["uid"],))
        st.button("Clear Worksheet", on_click=clear_cart)

        if not st.session_state.verified_teacher:
            name = st.text_input("Name")
            email = st.text_input("Email")
            if st.button("Verify & Unlock PDF"):
                if name.strip() and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()):
                    st.session_state.verified_teacher = {"name": name.strip(), "email": email.strip()}
                    st.rerun()
                else:
                    st.error("Please enter your name and a valid email address.")
        else:
            st.success(f"Verified: {st.session_state.verified_teacher['name']}")
            title = st.text_input("Worksheet title", "Math Perfect Worksheet")
            org, logo = branding_inputs("ws")
            with_key = st.checkbox("Include answer key and solutions", value=True)
            with st.spinner("Preparing PDF..."):
                pdf_bytes, failed = build_pdf(title, cart, with_key, org, logo)
            if failed: st.warning(f"{len(failed)} formula(s) could not be typeset. They are marked in the PDF.")
            st.download_button("⬇️ Download PDF", data=pdf_bytes, file_name="worksheet.pdf", mime="application/pdf", on_click="ignore")

def tab_teacher(by_tab, bad_files):
    banner("teacher", "👩‍🏫 Teacher Portal · Worksheet Builder", "Choose a category, filter the questions and build a print-ready PDF.")
    if has_password("teacher") and not st.session_state.teacher_unlocked:
        with st.form("teacher_login"):
            entered = st.text_input("Teacher password", type="password")
            if st.form_submit_button("Unlock Teacher Portal"):
                if check_password("teacher", entered):
                    st.session_state.teacher_unlocked = True
                    st.rerun()
                st.error("Incorrect password.")
        return

    tiles([(CAT_LABELS[c], len(by_tab[c]), color) for c, color in zip(QUESTION_CATEGORIES, ("#2563EB", "#0D9488", "#7C3AED"))]
          + [("Selected for worksheet", len(st.session_state.cart), "#EA580C")])

    # Category tabs
    for number, (column, category) in enumerate(zip(st.columns(len(QUESTION_CATEGORIES)), QUESTION_CATEGORIES)):
        column.button(f"{CAT_ICONS[category]} {CAT_LABELS[category]}", key=f"cat_{number}", width="stretch",
                      type="primary" if st.session_state.t_category == category else "secondary",
                      on_click=set_value, args=("t_category", category))
    category = st.session_state.t_category

    left, right = st.columns([2.2, 1])
    with left:
        items = by_tab[category]
        if not items:
            st.warning("No questions in this category yet.")
        else:
            items = cascading_filters(items, category)
            signature = [q["uid"] for q in items]
            if st.session_state.t_signature.get(category) != signature:
                st.session_state.t_signature[category] = signature
                st.session_state.t_page[category] = 0
            total_pages = max(1, math.ceil(len(items) / PAGE_SIZE))
            page = min(st.session_state.t_page.get(category, 0), total_pages - 1)
            start = page * PAGE_SIZE
            page_items = items[start:start + PAGE_SIZE]

            st.write(f"**{len(items)}** questions match  ·  page {page + 1} of {total_pages}")
            st.button("Select all on this page", on_click=add_to_cart, args=(page_items,))
            for number, q in enumerate(page_items, start + 1):
                question_card(q, number)

            previous, following = st.columns(2)
            previous.button("⬅️ Previous", on_click=set_page, args=(category, page - 1), disabled=page == 0, width="stretch")
            following.button("Next Questions ➡️", on_click=set_page, args=(category, page + 1),
                             disabled=page >= total_pages - 1, width="stretch")
    with right:
        worksheet_panel()

def bank_health(by_tab, bad_files):
    everything = [q for tab in by_tab.values() for q in tab]
    st.write(f"{len(everything)} questions loaded, {sum(map(is_mcq, everything))} usable as quiz MCQs.")
    unmatched = [q for q in everything if q["options"] and not is_mcq(q)]
    if unmatched:
        st.write(f"{len(unmatched)} question(s) have options but no answer that matches one of them:")
        for q in unmatched[:25]:
            st.markdown(f"- {q['grade']}, {q['chapter']}: " + screen_math(q["question"][:90]))
    for problem in bad_files:
        st.error(f"File could not be read: {problem}")

# ---------------------------------------------------------------------------
# Admin Portal
# ---------------------------------------------------------------------------
def _strip_audit_meta(item: dict) -> dict:
    clean = dict(item)
    for k in ("_orig_question", "_audit_reason", "_audit_stage"):
        clean.pop(k, None)
    return clean


def admin_ai_cleaner_studio():
    with st.container(key="panel_ai_cleaner"):
        st.markdown("#### 🤖 AI Dataset Cleaning & Approve Studio")
        st.caption("Clean questions using your exact schema (grade, chapter, subtopic, level, bloom, question_type), review/edit borderline items, and save locally or publish to GitHub.")

        source_mode = st.radio(
            "Dataset Source",
            ["Local App Folder (PC Direct)", "GitHub Repository (Cloud Sync)"],
            horizontal=True,
            key="cleaner_source_mode",
        )

        selected_name = ""
        if source_mode == "GitHub Repository (Cloud Sync)":
            if not github_configured():
                st.info("Add `GITHUB_TOKEN`, `GITHUB_REPO`, and `GEMINI_API_KEY` in `.streamlit/secrets.toml` (or Streamlit Cloud Secrets) to enable GitHub Pull/Push.")
                return
            folder = st.text_input("GitHub folder path (blank = repository root)", value="", key="gh_folder")
            if st.button("🔄 Refresh File List from GitHub", key="gh_refresh"):
                try:
                    st.session_state["gh_files"] = list_github_json_files(folder)
                except Exception as exc:
                    st.error(f"GitHub error: {exc}")
            gh_files = st.session_state.get("gh_files", [])
            if not gh_files:
                st.caption("Click **Refresh File List from GitHub** to load available JSON files.")
                return
            selected_name = st.selectbox(
                "Select GitHub JSON file",
                [f["path"] if isinstance(f, dict) else str(f) for f in gh_files],
                format_func=lambda pth: next((f"{f['path']} ({f['size_kb']} KB)" if isinstance(f, dict) and f.get("size_kb") else str(f) for f in gh_files if (f["path"] if isinstance(f, dict) else str(f)) == pth), pth),
                key="gh_selected_path",
            )
        else:
            local_jsons = sorted(str(pth.relative_to(ROOT_DIR)) for pth in ROOT_DIR.glob("*.json"))
            if not local_jsons:
                st.warning("No .json files found in this folder.")
                return
            selected_name = st.selectbox("Select local JSON file", local_jsons, key="local_selected_path")

        c1, c2, c3 = st.columns(3)
        max_items = c1.number_input("Questions to audit this run", min_value=5, max_value=200, value=25, step=5)
        batch_sz = c2.number_input("AI batch size", min_value=5, max_value=40, value=15, step=5)
        max_len = c3.number_input("Max character length", min_value=200, max_value=1200, value=450, step=50)

        if st.button("▶️ Run AI Cleaning (Live Progress)", type="primary", key="run_ai_clean_btn"):
            try:
                if source_mode == "GitHub Repository (Cloud Sync)":
                    with st.spinner(f"Pulling {selected_name} from GitHub..."):
                        raw_data, file_sha = pull_json_from_github(selected_name)
                else:
                    raw_data = json.loads((ROOT_DIR / selected_name).read_text(encoding="utf-8-sig"))
                    file_sha = None

                is_wrapped = isinstance(raw_data, dict) and "questions" in raw_data
                all_records = raw_data["questions"] if is_wrapped else (raw_data if isinstance(raw_data, list) else [])
                to_process = all_records[:int(max_items)]
                untouched = all_records[int(max_items):]

                status_box = st.status("🤖 AI Cleaner running...", expanded=True)
                prog_bar = status_box.progress(0.0, text="Starting pre-filter...")
                live_metrics = status_box.empty()
                log_area = status_box.empty()
                logs = []

                def on_update(frac, msg, counts):
                    prog_bar.progress(min(max(frac, 0.0), 1.0), text=msg)
                    live_metrics.markdown(
                        f"**Live Tally:** ✅ Auto-Approved: `{counts['approved']}`  |  "
                        f"🟡 Needs Review: `{counts['review']}`  |  "
                        f"🗑️ Deleted: `{counts['deleted']}`"
                    )
                    logs.append(f"- {msg}")
                    log_area.markdown("\n".join(logs[-6:]))

                m = re.search(r"(\d+)", selected_name)
                grade_hint = f"Class {m.group(1)}" if m else ""

                approved, review, deleted, stats = clean_question_batch(
                    to_process,
                    grade_hint=grade_hint,
                    max_chars=int(max_len),
                    batch_size=int(batch_sz),
                    on_batch_update=on_update,
                )
                status_box.update(label="✅ AI Audit Complete — Review & Approve Below", state="complete", expanded=False)

                st.session_state["clean_stage"] = {
                    "mode": source_mode,
                    "path": selected_name,
                    "sha": file_sha,
                    "is_wrapped": is_wrapped,
                    "approved": approved,
                    "review": review,
                    "untouched": untouched,
                    "deleted": deleted,
                    "stats": stats,
                }
            except Exception as exc:
                st.error(f"Cleaning failed: {exc}")

        stage = st.session_state.get("clean_stage")
        if stage and stage["path"] == selected_name:
            tiles([
                ("Auto-Approved", len(stage["approved"]), "#16A34A"),
                ("Needs Review", len(stage["review"]), "#D97706"),
                ("Deleted / Waste", len(stage["deleted"]), "#DC2626"),
                ("Untouched", len(stage["untouched"]), "#4F46E5"),
            ])

            tab_rev, tab_app, tab_waste = st.tabs([
                f"🟡 Needs Approval ({len(stage['review'])})",
                f"✅ Approved Ready ({len(stage['approved'])})",
                f"🗑️ Deleted / Waste ({len(stage['deleted'])})",
            ])

            with tab_rev:
                if not stage["review"]:
                    st.success("No items waiting for approval.")
                else:
                    if st.button("✅ Approve All Review Items", key="approve_all_rev"):
                        stage["approved"].extend(stage["review"])
                        stage["review"] = []
                        st.rerun()

                    for idx, item in enumerate(stage["review"]):
                        with st.expander(f"Review #{idx + 1}: {item.get('_audit_reason', 'Verify item')}", expanded=True):
                            if item.get("_orig_question"):
                                st.caption("Original raw text:")
                                st.text(item["_orig_question"])
                            st.markdown("**Rendered Preview:** " + screen_math(item.get("question", "")))

                            m1, m2, m3 = st.columns(3)
                            g_val = m1.text_input("Grade", value=str(item.get("grade", "Class 9")), key=f"rev_g_{idx}")
                            c_val = m2.text_input("Chapter", value=str(item.get("chapter", "")), key=f"rev_c_{idx}")
                            s_val = m3.text_input("Subtopic", value=str(item.get("subtopic", "")), key=f"rev_sub_{idx}")

                            m4, m5, m6 = st.columns(3)
                            lvl_val = m4.text_input("Level", value=str(item.get("level", "Standard")), key=f"rev_lvl_{idx}")
                            blm_val = m5.text_input("Bloom", value=str(item.get("bloom", "Apply")), key=f"rev_blm_{idx}")
                            qt_val = m6.text_input("Question Type", value=str(item.get("question_type", "MCQ")), key=f"rev_qt_{idx}")

                            ed_q = st.text_area("Question (LaTeX)", value=str(item.get("question", "")), key=f"rev_q_{idx}", height=80)
                            ed_a = st.text_input("Answer", value=str(item.get("answer", "")), key=f"rev_a_{idx}")
                            ed_sol = st.text_area("Solution", value=str(item.get("solution", "")), key=f"rev_sol_{idx}", height=70)

                            b_ok, b_del = st.columns(2)
                            if b_ok.button("✅ Approve Item", key=f"rev_ok_{idx}", type="primary"):
                                item.update({
                                    "grade": g_val,
                                    "chapter": c_val,
                                    "subtopic": s_val,
                                    "level": lvl_val,
                                    "bloom": blm_val,
                                    "question_type": qt_val,
                                    "question": ed_q,
                                    "answer": ed_a,
                                    "solution": ed_sol,
                                })
                                stage["approved"].append(item)
                                stage["review"].pop(idx)
                                st.rerun()
                            if b_del.button("🗑️ Reject to Waste", key=f"rev_del_{idx}"):
                                item["_audit_reason"] = "Rejected by Admin"
                                item["_audit_stage"] = "Admin Review"
                                stage["deleted"].append(item)
                                stage["review"].pop(idx)
                                st.rerun()

            with tab_app:
                for idx, q in enumerate(stage["approved"][:20], 1):
                    col_q, col_rm = st.columns([5, 1])
                    meta = f"[{q.get('grade', '')} | {q.get('chapter', '')} | {q.get('subtopic', '')} | {q.get('level', '')} | {q.get('bloom', '')} | {q.get('question_type', '')}]"
                    col_q.markdown(f"**{idx}.** `{meta}`  \n" + screen_math(q.get("question", "")))
                    if col_rm.button("🗑️ Delete", key=f"app_del_{idx}"):
                        bad = stage["approved"].pop(idx - 1)
                        bad["_audit_reason"] = "Removed by Admin"
                        bad["_audit_stage"] = "Admin Review"
                        stage["deleted"].append(bad)
                        st.rerun()
                if len(stage["approved"]) > 20:
                    st.caption(f"Showing first 20 of {len(stage['approved'])} approved items.")

            with tab_waste:
                if not stage["deleted"]:
                    st.info("No deleted items.")
                for idx, bad in enumerate(stage["deleted"]):
                    col_txt, col_btn = st.columns([4, 1])
                    reason = bad.get("_audit_reason", "Rejected")
                    preview = str(first_value(bad, "question", "q", "question_text"))[:160]
                    col_txt.markdown(f"**[{bad.get('_audit_stage', 'AI')}] {reason}** — {html.escape(preview)}")
                    if col_btn.button("↩️ Restore", key=f"restore_{idx}"):
                        restored = stage["deleted"].pop(idx)
                        stage["approved"].insert(0, restored)
                        st.rerun()

            st.divider()
            col_pub, col_dl = st.columns(2)
            final_list = [_strip_audit_meta(x) for x in (stage["approved"] + stage["untouched"])]
            final_payload = {"questions": final_list} if stage["is_wrapped"] else final_list

            with col_pub:
                label = "🚀 Publish Approved Bank to GitHub" if stage["mode"] == "GitHub Repository (Cloud Sync)" else "💾 Save Approved Bank Locally"
                if st.button(label, type="primary", key="publish_clean_btn"):
                    if stage["review"]:
                        st.warning(f"Please approve or reject the {len(stage['review'])} item(s) in 'Needs Approval' first.")
                    else:
                        try:
                            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                            if stage["mode"] == "GitHub Repository (Cloud Sync)":
                                if stage["deleted"]:
                                    waste_path = f"waste/deleted_{Path(stage['path']).stem}_{ts}.json"
                                    push_json_to_github(
                                        waste_path,
                                        stage["deleted"],
                                        f"Archive {len(stage['deleted'])} deleted items from {stage['path']}",
                                    )
                                commit_url = push_json_to_github(
                                    stage["path"],
                                    final_payload,
                                    f"AI approved {stage['path']} ({len(final_list)} questions)",
                                    expected_sha=stage["sha"],
                                )
                                load_all_questions.clear()
                                st.session_state.pop("clean_stage", None)
                                st.success(f"Published to GitHub! [View commit]({commit_url})")
                            else:
                                waste_dir = ROOT_DIR / "waste"
                                waste_dir.mkdir(exist_ok=True)
                                if stage["deleted"]:
                                    (waste_dir / f"deleted_{Path(stage['path']).stem}_{ts}.json").write_text(
                                        json.dumps(stage["deleted"], indent=2, ensure_ascii=False), encoding="utf-8"
                                    )
                                (ROOT_DIR / stage["path"]).write_text(
                                    json.dumps(final_payload, indent=2, ensure_ascii=False), encoding="utf-8"
                                )
                                load_all_questions.clear()
                                st.session_state.pop("clean_stage", None)
                                st.success(f"Saved {len(final_list)} clean questions to {stage['path']}!")
                        except Exception as exc:
                            st.error(f"Save failed: {exc}")

            with col_dl:
                if stage["deleted"]:
                    st.download_button(
                        "⬇️ Download Waste Log (JSON)",
                        data=json.dumps(stage["deleted"], indent=2, ensure_ascii=False),
                        file_name=f"waste_{Path(stage['path']).name}",
                        mime="application/json",
                    )



def admin_four_folder_pipeline():
    """Tier-1 Raw Folders -> AI Clean & Admin Approve -> Tier-2 Live Approved Bank."""
    with st.container(key="panel_four_folders"):
        st.markdown("#### 🗂️ 4-Folder Raw Dataset Pipeline (Raw → AI Clean → Live Bank)")
        st.caption(
            "Raw folders inside `data/` (`mathperfect final`, `Numina`, `Olympiad`, `TextBook`) stay hidden from Teachers & Students "
            "until AI cleans them and you approve them into `data/approved/`."
        )

        folder_tabs = st.tabs([f"📁 {name}" for name in RAW_DATA_FOLDERS])
        for f_idx, folder_name in enumerate(RAW_DATA_FOLDERS):
            with folder_tabs[f_idx]:
                raw_dir = ROOT_DIR / "data" / folder_name
                approved_dir = ROOT_DIR / "data" / "approved" / folder_name
                raw_files = sorted(raw_dir.rglob("*.json")) if raw_dir.exists() else []
                approved_files = sorted(approved_dir.rglob("*.json")) if approved_dir.exists() else []

                c_m1, c_m2 = st.columns(2)
                c_m1.metric("Raw JSON Files (Tier 1)", len(raw_files))
                c_m2.metric("Approved Live Files (Tier 2)", len(approved_files))

                if not raw_files:
                    st.info(f"No `.json` files found in `data/{folder_name}`.")
                    continue

                rel_options = [str(p.relative_to(raw_dir)).replace("\\", "/") for p in raw_files]
                chosen_rel = st.selectbox(
                    f"Select raw JSON file in `{folder_name}`",
                    rel_options,
                    key=f"ff_sel_{f_idx}",
                )
                target_file = raw_dir / chosen_rel

                col1, col2, col3 = st.columns(3)
                audit_limit = col1.number_input("Questions to clean", min_value=5, max_value=300, value=25, step=5, key=f"ff_lim_{f_idx}")
                batch_sz = col2.number_input("AI batch size", min_value=5, max_value=40, value=15, step=5, key=f"ff_bsz_{f_idx}")
                max_chars = col3.number_input("Max characters", min_value=200, max_value=1500, value=600, step=50, key=f"ff_max_{f_idx}")

                if st.button(f"🤖 Run AI Cleaner on {chosen_rel}", type="primary", key=f"ff_run_{f_idx}"):
                    try:
                        raw_payload = json.loads(target_file.read_text(encoding="utf-8-sig"))
                        records = raw_payload["questions"] if isinstance(raw_payload, dict) and "questions" in raw_payload else (
                            raw_payload if isinstance(raw_payload, list) else []
                        )
                        to_audit = records[:int(audit_limit)]
                        remaining = records[int(audit_limit):]

                        status_box = st.status(f"Cleaning {chosen_rel} with Gemini AI...", expanded=True)
                        pbar = status_box.progress(0.0, text="Pre-filtering raw records...")
                        tally = status_box.empty()

                        def _prog(frac, msg, counts):
                            pbar.progress(min(max(frac, 0.0), 1.0), text=msg)
                            tally.markdown(
                                f"✅ Approved: `{counts['approved']}` | 🟡 Review: `{counts['review']}` | 🗑️ Waste: `{counts['deleted']}`"
                            )

                        m_grade = re.search(r"(\d+)", chosen_rel)
                        g_hint = f"Class {m_grade.group(1)}" if m_grade else ""
                        app_items, rev_items, del_items, stats = clean_question_batch(
                            to_audit,
                            grade_hint=g_hint,
                            max_chars=int(max_chars),
                            batch_size=int(batch_sz),
                            on_batch_update=_prog,
                        )
                        status_box.update(label="✅ AI Audit Finished — Review & Promote Below", state="complete", expanded=False)

                        st.session_state[f"ff_stage_{f_idx}"] = {
                            "folder": folder_name,
                            "rel": chosen_rel,
                            "approved": app_items,
                            "review": rev_items,
                            "deleted": del_items,
                            "remaining": remaining,
                        }
                    except Exception as exc:
                        st.error(f"AI Cleaning failed: {exc}")

                stage = st.session_state.get(f"ff_stage_{f_idx}")
                if stage and stage["rel"] == chosen_rel:
                    tiles([
                        ("AI Approved", len(stage["approved"]), "#16A34A"),
                        ("Needs Review", len(stage["review"]), "#D97706"),
                        ("Rejected Waste", len(stage["deleted"]), "#DC2626"),
                        ("Remaining Raw", len(stage["remaining"]), "#4F46E5"),
                    ])

                    if stage["review"]:
                        st.warning(f"{len(stage['review'])} item(s) need quick review before promoting to Tier 2.")
                        if st.button("✅ Approve All Review Items", key=f"ff_app_all_{f_idx}"):
                            stage["approved"].extend(stage["review"])
                            stage["review"] = []
                            st.rerun()
                        for r_i, r_item in enumerate(stage["review"]):
                            with st.expander(f"Review #{r_i + 1}: {r_item.get('_audit_reason', 'Check formatting')}", expanded=False):
                                st.markdown(screen_math(r_item.get("question", "")))
                                c_a, c_b = st.columns(2)
                                if c_a.button("✅ Approve", key=f"ff_ok_{f_idx}_{r_i}"):
                                    stage["approved"].append(stage["review"].pop(r_i))
                                    st.rerun()
                                if c_b.button("🗑️ Reject", key=f"ff_no_{f_idx}_{r_i}"):
                                    stage["deleted"].append(stage["review"].pop(r_i))
                                    st.rerun()

                    if st.button("🚀 Promote Approved Questions to Live User Bank (Tier 2)", type="primary", key=f"ff_promote_{f_idx}"):
                        if stage["review"]:
                            st.error("Please approve or reject all items in review first.")
                        else:
                            approved_dir.mkdir(parents=True, exist_ok=True)
                            out_file = approved_dir / Path(chosen_rel).name
                            existing_live = []
                            if out_file.exists():
                                try:
                                    old_live = json.loads(out_file.read_text(encoding="utf-8"))
                                    existing_live = old_live if isinstance(old_live, list) else old_live.get("questions", [])
                                except Exception:
                                    existing_live = []

                            cleaned_ready = [_strip_audit_meta(x) for x in stage["approved"]]
                            for q_obj in cleaned_ready:
                                q_obj.setdefault("source", folder_name)
                            merged_live = existing_live + cleaned_ready
                            out_file.write_text(json.dumps(merged_live, indent=2, ensure_ascii=False), encoding="utf-8")

                            # Archive waste locally
                            if stage["deleted"]:
                                w_dir = ROOT_DIR / "waste" / folder_name
                                w_dir.mkdir(parents=True, exist_ok=True)
                                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                                (w_dir / f"deleted_{Path(chosen_rel).stem}_{ts}.json").write_text(
                                    json.dumps(stage["deleted"], indent=2, ensure_ascii=False), encoding="utf-8"
                                )

                            load_all_questions.clear()
                            st.session_state.pop(f"ff_stage_{f_idx}", None)
                            st.success(
                                f"Promoted {len(cleaned_ready)} clean questions into `data/approved/{folder_name}/{out_file.name}`! "
                                "They are now live in Teacher & Student tabs."
                            )
                            st.rerun()

def tab_admin(by_tab, bad_files, file_report):
    banner("admin", "🔐 Admin Panel", "Branding, question bank and passwords.")
    if not st.session_state.admin_unlocked:
        with st.container(key="login"):
            with st.form("admin_login", border=False):
                entered = st.text_input("Admin password", type="password")
                if st.form_submit_button("Log in", width="stretch"):
                    if check_password("admin", entered):
                        st.session_state.admin_unlocked = True
                        st.rerun()
                    st.error("Incorrect password.")
        return

    st.button("Log out", on_click=set_value, args=("admin_unlocked", False))
    if not (configured_secret("ADMIN_PASSWORD") or load_settings().get("admin_hash")):
        st.warning("You are using the default admin password. Please change it under Passwords below.")
    everything = [q for tab in by_tab.values() for q in tab]
    tiles([("Questions", len(everything), "#4F46E5"), ("Quiz-ready MCQs", sum(map(is_mcq, everything)), "#16A34A"),
           ("Grades", len({q["grade"] for q in everything}), "#EA580C"),
           ("Chapters", len({q["chapter"] for q in everything}), "#0D9488")])

    left, right = st.columns(2)
    with left, st.container(key="panel_brand"):
        st.markdown("#### 🏫 Organisation and logo")
        org, logo = branding_inputs("admin")
        if st.button("Save organisation details"):
            if save_settings(org_name=org, logo=base64.b64encode(logo).decode() if logo else ""): st.rerun()
            st.error("Could not save: the app folder is read-only.")
    with right, st.container(key="panel_password"):
        st.markdown("#### 🔑 Passwords")
        with st.form("passwords", border=False, clear_on_submit=True):
            role = st.selectbox("Which password", ["Admin", "Teacher"]).lower()
            new = st.text_input("New password (at least 8 characters)", type="password")
            again = st.text_input("Type it again", type="password")
            if st.form_submit_button("Change password"):
                if configured_secret(f"{role.upper()}_PASSWORD"):
                    st.error("This password is set in Streamlit secrets. Change it there.")
                elif len(new) < 8 or new != again:
                    st.error("The two entries must match and have at least 8 characters.")
                elif save_settings(**{f"{role}_hash": hash_password(new)}):
                    st.success("Password changed.")
                else:
                    st.error("Could not save: the app folder is read-only.")
    with st.container(key="panel_bank"):
        st.markdown("#### 📚 Question bank")
        grades = sort_values("grade", {q["grade"] for q in everything})
        st.dataframe([{"Grade": g, **{CAT_LABELS[c]: sum(q["grade"] == g for q in by_tab[c]) for c in QUESTION_CATEGORIES}}
                      for g in grades], hide_index=True, width="stretch")
        st.markdown("**File by file** (every .json file the app found in its folder)")
        st.dataframe(file_report, hide_index=True, width="stretch")
        st.button("Reload question files", on_click=load_all_questions.clear)
        bank_health(by_tab, bad_files)
    admin_four_folder_pipeline()
    admin_ai_cleaner_studio()

# ---------------------------------------------------------------------------
# Student Portal
# ---------------------------------------------------------------------------
def start_quiz(questions, category_label, grade_label):
    st.session_state.update(
        quiz_qs=list(questions), quiz_idx=0, quiz_answers={}, quiz_active=True, quiz_submitted=False,
        quiz_start_time=time.time(), quiz_category=category_label, quiz_grade=grade_label,
        confirm_submit=False, report=None, home_tab="Student",
    )

def finish_quiz():
    st.session_state.quiz_elapsed = int(time.time() - st.session_state.quiz_start_time)
    st.session_state.update(quiz_active=False, quiz_submitted=True)

def end_quiz():
    st.session_state.update(quiz_active=False, quiz_submitted=False, quiz_qs=[], quiz_answers={}, report=None)

def record_answer(uid):
    st.session_state.quiz_answers[uid] = st.session_state[f"ans_{uid}"]
    st.session_state.confirm_submit = False

def go_to(index):
    st.session_state.update(quiz_idx=index, confirm_submit=False)

def request_submit(unanswered):
    if unanswered and not st.session_state.confirm_submit:
        st.session_state.confirm_submit = True
    else:
        finish_quiz()

def tab_student(by_tab):
    banner("student", "🎯 Student Portal · Quiz Arena", "Pick your challenge and play.")
    with st.container(key="setup"):
        st.markdown("<h3>Select Your Challenge</h3>", unsafe_allow_html=True)
        sources = ["Question bank"]
        chosen_set = [q for q in st.session_state.cart if is_mcq(q)]
        if chosen_set: sources.append("Teacher's selected questions")
        source = st.radio("Quiz source", sources, horizontal=True) if len(sources) > 1 else sources[0]

        if source != "Question bank":
            st.write(f"**{len(chosen_set)}** multiple-choice questions, in the teacher's order.")
            st.button("🚀 START QUIZ", key="start_selected", on_click=start_quiz,
                      args=(chosen_set, joined(CAT_LABELS[q["category"]] for q in chosen_set),
                            joined(q["grade"] for q in chosen_set)))
            return

        category = st.selectbox("Category", QUESTION_CATEGORIES, format_func=lambda c: f"{CAT_ICONS[c]} {CAT_LABELS[c]}")
        pool = [q for q in by_tab[category] if is_mcq(q)]
        if not pool:
            st.warning("This category has no multiple-choice questions yet.")
            return
        grade = st.selectbox("Grade", ["All Grades"] + sort_values("grade", {q["grade"] for q in pool}))
        if grade != "All Grades": pool = [q for q in pool if q["grade"] == grade]
        chapter = st.selectbox("Chapter", ["All Chapters"] + sort_values("chapter", {q["chapter"] for q in pool}))
        if chapter != "All Chapters": pool = [q for q in pool if q["chapter"] == chapter]
        limit = min(len(pool), 50)
        count = st.number_input(f"Number of Questions ({limit} available)", min_value=1, max_value=limit,
                                value=min(5, limit), key=f"count_{limit}")
        st.button("🚀 START QUIZ", key="start_bank", on_click=start_quiz,
                  args=(pool[:count], CAT_LABELS[category], grade))

@st.fragment(run_every=1)
def live_timer():
    seconds = int(time.time() - st.session_state.quiz_start_time)
    st.markdown(f"<div class='kbc-timer'>⏱️ {fmt_time(seconds)}</div>", unsafe_allow_html=True)

def quiz_screen():
    questions = st.session_state.quiz_qs
    total = len(questions)
    index = min(st.session_state.quiz_idx, total - 1)
    q = questions[index]
    answers = st.session_state.quiz_answers
    answered = sum(answers.get(item["uid"]) is not None for item in questions)

    with st.container(key="arena"):
        grade = st.session_state.quiz_grade
        chips = [q["grade"] if grade == "All Grades" else grade, st.session_state.quiz_category, f"Question {index + 1} of {total}"]
        st.markdown("<div class='kbc-chips'>" + "".join(f"<span class='kbc-chip'>{html.escape(c)}</span>" for c in chips) + "</div>",
                    unsafe_allow_html=True)
        live_timer()
        st.progress(answered / total, text=f"{answered} of {total} answered")
        with st.container(key="qbox"):
            st.markdown(screen_math(q["question"]))
        key = f"ans_{q['uid']}"
        st.session_state[key] = answers.get(q["uid"])
        st.radio("Choose your answer", range(len(q["options"])), key=key, on_change=record_answer, args=(q["uid"],),
                 format_func=lambda i: f"{option_label(i)}:  {screen_math(q['options'][i])}", width="stretch")

        previous, following = st.columns(2)
        previous.button("⬅️ Previous Question", on_click=go_to, args=(index - 1,), disabled=index == 0, width="stretch")
        if index < total - 1:
            following.button("Next Question ➡️", on_click=go_to, args=(index + 1,), width="stretch")
        else:
            unanswered = total - answered
            label = "Confirm Submit" if st.session_state.confirm_submit else "Submit Final Answers"
            following.button(label, on_click=request_submit, args=(unanswered,), width="stretch", type="primary")
            if st.session_state.confirm_submit:
                st.warning(f"{unanswered} question(s) are unanswered. Press Confirm Submit to finish anyway.")
    with st.expander("Leave quiz"):
        st.write("Leaving discards your answers.")
        st.button("Yes, leave the quiz", on_click=end_quiz)

def results_screen():
    rows = [(q, st.session_state.quiz_answers.get(q["uid"])) for q in st.session_state.quiz_qs]
    total = len(rows)
    correct = sum(chosen == q["correct"] for q, chosen in rows)
    skipped = sum(chosen is None for _, chosen in rows)
    elapsed = st.session_state.quiz_elapsed

    with st.container(key="results"):
        st.markdown("<h3>📊 Performance Analysis</h3>", unsafe_allow_html=True)
        st.success(f"**Final Score: {correct} / {total}**  ({correct / total:.0%})")
        for column, (label, value) in zip(st.columns(4), [
                ("Correct", correct), ("Incorrect", total - correct - skipped),
                ("Unanswered", skipped), ("Time taken", fmt_time(elapsed))]):
            column.metric(label, value)

        if total <= 10:
            st.markdown("#### Question results (green = correct, red = not correct)")
            st.markdown(bars_html({f"Question {n}": (int(c == q["correct"]), 1) for n, (q, c) in enumerate(rows, 1)}),
                        unsafe_allow_html=True)
        else:
            st.markdown("#### Overall")
            st.markdown(bars_html({"All questions": (correct, total)}), unsafe_allow_html=True)
            for field, heading in (("difficulty", "Difficulty-level performance"), ("bloom", "Bloom's Taxonomy performance")):
                st.markdown(f"#### {heading}")
                stats = breakdown(rows, field)
                if set(stats) == {"Not tagged"}: st.caption("These questions carry no tag for this analysis.")
                else: st.markdown(bars_html(stats), unsafe_allow_html=True)
            radar = radar_source(rows)
            if radar:
                st.markdown(f"#### {radar[0]} radar")
                st.markdown(radar_svg(radar[1]), unsafe_allow_html=True)

        with st.expander("Review your answers"):
            for number, (q, chosen) in enumerate(rows, 1):
                mark = "✅" if chosen == q["correct"] else "❌"
                st.markdown(f"{mark} **Q{number}.** " + screen_math(q["question"]))
                st.markdown("Your answer: " + ("Not answered" if chosen is None else screen_math(q["options"][chosen])))

        st.markdown("#### Generate Detailed Report")
        password = has_password("teacher")
        org, logo = branding_inputs("report")
        with st.form("report_form"):
            name = st.text_input("Student Name")
            section = st.text_input("Class / Section (optional)")
            roll = st.text_input("Roll Number (optional)")
            school = st.text_input("School (optional)")
            code = st.text_input("Teacher password, to include solutions (optional)", type="password") if password else ""
            if st.form_submit_button("Generate Detailed Report"):
                authorised = password and check_password("teacher", code)
                if not name.strip():
                    st.error("Please enter the student's name.")
                elif code and not authorised:
                    st.error("Incorrect teacher password. Leave it empty for a report without solutions.")
                else:
                    details = {"Student": name.strip(), "Class / Section": section, "Roll number": roll,
                               "School": school, "Date": date.today().strftime("%d %B %Y")}
                    with st.spinner("Creating your report..."):
                        pdf_bytes, failed = build_report(details, rows, st.session_state.quiz_category, elapsed, authorised, org, logo)
                    safe_name = re.sub(r"[^\w\- ]", "", name).strip() or "student"
                    st.session_state.report = (pdf_bytes, f"{safe_name}_report.pdf", len(failed))
        if not password:
            st.caption("Reports leave out correct answers and solutions until a teacher password is set up.")
        if st.session_state.report:
            pdf_bytes, file_name, failed_count = st.session_state.report
            if failed_count: st.warning(f"{failed_count} formula(s) could not be typeset. They are marked in the PDF.")
            st.download_button("⬇️ Download Report", data=pdf_bytes, file_name=file_name, mime="application/pdf", on_click="ignore")

        st.button("Play Again", on_click=end_quiz)

# ---------------------------------------------------------------------------
# Main Execution
# ---------------------------------------------------------------------------
def main():
    st.set_page_config(page_title=f"Math Perfect Studio | {SITE}", layout="wide")
    # Keep the light theme even if the computer is in dark mode and config.toml is missing.
    st._config.set_option("theme.base", "light")
    st._config.set_option("theme.primaryColor", "#4F46E5")
    st.markdown(CSS, unsafe_allow_html=True)
    init_state()
    render_header()

    all_questions, by_tab, bad_files, file_report = load_all_questions()
    if not all_questions:
        st.error("No questions found. Please ensure JSON banks are in the directory.")
        for problem in bad_files: st.error(f"File could not be read: {problem}")
        return

    # During a quiz and its results, only that screen is shown (no teacher tab, no distractions).
    if st.session_state.quiz_active:
        quiz_screen()
        return
    if st.session_state.quiz_submitted:
        results_screen()
        return

    t_admin, t_teacher, t_student = st.tabs(MAJOR_TABS, default=st.session_state.home_tab)
    with t_admin: tab_admin(by_tab, bad_files, file_report)
    with t_teacher: tab_teacher(by_tab, bad_files)
    with t_student: tab_student(by_tab)

if __name__ == "__main__":
    main()
