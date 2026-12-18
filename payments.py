"""SkipCash payment gateway (Qatar). Works only when the keys are set in Streamlit Secrets:

SKIPCASH_CLIENT_ID, SKIPCASH_KEY_ID, SKIPCASH_KEY_SECRET  (and SKIPCASH_SANDBOX = "true" while testing)

Without them the site stays in demo mode: purchases are recorded without charging.
"""
import base64
import hashlib
import hmac
import os
import uuid

import requests
import streamlit as st

SANDBOX_URL = "https://skipcashtest.azurewebsites.net"
LIVE_URL = "https://api.skipcash.app"
SIGN_FIELDS = ["Uid", "KeyId", "Amount", "FirstName", "LastName", "Phone", "Email", "Street", "City",
               "State", "Country", "PostalCode", "TransactionId"]


def _secret(name):
    try:
        v = st.secrets.get(name)
    except Exception:
        v = None
    return str(v or os.environ.get(name) or "").strip().strip('"').strip("'")


def enabled():
    return all(_secret(k) for k in ("SKIPCASH_CLIENT_ID", "SKIPCASH_KEY_ID", "SKIPCASH_KEY_SECRET"))


def _base():
    return SANDBOX_URL if _secret("SKIPCASH_SANDBOX").lower() in ("1", "true", "yes") else LIVE_URL


def _sign(data):
    msg = ",".join(f"{k}={data[k]}" for k in SIGN_FIELDS if data.get(k))
    extra = [f"{k}={v}" for k, v in data.items() if k not in SIGN_FIELDS and v]
    if extra:
        msg += "," + extra[0]
    return base64.b64encode(hmac.new(_secret("SKIPCASH_KEY_SECRET").encode(), msg.encode(), hashlib.sha256).digest()).decode()


def create_payment(amount, txn, name, email, phone="+97400000000"):
    """Returns the SkipCash pay URL, or raises RuntimeError with the gateway's message."""
    first, _, last = (name or "Student").strip().partition(" ")
    data = {"Uid": str(uuid.uuid4()), "KeyId": _secret("SKIPCASH_KEY_ID"), "Amount": f"{amount:.2f}",
            "FirstName": first[:60] or "Student", "LastName": (last or first)[:60], "Phone": phone[:15],
            "Email": email[:255], "Street": "Doha", "City": "Doha", "State": "QA", "Country": "QA",
            "PostalCode": "00000", "TransactionId": txn}
    r = requests.post(_base() + "/api/v1/payments", json=data, headers={"Authorization": _sign(data)}, timeout=20)
    body = r.json() if r.content else {}
    obj = body.get("resultObj") or {}
    if r.ok and obj.get("payUrl"):
        return obj["payUrl"]
    raise RuntimeError(body.get("errorMessage") or f"HTTP {r.status_code}")


def get_payment(payment_id):
    """Returns (paid: bool, transaction_id) for a SkipCash payment id."""
    r = requests.get(f"{_base()}/api/v1/payments/{payment_id}", headers={"Authorization": _secret("SKIPCASH_CLIENT_ID")}, timeout=20)
    body = r.json() if r.content else {}
    obj = (body or {}).get("resultObj") or {}
    return obj.get("statusId") == 2, obj.get("transactionId")
