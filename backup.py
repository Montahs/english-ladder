"""Encrypted backups of the site's database, kept outside GitHub and Neon.

  python backup.py create FILE             read BACKUP_DATABASE_URL, write one encrypted file
  python backup.py restore FILE URL        restore into an EMPTY database, then compare every table with the original
  python backup.py daily                   create, upload, download again, restore into BACKUP_VERIFY_URL and compare
  python backup.py check                   are all the settings there and well formed? (connects to nothing)
  python backup.py list | fetch NAME FILE  see the stored backups and which ones were proven, or download one
  add --counts to print the number of rows in each table (never use it where the log is public)

Settings (environment variables only, never in the code):
  BACKUP_DATABASE_URL (the site's database, through a login that can only read; see BACKUP.md),
  BACKUP_PASSPHRASE (20+ characters; without it no backup can ever be opened),
  BACKUP_S3_ENDPOINT, BACKUP_S3_BUCKET, BACKUP_S3_KEY_ID, BACKUP_S3_SECRET, BACKUP_S3_REGION (default: auto),
  BACKUP_VERIFY_URL (an empty database on this same machine, for the daily restore check).
Needs pg_dump/pg_restore at least as new as the server, gpg, and for the storage commands boto3.
This script can't change the site's data: it refuses a login that could, opens it read-only, and never restores over it.
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tarfile
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from psycopg2.extensions import parse_dsn

PREFIX = "english-ladder/"
LOCAL = ("127.0.0.1", "localhost", "::1")
NEEDED = ["BACKUP_DATABASE_URL", "BACKUP_PASSPHRASE", "BACKUP_S3_ENDPOINT", "BACKUP_S3_BUCKET", "BACKUP_S3_KEY_ID",
          "BACKUP_S3_SECRET", "BACKUP_VERIFY_URL"]


class Stop(Exception):
    """A problem described in words that are safe to print in a public log."""


def setting(name):
    v = os.environ.get(name, "").strip()
    if not v:
        raise Stop(f"{name} is not set")
    return v


def parts(url):
    """Connection details. Neon's pooled address can't make a consistent copy, so the direct one is used."""
    found = re.search(r"postgres(?:ql)?(?:\+\w+)?://([^\s'\"]+)", url)    # also accepts Neon's "psql '...'" form
    try:
        d = parse_dsn("postgresql://" + found[1] if found else url)
    except psycopg2.Error:
        d = {}
    if not (d.get("host") and d.get("dbname")) or "," in d["host"] or "hostaddr" in d:
        raise Stop("a database address is not valid: it needs one server and a database name")
    d["host"] = re.sub(r"^([^.]+)-pooler\.", r"\1.", d["host"].lower())
    if d["host"] not in LOCAL and d.setdefault("sslmode", "require") not in ("require", "verify-ca", "verify-full"):
        raise Stop("refused: the database address allows an unencrypted connection (use sslmode=require)")
    return d


def same(a, b):
    """Do two addresses lead to the same database?"""
    a, b = ((d["host"], d.get("port", "5432"), d["dbname"]) for d in (parts(a), parts(b)))
    return a == b


def check():
    """Every setting, before anything is read, copied or uploaded. Names what is missing, never its value."""
    missing = [n for n in NEEDED if not os.environ.get(n, "").strip()]
    if missing:
        raise Stop("no backup was made. Missing settings: " + ", ".join(missing))
    passphrase()
    endpoint()
    parts(setting("BACKUP_DATABASE_URL"))
    not_the_site(setting("BACKUP_VERIFY_URL"))
    if parts(setting("BACKUP_VERIFY_URL"))["host"] not in LOCAL:
        raise Stop("refused: BACKUP_VERIFY_URL must be a throwaway database on this same machine")


def not_the_site(target):
    for name in ("BACKUP_DATABASE_URL", "DATABASE_URL"):
        if os.environ.get(name, "").strip() and same(os.environ[name], target):
            raise Stop("refused: the target is the site's own database")


def pg(tool, url, *args, step):
    """Run a PostgreSQL tool. The password goes through the environment, where other users can't see it."""
    d = parts(url)
    names = dict(host="PGHOST", port="PGPORT", user="PGUSER", password="PGPASSWORD", dbname="PGDATABASE", sslmode="PGSSLMODE",
                 channel_binding="PGCHANNELBINDING", options="PGOPTIONS")
    run([tool, *args], step, env={names[k]: v for k, v in d.items() if k in names})


def debugging():
    return os.environ.get("BACKUP_DEBUG") == "1" and not os.environ.get("GITHUB_ACTIONS")   # never in a public log


