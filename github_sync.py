"""Cloud-safe GitHub sync module for Math Perfect Studio."""
import os
import streamlit as st

def github_configured() -> bool:
    try:
        tok = st.secrets.get("GITHUB_TOKEN", "")
    except Exception:
        tok = ""
    return bool(str(tok or os.environ.get("GITHUB_TOKEN", "")).strip())

def push_file_to_github(*args, **kwargs):
    return False, "Use local Git push from PC to sync approved JSON banks."

def sync_questions_to_github(*args, **kwargs):
    return False, "Use local Git push from PC to sync approved JSON banks."

def get_github_config(*args, **kwargs):
    return {}

def list_github_json_files(*args, **kwargs):
    return False, 'Not configured on cloud'

def pull_json_from_github(*args, **kwargs):
    return False, 'Not configured on cloud'

def push_json_to_github(*args, **kwargs):
    return False, 'Not configured on cloud'
