"""Exercise the API without network calls, real credentials or hosted storage."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from cloud.api import index as api

URL = "https://testserver"
SAMPLE = dict(description="Callback outage password=sample-private",
              log="window=5m distinct_customers=76 total_orders=100 "
                  "callback_failed_orders=92 endpoint=/payment/callback status=500")


class GuestTest(unittest.TestCase):
    def setUp(self):
        self.store = {}
        self.enterContext(patch.dict(os.environ, SNAPTRIAGE_SESSION_KEY=api.Fernet.generate_key().decode(),
                                    CRON_SECRET="test-cron-only"))
        self.enterContext(patch.object(api.blob, "put_blob", self.put))
        self.enterContext(patch.object(api.blob, "get_blob", self.get))
        self.client = self.visit()

    def put(self, path, body, **kwargs):
        self.assertEqual(kwargs["access"], "private")
        self.assertFalse(kwargs["allow_overwrite"])
        if path in self.store:
            raise api.blob.BlobError("Conflict", status_code=409)
        self.store[path] = body

    def get(self, path, *, access):
        self.assertEqual(access, "private")
        return SimpleNamespace(body=self.store[path])

    def visit(self):
        client = self.enterContext(TestClient(api.app, base_url=URL,
                                   headers={"origin": URL, "x-snaptriage": "guest"}))
        response = client.get("/v1/me")
        self.assertEqual(response.status_code, 200)
        for flag in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"):
            self.assertIn(flag, response.headers["set-cookie"])
        return client

    def report(self, body=SAMPLE, key=None, **headers):
        return self.client.post("/v1/tickets", json=body,
                                headers={"idempotency-key": key or str(uuid4()), **headers})

    def test_isolation_redaction_and_actions(self):
        key = str(uuid4())
        result = self.report(key=key)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(self.report(key=key).json(), result.json())
        self.assertEqual(self.report(dict(SAMPLE, description="other"), key).status_code, 409)
        path = "/v1/tickets/" + result.json()["id"]
        guest = self.visit()
        self.assertEqual(guest.get(path).status_code, 404)
        self.assertEqual(guest.get(path + "/usage").status_code, 404)
        self.assertEqual(guest.get("/v1/metrics").json()["tickets"], 0)
        self.assertEqual(guest.post(path + "/actions", json=dict(action="claim", revision=0)).status_code, 404)
        detail = self.client.get(path)
        self.assertIn("no-store", detail.headers["cache-control"])
        self.assertNotIn("sample-private", detail.text)
        self.assertNotIn(b"Callback outage", next(iter(self.store.values())))
        self.assertEqual(detail.json()["severity"], "Critical")
        self.assertEqual(detail.json()["outcome"]["related_doc_url"], "/docs/payments#callback")
        self.assertEqual(self.client.get(path + "/github-issue").status_code, 404)
        for i, action in enumerate(("claim", "resolve", "reopen")):
            change = dict(action=action, revision=i)
            self.assertEqual(self.client.post(path + "/actions", json=change).status_code, 200)
            self.assertEqual(self.client.post(path + "/actions", json=change).status_code, 409)

    def test_limits_and_expiry(self):
        self.assertEqual(self.report(origin="https://example.org").status_code, 403)
        self.assertEqual(self.report(**{"x-snaptriage": ""}).status_code, 403)
        self.assertEqual(self.report(dict(SAMPLE, log="x"*25000)).status_code, 413)
        self.assertEqual(self.report(dict(SAMPLE, log="x"*5000)).status_code, 422)
        self.assertEqual(self.report(dict(SAMPLE, lines=["x"*5000])).status_code, 413)
        self.assertEqual(self.report(dict(SAMPLE, owner_team="Billing")).status_code, 422)
        self.assertEqual(len(self.store), 0)
        for _ in range(5):
            self.assertEqual(self.report().status_code, 201)
        self.assertEqual(self.report().status_code, 429)
        self.client.cookies.clear()
        self.client.cookies.set(api.COOKIE, "forged")
        self.assertEqual(self.client.get("/v1/tickets").status_code, 401)
        self.client.cookies.set(api.COOKIE, api.cipher().encrypt(api.pack(["sid", 0, 0])).decode())
        self.assertEqual(self.client.get("/v1/tickets").status_code, 401)

    def test_conflict_recovery_and_mutation_cap(self):
        initial = self.client.cookies[api.COOKIE]
        created = self.report()
        path = "/v1/tickets/" + created.json()["id"]
        self.client.cookies.clear()
        self.client.cookies.set(api.COOKIE, initial, domain="testserver.local", path="/")
        self.assertEqual(self.report().status_code, 409)
        self.assertEqual(self.client.get(path).status_code, 200)
        for revision in range(20):
            action = "release" if revision % 2 else "claim"
            response = self.client.post(path + "/actions", json=dict(action=action, revision=revision))
            self.assertEqual(response.status_code, 200 if revision < 19 else 429)
        self.assertEqual(len(self.store), 20)

    def test_cleanup_scope_and_age(self):
        now = datetime.now(timezone.utc)
        old = now - timedelta(hours=2)
        data = [SimpleNamespace(pathname=api.PREFIX+"recent", uploaded_at=now),
                SimpleNamespace(pathname=api.PREFIX+"expired", uploaded_at=old),
                SimpleNamespace(pathname="other", uploaded_at=old)]
        with patch.object(api.blob, "query_blobs", return_value=data) as query, \
                patch.object(api.blob, "delete_blob") as delete:
            self.assertEqual(self.client.get("/api/cleanup").status_code, 403)
            query.assert_not_called()
            res = self.client.get("/api/cleanup", headers={"authorization": "Bearer test-cron-only"})
            self.assertEqual(res.json(), {"deleted": 1})
            query.assert_called_once_with(prefix=api.PREFIX)
            delete.assert_called_once_with([api.PREFIX+"expired"])


if __name__ == "__main__":
    unittest.main()