def run(cmd, step, env=None, **kw):
    """The tool gets only the settings it needs, never the other secrets."""
    base = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LD_LIBRARY_PATH") if k in os.environ}
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**base, **(env or {})}, **kw)
    if r.returncode:  # the tool's own message can hold names or emails, so it is shown only on request
        if debugging():
            sys.stderr.write(r.stderr.decode(errors="replace"))
        raise Stop(f"{step} failed (set BACKUP_DEBUG=1 on your own computer to see why)")
    return r.stdout


def gpg(passphrase, *args, step):
    r, w = os.pipe()
    with tempfile.TemporaryDirectory() as home:
        try:
            os.write(w, passphrase.encode() + b"\n")
            os.close(w)
            run(["gpg", "--homedir", home, "--batch", "--yes", "--quiet", "--pinentry-mode", "loopback",
                 "--passphrase-fd", str(r), *args], step, pass_fds=(r,))
        finally:
            os.close(r)


def passphrase():
    p = setting("BACKUP_PASSPHRASE")
    if len(p) < 20 or "\n" in p:
        raise Stop("BACKUP_PASSPHRASE must be one line of at least 20 characters")
    return p


def can_write(cur):
    """Could this login, or any role it can switch to, change the database?"""
    cur.execute("""
      select exists (
        select from pg_roles r where pg_has_role(r.oid, 'MEMBER') and (
          r.rolsuper or r.rolcreaterole or r.rolcreatedb or r.rolreplication
          or r.rolname in ('pg_write_all_data', 'pg_write_server_files', 'pg_execute_server_program', 'pg_maintain')
          or has_database_privilege(r.oid, current_database(), 'CREATE')
          or has_schema_privilege(r.oid, 'public', 'CREATE')
          or exists (select from pg_class c where c.relnamespace = 'public'::regnamespace and (c.relowner = r.oid or case
               when c.relkind in ('r','p','v','m','f') then has_table_privilege(r.oid, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE')
                    or has_any_column_privilege(r.oid, c.oid, 'INSERT,UPDATE')
               when c.relkind = 'S' then has_sequence_privilege(r.oid, c.oid, 'USAGE,UPDATE') else false end))))""")
    return cur.fetchone()[0]


def sequences(cur):
    cur.execute("select sequencename, coalesce(last_value, 0) from pg_sequences where schemaname='public' order by 1")
    return dict(cur.fetchall())


# the shape of the "public" schema; things that belong to an extension are left out, as pg_dump does
SHAPE = """
  select concat_ws(' ', 'column', c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, a.attidentity::text,
                   a.attgenerated::text, pg_get_expr(d.adbin, d.adrelid))
    from pg_attribute a join pg_class c on c.oid = a.attrelid left join pg_attrdef d on d.adrelid = c.oid and d.adnum = a.attnum
   where c.relnamespace = 'public'::regnamespace and c.relkind in ('r','p') and a.attnum > 0 and not a.attisdropped
  union all select 'constraint ' || conrelid::regclass || ' ' || conname || ' ' || pg_get_constraintdef(oid) from pg_constraint
   where connamespace = 'public'::regnamespace and contype in ('p','u','f','c','x')
  union all select 'index ' || indexdef from pg_indexes where schemaname = 'public'
  union all select 'view ' || c.relname || ' ' || pg_get_viewdef(c.oid) from pg_class c
   where c.relnamespace = 'public'::regnamespace and c.relkind in ('v','m')
     and not exists (select from pg_depend where objid = c.oid and deptype = 'e')
  union all select 'function ' || pg_get_functiondef(p.oid) from pg_proc p
   where p.pronamespace = 'public'::regnamespace and p.prokind in ('f','p')
     and not exists (select from pg_depend where objid = p.oid and deptype = 'e')
  union all select 'trigger ' || pg_get_triggerdef(t.oid) from pg_trigger t join pg_class c on c.oid = t.tgrelid
   where c.relnamespace = 'public'::regnamespace and not t.tgisinternal
  order by 1"""


def fingerprint(cur):
    """Rows and a checksum of the full contents of every table, the sequences, and the shape of the schema."""
    cur.execute("set local timezone='UTC'; set local datestyle='ISO'; set local bytea_output='hex'; set local extra_float_digits=1")
    cur.execute("select tablename from pg_tables where schemaname='public' order by 1")
    tables = {}
    for (t,) in cur.fetchall():
        name = t.replace('"', '""')
        cur.execute(f"""select count(*), md5(coalesce(string_agg(h, '' order by h), ''))
                        from (select md5(x::text) h from public."{name}" x) s""")
        tables[t] = list(cur.fetchone())
    cur.execute(SHAPE)
    shape = [r[0] for r in cur.fetchall()]
    return dict(tables=tables, shape=shape, sequences=sequences(cur))


