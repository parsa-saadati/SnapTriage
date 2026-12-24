"""Migrate the selected database and index the current product catalog."""
import os
from pathlib import Path

from . import db, routing
from .retrieval import seed


def grant_runtime(path):
    # Only the short-lived Compose initializer receives the database owner's credentials.
    with db.connection() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(31350741)")
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname='snaptriage_runtime'")
        if not cur.fetchone():
            cur.execute("CREATE ROLE snaptriage_runtime")
        cur.execute("""ALTER ROLE snaptriage_runtime LOGIN NOSUPERUSER NOCREATEDB
                       NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %s""",
                    (Path(path).read_text().strip(),))
        cur.execute("""
            GRANT USAGE ON SCHEMA public TO snaptriage_runtime;
            GRANT SELECT ON schema_migrations,operators,product_documents,document_chunks,
                index_runs TO snaptriage_runtime;
            GRANT SELECT,INSERT,DELETE ON operator_sessions TO snaptriage_runtime;
            GRANT SELECT,INSERT ON ticket_events,ticket_actions TO snaptriage_runtime;
            GRANT SELECT,INSERT,UPDATE ON tickets,model_calls,issue_exports TO snaptriage_runtime;
            GRANT SELECT,INSERT,UPDATE,DELETE ON jobs TO snaptriage_runtime;
            GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO snaptriage_runtime;
        """)


if __name__ == "__main__":
    routing.routes()
    db.migrate()
    seed()
    if path := os.getenv('SNAPTRIAGE_RUNTIME_PASSWORD_FILE'):
        grant_runtime(path)
