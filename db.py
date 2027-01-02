"""Database layer — Neon Postgres in production, SQLite locally if no URL is set."""
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import date, datetime, timedelta

import streamlit as st
from sqlalchemy import (Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary,
                        MetaData, String, Table, Text, create_engine, delete,
                        func, insert, inspect, or_, select, text, update)

import content

meta = MetaData()

users = Table("users", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(120), nullable=False),
    Column("email", String(200), nullable=False, unique=True),
    Column("pw_hash", String(300), nullable=False),
    Column("role", String(20), nullable=False, default="student"),
    Column("created_at", DateTime, default=datetime.utcnow),
    Column("track", String(10)),          # qa / ps / gen
    Column("grade", Integer),             # grade 1-12, or level 1-5 for gen
    Column("parent_email", String(200)),
    Column("disabled", Boolean, default=False))   # suspended by the owner; the account and its data stay

progress = Table("progress", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("xp", Integer, default=0), Column("games", Integer, default=0), Column("tests", Integer, default=0),
    Column("vocab_c", Integer, default=0), Column("vocab_t", Integer, default=0),
    Column("sent_c", Integer, default=0), Column("sent_t", Integer, default=0),
    Column("test_c", Integer, default=0), Column("test_t", Integer, default=0),
    Column("badges", String(100), default=""))

activity = Table("activity_days", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("day", Date, primary_key=True))

bookings = Table("bookings", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    Column("name", String(120)), Column("phone", String(40)),
    Column("track", String(40)), Column("grade", String(60)),
    Column("lesson_date", Date), Column("lesson_time", String(20)),
    Column("hours", Integer), Column("amount", Integer),
    Column("status", String(20), default="new"),
    Column("created_at", DateTime, default=datetime.utcnow))

purchases = Table("test_purchases", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE")),
    Column("curriculum", String(10)), Column("grade", Integer),
    Column("test_name", String(200)), Column("amount", Integer),
    Column("score", Integer, nullable=True), Column("total", Integer, nullable=True),
    Column("created_at", DateTime, default=datetime.utcnow))

