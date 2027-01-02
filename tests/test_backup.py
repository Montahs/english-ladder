"""The backup tool, on throwaway local databases and a fake storage server. No real account or database is used.

Needs a local PostgreSQL: TEST_PG=postgresql://postgres@127.0.0.1:5432 python -m pytest tests/test_backup.py
"""
import os
import subprocess
import sys
import threading
import uuid
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg2
import pytest
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import backup  # noqa: E402
import db  # noqa: E402  (only for the list of tables; the site itself is never started on a real database)

TEST_PG = os.environ.get("TEST_PG", "postgresql://postgres@127.0.0.1:5432").rstrip("/")
if backup.parts(TEST_PG + "/postgres")["host"] not in ("127.0.0.1", "localhost"):
    raise SystemExit("TEST_PG must be a local server: these tests never touch a remote database.")


def admin(q):
    con = psycopg2.connect(TEST_PG + "/postgres")
    con.autocommit = True
    con.cursor().execute(q)
    con.close()


@pytest.fixture
def new_db():
    names = []

    def make():
        names.append("bk_" + uuid.uuid4().hex[:10])
        admin(f"create database {names[-1]}")
        return f"{TEST_PG}/{names[-1]}"
    yield make
    for n in names:
        admin(f"drop database {n} with (force)")


@pytest.fixture
def site(new_db):
    """The site's tables, each with fake rows: Arabic text, file bytes, and one account that can log in."""
    url = new_db()
    eng = create_engine(url.replace("postgresql://", "postgresql+psycopg2://"))
    db.meta.create_all(eng)
    with eng.begin() as c:
        for tb in db.meta.sorted_tables:
            v = {}
            for col in tb.columns:
                if col.foreign_keys:
                    ref = next(iter(col.foreign_keys)).column
                    v[col.name] = c.execute(text(f"select min({ref.name}) from {ref.table.name}")).scalar()
                elif not (col.primary_key and col.autoincrement is True):
                    v[col.name] = {str: "ن1", int: 1, bool: False, bytes: bytes(range(256)) * 20, date: date.today(),
                                   datetime: datetime.now() + timedelta(days=1)}[col.type.python_type]
            if tb.name == "users":
                v.update(email="old@example.com", pw_hash=db.hash_pw("password1"), role="student")
            c.execute(tb.insert().values(**v))
    eng.dispose()
    return url


