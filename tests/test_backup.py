"""Backup and full restore, on throwaway local databases and a fake storage server. No real account is used."""
import os
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import DB_URL, TEST_PG, _admin, db, mail, sql, staff, student
from sqlalchemy import create_engine, text

import backup

PW = "a long test passphrase, not a real one"


@pytest.fixture
def empty():
    name = "bk_" + uuid.uuid4().hex[:10]
    with _admin.connect() as c:
        c.execute(text(f"create database {name}"))
    yield f"{TEST_PG}/{name}"
    with _admin.connect() as c:
        c.execute(text(f"drop database {name} with (force)"))


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("BACKUP_PASSPHRASE", PW)
    monkeypatch.setenv("DATABASE_URL", DB_URL)


@pytest.fixture
def s3(monkeypatch):
    store = {}

    class H(BaseHTTPRequestHandler):
        def do_PUT(self):
            store[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self.reply(b"")

        def do_GET(self):
            self.reply(store[self.path.split("?")[0]])

        do_HEAD = do_GET

        def reply(self, body):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("ETag", '"x"')
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for k, v in dict(ENDPOINT=f"http://127.0.0.1:{srv.server_port}", BUCKET="b", KEY_ID="k", SECRET="s").items():
        monkeypatch.setenv("BACKUP_S3_" + k, v)
    yield store
    srv.shutdown()


def rows(url):
    e = create_engine(url.replace("postgresql://", "postgresql+psycopg2://"))
    with e.connect() as c:
        names = [t for (t,) in c.execute(text("select tablename from pg_tables where schemaname='public'"))]
        out = {t: sorted(str([bytes(v) if isinstance(v, memoryview) else v for v in r]) for r in c.execute(text(f'select * from "{t}"'))) for t in names}
    e.dispose()
    return out


def fill():
    """At least one row in every table, with Arabic text and file bytes."""
    from datetime import date, datetime, timedelta
    t, s = staff(), student()
    db.save_progress(s["id"], dict(db.load_progress(s["id"]), xp=77, badges="1,2"))
    db.add_material(curriculum="qa", grade=5, term=1, kind="review", title="مراجعة الفصل", description="ملخّص", filename="ملف.pdf",
                    mime="application/pdf", data=bytes(range(256)) * 20, uploaded_by=t["id"])
    with db.engine().begin() as c:
        for tb in db.meta.sorted_tables:
            if c.execute(text(f"select 1 from {tb.name} limit 1")).first():
                continue
            v = {}
            for col in tb.columns:
                if col.foreign_keys:
                    ref = next(iter(col.foreign_keys)).column
                    v[col.name] = c.execute(text(f"select min({ref.name}) from {ref.table.name}")).scalar()
                elif not (col.primary_key and col.autoincrement is True):
                    py = col.type.python_type
                    v[col.name] = {str: "ن1", int: 1, bool: True, bytes: b"\x00\xff", date: date.today(),
                                   datetime: datetime.utcnow() + timedelta(days=1)}[py]
            c.execute(tb.insert().values(**v))


def test_full_restore_into_an_empty_database(empty, tmp_path):
    fill()
    before = rows(DB_URL)
    assert before and all(before.values()), [t for t in before if not before[t]]
    backup.create(DB_URL, tmp_path / "b")
    done = backup.restore(tmp_path / "b", empty)
    assert rows(empty) == before == rows(DB_URL)          # independent of the script's own comparison
    assert {t: n for t, (n, _) in done["tables"].items()} == {t: len(v) for t, v in before.items()}
    raw = (tmp_path / "b").read_bytes()
    assert b"@example.com" not in raw and b"PGDMP" not in raw and b"manifest" not in raw


def test_restored_site_works(empty, tmp_path):
    s = student()
    backup.create(DB_URL, tmp_path / "b")
    backup.restore(tmp_path / "b", empty)
    code = f"import db;u=db.login({s['email']!r},'password1');n=db.create_user('N',{mail()!r},'password1','student');print(u['id'],n['id'])"
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(backup.__file__).parent, capture_output=True, text=True,
                         env={**os.environ, "DATABASE_URL": empty})
    old, new = map(int, out.stdout.split())
    assert old == s["id"] and new > old


def test_refuses_to_overwrite(empty, tmp_path):
    backup.create(DB_URL, tmp_path / "b")
    with pytest.raises(backup.Stop, match="own database"):
        backup.restore(tmp_path / "b", DB_URL)
    backup.restore(tmp_path / "b", empty)
    with pytest.raises(backup.Stop, match="not empty"):
        backup.restore(tmp_path / "b", empty)


def test_wrong_passphrase_or_damaged_file(empty, tmp_path, monkeypatch):
    f = tmp_path / "b"
    backup.create(DB_URL, f)
    monkeypatch.setenv("BACKUP_PASSPHRASE", "some other long passphrase")
    with pytest.raises(backup.Stop, match="wrong passphrase"):
        backup.restore(f, empty)
    monkeypatch.setenv("BACKUP_PASSPHRASE", PW)
    b = bytearray(f.read_bytes())
    b[len(b) // 2] ^= 1
    f.write_bytes(b)
    with pytest.raises(backup.Stop):
        backup.restore(f, empty)
    assert rows(empty) == {}


def test_a_missing_row_is_noticed(empty, tmp_path, monkeypatch):
    student()
    real = backup.fingerprint
    monkeypatch.setattr(backup, "fingerprint", lambda cur: (lambda r: r["tables"]["users"].__setitem__(0, 10**6) or r)(real(cur)))
    backup.create(DB_URL, tmp_path / "b")
    monkeypatch.setattr(backup, "fingerprint", real)
    with pytest.raises(backup.Stop, match="tables do not match the original users"):
        backup.restore(tmp_path / "b", empty)


def test_daily_stores_and_proves_the_copy(empty, s3, monkeypatch):
    monkeypatch.setenv("BACKUP_VERIFY_URL", empty)
    key, _ = backup.daily()
    assert list(s3) == [f"/b/{key}"] and rows(empty) == rows(DB_URL)


def test_daily_fails_when_a_setting_is_missing(s3, monkeypatch):
    monkeypatch.setenv("BACKUP_VERIFY_URL", "x")
    monkeypatch.delenv("BACKUP_PASSPHRASE")
    with pytest.raises(backup.Stop, match="BACKUP_PASSPHRASE"):
        backup.daily()
    monkeypatch.setenv("BACKUP_PASSPHRASE", "short")
    with pytest.raises(backup.Stop, match="20"):
        backup.daily()
    assert not s3


def test_errors_print_no_addresses():
    out = subprocess.run([sys.executable, backup.__file__, "create", "/tmp/never"], capture_output=True, text=True,
                         env={**os.environ, "DATABASE_URL": "postgresql://someone:hidden-pw@127.0.0.1:1/privatename"})
    assert out.returncode and not any(x in out.stdout + out.stderr for x in ("someone", "hidden-pw", "privatename"))


def test_neon_pooled_address_becomes_direct():
    assert backup.parts("postgresql://u:p@ep-a-1-pooler.eu.aws.neon.tech/neondb?sslmode=require")["host"] == "ep-a-1.eu.aws.neon.tech"
