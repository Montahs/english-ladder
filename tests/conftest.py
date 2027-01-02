"""Test setup: a throw-away PostgreSQL database on this machine only, filled with fake data.

TEST_PG must point to a local server, e.g. postgresql://postgres@127.0.0.1:5432
APP_SRC (optional) runs the same tests against another copy of the site's code.
"""
import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

SRC = Path(os.environ.get("APP_SRC") or Path(__file__).resolve().parent.parent)
PG = make_url(os.environ.get("TEST_PG", "postgresql://postgres@127.0.0.1:5432"))
if PG.host not in ("127.0.0.1", "localhost"):
    raise SystemExit("TEST_PG must be a local server: these tests never touch a remote database.")

_name = "ladder_test_" + uuid.uuid4().hex[:8]
_admin = create_engine(PG.set(drivername="postgresql+psycopg2", database="postgres"), isolation_level="AUTOCOMMIT")
with _admin.connect() as _c:
    _c.execute(text(f'CREATE DATABASE "{_name}"'))

for k in list(os.environ):
    if k.startswith(("SKIPCASH_", "SMTP_", "BACKUP_", "PG")):
        del os.environ[k]
os.environ["DATABASE_URL"] = PG.set(drivername="postgresql", database=_name).render_as_string(hide_password=False)
DB_URL = os.environ["DATABASE_URL"]
TEST_PG = PG.set(database=None).render_as_string(hide_password=False).rstrip("/")
os.environ["TEACHER_CODE"] = "OLD-SHARED-CODE"      # what the live site has today; must no longer open anything
os.environ["OWNER_EMAIL"] = "owner@example.com"
os.environ["OWNER_SETUP_CODE"] = "one-time-setup-code-123"
sys.path.insert(0, str(SRC))

import content  # noqa: E402
import db  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

A = content.D["ar"]


def pytest_sessionfinish(session, exitstatus):
    db.engine().dispose()
    with _admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{_name}" WITH (FORCE)'))


def sql(q, **kw):
    with db.engine().begin() as c:
        r = c.execute(text(q), kw)
        return [tuple(x) for x in r] if r.returns_rows else r.rowcount


def mail():
    return f"u{uuid.uuid4().hex[:10]}@example.com"


def student(track="qa", grade=5, **kw):
    return db.create_user(kw.get("name", "Sara Test"), kw.get("email") or mail(), "password1", "student", track, grade)


def staff(role="teacher", email=None):
    """A teacher/owner account as it already exists in the database (not through any sign-up form)."""
    u = student(email=email)
    sql("update users set role=:r, track=null, grade=null where id=:i", r=role, i=u["id"])
    return db.get_user(u["id"])


def app(user=None, page=None, **state):
    a = AppTest.from_file(str(SRC / "app.py"), default_timeout=60)
    if user:
        a.session_state["user"] = user
        a.session_state["prog"] = db.load_progress(user["id"])
    if page:
        a.session_state["nav_" + (user["role"] if user else "guest")] = page
    for k, v in state.items():
        a.session_state[k] = v
    return a.run()


def cur(kind, grade=5, term=1, stage=0):
    return {c: dict(stage=stage, g=grade, kind=kind, term=term) for c in ("qa", "ps", "gen")}


def button(a, key=None, label=None):
    hit = [b for b in a.button if (key and b.key == key) or (label and b.label == label)]
    assert hit, f"no button {key or label}; have {[b.key or b.label for b in a.button]}"
    return hit[0]


def field(a, label, n=0):
    return [t for t in a.text_input if t.label == label][n]


def log_in(email, pw, a=None):
    a = a or app(page="account")
    field(a, A["l_mail"]).set_value(email)
    field(a, A["l_pass"]).set_value(pw)
    return button(a, label=A["l_btn"]).click().run()


def signed_in(a):
    return a.session_state["user"] if "user" in a.session_state else None


@pytest.fixture
def owner():
    sql("update users set role='teacher' where role='owner'")
    return staff("owner")
