"""Encrypted backups of the site's database, kept outside GitHub and Neon.

  python backup.py create FILE             read DATABASE_URL, write one encrypted file
  python backup.py restore FILE URL        restore into an EMPTY database, then compare every table with the original
  python backup.py daily                   create, upload, download again, restore into BACKUP_VERIFY_URL and compare
  python backup.py list | fetch NAME FILE  see or download the stored backups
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


class Stop(Exception):
    """A problem described in words that are safe to print in a public log."""


def setting(name):
    v = os.environ.get(name, "").strip()
    if not v:
        raise Stop(f"{name} is not set")
    return v


def parts(url):
    """Connection details. Neon's pooled address can't make a consistent copy, so the direct one is used."""
    try:
        d = parse_dsn(re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql://", url.strip().strip("'\"")))
    except psycopg2.Error:
        raise Stop("the database address is not valid") from None
    d["host"] = re.sub(r"^([^.]+)-pooler\.", r"\1.", d.get("host", "localhost"))
    return d


def pg(tool, url, *args, step):
    """Run a PostgreSQL tool. The password goes through the environment, where other users can't see it."""
    d = parts(url)
    names = dict(host="PGHOST", port="PGPORT", user="PGUSER", password="PGPASSWORD", dbname="PGDATABASE", sslmode="PGSSLMODE")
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
        if not made["tables"]:
            raise Stop("the database has no tables, so there is nothing to back up")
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
    same = lambda d: (d["host"].lower(), d.get("port", "5432"), d.get("dbname"))
    live = os.environ.get("DATABASE_URL", "").strip()
    if live and same(parts(live)) == same(parts(target)):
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
def bucket():
    import boto3
    from botocore.config import Config
    url = setting("BACKUP_S3_ENDPOINT")
    if not url.startswith("https://") and not re.match(r"http://(127\.0\.0\.1|localhost)[:/]", url):
        raise Stop("BACKUP_S3_ENDPOINT must start with https://")
    s3 = boto3.client("s3", endpoint_url=url, region_name=os.environ.get("BACKUP_S3_REGION") or "auto",
                      aws_access_key_id=setting("BACKUP_S3_KEY_ID"), aws_secret_access_key=setting("BACKUP_S3_SECRET"),
                      config=Config(request_checksum_calculation="when_required", response_checksum_validation="when_required",
                                    s3={"addressing_style": "path"}))
    return s3, setting("BACKUP_S3_BUCKET")


def daily():
    """Fails loudly unless today's file is in the storage AND restores to an exact copy."""
    src, check = setting("DATABASE_URL"), setting("BACKUP_VERIFY_URL")
    passphrase()
    s3, name = bucket()
    key = f"{PREFIX}{datetime.now(timezone.utc):%Y-%m-%d-%H%M%S}.tar.gpg"
    with tempfile.TemporaryDirectory() as tmp:
        up, down = Path(tmp) / "up", Path(tmp) / "down"
        create(src, up)
        s3.upload_file(str(up), name, key)
        s3.download_file(name, key, str(down))
        if sha(up) != sha(down):
            raise Stop("the stored file differs from the one that was sent")
        return key, restore(down, check)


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
            print(f"Stored {key}. Downloaded and restored it: all {len(m['tables'])} tables match.")
        case ["list"]:
            s3, name = bucket()
            for page in s3.get_paginator("list_objects_v2").paginate(Bucket=name, Prefix=PREFIX):
                for o in page.get("Contents", []):
                    print(o["Key"], f"{o['Size'] / 1e6:.1f} MB")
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
