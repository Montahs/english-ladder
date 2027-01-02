"""SkipCash payment gateway (Qatar). Works only when the keys are set in Streamlit Secrets:

SKIPCASH_CLIENT_ID, SKIPCASH_KEY_ID, SKIPCASH_KEY_SECRET  (and SKIPCASH_SANDBOX = "true" while testing)

Without them nothing is sold. To try the site without money, set PAYMENTS_DEMO = "true": purchases open at once and are
marked "demo", so they never count as sales and stop opening anything once real payments are on.
"""
import base64
import hashlib
import hmac
import re
import uuid
from datetime import datetime, timedelta

import requests

SANDBOX_URL = "https://skipcashtest.azurewebsites.net"
LIVE_URL = "https://api.skipcash.app"
SIGN_FIELDS = ["Uid", "KeyId", "Amount", "FirstName", "LastName", "Phone", "Email", "Street", "City",
               "State", "Country", "PostalCode", "TransactionId"]


def _secret(name):
    import db
    return db.secret(name).strip('"').strip("'")


def enabled():
    return all(_secret(k) for k in ("SKIPCASH_CLIENT_ID", "SKIPCASH_KEY_ID", "SKIPCASH_KEY_SECRET"))


def _on(name):
    return _secret(name).lower() in ("1", "true", "yes", "on")


def mode():
    """live = real money / sandbox = SkipCash's test site / demo = no gateway, opens at once / off = nothing is sold."""
    import db
    if enabled():
        return "sandbox" if _on("SKIPCASH_SANDBOX") else "live"
    return "demo" if _on("PAYMENTS_DEMO") or (db.is_local() and not db.on_cloud()) else "off"


def _base():
    return SANDBOX_URL if _on("SKIPCASH_SANDBOX") else LIVE_URL


def _sign(data):
    msg = ",".join(f"{k}={data[k]}" for k in SIGN_FIELDS if data.get(k))
    extra = [f"{k}={v}" for k, v in data.items() if k not in SIGN_FIELDS and v]
    if extra:
        msg += "," + extra[0]
    return base64.b64encode(hmac.new(_secret("SKIPCASH_KEY_SECRET").encode(), msg.encode(), hashlib.sha256).digest()).decode()


def create_payment(amount, txn, name, email, phone="+97400000000"):
    """Returns (payment id, pay URL), or raises RuntimeError with the gateway's message."""
    first, _, last = (name or "Student").strip().partition(" ")
    data = {"Uid": str(uuid.uuid4()), "KeyId": _secret("SKIPCASH_KEY_ID"), "Amount": f"{amount:.2f}",
            "FirstName": first[:60] or "Student", "LastName": (last or first)[:60], "Phone": phone[:15],
            "Email": email[:255], "Street": "Doha", "City": "Doha", "State": "QA", "Country": "QA",
            "PostalCode": "00000", "TransactionId": txn}
    r = requests.post(_base() + "/api/v1/payments", json=data, headers={"Authorization": _sign(data)}, timeout=20)
    body = r.json() if r.content else {}
    obj = body.get("resultObj") or {}
    if r.ok and obj.get("id") and str(obj.get("payUrl") or "").startswith("https://"):
        return str(obj["id"]), obj["payUrl"]
    raise RuntimeError(body.get("errorMessage") or f"HTTP {r.status_code}")


STATUS = {0: "pending", 1: "pending", 2: "paid", 3: "canceled", 4: "failed", 5: "failed", 6: "refunded",
          7: "hold", 8: "hold"}   # 7 refund under way, 8 refund failed: nothing changes here until it is settled


def get_payment(payment_id):
    """What the gateway itself says: {id, txn, status, amount, currency}. Raises if it can't be asked or answers nonsense."""
    if not re.fullmatch(r"[A-Za-z0-9-]{1,60}", payment_id or ""):
        raise ValueError("bad payment id")
    r = requests.get(f"{_base()}/api/v1/payments/{payment_id}", headers={"Authorization": _secret("SKIPCASH_CLIENT_ID")}, timeout=8)
    r.raise_for_status()
    obj = (r.json() or {}).get("resultObj") or {}
    return dict(id=str(obj.get("id") or ""), txn=obj.get("transactionId"), status=STATUS[obj.get("statusId")],
                amount=obj.get("amount"), currency=str(obj.get("currency") or "").upper())


def check(order):
    """Asks the gateway about one order and applies the answer. Returns the order's status; "unknown" if it can't be told now."""
    import db
    if order["status"] != "pending" and order["status"] not in ("canceled", "failed"):
        return order["status"]
    if mode() != order["mode"] or not order["payment_id"]:
        return "unknown"
    try:
        pay = get_payment(order["payment_id"])
    except Exception:
        db.touch_order(order["txn"])
        return "unknown"
    return db.settle_order(order["txn"], pay) or "unknown"


def start(user, kind, item, amount):
    """Buy something. Returns (result, pay_url): "done" opened now, "pay" go to pay_url, "wait" an earlier try is still being
    checked so no second payment is opened, "error" the gateway didn't open a page, "off" nothing is sold."""
    import db
    m = mode()
    if m == "off":
        return "off", None
    if m == "demo":
        db.demo_order(user["id"], kind, item, amount)
        return "done", None
    o, new = db.begin_order(user["id"], kind, item, amount, m)
    if not new:
        if not o["payment_id"]:
            if datetime.utcnow() - o["created_at"] < timedelta(minutes=2):
                return "wait", None
            db.fail_order(o["txn"], "no page")
        else:
            now = check(o)
            if now == "pending":
                return "pay", o["pay_url"]
            if now not in ("canceled", "failed"):
                return ("done" if now == "paid" else "wait"), None
        o, new = db.begin_order(user["id"], kind, item, amount, m)
        if not new:
            return "wait", None
    try:
        pid, url = create_payment(amount, o["txn"], user["name"], user["email"])
    except Exception:
        db.fail_order(o["txn"], "no page")
        return "error", None
    db.set_order_payment(o["txn"], pid, url)
    return "pay", url
