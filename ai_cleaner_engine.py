"""AI Math Dataset Cleaner matching exact MathPerfect schema with inline MCQ extraction."""

import json
import os
import re
import streamlit as st
from google import genai
from pydantic import BaseModel


class AuditDecision(BaseModel):
    index: int
    status: str
    reason: str
    cleaned_question: str
    cleaned_options: list[str]
    cleaned_answer: str
    cleaned_solution: str
    grade: str
    chapter: str
    subtopic: str
    level: str
    bloom: str
    question_type: str


class BatchAuditResponse(BaseModel):
    results: list[AuditDecision]


def get_gemini_key() -> str:
    try:
        key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        key = ""
    return str(key or os.environ.get("GEMINI_API_KEY", "")).strip()


def _get_gemini_client() -> genai.Client:
    key = get_gemini_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is missing in .streamlit/secrets.toml or environment variables.")
    return genai.Client(api_key=key)


def _extract_q_text(item: dict) -> str:
    for k in ("question", "q", "question_text", "prompt"):
        val = item.get(k)
        if val and str(val).strip():
            return str(val).strip()
    return ""


def strip_option_prefix(opt: str) -> str:
    s = str(opt).strip()
    for _ in range(2):
        s = re.sub(r"^(?:option\s*)?\(?[A-Da-d1-4]\s*[).:\-]\s*", "", s, flags=re.IGNORECASE).strip()
    return s


def split_inline_mcq(q_text: str, existing_opts: list | dict | None) -> tuple[str, list[str]]:
    clean_existing = []
    if isinstance(existing_opts, dict):
        clean_existing = [strip_option_prefix(existing_opts[k]) for k in sorted(existing_opts.keys()) if str(existing_opts[k]).strip()]
    elif isinstance(existing_opts, list):
        for o in existing_opts:
            val = o.get("text", o.get("value", "")) if isinstance(o, dict) else o
            if val is not None and str(val).strip():
                clean_existing.append(strip_option_prefix(str(val)))

    matches = list(re.finditer(r"(?:^|\s|[?.])\(?([a-dA-D])\s*[).] ?", q_text))
    if len(matches) >= 2:
        letters = [m.group(1).lower() for m in matches]
        if ("a" in letters and "b" in letters) or ("b" in letters and "c" in letters):
            stem = q_text[: matches[0].start()].strip()
            if matches[0].group(0).lstrip().startswith(("?", ".")):
                stem += matches[0].group(0).lstrip()[0]
            extracted = []
            for i, m in enumerate(matches):
                end_pos = matches[i + 1].start() if i + 1 < len(matches) else len(q_text)
                opt_body = strip_option_prefix(q_text[m.end() : end_pos])
                if opt_body:
                    extracted.append(opt_body)
            if len(extracted) >= 2:
                return stem, (clean_existing if len(clean_existing) >= len(extracted) else extracted)
    return q_text, clean_existing


def fast_prefilter(item: dict, max_chars: int = 900, skip_prefilter: bool = False) -> tuple[bool, str]:
    if not isinstance(item, dict):
        return True, "Record is not a valid JSON object"
    q_text = _extract_q_text(item)
    if not q_text:
        return True, "Empty question text"
    if skip_prefilter:
        return False, ""
    if len(q_text) > max_chars:
        return True, f"Exceeds {max_chars} chars ({len(q_text)} chars)"
    if re.search(r"<[^>]+>|http[s]?://|www\.", q_text, re.IGNORECASE):
        return True, "Contains raw HTML tags or URLs"
    if re.search(r"\b(see|refer to|in the|given|from the)\s+(figure|diagram|graph|image|picture|chart|table)\b", q_text, re.IGNORECASE):
        return True, "Depends on missing diagram/figure"
    return False, ""


