"""The backup tool, on throwaway local databases and a fake storage server. No real account or database is used.

Needs a local PostgreSQL: TEST_PG=postgresql://postgres@127.0.0.1:5432 python -m pytest tests/test_backup.py
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import psycopg2
import pytest
import yaml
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


def change(url, q):
    con = psycopg2.connect(url)
    con.cursor().execute(q)
    con.commit()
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
def reader(site):
    """The read-only login, made with the exact commands that BACKUP.md gives."""
    who = "backup_reader_" + uuid.uuid4().hex[:8]
    commands = re.search(r"```sql\n(.*?)```", (ROOT / "BACKUP.md").read_text(), re.S)[1].replace("backup_reader", who)
    change(site, commands)
    yield re.sub(r"//[^/]*@", f"//{who}:NEW_PASSWORD@", site)
    change(site, f"drop owned by {who}; drop role {who}")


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
            path, _, query = self.path.partition("?")
            prefix = "/b/" + unquote(dict(x.partition("=")[::2] for x in query.split("&")).get("prefix", ""))
            if path in ("/b", "/b/"):
                rows = "".join(f"<Contents><Key>{k[3:]}</Key><Size>{len(v)}</Size></Contents>" for k, v in st.kept.items() if k.startswith(prefix))
                return self.reply(200, f"<ListBucketResult><IsTruncated>false</IsTruncated>{rows}</ListBucketResult>".encode())
            if path not in st.kept:
                return self.reply(404, b"<Error><Code>NoSuchKey</Code></Error>")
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
def env(site, reader, new_db, store, monkeypatch):
    """A complete, working set of (fake) settings."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    e = dict(BACKUP_DATABASE_URL=reader, BACKUP_PASSPHRASE="a long test passphrase, not a real one", BACKUP_VERIFY_URL=new_db(),
             BACKUP_S3_ENDPOINT=store.url, BACKUP_S3_BUCKET="b", BACKUP_S3_KEY_ID="fake-key", BACKUP_S3_SECRET="fake-secret")
    for k, v in e.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("BACKUP_S3_REGION", raising=False)
    return dict(e, site=site)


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
    before = rows(env["site"])
    assert before and all(r for _, r in before.values())
    code, out = cli("daily")
    assert code == 0 and "BACKUP PROVEN" in out, out
    assert rows(env["BACKUP_VERIFY_URL"]) == before == rows(env["site"])   # columns and rows, both databases
    assert sorted(k.rsplit(".", 1)[1] for k in store.kept) == ["gpg", "verified"]
    assert "@example.com" not in out and "fake-secret" not in out
    copy = next(v for k, v in store.kept.items() if k.endswith(".gpg"))
    assert b"@example.com" not in copy and b"PGDMP" not in copy and b"manifest" not in copy
    assert cli("list")[1].strip().endswith(" proven")


def test_reader_covers_tables_added_later(env):
    change(env["site"], "create table added_later (id serial primary key, x text); insert into added_later (x) values ('ن')")
    code, out = cli("daily")
    assert code == 0, out
    assert rows(env["BACKUP_VERIFY_URL"])["added_later"] == rows(env["site"])["added_later"]


@pytest.mark.parametrize("sql", [
    "insert into users (name) values ('x')", "update users set name='x'", "delete from users", "truncate users",
    "drop table users", "alter table users add column x int", "create table x (i int)", "select nextval('users_id_seq')"])
def test_the_reader_login_cannot_change_anything(env, sql):
    con = psycopg2.connect(env["BACKUP_DATABASE_URL"])
    with pytest.raises(psycopg2.errors.InsufficientPrivilege):
        con.cursor().execute(sql)
    con.close()


@pytest.mark.parametrize("power", [
    "owner", "grant insert on reviews to {}", "grant update (name) on users to {}", "grant usage on sequence users_id_seq to {}",
    "grant create on schema public to {}", "grant pg_write_all_data to {}", "alter role {} createrole", "alter role {} superuser"])
