"""Database layer — Neon Postgres in production, SQLite locally if no URL is set."""
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

import streamlit as st
from sqlalchemy import (Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary,
                        MetaData, String, Table, Text, case, create_engine, delete,
                        func, insert, inspect, or_, select, text, update)

import content
import questions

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
    Column("created_at", DateTime, default=datetime.utcnow),
    Column("mode", String(10)))           # live / sandbox / demo; empty = recorded before payments were told apart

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
    Column("src", String(40)),                                     # which ready-made game it came from
    Column("created_at", DateTime, default=datetime.utcnow))

game_unlocks = Table("game_unlocks", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("game_id", Integer, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True),
    Column("amount", Integer), Column("created_at", DateTime, default=datetime.utcnow),
    Column("mode", String(10)))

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
    Column("created_at", DateTime, default=datetime.utcnow), Column("paid_at", DateTime),
    # status: pending / paid / canceled / failed / refunded / review (paid, but a person must look at it)
    Column("mode", String(10)), Column("pay_url", Text), Column("checked_at", DateTime),
    Column("delivered_at", DateTime), Column("note", String(200)))

resets = Table("password_resets", meta,
    Column("email", String(200), primary_key=True),
    Column("code_hash", String(300)), Column("expires", DateTime), Column("tries", Integer, default=0))

subs = Table("subscriptions", meta,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("until", DateTime), Column("amount_total", Integer, default=0), Column("mode", String(10)))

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

