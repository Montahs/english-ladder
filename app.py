"""English Ladder | سُلّم الإنجليزية — Streamlit app with a Neon Postgres database."""
import random
import secrets
from datetime import datetime, time, timedelta
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import db
import mailer
import payments
import questions
from content import (D, GAME_PRICE, HOUR_PRICE, PLAN_PRICE, KINDS, LEVELS, RANK_XP, STAGES, TEST_PRICE, TRACKS)

st.set_page_config(page_title="سُلّم الإنجليزية | منهج الإنجليزي قطر وفلسطين · English Ladder", page_icon="📘", layout="wide")

ASSETS = Path(__file__).parent / "assets"
M = "#6B0F2A"
FONT = "var(--f)"

# ---------------- state ----------------
ss = st.session_state
ss.setdefault("lang", "ar")
ss.setdefault("user", None)
ss.setdefault("game", None)
ss.setdefault("cur", {c: {"stage": 0, "g": 1, "kind": 0, "term": 1} for c in ("qa", "ps", "gen")})
ss.setdefault("ge_ver", 0)
ss.setdefault("gen_lvl", 1)
ss.setdefault("book_track", 0)
ss.setdefault("book_grade", None)
ss.setdefault("flash", [])
ss.setdefault("quote", random.randrange(6))
if "prog" not in ss:
    ss.prog = dict(db.EMPTY, days=[])


LANG = ss.lang  # captured per run, so formatters stay consistent


def T(k):
    return D[LANG].get(k, D["ar"].get(k, k))


def F(k, **kw):
    return T(k).format(**kw)


def doha_now():
    return datetime.now(ZoneInfo("Asia/Qatar")).replace(tzinfo=None)


def num(n):
    s = str(n)
    return s.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")) if LANG == "ar" else s


def money(n):
    return f"{num(n)} ر.ق" if ss.lang == "ar" else f"QAR {n}"


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def gname(g):
    return F("grade", g=T("gnames")[g - 1])


def glabel(c, g):
    if c == "gen":
        return f"{LEVELS[g - 1]} · {T('lvls')[g - 1]}"
    if c == "qa" and g >= 10:
        return gname(g) + " · " + T("sec")[g - 10]
    if c == "ps" and g == 12:
        return gname(g) + " · " + T("tawjihi")
    if c == "ps" and g == 11:
        return gname(g) + " · " + T("ps11")
    return gname(g)


@st.cache_data
def img_b64(path):
    import base64
    ext = path.rsplit(".", 1)[-1].replace("jpg", "jpeg")
    return f"data:image/{ext};base64," + base64.b64encode(Path(path).read_bytes()).decode()


def img(name):
    for ext in ("jpg", "jpeg", "png", "webp"):
        p = ASSETS / f"{name}.{ext}"
        if p.exists():
            return str(p)
    return None


