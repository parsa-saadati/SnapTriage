from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from snaptriage import (
    db,
    decision,
    evidence,
    github,
    model_triage,
    retention,
    retrieval,
    usage,
    vision,
)
from tests.support import ApiDatabaseCase, load_fixture


class Workbench(ApiDatabaseCase):
    def test_verified_incidents_reach_publication_preview_during_model_outage(self):
        samples = json.loads(
            (retrieval.ROOT / "evaluation/acceptance-fa.json").read_text(
                encoding="utf8"
            )
        )
        historical = json.loads(
            (retrieval.ROOT / "evaluation/holdout-fa.json").read_text(encoding="utf8")
        )
        samples.extend(case for case in historical if case["id"] == "C")
        with (
            patch.dict(
                "os.environ",
                SNAPTRIAGE_TRIAGE="gemini",
                SNAPTRIAGE_GITHUB_REPO="sandbox/check",
            ),
            patch.object(
                vision,
                "generate",
                side_effect=vision.ProviderError("vision_transport", True),
            ) as generate,
        ):
            for case in samples:
                expected = case["expected"]
                if expected["severity"] != "Critical":
                    continue
                with self.subTest(case=case["id"]):
                    url = self.post(case["input"], key=case["id"]).json()["url"]
                    self.drain()
                    ticket = self.client.get(url).json()
                    self.assertEqual(ticket["status"], "Ready")
                    outcome = ticket["outcome"]
                    self.assertEqual(
                        outcome["decision_source"], "verified_critical_rule"
                    )
                    self.assertEqual(
                        (outcome["severity"], outcome["owner_team"]),
                        ("Critical", expected["owner_team"]),
                    )
                    self.assertTrue(outcome["evidence"])
                    preview = self.client.get(url + "/github-issue").json()
                    self.assertTrue(preview["eligible"])
                    self.assertIsNone(preview["delivery"])
            generate.assert_not_called()

    def test_invalid_or_conflicting_signals_do_not_force_critical(self):
        base = "endpoint=/payment/callback window=5m total_orders=20 callback_failed_orders=15 distinct_customers=4"
        for change in (
            ("=15", "=1.5"),
            ("=15", "=21"),
            ("=4", "=30"),
            ("/payment/callback", "/unrelated/callback"),
        ):
            self.assertIsNone(decision.critical(base.replace(*change)))
        self.assertIsNone(
            decision.critical(
                "cohort=a distinct_customers=6 cancellation=confirmed cancelled_before_renewal=true\ncohort=b renewed_debts=6 bank_debits_settled=6"
            )
        )
        job = {
            "description": "پرداخت",
            "log_text": base,
            "observations": {
                "log": evidence.extract_log(base),
                "image": {
                    "state": "readable",
                    "signal": "payment_control_obscured",
                    "findings": [],
                },
            },
        }
        self.assertEqual(evidence.merge(job)[0], "Needs Human Review")
        combined = (
            base
            + "\norder=a POST /payment/callback -> 500\norder=b POST /payment/callback -> 500"
        )
        job.update(
            log_text=combined, observations={"log": evidence.extract_log(combined)}
        )
        self.assertEqual(evidence.merge(job)[1]["severity"], "Critical")

    def test_gemini_decision_verifies_returned_evidence(self):
        job = load_fixture("18") | {"attempts": 1}
        job["observations"] = {
            "log": evidence.extract_log(job["log_text"]),
            "search": [],
        }
        answer = {
            "status": "Ready",
            "decision": {
                "severity": "Medium",
                "owner_team": "Backend",
                "hypothesis": "Receipt error",
                "next_action": "Check the receipt template",
                "evidence_ids": ["E1"],
                "chunk_id": None,
            },
        }

        def reply(request):
            sent = json.loads(request.content)
            self.assertIn("responseJsonSchema", sent["generationConfig"])
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": json.dumps(answer)}]}}
                    ]
                },
            )

        clients = [httpx.Client(transport=httpx.MockTransport(reply)) for _ in range(3)]
        with (
            patch.dict(
                "os.environ",
                SNAPTRIAGE_TRIAGE="gemini",
                SNAPTRIAGE_GEMINI_MODEL="test",
                GEMINI_API_KEY="test",
            ),
            patch.object(model_triage.httpx, "Client", side_effect=clients),
        ):
            status, outcome = model_triage.analyze(job)
            self.assertEqual(status, "Ready")
            self.assertEqual(outcome["evidence"][0]["source"], "log:1")
            answer["decision"]["severity"] = "Low"
            _, corrected = model_triage.analyze(job)
            self.assertEqual(
                (corrected["severity"], corrected["decision_source"]),
                ("Medium", "verified_service_failure"),
            )
            answer["decision"]["evidence_ids"] = ["E99"]
            with self.assertRaisesRegex(
                vision.ProviderError, "triage_invalid_reference"
            ):
                model_triage.analyze(job)

    def test_versioned_index_rebuilds_only_changed_document(self):
        with TemporaryDirectory() as temp:
            root = copytree(retrieval.ROOT / "docs/product", Path(temp) / "product")
            with patch.object(retrieval, "embed", wraps=retrieval.embed) as embed:
                retrieval.seed(root)
                embed.assert_not_called()
                catalog_file = root / "catalog.json"
                catalog = json.loads(catalog_file.read_text(encoding="utf8"))
                catalog["D1"]["version"] += 1
                catalog_file.write_text(json.dumps(catalog), encoding="utf8")
                self.addCleanup(retrieval.seed)
                retrieval.seed(root)
                embed.assert_called_once()
                with db.connection() as cur:
                    cur.execute(
                        "SELECT chunk_id FROM document_chunks WHERE doc_id='D1'"
                    )
                    self.assertEqual(
                        [r["chunk_id"] for r in cur.fetchall()],
                        [f"D1:{catalog['D1']['version']}:0"],
                    )

    def test_english_referral_draft(self):
        url = self.post(
            {"description": "Payment stalled", "log_text": "no further context"}
        ).json()["url"]
        self.drain()
        result = self.client.get(url).json()
        self.assertEqual(result["status"], "Needs Human Review")
        self.assertIn("reference number", result["outcome"]["question"])
        self.assertEqual(
            result["outcome"]["question"], result["outcome"]["customer_reply_draft"]
        )

    def test_cost_unknown_and_retention(self):
        ticket = self.post(load_fixture("18")).json()
        self.drain()
        job = {"ticket_id": ticket["id"], "stage": "image", "attempts": 1}
        token = usage.current_job.set(job)
        try:
            with patch.dict(
                "os.environ",
                SNAPTRIAGE_PRICES_JSON='{"paid":{"version":"test","input":2,"cached":1,"output":4}}',
            ):
                call = usage.remote_start("paid")
                usage.remote_end(
                    call,
                    {
                        "promptTokenCount": 100,
                        "cachedContentTokenCount": 40,
                        "totalTokenCount": 130,
                    },
                )
                usage.remote_end(usage.remote_start("paid"), error="timeout")
        finally:
            usage.current_job.reset(token)
        path = ticket["url"] + "/usage"
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(
            self.client.get(path, headers=self.headers["bob"]).status_code, 404
        )
        rows = self.client.get(path, headers=self.headers["dana"]).json()
        paid = [r for r in rows if r["model"] == "paid"]
        self.assertEqual(
            (
                paid[0]["input_tokens"],
                paid[0]["cached_tokens"],
                paid[0]["output_tokens"],
            ),
            (60, 40, 30),
        )
        self.assertAlmostEqual(float(paid[0]["cost_usd"]), 0.00028)
        self.assertIsNone(paid[1]["cost_usd"])
        summary = self.client.get(
            "/v1/metrics?days=1", headers=self.headers["dana"]
        ).json()
        self.assertEqual(summary["unknown_calls"], 1)
        self.assertAlmostEqual(float(summary["known_usd"]), 0.00028)
        self.assertGreaterEqual(
            float(summary["total_seconds"]), float(summary["analysis_seconds"])
        )
        with db.connection() as cur:
            cur.execute(
                "UPDATE tickets SET updated_at=now()-interval '31 days' WHERE id=%s",
                (ticket["id"],),
            )
        self.assertEqual(retention.purge(30), 1)
        self.assertEqual(retention.purge(30), 0)
        result = self.client.get(ticket["url"]).json()
        self.assertEqual(result["observations"], {})
        self.assertEqual(result["outcome"]["evidence"], [])
        self.assertNotIn("template_read", str(result))

    def test_approved_export_reconciliation_and_label_repair(self):
        with patch.dict(
            "os.environ",
            SNAPTRIAGE_GITHUB_REPO="sandbox/check",
            SNAPTRIAGE_GITHUB_MODE="connector",
        ):
            payload = load_fixture("02")
            payload["log_text"] += " email=private@example.invalid"
            url = self.post(payload).json()["url"] + "/github-issue"
            self.assertEqual(
                self.client.post(url, json={"digest": "guess"}).status_code, 409
            )
            self.drain()
            self.assertEqual(
                self.client.get(url, headers=self.headers["bob"]).status_code, 404
            )
            proof = self.client.get(url).json()
            self.assertTrue(proof["eligible"])
            self.assertNotIn("private@example", str(proof))
            self.assertNotIn("endpoint=", str(proof["payload"]))

            def approve(_):
                return self.client.post(url, json={"digest": proof["digest"]})

            with ThreadPoolExecutor(4) as pool:
                self.assertEqual(
                    [r.status_code for r in pool.map(approve, range(4))], [202] * 4
                )
            job = github.claim()
            self.assertIsNone(github.claim())
            remote = {
                "number": 42,
                "html_url": "https://github.com/sandbox/check/issues/42",
                "body": job["payload"]["body"],
                "labels": [{"name": "severity:critical"}],
            }
            requests = []

            def transport(request):
                requests.append((request.method, request.url.path))
                if request.method == "POST" and request.url.path.endswith("/issues"):
                    raise httpx.ReadTimeout("lost")
                if request.url.path.endswith("/labels"):
                    remote["labels"].append({"name": "team:backend"})
                return httpx.Response(
                    200,
                    json=[remote] if request.url.path.endswith("/issues") else remote,
                )

            with httpx.Client(transport=httpx.MockTransport(transport)) as client:
                github.dispatch(job, client)
                next_job = github.claim()
                self.assertEqual(next_job["action"], "lookup")
                github.dispatch(next_job, client)
                self.assertEqual(
                    self.client.get(url).json()["delivery"]["state"], "partial"
                )
                approve(0)
                repair = github.claim()
                self.assertEqual((repair["action"], repair["number"]), ("repair", 42))
                github.dispatch(repair, client)
            self.assertEqual(approve(0).status_code, 200)
            self.assertEqual(
                self.client.get(url).json()["delivery"]["state"], "published"
            )
            self.assertEqual(requests.count(("POST", "/repos/sandbox/check/issues")), 1)

    def test_decision_reference_checks(self):
        ev = [{"id": "E1", "quote": "HTTP 500", "source": "log:1"}]
        docs = [{"chunk_id": "D1:1:0", "url": "/docs/payments#callback"}]
        valid = {
            "severity": "Medium",
            "owner_team": "Backend",
            "hypothesis": "callback failure",
            "next_action": "trace request",
            "evidence_ids": ["E1"],
            "chunk_id": "D1:1:0",
        }
        for fields in (
            {"evidence_ids": ["E9"]},
            {"chunk_id": "D2:1:0"},
            {"owner_team": "wrong"},
            {"severity": "High"},
        ):
            with self.assertRaises((ValueError, ValidationError)):
                decision.materialize(valid | fields, ev, docs, "failed")
        _, out = decision.materialize(valid, ev, docs, "failed")
        self.assertIn("reference number", out["customer_reply_draft"])
        self.assertEqual(out["evidence"], ev)
