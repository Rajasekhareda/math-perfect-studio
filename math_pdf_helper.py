import re
import streamlit as st

def inject_math_css():
    st.markdown(
        """
        <style>
        .katex-display {
            text-align: left !important;
            margin: 0.4em 0 !important;
            overflow-x: auto;
        }
        .katex {
            font-size: 1.08em !important;
            line-height: 1.5 !important;
        }
        .stMarkdown p, .stMarkdown li, .stMarkdown div {
            text-align: left !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

def format_math_web(text) -> str:
    if text is None:
        return ""
    s = str(text)
    # Convert \[ ... \] and \( ... \) to Streamlit KaTeX delimiters
    s = re.sub(r"\\\[(.*?)\\\]", r"$$\1$$", s, flags=re.DOTALL)
    s = re.sub(r"\\\((.*?)\\\)", r"$\1$", s, flags=re.DOTALL)
    # If raw LaTeX commands like \frac{...}{...} appear outside $...$, wrap them
    if "$" not in s and re.search(r"\\(frac|dfrac|sqrt|times|div|pm|leq|geq|pi|theta)\b", s):
        s = re.sub(
            r"(\\(?:d?frac\{[^{}]+\}\{[^{}]+\}|sqrt\{[^{}]+\}|times|div|pm|leq|geq|pi|theta))",
            r"$\1$",
            s,
        )
    return s

def format_math_pdf(text) -> str:
    if text is None:
        return ""
    s = str(text)
    s = s.replace("$$", "").replace("$", "").replace("\\(", "").replace("\\)", "").replace("\\[", "").replace("\\]", "")
    s = re.sub(r"\\d?frac\{([^{}]+)\}\{([^{}]+)\}", r"\1/\2", s)
    s = re.sub(r"\\sqrt\{([^{}]+)\}", r"√(\1)", s)
    replacements = {
        r"\times": "×",
        r"\div": "÷",
        r"\pm": "±",
        r"\leq": "≤",
        r"\geq": "≥",
        r"\neq": "≠",
        r"\approx": "≈",
        r"\pi": "π",
        r"\theta": "θ",
        r"\degree": "°",
        r"^\circ": "°",
        r"\cdot": "·",
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    s = s.replace("{", "").replace("}", "")
    return s.strip()