def test_a_login_that_could_write_is_refused(env, store, power):
    who = re.search("//([^:]*):", env["BACKUP_DATABASE_URL"])[1]
    if power != "owner":
        change(env["site"], power.format(who))
    code, out = cli("daily", **(dict(BACKUP_DATABASE_URL=env["site"]) if power == "owner" else {}))
    assert code != 0 and "can change the site's database" in out and not store.kept


def test_the_whole_run_only_reads(env):
    """With a server-side ban on writing for the whole login, the full run still works: nothing in it tries to write."""
    who = re.search("//([^:]*):", env["BACKUP_DATABASE_URL"])[1]
    admin(f"alter role {who} set default_transaction_read_only = on")
    code, out = cli("daily")
    assert code == 0, out


def test_does_not_load_the_site_so_no_migration_can_run(env):
    code = "import sys, backup; print(sorted(m for m in ('db', 'app', 'streamlit', 'sqlalchemy') if m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True).stdout.strip() == "[]"


def test_restored_site_works(env, tmp_path):
    backup.create(env["BACKUP_DATABASE_URL"], tmp_path / "b")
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
    dict(BACKUP_PASSPHRASE="two lines of text here\nand more"),
    dict(BACKUP_DATABASE_URL="not an address"), dict(BACKUP_DATABASE_URL="postgresql://u:secretpw@127.0.0.1"),
    dict(BACKUP_DATABASE_URL="postgresql://u:secretpw@db.example.com/x?sslmode=prefer"),
    dict(BACKUP_VERIFY_URL="postgresql://u:secretpw@db.example.com/x"), "same database"])
def test_badly_formed_settings_stop_it(env, store, bad):
    bad = dict(BACKUP_VERIFY_URL=env["site"]) if bad == "same database" else bad
    code, out = cli("daily", **bad)
    assert code != 0 and "Backup problem" in out and "secretpw" not in out and "Traceback" not in out and not store.kept


def test_check_passes_only_when_complete_and_claims_no_backup(env, store):
    code, out = cli("check")
    assert code == 0 and "no backup was made" in out and not store.kept


def test_workflow_rules():
    w = (ROOT / ".github/workflows/backup.yml").read_text()
    job = yaml.safe_load(w)["jobs"]["backup"]           # GitHub refuses a file that doesn't parse, and then nothing runs
    assert all(isinstance(x.get("run", x.get("uses")), str) for x in job["steps"]) and len(job["steps"]) == 6
    steps = re.split(r"\n      - ", w.split("    steps:", 1)[1])[1:]
    with_secrets = [x for x in steps if "secrets." in x]
    assert ["python backup.py check" in with_secrets[0], "python backup.py daily" in with_secrets[1], len(with_secrets)] == [True, True, 2]
    for n in backup.NEEDED + ["BACKUP_S3_REGION"]:
        assert all(f"          {n}: " in x for x in with_secrets), n
    assert all(re.search(r"uses: [\w/-]+@[0-9a-f]{40}  # v\d+\.\d+\.\d+$", x.split("\n")[0]) for x in steps if x.startswith("uses:"))
    assert re.search(r"image: postgres:[\d.]+@sha256:[0-9a-f]{64}\n", w) and "--require-hashes" in w
    assert w.count("permissions:") == 1 and "  contents: read\n" in w
    assert ": write" not in w and "pull_request" not in w and "persist-credentials: false" in w
    assert "continue-on-error" not in w and "::warning::" not in w and "log_min_messages=panic" in w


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
    code, out = cli("daily", BACKUP_DATABASE_URL=env["BACKUP_DATABASE_URL"].rsplit("/", 1)[0] + "/" + new_db().rsplit("/", 1)[1])
    assert code != 0 and "not the site's database" in out and not store.kept


def test_a_missing_row_is_noticed(env, tmp_path, monkeypatch):
    real = backup.fingerprint

    def one_more(cur):
        r = real(cur)
        r["tables"]["users"][0] += 1
        return r
    monkeypatch.setattr(backup, "fingerprint", one_more)
    backup.create(env["BACKUP_DATABASE_URL"], tmp_path / "b")
    monkeypatch.setattr(backup, "fingerprint", real)
    with pytest.raises(backup.Stop, match="tables do not match the original users"):
        backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])