materials = Table("materials", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("curriculum", String(10)), Column("grade", Integer), Column("kind", String(20)),
    Column("title", String(200)), Column("description", Text),
    Column("filename", String(200)), Column("mime", String(100)),
    Column("data", LargeBinary),
    Column("uploaded_by", Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    Column("created_at", DateTime, default=datetime.utcnow),
    Column("term", Integer, default=1))

games = Table("games", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("curriculum", String(10)), Column("grade", Integer), Column("term", Integer, default=1),
    Column("title", String(200)), Column("gtype", String(10)),   # mcq / order / link
    Column("questions", Text), Column("url", String(500)),
    Column("price", Integer, default=content.GAME_PRICE), Column("active", Boolean, default=True),
    Column("unit", String(120)),                                   # unit / lesson name (optional)
    Column("created_at", DateTime, default=datetime.utcnow))

game_unlocks = Table("game_unlocks", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("game_id", Integer, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True),
    Column("amount", Integer), Column("created_at", DateTime, default=datetime.utcnow))

live = Table("live_lessons", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("title", String(200)), Column("curriculum", String(10)),  # qa / ps / gen / all
    Column("grade", Integer, default=0),                              # 0 = every grade
    Column("starts_at", DateTime), Column("url", String(500)),
    Column("created_at", DateTime, default=datetime.utcnow))

orders = Table("orders", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("txn", String(40), unique=True),            # our TransactionId sent to the gateway
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE")),
    Column("kind", String(10)), Column("item", Text),  # game / test / plan, JSON details
    Column("amount", Integer), Column("status", String(10), default="pending"),
    Column("payment_id", String(60)), Column("login_used", Boolean, default=False),
    Column("created_at", DateTime, default=datetime.utcnow), Column("paid_at", DateTime))

resets = Table("password_resets", meta,
    Column("email", String(200), primary_key=True),
    Column("code_hash", String(300)), Column("expires", DateTime), Column("tries", Integer, default=0))

subs = Table("subscriptions", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("until", DateTime), Column("amount_total", Integer, default=0))

reviews = Table("reviews", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    Column("name", String(120)), Column("text", Text), Column("stars", Integer, default=5),
    Column("approved", Boolean, default=False), Column("created_at", DateTime, default=datetime.utcnow))

invites = Table("teacher_invites", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String(200), nullable=False), Column("code_hash", String(64), nullable=False),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    Column("created_at", DateTime, default=datetime.utcnow), Column("expires", DateTime, nullable=False),
    Column("used_by", Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    Column("used_at", DateTime), Column("revoked_at", DateTime))

attempts = Table("auth_attempts", meta,                            # for limiting guesses
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("kind", String(20), nullable=False), Column("key", String(200), nullable=False),
    Column("ok", Boolean, default=False), Column("at", DateTime, nullable=False),
    Index("ix_auth_attempts_lookup", "kind", "key", "at"))

# columns added after the first release: (table, column, SQL type)
_NEW_COLS = [("users", "disabled", "BOOLEAN DEFAULT FALSE"), ("games", "unit", "VARCHAR(120)"), ("users", "parent_email", "VARCHAR(200)"), ("users", "track", "VARCHAR(10)"), ("users", "grade", "INTEGER"), ("materials", "term", "INTEGER DEFAULT 1")]


def _all_secrets():
    """Flatten st.secrets (sections included) into {lowercase key: value}."""
    out = {}
    def walk(d, prefix=""):
        try:
            items = d.items()
        except Exception:
            return
        for k, v in items:
            if isinstance(v, (str, int, float)):
                out[(prefix + str(k)).lower()] = str(v)
            else:
                walk(v, prefix + str(k) + ".")
    try:
        walk(st.secrets)
    except Exception:
        pass
    return out


def secret(name):
    """A secret by name, case-insensitive, also inside [sections]; then the environment."""
    sec = _all_secrets()
    n = name.lower()
    v = sec.get(n) or next((v for k, v in sec.items() if k.endswith("." + n)), None)
    return str(v or os.environ.get(name) or "").strip()


def on_cloud():
    return str(__file__).startswith("/mount/src") or bool(os.environ.get("STREAMLIT_SHARING_MODE"))


def _url():
    url = secret("DATABASE_URL")
    if "postgres" not in url:  # e.g. saved under another name such as [connections.neon] url = "..."
        url = next((v for v in _all_secrets().values() if re.search(r"postgres(?:ql)?://", v)), url)
    # tolerate what Neon's "Connect" box gives: a `psql '...'` command, extra quotes or spaces
    m = re.search(r"postgres(?:ql)?(?:\+psycopg2)?://[^\s'\"]+", url)
    if m:
        url = m.group(0)
    elif secret("PGHOST") and secret("PGPASSWORD"):  # Neon "Parameters only" format
        from urllib.parse import quote
        url = "postgresql://{}:{}@{}/{}?sslmode=require".format(
            quote(secret("PGUSER"), safe=""), quote(secret("PGPASSWORD"), safe=""),
            secret("PGHOST"), secret("PGDATABASE") or "neondb")
    elif not url.startswith("sqlite"):
        url = "sqlite:///local.db"
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


@st.cache_resource
def engine():
    url = _url()
    kw = {"pool_pre_ping": True}  # Neon suspends idle computes; reconnect transparently
    if url.startswith("postgresql"):
        kw.update(pool_size=5, max_overflow=2, pool_recycle=300)
    eng = create_engine(url, **kw)
    meta.create_all(eng)
    _migrate(eng)
    _seed_games(eng)
    return eng


def _migrate(eng):
    insp = inspect(eng)
    with eng.begin() as c:
        for t, col, typ in _NEW_COLS:
            if col not in {x["name"] for x in insp.get_columns(t)}:
                c.execute(text(f"ALTER TABLE {t} ADD COLUMN {col} {typ}"))


def _seed_rows():
    rows = []
    def add(cur, g, term, lvl):
        b = content.SEED[(lvl, term)]
        rows.append(dict(curriculum=cur, grade=g, term=term, title="اختر الإجابة الصحيحة", gtype="mcq", questions=json.dumps(b["mcq"], ensure_ascii=False)))
        rows.append(dict(curriculum=cur, grade=g, term=term, title="رتّب الجملة", gtype="order", questions=json.dumps(b["order"], ensure_ascii=False)))
    for cur in ("qa", "ps"):
        for g in range(1, 13):
            for term in (1, 2):
                add(cur, g, term, content.level_of(g))
    for lv, lvl in content.GEN_LEVEL.items():
        add("gen", lv, 1, lvl)
    return rows


def _seed_games(eng):
    with eng.begin() as c:
        if c.execute(select(func.count(games.c.id))).scalar():
            return
        now = datetime.utcnow()
        c.execute(insert(games), [dict(r, url=None, price=content.GAME_PRICE, active=True, created_at=now) for r in _seed_rows()])


def is_local():
    return _url().startswith("sqlite")


# ---------- passwords ----------
def hash_pw(pw):
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"pbkdf2${salt}${h}"


def check_pw(pw, stored):
    try:
        _, salt, h = stored.split("$")
    except ValueError:
        return False
    test = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return hmac.compare_digest(test, h)


# ---------- field checks ----------
LIMITS = dict(name=120, email=200, parent_email=200, password=200, phone=40, track=40, grade=60, title=200, unit=120,
              url=500, description=2000)
_EMAIL = re.compile(r"[A-Za-z0-9_%+'-]+(\.[A-Za-z0-9_%+'-]+)*@([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")


def valid_email(s):
    return bool(_EMAIL.fullmatch(s or "")) and len(s) <= LIMITS["email"]


def fits(**fields):
    """True if every text is within its column's length and has no NUL character (Postgres refuses both)."""
    return all(not isinstance(v, str) or (len(v) <= LIMITS.get(k, 10**9) and "\x00" not in v) for k, v in fields.items())


def _check(**fields):
    if not fits(**fields):
        raise ValueError("a field is too long")


# ---------- limiting guesses ----------
class TooMany(Exception):
    """Too many attempts; .minutes = how long to wait."""
    def __init__(self, minutes):
        super().__init__(f"try again in {minutes} minutes")
        self.minutes = minutes


def _attempt(kind, key, limit, minutes):
    """Record one attempt (as failed, until _succeeded is called) or raise TooMany.
    Counts failures since the last success inside the window. Parallel tries are queued per account."""
    key, now = key[:200].replace("\x00", ""), datetime.utcnow()
    mine = (attempts.c.kind == kind) & (attempts.c.key == key)
    with engine().begin() as c:
        if c.dialect.name == "postgresql":
            c.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"{kind}:{key}"))))
        last_ok = c.execute(select(func.max(attempts.c.id)).where(mine, attempts.c.ok.is_(True))).scalar() or 0
        n, first = c.execute(select(func.count(), func.min(attempts.c.at)).where(
            mine, attempts.c.id > last_ok, attempts.c.at > now - timedelta(minutes=minutes))).one()
        if n >= limit:
            raise TooMany(max(1, int(((first + timedelta(minutes=minutes)) - now).total_seconds() // 60) + 1))
        return c.execute(insert(attempts).values(kind=kind, key=key, ok=False, at=now)).inserted_primary_key[0]


def _succeeded(attempt_id):
    with engine().begin() as c:
        c.execute(update(attempts).where(attempts.c.id == attempt_id).values(ok=True))


# ---------- users ----------
def create_user(name, email, pw, role, track=None, grade=None, invite=None):
    """A student, or a teacher holding the owner's invite for this same email. None if refused or already registered."""
    email = email.strip(" ").lower()
    _check(name=name.strip(), email=email, password=pw)
    if not valid_email(email):
        raise ValueError("invalid email")
    if role not in ("student", "teacher") or (role == "teacher" and not invite):
        return None
    with engine().begin() as c:
        inv = None
        if role == "teacher":
            now = datetime.utcnow()
            inv = c.execute(select(invites.c.id).where(
                invites.c.email == email, invites.c.code_hash == _code_hash(invite), invites.c.used_at.is_(None),
                invites.c.revoked_at.is_(None), invites.c.expires > now).with_for_update()).scalar()
            if not inv:
                return None
        if c.execute(select(users.c.id).where(users.c.email == email)).first():
            return None
        uid = c.execute(insert(users).values(name=name.strip(), email=email, pw_hash=hash_pw(pw),
                                             role=role, track=track, grade=grade,
                                             created_at=datetime.utcnow())).inserted_primary_key[0]
        c.execute(insert(progress).values(user_id=uid, xp=0, games=0, tests=0, vocab_c=0, vocab_t=0,
                                          sent_c=0, sent_t=0, test_c=0, test_t=0, badges=""))
        if inv:
            c.execute(update(invites).where(invites.c.id == inv).values(used_by=uid, used_at=datetime.utcnow()))
    return get_user(uid)


def get_user(uid):
    with engine().connect() as c:
        r = c.execute(select(users.c.id, users.c.name, users.c.email, users.c.role, users.c.track, users.c.grade, users.c.parent_email,
                             users.c.disabled).where(users.c.id == uid)).mappings().first()
    return dict(r) if r else None


def login(email, pw):
    """The account, or None. Raises TooMany after 5 wrong tries in 15 minutes. Check ["disabled"] before signing in."""
    email = email.strip().lower()
    a = _attempt("login", email, 5, 15)
    if not fits(email=email, password=pw):
        return None
    with engine().connect() as c:
        r = c.execute(select(users).where(users.c.email == email)).mappings().first()
    if r and check_pw(pw, r["pw_hash"]):
        _succeeded(a)
        return get_user(r["id"])
    return None


def reset_password(email, pw):
    _check(password=pw)
    with engine().begin() as c:
        r = c.execute(update(users).where(users.c.email == email.strip().lower()).values(pw_hash=hash_pw(pw)))
    return r.rowcount > 0


def set_track(uid, track, grade):
    with engine().begin() as c:
        c.execute(update(users).where(users.c.id == uid).values(track=track, grade=grade))
    return get_user(uid)


# ---------- owner and teachers ----------
STAFF = ("teacher", "owner")


def _code_hash(code):
    return hashlib.sha256(code.strip().encode()).hexdigest()   # codes are long and random, so a plain hash is enough


def _need_owner(actor_id):
    """Every owner action checks the role in the database, not in the browser session."""
    u = get_user(actor_id)
    if not u or u["role"] != "owner" or u["disabled"]:
        raise PermissionError("owner only")


def has_owner():
    with engine().connect() as c:
        return c.execute(select(users.c.id).where(users.c.role == "owner")).first() is not None


def can_claim_owner(u):
    """The first owner: the account named in OWNER_EMAIL, holding OWNER_SETUP_CODE (12+ characters), while there is no owner."""
    return bool(u and not u.get("disabled") and len(secret("OWNER_SETUP_CODE")) >= 12
                and u["email"] == secret("OWNER_EMAIL").lower() and not has_owner())


def claim_owner(uid, code):
    u = get_user(uid)
    if not can_claim_owner(u):
        return False
    a = _attempt("owner", u["email"], 5, 15)
    if not hmac.compare_digest(code.strip().encode(), secret("OWNER_SETUP_CODE").encode()):
        return False
    _succeeded(a)
    with engine().begin() as c:
        if c.dialect.name == "postgresql":
            c.execute(select(func.pg_advisory_xact_lock(func.hashtext("claim_owner"))))
        if c.execute(select(users.c.id).where(users.c.role == "owner")).first():
            return False
        c.execute(update(users).where(users.c.id == uid).values(role="owner"))
    return True


def create_invite(actor_id, email, days=7):
    """A one-time code for one email. Only its hash is stored, so the code is shown once."""
    _need_owner(actor_id)
    email = email.strip().lower()
    if not valid_email(email):
        raise ValueError("invalid email")
    code, now = secrets.token_urlsafe(18), datetime.utcnow()
    with engine().begin() as c:
        c.execute(insert(invites).values(email=email, code_hash=_code_hash(code), created_by=actor_id, created_at=now,
                                         expires=now + timedelta(days=days)))
    return code


def list_invites(actor_id):
    _need_owner(actor_id)
    with engine().connect() as c:
        return [dict(r) for r in c.execute(select(invites.c.id, invites.c.email, invites.c.expires).where(
            invites.c.used_at.is_(None), invites.c.revoked_at.is_(None), invites.c.expires > datetime.utcnow())
            .order_by(invites.c.id.desc())).mappings()]


def revoke_invite(actor_id, iid):
    _need_owner(actor_id)
    with engine().begin() as c:
        c.execute(update(invites).where(invites.c.id == iid, invites.c.used_at.is_(None)).values(revoked_at=datetime.utcnow()))


def list_staff(actor_id):
    _need_owner(actor_id)
    with engine().connect() as c:
        return [dict(r) for r in c.execute(select(users.c.id, users.c.name, users.c.email, users.c.role, users.c.disabled)
                                           .where(users.c.role.in_(STAFF)).order_by(users.c.role, users.c.id)).mappings()]


def set_disabled(actor_id, uid, off):
    _need_owner(actor_id)
    if actor_id == uid:
        raise PermissionError("the owner cannot suspend their own account")
    with engine().begin() as c:
        c.execute(update(users).where(users.c.id == uid, users.c.role == "teacher").values(disabled=bool(off)))


def issue_reset_code(actor_id, email):
    """A one-time code, valid 24 hours, that the owner hands to one account holder. None if the email is unknown."""
    _need_owner(actor_id)
    email = email.strip().lower()
    with engine().begin() as c:
        if not c.execute(select(users.c.id).where(users.c.email == email)).first():
            return None
        code = secrets.token_hex(5)
        _store_reset(c, email, code, timedelta(hours=24))
    return code


# ---------- progress ----------
EMPTY = dict(xp=0, games=0, tests=0, vocab_c=0, vocab_t=0, sent_c=0, sent_t=0, test_c=0, test_t=0, badges="")


_COUNTS = [k for k in EMPTY if k != "badges"]


def _badges(s):
    return {b for b in (s or "").split(",") if b}


def load_progress(uid):
    """Totals, plus "base": what the database held when they were read (save_progress adds only the difference)."""
    with engine().connect() as c:
        r = c.execute(select(progress).where(progress.c.user_id == uid)).mappings().first()
        days = [d for (d,) in c.execute(select(activity.c.day).where(activity.c.user_id == uid))]
    p = dict(EMPTY)
    if r:
        p.update({k: r[k] if r[k] is not None else EMPTY[k] for k in EMPTY})
    p["base"] = {k: p[k] for k in EMPTY}
    p["days"] = [d.isoformat() if hasattr(d, "isoformat") else str(d) for d in days]
    return p


def save_progress(uid, p):
    """Add what this device earned since its last load/save, so two devices never overwrite each other.
    Returns the merged totals (with a new "base") for the caller to keep."""
    base = p.get("base") or EMPTY
    with engine().begin() as c:
        row = c.execute(select(progress).where(progress.c.user_id == uid).with_for_update()).mappings().first()
        if not row:
            c.execute(insert(progress).values(user_id=uid, **EMPTY))
            row = EMPTY
        vals = {k: (row[k] or 0) + p[k] - base[k] for k in _COUNTS}
        vals["badges"] = ",".join(sorted(_badges(row["badges"]) | (_badges(p["badges"]) - _badges(base["badges"])), key=int))
        c.execute(update(progress).where(progress.c.user_id == uid).values(**vals))
        today = date.today()
        if not c.execute(select(activity.c.day).where(activity.c.user_id == uid, activity.c.day == today)).first():
            c.execute(insert(activity).values(user_id=uid, day=today))
    return dict(vals, base=dict(vals))


def reset_progress(uid):
    with engine().begin() as c:
        c.execute(update(progress).where(progress.c.user_id == uid).values(**EMPTY))
        c.execute(delete(activity).where(activity.c.user_id == uid))


def streak(days):
    s, d, have = 0, date.today(), set(days)
    while d.isoformat() in have:
        s += 1
        d -= timedelta(days=1)
    return s


# ---------- bookings ----------
def add_booking(**kw):
    _check(**kw)
    with engine().begin() as c:
        c.execute(insert(bookings).values(created_at=datetime.utcnow(), status="new", **kw))


def list_bookings():
    with engine().connect() as c:
        return [dict(r) for r in c.execute(select(bookings).order_by(bookings.c.lesson_date.desc())).mappings()]


def set_booking_status(bid, status):
    with engine().begin() as c:
        c.execute(update(bookings).where(bookings.c.id == bid).values(status=status))


# ---------- test purchases ----------
def add_purchase(uid, cur, grade, name, amount):
    with engine().begin() as c:
        return c.execute(insert(purchases).values(user_id=uid, curriculum=cur, grade=grade, test_name=name,
                                                  amount=amount, created_at=datetime.utcnow())).inserted_primary_key[0]


def finish_purchase(pid, score, total):
    with engine().begin() as c:
        c.execute(update(purchases).where(purchases.c.id == pid).values(score=score, total=total))


def purchase_stats():
    with engine().connect() as c:
        n, s = c.execute(select(func.count(purchases.c.id), func.coalesce(func.sum(purchases.c.amount), 0))).first()
        gn, gs = c.execute(select(func.count(), func.coalesce(func.sum(game_unlocks.c.amount), 0)).select_from(game_unlocks)).first()
        pn, ps_ = c.execute(select(func.count(), func.coalesce(func.sum(orders.c.amount), 0)).select_from(orders)
                            .where(orders.c.kind == "plan", orders.c.status == "paid")).first()
        u = c.execute(select(func.count(users.c.id)).where(users.c.role == "student")).scalar()
    return n + gn + pn, s + gs + ps_, u


# ---------- materials ----------
def add_material(**kw):
    _check(**kw)
    stem, dot, ext = kw["filename"].replace("\x00", "").rpartition(".")
    kw["filename"] = (stem[:180] + dot + ext[:15]) if dot else ext[:200]
    kw["mime"] = kw["mime"][:100]
    with engine().begin() as c:
        c.execute(insert(materials).values(created_at=datetime.utcnow(), **kw))


def list_materials(cur=None, grade=None, kind=None, term=None):
    cols = [materials.c.id, materials.c.curriculum, materials.c.grade, materials.c.kind, materials.c.title,
            materials.c.description, materials.c.filename, materials.c.mime, materials.c.created_at, materials.c.term,
            materials.c.uploaded_by]
    q = select(*cols)
    if cur:
        q = q.where(materials.c.curriculum == cur)
    if grade:
        q = q.where(materials.c.grade == grade)
    if kind:
        q = q.where(materials.c.kind == kind)
    if term:
        q = q.where(or_(materials.c.term == term, materials.c.term.is_(None)) if term == 1 else materials.c.term == term)
    with engine().connect() as c:
        return [dict(r) for r in c.execute(q.order_by(materials.c.created_at.desc())).mappings()]


def material_data(mid):
    with engine().connect() as c:
        return c.execute(select(materials.c.data).where(materials.c.id == mid)).scalar()


def can_delete_material(u, uploaded_by):
    """The owner: any file. A teacher: their own uploads (any file until the site has an owner, as before)."""
    return bool(u and not u["disabled"] and (u["role"] == "owner" or (
        u["role"] == "teacher" and (uploaded_by == u["id"] or not has_owner()))))


def delete_material(mid, actor_id):
    with engine().begin() as c:
        by = c.execute(select(materials.c.uploaded_by).where(materials.c.id == mid)).scalar()
        if not can_delete_material(get_user(actor_id), by):
            raise PermissionError("not your file")
        c.execute(delete(materials).where(materials.c.id == mid))


# ---------- games ----------
def _game(r):
    g = dict(r)
    g["questions"] = json.loads(g["questions"] or "[]")
    return g


def list_games(cur, grade, term, only_active=True):
    q = select(games).where(games.c.curriculum == cur, games.c.grade == grade, games.c.term == term)
    if only_active:
        q = q.where(games.c.active.is_(True))
    with engine().connect() as c:
        return [_game(r) for r in c.execute(q.order_by(games.c.unit, games.c.id)).mappings()]


def save_game(gid, **kw):
    _check(**{k: v for k, v in kw.items() if k != "grade"})
    kw["questions"] = json.dumps(kw.get("questions") or [], ensure_ascii=False)
    with engine().begin() as c:
        if gid:
            c.execute(update(games).where(games.c.id == gid).values(**kw))
            return gid
        return c.execute(insert(games).values(created_at=datetime.utcnow(), **kw)).inserted_primary_key[0]


def delete_game(gid):
    """Deletes a game nobody bought. A bought game is only hidden, so no purchase record is ever lost. True if deleted."""
    with engine().begin() as c:
        c.execute(select(games.c.id).where(games.c.id == gid).with_for_update())
        if c.execute(select(game_unlocks.c.user_id).where(game_unlocks.c.game_id == gid)).first():
            c.execute(update(games).where(games.c.id == gid).values(active=False))
            return False
        c.execute(delete(games).where(games.c.id == gid))
    return True


def unlocked_games(uid):
    with engine().connect() as c:
        return {g for (g,) in c.execute(select(game_unlocks.c.game_id).where(game_unlocks.c.user_id == uid))}


def unlock_game(uid, gid, amount):
    with engine().begin() as c:
        if not c.execute(select(game_unlocks.c.game_id).where(game_unlocks.c.user_id == uid, game_unlocks.c.game_id == gid)).first():
            c.execute(insert(game_unlocks).values(user_id=uid, game_id=gid, amount=amount, created_at=datetime.utcnow()))


# ---------- live lessons ----------
def add_live(**kw):
    _check(**{k: v for k, v in kw.items() if k != "grade"})
    with engine().begin() as c:
        c.execute(insert(live).values(created_at=datetime.utcnow(), **kw))


def list_live(after, cur=None, grade=None):
    q = select(live).where(live.c.starts_at >= after)
    if cur:
        q = q.where(live.c.curriculum.in_([cur, "all"]), live.c.grade.in_([0, grade or 0]))
    with engine().connect() as c:
        return [dict(r) for r in c.execute(q.order_by(live.c.starts_at)).mappings()]


def delete_live(lid):
    with engine().begin() as c:
        c.execute(delete(live).where(live.c.id == lid))


# ---------- online payment orders ----------
def add_order(user_id, kind, item, amount):
    txn = secrets.token_hex(16)
    with engine().begin() as c:
        c.execute(insert(orders).values(txn=txn, user_id=user_id, kind=kind, item=json.dumps(item, ensure_ascii=False),
                                        amount=amount, status="pending", login_used=False, created_at=datetime.utcnow()))
    return txn


def get_order(txn):
    with engine().connect() as c:
        r = c.execute(select(orders).where(orders.c.txn == txn)).mappings().first()
    if not r:
        return None
    o = dict(r)
    o["item"] = json.loads(o["item"] or "{}")
    return o


def mark_paid(txn, payment_id):
    """Marks an order paid once; returns True only the first time."""
    with engine().begin() as c:
        r = c.execute(update(orders).where(orders.c.txn == txn, orders.c.status == "pending")
                      .values(status="paid", payment_id=str(payment_id), paid_at=datetime.utcnow()))
    return r.rowcount > 0


def use_login(txn):
    with engine().begin() as c:
        r = c.execute(update(orders).where(orders.c.txn == txn, orders.c.login_used.is_(False)).values(login_used=True))
    return r.rowcount > 0


def open_tests(uid, cur, grade):
    """Paid tests not taken yet: {test_name: purchase_id}."""
    with engine().connect() as c:
        rows = c.execute(select(purchases.c.id, purchases.c.test_name).where(
            purchases.c.user_id == uid, purchases.c.curriculum == cur, purchases.c.grade == grade, purchases.c.score.is_(None)))
        return {n: i for i, n in rows}


# ---------- password reset codes ----------
def new_reset_code(email):
    """Returns a 6-digit code for a registered email (None if unknown or asked again within a minute).
    Raises TooMany after 5 requests in a day, for known and unknown emails alike."""
    email = email.strip().lower()
    now = datetime.utcnow()
    _attempt("reset_send", email, 5, 24 * 60)
    with engine().begin() as c:
        if not c.execute(select(users.c.id).where(users.c.email == email)).first():
            return None
        old = c.execute(select(resets).where(resets.c.email == email)).mappings().first()
        if old and old["expires"] and timedelta(minutes=14) < old["expires"] - now <= timedelta(minutes=15):
            return None
        code = f"{secrets.randbelow(10**6):06d}"
        _store_reset(c, email, code, timedelta(minutes=15))
    return code


def _store_reset(c, email, code, valid_for):
    c.execute(delete(resets).where(resets.c.email == email))
    c.execute(insert(resets).values(email=email, code_hash=hash_pw(code), expires=datetime.utcnow() + valid_for, tries=0))


def check_reset_code(email, code):
    """Raises TooMany after 10 wrong codes in a day, however many new codes were requested."""
    email = email.strip().lower()
    a = _attempt("reset", email, 10, 24 * 60)
    with engine().begin() as c:
        r = c.execute(select(resets).where(resets.c.email == email)).mappings().first()
        if not r or r["expires"] < datetime.utcnow() or r["tries"] >= 5:
            return False
        if check_pw(code.strip(), r["code_hash"]):
            c.execute(delete(resets).where(resets.c.email == email))
            c.execute(update(attempts).where(attempts.c.id == a).values(ok=True))
            c.execute(insert(attempts).values(kind="login", key=email, ok=True, at=datetime.utcnow()))   # lifts a login lock
            return True
        c.execute(update(resets).where(resets.c.email == email).values(tries=r["tries"] + 1))
    return False


# ---------- leaderboard ----------
def leaderboard(track, grade, limit=10):
    q = (select(users.c.id, users.c.name, progress.c.xp).join(progress, progress.c.user_id == users.c.id)
         .where(users.c.role == "student", users.c.track == track, users.c.grade == grade, progress.c.xp > 0)
         .order_by(progress.c.xp.desc(), users.c.id).limit(limit))
    with engine().connect() as c:
        return [dict(r) for r in c.execute(q).mappings()]


# ---------- parents' weekly report ----------
def set_parent_email(uid, email):
    email = (email or "").strip(" ").lower()
    if email and not valid_email(email):
        raise ValueError("invalid email")
    with engine().begin() as c:
        c.execute(update(users).where(users.c.id == uid).values(parent_email=email or None))
    return get_user(uid)


def weekly_summaries(since):
    """One dict per student who has a parent email."""
    out = []
    with engine().connect() as c:
        studs = c.execute(select(users.c.id, users.c.name, users.c.parent_email, users.c.track, users.c.grade)
                          .where(users.c.role == "student", users.c.parent_email.is_not(None))).mappings().all()
        for u in studs:
            p = c.execute(select(progress).where(progress.c.user_id == u["id"])).mappings().first() or {}
            days = c.execute(select(func.count()).select_from(activity).where(activity.c.user_id == u["id"], activity.c.day >= since.date())).scalar()
            tests = [dict(r) for r in c.execute(select(purchases.c.test_name, purchases.c.score, purchases.c.total).where(
                purchases.c.user_id == u["id"], purchases.c.created_at >= since, purchases.c.score.is_not(None))).mappings()]
            out.append(dict(u, xp=p.get("xp", 0), games=p.get("games", 0), days=days, tests=tests))
    return out


# ---------- monthly plan ----------
def plan_until(uid):
    with engine().connect() as c:
        u = c.execute(select(subs.c.until).where(subs.c.user_id == uid)).scalar()
    return u if u and u > datetime.utcnow() else None


def add_plan(uid, amount, days=30):
    now = datetime.utcnow()
    with engine().begin() as c:
        r = c.execute(select(subs).where(subs.c.user_id == uid)).mappings().first()
        start = r["until"] if r and r["until"] and r["until"] > now else now
        if r:
            c.execute(update(subs).where(subs.c.user_id == uid).values(until=start + timedelta(days=days), amount_total=(r["amount_total"] or 0) + amount))
        else:
            c.execute(insert(subs).values(user_id=uid, until=start + timedelta(days=days), amount_total=amount))


# ---------- student reviews ----------
def add_review(user_id, name, text_, stars):
    with engine().begin() as c:
        c.execute(insert(reviews).values(user_id=user_id, name=name, text=text_, stars=stars, approved=False, created_at=datetime.utcnow()))


def list_reviews(approved=None, limit=None):
    q = select(reviews).order_by(reviews.c.created_at.desc())
    if approved is not None:
        q = q.where(reviews.c.approved.is_(approved))
    if limit:
        q = q.limit(limit)
    with engine().connect() as c:
        return [dict(r) for r in c.execute(q).mappings()]


def set_review(rid, approved):
    with engine().begin() as c:
        c.execute(update(reviews).where(reviews.c.id == rid).values(approved=approved))


def delete_review(rid):
    with engine().begin() as c:
        c.execute(delete(reviews).where(reviews.c.id == rid))
