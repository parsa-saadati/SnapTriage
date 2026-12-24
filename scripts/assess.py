"""Evaluate the actual worker on synthetic reference or held-out tickets, in an isolated schema."""

import argparse
import json
import os
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fixtures import load_parts
from snaptriage import db, model_triage, retrieval, uploads, usage, vision
from snaptriage.worker import process_one

MODEL = "gemini-3.1-flash-lite"
TARIFF = {
    "version": "standard-2026-11-30",
    "input": 0.25,
    "cached": 0.025,
    "output": 1.5,
}


def samples(dataset):
    if dataset == "reference":
        gold = json.loads(
            (ROOT / "evaluation/expected.json").read_text(encoding="utf8")
        )
        for case, expected in sorted(gold.items()):
            yield case, load_parts(case), expected
    else:
        for row in json.loads(
            (ROOT / "evaluation" / f"{dataset}-fa.json").read_text(encoding="utf8")
        ):
            yield (
                row["id"],
                {k: (None, v) for k, v in row["input"].items()},
                row["expected"],
            )


class Budget:
    def __init__(self):
        self.original = vision.generate
        self.until = time.monotonic() + 900
        self.reserved = 0
        self.failure = None
        self.last_request = 0

    def generate(self, body, model, key, client, schema):
        try:
            time.sleep(max(0, self.last_request + 8 - time.monotonic()))
            if time.monotonic() + 55 > self.until:
                raise RuntimeError("evaluation deadline")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:countTokens"
            result = client.post(
                url,
                headers={"x-goog-api-key": key},
                json={"generateContentRequest": dict(body, model="models/" + model)},
                timeout=20,
            )
            if result.status_code in (408, 429) or result.status_code >= 500:
                raise vision.ProviderError(
                    "count_tokens_transient",
                    True,
                    vision.retry_seconds(result.headers.get("Retry-After")),
                )
            result.raise_for_status()
            tokens = result.json()["totalTokens"]
            reserve = (
                tokens * TARIFF["input"]
                + body["generationConfig"]["maxOutputTokens"] * TARIFF["output"]
            ) / 1e6
            if self.reserved + reserve > 0.25:
                raise RuntimeError("estimated cost cap")
            self.reserved += reserve
            self.last_request = time.monotonic()
            return self.original(body, model, key, client, schema)
        except httpx.RequestError:
            raise vision.ProviderError("count_tokens_transport", True) from None
        except vision.ProviderError as exc:
            if not exc.retryable and exc.code in {
                "model_configuration",
                "vision_configuration",
            }:
                self.failure = exc
            raise
        except Exception as exc:
            self.failure = exc
            raise


def run(dataset, provider, selected=()):
    budget = Budget()
    schema = "assessment_" + uuid4().hex
    with db.connection() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    result = {
        "dataset": dataset,
        "provider": provider,
        "model": MODEL if provider == "gemini" else "snaptriage-rules-v2",
        "prompts": [vision.PROMPT_VERSION, model_triage.VERSION],
        "encoder": retrieval.MODEL,
        "cases": [],
    }
    started = time.monotonic()
    try:
        with (
            patch.dict(
                os.environ,
                PGOPTIONS="-c search_path=" + schema,
                SNAPTRIAGE_TRIAGE=provider,
                SNAPTRIAGE_VISION=provider,
                SNAPTRIAGE_GEMINI_MODEL=MODEL,
                SNAPTRIAGE_PRICES_JSON=json.dumps({MODEL: TARIFF}),
            ),
            (
                patch.object(vision, "generate", budget.generate)
                if provider == "gemini"
                else nullcontext()
            ),
        ):
            db.migrate()
            retrieval.seed()
            with db.connection() as cur:
                cur.execute(
                    "SELECT DISTINCT doc_id,version,fingerprint FROM document_chunks ORDER BY doc_id"
                )
                result["documents"] = cur.fetchall()
            for case, parts, expected in samples(dataset):
                if selected and case not in selected:
                    continue
                tick = time.monotonic()
                image = parts.get("image")
                raw, mime = (
                    uploads.sanitize(image[1], image[2]) if image else (None, None)
                )
                ticket = db.submit(
                    "assessment",
                    parts["description"][1],
                    parts.get("log_text", (None, ""))[1],
                    None,
                    raw,
                    mime,
                )
                while True:
                    worked = process_one()
                    if budget.failure:
                        raise budget.failure
                    if not worked:
                        if db.fetch("assessment", ticket["id"])["status"] in (
                            "Ready",
                            "Needs Human Review",
                        ):
                            break
                        if time.monotonic() > budget.until:
                            raise RuntimeError("evaluation deadline")
                        time.sleep(0.25)
                record = db.fetch("assessment", ticket["id"])
                outcome = record["outcome"] or {}
                doc = (outcome.get("chunk_id") or "").split(":")[0] or None
                got = {
                    "status": record["status"],
                    "severity": outcome.get("severity"),
                    "owner_team": outcome.get("owner_team"),
                    "doc_id": doc,
                }
                calls = usage.details("assessment", ticket["id"])
                row = {
                    "id": case,
                    "predicted": got,
                    "errors": [k for k, v in got.items() if v != expected[k]],
                    "seconds": round(time.monotonic() - tick, 2),
                    "input_tokens": sum(
                        c["input_tokens"] or 0 for c in calls if c["model"] == MODEL
                    ),
                    "output_tokens": sum(
                        c["output_tokens"] or 0 for c in calls if c["model"] == MODEL
                    ),
                    "unknown_cost_calls": sum(c["cost_usd"] is None for c in calls),
                    "estimated_usd": sum(float(c["cost_usd"] or 0) for c in calls),
                    "calls": sum(c["model"] == MODEL for c in calls),
                    "reason": outcome.get("reason"),
                    "decision_source": outcome.get("decision_source"),
                    "call_errors": [c["error_code"] for c in calls if c["error_code"]],
                }
                result["cases"].append(row)
                print(case, got["status"], row["errors"], file=sys.stderr, flush=True)
    except Exception as exc:
        result["failure"] = type(exc).__name__ + ": " + str(exc)[:300]
    finally:
        with db.connection() as cur:
            cur.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
            )
    result["seconds"] = round(time.monotonic() - started, 2)
    result["reserved_usd"] = round(budget.reserved, 6)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", choices=["reference", "holdout", "acceptance"])
    parser.add_argument("provider", choices=["offline", "gemini"])
    parser.add_argument(
        "--case",
        action="append",
        default=[],
        help="Evaluate only this case; repeat for additional cases.",
    )
    args = parser.parse_args()
    if args.provider == "gemini" and not os.getenv("GEMINI_API_KEY"):
        parser.error("Set GEMINI_API_KEY in the evaluation process.")
    if set(args.case) - {case for case, _, _ in samples(args.dataset)}:
        parser.error("Unknown evaluation case.")
    result = run(args.dataset, args.provider, args.case)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    mismatch = args.dataset == "acceptance" and any(row["errors"] for row in result["cases"])
    sys.exit(int("failure" in result or mismatch))