tries = Table("test_attempts", meta,                               # one try for each bought test, kept question by question
    Column("purchase_id", Integer, ForeignKey("test_purchases.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("items", Text, nullable=False), Column("done", Integer, default=0), Column("score", Integer, default=0),
    Column("started_at", DateTime), Column("finished_at", DateTime))

answers = Table("answers", meta,                                   # every answer: what each student knows, and fair points
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False), Column("at", DateTime, nullable=False),
    Column("kind", String(10)), Column("skill", String(20)), Column("rule", String(30)),   # kind: game / test / speak
    Column("game_id", Integer), Column("purchase_id", Integer),
    Column("curriculum", String(10)), Column("grade", Integer), Column("term", Integer),
    Column("q", String(300)), Column("given", String(300)), Column("ok", Boolean), Column("xp", Integer, default=0),
    Index("ix_answers_user_at", "user_id", "at"), Index("ix_answers_class_at", "curriculum", "grade", "at"))

sessions = Table("sessions", meta,                                 # one row per signed-in device
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("created_at", DateTime), Column("expires", DateTime, nullable=False))

# columns added after the first release: (table, column, SQL type)
_NEW_COLS = [("games", "src", "VARCHAR(40)"), ("test_purchases", "mode", "VARCHAR(10)"), ("game_unlocks", "mode", "VARCHAR(10)"), ("subscriptions", "mode", "VARCHAR(10)"),
             ("orders", "mode", "VARCHAR(10)"), ("orders", "pay_url", "TEXT"), ("orders", "checked_at", "TIMESTAMP"),
             ("orders", "delivered_at", "TIMESTAMP"), ("orders", "note", "VARCHAR(200)"),
             ("users", "disabled", "BOOLEAN DEFAULT FALSE"), ("games", "unit", "VARCHAR(120)"), ("users", "parent_email", "VARCHAR(200)"), ("users", "track", "VARCHAR(10)"), ("users", "grade", "INTEGER"), ("materials", "term", "INTEGER DEFAULT 1")]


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
                c.execute(text(f"ALTER TABLE {t} ADD COLUMN {'IF NOT EXISTS ' if c.dialect.name == 'postgresql' else ''}{col} {typ}"))


def _seed_games(eng):
    with eng.begin() as c:
        if c.execute(select(func.count(games.c.id))).scalar():
            return
        _add_starters(c, questions.starter_games())


def _add_starters(c, rows):
    now = datetime.utcnow()
    if rows:
        c.execute(insert(games), [dict(r, questions=json.dumps(r["questions"], ensure_ascii=False), url=None, price=content.GAME_PRICE,
                                       active=True, created_at=now) for r in rows])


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
    """Also signs the account out everywhere: whoever knew the old password is out."""
    _check(password=pw)
    with engine().begin() as c:
        uid = c.execute(select(users.c.id).where(users.c.email == email.strip().lower())).scalar()
        if not uid:
            return False
        c.execute(update(users).where(users.c.id == uid).values(pw_hash=hash_pw(pw)))
        c.execute(delete(sessions).where(sessions.c.user_id == uid))
    return True


def change_password(uid, old, new):
    """For someone already signed in. Wrong guesses count towards the same limit as logging in."""
    u = get_user(uid)
    return bool(u and login(u["email"], old) and reset_password(u["email"], new))


# ---------- signed-in devices ----------
def new_session(uid, hours=24 * 30):
    """A random token for this device's cookie. The database keeps only its hash, so a copy of the database opens no account."""
    token, now = secrets.token_urlsafe(32), datetime.utcnow()
    with engine().begin() as c:
        c.execute(delete(sessions).where(sessions.c.user_id == uid, sessions.c.expires < now))
        c.execute(insert(sessions).values(token_hash=_code_hash(token), user_id=uid, created_at=now, expires=now + timedelta(hours=hours)))
    return token


def session_user(token):
    """The account this token opens now, or None if it ended, expired, or the account is suspended."""
    if not isinstance(token, str) or not 0 < len(token) <= 100:
        return None
    with engine().connect() as c:
        uid = c.execute(select(sessions.c.user_id).where(sessions.c.token_hash == _code_hash(token),
                                                         sessions.c.expires > datetime.utcnow())).scalar()
    u = get_user(uid) if uid else None
    return u if u and not u["disabled"] else None


def end_session(token):
    with engine().begin() as c:
        c.execute(delete(sessions).where(sessions.c.token_hash == _code_hash(token or "")))


def end_all_sessions(uid):
    with engine().begin() as c:
        c.execute(delete(sessions).where(sessions.c.user_id == uid))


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
    with engine().begin() as c:
        return _merge_progress(c, uid, p)


def _merge_progress(c, uid, p):
    base = p.get("base") or EMPTY
    row = c.execute(select(progress).where(progress.c.user_id == uid).with_for_update()).mappings().first()
    if not row:
        c.execute(insert(progress).values(user_id=uid, **EMPTY))
        row = EMPTY
    vals = {k: (row[k] or 0) + p[k] - base[k] for k in _COUNTS}
    vals["badges"] = ",".join(sorted(_badges(row["badges"]) | (_badges(p["badges"]) - _badges(base["badges"])), key=int))
    c.execute(update(progress).where(progress.c.user_id == uid).values(**vals))
    day = today()
    if not c.execute(select(activity.c.day).where(activity.c.user_id == uid, activity.c.day == day)).first():
        c.execute(insert(activity).values(user_id=uid, day=day))
    return dict(vals, base=dict(vals))


# ---------- answers ----------
def today():
    """The students' day (Doha), not the server's."""
    return (datetime.utcnow() + timedelta(hours=3)).date()


def _day_start():
    return datetime.combine(today(), datetime.min.time()) - timedelta(hours=3)


def start_attempt(uid, pid, items):
    """The saved questions of a bought test (None if it has none yet and none were given). Opening it again continues it: same questions, same score, no second try."""
    with engine().begin() as c:
        owner = c.execute(select(purchases.c.user_id).where(purchases.c.id == pid).with_for_update()).scalar()
        if owner != uid:
            raise PermissionError("not your test")
        r = c.execute(select(tries).where(tries.c.purchase_id == pid)).mappings().first()
        if not r and not items:
            return None
        if not r:
            c.execute(insert(tries).values(purchase_id=pid, user_id=uid, items=json.dumps(items, ensure_ascii=False), done=0, score=0,
                                           started_at=datetime.utcnow()))
            return dict(items=items, done=0, score=0)
    return dict(items=json.loads(r["items"]), done=r["done"], score=r["score"])


def save_answer(uid, p, entry, cap=None, pid=None):
    """Saves one answer, its points and the progress together. entry: kind, skill, q, given, ok, xp and where it was.
    cap: the most points this game (or speaking practice) gives in a day. pid: the bought test it belongs to.
    Returns (points given, merged progress), or None if that test question was already answered on another screen."""
    with engine().begin() as c:
        if pid:
            r = c.execute(select(tries).where(tries.c.purchase_id == pid, tries.c.user_id == uid).with_for_update()).mappings().first()
            if not r or r["done"] != entry["i"]:
                return None
            done, score = r["done"] + 1, r["score"] + bool(entry["ok"])
            total = len(json.loads(r["items"]))
            c.execute(update(tries).where(tries.c.purchase_id == pid).values(done=done, score=score,
                                                                            finished_at=datetime.utcnow() if done == total else None))
            if done == total:
                c.execute(update(purchases).where(purchases.c.id == pid).values(score=score, total=total))
        xp = entry["xp"]
        if cap is not None:
            c.execute(select(progress.c.user_id).where(progress.c.user_id == uid).with_for_update())     # one answer at a time per student
            got = c.execute(select(func.coalesce(func.sum(answers.c.xp), 0)).where(
                answers.c.user_id == uid, answers.c.kind == entry["kind"], answers.c.at >= _day_start(),
                answers.c.game_id == entry["game_id"] if entry.get("game_id") else answers.c.game_id.is_(None))).scalar()
            xp = max(0, min(xp, cap - got))
        c.execute(insert(answers).values(user_id=uid, at=datetime.utcnow(), purchase_id=pid, xp=xp,
                                         **{k: entry.get(k) for k in ("kind", "skill", "rule", "game_id", "curriculum", "grade", "term", "ok")},
                                         q=(entry.get("q") or "")[:300], given=(entry.get("given") or "")[:300]))
        p["xp"] += xp
        return xp, _merge_progress(c, uid, p)


def test_review(uid, pid):
    """A finished test's answers, for its owner."""
    with engine().connect() as c:
        r = c.execute(select(tries).where(tries.c.purchase_id == pid, tries.c.user_id == uid)).mappings().first()
        given = [g for (g,) in c.execute(select(answers.c.given).where(answers.c.purchase_id == pid, answers.c.user_id == uid).order_by(answers.c.id))]
    return [dict(it, given=g) for it, g in zip(json.loads(r["items"]), given)] if r else []


def reset_progress(uid):
    with engine().begin() as c:
        c.execute(update(progress).where(progress.c.user_id == uid).values(**EMPTY))
        c.execute(delete(activity).where(activity.c.user_id == uid))


def streak(days):
    s, d, have = 0, today(), set(days)
    while d.isoformat() in have:
        s += 1
        d -= timedelta(days=1)
    return s


# ---------- bookings ----------
def add_booking(**kw):
    _check(**kw)
    with engine().begin() as c:
        c.execute(insert(bookings).values(created_at=datetime.utcnow(), status="new", **kw))


BOOK_LIMIT = 5            # requests one person may have waiting


def clean_phone(s):
    """Digits only, Arabic numerals included; None if it cannot be a phone number."""
    s = "".join(str(int(ch)) for ch in s or "" if ch.isdecimal())
    s = s[2:] if s.startswith("00") else s
    return s if 8 <= len(s) <= 15 else None


def request_booking(uid, name, phone, track, grade, day, hour, hours, price):
    """Records a lesson request. Says why not: phone / past / same (already asked for) / many."""
    num = clean_phone(phone)
    if not num:
        return "phone"
    if datetime.combine(day, datetime.min.time()) + timedelta(hours=hour) <= datetime.utcnow() + timedelta(hours=3):
        return "past"
    _check(name=name, phone=phone)
    with engine().begin() as c:
        _lock(c, "bookings")
        who = bookings.c.user_id == uid if uid else bookings.c.phone.in_([phone, num, "+" + num])
        mine = c.execute(select(bookings.c.lesson_date, bookings.c.lesson_time, bookings.c.status)
                         .where(who, bookings.c.status.in_(["new", "confirmed"]), bookings.c.lesson_date >= today())).all()
        if any(d == day and t == f"{hour:02d}:00" for d, t, _ in mine):
            return "same"
        hour_ago = datetime.utcnow() - timedelta(hours=1)
        if sum(s == "new" for *_, s in mine) >= BOOK_LIMIT or not uid and c.execute(select(func.count()).select_from(bookings).where(
                bookings.c.user_id.is_(None), bookings.c.created_at > hour_ago)).scalar() >= 30:    # visitors together
            return "many"
        c.execute(insert(bookings).values(user_id=uid, name=name, phone=num, track=track, grade=grade, lesson_date=day, lesson_time=f"{hour:02d}:00",
                                          hours=hours, amount=price * hours, status="new", created_at=datetime.utcnow()))
    return "ok"


def my_bookings(uid):
    with engine().connect() as c:
        return [dict(r) for r in c.execute(select(bookings).where(bookings.c.user_id == uid).order_by(
            bookings.c.lesson_date.desc(), bookings.c.lesson_time.desc()).limit(20)).mappings()]


def cancel_booking(uid, bid):
    """A student may withdraw a request the teacher has not confirmed yet. The record stays."""
    with engine().begin() as c:
        return c.execute(update(bookings).where(bookings.c.id == bid, bookings.c.user_id == uid, bookings.c.status == "new")
                         .values(status="canceled")).rowcount == 1


def clashes(rows):
    """Ids of open requests whose hours overlap a confirmed lesson."""
    span = lambda r: (r["lesson_date"], int((r["lesson_time"] or "0").split(":")[0]), int((r["lesson_time"] or "0").split(":")[0]) + (r["hours"] or 1))
    live = [(r, *span(r)) for r in rows if r["status"] in ("new", "confirmed")]
    return {r["id"] for r, d, a, b in live for o, d2, a2, b2 in live
            if o["status"] == "confirmed" and o["id"] != r["id"] and d == d2 and a < b2 and a2 < b}


def list_bookings():
    with engine().connect() as c:
        return [dict(r) for r in c.execute(select(bookings).order_by(bookings.c.lesson_date.desc())).mappings()]


def set_booking_status(bid, status):
    with engine().begin() as c:
        c.execute(update(bookings).where(bookings.c.id == bid).values(status=status))


# ---------- test purchases ----------
def _pay_mode():
    import payments
    return payments.mode()


def _counts(col):
    """Once real payments are on, what was "bought" in sandbox or demo mode stays on record but opens nothing."""
    return or_(col.is_(None), col == "live") if _pay_mode() == "live" else text("1=1")


def _add_purchase(c, uid, cur, grade, name, amount, mode):
    return c.execute(insert(purchases).values(user_id=uid, curriculum=cur, grade=grade, test_name=name, amount=amount, mode=mode,
                                              created_at=datetime.utcnow())).inserted_primary_key[0]


def add_purchase(uid, cur, grade, name, amount):
    """A test opened by the monthly plan (amount 0). Paid tests are delivered by settle_order."""
    with engine().begin() as c:
        return _add_purchase(c, uid, cur, grade, name, amount, _pay_mode())


def sales_stats():
    """Income counts real, confirmed payments only. Everything else is reported apart."""
    with engine().connect() as c:
        n, s = c.execute(select(func.count(), func.coalesce(func.sum(orders.c.amount), 0)).where(
            orders.c.status == "paid", orders.c.mode == "live")).one()
        trial = 0
        for t, extra in ((purchases, purchases.c.amount > 0), (game_unlocks, text("1=1")), (subs, text("1=1"))):
            trial += c.execute(select(func.count()).select_from(t).where(or_(t.c.mode.is_(None), t.c.mode != "live"), extra)).scalar()
        u = c.execute(select(func.count(users.c.id)).where(users.c.role == "student")).scalar()
    return dict(sales=n, income=s, trial=trial, students=u)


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


def list_games(cur, grade, term, only_active=True, owned=()):
    """owned: games this student bought; they stay playable after the teacher hides them."""
    q = select(games).where(games.c.curriculum == cur, games.c.grade == grade, games.c.term == term)
    if only_active:
        q = q.where(or_(games.c.active.is_(True), games.c.id.in_(list(owned))))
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
        ordered = any(json.loads(i or "{}").get("gid") == gid for (i,) in c.execute(
            select(orders.c.item).where(orders.c.kind == "game", orders.c.status.in_(("pending", "paid", "review")))))
        if ordered or c.execute(select(game_unlocks.c.user_id).where(game_unlocks.c.game_id == gid)).first():
            c.execute(update(games).where(games.c.id == gid).values(active=False))
            return False
        c.execute(delete(games).where(games.c.id == gid))
    return True


def _first_release(g):
    """True if this is one of the 12 sets repeated across all grades in the first release, never edited by a teacher."""
    lvl = content.GEN_LEVEL.get(g["grade"]) if g["curriculum"] == "gen" else content.level_of(g["grade"])
    return not g["src"] and g["gtype"] in ("mcq", "order") and g["questions"] == content.SEED[(lvl, g["term"] or 1)][g["gtype"]]


def starters_waiting():
    """(ready-made games not added yet, untouched first-release games still shown) as lists."""
    with engine().connect() as c:
        have = [_game(r) for r in c.execute(select(games)).mappings()]
    srcs = {g["src"] for g in have}
    return [r for r in questions.starter_games() if r["src"] not in srcs], [g for g in have if g["active"] and _first_release(g)]


def add_starters(actor_id):
    """Adds the new ready-made games and hides the untouched old ones. Nothing is deleted, and edited games aren't touched."""
    u = get_user(actor_id)
    if not u or u["disabled"] or not (u["role"] == "owner" or (u["role"] == "teacher" and not has_owner())):
        raise PermissionError("owner only")
    with engine().begin() as c:
        _lock(c, "starters")
        new, old = starters_waiting()
        _add_starters(c, new)
        if old:
            c.execute(update(games).where(games.c.id.in_([g["id"] for g in old])).values(active=False))
    return len(new), len(old)


def test_pool(cur, grade, term):
    """Questions for this class's tests: the teacher's own first, then the site's bank. The repeated first-release sets are left out.
    Where a bank game was added to the site, the teacher's version of it counts, so a removed question never returns."""
    here = list_games(cur, grade, term, only_active=False)
    rows = [q for g in here if g["active"] and g["gtype"] == "mcq" and not g["src"] and not _first_release(g) for q in g["questions"]]
    added = {(g["src"] or "").rpartition(":")[2] for g in here if g["src"]}
    rows += [q for g in here if g["active"] and g["gtype"] == "mcq" and g["src"] for q in g["questions"]]
    rows += [q for q in questions.get(cur, grade, term)["mcq"] if ("grammar" if q["skill"] == "grammar" else "words") not in added]
    seen, out = set(), []
    for q in rows:
        k = " ".join(q["q"].lower().split())
        if k not in seen:
            seen.add(k)
            out.append(q)
    return out


def unlocked_games(uid):
    with engine().connect() as c:
        return {g for (g,) in c.execute(select(game_unlocks.c.game_id).where(game_unlocks.c.user_id == uid, _counts(game_unlocks.c.mode)))}


def unlock_game(uid, gid, amount, mode=None):
    with engine().begin() as c:
        _unlock_game(c, uid, gid, amount, mode)


def _unlock_game(c, uid, gid, amount, mode):
    """False if the student already had it for real (a second payment for the same game)."""
    mine = (game_unlocks.c.user_id == uid) & (game_unlocks.c.game_id == gid)
    old = c.execute(select(game_unlocks.c.mode).where(mine)).first()
    if not old:
        c.execute(insert(game_unlocks).values(user_id=uid, game_id=gid, amount=amount, mode=mode, created_at=datetime.utcnow()))
    elif mode == "live" and old[0] in ("sandbox", "demo"):
        c.execute(update(game_unlocks).where(mine).values(amount=amount, mode=mode))
    else:
        return False
    return True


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


# ---------- orders ----------
def _order(r):
    return dict(r, item=json.loads(r["item"] or "{}")) if r else None


def _lock(c, name):
    if c.dialect.name == "postgresql":
        c.execute(select(func.pg_advisory_xact_lock(func.hashtext(name))))


def _new_order(c, uid, kind, item, amount, mode, **more):
    txn = secrets.token_hex(16)
    c.execute(insert(orders).values(txn=txn, user_id=uid, kind=kind, item=json.dumps(item, ensure_ascii=False, sort_keys=True), amount=amount,
                                    mode=mode, status="pending", login_used=False, created_at=datetime.utcnow(), **more))
    return _order(c.execute(select(orders).where(orders.c.txn == txn)).mappings().first())


def begin_order(uid, kind, item, amount, mode):
    """(order, is_new). An unfinished order for the same thing is returned instead of opening a second one."""
    with engine().begin() as c:
        _lock(c, f"order:{uid}")
        rows = c.execute(select(orders).where(orders.c.user_id == uid, orders.c.kind == kind, orders.c.status == "pending",
                                              orders.c.mode == mode).order_by(orders.c.id.desc())).mappings()
        for r in rows:
            if json.loads(r["item"] or "{}") == item and r["amount"] == amount:
                return _order(r), False
        return _new_order(c, uid, kind, item, amount, mode), True


def demo_order(uid, kind, item, amount):
    """Trial mode: records and opens the item without money, marked "demo" so it never counts as a sale."""
    with engine().begin() as c:
        o = _new_order(c, uid, kind, item, amount, "demo")
        _deliver(c, o)
        now = datetime.utcnow()
        c.execute(update(orders).where(orders.c.id == o["id"]).values(status="paid", paid_at=now, delivered_at=now))


def set_order_payment(txn, payment_id, pay_url):
    with engine().begin() as c:
        c.execute(update(orders).where(orders.c.txn == txn).values(payment_id=payment_id, pay_url=pay_url))


def fail_order(txn, note):
    """Only for an order the gateway never gave a payment page for."""
    with engine().begin() as c:
        c.execute(update(orders).where(orders.c.txn == txn, orders.c.status == "pending", orders.c.payment_id.is_(None))
                  .values(status="failed", note=note))


def get_order(txn):
    with engine().connect() as c:
        return _order(c.execute(select(orders).where(orders.c.txn == txn)).mappings().first())


def order_by_payment(payment_id):
    with engine().connect() as c:
        return _order(c.execute(select(orders).where(orders.c.payment_id == payment_id)).mappings().first())


def my_orders(uid, limit=20):
    with engine().connect() as c:
        return [_order(r) for r in c.execute(select(orders).where(orders.c.user_id == uid).order_by(orders.c.id.desc()).limit(limit)).mappings()]


def orders_to_check(mode, uid=None, wait=60, limit=5):
    """Unfinished orders whose real state should be asked from the gateway again, least recently checked first."""
    now = datetime.utcnow()
    q = select(orders).where(orders.c.status == "pending", orders.c.mode == mode, orders.c.payment_id.is_not(None),
                             orders.c.created_at > now - timedelta(days=30),
                             or_(orders.c.checked_at.is_(None), orders.c.checked_at < now - timedelta(seconds=wait)))
    if uid:
        q = q.where(orders.c.user_id == uid)
    with engine().connect() as c:
        return [_order(r) for r in c.execute(q.order_by(orders.c.checked_at.is_not(None), orders.c.checked_at, orders.c.id).limit(limit)).mappings()]


def _deliver(c, o):
    """Opens what was paid for, inside the caller's transaction. Returns "" or the reason a person must look at it."""
    it, uid, amount, mode = o["item"], o["user_id"], o["amount"], o["mode"]
    if o["kind"] == "game":
        if not c.execute(select(games.c.id).where(games.c.id == it.get("gid"))).first():
            return "missing"
        return "" if _unlock_game(c, uid, it["gid"], amount, mode) else "duplicate"
    if o["kind"] == "test":
        _add_purchase(c, uid, it["c"], it["g"], it["name"], amount, mode)
        return ""
    if o["kind"] == "plan":
        _add_plan(c, uid, amount, mode, it.get("days", 30))
        return ""
    return "missing"


def settle_order(txn, pay):
    """Applies what the gateway says about one payment. Payment and delivery are saved together or not at all, and once only.
    pay: {id, status, amount, currency, txn}. Returns the order's status, or None if the payment isn't for this order."""
    now = datetime.utcnow()
    with engine().begin() as c:
        o = _order(c.execute(select(orders).where(orders.c.txn == txn).with_for_update()).mappings().first())
        if not o or pay.get("txn") != txn or not pay.get("id") or pay["id"] != o["payment_id"]:
            return None
        new = dict(checked_at=now)
        if pay["status"] == "paid" and o["status"] in ("pending", "canceled", "failed"):
            new["paid_at"] = now
            try:
                exact = Decimal(str(pay.get("amount"))) == Decimal(o["amount"])
            except InvalidOperation:
                exact = False
            why = _deliver(c, o) if exact and pay.get("currency") == "QAR" else "amount"
            new.update(dict(status="review", note=why) if why else dict(status="paid", delivered_at=now))
        elif pay["status"] in ("canceled", "failed") and o["status"] == "pending":
            new["status"] = pay["status"]
        elif pay["status"] == "refunded" and o["status"] != "refunded":
            new["status"] = "refunded"            # what was opened stays open: closing it is the owner's decision
        c.execute(update(orders).where(orders.c.id == o["id"]).values(**new))
    return new.get("status", o["status"])


def touch_order(txn):
    with engine().begin() as c:
        c.execute(update(orders).where(orders.c.txn == txn).values(checked_at=datetime.utcnow()))


def owner_orders(actor_id):
    """What needs the owner: paid but not delivered, and still unfinished."""
    _need_owner(actor_id)
    q = (select(orders, users.c.email).join(users, users.c.id == orders.c.user_id)
         .where(or_(orders.c.status.in_(("review", "pending")), (orders.c.status == "paid") & orders.c.delivered_at.is_(None)))
         .order_by(orders.c.status.desc(), orders.c.id.desc()).limit(100))
    with engine().connect() as c:
        return [_order(r) for r in c.execute(q).mappings()]


def resolve_order(actor_id, txn, action):
    """The owner's decision on an order in review: "deliver" opens the item, "refund" records money returned in SkipCash."""
    _need_owner(actor_id)
    now = datetime.utcnow()
    with engine().begin() as c:
        o = _order(c.execute(select(orders).where(orders.c.txn == txn).with_for_update()).mappings().first())
        if not o or not (o["status"] == "review" or (o["status"] == "paid" and not o["delivered_at"])):
            return False
        by = f"{o['note'] or 'old'} / owner {actor_id}"
        if action == "refund":
            c.execute(update(orders).where(orders.c.id == o["id"]).values(status="refunded", note=by))
            return True
        why = _deliver(c, o)
        if why and not (why == "duplicate" and not o["note"]):   # an old order may have been delivered already
            return False
        c.execute(update(orders).where(orders.c.id == o["id"]).values(status="paid", delivered_at=now, note=by))
    return True


def open_tests(uid, cur, grade):
    """Paid tests not taken yet: {test_name: purchase_id}."""
    with engine().connect() as c:
        rows = c.execute(select(purchases.c.id, purchases.c.test_name).where(
            purchases.c.user_id == uid, purchases.c.curriculum == cur, purchases.c.grade == grade, purchases.c.score.is_(None),
            _counts(purchases.c.mode)))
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
def leaderboard(track, grade, limit=10, days=30):
    """Points earned in this class lately, so changing grade brings no points along and new students can catch up."""
    pts = func.sum(answers.c.xp).label("xp")
    q = (select(users.c.id, users.c.name, pts).join(answers, answers.c.user_id == users.c.id)
         .where(users.c.role == "student", users.c.disabled.is_not(True), users.c.track == track, users.c.grade == grade,
                answers.c.curriculum == track, answers.c.grade == grade, answers.c.at > datetime.utcnow() - timedelta(days=days))
         .group_by(users.c.id, users.c.name).having(pts > 0).order_by(pts.desc(), users.c.id).limit(limit))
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
        studs = c.execute(select(users.c.id, users.c.name, users.c.parent_email, users.c.track, users.c.grade).where(
            users.c.role == "student", users.c.parent_email.is_not(None), users.c.parent_email != "",
            func.coalesce(users.c.disabled, False).is_(False))).mappings().all()
        for u in studs:
            p = c.execute(select(progress).where(progress.c.user_id == u["id"])).mappings().first() or {}
            days = c.execute(select(func.count()).select_from(activity).where(activity.c.user_id == u["id"], activity.c.day > since.date())).scalar()
            tests = [dict(r) for r in c.execute(select(purchases.c.test_name, purchases.c.score, purchases.c.total)
                     .select_from(purchases.outerjoin(tries, tries.c.purchase_id == purchases.c.id)).where(
                purchases.c.user_id == u["id"], purchases.c.score.is_not(None),
                func.coalesce(tries.c.finished_at, purchases.c.created_at) >= since)).mappings()]      # the week it was taken, not bought
            n, ok = c.execute(select(func.count(), func.coalesce(func.sum(case((answers.c.ok, 1), else_=0)), 0)).where(
                answers.c.user_id == u["id"], answers.c.at >= since, answers.c.kind != "speak")).one()
            out.append(dict(u, xp=p.get("xp", 0), games=p.get("games", 0), days=days, tests=tests, answered=n, right=ok))
    return out


# ---------- how students are doing ----------
def class_sizes():
    """{(track, grade): number of students}, for classes that have any."""
    with engine().connect() as c:
        return {(t, g): n for t, g, n in c.execute(select(users.c.track, users.c.grade, func.count()).where(
            users.c.role == "student", users.c.track.is_not(None), users.c.grade.is_not(None), func.coalesce(users.c.disabled, False).is_(False))
            .group_by(users.c.track, users.c.grade).order_by(users.c.track.desc(), users.c.grade))}


def class_report(track, grade, days=30):
    """One row per student of a class, for the teacher. No email, no phone."""
    since, right = datetime.utcnow() - timedelta(days=days), case((answers.c.ok, 1), else_=0)
    with engine().connect() as c:
        rows = {u: dict(id=u, name=n, last=None, answered=0, right=0, skills={}) for u, n in c.execute(
            select(users.c.id, users.c.name).where(users.c.role == "student", users.c.track == track, users.c.grade == grade,
                                                   func.coalesce(users.c.disabled, False).is_(False)).order_by(users.c.name))}
        ids = select(users.c.id).where(users.c.role == "student", users.c.track == track, users.c.grade == grade)
        for u, d in c.execute(select(activity.c.user_id, func.max(activity.c.day)).where(activity.c.user_id.in_(ids)).group_by(activity.c.user_id)):
            if u in rows:
                rows[u]["last"] = d
        for u, skill, n, ok in c.execute(select(answers.c.user_id, answers.c.skill, func.count(), func.sum(right)).where(
                answers.c.user_id.in_(ids), answers.c.at >= since, answers.c.kind != "speak").group_by(answers.c.user_id, answers.c.skill)):
            if u in rows:
                rows[u]["answered"] += n
                rows[u]["right"] += ok
                rows[u]["skills"][skill] = (ok, n)
    return list(rows.values())


def student_report(uid, days=30):
    """{skills: {skill: (right, all)}, hard: [(rule, wrong, all)], tests: [...]} from the student's own answers."""
    since, right = datetime.utcnow() - timedelta(days=days), case((answers.c.ok, 1), else_=0)
    mine = (answers.c.user_id == uid, answers.c.at >= since, answers.c.kind != "speak")
    with engine().connect() as c:
        skills = {s: (ok, n) for s, n, ok in c.execute(select(answers.c.skill, func.count(), func.sum(right)).where(*mine).group_by(answers.c.skill))}
        rules = c.execute(select(answers.c.rule, func.count(), func.sum(right)).where(*mine, answers.c.rule.is_not(None)).group_by(answers.c.rule)).all()
        tests = [dict(r) for r in c.execute(select(purchases.c.id, purchases.c.test_name, purchases.c.grade, purchases.c.score, purchases.c.total,
                                                   func.coalesce(tries.c.finished_at, purchases.c.created_at).label("at"))
                 .select_from(purchases.outerjoin(tries, tries.c.purchase_id == purchases.c.id))
                 .where(purchases.c.user_id == uid, purchases.c.score.is_not(None)).order_by(purchases.c.id.desc()).limit(20)).mappings()]
    hard = sorted(((r, n - ok, n) for r, n, ok in rules if n - ok), key=lambda x: (-x[1], x[2]))[:5]
    return dict(skills=skills, hard=hard, tests=tests)


# ---------- monthly plan ----------
def plan_until(uid):
    with engine().connect() as c:
        u = c.execute(select(subs.c.until).where(subs.c.user_id == uid, _counts(subs.c.mode))).scalar()
    return u if u and u > datetime.utcnow() else None


def add_plan(uid, amount, days=30, mode=None):
    with engine().begin() as c:
        _add_plan(c, uid, amount, mode, days)


def _add_plan(c, uid, amount, mode, days):
    """Renewing adds to the days left. A real payment never builds on trial days, and trial days never touch a real plan."""
    now = datetime.utcnow()
    _lock(c, f"plan:{uid}")
    r = c.execute(select(subs).where(subs.c.user_id == uid).with_for_update()).mappings().first()
    active = r and r["until"] and r["until"] > now
    trial = ("sandbox", "demo")
    if active and mode in trial and r["mode"] not in trial:
        return
    keep = active and not (mode == "live" and r["mode"] in trial)
    vals = dict(until=(r["until"] if keep else now) + timedelta(days=days), mode=mode,
                amount_total=((r["amount_total"] or 0) if r and r["mode"] not in trial else 0) + amount)
    if r:
        c.execute(update(subs).where(subs.c.user_id == uid).values(**vals))
    else:
        c.execute(insert(subs).values(user_id=uid, **vals))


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
