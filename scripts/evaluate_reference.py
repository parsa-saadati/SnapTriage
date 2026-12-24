"""Evaluate the reference set in a disposable PostgreSQL schema, without cloud calls."""

import json
import os
from pathlib import Path
import sys
import uuid
from unittest.mock import patch

from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fixtures import load_parts
from snaptriage import db, retrieval, uploads
from snaptriage.worker import process_one


def main():
    schema = "evaluation_" + uuid.uuid4().hex
    gold = json.loads((ROOT / "evaluation/expected.json").read_text(encoding="utf8"))
    with db.connection() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with patch.dict(
            os.environ,
            PGOPTIONS="-c search_path=" + schema,
            SNAPTRIAGE_VISION="offline",
            SNAPTRIAGE_TRIAGE="offline",
        ):
            db.migrate()
            retrieval.seed()
            scores = dict(top3=0, severity=0, team=0, critical=0, review=0)
            for case in sorted(gold):
                p = load_parts(case)
                want = gold[case]
                raw, mime = (
                    uploads.sanitize(p["image"][1], p["image"][2])
                    if "image" in p
                    else (None, None)
                )
                ticket = db.submit(
                    "evaluation",
                    p["description"][1],
                    p.get("log_text", (None, ""))[1],
                    None,
                    raw,
                    mime,
                )
                for _ in range(7):
                    if not process_one():
                        break
                got = db.fetch("evaluation", ticket["id"])
                outcome = got["outcome"] or {}
                refs = [r["doc_id"] for r in got["observations"].get("search", [])]
                scores["top3"] += int(
                    want["doc_id"] is not None and want["doc_id"] in refs
                )
                for metric, field in [("team", "owner_team"), ("severity", "severity")]:
                    scores[metric] += int(
                        want["status"] == "Ready" and outcome.get(field) == want[field]
                    )
                scores["critical"] += int(
                    want["severity"] == "Critical"
                    and outcome.get("severity") == "Critical"
                )
                scores["review"] += int(
                    want["status"] == got["status"] == "Needs Human Review"
                )
                print(
                    case,
                    got["status"],
                    outcome.get("severity"),
                    outcome.get("owner_team"),
                    refs,
                    flush=True,
                )
                if case == "08":
                    assert outcome.get("chunk_id", "").startswith("D2:")
                    assert any(e["source"].startswith("image:") for e in outcome["evidence"])
                if case == "18":
                    assert (
                        got["status"] == "Ready" and outcome["related_doc_url"] is None
                    )
            print(json.dumps(scores), flush=True)
            assert (
                scores["top3"] >= 13 and min(scores["severity"], scores["team"]) >= 15
            )
            assert scores["critical"] == 4 and scores["review"] == 3
    finally:
        with db.connection() as cur:
            cur.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
            )


if __name__ == "__main__":
    main()
