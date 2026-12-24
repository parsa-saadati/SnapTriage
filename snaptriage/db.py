import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor

from .privacy import scrub


@contextmanager
def connection():
    options = {}
    if not os.getenv("DATABASE_URL") and os.getenv("SNAPTRIAGE_DB_PASSWORD_FILE"):
        options["password"] = Path(os.environ["SNAPTRIAGE_DB_PASSWORD_FILE"]).read_text().strip()
    conn = psycopg2.connect(os.getenv("DATABASE_URL", ""), connect_timeout=5, **options)
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            yield cursor
    finally:
        conn.close()


def migrate():
    with connection() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(31350741)")
        cur.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version text PRIMARY KEY, applied_at timestamptz DEFAULT now())")
        cur.execute("SELECT version FROM schema_migrations")
        applied = {row["version"] for row in cur.fetchall()}
        for path in sorted(Path(__file__).parent.glob("[0-9][0-9][0-9]_*.sql")):
            if path.name not in applied:
                cur.execute(path.read_text(encoding="utf-8"))
                cur.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (path.name,))


class KeyConflict(Exception):
    pass


def submit(environment, description, log_text, key, image_data=None, image_mime=None, image_hash=None):
    parts = [description, log_text]
    if image_data is not None:
        parts.append(image_hash or hashlib.sha256(image_data).hexdigest())
    payload = json.dumps(parts, ensure_ascii=False).encode()
    digest = hashlib.sha256(payload).hexdigest()
    with connection() as cur:
        cur.execute("""
            INSERT INTO tickets(id,environment,description,log_text,request_key,request_hash,image_data,image_mime)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (environment,request_key) DO NOTHING RETURNING id,status
        """, (str(uuid.uuid4()), environment, scrub(description), scrub(log_text), key, digest, image_data, image_mime))
        row = cur.fetchone()
        if row:
            stage = "log" if log_text else "image"
            cur.execute("INSERT INTO jobs(ticket_id,stage) VALUES (%s,%s)", (row["id"], stage))
            cur.execute("INSERT INTO ticket_events(ticket_id,stage,attempt,event) VALUES (%s,%s,0,'queued')",
                        (row["id"], stage))
        else:
            cur.execute("""
                SELECT id,status,request_hash FROM tickets
                WHERE environment=%s AND request_key=%s
            """, (environment, key))
            row = cur.fetchone()
            if row["request_hash"] != digest:
                raise KeyConflict()
        return {"id": row["id"], "status": row["status"], "url": f"/v1/tickets/{row['id']}"}


def fetch(environment, ticket_id):
    with connection() as cur:
        cur.execute("""
            SELECT id,description,status,created_at,updated_at,outcome,observations,raw_purged_at,
                   assignee,resolved_at,revision FROM tickets
            WHERE id=%s AND environment=%s
        """, (str(ticket_id), environment))
        ticket = cur.fetchone()
        if ticket:
            cur.execute("SELECT stage,attempt,event,at,reason,next_run FROM ticket_events WHERE ticket_id=%s ORDER BY seq",
                        (str(ticket_id),))
            ticket["history"] = cur.fetchall()
            cur.execute("""SELECT actor,action,at,revision FROM ticket_actions
                           WHERE ticket_id=%s AND revision<=%s ORDER BY revision""",
                        (str(ticket_id), ticket["revision"]))
            ticket["actions"] = cur.fetchall()
        return ticket


def list_tickets(environment, status, severity, owner_team, limit, offset, q="", scope=None, username=None):
    with connection() as cur:
        cur.execute("""
            SELECT id,description,status,created_at,updated_at,assignee,resolved_at,revision,
                   outcome->>'severity' AS severity, outcome->>'owner_team' AS owner_team
              FROM tickets
             WHERE environment=%s
               AND (%s IS NULL OR status=%s)
               AND (%s IS NULL OR outcome->>'severity'=%s)
               AND (%s IS NULL OR outcome->>'owner_team'=%s)
               AND (strpos(lower(description),lower(%s)) > 0 OR starts_with(id::text,lower(%s)))
               AND (%s IS NULL OR CASE %s
                    WHEN 'mine' THEN assignee=%s AND resolved_at IS NULL
                    WHEN 'unassigned' THEN assignee IS NULL
                    WHEN 'open' THEN resolved_at IS NULL
                    WHEN 'resolved' THEN resolved_at IS NOT NULL END)
             ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s
        """, (environment, status, status, severity, severity, owner_team, owner_team,
              q, q, scope, scope, username, limit + 1, offset))
        rows = cur.fetchall()
    return {"items": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None}


def status_counts(environment):
    with connection() as cur:
        cur.execute("SELECT status,count(*) AS n FROM tickets WHERE environment=%s GROUP BY status",
                    (environment,))
        counts = {row["status"]: row["n"] for row in cur.fetchall()}
    return {"ticket_count": sum(counts.values()), "by_status": counts}


if __name__ == "__main__":
    migrate()