def test_refuses_to_overwrite(env, tmp_path, monkeypatch):
    before = rows(env["site"])
    backup.create(env["BACKUP_DATABASE_URL"], tmp_path / "b")
    with pytest.raises(backup.Stop, match="own database"):
        backup.restore(tmp_path / "b", env["site"])
    monkeypatch.delenv("BACKUP_DATABASE_URL")
    with pytest.raises(backup.Stop, match="not empty"):             # even when it can't know which one is the site's
        backup.restore(tmp_path / "b", env["site"])
    monkeypatch.setenv("DATABASE_URL", env["site"])
    with pytest.raises(backup.Stop, match="own database"):
        backup.restore(tmp_path / "b", env["site"])
    assert rows(env["site"]) == before


@pytest.mark.parametrize("thing", ["create table t (i int)", "create sequence s", "create view v as select 1", "create type m as enum ('a')",
                                   "create function f() returns int language sql as 'select 1'"])
def test_a_target_with_anything_in_it_is_refused(env, tmp_path, thing):
    backup.create(env["BACKUP_DATABASE_URL"], tmp_path / "b")
    change(env["BACKUP_VERIFY_URL"], thing)
    with pytest.raises(backup.Stop, match="not empty"):
        backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])


# ---------- the comparison notices every kind of difference ----------
@pytest.mark.parametrize("damage", [
    "delete from reviews", "update users set name = name || 'x'", "update materials set data = data || 'x'::bytea",
    "create table extra (i int)", "select setval('users_id_seq', 999)", "alter table users alter column name set default 'x'",
    "alter table users alter column name type text", "alter table progress drop constraint progress_user_id_fkey",
    "alter table users add constraint c check (id > 0)", "create index extra_i on users (name)", "create view v as select 1 a",
    "create function f() returns int language sql as 'select 1'"])
def test_any_difference_after_restoring_is_noticed(env, tmp_path, monkeypatch, damage):
    backup.create(env["BACKUP_DATABASE_URL"], tmp_path / "b")
    real = backup.pg

    def damaged(*a, **k):
        real(*a, **k)
        change(env["BACKUP_VERIFY_URL"], damage)
    monkeypatch.setattr(backup, "pg", damaged)
    with pytest.raises(backup.Stop, match="do(es)? not match"):
        backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])


def test_a_sign_up_during_the_copy_is_not_a_false_alarm(env, tmp_path, monkeypatch):
    real = backup.pg

    def busy(*a, **k):
        change(env["site"], "insert into users (name, email, pw_hash, role) values ('n', 'during@example.com', 'x', 'student')")
        real(*a, **k)
    monkeypatch.setattr(backup, "pg", busy)
    backup.create(env["BACKUP_DATABASE_URL"], tmp_path / "b")
    monkeypatch.setattr(backup, "pg", real)
    m = backup.restore(tmp_path / "b", env["BACKUP_VERIFY_URL"])
    assert m["tables"]["users"][0] == 1 and len(rows(env["BACKUP_VERIFY_URL"])["users"][1]) == 1


def test_things_outside_the_backup_are_announced(env):
    change(env["site"], "create schema other; create table other.t (i int)")
    try:
        code, out = cli("daily")
        assert code == 0 and "Not in the backup: 1 other schemas and 0 extensions." in out, out
    finally:
        change(env["site"], "drop schema other cascade")


# ---------- names and marks ----------
def test_two_runs_never_share_a_name(env, new_db, store):
    assert cli("daily")[0] == 0 and cli("daily", BACKUP_VERIFY_URL=new_db())[0] == 0
    assert len(store.kept) == 4


