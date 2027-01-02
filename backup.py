"""Encrypted backups of the site's database, kept outside GitHub and Neon.

  python backup.py create FILE             read DATABASE_URL, write one encrypted file
  python backup.py restore FILE URL        restore into an EMPTY database, then compare every table with the original
  python backup.py daily                   create, upload, download again, restore into BACKUP_VERIFY_URL and compare
  python backup.py check                   are all the settings there and well formed? (connects to nothing)
  python backup.py list | fetch NAME FILE  see the stored backups and which ones were proven, or download one
  add --counts to print the number of rows in each table (never use it where the log is public)

Settings (environment variables only, never in the code):
  DATABASE_URL, BACKUP_PASSPHRASE (20+ characters; without it no backup can ever be opened),
  BACKUP_S3_ENDPOINT, BACKUP_S3_BUCKET, BACKUP_S3_KEY_ID, BACKUP_S3_SECRET, BACKUP_S3_REGION (default: auto),
  BACKUP_VERIFY_URL (an empty database for the daily restore check).
Needs pg_dump/pg_restore at least as new as the server, gpg, and for the storage commands boto3.
This script never changes DATABASE_URL's data: it opens it read-only, and refuses to restore over it.
"""
import hashlib
import json
import os
import re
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
NEEDED = ["DATABASE_URL", "BACKUP_PASSPHRASE", "BACKUP_S3_ENDPOINT", "BACKUP_S3_BUCKET", "BACKUP_S3_KEY_ID",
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
    if not (d.get("host") and d.get("dbname")):
        raise Stop("a database address is not valid: it needs a server and a database name")
    d["host"] = re.sub(r"^([^.]+)-pooler\.", r"\1.", d["host"])
    return d


def same(a, b):
    """Do two addresses lead to the same database?"""
    a, b = ((d["host"].lower(), d.get("port", "5432"), d["dbname"]) for d in (parts(a), parts(b)))
    return a == b


def check():
    """Every setting, before anything is read, copied or uploaded. Names what is missing, never its value."""
    missing = [n for n in NEEDED if not os.environ.get(n, "").strip()]
    if missing:
        raise Stop("no backup was made. Missing settings: " + ", ".join(missing))
    passphrase()
    endpoint()
    if same(setting("DATABASE_URL"), setting("BACKUP_VERIFY_URL")):
        raise Stop("refused: BACKUP_VERIFY_URL is the site's own database")


def pg(tool, url, *args, step):
    """Run a PostgreSQL tool. The password goes through the environment, where other users can't see it."""
    d = parts(url)
    names = dict(host="PGHOST", port="PGPORT", user="PGUSER", password="PGPASSWORD", dbname="PGDATABASE", sslmode="PGSSLMODE",
                 channel_binding="PGCHANNELBINDING", options="PGOPTIONS")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update({names[k]: v for k, v in d.items() if k in names})
    run([tool, *args], step, env=env)


def run(cmd, step, **kw):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    if r.returncode:  # the tool's own message can hold names or emails, so it is shown only on request
        if os.environ.get("BACKUP_DEBUG") == "1":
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
    if len(p) < 20:
        raise Stop("BACKUP_PASSPHRASE must be at least 20 characters")
    return p


def fingerprint(cur):
    """Rows and a checksum of the full contents of every table, plus sequences, constraints and indexes."""
    cur.execute("set local timezone='UTC'; set local datestyle='ISO'; set local bytea_output='hex'; set local extra_float_digits=1")
    cur.execute("select tablename from pg_tables where schemaname='public' order by 1")
    tables = {}
    for (t,) in cur.fetchall():
        name = t.replace('"', '""')
        cur.execute(f"""select count(*), md5(coalesce(string_agg(h, '' order by h), ''))
                        from (select md5(x::text) h from public."{name}" x) s""")
        tables[t] = list(cur.fetchone())
    cur.execute("select sequencename, last_value from pg_sequences where schemaname='public' order by 1")
    seqs = {k: v for k, v in cur.fetchall()}
    cur.execute("""select conrelid::regclass::text || ' ' || pg_get_constraintdef(oid) from pg_constraint
                   where connamespace='public'::regnamespace and contype in ('p','u','f','c')
                   union all select indexdef from pg_indexes where schemaname='public' order by 1""")
    return dict(tables=tables, sequences=seqs, rules=[r[0] for r in cur.fetchall()])


def connect(url):
    return psycopg2.connect(connect_timeout=30, **parts(url))


def create(url, out):
    """One consistent moment: the checksums and the copy are taken from the same database snapshot."""
    secret = passphrase()
    with tempfile.TemporaryDirectory() as tmp, closing(connect(url)) as con:
        tmp = Path(tmp)
        con.set_session(isolation_level="REPEATABLE READ", readonly=True)
        cur = con.cursor()
        cur.execute("select pg_export_snapshot()")
        snap = cur.fetchone()[0]
        made = fingerprint(cur)
        if "users" not in made["tables"]:
            raise Stop("this is not the site's database: it has no users table")
        pg("pg_dump", url, "--format=custom", "--no-owner", "--no-privileges", "--schema=public",
           f"--snapshot={snap}", f"--file={tmp / 'db.dump'}", step="copying the database")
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
    live = os.environ.get("DATABASE_URL", "").strip()
    if live and same(live, target):
        raise Stop("refused: the target is the site's own database")
    with tempfile.TemporaryDirectory() as tmp, closing(connect(target)) as con:
        tmp = Path(tmp)
        cur = con.cursor()
        cur.execute("""select count(*) from pg_class where relnamespace='public'::regnamespace
                       and relkind in ('r','p','v','m','S','f')""")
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
    for what in ("tables", "sequences", "rules"):
        if got[what] != want[what]:
            names = [t for t in want["tables"] if got["tables"].get(t) != want["tables"][t]] if what == "tables" else []
            raise Stop(f"the restored {what} do not match the original {' '.join(names)}".strip())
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


def daily():
    """Fails loudly unless today's file is in the storage AND restores to an exact copy.
    Only then is NAME.verified stored beside it, so a file without that mark was never proven."""
    check()
    s3, name = bucket()
    key = f"{PREFIX}{datetime.now(timezone.utc):%Y-%m-%d-%H%M%S}.tar.gpg"
    with tempfile.TemporaryDirectory() as tmp:
        up, down = Path(tmp) / "up", Path(tmp) / "down"
        create(setting("DATABASE_URL"), up)
        s3.upload_file(str(up), name, key)
        s3.download_file(name, key, str(down))
        if sha(up) != sha(down):
            raise Stop("the stored file differs from the one that was sent")
        m = restore(down, setting("BACKUP_VERIFY_URL"))
        s3.put_object(Bucket=name, Key=key + ".verified", Body=f"{sha(down)} {m['taken']}\n".encode())
        return key, m


def main(argv):
    show, argv = "--counts" in argv, [a for a in argv if a != "--counts"]
    m = None
    match argv:
        case ["create", out]:
            m = create(setting("DATABASE_URL"), out)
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
            found = {o["Key"]: o["Size"] for page in s3.get_paginator("list_objects_v2").paginate(Bucket=name, Prefix=PREFIX)
                     for o in page.get("Contents", [])}
            for k in sorted(k for k in found if not k.endswith(".verified")):
                print(k, f"{found[k] / 1e6:.1f} MB", "proven" if k + ".verified" in found else "NOT PROVEN")
        case ["fetch", key, out]:
            s3, name = bucket()
            s3.download_file(name, key, out)
        case _:
            raise Stop(__doc__)
    if show and m:
        print(*(f"{t}: {n}" for t, (n, _) in m["tables"].items()), sep="\n")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Stop as e:
        sys.exit(f"Backup problem: {e}")
    except Exception as e:  # its text can hold addresses or data, and this log may be public
        if os.environ.get("BACKUP_DEBUG") == "1":
            raise
        sys.exit(f"Backup problem: {type(e).__name__}")