def left_out(cur):
    """How much of the database is outside the "public" schema, and so outside the backup."""
    cur.execute("""select (select count(distinct schemaname) from pg_tables
                            where schemaname not in ('public', 'information_schema') and schemaname not like 'pg\\_%'),
                          (select count(*) from pg_extension where extname <> 'plpgsql')""")
    return cur.fetchone()


def connect(url):
    return psycopg2.connect(connect_timeout=30, **parts(url))


def create(url, out):
    """One consistent moment: the checksums and the copy are taken from the same database snapshot."""
    secret = passphrase()
    with tempfile.TemporaryDirectory() as tmp, closing(connect(url)) as con:
        tmp = Path(tmp)
        con.set_session(isolation_level="REPEATABLE READ", readonly=True)
        cur = con.cursor()
        if can_write(cur):
            raise Stop("refused: this login can change the site's database. Use a login that can only read (see BACKUP.md)")
        cur.execute("select pg_export_snapshot()")
        snap = cur.fetchone()[0]
        made = fingerprint(cur)
        if "users" not in made["tables"]:
            raise Stop("this is not the site's database: it has no users table")
        pg("pg_dump", url, "--format=custom", "--no-owner", "--no-privileges", "--schema=public",
           f"--snapshot={snap}", f"--file={tmp / 'db.dump'}", step="copying the database")
        # sequences ignore snapshots: if someone signs up during the copy, the copy may hold any value in between
        made["sequences"] = {k: [made["sequences"].get(k, v), v] for k, v in sequences(cur).items()}
        made["left_out"] = left_out(cur)
        con.rollback()
        made["taken"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        made["sha256"] = sha(tmp / "db.dump")
        (tmp / "manifest.json").write_text(json.dumps(made))
        with tarfile.open(tmp / "all.tar", "w") as t:
            t.add(tmp / "db.dump", "db.dump")
            t.add(tmp / "manifest.json", "manifest.json")
        gpg(secret, "--symmetric", "--cipher-algo", "AES256", "--s2k-digest-algo", "SHA512", "--s2k-count", "65011712",
            "--compress-algo", "none", "--output", str(out), str(tmp / "all.tar"), step="encrypting the backup")
    return made


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def restore(file, target):
    """Into an empty database only. Raises Stop unless every table matches the original exactly."""
    not_the_site(target)
    with tempfile.TemporaryDirectory() as tmp, closing(connect(target)) as con:
        tmp = Path(tmp)
        cur = con.cursor()
        cur.execute("""select (select count(*) from pg_class where relnamespace='public'::regnamespace)
                            + (select count(*) from pg_proc where pronamespace='public'::regnamespace)
                            + (select count(*) from pg_type where typnamespace='public'::regnamespace)""")
        if cur.fetchone()[0]:
            raise Stop("refused: the target database is not empty")
        con.rollback()
        gpg(passphrase(), "--decrypt", "--output", str(tmp / "all.tar"), str(file),
            step="opening the backup (wrong passphrase or damaged file)")
        with tarfile.open(tmp / "all.tar") as t:
            t.extract("db.dump", tmp, filter="data")
            t.extract("manifest.json", tmp, filter="data")
        want = json.loads((tmp / "manifest.json").read_text())
        if sha(tmp / "db.dump") != want["sha256"]:
            raise Stop("the copy inside the backup is damaged")
        # every new database already has the "public" schema, so skip the line that creates it
        toc = run(["pg_restore", "--list", str(tmp / "db.dump")], "reading the backup").decode()
        (tmp / "toc").write_text("\n".join(x for x in toc.splitlines() if not re.search(r" (SCHEMA|COMMENT) - (SCHEMA )?public ", x)))
        pg("pg_restore", target, "--no-owner", "--no-privileges", "--exit-on-error", "--single-transaction",
           f"--use-list={tmp / 'toc'}", f"--dbname={parts(target)['dbname']}", str(tmp / "db.dump"), step="restoring the backup")
        got = fingerprint(cur)
        con.rollback()
    wrong = [t for t in want["tables"] | got["tables"] if got["tables"].get(t) != want["tables"].get(t)]
    if wrong:
        raise Stop("the restored tables do not match the original " + " ".join(sorted(wrong)))
    if got["shape"] != want["shape"]:
        raise Stop("the restored columns, constraints, indexes, views, functions or triggers do not match the original")
    if got["sequences"].keys() != want["sequences"].keys() or any(
            not lo <= got["sequences"][k] <= hi for k, (lo, hi) in want["sequences"].items()):
        raise Stop("the restored sequences do not match the original")
    return want


# ---------- storage: any S3-compatible service (Cloudflare R2, Backblaze B2, AWS S3...) ----------
def endpoint():
    url = setting("BACKUP_S3_ENDPOINT")
    if not url.startswith("https://") and not re.match(r"http://(127\.0\.0\.1|localhost)[:/]", url):
        raise Stop("BACKUP_S3_ENDPOINT must start with https://")
    return url


def bucket():
    import boto3
    from botocore.config import Config
    s3 = boto3.client("s3", endpoint_url=endpoint(), region_name=os.environ.get("BACKUP_S3_REGION") or "auto",
                      aws_access_key_id=setting("BACKUP_S3_KEY_ID"), aws_secret_access_key=setting("BACKUP_S3_SECRET"),
                      config=Config(request_checksum_calculation="when_required", response_checksum_validation="when_required",
                                    s3={"addressing_style": "path"}))
    return s3, setting("BACKUP_S3_BUCKET")


def stored(s3, name, prefix):
    return {o["Key"]: o["Size"] for page in s3.get_paginator("list_objects_v2").paginate(Bucket=name, Prefix=prefix)
            for o in page.get("Contents", [])}


def proven_by(s3, name, key, size):
    """The checksum in this file's mark, or None when there is no mark or it was made for a different file."""
    try:
        mark = json.loads(s3.get_object(Bucket=name, Key=key + ".verified")["Body"].read())
        return mark["sha256"] if (mark["file"], mark["size"]) == (key, size) else None
    except (s3.exceptions.ClientError, ValueError, KeyError, TypeError):
        return None


def daily():
    """Fails loudly unless today's file is in the storage AND restores to an exact copy.
    Only then is NAME.verified stored beside it. The mark names the exact file it proves (see proven_by)."""
    check()
    s3, name = bucket()
    key = f"{PREFIX}{datetime.now(timezone.utc):%Y-%m-%d-%H%M%S}-{secrets.token_hex(4)}.tar.gpg"
    if stored(s3, name, key):
        raise Stop("refused: a backup with this name already exists")
    with tempfile.TemporaryDirectory() as tmp:
        up, down = Path(tmp) / "up", Path(tmp) / "down"
        create(setting("BACKUP_DATABASE_URL"), up)
        s3.upload_file(str(up), name, key)
        s3.download_file(name, key, str(down))
        if sha(up) != sha(down):
            raise Stop("the stored file differs from the one that was sent")
        m = restore(down, setting("BACKUP_VERIFY_URL"))
        mark = dict(file=key, size=down.stat().st_size, sha256=sha(down), taken=m["taken"])
        s3.put_object(Bucket=name, Key=key + ".verified", Body=json.dumps(mark).encode())
        return key, m


def main(argv):
    show, argv = "--counts" in argv, [a for a in argv if a != "--counts"]
    m = None
    match argv:
        case ["create", out]:
            m = create(setting("BACKUP_DATABASE_URL"), out)
            print(f"Created an encrypted backup of {len(m['tables'])} tables. It is not proven until you restore it.")
        case ["restore", file, url]:
            m = restore(file, url)
            print(f"Restored. All {len(m['tables'])} tables match the original ({m['taken']}).")
        case ["daily"]:
            key, m = daily()
            print(f"BACKUP PROVEN: {key} was uploaded, downloaded again and restored. All {len(m['tables'])} tables match.")
        case ["check"]:
            check()
            print("All settings are present. Nothing was connected to, and no backup was made.")
        case ["list"]:
            s3, name = bucket()
            found = stored(s3, name, PREFIX)
            for k in sorted(k for k in found if not k.endswith(".verified")):
                print(k, f"{found[k] / 1e6:.1f} MB", "proven" if proven_by(s3, name, k, found[k]) else "NOT PROVEN")
        case ["fetch", key, out]:
            s3, name = bucket()
            s3.download_file(name, key, out)
            good = proven_by(s3, name, key, os.path.getsize(out))
            if good and good != sha(out):
                raise Stop("this file is not the one that was proven: it was changed after the check")
            print("Downloaded.", "It is the exact file that was proven." if good else "NOT PROVEN: this file was never checked.")
        case _:
            raise Stop(__doc__)
    if m and any(m["left_out"]):
        print("Not in the backup: {} other schemas and {} extensions.".format(*m["left_out"]))
    if show and m and not os.environ.get("GITHUB_ACTIONS"):
        print(*(f"{t}: {n}" for t, (n, _) in m["tables"].items()), sep="\n")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Stop as e:
        sys.exit(f"Backup problem: {e}")
    except Exception as e:  # its text can hold addresses or data, and this log may be public
        if debugging():
            raise
        sys.exit(f"Backup problem: {type(e).__name__}")