def clean_question_batch(items: list[dict], grade_hint: str = "", max_chars: int = 900, batch_size: int = 15, skip_prefilter: bool = False, on_batch_update=None):
    client = _get_gemini_client()
    candidates, deleted = [], []
    for idx, item in enumerate(items):
        is_junk, reason = fast_prefilter(item, max_chars=max_chars, skip_prefilter=skip_prefilter)
        if is_junk:
            bad = dict(item) if isinstance(item, dict) else {"raw": str(item)}
            bad["_audit_reason"] = reason
            bad["_audit_stage"] = "Pre-filter"
            deleted.append(bad)
        else:
            candidates.append((idx, item))

    approved, review = [], []
    if not candidates:
        return approved, review, deleted, {"total": len(items), "approved": 0, "review": 0, "prefilter_deleted": len(deleted), "ai_deleted": 0}

    ai_deleted_count = 0
    total_batches = max(1, (len(candidates) + batch_size - 1) // batch_size)
    for b_idx, start in enumerate(range(0, len(candidates), batch_size)):
        batch = candidates[start : start + batch_size]
        payload = []
        for orig_idx, item in batch:
            raw_q = _extract_q_text(item)
            raw_opts = item.get("options") or item.get("cleaned_options") or []
            stem_q, pre_opts = split_inline_mcq(raw_q, raw_opts)
            payload.append({
                "index": orig_idx,
                "question": stem_q,
                "options": pre_opts,
                "answer": item.get("answer") or item.get("a") or item.get("verified_correct_answer") or "",
                "solution": item.get("solution") or item.get("concise_solution") or item.get("explanation") or "",
                "grade": item.get("grade") or grade_hint,
                "chapter": item.get("chapter") or "",
                "subtopic": item.get("subtopic") or item.get("topic") or "",
                "level": item.get("level") or item.get("difficulty") or "",
                "bloom": item.get("bloom") or "",
                "question_type": "MCQ" if len(pre_opts) >= 2 else (item.get("question_type") or ""),
            })

        prompt = (
            f"Audit K-12 Mathematics questions ({grade_hint or 'Class 1 to Class 12'}). "
            "Separate inline options into cleaned_options without prefixes like '(a)' or 'b)'. "
            "Set question_type='MCQ' whenever cleaned_options has 2+ items.\n"
            f"Items:\n{json.dumps(payload, ensure_ascii=False)}"
        )
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": BatchAuditResponse,
                "temperature": 0.1,
            },
        )
        parsed = BatchAuditResponse.model_validate_json(response.text)
        decisions = {d.index: d for d in parsed.results}

        for orig_idx, item in batch:
            dec = decisions.get(orig_idx)
            status = dec.status.lower().strip() if (dec and dec.status) else "delete"
            orig_q = _extract_q_text(item)
            if status in ("approve", "review"):
                clean_item = dict(item)
                clean_item["_orig_question"] = orig_q
                clean_item["_audit_reason"] = dec.reason
                raw_ai_q = dec.cleaned_question or orig_q
                ai_opts = [strip_option_prefix(o) for o in (dec.cleaned_options or []) if strip_option_prefix(o)]
                final_q, final_opts = split_inline_mcq(raw_ai_q, ai_opts)
                final_opts = [strip_option_prefix(o) for o in final_opts if strip_option_prefix(o)]
                clean_item["question"] = final_q
                clean_item["options"] = final_opts
                clean_item["answer"] = strip_option_prefix(dec.cleaned_answer) if len(final_opts) >= 2 else (dec.cleaned_answer or "").strip()
                clean_item["solution"] = (dec.cleaned_solution or "").strip()
                clean_item["grade"] = dec.grade or grade_hint or "Class 9"
                clean_item["chapter"] = dec.chapter or "General Mathematics"
                clean_item["subtopic"] = dec.subtopic or ""
                clean_item["level"] = dec.level or "Standard"
                clean_item["bloom"] = dec.bloom or "Apply"
                clean_item["question_type"] = "MCQ" if len(final_opts) >= 2 else (dec.question_type or "Subjective")
                if status == "approve":
                    approved.append(clean_item)
                else:
                    review.append(clean_item)
            else:
                bad = dict(item)
                bad["_audit_reason"] = dec.reason if dec else "AI rejected"
                bad["_audit_stage"] = "Gemini AI"
                deleted.append(bad)
                ai_deleted_count += 1

        if on_batch_update:
            on_batch_update(
                (b_idx + 1) / total_batches,
                f"Batch {b_idx + 1}/{total_batches} complete.",
                {"approved": len(approved), "review": len(review), "deleted": len(deleted)},
            )

    return (
        approved,
        review,
        deleted,
        {
            "total": len(items),
            "approved": len(approved),
            "review": len(review),
            "prefilter_deleted": len(deleted) - ai_deleted_count,
            "ai_deleted": ai_deleted_count,
        },
    )
