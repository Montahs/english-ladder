"""English Ladder | سُلّم الإنجليزية — Streamlit app with a Neon Postgres database."""
import os
import random
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

import db
from content import (D, HOUR_PRICE, KINDS, LEVELS, RANK_XP, SENTENCES, STAGES, TEST_PRICE, VOCAB, level_of)

st.set_page_config(page_title="سُلّم الإنجليزية | English Ladder", page_icon="📘", layout="wide")

ASSETS = Path(__file__).parent / "assets"
M = "#6B0F2A"

# ---------------- state ----------------
ss = st.session_state
ss.setdefault("lang", "ar")
ss.setdefault("user", None)
ss.setdefault("nav", 0)
ss.setdefault("last_nav", 0)
ss.setdefault("game", None)
ss.setdefault("cur", {"qa": {"stage": 0, "g": 1, "kind": 0}, "ps": {"stage": 0, "g": 1, "kind": 0}})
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
@import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;500;600;700;800&display=swap');
.stApp, .stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp button, .stApp input,
.stApp textarea, .stApp [data-baseweb="select"], .stApp table, .stApp td, .stApp th {{font-family:'Cairo',sans-serif !important}}
.stApp {{background:#fff; {"direction:rtl;" if rtl else ""}}}
{".stApp p, .stApp li, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp label {text-align:right}" if rtl else ""}
.block-container {{max-width:1200px; padding-top:2.2rem !important}}
header[data-testid="stHeader"] {{display:none}}
h1, h2, h3 {{color:{M} !important; font-weight:800 !important}}
[data-testid="stIconMaterial"] {{color:{M}}}
button[kind="primary"] [data-testid="stIconMaterial"], button[data-testid="stBaseButton-primary"] [data-testid="stIconMaterial"] {{color:#fff}}
footer {{visibility:hidden}}
.brand {{display:flex; align-items:center; gap:10px; font:800 26px Cairo; color:{M}}}
.brand b {{background:{M}; color:#fff; border-radius:10px; padding:0 9px; font-size:18px}}
.hero h1 {{font-size:clamp(32px,4.6vw,50px); line-height:1.15; margin:0 0 10px}}
.hero p {{font-size:18px; color:#6b5560}}
.quote {{background:#fbf5f7; border-inline-start:5px solid {M}; border-radius:14px; padding:14px 18px; font:700 20px/1.6 Cairo; color:{M}; margin:16px 0}}
.quote small {{display:block; font-weight:400; font-size:14px; color:#6b5560}}
.chips {{display:flex; gap:8px; flex-wrap:wrap}}
.chips span {{border:1.5px solid #ecdde3; border-radius:999px; padding:4px 14px; font-weight:600; font-size:15px}}
.band {{height:12px; border-radius:6px; margin:6px 0 14px}}
.band.qa {{background:linear-gradient(90deg,#fff 0 18%,{M} 18%)}}
.band.ps {{background:linear-gradient(90deg,#111 0 33%,#fff 33% 34%,#007A3D 34% 67%,#CE1126 67%)}}
.motiv {{text-align:center; font:700 20px Cairo; color:#6b5560; margin-top:18px}}
.rung {{display:flex; align-items:center; gap:12px; padding:9px 14px; border-radius:14px; background:#fbf5f7; margin-bottom:8px; border:2px solid transparent}}
.rung .n {{width:38px; height:38px; border-radius:50%; display:grid; place-items:center; font-weight:800; background:#fff; color:{M}; border:1.5px solid #ecdde3; flex:none}}
.rung.done .n {{background:{M}; color:#fff}}
.rung.cur {{background:{M}; color:#fff}}
.rung.cur .n {{background:#fff; color:{M}}}
.rung.lock {{opacity:.55}}
.rung small {{display:block; font-size:12px; opacity:.8}}
.bigq {{font:800 30px Cairo; text-align:center; direction:ltr; margin:6px 0 14px; color:#2a0d17}}
.ansrow {{direction:ltr; text-align:center; min-height:44px; padding:8px; border:2px dashed #ecdde3; border-radius:12px; font:700 20px Cairo; margin-bottom:10px}}
.badge {{display:inline-block; border-radius:999px; padding:5px 12px; margin:3px; font-weight:600; font-size:14px; border:1.5px dashed #ecdde3; color:#8a7580}}
.badge.on {{background:{M}; color:#fff; border:1.5px solid {M}}}
.stApp button {{border-radius:999px !important; font-weight:700 !important}}
.stApp button[kind="primary"], .stApp button[data-testid="stBaseButton-primary"], .stApp button[data-testid="stBaseButtonGroup-primary"] {{background:{M}; border-color:{M}}}
.st-key-topnav [data-testid="stButtonGroup"] {{justify-content:center}}
.st-key-topnav button {{background:transparent !important; border:0 !important; box-shadow:none !important; border-radius:0 !important; padding:6px 10px !important}}
.st-key-topnav button p {{color:#2a0d17 !important; font-weight:600 !important}}
.st-key-topnav button[kind*="Active"], .st-key-topnav button[data-testid*="Active"] {{border-bottom:3px solid {M} !important}}
.st-key-topnav button[kind*="Active"] p, .st-key-topnav button[data-testid*="Active"] p {{color:{M} !important}}
.st-key-hero {{border-radius:26px; padding:110px 24px 90px; text-align:center; background-size:cover; background-position:center; min-height:520px; justify-content:center}}
.st-key-hero h1 {{color:#fff !important; font-size:clamp(36px,6vw,66px) !important; line-height:1.2 !important; text-align:center !important; text-shadow:0 2px 20px #0006}}
.st-key-hero p {{color:#fff !important; text-align:center !important; font-size:19px; max-width:760px; margin:0 auto}}
.st-key-hero button[kind="primary"], .st-key-hero button[data-testid="stBaseButton-primary"] {{background:#fff !important; border-color:#fff !important; padding:14px 36px !important; min-height:58px}}
.st-key-hero button[kind="primary"] p, .st-key-hero button[data-testid="stBaseButton-primary"] p {{color:{M} !important; font-size:20px !important}}
.st-key-hero button[kind="secondary"], .st-key-hero button[data-testid="stBaseButton-secondary"] {{background:transparent !important; border:2px solid #fff !important; min-height:58px}}
.st-key-hero button[kind="secondary"] p, .st-key-hero button[data-testid="stBaseButton-secondary"] p {{color:#fff !important; font-size:18px !important}}
.feat {{display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; background:{M}; color:#fff; border-radius:18px; padding:20px 26px; margin-top:14px}}
.feat div {{display:flex; align-items:center; justify-content:center; gap:12px; font:700 17px Cairo}}
.feat svg {{width:30px; height:30px; flex:none}}
.goals {{background:#faf6f3; border-radius:26px; padding:44px 24px 10px; margin-top:34px; text-align:center}}
.goals h2 {{text-align:center !important; font-size:clamp(28px,4vw,44px) !important}}
.goals p {{text-align:center !important; color:#6b5560; font-size:17px}}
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


def save_prog():
    today = date.today().isoformat()
    if today not in ss.prog["days"]:
        ss.prog["days"].append(today)
    if db.streak(ss.prog["days"]) >= 3:
        add_badge(4)
    if ss.prog["xp"] >= 500:
        add_badge(3)
    if ss.user:
        db.save_progress(ss.user["id"], ss.prog)


def award(xp, kind=None, right=None):
    before = rank_of(ss.prog["xp"])
    ss.prog["xp"] += xp
    if kind:
        ss.prog[kind + "_t"] += 1
        if right:
            ss.prog[kind + "_c"] += 1
    save_prog()
    after = rank_of(ss.prog["xp"])
    if after > before:
        ss.flash.append(("🎉", F("levelup", r=T("ranks")[after])))
    elif xp:
        ss.flash.append(("⭐", F("xp_gain", x=num(xp))))


# ---------------- navigation ----------------
NAV_ICONS = [":material/home:", ":material/flag:", ":material/flag:", ":material/forum:", ":material/bar_chart:", ":material/event:", ":material/person:"]


def go(i, **extra):
    ss.nav = i
    ss.last_nav = i
    for k, v in extra.items():
        ss[k] = v
    if "book_track" in extra:
        ss["bk_track_w"] = extra["book_track"]


def toggle_lang():
    ss.lang = "en" if ss.lang == "ar" else "ar"


def logout():
    ss.user = None
    ss.prog = dict(db.EMPTY, days=[])
    ss.game = None


top = st.columns([3, 1, 1.4], vertical_alignment="center")
with top[0]:
    st.markdown(f'<div class="brand"><b>EN</b>{T("brand")}</div>', unsafe_allow_html=True)
with top[1]:
    st.button(T("lang_btn"), icon=":material/language:", on_click=toggle_lang, width="stretch")
with top[2]:
    if ss.user:
        c1, c2 = st.columns([1.3, 1], vertical_alignment="center")
        c1.markdown(f"**{esc(F('hello', n=ss.user['name']))}**")
        c2.button(T("logout"), on_click=logout, width="stretch")
    else:
        st.button(T("acc_login"), icon=":material/login:", type="primary", on_click=go, args=(6,), width="stretch")

with st.container(key="topnav"):
    nav = st.segmented_control("nav", options=list(range(7)), key="nav", label_visibility="collapsed",
                               format_func=lambda i: f"{NAV_ICONS[i]} {T('nav')[i]}")
if nav is None:
    nav = ss.last_nav
else:
    ss.last_nav = nav

for icon, msg in ss.flash:
    st.toast(msg, icon=icon)
ss.flash = []

if db.is_local():
    st.caption(T("local_db"))


# ---------------- games ----------------
def start_words(c, g, title, kind="vocab", n=8, pid=None):
    bank = VOCAB[level_of(g)]
    items = []
    for en, ar in random.sample(bank, min(n, len(bank))):
        others = random.sample([x[1] for x in bank if x[1] != ar], 3)
        opts = others + [ar]
        random.shuffle(opts)
        items.append((en, ar, opts))
    ss.game = dict(type="quiz", kind=kind, c=c, g=g, title=title, items=items, i=0, score=0, fb=None, done=False, pid=pid)


def start_order(c, g, title):
    items = random.sample(SENTENCES[level_of(g)], len(SENTENCES[level_of(g)]))
    ss.game = dict(type="order", kind="sent", c=c, g=g, title=title, items=items, i=0, score=0, fb=None, done=False)
    _order_setup()


def _order_setup():
    gm = ss.game
    words = gm["items"][gm["i"]].split()
    pool = list(enumerate(words))
    random.shuffle(pool)
    gm["pool"], gm["ans"] = pool, []


def _finish():
    gm = ss.game
    gm["done"] = True
    n = len(gm["items"])
    if gm["kind"] == "test":
        ss.prog["tests"] += 1
        add_badge(1)
        if gm.get("pid") and ss.user:
            db.finish_purchase(gm["pid"], gm["score"], n)
        bonus = 40
    else:
        ss.prog["games"] += 1
        add_badge(0)
        bonus = 20
    if gm["score"] == n:
        add_badge(2)
    award(bonus)


def answer(opt):
    gm = ss.game
    en, ar, _ = gm["items"][gm["i"]]
    ok = opt == ar
    gm["score"] += ok
    gm["fb"] = (ok, T("right") if ok else F("wrong", a=ar))
    award(10 if ok else 0, gm["kind"], ok)
    gm["i"] += 1
    if gm["i"] >= len(gm["items"]):
        _finish()


def pick(k):
    gm = ss.game
    gm["ans"].append(gm["pool"].pop(k))
    if not gm["pool"]:
        target = gm["items"][gm["i"]]
        ok = " ".join(w for _, w in gm["ans"]) == target
        gm["score"] += ok
        gm["fb"] = (ok, T("right") if ok else F("order_close", s=target))
        award(15 if ok else 0, "sent", ok)
        gm["i"] += 1
        if gm["i"] >= len(gm["items"]):
            _finish()
        else:
            _order_setup()


def unpick():
    gm = ss.game
    if gm["ans"]:
        gm["pool"].append(gm["ans"].pop())


def close_game():
    ss.game = None


def restart_game():
    gm = ss.game
    if gm["type"] == "order":
        start_order(gm["c"], gm["g"], gm["title"])
    else:
        start_words(gm["c"], gm["g"], gm["title"], gm["kind"], len(gm["items"]), None)


def render_game():
    gm = ss.game
    with st.container(border=True):
        st.subheader(gm["title"])
        if not ss.user:
            st.info(T("guest_prog"), icon=":material/info:")
        n = len(gm["items"])
        if gm["done"]:
            p = gm["score"] / n
            st.markdown(f"<div class='bigq' style='color:{M};font-size:52px'>{num(gm['score'])} / {num(n)}</div>", unsafe_allow_html=True)
            st.markdown(f"<p class='motiv'>{T('praise')[0 if p == 1 else 1 if p >= .7 else 2 if p >= .4 else 3]}</p>", unsafe_allow_html=True)
            a, b = st.columns(2)
            if gm["kind"] != "test":
                a.button(T("again"), icon=":material/replay:", type="primary", on_click=restart_game, width="stretch")
            b.button(T("close"), on_click=close_game, width="stretch")
            return
        if gm["fb"]:
            (st.success if gm["fb"][0] else st.error)(gm["fb"][1])
        st.progress(gm["i"] / n, text=(F("q_of", a=num(gm["i"] + 1), b=num(n)) if gm["type"] == "quiz" else F("s_of", a=num(gm["i"] + 1), b=num(n))) + "  ·  " + F("score", s=num(gm["score"])))
        if gm["type"] == "quiz":
            en, ar, opts = gm["items"][gm["i"]]
            st.markdown(f"<p style='text-align:center;color:#6b5560;margin:0'>{T('whatmean')}</p><div class='bigq'>{esc(en)}</div>", unsafe_allow_html=True)
            cols = st.columns(2)
            for k, o in enumerate(opts):
                cols[k % 2].button(o, key=f"opt{gm['i']}_{k}", on_click=answer, args=(o,), width="stretch")
        else:
            st.markdown(f"<div class='ansrow'>{esc(' '.join(w for _, w in gm['ans'])) or '&nbsp;'}</div>", unsafe_allow_html=True)
            st.caption(T("order_hint"))
            cols = st.columns(max(1, min(4, len(gm["pool"]))))
            for k, (_, w) in enumerate(gm["pool"]):
                cols[k % len(cols)].button(w, key=f"w{gm['i']}_{k}_{len(gm['pool'])}", on_click=pick, args=(k,), width="stretch")
            st.button(T("undo"), icon=":material/undo:", on_click=unpick, disabled=not gm["ans"])
        st.button(T("stop"), on_click=close_game, key="stopgame")


# ---------------- pages ----------------
FEAT_SVG = [
    '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"><path d="M5 20V10M12 20V4M19 20v-7"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M17 4l2 2-2 2M21 6h-4"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s7-6.5 7-12a7 7 0 0 0-14 0c0 5.5 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/></svg>',
]


def page_home():
    q = ss.quote
    p = img("hero")
    bg = (f"linear-gradient(rgba(30,4,12,.55),rgba(30,4,12,.55)), url('{img_b64(p)}')" if p
          else f"radial-gradient(circle at 75% 20%, #9b2449 0, {M} 45%, #3a0716 100%)")
    st.markdown(f"<style>.st-key-hero{{background-image:{bg}}}</style>", unsafe_allow_html=True)
    with st.container(key="hero"):
        st.markdown(f"<h1>{T('hero_h')}</h1><p>{T('hero_p')}</p>", unsafe_allow_html=True)
        st.write("")
        _, a, b, _ = st.columns([1.2, 1, 1, 1.2])
        a.button(T("start"), type="primary", on_click=go, args=(1,), width="stretch", key="hero_go")
        b.button(T("nav")[5], on_click=go, args=(5,), width="stretch", key="hero_book")
    st.markdown("<div class='feat'>" + "".join(f"<div>{FEAT_SVG[i]}<span>{x}</span></div>" for i, x in enumerate(T("feat"))) + "</div>",
                unsafe_allow_html=True)
    st.markdown(f"<div class='goals'><h2>{T('goals_h')}</h2><p>{T('goals_p')}</p><div class='quote' style='max-width:720px;margin:18px auto;text-align:center;border-inline-start:0;border-top:4px solid {M}'>{D[ss.lang]['quotes'][q]}</div></div>",
                unsafe_allow_html=True)
    cols = st.columns(3)
    icons = [":material/menu_book:", ":material/menu_book:", ":material/mic:"]
    for i, (h, ptxt) in enumerate(T("paths")):
        with cols[i].container(border=True):
            st.markdown(f"<div class='band {'ps' if i == 1 else 'qa'}'></div>", unsafe_allow_html=True)
            st.markdown(f"### {icons[i]} {h}")
            st.write(ptxt)
            st.button(T("start"), key=f"path{i}", on_click=go, args=(i + 1,), type="primary", width="stretch")
    st.markdown("<div class='chips' style='justify-content:center;margin-top:18px'>" + "".join(f"<span>{x}</span>" for x in T("free")) + "</div>",
                unsafe_allow_html=True)


def page_curriculum(c):
    cs = ss.cur[c]
    a, b = st.columns([1.4, 1], gap="large", vertical_alignment="center")
    with a:
        st.markdown(f"<div class='band {c}'></div>", unsafe_allow_html=True)
        st.title(T(f"{c}_h"))
        st.write(T(f"{c}_p"))
    with b:
        p = img("qatar" if c == "qa" else "jerusalem")
        if p:
            st.image(p, width="stretch")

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

    with st.container(border=True):
        h1, h2 = st.columns([2, 1.2], vertical_alignment="center")
        h1.subheader(glabel(c, g))
        h2.button(T("book_grade"), icon=":material/event:", type="primary", width="stretch", key=f"bk_{c}",
                  on_click=go, args=(5,), kwargs=dict(book_track=0 if c == "qa" else 1, book_grade=g))
        kicons = [":material/menu_book:", ":material/edit_note:", ":material/replay:", ":material/sports_esports:", ":material/quiz:"]
        k = st.segmented_control("kind", options=list(range(5)), default=cs["kind"], key=f"{c}_kind",
                                 format_func=lambda i: f"{kicons[i]} {T('kinds')[i]}", label_visibility="collapsed")
        if k is not None:
            cs["kind"] = k
        kind = KINDS[cs["kind"]]

        if ss.game and ss.game["c"] == c and ss.game["g"] == g:
            render_game()
        elif kind in ("notes", "books", "review"):
            files = db.list_materials(c, g, kind)
            if not files:
                st.info(T("no_files"), icon=":material/folder_open:")
            for f in files:
                with st.container(border=True):
                    x, y = st.columns([3, 1], vertical_alignment="center")
                    x.markdown(f"**{esc(f['title'])}**  \n{esc(f['description'] or '')}")
                    if ss.user:
                        y.download_button(T("download"), data=db.material_data(f["id"]) or b"", file_name=f["filename"],
                                          mime=f["mime"], key=f"dl{f['id']}", icon=":material/download:", width="stretch")
                    else:
                        y.caption(T("files_login"))
        elif kind == "games":
            cols = st.columns(2)
            for i, (title, desc) in enumerate(T("games")):
                with cols[i].container(border=True):
                    st.markdown(f"#### :material/sports_esports: {title}")
                    st.write(desc)
                    fn = start_words if i == 0 else start_order
                    st.button(T("play"), key=f"g{c}{i}", type="primary", on_click=fn, args=(c, g, title), width="stretch")
        else:
            st.caption(T("tests_note"))
            if not ss.user:
                st.warning(T("test_login"), icon=":material/lock:")
            cols = st.columns(2)
            for i, (title, desc) in enumerate(T("tests")):
                with cols[i % 2].container(border=True):
                    st.markdown(f"#### :material/quiz: {title}")
                    st.write(f"{desc} · **{money(TEST_PRICE)}**")
                    if st.button(T("buy"), key=f"t{c}{i}", disabled=not ss.user, width="stretch"):
                        pid = db.add_purchase(ss.user["id"], c, g, title, TEST_PRICE)
                        start_words(c, g, title, kind="test", n=10, pid=pid)
                        st.rerun()
            st.caption(T("pay_demo"))
    st.markdown(f"<p class='motiv'>{T(c + '_m')}</p>", unsafe_allow_html=True)


def page_general():
    a, b = st.columns([1.4, 1], gap="large", vertical_alignment="center")
    with a:
        st.title(T("gen_h"))
        st.write(T("gen_p"))
    with b:
        p = img("online")
        if p:
            st.image(p, width="stretch")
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
        st.button(T("gen_book"), icon=":material/event:", type="primary", width="stretch",
                  on_click=go, args=(5,), kwargs=dict(book_track=2, book_grade=LEVELS[ss.gen_lvl]))
    st.markdown(f"<p class='motiv'>{T('gen_m')}</p>", unsafe_allow_html=True)


def reset_prog():
    ss.prog = dict(db.EMPTY, days=[])
    if ss.user:
        db.reset_progress(ss.user["id"])


def page_progress():
    st.title(T("pr_h"))
    st.write(T("pr_p"))
    if not ss.user:
        st.info(T("guest_prog"), icon=":material/info:")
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
            st.progress(acc / 100, text=f"{T('sk')[i]} · {num(acc)}%")
        st.markdown(f"#### {T('pr_bdg')}")
        have = badges()
        st.markdown("".join(f"<span class='badge {'on' if i in have else ''}'>{b}</span>" for i, b in enumerate(T("bdg"))), unsafe_allow_html=True)
        tip = T("pr_tip")[0 if P["xp"] == 0 else 1 if r < 1 else 2 if r < 3 else 3]
        st.markdown(f"<p style='font:700 19px Cairo;color:{M};margin-top:14px'>{tip}</p>", unsafe_allow_html=True)
        st.button(T("pr_reset"), on_click=reset_prog, type="tertiary")


def page_booking():
    l, r = st.columns([1, 1.3], gap="large")
    with l.container(border=True):
        st.title(T("bk_h"))
        st.markdown(f"<div style='font:800 52px Cairo;color:{M}'>{money(HOUR_PRICE)}</div>", unsafe_allow_html=True)
        st.write(T("bk_sub"))
        st.markdown(f"<p class='motiv' style='text-align:start'>{T('bk_m')}</p>", unsafe_allow_html=True)
    with r:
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
        st.markdown(f"**{T('f_total')}:** <span style='font:800 24px Cairo;color:{M}'>{money(HOUR_PRICE * hours)}</span>", unsafe_allow_html=True)
        tfmt = lambda h: f"{num(h if h <= 12 else h - 12)}:{num('00')} {T('am') if h < 12 else T('pm')}"
        with st.form("booking", clear_on_submit=True):
            a, b = st.columns(2)
            name = a.text_input(T("f_name"), value=ss.user["name"] if ss.user and ss.user["role"] == "student" else "")
            phone = b.text_input(T("f_phone"))
            grade = st.selectbox(T("f_grade"), gopts, index=gidx, format_func=gfmt)
            c, d = st.columns(2)
            day = c.date_input(T("f_date"), min_value=date.today(), value=date.today())
            tm = d.selectbox(T("f_time"), list(range(9, 22)), format_func=tfmt)
            if st.form_submit_button(T("f_submit"), type="primary", width="stretch"):
                if not name.strip() or not phone.strip():
                    st.error(T("f_err"))
                else:
                    db.add_booking(user_id=ss.user["id"] if ss.user else None, name=name.strip(), phone=phone.strip(),
                                   track=D["ar"]["tracks"][tr], grade=str(gfmt(grade)), lesson_date=day, lesson_time=f"{tm:02d}:00",
                                   hours=hours, amount=HOUR_PRICE * hours)
                    st.success(F("f_ok", n=name, d=day.isoformat(), t=tfmt(tm), p=money(HOUR_PRICE * hours)))


def teacher_code():
    try:
        code = st.secrets.get("TEACHER_CODE")
    except Exception:
        code = None
    code = code or os.environ.get("TEACHER_CODE")
    if not code and db.is_local():
        code = "1234"  # local preview only; on Streamlit Cloud set TEACHER_CODE in Secrets
    return code


def page_account():
    if not ss.user:
        l, r = st.columns(2, gap="large")
        with l.container(border=True):
            st.subheader(f":material/login: {T('acc_login')}")
            with st.form("login"):
                em = st.text_input(T("l_mail"))
                pw = st.text_input(T("l_pass"), type="password")
                if st.form_submit_button(T("l_btn"), type="primary", width="stretch"):
                    u = db.login(em, pw)
                    if u:
                        ss.user = u
                        ss.prog = db.load_progress(u["id"])
                        st.rerun()
                    else:
                        st.error(T("l_bad"))
        with r.container(border=True):
            st.subheader(f":material/person_add: {T('acc_reg')}")
            role = st.segmented_control(T("role"), options=["student", "teacher"], default="student", key="reg_role",
                                        format_func=T) or "student"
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
                    elif role == "teacher" and (not teacher_code() or code != teacher_code()):
                        st.error(T("r_code"))
                    else:
                        u = db.create_user(nm, em, pw, role)
                        if not u:
                            st.error(T("r_exists"))
                        else:
                            # keep guest points earned before signing up
                            guest = ss.prog
                            ss.user = u
                            if guest["xp"]:
                                db.save_progress(u["id"], guest)
                            ss.prog = db.load_progress(u["id"])
                            st.rerun()
        return

    u = ss.user
    st.title(F("hello", n=u["name"]))
    st.write(T("welcome_t" if u["role"] == "teacher" else "welcome_s"))
    if u["role"] != "teacher":
        st.button(T("nav")[4], icon=":material/bar_chart:", on_click=go, args=(4,), type="primary")
        return

    st.header(f":material/dashboard: {T('dash')}")
    n, income, studs = db.purchase_stats()
    m = st.columns(3)
    m[0].metric(T("d_n_tests"), num(n))
    m[1].metric(T("d_income"), money(income))
    m[2].metric(T("d_students"), num(studs))
    tb, tu, tf = st.tabs([T("d_book"), T("d_up"), T("d_files")])
    with tb:
        rows = db.list_bookings()
        if not rows:
            st.info(T("d_none"))
        else:
            stmap = {"new": T("st_new"), "confirmed": T("st_ok"), "done": T("st_done")}
            df = pd.DataFrame([{"id": r["id"], T("f_name"): r["name"], T("f_phone"): r["phone"], T("f_track"): r["track"],
                                T("f_grade"): r["grade"], T("f_date"): r["lesson_date"], T("f_time"): r["lesson_time"],
                                T("f_hours"): r["hours"], T("f_total"): r["amount"], T("d_status"): stmap.get(r["status"], r["status"])} for r in rows])
            ed = st.data_editor(df, hide_index=True, disabled=[c for c in df.columns if c != T("d_status")], width="stretch",
                                column_config={T("d_status"): st.column_config.SelectboxColumn(options=list(stmap.values()), required=True)})
            if st.button(":material/save:", key="savebk"):
                inv = {v: k for k, v in stmap.items()}
                for (_, a), (_, b) in zip(df.iterrows(), ed.iterrows()):
                    if a[T("d_status")] != b[T("d_status")]:
                        db.set_booking_status(int(a["id"]), inv[b[T("d_status")]])
                st.rerun()
    with tu:
        with st.form("upload", clear_on_submit=True):
            a, b, c = st.columns(3)
            cur = a.selectbox(T("d_cur"), ["qa", "ps"], format_func=lambda x: T("cur_" + x))
            grade = b.selectbox(T("grade_pick"), list(range(1, 13)), format_func=num)
            kind = c.selectbox(T("d_kind"), ["notes", "books", "review"], format_func=lambda k: T("kinds")[KINDS.index(k)])
            title = st.text_input(T("d_title"))
            desc = st.text_input(T("d_desc"))
            up = st.file_uploader(T("d_file"), type=["pdf", "png", "jpg", "jpeg", "docx", "doc", "pptx"])
            if st.form_submit_button(T("d_upbtn"), type="primary"):
                if not (title.strip() and up):
                    st.error(T("r_fill"))
                elif up.size > 8 * 1024 * 1024:
                    st.error(T("d_big"))
                else:
                    db.add_material(curriculum=cur, grade=grade, kind=kind, title=title.strip(), description=desc.strip(),
                                    filename=up.name, mime=up.type or "application/octet-stream", data=up.getvalue(), uploaded_by=u["id"])
                    st.success(T("d_upok"))
    with tf:
        files = db.list_materials()
        if not files:
            st.info(T("d_none"))
        for f in files:
            x, y = st.columns([4, 1], vertical_alignment="center")
            x.markdown(f"**{esc(f['title'])}** · {T('cur_' + f['curriculum'])} · {gname(f['grade'])} · {T('kinds')[KINDS.index(f['kind'])]}  \n{esc(f['filename'])}")
            y.button(T("d_del"), key=f"del{f['id']}", on_click=db.delete_material, args=(f["id"],), icon=":material/delete:")


PAGES = [page_home, lambda: page_curriculum("qa"), lambda: page_curriculum("ps"), page_general, page_progress, page_booking, page_account]
st.write("")
PAGES[nav]()
st.divider()
st.caption(T("ft"))