@pytest.fixture
def store():
    """A tiny S3 look-alike. kept: what was uploaded. fault: how it should misbehave."""
    class Store:
        kept, fault = {}, None
    st = Store()
    st.kept = {}

    class H(BaseHTTPRequestHandler):
        def do_PUT(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if st.fault == "refuses":
                return self.reply(403, b"")
            st.kept[self.path.split("?")[0]] = body
            self.reply(200, b"")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/b", "/b/"):
                rows = "".join(f"<Contents><Key>{k[3:]}</Key><Size>{len(v)}</Size></Contents>" for k, v in st.kept.items())
                return self.reply(200, f"<ListBucketResult><IsTruncated>false</IsTruncated>{rows}</ListBucketResult>".encode())
            body = st.kept[path]
            self.reply(200, body[:-9] + b"corrupted" if st.fault == "corrupts" else body)

        do_HEAD = do_GET

        def reply(self, code, body):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("ETag", '"x"')
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    st.url = f"http://127.0.0.1:{srv.server_port}"
    yield st
    srv.shutdown()


@pytest.fixture
def env(site, new_db, store, monkeypatch):
    """A complete, working set of (fake) settings."""
    e = dict(DATABASE_URL=site, BACKUP_PASSPHRASE="a long test passphrase, not a real one", BACKUP_VERIFY_URL=new_db(),
             BACKUP_S3_ENDPOINT=store.url, BACKUP_S3_BUCKET="b", BACKUP_S3_KEY_ID="fake-key", BACKUP_S3_SECRET="fake-secret")
    for k, v in e.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("BACKUP_S3_REGION", raising=False)
    return e


def cli(*args, **env):
    """Exactly what the daily job runs. env: settings to change (None removes one)."""
    e = {k: v for k, v in {**os.environ, **env}.items() if v is not None}
    r = subprocess.run([sys.executable, str(ROOT / "backup.py"), *args], capture_output=True, text=True, env=e, cwd="/")
    return r.returncode, r.stdout + r.stderr


def rows(url):
    con = psycopg2.connect(url)
    cur = con.cursor()
    cur.execute("select table_name, string_agg(column_name || data_type, ',' order by ordinal_position) from "
                "information_schema.columns where table_schema='public' group by 1")
    out = dict(cur.fetchall())
    for t in out:
        cur.execute(f'select * from public."{t}"')
        out[t] = out[t], sorted(str([bytes(v) if isinstance(v, memoryview) else v for v in r]) for r in cur)
    con.close()
    return out


# ---------- a good backup ----------
def test_daily_run_proves_the_copy_and_leaves_the_site_untouched(env, store):
    before = rows(env["DATABASE_URL"])
    assert before and all(r for _, r in before.values())
    code, out = cli("daily")
    assert code == 0 and "BACKUP PROVEN" in out, out
    assert rows(env["BACKUP_VERIFY_URL"]) == before == rows(env["DATABASE_URL"])   # columns and rows, both databases
    assert sorted(k.rsplit(".", 1)[1] for k in store.kept) == ["gpg", "verified"]
    assert "@example.com" not in out and "fake-secret" not in out
    copy = next(v for k, v in store.kept.items() if k.endswith(".gpg"))
    assert b"@example.com" not in copy and b"PGDMP" not in copy and b"manifest" not in copy
    assert cli("list")[1].strip().endswith(" proven")


def test_works_with_a_login_that_can_only_read(env):
    """Proof that the site's database is never changed: this login has no right to write anything."""
    who = "ro_" + uuid.uuid4().hex[:8]
    admin(f"create role {who} login password 'x'")
    admin(f"grant pg_read_all_data to {who}")
    try:
        code, out = cli("daily", DATABASE_URL=env["DATABASE_URL"].replace("postgres@", f"{who}:x@"))
        assert code == 0, out
    finally:
        admin(f"drop role {who}")


def test_does_not_load_the_site_so_no_migration_can_run(env):
    code = "import sys, backup; print(sorted(m for m in ('db', 'app', 'streamlit', 'sqlalchemy') if m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True).stdout.strip() == "[]"


def test_restored_site_works(env, tmp_path):
    backup.create(env["DATABASE_URL"], tmp_path / "b")
    backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])
    code = ("import db; u = db.login('old@example.com', 'password1');"
            "n = db.create_user('N', 'new@example.com', 'password1', 'student'); print(u['id'], n['id'])")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                       env={**os.environ, "DATABASE_URL": env["BACKUP_VERIFY_URL"]})
    old, new = map(int, r.stdout.split())
    assert new > old


# ---------- missing or wrong settings: stop before anything is copied ----------
@pytest.mark.parametrize("name", backup.NEEDED)
@pytest.mark.parametrize("value", [None, "  "])
def test_any_missing_setting_stops_it(env, store, name, value):
    for command in ("check", "daily"):
        code, out = cli(command, **{name: value})
        assert code != 0 and "no backup was made" in out and name in out and "PROVEN" not in out
    assert not store.kept and rows(env["BACKUP_VERIFY_URL"]) == {}


def test_all_missing_settings_are_named_together():
    code, out = cli("check", **{n: None for n in backup.NEEDED})
    assert code != 0 and all(n in out for n in backup.NEEDED)


@pytest.mark.parametrize("bad", [
    dict(BACKUP_PASSPHRASE="short"), dict(BACKUP_S3_ENDPOINT="http://storage.example.com"),
    dict(DATABASE_URL="not an address"), dict(DATABASE_URL="postgresql://u:secretpw@127.0.0.1"), "same database"])
def test_badly_formed_settings_stop_it(env, store, bad):
    bad = dict(BACKUP_VERIFY_URL=env["DATABASE_URL"]) if bad == "same database" else bad
    code, out = cli("daily", **bad)
    assert code != 0 and "Backup problem" in out and "secretpw" not in out and "Traceback" not in out and not store.kept


