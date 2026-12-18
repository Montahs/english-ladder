"""Sends email through any SMTP account (e.g. Gmail with an app password).

Streamlit Secrets: SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM (optional).
"""
import os
import smtplib
from email.message import EmailMessage

import streamlit as st


def _s(name, default=""):
    try:
        v = st.secrets.get(name)
    except Exception:
        v = None
    return str(v or os.environ.get(name) or default).strip()


def enabled():
    return bool(_s("SMTP_HOST") and _s("SMTP_USER") and _s("SMTP_PASSWORD"))


def send(to, subject, text, html=None):
    msg = EmailMessage()
    msg["From"] = _s("SMTP_FROM") or _s("SMTP_USER")
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    port = int(_s("SMTP_PORT", "587"))
    if port == 465:
        with smtplib.SMTP_SSL(_s("SMTP_HOST"), port, timeout=20) as s:
            s.login(_s("SMTP_USER"), _s("SMTP_PASSWORD"))
            s.send_message(msg)
    else:
        with smtplib.SMTP(_s("SMTP_HOST"), port, timeout=20) as s:
            s.starttls()
            s.login(_s("SMTP_USER"), _s("SMTP_PASSWORD"))
            s.send_message(msg)
