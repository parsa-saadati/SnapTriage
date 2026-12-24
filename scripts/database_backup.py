"""Back up Compose PostgreSQL, restore into a new database, and compare a ticket."""

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "snaptriage"


def postgres(*args, **options):
    return subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", *args],
        cwd=ROOT,
        check=True,
        **options,
    )


def backup(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(path)
    # A failed/interrupted dump must never appear under the final archive name.
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        pending = Path(temp) / "backup.dump"
        with pending.open("xb") as archive:
            pending.chmod(0o600)
            postgres(
                "pg_dump",
                "-U",
                SOURCE,
                "-Fc",
                "--exclude-table-data=public.operator_sessions",
                "-d",
                SOURCE,
                stdout=archive,
            )
            archive.flush()
            os.fsync(archive.fileno())
        os.link(pending, path)  # Atomic publication; also rejects concurrent overwrite.
    print(f"Backup saved: {path} ({path.stat().st_size} bytes)", flush=True)


def new_db_name(value):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", value) or value in {
        SOURCE,
        "postgres",
        "template0",
        "template1",
    }:
        raise ValueError("Choose a new lowercase PostgreSQL database name.")
    return value


def restore(path, database):
    new_db_name(database)
    with Path(path).open("rb") as archive:
        postgres("pg_restore", "--list", stdin=archive, stdout=subprocess.DEVNULL)
        archive.seek(0)
        # createdb fails if the destination exists. No restore can reach an existing DB.
        postgres("createdb", "-U", SOURCE, "--template=template0", database)
        postgres(
            "pg_restore",
            "-U",
            SOURCE,
            "--single-transaction",
            "--exit-on-error",
            "--no-owner",
            "--no-acl",
            "-d",
            database,
            stdin=archive,
        )
    print(f"Restored into new database {database}", flush=True)


def snapshot(database, ticket):
    # Canonical JSON includes raw bytes, observations, evidence, timestamps and the outbox.
    # Return only hashes/counts to the operator, including when a comparison fails.
    query = """
        WITH sample AS (
            SELECT t.*, coalesce((SELECT jsonb_agg(to_jsonb(e) ORDER BY seq)
                FROM ticket_events e WHERE e.ticket_id=t.id), '[]') AS history,
                coalesce((SELECT jsonb_agg(to_jsonb(a) ORDER BY revision)
                FROM ticket_actions a WHERE a.ticket_id=t.id), '[]') AS actions,
                coalesce((SELECT jsonb_agg(to_jsonb(c) ORDER BY c.id)
                FROM model_calls c WHERE c.ticket_id=t.id), '[]') AS calls,
                coalesce((SELECT jsonb_agg(to_jsonb(x) ORDER BY repo)
                FROM issue_exports x WHERE x.ticket_id=t.id), '[]') AS exports
            FROM tickets t WHERE t.id=:'ticket'::uuid
        ) SELECT jsonb_build_object(
            'ticket', id, 'status', status, 'evidence', jsonb_array_length(outcome->'evidence'),
            'actions', jsonb_array_length(actions), 'events', jsonb_array_length(history), 'image_bytes', coalesce(octet_length(image_data),0),
            'published', (SELECT count(*) FROM jsonb_array_elements(exports) x
                          WHERE x->>'state'='published' AND x->>'url' IS NOT NULL),
            'sha256', encode(sha256(convert_to(to_jsonb(sample)::text, 'UTF8')), 'hex')
        ) FROM sample;
    """
    response = postgres(
        "psql",
        "-XAt",
        "-v",
        "ON_ERROR_STOP=1",
        "-v",
        f"ticket={ticket}",
        "-U",
        SOURCE,
        "-d",
        database,
        input=query,
        text=True,
        stdout=subprocess.PIPE,
    )
    if not response.stdout.strip():
        raise ValueError(f"Ticket {ticket} missing in {database}")
    return json.loads(response.stdout)


def verify(database, ticket, require_issue=False):
    new_db_name(database)
    before = snapshot(SOURCE, ticket)
    after = snapshot(database, ticket)
    if before != after:
        raise ValueError(f"Restored ticket {ticket} differs from the source.")
    if (
        not after["events"]
        or not after["evidence"]
        or (require_issue and not after["published"])
    ):
        raise ValueError(
            "The sample does not contain the history, evidence or publication requested."
        )
    print(json.dumps(after, sort_keys=True), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("backup").add_argument("archive", type=Path)
    target = commands.add_parser("restore")
    target.add_argument("archive", type=Path)
    target.add_argument("database", type=new_db_name)
    check = commands.add_parser("verify")
    check.add_argument("database", type=new_db_name)
    check.add_argument("ticket", type=UUID)
    check.add_argument("--require-issue", action="store_true")
    args = parser.parse_args()
    if args.command == "backup":
        backup(args.archive)
    elif args.command == "restore":
        restore(args.archive, args.database)
    else:
        verify(args.database, args.ticket, args.require_issue)


if __name__ == "__main__":
    main()
