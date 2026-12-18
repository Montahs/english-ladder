"""Database layer — Neon Postgres in production, SQLite locally if no URL is set."""
import hashlib
import hmac
import os
import secrets
from datetime import date, datetime, timedelta

import streamlit as st
from sqlalchemy import (Column, Date, DateTime, ForeignKey, Integer, LargeBinary,
                        MetaData, String, Table, Text, create_engine, delete,
                        func, insert, select, update)

meta = MetaData()

users = Table("users", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(120), nullable=False),
    Column("email", String(200), nullable=False, unique=True),
    Column("pw_hash", String(300), nullable=False),
    Column("role", String(20), nullable=False, default="student"),
    Column("created_at", DateTime, default=datetime.utcnow))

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
    Column("created_at", DateTime, default=datetime.utcnow))


def _url():
    try:
        url = st.secrets.get("DATABASE_URL")
    except Exception:
        url = None
    url = url or os.environ.get("DATABASE_URL") or "sqlite:///local.db"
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
    return eng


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


# ---------- users ----------
def create_user(name, email, pw, role):
    email = email.strip().lower()
    with engine().begin() as c:
        if c.execute(select(users.c.id).where(users.c.email == email)).first():
            return None
        uid = c.execute(insert(users).values(name=name.strip(), email=email, pw_hash=hash_pw(pw),
                                             role=role, created_at=datetime.utcnow())).inserted_primary_key[0]
        c.execute(insert(progress).values(user_id=uid, xp=0, games=0, tests=0, vocab_c=0, vocab_t=0,
                                          sent_c=0, sent_t=0, test_c=0, test_t=0, badges=""))
    return get_user(uid)


def get_user(uid):
    with engine().connect() as c:
        r = c.execute(select(users.c.id, users.c.name, users.c.email, users.c.role).where(users.c.id == uid)).mappings().first()
    return dict(r) if r else None


def login(email, pw):
    with engine().connect() as c:
        r = c.execute(select(users).where(users.c.email == email.strip().lower())).mappings().first()
    if r and check_pw(pw, r["pw_hash"]):
        return {"id": r["id"], "name": r["name"], "email": r["email"], "role": r["role"]}
    return None


# ---------- progress ----------
EMPTY = dict(xp=0, games=0, tests=0, vocab_c=0, vocab_t=0, sent_c=0, sent_t=0, test_c=0, test_t=0, badges="")


def load_progress(uid):
    with engine().connect() as c:
        r = c.execute(select(progress).where(progress.c.user_id == uid)).mappings().first()
        days = [d for (d,) in c.execute(select(activity.c.day).where(activity.c.user_id == uid))]
    p = dict(EMPTY)
    if r:
        p.update({k: r[k] for k in EMPTY})
    p["days"] = [d.isoformat() if hasattr(d, "isoformat") else str(d) for d in days]
    return p


def save_progress(uid, p):
    vals = {k: p[k] for k in EMPTY}
    with engine().begin() as c:
        if c.execute(select(progress.c.user_id).where(progress.c.user_id == uid)).first():
            c.execute(update(progress).where(progress.c.user_id == uid).values(**vals))
        else:
            c.execute(insert(progress).values(user_id=uid, **vals))
        today = date.today()
        if not c.execute(select(activity.c.day).where(activity.c.user_id == uid, activity.c.day == today)).first():
            c.execute(insert(activity).values(user_id=uid, day=today))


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
        u = c.execute(select(func.count(users.c.id)).where(users.c.role == "student")).scalar()
    return n, s, u


# ---------- materials ----------
def add_material(**kw):
    with engine().begin() as c:
        c.execute(insert(materials).values(created_at=datetime.utcnow(), **kw))


def list_materials(cur=None, grade=None, kind=None, with_data=False):
    cols = [materials.c.id, materials.c.curriculum, materials.c.grade, materials.c.kind, materials.c.title,
            materials.c.description, materials.c.filename, materials.c.mime, materials.c.created_at]
    q = select(*cols)
    if cur:
        q = q.where(materials.c.curriculum == cur)
    if grade:
        q = q.where(materials.c.grade == grade)
    if kind:
        q = q.where(materials.c.kind == kind)
    with engine().connect() as c:
        return [dict(r) for r in c.execute(q.order_by(materials.c.created_at.desc())).mappings()]


def material_data(mid):
    with engine().connect() as c:
        return c.execute(select(materials.c.data).where(materials.c.id == mid)).scalar()


def delete_material(mid):
    with engine().begin() as c:
        c.execute(delete(materials).where(materials.c.id == mid))