def test_check_passes_only_when_complete_and_claims_no_backup(env, store):
    code, out = cli("check")
    assert code == 0 and "no backup was made" in out and not store.kept


def test_workflow_passes_every_setting_to_both_steps():
    steps = (ROOT / ".github/workflows/backup.yml").read_text()
    assert "backup.py check" in steps and steps.index("backup.py check") < steps.index("backup.py daily")
    for n in backup.NEEDED + ["BACKUP_S3_REGION"]:
        assert steps.count(f"          {n}: ") == 2, n
    assert "continue-on-error" not in steps and "::warning::" not in steps


# ---------- failures during the run never look like success ----------
@pytest.mark.parametrize("fault", ["refuses", "corrupts"])
def test_storage_failure_is_a_failure(env, store, fault):
    store.fault = fault
    code, out = cli("daily")
    assert code != 0 and "PROVEN" not in out and not any(k.endswith(".verified") for k in store.kept)


def test_failed_restore_leaves_the_file_marked_not_proven(env, store):
    con = psycopg2.connect(env["BACKUP_VERIFY_URL"])
    con.cursor().execute("create table leftover (x int)")
    con.commit()
    con.close()
    code, out = cli("daily")
    assert code != 0 and "not empty" in out and "PROVEN" not in out
    assert cli("list")[1].strip().endswith("NOT PROVEN")


def test_an_empty_or_wrong_database_is_not_backed_up(env, new_db, store):
    code, out = cli("daily", DATABASE_URL=new_db())
    assert code != 0 and "not the site's database" in out and not store.kept


def test_a_missing_row_is_noticed(env, tmp_path, monkeypatch):
    real = backup.fingerprint

    def one_more(cur):
        r = real(cur)
        r["tables"]["users"][0] += 1
        return r
    monkeypatch.setattr(backup, "fingerprint", one_more)
    backup.create(env["DATABASE_URL"], tmp_path / "b")
    monkeypatch.setattr(backup, "fingerprint", real)
    with pytest.raises(backup.Stop, match="tables do not match the original users"):
        backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])


def test_refuses_to_overwrite(env, tmp_path):
    backup.create(env["DATABASE_URL"], tmp_path / "b")
    with pytest.raises(backup.Stop, match="own database"):
        backup.restore(tmp_path / "b", env["DATABASE_URL"])
    backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])
    with pytest.raises(backup.Stop, match="not empty"):
        backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])


def test_wrong_passphrase_or_damaged_file(env, tmp_path, monkeypatch):
    f = tmp_path / "b"
    backup.create(env["DATABASE_URL"], f)
    monkeypatch.setenv("BACKUP_PASSPHRASE", "some other long passphrase")
    with pytest.raises(backup.Stop, match="wrong passphrase"):
        backup.restore(f, env["BACKUP_VERIFY_URL"])
    monkeypatch.setenv("BACKUP_PASSPHRASE", env["BACKUP_PASSPHRASE"])
    b = bytearray(f.read_bytes())
    b[len(b) // 2] ^= 1
    f.write_bytes(b)
    with pytest.raises(backup.Stop):
        backup.restore(f, env["BACKUP_VERIFY_URL"])
    assert rows(env["BACKUP_VERIFY_URL"]) == {}


def test_errors_print_no_addresses(env):
    code, out = cli("create", "/tmp/never", DATABASE_URL="postgresql://someone:hidden-pw@127.0.0.1:1/privatename")
    assert code and not any(x in out for x in ("someone", "hidden-pw", "privatename"))


@pytest.mark.parametrize("url", [
    "postgresql://u:p@ep-a-1-pooler.eu.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
    "psql 'postgres://u:p@ep-a-1-pooler.eu.aws.neon.tech/neondb?sslmode=require'"])
def test_neon_addresses_are_understood(url):
    d = backup.parts(url)
    assert (d["host"], d["dbname"], d["sslmode"]) == ("ep-a-1.eu.aws.neon.tech", "neondb", "require")