# ---------------- style ----------------
rtl = ss.lang == "ar"
st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans:wght@400;500;600;700;800&family=Noto+Sans+Arabic:wght@400;500;600;700;800&display=swap');
:root {{--f:'Noto Sans','Noto Sans Arabic',system-ui,sans-serif}}
.stApp, .stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp button, .stApp input,
.stApp textarea, .stApp [data-baseweb="select"], .stApp table, .stApp td, .stApp th {{font-family:var(--f) !important}}
.stApp {{background:#fff; {"direction:rtl;" if rtl else ""}}}
{".stApp p, .stApp li, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp label {text-align:right}" if rtl else ""}
{"[data-testid=stPopoverBody] {direction:rtl; text-align:right}" if rtl else ""}
.block-container {{max-width:1200px; padding-top:2.2rem !important}}
header[data-testid="stHeader"] {{display:none}}
h1, h2, h3 {{color:{M} !important; font-weight:800 !important}}
[data-testid="stIconMaterial"] {{color:{M}}}
button[kind="primary"] [data-testid="stIconMaterial"], button[data-testid="stBaseButton-primary"] [data-testid="stIconMaterial"] {{color:#fff}}
footer {{visibility:hidden}}
.brand {{display:flex; align-items:center; gap:10px; font:800 26px {FONT}; color:{M}}}
.brand b {{background:{M}; color:#fff; border-radius:10px; padding:0 9px; font-size:18px}}
.hero h1 {{font-size:clamp(32px,4.6vw,50px); line-height:1.15; margin:0 0 10px}}
.hero p {{font-size:18px; color:#6b5560}}
.quote {{background:#fbf5f7; border-inline-start:5px solid {M}; border-radius:14px; padding:14px 18px; font:700 20px/1.6 {FONT}; color:{M}; margin:16px 0}}
.quote small {{display:block; font-weight:400; font-size:14px; color:#6b5560}}
.chips {{display:flex; gap:8px; flex-wrap:wrap}}
.chips span {{border:1.5px solid #ecdde3; border-radius:999px; padding:4px 14px; font-weight:600; font-size:15px}}
.band {{height:12px; border-radius:6px; margin:6px 0 14px}}
.band.qa {{background:linear-gradient(90deg,#fff 0 18%,{M} 18%)}}
.band.ps {{background:linear-gradient(90deg,#111 0 33%,#fff 33% 34%,#007A3D 34% 67%,#CE1126 67%)}}
.motiv {{text-align:center; font:700 20px {FONT}; color:#6b5560; margin-top:18px}}
.rung {{display:flex; align-items:center; gap:12px; padding:9px 14px; border-radius:14px; background:#fbf5f7; margin-bottom:8px; border:2px solid transparent}}
.rung .n {{width:38px; height:38px; border-radius:50%; display:grid; place-items:center; font-weight:800; background:#fff; color:{M}; border:1.5px solid #ecdde3; flex:none}}
.rung.done .n {{background:{M}; color:#fff}}
.rung.cur {{background:{M}; color:#fff}}
.rung.cur .n {{background:#fff; color:{M}}}
.rung.lock {{opacity:.55}}
.rung small {{display:block; font-size:12px; opacity:.8}}
.bigq {{font:800 30px {FONT}; text-align:center; direction:ltr; margin:6px 0 14px; color:#2a0d17}}
.ansrow {{direction:ltr; text-align:center; min-height:44px; padding:8px; border:2px dashed #ecdde3; border-radius:12px; font:700 20px {FONT}; margin-bottom:10px}}
.badge {{display:inline-block; border-radius:999px; padding:5px 12px; margin:3px; font-weight:600; font-size:14px; border:1.5px dashed #ecdde3; color:#8a7580}}
.badge.on {{background:{M}; color:#fff; border:1.5px solid {M}}}
@media (max-width:640px) {{
  .block-container {{padding:.8rem .9rem 5rem !important}}
  .st-key-top [data-testid="stHorizontalBlock"] {{flex-wrap:nowrap !important; gap:.4rem !important; align-items:center}}
  .st-key-top [data-testid="stColumn"] {{min-width:0 !important; width:auto !important; flex:0 0 auto !important}}
  .st-key-top > * > [data-testid="stColumn"]:first-child {{flex:1 1 auto !important}}
  .st-key-top .hi, .st-key-top button span:has(> [data-testid="stIconMaterial"]) {{display:none}}
  .st-key-top .stButton button {{padding:4px 10px; min-height:42px; white-space:nowrap}}
  .brand {{font-size:17px; gap:5px; white-space:nowrap}} .brand b {{font-size:14px; padding:0 6px}}
  .st-key-topnav [data-testid="stButtonGroup"] > div {{flex-wrap:nowrap !important; overflow-x:auto; justify-content:flex-start !important}}
  .st-key-topnav button {{flex:0 0 auto !important; min-height:44px; white-space:nowrap}}
  h1 {{font-size:1.7rem !important}} .stButton button {{min-height:44px}} .bigq {{font-size:24px}}
  .wa span {{display:none}} .wa {{padding:13px}}
}}
.stApp button {{border-radius:999px !important; font-weight:700 !important}}
.stApp button[kind="primary"], .stApp button[data-testid="stBaseButton-primary"], .stApp button[data-testid="stBaseButtonGroup-primary"] {{background:{M}; border-color:{M}}}
.st-key-topnav [data-testid="stButtonGroup"] {{justify-content:center}}
.st-key-topnav button {{background:transparent !important; border:0 !important; box-shadow:none !important; border-radius:0 !important; padding:6px 10px !important}}
.st-key-topnav button p {{color:#2a0d17 !important; font-weight:600 !important}}
.st-key-topnav button[aria-checked="true"], .st-key-topnav button[kind*="Active"] {{border-bottom:3px solid {M} !important}}
.st-key-topnav button[aria-checked="true"] p, .st-key-topnav button[kind*="Active"] p {{color:{M} !important}}
.st-key-hero {{border-radius:28px; padding:64px 48px; background:radial-gradient(circle at 15% 85%, #8d1b3d 0, transparent 45%), radial-gradient(circle at 90% 10%, #4a0b20 0, transparent 50%), #2a0612; min-height:520px; justify-content:center}}
.st-key-hero h1 {{color:#fff !important; font-size:clamp(34px,4.4vw,56px) !important; line-height:1.2 !important; margin:6px 0 18px !important}}
.st-key-hero p, .st-key-hero li {{color:#f6eaee !important}}
.st-key-hero .eyebrow {{color:#f2a7bf !important; font-weight:800 !important; letter-spacing:.5px; font-size:17px; margin:0 !important}}
.hpts {{list-style:none; padding:0; margin:0 0 18px}}
.hpts li {{display:flex; gap:10px; align-items:flex-start; font-size:18px; margin:10px 0}}
.hpts li:before {{content:"✓"; color:#7ee0a7; font-weight:800}}
.hprice {{font-size:19px; margin:6px 0 14px !important}} .hprice b {{font-size:26px; color:#fff}}
.hnote {{font-size:15px; opacity:.8; margin-top:6px !important}}
.st-key-hero button[kind="primary"], .st-key-hero button[data-testid="stBaseButton-primary"] {{background:#fff !important; border-color:#fff !important; min-height:56px; border-radius:14px !important}}
.st-key-hero button[kind="primary"] p, .st-key-hero button[data-testid="stBaseButton-primary"] p {{color:{M} !important; font-size:19px !important}}
.st-key-hero button[kind="secondary"], .st-key-hero button[data-testid="stBaseButton-secondary"] {{background:transparent !important; border:2px solid #ffffff66 !important; min-height:56px; border-radius:14px !important}}
.st-key-hero button[kind="secondary"] p, .st-key-hero button[data-testid="stBaseButton-secondary"] p {{color:#fff !important; font-size:17px !important}}
.hcard {{position:relative; border-radius:24px; min-height:420px; background:linear-gradient(160deg,#fbf3f5,#f1dde4); background-size:cover; background-position:center; box-shadow:0 20px 50px #0004; overflow:hidden; display:flex; align-items:center; justify-content:center}}
.hcard .flags {{position:absolute; top:22px; inset-inline-end:22px; display:flex; gap:10px}}
.hcard .flags svg {{height:30px; width:auto; border-radius:4px; box-shadow:0 2px 8px #0005}}
.hcard .big {{position:absolute; top:70px; inset-inline-start:30px; font:800 92px/1 {FONT}; color:#ffffff22; direction:ltr}}
.mock {{position:relative; border:1px solid #ecdde3; width:80%; background:#fff; border-radius:20px; padding:18px 20px; box-shadow:0 10px 30px #6b0f2a1f; direction:ltr; text-align:left}}
.mock small {{color:#8a7580; font-weight:700; display:block; margin-bottom:6px; direction:{"rtl" if rtl else "ltr"}; text-align:{"right" if rtl else "left"}}}
.mock .q {{font:800 22px {FONT}; color:#2a0d17; margin-bottom:12px}}
.mock .opts {{display:grid; grid-template-columns:1fr 1fr; gap:8px}}
.mock .opts span {{border:1.5px solid #ecdde3; border-radius:999px; padding:6px 10px; text-align:center; font-weight:700; color:#2a0d17}}
.mock .opts span.ok {{background:#e7f7ee; border-color:#36a26a; color:#1d6b43}}
.xp {{position:absolute; top:-14px; inset-inline-end:16px; background:{M}; color:#fff; border-radius:999px; padding:4px 12px; font-weight:800; font-size:14px}}
@media (max-width:700px) {{.st-key-hero {{padding:36px 20px}} .hcard {{min-height:340px}}}}
.feat {{display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; background:{M}; color:#fff; border-radius:18px; padding:20px 26px; margin-top:14px}}
.feat div {{display:flex; align-items:center; justify-content:center; gap:12px; font:700 17px {FONT}}}
.feat svg {{width:30px; height:30px; flex:none}}
.goals {{background:#faf6f3; border-radius:26px; padding:44px 24px 10px; margin-top:34px; text-align:center}}
.goals h2 {{text-align:center !important; font-size:clamp(28px,4vw,44px) !important}}
.goals p {{text-align:center !important; color:#6b5560; font-size:17px}}
.bigq.long {{font-size:23px; font-weight:700; line-height:1.5}}
.flagbox {{display:flex; justify-content:center; align-items:center; padding:10px}}
.flagbox svg {{width:100%; max-width:380px; height:auto; border-radius:10px; box-shadow:0 4px 18px #0002}}
@media (max-width:700px) {{.flagbox svg {{max-width:180px}}}}
.miniflag svg {{height:34px; width:auto; border-radius:4px; box-shadow:0 1px 5px #0003; margin-bottom:6px}}
.trackchip {{display:inline-flex; align-items:center; gap:10px; background:#fbf5f7; border:1.5px solid #ecdde3; border-radius:999px; padding:6px 16px; font-weight:700}}
.trackchip svg {{height:20px; width:auto; border-radius:3px}}
.lb {{display:flex; align-items:center; gap:12px; padding:8px 14px; border-radius:12px; margin-bottom:6px; background:#fbf5f7}}
.lb.me {{background:{M}; color:#fff}} .lb .r {{width:30px; font-weight:800; text-align:center}} .lb .x {{margin-inline-start:auto; font-weight:700}}
.rv {{background:#fbf5f7; border-radius:18px; padding:18px 20px; height:100%}}
.rv .s {{color:#e0a100; letter-spacing:2px}} .rv p {{margin:8px 0; font-size:16px}} .rv b {{color:{M}}}
.wa {{position:fixed; bottom:22px; inset-inline-start:22px; z-index:1000; background:#25D366; color:#fff !important; border-radius:999px;
     padding:12px 18px; font-weight:800; text-decoration:none !important; box-shadow:0 8px 24px #0004; display:flex; gap:8px; align-items:center}}
.wa svg {{width:22px; height:22px}}
.price {{display:inline-block; background:{M}; color:#fff; border-radius:999px; padding:1px 10px; font-size:14px; font-weight:700}}
@media (max-width:700px) {{.feat {{grid-template-columns:1fr}} .feat div {{justify-content:flex-start}}}}
</style>
""", unsafe_allow_html=True)


# ---------------- progress ----------------
def rank_of(xp):
    return max(i for i, v in enumerate(RANK_XP) if xp >= v)


def badges():
    return [int(b) for b in ss.prog["badges"].split(",") if b != ""]


def add_badge(i):
    b = badges()
    if i not in b:
        b.append(i)
        ss.prog["badges"] = ",".join(map(str, sorted(b)))


def earn_badges():
    today = db.today().isoformat()
    if today not in ss.prog["days"]:
        ss.prog["days"].append(today)
    if db.streak(ss.prog["days"]) >= 3:
        add_badge(4)
    if ss.prog["xp"] >= 500:
        add_badge(3)


def record(entry, cap=None, pid=None):
    """Saves one answer with its points and says what was earned. False if it was already answered on another screen."""
    before = rank_of(ss.prog["xp"])
    earn_badges()
    done = db.save_answer(ss.user["id"], ss.prog, entry, cap, pid)
    if not done:
        ss.prog = db.load_progress(ss.user["id"])
        return False
    xp, merged = done
    ss.prog.update(merged)
    after = rank_of(ss.prog["xp"])
    if after > before:
        ss.flash.append(("🎉", F("levelup", r=T("ranks")[after])))
    elif xp:
        ss.flash.append(("⭐", F("xp_gain", x=num(xp))))
    return True


# ---------------- flags ----------------
def flag_svg(c):
    if c == "qa":  # Qatar: maroon field, white band with nine serrations (ratio 11:28)
        pts = ["0,0", "8,0"]
        for i in range(9):
            pts += [f"10,{(i + .5) * 11 / 9:.3f}", f"8,{(i + 1) * 11 / 9:.3f}"]
        pts.append("0,11")
        return (f'<svg viewBox="0 0 28 11" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Qatar">'
                f'<rect width="28" height="11" fill="#8A1538"/><polygon points="{" ".join(pts)}" fill="#fff"/></svg>')
    if c == "ps":  # Palestine: black, white, green stripes with a red triangle (ratio 1:2)
        return ('<svg viewBox="0 0 6 3" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Palestine">'
                '<rect width="6" height="1" fill="#000"/><rect y="1" width="6" height="1" fill="#fff"/>'
                '<rect y="2" width="6" height="1" fill="#007A3D"/><polygon points="0,0 2,1.5 0,3" fill="#CE1126"/></svg>')
    return (f'<svg viewBox="0 0 24 24" fill="none" stroke="{M}" stroke-width="1.6" xmlns="http://www.w3.org/2000/svg">'
            '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2c3 3.5 3 16.5 0 20M12 2c-3 3.5-3 16.5 0 20"/></svg>')


def track_label(u):
    if not u or not u.get("track"):
        return ""
    t = u["track"]
    return T("tracks3")[TRACKS.index(t)] + " · " + glabel(t, u["grade"] or 1)


# ---------------- navigation ----------------
ICONS = {"home": ":material/home:", "qa": ":material/flag:", "ps": ":material/flag:", "gen": ":material/forum:", "book": ":material/event:",
         "account": ":material/person:", "dash": ":material/dashboard:", "mine": ":material/menu_book:", "live": ":material/videocam:",
         "tdash": ":material/dashboard:"}


def is_staff(u):
    return bool(u and u["role"] in db.STAFF)


def confirm(label, key, on_yes, args=(), ask="cf_del", **look):
    """A button that asks before doing something that can't be undone."""
    with st.popover(label, **look):
        st.markdown(T(ask))
        st.button(T("cf_yes"), key=key + "_yes", type="primary", on_click=on_yes, args=args, width="stretch")


def pages_for(u):
    if not u:
        return ["home", "qa", "ps", "gen", "book", "account"]
    if is_staff(u):
        return ["tdash", "qa", "ps", "gen", "account"]
    return ["dash", "mine", "live", "book", "account"]


def navkey():
    return "nav_" + (ss.user["role"] if ss.user else "guest")


def go(page, **extra):
    ss[navkey()] = page
    ss["last_" + navkey()] = page
    for k, v in extra.items():
        ss[k] = v
    if "book_track" in extra:
        ss["bk_track_w"] = extra["book_track"]


def toggle_lang():
    ss.lang = "en" if ss.lang == "ar" else "ar"


COOKIE = "el_session"


def logout():
    if ss.get("token"):
        db.end_session(ss.token)
    ss.token, ss.cookie = None, ""      # "" = remove it from the browser
    for k in ("pay", "pay_note", "placement", "orders_at", "spoke"):   # nothing of this account stays for the next one
        ss.pop(k, None)
    ss.user = None
    ss.prog = dict(db.EMPTY, days=[])
    ss.game = None
    ss["nav_guest"] = "home"


def logout_all():
    db.end_all_sessions(ss.user["id"])
    logout()


def remember(u, stay=True):
    """Keeps this browser signed in after a refresh: 30 days, or until it closes (12 hours at most) on a shared device."""
    ss.token = db.new_session(u["id"], 24 * 30 if stay else 12)
    ss.cookie, ss.cookie_age = ss.token, 24 * 3600 * 30 if stay else None


def save_cookie():
    """Streamlit can read cookies but not set them, so a one-line script does it."""
    if ss.get("cookie") is None:
        return
    age = "; max-age=0" if not ss.cookie else f"; max-age={ss.cookie_age}" if ss.cookie_age else ""
    st.html(f"<script>document.cookie='{COOKIE}={ss.cookie}; path=/; SameSite=Lax{age}'+(location.protocol==='https:'?'; Secure':'')</script>",
            unsafe_allow_javascript=True)


def sign_in(u):
    ss.user = u
    ss.game = None
    ss[navkey()] = pages_for(u)[0]
    if u["role"] == "student" and not u.get("track"):
        ss[navkey()] = "account"


if not ss.user and "token" not in ss:  # first run in this tab: the browser may already be signed in
    ss.token = None
    known = db.session_user(st.context.cookies.get(COOKIE))
    if known:
        ss.user, ss.token = known, st.context.cookies.get(COOKIE)
        ss.prog = db.load_progress(known["id"])
if ss.user:  # role, suspension and grade always come from the database, not from the open session
    fresh = db.session_user(ss.token) if ss.get("token") else db.get_user(ss.user["id"])
    if not fresh or fresh["disabled"]:
        off = (db.get_user(ss.user["id"]) or {"disabled": True})["disabled"]
        logout()
        ss.flash.append(("⚠️", T("l_off" if off else "l_ended")))
    else:
        ss.user = fresh

save_cookie()
top = st.container(key="top").columns([3, 1, 1.6], vertical_alignment="center")
with top[0]:
    st.markdown(f'<div class="brand"><b>EN</b>{T("brand")}</div>', unsafe_allow_html=True)
with top[1]:
    st.button(T("lang_btn"), icon=":material/language:", on_click=toggle_lang, width="stretch")
with top[2]:
    if ss.user:
        c1, c2 = st.columns([1.3, 1], vertical_alignment="center")
        c1.markdown(f"<b class='hi'>{esc(F('hello', n=ss.user['name']))}</b>", unsafe_allow_html=True)
        c2.button(T("logout"), on_click=logout, width="stretch")
    else:
        st.button(T("acc_login"), icon=":material/login:", type="primary", on_click=go, args=("account",), width="stretch")

# ---------------- payments ----------------
def has_plan():
    return bool(ss.user and db.plan_until(ss.user["id"]))


def buy_plan():
    checkout("plan", {"days": 30}, PLAN_PRICE)


def plan_card():
    if not ss.user or ss.user["role"] != "student":
        return
    until = db.plan_until(ss.user["id"])
    with st.container(border=True):
        a, b = st.columns([2, 1], vertical_alignment="center")
        if until:
            a.markdown(f"**:material/workspace_premium: {T('plan_h')}**  \n{F('plan_on', d=num(until.strftime('%Y-%m-%d')))}")
            b.button(F("plan_renew", p=money(PLAN_PRICE)), on_click=buy_plan, disabled=not can_buy(), width="stretch", key="plan_renew")
        else:
            a.markdown(f"**:material/workspace_premium: {T('plan_h')}**  \n{T('plan_p_gen' if ss.user.get('track') == 'gen' else 'plan_p')}")
            b.button(F("plan_buy", p=money(PLAN_PRICE)), on_click=buy_plan, disabled=not can_buy(), type="primary", width="stretch", key="plan_buy")


def can_buy():
    return payments.mode() != "off"


def pay_caption():
    st.caption(T({"live": "pay_real", "sandbox": "pay_sandbox", "demo": "pay_demo", "off": "pay_off"}[payments.mode()]))


PAY_MSG = {"paid": ("✅", "pay_ok"), "pending": ("⏳", "pay_wait"), "canceled": ("⚠️", "pay_cancelled"), "failed": ("⚠️", "pay_failed"),
           "refunded": ("↩️", "pay_refunded"), "review": ("⏳", "pay_review"), "unknown": ("⏳", "pay_wait")}


def handle_return():
    """Back from SkipCash. The address only says which payment to look up; its state comes from the gateway, and it never logs anyone in."""
    qp = st.query_params
    pid = qp.get("id") or qp.get("paymentId")
    if not pid:
        return
    o = db.order_by_payment(pid) if payments.enabled() else None
    if o:
        icon, msg = PAY_MSG[payments.check(o)]
        ss.pay_note = (icon, T(msg) + ("" if ss.user else " " + T("pay_login")))
        ss.pop("pay", None)
    st.query_params.clear()


def check_my_orders(wait=60):
    """Delivers what was paid for when the student closed the page before coming back. Asks at most once a minute."""
    now = datetime.utcnow()
    if not ss.user or ss.user["role"] != "student" or not payments.enabled() or now - ss.get("orders_at", datetime.min) < timedelta(seconds=wait):
        return
    ss.orders_at = now
    for o in db.orders_to_check(payments.mode(), ss.user["id"], wait):
        if payments.check(o) == "paid":
            ss.pop("pay", None)
            ss.pay_note = ("✅", T("pay_ok"))


def checkout(kind, item, amount):
    """True if the item is open now."""
    result, url = payments.start(ss.user, kind, item, amount)
    if result == "pay":
        ss.pay = dict(url=url, amount=amount)
    elif result == "done":
        ss.flash.append(("✅", T("demo_ok" if payments.mode() == "demo" else "pay_ok")))
    else:
        ss.flash.append(("⚠️", T({"wait": "pay_wait", "error": "pay_err", "off": "pay_off"}[result])))
    return result == "done"


def recheck():
    ss.pop("orders_at", None)
    ss.pop("pay_note", None)
    check_my_orders(wait=5)
    if "pay_note" not in ss:
        ss.pay_note = ("⏳", T("pay_wait"))


def pay_box():
    pay = ss.get("pay")
    if not pay:
        return
    with st.container(border=True):
        st.info(T("pay_box"), icon=":material/lock:")
        a, c, b = st.columns([2, 1.4, 1])
        c.button(T("pay_check"), icon=":material/refresh:", on_click=recheck, width="stretch", key="pay_check")
        a.link_button(F("pay_now", p=money(pay["amount"])), pay["url"], type="primary", icon=":material/credit_card:", width="stretch")
        if b.button(T("pay_cancel"), width="stretch", key="pay_cancel"):
            ss.pop("pay", None)
            st.rerun()


handle_return()
check_my_orders()
PAGES = pages_for(ss.user)
NK = navkey()
if ss.get(NK) not in PAGES and ss.get(NK) is not None:
    ss[NK] = PAGES[0]
ss.setdefault(NK, PAGES[0])
if ss.user:
    with st.container(key="topnav"):
        page = st.segmented_control("nav", options=PAGES, key=NK, label_visibility="collapsed",
                                    format_func=lambda p: f"{ICONS[p]} {T('pages')[p]}")
else:  # visitors get the landing page only; the menu appears after logging in
    page = ss[NK]
    if page != "home":
        st.button(T("pages")["home"], icon=":material/arrow_forward:" if rtl else ":material/arrow_back:",
                  on_click=go, args=("home",), type="tertiary")
if page is None:
    page = ss.get("last_" + NK, PAGES[0])
else:
    ss["last_" + NK] = page

if ss.get("pay_note"):  # stays on screen: a toast disappears before a parent reads it
    st.info(ss.pay_note[1], icon=ss.pay_note[0])
    if st.button(T("close"), key="pay_note_x"):
        ss.pop("pay_note")
        st.rerun()
for icon, msg in ss.flash:
    st.toast(msg, icon=icon)
ss.flash = []

if db.is_local() and db.on_cloud():
    st.error(T("cloud_no_db"), icon=":material/warning:")
elif db.is_local():
    st.caption(T("local_db"))


# ---------------- games ----------------
def _mcq_items(rows):
    items = []
    for r in rows:
        opts = [r["a"]] + [w for w in r["w"] if w and w != r["a"]]
        random.shuffle(opts)
        items.append(dict(r, opts=opts))
    return items


def start_game(g, c, grade, term):
    if g["gtype"] == "mcq":
        rows = random.sample(g["questions"], len(g["questions"]))
        ss.game = dict(type="quiz", kind="vocab", prompt="choose", items=_mcq_items(rows))
    else:
        ss.game = dict(type="order", kind="sent", items=random.sample(g["questions"], len(g["questions"])))
    ss.game.update(c=c, g=grade, term=term, title=game_title(g), gid=g["id"], i=0, score=0, fb=None, done=False, missed=[])
    if ss.game["type"] == "order":
        _order_setup()


TEST_SIZES = [10, 10, 20, 30]     # what each test promises: quick vocabulary, quick grammar, mid-term, end of term


def test_questions(c, g, term, i):
    """Exactly the promised number of different questions, easy to hard, in fair shares of each skill. [] if the bank is too small."""
    n = TEST_SIZES[i]
    if i == 0:
        bank = questions.get(c, g, term)["words"]
        rows = [{"q": en, "a": ar, "w": random.sample([x[1] for x in bank if x[1] != ar], 3), "skill": "vocabulary", "mean": True}
                for en, ar in random.sample(bank, min(n, len(bank)))]
        return rows if len(rows) == n else []
    pool = db.test_pool(c, g, term)
    if i == 1:
        pool = [q for q in pool if q.get("skill") == "grammar"]
    if len(pool) < n:
        return []
    groups = {}
    for q in random.sample(pool, len(pool)):
        groups.setdefault(q.get("skill") or "other", []).append(q)
    rows = []
    while len(rows) < n:       # one from the group that is furthest behind its share
        k = max((k for k in groups if groups[k]), key=lambda k: len(groups[k]) / sum(q.get("skill", "other") == k for q in pool))
        rows.append(groups[k].pop())
    return sorted(rows, key=lambda q: q.get("level", 2))


def start_test(c, g, term, title, pid, kind_i=0):
    """Opens a bought test, or continues it where it stopped."""
    t = db.start_attempt(ss.user["id"], pid, _mcq_items(test_questions(c, g, term, kind_i)))
    if not t:
        ss.flash.append(("⚠️", T("t_soon")))
        return
    ss.game = dict(type="quiz", kind="test", items=t["items"], c=c, g=g, term=term, title=title, gid=None, pid=pid,
                   i=t["done"], score=t["score"], fb=None, done=t["done"] >= len(t["items"]), missed=[])


def sentence(it):
    """An order question is the sentence, or {s: sentence, alt: [other correct orders]}."""
    return (it["s"], it["alt"]) if isinstance(it, dict) else (it, [])


def _order_setup():
    gm = ss.game
    words = sentence(gm["items"][gm["i"]])[0].split()
    pool = list(enumerate(words))
    random.shuffle(pool)
    gm["pool"], gm["ans"] = pool, []


def _save(ok, xp, q, given, skill, rule=None):
    """One answer: score, badges, points and the log, saved in one step. False if this test moved on elsewhere."""
    gm = ss.game
    n, last, test = len(gm["items"]), gm["i"] + 1 >= len(gm["items"]), gm["kind"] == "test"
    score = gm["score"] + ok
    ss.prog[gm["kind"] + "_t"] += 1
    ss.prog[gm["kind"] + "_c"] += ok
    if last:
        ss.prog["tests" if test else "games"] += 1
        add_badge(1 if test else 0)
        if score == n:
            add_badge(2)
    entry = dict(i=gm["i"], kind="test" if test else "game", skill=skill, rule=rule, game_id=gm["gid"], curriculum=gm["c"], grade=gm["g"],
                 term=gm["term"], q=q, given=given, ok=ok, xp=(xp if ok else 0) + (40 if test else 20) * last)
    each = 10 if gm["type"] == "quiz" else 15
    if not record(entry, cap=700 if test else each * n + 20, pid=gm.get("pid")):
        ss.flash.append(("ℹ️", T("t_moved")))
        ss.game = None
        return False
    gm["score"], gm["i"], gm["done"] = score, gm["i"] + 1, last
    return True


def answer(opt):
    gm = ss.game
    it = gm["items"][gm["i"]]
    ok = opt == it["a"]
    if _save(ok, 10, it["q"], opt, it.get("skill"), it.get("rule")):
        gm["fb"] = (ok, T("right") if ok else F("wrong", a=it["a"]), "" if ok else why(it))
        if not ok:
            gm["missed"].append(dict(it, given=opt))


def why(it):
    """The full sentence, then the reason."""
    full = f"“{it['q'].replace('___', it['a'])}”" if "___" in it["q"] else ""
    return "  \n".join(x for x in (full, questions.explain(it, LANG)) if x)


def norm(s):
    return " ".join(s.replace(",", " ").replace(".", " ").replace("?", " ").replace("!", " ").split()).lower()


def pick(k):
    gm = ss.game
    gm["ans"].append(gm["pool"].pop(k))
    if not gm["pool"]:
        target, others = sentence(gm["items"][gm["i"]])
        said = " ".join(w for _, w in gm["ans"])
        ok = norm(said) in {norm(x) for x in (target, *others)}
        if _save(ok, 15, target, said, "order"):
            gm["fb"] = (ok, T("right") if ok else F("order_close", s=target), "")
            if not ok:
                gm["missed"].append(dict(q=target, a=target, given=said))
            if not gm["done"]:
                _order_setup()


def unpick():
    gm = ss.game
    if gm["ans"]:
        gm["pool"].append(gm["ans"].pop())


def close_game():
    ss.game = None


def restart_game():
    gm = ss.game
    g = next((x for x in db.list_games(gm["c"], gm["g"], gm["term"]) if x["id"] == gm["gid"]), None)
    if g:
        start_game(g, gm["c"], gm["g"], gm["term"])
    else:
        ss.game = None


def render_game():
    gm = ss.game
    with st.container(border=True):
        st.subheader(gm["title"])
        n = len(gm["items"])
        if gm["done"]:
            p = gm["score"] / n if n else 0
            st.markdown(f"<div class='bigq' style='color:{M};font-size:52px'>{num(gm['score'])} / {num(n)}</div>", unsafe_allow_html=True)
            st.markdown(f"<p class='motiv'>{T('praise')[0 if p == 1 else 1 if p >= .7 else 2 if p >= .4 else 3]}</p>", unsafe_allow_html=True)
            a, b = st.columns(2)
            if gm["kind"] != "test":
                a.button(T("again"), icon=":material/replay:", type="primary", on_click=restart_game, width="stretch")
            b.button(T("close"), on_click=close_game, width="stretch")
            show_review(db.test_review(ss.user["id"], gm["pid"]) if gm["kind"] == "test" else gm["missed"])
            return
        if gm["fb"]:
            (st.success if gm["fb"][0] else st.error)(gm["fb"][1] + ("  \n" + esc(gm["fb"][2]) if gm["fb"][2] else ""))
        st.progress(gm["i"] / n, text=(F("q_of", a=num(gm["i"] + 1), b=num(n)) if gm["type"] == "quiz" else F("s_of", a=num(gm["i"] + 1), b=num(n))) + "  ·  " + F("score", s=num(gm["score"])))
        if gm["type"] == "quiz":
            it = gm["items"][gm["i"]]
            cls = "bigq long" if len(it["q"]) > 18 else "bigq"
            st.markdown(f"<p style='text-align:center;color:#6b5560;margin:0'>{T('whatmean' if it.get('mean') else 'choose')}</p><div class='{cls}'>{esc(it['q'])}</div>", unsafe_allow_html=True)
            speak_buttons([it["q"]], height=52)
            cols = st.columns(2)
            for k, o in enumerate(it["opts"]):
                cols[k % 2].button(o, key=f"opt{gm['i']}_{k}", on_click=answer, args=(o,), width="stretch")
        else:
            st.markdown(f"<div class='ansrow'>{esc(' '.join(w for _, w in gm['ans'])) or '&nbsp;'}</div>", unsafe_allow_html=True)
            st.caption(T("order_hint"))
            cols = st.columns(max(1, min(4, len(gm["pool"]))))
            for k, (_, w) in enumerate(gm["pool"]):
                cols[k % len(cols)].button(w, key=f"w{gm['i']}_{k}_{len(gm['pool'])}", on_click=pick, args=(k,), width="stretch")
            st.button(T("undo"), icon=":material/undo:", on_click=unpick, disabled=not gm["ans"])
        st.button(T("stop"), on_click=close_game, key="stopgame")


def show_review(rows):
    """After the last question: each mistake with the right answer and the reason."""
    wrong = [r for r in rows if r["given"] != r["a"]]
    if not wrong:
        return
    with st.expander(F("rev_h", n=num(len(wrong))), icon=":material/school:", expanded=True):
        for r in wrong:
            st.markdown(f"**{esc(r['q'])}**  \n{F('rev_you', a=esc(r['given']))} · {F('wrong', a=esc(r['a']))}")
            note = questions.explain(r, LANG)
            if note:
                st.caption(esc(note))


def speak_buttons(items, height=None):
    """Clickable chips that read English aloud with the browser's own voice (no server, works offline)."""
    chips = "".join(f'<button data-t="{esc(t)}" onclick="say(this.dataset.t)">🔊 {esc(t)}</button>' for t in items)
    h = height or 40 + 46 * ((len(items) + 6) // 7)
    st.iframe(f"""<style>body{{margin:0;font-family:'Noto Sans',system-ui,sans-serif}}
div{{display:flex;flex-wrap:wrap;gap:8px;direction:ltr}}
button{{border:1.5px solid #ecdde3;background:#fff;border-radius:999px;padding:7px 14px;font:700 15px 'Noto Sans',system-ui,sans-serif;color:#2a0d17;cursor:pointer}}
button:hover{{background:#fbf5f7;border-color:{M}}}</style><div>{chips}</div>
<script>function say(t){{const u=new SpeechSynthesisUtterance(t.replace(/_+/g,'blank'));u.lang='en-US';u.rate=.85;
const v=speechSynthesis.getVoices().find(v=>v.lang.startsWith('en'));if(v)u.voice=v;speechSynthesis.cancel();speechSynthesis.speak(u);}}</script>""",
                      height=h)


def render_speaking(c, grade, term, key):
    bank = questions.get(c, grade, term)
    st.subheader(f":material/record_voice_over: {T('sp_h')}")
    st.caption(T("sp_p"))
    speak_buttons([en for en, _ in bank["words"]])
    speak_buttons([sentence(x)[0] for x in bank["order"][:3]], height=110)
    st.markdown(f"**{T('sp_rec')}**")
    rec = st.audio_input(T("sp_rec"), key=f"rec_{key}", label_visibility="collapsed")
    if rec is not None:
        st.audio(rec)
        done = ss.setdefault("spoke", set())
        if ss.user and rec.file_id not in done:
            done.add(rec.file_id)
            record(dict(kind="speak", skill="speaking", curriculum=c, grade=grade, term=term, ok=None, xp=5), cap=25)
    st.caption(T("sp_note"))


def buy_game(g, c, grade, term):
    if g["id"] in db.unlocked_games(ss.user["id"]):   # bought in another tab
        return
    if checkout("game", {"gid": g["id"], "title": g["title"]}, g["price"] or 0) and g["gtype"] != "link":
        start_game(g, c, grade, term)


def render_games(c, grade, term):
    owned = db.unlocked_games(ss.user["id"]) if ss.user else set()
    games = db.list_games(c, grade, term, owned=owned)
    st.caption(F("g_note", p=money(GAME_PRICE)))
    st.caption(T("bank_note"))
    plan_card()
    if not ss.user:
        st.warning(T("g_login"), icon=":material/lock:")
    if not games:
        st.info(T("g_none"), icon=":material/sports_esports:")
        return
    free = is_staff(ss.user) or has_plan()
    groups = {}
    for g in games:
        groups.setdefault((g.get("unit") or "").strip(), []).append(g)
    for unit, gs in sorted(groups.items(), key=lambda kv: (kv[0] == "", kv[0])):
        if len(groups) > 1 or unit:
            st.markdown(f"##### :material/bookmark: {esc(unit) or T('g_general')}")
        game_cards(gs, c, grade, term, owned, free)
    pay_caption()


def game_title(g):
    return T("g_types")[g["gtype"]] if g["title"] == D["ar"]["g_types"].get(g["gtype"]) else g["title"]


def game_cards(games, c, grade, term, owned, free):
    cols = st.columns(2)
    for i, g in enumerate(games):
        with cols[i % 2].container(border=True):
            st.markdown(f"#### :material/sports_esports: {esc(game_title(g))}")
            parts = [] if g["title"] == D["ar"]["g_types"][g["gtype"]] else [T("g_types")[g["gtype"]]]
            if g["gtype"] != "link":
                parts.append(F("g_q", n=num(len(g["questions"]))))
            sub = " · ".join(parts)
            have = free or g["id"] in owned or not g["price"]
            badge = f"<span class='price'>{T('g_owned') if have and not free else money(g['price'] or 0)}</span>"
            st.markdown(f"{sub} &nbsp; {badge}", unsafe_allow_html=True)
            k = f"gm{g['id']}"
            if not ss.user:
                st.button(T("g_play"), key=k, disabled=True, width="stretch")
            elif have and g["gtype"] == "link":
                st.link_button(T("g_open"), g["url"] or "#", icon=":material/open_in_new:", type="primary", width="stretch")
            elif have:
                st.button(T("g_play"), key=k, type="primary", on_click=start_game, args=(g, c, grade, term), width="stretch")
            else:
                st.button(F("g_buy", p=money(g["price"])), key=k, type="primary", disabled=not can_buy(), on_click=buy_game, args=(g, c, grade, term),
                          icon=":material/shopping_cart:", width="stretch")


def file_bytes(mid):
    """Runs only when someone presses the download button."""
    return db.material_data(mid) or b""


# ---------------- pages ----------------
FEAT_SVG = [
    '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"><path d="M5 20V10M12 20V4M19 20v-7"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M17 4l2 2-2 2M21 6h-4"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s7-6.5 7-12a7 7 0 0 0-14 0c0 5.5 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/></svg>',
]


def page_home():
    q = ss.quote
    p = img("hero")
    photo = f"background-image:linear-gradient(#0000,#0006),url('{img_b64(p)}');" if p else ""
    with st.container(key="hero"):
        a, b = st.columns([1.1, 1], gap="large", vertical_alignment="center")
        with a:
            st.markdown(f"<p class='eyebrow'>{T('hero_eyebrow')}</p><h1>{T('hero_h2')}</h1>"
                        f"<ul class='hpts'>{''.join(f'<li>{x}</li>' for x in T('hero_pts'))}</ul>"
                        f"<p class='hprice'>{T('hero_price')}</p>", unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            c1.button(T("start_free"), type="primary", on_click=go, args=("account",), width="stretch", key="hero_go")
            c2.button(T("pages")["book"], on_click=go, args=("book",), width="stretch", key="hero_book")
            st.markdown(f"<p class='hnote'>🛡️ {T('hero_note')}</p>", unsafe_allow_html=True)
        with b:
            opts = "".join(f"<span class='{'ok' if o == 'goes' else ''}'>{o}</span>" for o in ["go", "goes", "going", "gone"])
            st.markdown(f"<div class='hcard' style=\"{photo}\">"
                        + f"<div class='mock'><span class='xp'>{T('mock_xp')}</span><small>{T('mock_t')}</small>"
                        f"<div class='q'>{T('mock_q')}</div><div class='opts'>{opts}</div></div></div>", unsafe_allow_html=True)
    st.markdown("<div class='feat'>" + "".join(f"<div>{FEAT_SVG[i]}<span>{x}</span></div>" for i, x in enumerate(T("feat"))) + "</div>",
                unsafe_allow_html=True)
    st.markdown(f"<div class='goals'><h2>{T('goals_h')}</h2><p>{T('goals_p')}</p><div class='quote' style='max-width:720px;margin:18px auto;text-align:center;border-inline-start:0;border-top:4px solid {M}'>{D[ss.lang]['quotes'][q]}</div></div>",
                unsafe_allow_html=True)
    cols = st.columns(3)
    for i, (h, ptxt) in enumerate(T("paths")):
        with cols[i].container(border=True):
            st.markdown(f"<div class='miniflag'>{flag_svg(TRACKS[i])}</div>", unsafe_allow_html=True)
            st.markdown(f"### {h}")
            st.write(ptxt)
            st.button(T("start"), key=f"path{i}", on_click=go, args=("account",), kwargs=dict(reg_track=TRACKS[i]), type="primary", width="stretch")
    revs = db.list_reviews(approved=True, limit=3)
    if revs:
        st.markdown(f"<h2 style='text-align:center'>{T('rv_h')}</h2>", unsafe_allow_html=True)
        cols = st.columns(len(revs))
        for col, r in zip(cols, revs):
            col.markdown(f"<div class='rv'><span class='s'>{'★' * (r['stars'] or 5)}</span><p>«{esc(r['text'])}»</p><b>{esc(r['name'])}</b></div>",
                         unsafe_allow_html=True)
    st.markdown("<div class='chips' style='justify-content:center;margin-top:18px'>" + "".join(f"<span>{x}</span>" for x in T("free")) + "</div>",
                unsafe_allow_html=True)


def term_picker(c, cs):
    t = st.segmented_control(T("term"), options=[1, 2], default=cs["term"], key=f"{c}_term", format_func=lambda x: T("terms")[x - 1])
    if t is not None:
        cs["term"] = t
    return cs["term"]


def page_curriculum(c, locked=False):
    cs = ss.cur[c]
    a, b = st.columns([1.4, 1], gap="large", vertical_alignment="center")
    with a:
        st.title(T(f"{c}_h"))
        st.write(T(f"{c}_p"))
    with b:
        p = img("qatar" if c == "qa" else "jerusalem")
        if p:
            st.image(p, width="stretch")
        else:
            st.markdown(f"<div class='flagbox'>{flag_svg(c)}</div>", unsafe_allow_html=True)

    if locked:
        g = ss.user["grade"] or 1
        st.markdown(f"<span class='trackchip'>{flag_svg(c)}{esc(glabel(c, g))}</span>", unsafe_allow_html=True)
        st.write("")
    else:
        stage = st.segmented_control(T("stage"), options=[0, 1, 2], default=cs["stage"], key=f"{c}_stage",
                                     format_func=lambda i: T(f"{c}_s")[i])
        if stage is not None and stage != cs["stage"]:
            cs["stage"], cs["g"] = stage, STAGES[c][stage][0]
        grades = STAGES[c][cs["stage"]]
        if cs["g"] not in grades:
            cs["g"] = grades[0]
        g = st.segmented_control(T("grade_pick"), options=grades, default=cs["g"], key=f"{c}_g_{cs['stage']}",
                                 format_func=lambda x: glabel(c, x))
        if g is not None:
            cs["g"] = g
        g = cs["g"]
    term = term_picker(c, cs)

    with st.container(border=True):
        h1, h2 = st.columns([2, 1.2], vertical_alignment="center")
        h1.subheader(f"{glabel(c, g)} · {T('terms')[term - 1]}")
        if not is_staff(ss.user):
            h2.button(T("book_grade"), icon=":material/event:", type="primary", width="stretch", key=f"bk_{c}",
                      on_click=go, args=("book",), kwargs=dict(book_track=0 if c == "qa" else 1, book_grade=g))
        kicons = [":material/menu_book:", ":material/edit_note:", ":material/replay:", ":material/sports_esports:", ":material/quiz:", ":material/record_voice_over:"]
        k = st.segmented_control("kind", options=list(range(6)), default=cs["kind"], key=f"{c}_kind",
                                 format_func=lambda i: f"{kicons[i]} {T('kinds')[i]}", label_visibility="collapsed")
        if k is not None:
            cs["kind"] = k
        kind = KINDS[cs["kind"]]

        gm = ss.game
        if gm and gm["c"] == c and gm["g"] == g and gm["term"] == term and (kind == "games") == (gm["kind"] != "test"):
            render_game()
        elif kind in ("notes", "books", "review"):
            files = db.list_materials(c, g, kind, term)
            if not files:
                st.info(T("no_files"), icon=":material/folder_open:")
            for f in files:
                with st.container(border=True):
                    x, y = st.columns([3, 1], vertical_alignment="center")
                    x.markdown(f"**{esc(f['title'])}**  \n{esc(f['description'] or '')}")
                    if ss.user:
                        y.download_button(T("download"), data=partial(file_bytes, f["id"]), file_name=f["filename"],
                                          mime=f["mime"], key=f"dl{f['id']}", icon=":material/download:", width="stretch")
                    else:
                        y.caption(T("files_login"))
        elif kind == "games":
            render_games(c, g, term)
        elif kind == "speak":
            render_speaking(c, g, term, f"{c}{g}{term}")
        else:
            st.caption(T("tests_note") + " " + T("tests_bank") + " " + T("bank_note"))
            if not ss.user:
                st.warning(T("test_login"), icon=":material/lock:")
            owned_tests = db.open_tests(ss.user["id"], c, g) if ss.user else {}
            plan_on = has_plan()
            plan_card()
            pool = db.test_pool(c, g, term)
            ready = [True, sum(q.get("skill") == "grammar" for q in pool) >= TEST_SIZES[1],
                     len(pool) >= TEST_SIZES[2], len(pool) >= TEST_SIZES[3]]
            cols = st.columns(2)
            for i, (title, desc) in enumerate(T("tests")):
                with cols[i % 2].container(border=True):
                    st.markdown(f"#### :material/quiz: {title}")
                    st.write(f"{desc} (**{money(TEST_PRICE)}**)")
                    name = f"{D['ar']['tests'][i][0]} · {D['ar']['terms'][term - 1]}"
                    shown = f"{title} · {T('terms')[term - 1]}"
                    if name not in owned_tests and not ready[i]:
                        st.caption(T("t_soon"))       # never sold with fewer questions than promised
                    elif name in owned_tests:
                        if st.button(T("start_test"), key=f"t{c}{i}", type="primary", icon=":material/play_arrow:", width="stretch"):
                            start_test(c, g, term, shown, owned_tests[name], i)
                            st.rerun()
                    elif plan_on and st.button(T("start_test"), key=f"t{c}{i}", type="primary", icon=":material/play_arrow:", width="stretch"):
                        pid = db.add_purchase(ss.user["id"], c, g, name, 0)
                        start_test(c, g, term, shown, pid, i)
                        st.rerun()
                    elif not plan_on and st.button(T("buy"), key=f"t{c}{i}", disabled=not ss.user or is_staff(ss.user) or not can_buy(), width="stretch"):
                        if checkout("test", {"c": c, "g": g, "name": name}, TEST_PRICE):
                            start_test(c, g, term, shown, db.open_tests(ss.user["id"], c, g)[name], i)
                        st.rerun()
            pay_caption()
    st.markdown(f"<p class='motiv'>{T(c + '_m')}</p>", unsafe_allow_html=True)


def page_general(locked=False):
    a, b = st.columns([1.4, 1], gap="large", vertical_alignment="center")
    with a:
        st.title(T("gen_h"))
        st.write(T("gen_p"))
    with b:
        p = img("online")
        if p:
            st.image(p, width="stretch")
    if locked and "gen_lvl_w" not in ss:
        ss.gen_lvl = (ss.user["grade"] or 2) - 1
    l, r = st.columns(2, gap="large")
    with l.container(border=True):
        st.subheader(T("gen_q1"))
        lv = st.segmented_control("lvl", options=list(range(5)), default=ss.gen_lvl, label_visibility="collapsed",
                                  format_func=lambda i: f"{LEVELS[i]} · {T('lvls')[i]}", key="gen_lvl_w")
        if lv is not None:
            ss.gen_lvl = lv
        st.subheader(T("gen_q2"))
        sk = st.pills("skills", options=list(range(6)), default=[0], selection_mode="multi", label_visibility="collapsed",
                      format_func=lambda i: T("skills")[i], key="gen_sk_w") or [0]
    with r.container(border=True):
        st.subheader(T("gen_plan"))
        st.markdown(f"**{LEVELS[ss.gen_lvl]} · {T('lvls')[ss.gen_lvl]}**")
        st.write(T("plans")[ss.gen_lvl])
        for i in sk:
            st.markdown(f":material/check_circle: {T('tips')[i]}")
        st.caption(T("plan_note"))
        if not is_staff(ss.user):
            st.button(T("gen_book"), icon=":material/event:", type="primary", width="stretch",
                      on_click=go, args=("book",), kwargs=dict(book_track=2, book_grade=LEVELS[ss.gen_lvl]))
    if locked or is_staff(ss.user):
        lvl = ss.gen_lvl + 1
        with st.container(border=True):
            st.subheader(f":material/sports_esports: {T('kinds')[3]} · {LEVELS[lvl - 1]}")
            gm = ss.game
            if gm and gm["c"] == "gen" and gm["g"] == lvl:
                render_game()
            else:
                render_games("gen", lvl, 1)
        with st.container(border=True):
            render_speaking("gen", lvl, 1, f"gen{lvl}")
    st.markdown(f"<p class='motiv'>{T('gen_m')}</p>", unsafe_allow_html=True)


def reset_prog():
    ss.prog = dict(db.EMPTY, days=[])
    if ss.user:
        db.reset_progress(ss.user["id"])


def render_progress():
    P = ss.prog
    r = rank_of(P["xp"])
    R = T("ranks")
    l, rr = st.columns([1, 1.5], gap="large")
    with l.container(border=True):
        st.subheader(f":material/emoji_events: {T('pr_ladder')}")
        rungs = ""
        for i in reversed(range(len(R))):
            cls = "done" if i < r else "cur" if i == r else "lock"
            rungs += f"<div class='rung {cls}'><span class='n'>{num(i + 1)}</span><div><b>{R[i]}</b><small>{F('rank_xp', x=num(RANK_XP[i]))}</small></div></div>"
        st.markdown(rungs, unsafe_allow_html=True)
    with rr.container(border=True):
        st.caption(F("pr_lv", n=num(r + 1)))
        st.markdown(f"## {R[r]}")
        nx = RANK_XP[r + 1] if r + 1 < len(RANK_XP) else None
        pct = (P["xp"] - RANK_XP[r]) / (nx - RANK_XP[r]) if nx else 1.0
        st.progress(min(1.0, pct), text=F("pr_next", x=num(nx - P["xp"]), r=R[r + 1]) if nx else T("pr_max"))
        cols = st.columns(4)
        vals = [P["xp"], P["games"], P["tests"], db.streak(P["days"])]
        for i, v in enumerate(vals):
            cols[i].metric(T("st")[i], num(v))
        st.markdown(f"#### {T('pr_sk')}")
        for i, k in enumerate(["vocab", "sent", "test"]):
            t_ = P[k + "_t"]
            acc = round(P[k + "_c"] / t_ * 100) if t_ else 0
            st.progress(acc / 100, text=f"{T('sk')[i]}: {num(acc)}%")
        st.markdown(f"#### {T('pr_bdg')}")
        have = badges()
        st.markdown("".join(f"<span class='badge {'on' if i in have else ''}'>{b}</span>" for i, b in enumerate(T("bdg"))), unsafe_allow_html=True)
        rep = db.student_report(ss.user["id"])
        if rep["hard"]:
            with st.expander(T("fw_mine"), icon=":material/school:"):
                hard_rules(rep["hard"])
        if rep["tests"]:
            with st.expander(T("fw_tests"), icon=":material/quiz:"):
                past_tests(rep["tests"])
        tip = T("pr_tip")[0 if P["xp"] == 0 else 1 if r < 1 else 2 if r < 3 else 3]
        st.markdown(f"<p style='font:700 19px {FONT};color:{M};margin-top:14px'>{tip}</p>", unsafe_allow_html=True)
        confirm(T("pr_reset"), "pr_reset", reset_prog, ask="cf_reset", type="tertiary")


def my_live():
    u = ss.user
    return db.list_live(doha_now() - timedelta(hours=2), u.get("track") or "gen", u.get("grade") or 0)


def lesson_card(ls, key):
    with st.container(border=True):
        x, y = st.columns([3, 1.2], vertical_alignment="center")
        t = ls["starts_at"]
        x.markdown(f"**:material/videocam: {esc(ls['title'])}**  \n{F('lv_when', d=num(t.strftime('%Y-%m-%d')), t=num(t.strftime('%H:%M')))}")
        y.link_button(T("lv_join"), ls["url"], icon=":material/open_in_new:", type="primary", width="stretch")


def page_dash():
    u = ss.user
    st.title(F("hello", n=u["name"]))
    st.write(T("welcome_s"))
    if u.get("track"):
        st.markdown(f"<span class='trackchip'>{flag_svg(u['track'])}{esc(track_label(u))}</span>", unsafe_allow_html=True)
    plan_card()
    lessons = my_live()
    if lessons:
        st.subheader(f":material/videocam: {T('lv_next')}")
        lesson_card(lessons[0], "dash")
    st.write("")
    a, b, c = st.columns(3)
    a.button(T("pages")["mine"], icon=":material/menu_book:", on_click=go, args=("mine",), type="primary", width="stretch")
    b.button(T("pages")["live"], icon=":material/videocam:", on_click=go, args=("live",), width="stretch")
    c.button(T("pages")["book"], icon=":material/event:", on_click=go, args=("book",), width="stretch")
    st.header(T("pr_h"))
    st.write(T("pr_p"))
    render_progress()
    if u.get("track"):
        render_leaderboard(u)
    with st.expander(T("rv_add"), icon=":material/rate_review:"):
        with st.form("review", clear_on_submit=True):
            stars = st.feedback("stars", key="rv_stars_w")
            txt = st.text_area(T("rv_text"), max_chars=300)
            if st.form_submit_button(T("rv_send"), type="primary"):
                if txt.strip():
                    db.add_review(u["id"], u["name"].split()[0], txt.strip(), (stars if stars is not None else 4) + 1)
                    st.success(T("rv_thanks"))


def render_leaderboard(u):
    with st.container(border=True):
        st.subheader(f":material/leaderboard: {T('lb_h')}")
        st.caption(F("lb_p", g=track_label(u)))
        rows = db.leaderboard(u["track"], u["grade"])
        if not rows:
            st.info(T("lb_none"), icon=":material/emoji_events:")
            return
        medals = ["🥇", "🥈", "🥉"]
        html = ""
        for i, r in enumerate(rows):
            me = r["id"] == u["id"]
            name = T("lb_you") if me else esc(r["name"].split()[0])
            html += (f"<div class='lb {'me' if me else ''}'><span class='r'>{medals[i] if i < 3 else num(i + 1)}</span>"
                     f"<b>{name}</b><span class='x'>{F('lb_pts', x=num(r['xp']))}</span></div>")
        st.markdown(html, unsafe_allow_html=True)


def page_mine():
    u = ss.user
    if not u.get("track"):
        st.info(T("need_track"), icon=":material/info:")
        track_form()
        return
    if u["track"] == "gen":
        page_general(locked=True)
    else:
        page_curriculum(u["track"], locked=True)


def page_live():
    st.title(T("lv_h"))
    st.write(T("lv_p"))
    lessons = my_live()
    if not lessons:
        st.info(T("lv_none"), icon=":material/videocam_off:")
    for ls in lessons:
        lesson_card(ls, "live")


def page_booking():
    l, r = st.columns([1, 1.3], gap="large")
    with l.container(border=True):
        st.title(T("bk_h"))
        st.markdown(f"<div style='font:800 52px {FONT};color:{M}'>{money(HOUR_PRICE)}</div>", unsafe_allow_html=True)
        st.write(T("bk_sub"))
        st.markdown(f"<p class='motiv' style='text-align:start'>{T('bk_m')}</p>", unsafe_allow_html=True)
    with r:
        u = ss.user
        if u and u.get("track") and "bk_track_w" not in ss:
            ss.book_track = TRACKS.index(u["track"])
            ss.book_grade = LEVELS[(u["grade"] or 1) - 1] if u["track"] == "gen" else u["grade"]
        track = st.segmented_control(T("f_track"), options=[0, 1, 2], default=ss.book_track, key="bk_track_w",
                                     format_func=lambda i: T("tracks")[i])
        if track is not None:
            ss.book_track = track
        tr = ss.book_track
        if tr == 2:
            gopts = LEVELS
            gfmt = lambda x: f"{x} · {T('lvls')[LEVELS.index(x)]}"
        else:
            gopts = list(range(1, 13))
            gfmt = lambda x: glabel("qa" if tr == 0 else "ps", x)
        gidx = gopts.index(ss.book_grade) if ss.book_grade in gopts else 0
        hours = st.select_slider(T("f_hours"), options=[1, 2, 3, 4], value=1, format_func=num)
        st.markdown(f"**{T('f_total')}:** <span style='font:800 24px {FONT};color:{M}'>{money(HOUR_PRICE * hours)}</span>", unsafe_allow_html=True)
        tfmt = lambda h: f"{num(h if h <= 12 else h - 12)}:{num('00')} {T('am') if h < 12 else T('pm')}"
        with st.form("booking", clear_on_submit=True):
            a, b = st.columns(2)
            name = a.text_input(T("f_name"), value=u["name"] if u and u["role"] == "student" else "")
            phone = b.text_input(T("f_phone"))
            grade = st.selectbox(T("f_grade"), gopts, index=gidx, format_func=gfmt)
            c, d = st.columns(2)
            day = c.date_input(T("f_date"), min_value=doha_now().date(), value=doha_now().date())
            tm = d.selectbox(T("f_time"), list(range(9, 22)), format_func=tfmt)
            if st.form_submit_button(T("f_submit"), type="primary", width="stretch"):
                if not name.strip() or not phone.strip():
                    st.error(T("f_err"))
                elif not db.fits(name=name.strip(), phone=phone.strip()):
                    st.error(T("too_long"))
                else:
                    got = db.request_booking(u["id"] if u else None, name.strip(), phone.strip(), D["ar"]["tracks"][tr], str(gfmt(grade)),
                                             day, tm, hours, HOUR_PRICE)
                    if got == "ok":
                        st.success(F("f_ok", n=esc(name), d=num(day.isoformat()), t=tfmt(tm), p=money(HOUR_PRICE * hours)))
                    else:
                        st.error(T("bk_no")[got])
    mine = db.my_bookings(u["id"]) if u else []
    if mine:
        st.subheader(f":material/event_note: {T('bk_mine')}")
        for b in mine:
            with st.container(border=True, key=f"bk{b['id']}"):
                x, y = st.columns([3, 1], vertical_alignment="center")
                x.markdown(f"**{num(b['lesson_date'].isoformat())} · {tfmt(int(b['lesson_time'].split(':')[0]))}**   \n{F('bk_hours', n=num(b['hours']))} ({money(b['amount'])})"
                           f"  \n{T('bk_st').get(b['status'], b['status'])}")
                if b["status"] == "new":
                    with y:
                        confirm(T("bk_cancel"), f"bkx{b['id']}", db.cancel_booking, (u["id"], b["id"]), ask="bk_cancel_q", width="stretch")


def track_inputs(prefix, track=None, grade=None):
    """Track + grade pickers (outside forms, so the grade list follows the track)."""
    tr = st.segmented_control(T("r_track"), options=TRACKS, default=track or "qa", key=f"{prefix}_track",
                              format_func=lambda t: T("tracks3")[TRACKS.index(t)]) or (track or "qa")
    if tr == "gen":
        opts, label = list(range(1, 6)), T("r_level")
    else:
        opts, label = list(range(1, 13)), T("r_grade")
    idx = opts.index(grade) if grade in opts else 0
    g = st.selectbox(label, opts, index=idx, format_func=lambda x: glabel(tr, x), key=f"{prefix}_grade_{tr}")
    return tr, g


def track_form():
    u = ss.user
    with st.container(border=True):
        st.subheader(f":material/school: {T('change_track')}")
        st.caption(T("change_help"))
        tr, g = track_inputs("me", u.get("track"), u.get("grade"))
        a_, b_ = st.columns(2)
        b_.button(T("pl_btn"), icon=":material/quiz:", on_click=start_placement, key="pl_start", width="stretch")
        if a_.button(T("save"), type="primary", icon=":material/save:", key="save_track", width="stretch"):
            ss.user = db.set_track(u["id"], tr, g)
            ss.game = None
            ss.pop("gen_lvl_w", None)
            ss.pop("bk_track_w", None)
            ss.flash.append(("✅", T("saved")))
            st.rerun()
    with st.container(border=True):
        st.subheader(f":material/family_restroom: {T('par_h')}")
        st.caption(T("par_p"))
        with st.form("parent"):
            pe = st.text_input(T("par_mail"), value=u.get("parent_email") or "")
            if st.form_submit_button(T("save"), icon=":material/save:"):
                if pe.strip() and not db.valid_email(pe.strip()):
                    st.error(T("bad_mail"))
                else:
                    ss.user = db.set_parent_email(u["id"], pe)
                    st.success(T("saved"))


def order_name(o):
    it = o["item"]
    if o["kind"] == "plan":
        return T("plan_h")
    if o["kind"] == "game":
        t = it.get("title", "")
        return next((T("g_types")[k] for k, v in D["ar"]["g_types"].items() if v == t), t)
    return it.get("name", "")


def my_purchases():
    rows = db.my_orders(ss.user["id"])
    if not rows:
        return
    with st.expander(T("po_h"), icon=":material/receipt_long:"):
        st.caption(T("po_p"))
        for o in rows:
            a, b = st.columns([3, 1.4], vertical_alignment="center")
            a.markdown(f"**{esc(order_name(o))}** ({money(o['amount'])}) · {num(o['created_at'].strftime('%Y-%m-%d'))}")
            b.markdown(T("po_st")[o["status"]] + ("" if o["mode"] in ("live", None) else " · " + T("po_trial")))
        if any(o["status"] == "pending" for o in rows) and payments.enabled():
            st.button(T("pay_check"), icon=":material/refresh:", on_click=recheck, key="po_check")


def security_box():
    with st.expander(T("se_h"), icon=":material/lock:"):
        with st.form("chpw", clear_on_submit=True):
            old = st.text_input(T("se_old"), type="password")
            new = st.text_input(T("fp_new"), type="password", key="se_new")
            if st.form_submit_button(T("fp_btn")):
                if len(new) < 8:
                    st.error(T("r_short"))
                elif not db.fits(password=new):
                    st.error(T("too_long"))
                else:
                    try:
                        if db.change_password(ss.user["id"], old, new):
                            remember(ss.user, stay=ss.get("cookie_age", 1) is not None)
                            ss.flash.append(("✅", T("se_ok")))
                            st.rerun()
                        st.error(T("se_bad"))
                    except db.TooMany as e:
                        st.error(F("too_many", m=num(e.minutes)))
        st.button(T("se_all"), icon=":material/logout:", on_click=logout_all, key="logout_all")


def page_account():
    if not ss.user:
        l, r = st.columns(2, gap="large")
        with l.container(border=True):
            st.subheader(f":material/login: {T('acc_login')}")
            with st.form("login"):
                em = st.text_input(T("l_mail"))
                pw = st.text_input(T("l_pass"), type="password")
                stay = st.checkbox(T("l_stay"), value=True, help=T("l_stay_help"))
                if st.form_submit_button(T("l_btn"), type="primary", width="stretch"):
                    u, wait = None, 0
                    try:
                        u = db.login(em, pw)
                    except db.TooMany as e:
                        wait = e.minutes
                    if wait:
                        st.error(F("too_many", m=num(wait)))
                    elif u and u["disabled"]:
                        st.error(T("l_off"))
                    elif u:
                        ss.prog = db.load_progress(u["id"])
                        remember(u, stay)
                        sign_in(u)
                        st.rerun()
                    else:
                        st.error(T("l_bad"))
            with st.expander(T("fp_h"), icon=":material/key:"):
                mail_on = mailer.enabled()
                st.caption(T("fp_p_mail") if mail_on else T("fp_p"))
                if mail_on:
                    with st.form("fp_send_f", clear_on_submit=False):
                        sem = st.text_input(T("l_mail"), key="fp_send_mail")
                        if st.form_submit_button(T("fp_send"), icon=":material/mail:", width="stretch") and sem.strip():
                            try:
                                code = db.new_reset_code(sem)
                                if code:
                                    mailer.send(sem.strip(), T("fp_mail_subj"), F("fp_mail_body", c=code))
                                st.success(T("fp_sent"))
                            except db.TooMany as e:
                                st.error(F("too_many", m=num(e.minutes)))
                            except Exception:
                                st.error(T("fp_mail_err"))
                with st.form("forgot", clear_on_submit=True):
                    fem = st.text_input(T("l_mail"))
                    fcode = st.text_input(T("fp_code"), type="password")
                    fpw = st.text_input(T("fp_new"), type="password")
                    if st.form_submit_button(T("fp_btn"), width="stretch"):
                        if not (fem.strip() and fpw and fcode):
                            st.error(T("r_fill"))
                        elif len(fpw) < 8:
                            st.error(T("r_short"))
                        elif not db.fits(password=fpw):
                            st.error(T("too_long"))
                        else:
                            try:
                                if db.check_reset_code(fem, fcode) and db.reset_password(fem, fpw):
                                    st.success(T("fp_ok"))
                                else:
                                    st.error(T("fp_bad"))
                            except db.TooMany as e:
                                st.error(F("too_many", m=num(e.minutes)))
        with r.container(border=True):
            st.subheader(f":material/person_add: {T('acc_reg')}")
            role = st.segmented_control(T("role"), options=["student", "teacher"], default="student", key="reg_role",
                                        format_func=T) or "student"
            tr, g = track_inputs("reg") if role == "student" else (None, None)
            with st.form("register"):
                nm = st.text_input(T("l_name"))
                em = st.text_input(T("l_mail"))
                pw = st.text_input(T("l_pass"), type="password")
                code = st.text_input(T("t_code"), type="password", help=T("t_code_help")) if role == "teacher" else ""
                if st.form_submit_button(T("r_btn"), type="primary", width="stretch"):
                    if not (nm.strip() and em.strip() and pw):
                        st.error(T("r_fill"))
                    elif len(pw) < 8:
                        st.error(T("r_short"))
                    elif not db.valid_email(em.strip()):
                        st.error(T("bad_mail"))
                    elif not db.fits(name=nm.strip(), password=pw):
                        st.error(T("too_long"))
                    else:
                        u = db.create_user(nm, em, pw, role, tr, g, invite=code)
                        if not u:
                            st.error(T("r_code") if role == "teacher" else T("r_exists"))
                        else:
                            ss.prog = db.load_progress(u["id"])
                            remember(u)
                            sign_in(u)
                            if tr == "gen":
                                start_placement()
                            st.rerun()
        return

    u = ss.user
    st.title(F("hello", n=u["name"]))
    st.write(T("welcome_t" if is_staff(u) else "welcome_s"))
    if u["role"] == "student":
        track_form()
        my_purchases()
    else:
        st.button(T("pages")["tdash"], icon=":material/dashboard:", on_click=go, args=("tdash",), type="primary")
    security_box()
    if db.can_claim_owner(u):
        with st.form("own"):
            st.subheader(f":material/shield_person: {T('own_h')}")
            code = st.text_input(T("own_code"), type="password", key="own_code")
            if st.form_submit_button(T("own_go"), type="primary"):
                try:
                    if db.claim_owner(u["id"], code):
                        ss.nav_owner = "tdash"
                        ss.flash.append(("✅", T("own_ok")))
                        st.rerun()
                    st.error(T("own_bad"))
                except db.TooMany as e:
                    st.error(F("too_many", m=num(e.minutes)))


def cur_name(c):
    return {"qa": T("cur_qa"), "ps": T("cur_ps"), "gen": T("cur_gen"), "all": T("all_cur")}[c]


def clean(x):
    if x is None or (isinstance(x, float) and x != x):
        return ""
    return str(x).strip()


def drop_game(gid):
    gone = db.delete_game(gid)
    ss.ge_after = "new" if gone else gid
    ss.ge_ver += 1
    ss.flash.append(("🗑️", T("ge_deleted")) if gone else ("🙈", T("ge_hidden")))


def put_starters(actor):
    new, old = db.add_starters(actor)
    ss.flash.append(("✅", F("sg_done", n=num(new), h=num(old))))


def starters_box():
    """Offers the new ready-made games to a site that still shows the repeated first-release ones."""
    if ss.user["role"] != "owner" and db.has_owner():
        return
    new, old = db.starters_waiting()
    if new or old:
        with st.container(border=True):
            st.markdown(F("sg_p", n=num(len(new)), h=num(len(old))))
            confirm(T("sg_go"), "starters", put_starters, (ss.user["id"],), ask="cf_sg", icon=":material/library_add:")


def games_editor():
    starters_box()
    a, b, c = st.columns(3)
    cur = a.selectbox(T("d_cur"), TRACKS, format_func=cur_name, key="ge_cur")
    grade = b.selectbox(T("r_level") if cur == "gen" else T("grade_pick"), list(range(1, 6 if cur == "gen" else 13)),
                        format_func=lambda x: glabel(cur, x), key=f"ge_grade_{cur}")
    term = 1 if cur == "gen" else c.selectbox(T("term"), [1, 2], format_func=lambda x: T("terms")[x - 1], key="ge_term")
    games = db.list_games(cur, grade, term, only_active=False)
    byid = {g["id"]: g for g in games}
    selkey = f"ge_sel_{cur}_{grade}_{term}"
    if "ge_after" in ss:
        ss[selkey] = ss.pop("ge_after")
    if ss.get(selkey) not in ["new", *byid]:
        ss.pop(selkey, None)
    sel = st.selectbox(T("ge_pick"), [*byid, "new"], key=selkey,
                       format_func=lambda x: T("ge_new") if x == "new" else byid[x]["title"] if byid[x]["title"] == D["ar"]["g_types"][byid[x]["gtype"]]
                       else f"{byid[x]['title']} · {T('g_types')[byid[x]['gtype']]}")
    g = byid.get(sel)
    k = f"{selkey}_{sel}_{ss.ge_ver}"
    with st.container(border=True):
        x, y, z = st.columns([2, 1, 1], vertical_alignment="bottom")
        title = x.text_input(T("ge_title"), value=g["title"] if g else "", key="t" + k)
        price = y.number_input(T("ge_price"), min_value=0, max_value=100, value=int(g["price"] if g and g["price"] is not None else GAME_PRICE), key="p" + k)
        active = z.toggle(T("ge_active"), value=bool(g["active"]) if g else True, key="a" + k)
        unit = st.text_input(T("ge_unit"), value=(g.get("unit") or "") if g else "", key="un" + k, help=T("ge_unit_help"))
        gtype = st.segmented_control(T("ge_type"), options=["mcq", "order", "link"], default=g["gtype"] if g else "mcq",
                                     format_func=lambda t: T("g_types")[t], key="y" + k) or "mcq"
        qs, url = [], None
        bad = []
        if gtype == "mcq":
            st.caption(T("ge_help_mcq"))
            cols = [T("ge_q"), T("ge_a"), F("ge_w", n=num(1)), F("ge_w", n=num(2)), F("ge_w", n=num(3)), T("ge_skill"), T("ge_level"), T("ge_why")]
            old = {r["q"]: r for r in (g["questions"] if g and g["gtype"] == "mcq" else [])}
            src = [[r["q"], r["a"], *(r["w"] + ["", "", ""])[:3], r.get("skill") or "", str(r.get("level") or ""), r.get("why") or ""] for r in old.values()]
            up = st.file_uploader(T("ge_import"), type=["xlsx", "csv"], key="im" + k, help=T("ge_import_help"))
            ek = "e" + k
            if up is not None:
                try:
                    raw = pd.read_csv(up, dtype=str) if up.name.lower().endswith(".csv") else pd.read_excel(up, dtype=str)
                    src = [[clean(v) for v in (list(r) + [""] * 8)[:8]] for r in raw.itertuples(index=False)]
                    ek += up.file_id
                    st.success(F("ge_imported", n=num(len(src))))
                except Exception:
                    st.error(T("ge_import_help"))
            df = pd.DataFrame(src, columns=cols).astype("object")
            conf = {cc: st.column_config.TextColumn(cc) for cc in cols}
            conf[T("ge_skill")] = st.column_config.SelectboxColumn(T("ge_skill"), options=["", *T("skill_names")], format_func=lambda x: T("skill_names").get(x, x))
            conf[T("ge_level")] = st.column_config.SelectboxColumn(T("ge_level"), options=["", "1", "2", "3"], help=T("ge_level_help"))
            ed = st.data_editor(df, num_rows="dynamic", hide_index=True, width="stretch", key=ek, column_config=conf)
            for row_no, (_, row) in enumerate(ed.iterrows(), 1):
                vals = [clean(v) for v in row.tolist()]
                if not any(vals):
                    continue
                wrongs = [v for v in vals[2:5] if v]
                if not vals[0] or not vals[1] or not wrongs or len({v.lower() for v in (vals[1], *wrongs)}) != len(wrongs) + 1:
                    bad.append(row_no)
                    continue
                q = {"q": vals[0], "a": vals[1], "w": wrongs}
                if vals[5] in T("skill_names"):
                    q["skill"] = vals[5]
                if vals[6] in ("1", "2", "3"):
                    q["level"] = int(vals[6])
                if vals[7]:
                    q["why"] = vals[7]
                if old.get(vals[0], {}).get("rule") and old[vals[0]]["a"] == vals[1]:
                    q["rule"] = old[vals[0]]["rule"]
                qs.append(q)
            if bad:
                st.warning(F("ge_bad", n="، ".join(num(x) for x in bad)), icon=":material/warning:")
        elif gtype == "order":
            st.caption(T("ge_help_order"))
            src = [" / ".join([sentence(x)[0], *sentence(x)[1]]) for x in (g["questions"] if g and g["gtype"] == "order" else [])]
            df = pd.DataFrame({T("ge_s"): src}, dtype="object")
            ed = st.data_editor(df, num_rows="dynamic", hide_index=True, width="stretch", key="e" + k,
                                column_config={T("ge_s"): st.column_config.TextColumn(T("ge_s"))})
            for row_no, v in enumerate(ed[T("ge_s")].tolist(), 1):
                first, *alt = [x.strip() for x in clean(v).split("/")]
                alt = [x for x in alt if x]
                if not first and not alt:
                    continue
                if len(first.split()) < 2 or any(sorted(norm(x).split()) != sorted(norm(first).split()) for x in alt):
                    bad.append(row_no)
                else:
                    qs.append(dict(s=first, alt=alt) if alt else first)
            if bad:
                st.warning(F("ge_bad_s", n="، ".join(num(x) for x in bad)), icon=":material/warning:")
        else:
            st.caption(T("ge_help_link"))
            url = st.text_input(T("ge_url"), value=(g["url"] or "") if g else "", key="u" + k).strip()
        s1, s2 = st.columns(2)
        if s1.button(T("ge_save"), type="primary", icon=":material/save:", key="s" + k, width="stretch"):
            if not title.strip() or (gtype != "link" and not qs):
                st.error(T("ge_err"))
            elif bad:
                st.error(F("ge_bad" if gtype == "mcq" else "ge_bad_s", n="، ".join(num(x) for x in bad)))
            elif gtype == "link" and not url.startswith("https://"):
                st.error(T("ge_err_url"))
            elif not db.fits(title=title.strip(), unit=unit.strip(), url=url):
                st.error(T("too_long"))
            else:
                gid = db.save_game(g["id"] if g else None, curriculum=cur, grade=grade, term=term, title=title.strip(), gtype=gtype,
                                   questions=qs if gtype != "link" else [], url=url, price=int(price), active=active,
                                   unit=unit.strip() or None)
                ss.ge_after = gid
                ss.ge_ver += 1
                ss.flash.append(("✅", T("ge_saved")))
                st.rerun()
        if g:
            with s2:
                confirm(T("ge_del"), "d" + k, drop_game, (g["id"],), ask="cf_game", icon=":material/delete:", width="stretch")


def live_editor():
    st.markdown(T("lv_tip"))
    a, b = st.columns(2)
    cur = a.selectbox(T("lv_for"), ["all", *TRACKS], format_func=cur_name, key="lv_cur")
    gopts = [0] + (list(range(1, 6)) if cur == "gen" else list(range(1, 13)) if cur != "all" else [])
    grade = b.selectbox(T("lv_grade"), gopts, format_func=lambda x: T("lv_all") if x == 0 else glabel(cur, x), key=f"lv_grade_{cur}")
    with st.form("live", clear_on_submit=True):
        title = st.text_input(T("lv_title"))
        c, d = st.columns(2)
        day = c.date_input(T("lv_date"), min_value=doha_now().date(), value=doha_now().date())
        tm = d.time_input(T("lv_time"), value=time(18, 0), step=900)
        url = st.text_input(T("lv_url")).strip()
        if st.form_submit_button(T("lv_add"), type="primary", icon=":material/add:"):
            if not title.strip():
                st.error(T("r_fill"))
            elif not db.fits(title=title.strip(), url=url):
                st.error(T("too_long"))
            else:
                if not url.startswith("https://"):
                    url = f"https://meet.jit.si/EnglishLadder-{secrets.token_hex(5)}"
                db.add_live(title=title.strip(), curriculum=cur, grade=grade, starts_at=datetime.combine(day, tm), url=url)
                st.success(T("lv_added"))
    st.subheader(T("lv_upcoming"))
    rows = db.list_live(doha_now() - timedelta(hours=2))
    if not rows:
        st.info(T("d_none"))
    for ls in rows:
        x, y, z = st.columns([3, 1, .6], vertical_alignment="center")
        t = ls["starts_at"]
        who = cur_name(ls["curriculum"]) + ("" if not ls["grade"] else " · " + glabel(ls["curriculum"], ls["grade"]))
        x.markdown(f"**{esc(ls['title'])}** · {who}  \n{F('lv_when', d=num(t.strftime('%Y-%m-%d')), t=num(t.strftime('%H:%M')))}")
        y.link_button(T("lv_join"), ls["url"], icon=":material/open_in_new:", width="stretch")
        with z:
            confirm("", f"dlv{ls['id']}", db.delete_live, (ls["id"],), icon=":material/delete:")


def team_panel(u):
    """Owner only: invite teachers, suspend or restore them, and hand out one-time password codes."""
    st.subheader(f":material/person_add: {T('inv_h')}")
    st.caption(T("inv_p"))
    with st.form("invite", clear_on_submit=True):
        em = st.text_input(T("l_mail"), key="inv_mail")
        if st.form_submit_button(T("inv_go"), type="primary"):
            if db.valid_email(em.strip()):
                st.success(F("inv_ok", e=em.strip()))
                st.code(db.create_invite(u["id"], em), language=None)
            else:
                st.error(T("bad_mail"))
    for i in db.list_invites(u["id"]):
        x, y = st.columns([4, 1], vertical_alignment="center")
        x.markdown(f"{esc(i['email'])} · {F('inv_until', d=num(i['expires'].strftime('%Y-%m-%d')))}")
        with y:
            confirm(T("inv_x"), f"inv_x{i['id']}", db.revoke_invite, (u["id"], i["id"]), ask="cf_inv")
    st.subheader(f":material/group: {T('tm_h')}")
    for t in db.list_staff(u["id"]):
        x, y = st.columns([4, 1], vertical_alignment="center")
        state = T("own_role") if t["role"] == "owner" else T("tm_off") if t["disabled"] else T("tm_on")
        x.markdown(f"**{esc(t['name'])}** · {esc(t['email'])} · {state}")
        if t["role"] == "teacher" and t["disabled"]:
            y.button(T("tm_back"), key=f"tm{t['id']}", on_click=db.set_disabled, args=(u["id"], t["id"], False), width="stretch")
        elif t["role"] == "teacher":
            with y:
                confirm(T("tm_stop"), f"tm{t['id']}", db.set_disabled, (u["id"], t["id"], True), ask="cf_stop")
    st.subheader(f":material/key: {T('rc_h')}")
    st.caption(T("rc_p"))
    with st.form("owner_reset", clear_on_submit=True):
        em = st.text_input(T("l_mail"), key="rc_mail")
        if st.form_submit_button(T("rc_go")):
            code = db.issue_reset_code(u["id"], em)
            if code:
                st.success(F("rc_ok", e=em.strip()))
                st.code(code, language=None)
            else:
                st.error(T("fp_none"))


def settle_by_hand(actor, txn, action):
    ss.flash.append(("✅", T("saved")) if db.resolve_order(actor, txn, action) else ("⚠️", T("so_cant")))


def check_all_orders():
    for o in db.orders_to_check(payments.mode(), wait=5, limit=10):
        payments.check(o)


def sales_panel(u):
    """Owner only: what was paid and not opened, and what is still waiting."""
    m = payments.mode()
    (st.success if m == "live" else st.warning)(T("so_mode")[m], icon=":material/credit_card:")
    rows = db.owner_orders(u["id"])
    review, waiting = [o for o in rows if o["status"] != "pending"], [o for o in rows if o["status"] == "pending"]
    st.subheader(F("so_review", n=num(len(review))))
    st.caption(T("so_review_p"))
    for o in review:
        with st.container(border=True):
            st.markdown(f"**{esc(order_name(o))}** ({money(o['amount'])}) · {esc(o['email'])} · {num(o['created_at'].strftime('%Y-%m-%d'))}  \n"
                        f"{T('so_why').get(o['note'], T('so_why')['old'])}  \nSkipCash: `{esc(o['payment_id'] or '-')}`")
            a, b = st.columns(2)
            if o["note"] not in ("duplicate", "missing"):
                with a:
                    confirm(T("so_give"), f"so_g{o['id']}", settle_by_hand, (u["id"], o["txn"], "deliver"), ask="cf_give", width="stretch")
            with b:
                confirm(T("so_back"), f"so_r{o['id']}", settle_by_hand, (u["id"], o["txn"], "refund"), ask="cf_back", width="stretch")
    st.subheader(F("so_wait", n=num(len(waiting))))
    if waiting:
        st.dataframe(pd.DataFrame([{T("d_title"): order_name(o), T("f_total"): o["amount"], T("l_mail"): o["email"],
                                    T("f_date"): o["created_at"], "SkipCash": o["payment_id"] or "-"} for o in waiting]), hide_index=True)
        st.button(T("so_check"), icon=":material/refresh:", on_click=check_all_orders, disabled=not payments.enabled(), key="so_check")


def skill_bars(skills):
    """Right answers out of all, skill by skill."""
    for k in questions.SKILLS.values():
        if k in skills:
            ok, n = skills[k]
            st.progress(ok / n, text=f"{T('skill_names')[k]}: {F('fw_of', a=num(ok), b=num(n))}")


def hard_rules(hard):
    for rule, wrong, n in hard:
        note = questions.explain({"rule": rule}, LANG)
        if note:
            st.markdown(f"- {esc(note)}  ({F('fw_wrong', a=num(wrong), b=num(n))})")


def test_name(t):
    """Names are stored in Arabic; shown in the reader's language."""
    name, _, term = t["test_name"].partition(" · ")
    i = next((i for i, x in enumerate(D["ar"]["tests"]) if x[0] == name), None)
    j = next((j for j, x in enumerate(D["ar"]["terms"]) if x == term), None)
    return t["test_name"] if i is None or j is None else f"{T('tests')[i][0]} · {T('terms')[j]}"


def past_tests(rows):
    for t in rows:
        st.markdown(f"- **{esc(test_name(t))}**: {F('fw_of', a=num(t['score']), b=num(t['total'] or 0))} · {num(t['at'].strftime('%Y-%m-%d'))}")


def students_panel():
    """What each student of a class does and where they slip. Shows no email and no phone number."""
    st.caption(T("fw_p"))
    sizes = db.class_sizes()
    if not sizes:
        st.info(T("fw_none"))
        return
    c, g = st.selectbox(T("grade_pick"), list(sizes), key="fw_class",
                        format_func=lambda k: f"{track_label(dict(track=k[0], grade=k[1]))} ({num(sizes[k])})" if k in sizes else "")
    rows = db.class_report(c, g)
    names = [r["name"] for r in rows]
    label = {r["id"]: r["name"] + (f" ({r['id']})" if names.count(r["name"]) > 1 else "") for r in rows}   # two students may share a name
    pct = lambda s: s[0] / s[1]
    st.dataframe(pd.DataFrame([{
        T("f_name"): label[r["id"]], T("fw_last"): r["last"], T("fw_answers"): r["answered"],
        T("fw_right"): round(r["right"] / r["answered"] * 100) if r["answered"] else None,
        T("fw_weak"): T("skill_names")[min(r["skills"], key=lambda k: pct(r["skills"][k]))] if r["skills"] and r["right"] < r["answered"] else "",
    } for r in rows]), hide_index=True, width="stretch")
    pick = st.selectbox(T("fw_pick"), list(label), index=None, format_func=label.get, key=f"fw_s_{c}_{g}")
    who = next((r for r in rows if r["id"] == pick), None)
    if not who:
        return
    rep = db.student_report(who["id"])
    with st.container(border=True):
        st.subheader(who["name"])
        if not rep["skills"] and not rep["tests"]:
            st.info(T("fw_quiet"))
        skill_bars(rep["skills"])
        if rep["hard"]:
            st.markdown(f"**{T('fw_hard')}**")
            hard_rules(rep["hard"])
        if rep["tests"]:
            st.markdown(f"**{T('fw_tests')}**")
            past_tests(rep["tests"])


def page_teacher():
    u = ss.user
    st.title(f":material/dashboard: {T('dash')}")
    s = db.sales_stats()
    m = st.columns(3)
    m[0].metric(T("d_n_tests"), num(s["sales"]))
    if u["role"] == "owner" or not db.has_owner():
        m[1].metric(T("d_income"), money(s["income"]))
    m[2].metric(T("d_students"), num(s["students"]))
    if s["trial"]:
        st.caption(F("d_trial", n=num(s["trial"])))
    new = sum(b["status"] == "new" and b["lesson_date"] >= db.today() for b in db.list_bookings() if b["lesson_date"])
    if new:
        st.info(F("bk_new", n=num(new)), icon=":material/event:")
    names = [T("d_book"), T("d_follow"), T("d_live"), T("d_games"), T("d_up"), T("d_files"), T("d_reviews")]
    tb, ts, tl, tg, tu, tf, tr, *team = st.tabs(names + ([T("d_team"), T("so_h")] if u["role"] == "owner" else []))
    if team:
        with team[0]:
            team_panel(u)
        with team[1]:
            sales_panel(u)
    with tr:
        rows = db.list_reviews()
        if not rows:
            st.info(T("d_none"))
        for r in rows:
            x, y, z = st.columns([4, 1, .6], vertical_alignment="center")
            x.markdown(f"{'★' * (r['stars'] or 5)} **{esc(r['name'])}** · {T('rv_live') if r['approved'] else T('rv_pending')}  \n{esc(r['text'])}")
            y.button(T("rv_hide") if r["approved"] else T("rv_approve"), key=f"rva{r['id']}", on_click=db.set_review,
                     args=(r["id"], not r["approved"]), width="stretch")
            with z:
                confirm("", f"rvd{r['id']}", db.delete_review, (r["id"],), icon=":material/delete:")
    with ts:
        students_panel()
    with tb:
        rows, now = db.list_bookings(), db.today()
        late = lambda r: r["lesson_date"] is None or r["lesson_date"] < now
        old = [r for r in rows if late(r)]
        rows = sorted((r for r in rows if not late(r)), key=lambda r: (r["lesson_date"], r["lesson_time"] or ""))
        if old and st.toggle(F("bk_old", n=num(len(old))), key="bk_old"):
            rows = old
        clash = db.clashes(rows)
        if not rows:
            st.info(T("d_none"))
        else:
            stmap = T("bk_st")
            if clash:
                st.warning(T("bk_clash"), icon=":material/event_busy:")
            df = pd.DataFrame([{"id": r["id"], T("f_name"): r["name"], T("f_phone"): r["phone"], T("f_track"): r["track"],
                                T("f_grade"): r["grade"], T("f_date"): r["lesson_date"], T("f_time"): ("⚠️ " if r["id"] in clash else "") + (r["lesson_time"] or ""),
                                T("f_hours"): r["hours"], T("f_total"): r["amount"], T("d_status"): stmap.get(r["status"], r["status"])} for r in rows])
            ed = st.data_editor(df, hide_index=True, disabled=[c for c in df.columns if c != T("d_status")], width="stretch",
                                column_config={T("d_status"): st.column_config.SelectboxColumn(options=list(stmap.values()), required=True)})
            if st.button(T("save"), icon=":material/save:", key="savebk"):
                inv = {v: k for k, v in stmap.items()}
                for (_, a), (_, b) in zip(df.iterrows(), ed.iterrows()):
                    if a[T("d_status")] != b[T("d_status")]:
                        db.set_booking_status(int(a["id"]), inv[b[T("d_status")]])
                st.rerun()
    with tl:
        live_editor()
    with tg:
        games_editor()
    with tu:
        with st.form("upload", clear_on_submit=True):
            a, b, c, d = st.columns(4)
            cur = a.selectbox(T("d_cur"), ["qa", "ps"], format_func=cur_name)
            grade = b.selectbox(T("grade_pick"), list(range(1, 13)), format_func=num)
            term = c.selectbox(T("term"), [1, 2], format_func=lambda x: T("terms")[x - 1])
            kind = d.selectbox(T("d_kind"), ["notes", "books", "review"], format_func=lambda k: T("kinds")[KINDS.index(k)])
            title = st.text_input(T("d_title"))
            desc = st.text_input(T("d_desc"))
            up = st.file_uploader(T("d_file"), type=["pdf", "png", "jpg", "jpeg", "docx", "doc", "pptx"])
            if st.form_submit_button(T("d_upbtn"), type="primary"):
                if not (title.strip() and up):
                    st.error(T("r_fill"))
                elif not db.fits(title=title.strip(), description=desc.strip()):
                    st.error(T("too_long"))
                elif up.size > 8 * 1024 * 1024:
                    st.error(T("d_big"))
                else:
                    db.add_material(curriculum=cur, grade=grade, term=term, kind=kind, title=title.strip(), description=desc.strip(),
                                    filename=up.name, mime=up.type or "application/octet-stream", data=up.getvalue(), uploaded_by=u["id"])
                    st.success(T("d_upok"))
    with tf:
        files = db.list_materials()
        free_for_all = u["role"] == "owner" or not db.has_owner()
        if not files:
            st.info(T("d_none"))
        for f in files:
            x, y = st.columns([4, 1], vertical_alignment="center")
            x.markdown(f"**{esc(f['title'])}** · {cur_name(f['curriculum'])} · {gname(f['grade'])} · {T('terms')[(f['term'] or 1) - 1]} · "
                       f"{T('kinds')[KINDS.index(f['kind'])]}  \n{esc(f['filename'])}")
            if free_for_all or f["uploaded_by"] == u["id"]:
                with y:
                    confirm(T("d_del"), f"del{f['id']}", db.delete_material, (f["id"], u["id"]), icon=":material/delete:")


# ---------------- placement test ----------------
def start_placement():
    ss.placement = dict(items=_mcq_items([dict(q, lv=lv) for lv, q in questions.placement()]), i=0, score=0, right={}, level=None)


def pl_answer(opt):
    pl = ss.placement
    it = pl["items"][pl["i"]]
    if opt == it["a"]:
        pl["score"] += 1
        pl["right"][it["lv"]] = pl["right"].get(it["lv"], 0) + 1
    pl["i"] += 1
    if pl["i"] >= len(pl["items"]):
        pl["level"] = questions.placed(pl["right"])
        if ss.user["role"] == "student" and ss.user.get("track") in (None, "gen"):
            ss.user = db.set_track(ss.user["id"], "gen", pl["level"])
            ss.pop("gen_lvl_w", None)


def pl_close(to=None):
    ss.placement = None
    if to:
        go(to)


def render_placement():
    pl = ss.placement
    n = len(pl["items"])
    with st.container(border=True):
        st.title(f":material/school: {T('pl_h')}")
        if pl["level"]:
            lv = pl["level"]
            st.markdown(f"<div class='bigq' style='color:{M}'>{LEVELS[lv - 1]} · {T('lvls')[lv - 1]}</div>", unsafe_allow_html=True)
            st.subheader(F("pl_done", l=f"{LEVELS[lv - 1]} · {T('lvls')[lv - 1]}"))
            st.write(F("pl_score", s=num(pl["score"]), n=num(n)) + (" · " + T("pl_done_p") if ss.user.get("track") == "gen" else ""))
            st.button(T("pl_go"), type="primary", icon=":material/arrow_forward:", on_click=pl_close, args=("mine",))
            return
        if pl["i"] == 0:
            st.write(T("pl_p"))
        st.progress(pl["i"] / n, text=F("q_of", a=num(pl["i"] + 1), b=num(n)))
        it = pl["items"][pl["i"]]
        cls = "bigq long" if len(it["q"]) > 18 else "bigq"
        st.markdown(f"<p style='text-align:center;color:#6b5560;margin:0'>{T('choose')}</p><div class='{cls}'>{esc(it['q'])}</div>", unsafe_allow_html=True)
        cols = st.columns(2)
        for k, o in enumerate(it["opts"]):
            cols[k % 2].button(o, key=f"pl{pl['i']}_{k}", on_click=pl_answer, args=(o,), width="stretch")
        st.button(T("pl_skip"), type="tertiary", on_click=pl_close)


ROUTES = {"home": page_home, "qa": lambda: page_curriculum("qa"), "ps": lambda: page_curriculum("ps"), "gen": page_general,
          "book": page_booking, "account": page_account, "dash": page_dash, "mine": page_mine, "live": page_live, "tdash": page_teacher}
st.write("")
if ss.user:
    pay_box()
if ss.user and ss.get("placement"):
    render_placement()
else:
    ROUTES[page]()
st.divider()
st.caption(T("ft"))


def whatsapp_number():
    return "".join(ch for ch in db.secret("WHATSAPP_NUMBER") if ch.isdigit())


if whatsapp_number():
    from urllib.parse import quote
    wa_svg = ('<svg viewBox="0 0 24 24" fill="#fff"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm5.2 14.2c-.2.6-1.3 1.2-1.8 1.2'
              '-.5.1-1 .2-3.3-.7-2.8-1.1-4.6-4-4.7-4.2-.1-.2-1.1-1.5-1.1-2.9s.7-2 1-2.3c.2-.3.5-.3.7-.3h.5c.2 0 .4 0 .6.5l.8 1.9c.1.2.1.4 0 .5'
              'l-.3.5-.4.4c-.1.1-.3.3-.1.6.2.3.8 1.3 1.7 2.1 1.2 1 2.1 1.3 2.4 1.5.3.1.5.1.6-.1l.9-1c.2-.3.4-.2.6-.1l1.8.9c.3.1.5.2.5.3.1.2.1.7-.2 1.2z"/></svg>')
    st.markdown(f"<a class='wa' href='https://wa.me/{whatsapp_number()}?text={quote(T('wa_msg'))}' target='_blank' rel='noopener'>{wa_svg}<span>{T('wa')}</span></a>",
                unsafe_allow_html=True)