def test_an_existing_name_is_never_overwritten(env, store, monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 2, 3, 4, 5, tzinfo=tz)
    monkeypatch.setattr(backup, "datetime", Fixed)
    monkeypatch.setattr(backup.secrets, "token_hex", lambda n: "00")
    for left in (".verified", ""):      # an old mark alone, or an old file
        store.kept = {"/b/english-ladder/2027-01-02-030405-00.tar.gpg" + left: b"old"}
        with pytest.raises(backup.Stop, match="already exists"):
            backup.daily()
        assert list(store.kept.values()) == [b"old"]


def test_an_old_mark_does_not_prove_another_file(env, store, tmp_path):
    assert cli("daily")[0] == 0
    copy, mark = sorted(store.kept)
    key, good = copy[3:], store.kept[copy]
    assert cli("fetch", key, str(tmp_path / "f"))[0] == 0
    store.kept[copy] = good + b"x"                                   # replaced by a file of another size
    assert cli("list")[1].strip().endswith("NOT PROVEN")
    assert "NOT PROVEN" in cli("fetch", key, str(tmp_path / "f"))[1]
    store.kept[copy] = good[:-1] + bytes([good[-1] ^ 1])             # same size, different content
    code, out = cli("fetch", key, str(tmp_path / "f"))
    assert code != 0 and "changed after the check" in out
    store.kept = {"/b/english-ladder/new.tar.gpg": good, "/b/english-ladder/new.tar.gpg.verified": store.kept[mark]}
    assert cli("list")[1].strip().endswith("NOT PROVEN")             # a mark moved to another name
    store.kept["/b/english-ladder/new.tar.gpg.verified"] = b"ok"
    assert cli("list")[1].strip().endswith("NOT PROVEN")


def test_wrong_passphrase_or_damaged_file(env, tmp_path, monkeypatch):
    f = tmp_path / "b"
    backup.create(env["BACKUP_DATABASE_URL"], f)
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


@pytest.mark.parametrize("extra", [{}, {"GITHUB_ACTIONS": "true", "BACKUP_DEBUG": "1"}])
def test_a_failed_restore_prints_no_student_data(env, tmp_path, extra):
    """The restore fails in the middle of real-looking rows, and PostgreSQL's own message quotes them."""
    change(env["site"], "create table twice (email text); grant select on twice to public;"
                        "insert into twice values ('child@example.com'), ('child@example.com')")
    fake = tmp_path
    (fake / "pg_restore").write_text("#!/bin/sh\ncase \"$*\" in *--list*) exec %s \"$@\";; esac\n"
                                     "echo 'DETAIL: Key (email)=(child@example.com) is duplicated.' >&2; exit 1\n" % shutil.which("pg_restore"))
    (fake / "pg_restore").chmod(0o755)
    code, out = cli("daily", "--counts", PATH=f"{fake}:{os.environ['PATH']}", **extra)
    assert code != 0 and "restoring the backup failed" in out and "child@example.com" not in out and "Traceback" not in out


def test_tools_do_not_receive_the_other_secrets(env, monkeypatch):
    seen = []
    monkeypatch.setattr(backup.subprocess, "run", lambda cmd, **k: seen.append(k["env"]) or type("R", (), dict(returncode=0, stdout=b"")))
    backup.pg("pg_dump", env["BACKUP_DATABASE_URL"], step="x")
    backup.gpg("p" * 20, step="x")
    assert "PGPASSWORD" in seen[0] and "PGPASSWORD" not in seen[1]
    assert not any(k.startswith("BACKUP_") for e in seen for k in e)


def test_errors_print_no_addresses(env):
    code, out = cli("create", "/tmp/never", BACKUP_DATABASE_URL="postgresql://someone:hidden-pw@127.0.0.1:1/privatename")
    assert code and not any(x in out for x in ("someone", "hidden-pw", "privatename"))


@pytest.mark.parametrize("url", [
    "postgresql://u:p@ep-a-1-pooler.eu.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
    "psql 'postgres://u:p@ep-a-1-pooler.eu.aws.neon.tech/neondb?sslmode=require'"])
def test_neon_addresses_are_understood(url):
    d = backup.parts(url)
    assert (d["host"], d["dbname"], d["sslmode"]) == ("ep-a-1.eu.aws.neon.tech", "neondb", "require")
