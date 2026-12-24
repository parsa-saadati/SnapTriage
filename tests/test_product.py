import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi.testclient import TestClient

from snaptriage import auth, db, routing
from snaptriage.api import app
from tests.support import ApiDatabaseCase, load_fixture


class ProductTest(ApiDatabaseCase):
    def test_account_revocation_and_rotation(self):
        old, new = uuid.uuid4().hex, uuid.uuid4().hex
        auth.create_operator("temporary", "ops", "operator", old)
        token = auth.login("temporary", old)
        self.assertTrue(token)
        with self.assertRaises(ValueError):
            auth.manage_operator("temporary", "other")
        auth.manage_operator("temporary", "ops")
        self.assertIsNone(auth.login("temporary", old))
        auth.manage_operator("temporary", "ops", new)
        self.assertEqual(self.client.get("/v1/me", headers={"Authorization": "Bearer " + token}).status_code, 401)
        self.assertIsNone(auth.login("temporary", old))
        self.assertTrue(auth.login("temporary", new))

    def test_scoped_workflow_and_racing_claims(self):
        url = self.post(load_fixture("01")).json()["url"]

        def apply(user, revision, action):
            return self.client.post(url + "/actions", headers=self.headers[user],
                                    json={"action": action, "revision": revision})

        self.assertEqual(apply("alice", 0, "claim").status_code, 409)
        self.drain()
        before = self.client.get(url).json()
        self.assertEqual(apply("bob", 0, "claim").status_code, 404)
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: apply("dana", 0, "claim"), range(2)))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        self.assertEqual(apply("alice", 1, "resolve").status_code, 403)
        self.assertEqual(apply("dana", 1, "release").status_code, 200)
        self.assertEqual(apply("alice", 2, "claim").status_code, 200)
        mine = self.client.get("/v1/tickets?scope=mine&q=" + before["id"][:8]).json()
        self.assertEqual([x["id"] for x in mine["items"]], [before["id"]])
        self.assertEqual(apply("dana", 3, "resolve").status_code, 200)
        self.assertFalse(self.client.get("/v1/tickets?scope=mine").json()["items"])
        self.assertEqual(len(self.client.get("/v1/tickets?scope=resolved").json()["items"]), 1)
        self.assertIsNone(apply("alice", 4, "reopen").json()["assignee"])
        after = self.client.get(url).json()
        self.assertEqual([a["action"] for a in after["actions"]],
                         ["claim", "release", "claim", "resolve", "reopen"])
        self.assertEqual(before["updated_at"], after["updated_at"])
        self.assertEqual(before["outcome"], after["outcome"])

    def test_structured_routes_and_conflicts(self):
        logs = ['{"service":"storage","code":"QUOTA_EXCEEDED"}',
                "service=identity error_code=TOKEN_EXPIRED"]
        for n, line in enumerate(logs + ["\n".join(logs)]):
            url = self.post({"description": "upload", "log_text": line}, str(n)).json()["url"]
            self.drain()
            o = self.client.get(url).json()["outcome"]
            if n == 2:
                self.assertEqual(o["reason"], "conflicting_evidence")
            else:
                self.assertEqual(o["severity"], ["Medium", "Low"][n])
                self.assertEqual(o["decision_source"], "configured_route")
                self.assertEqual(o["evidence"][0]["quote"], line)
        self.assertIsNone(routing.match('{"service":[],"code":"bad"}'))

    def test_changed_export_cannot_replay_stale_approval(self):
        with patch.dict("os.environ", SNAPTRIAGE_GITHUB_REPO="support/issues",
                        SNAPTRIAGE_GITHUB_MODE="connector"):
            url = self.post(load_fixture("02")).json()["url"]
            self.drain()
            endpoint = url + "/github-issue"
            payload = {"digest": self.client.get(endpoint).json()["digest"]}
            self.assertEqual(self.client.post(endpoint, json=payload).status_code, 202)
            with db.connection() as cur:
                cur.execute("UPDATE issue_exports SET payload='{}',state='failed'")
            result = self.client.post(endpoint, json=payload)
            self.assertEqual(result.status_code, 409)
            self.assertEqual(result.json()["code"], "publication_conflict")
            self.assertEqual(self.client.get(endpoint).json()["delivery"]["state"], "failed")

    def test_masking_before_persistence_preserves_retry_semantics(self):
        form = {"description": "Authorization: Bearer abc.xyz", "log_text":
                'service=storage code=QUOTA_EXCEEDED api_key=synthetic-secret\nCookie: sid=private-cookie'}
        url = self.post(form).json()["url"]
        self.assertEqual(self.post(form).json()["url"], url)
        self.assertEqual(self.post(form | {"description": "Bearer changed"}).status_code, 409)
        self.drain()
        with db.connection() as cur:
            cur.execute("SELECT to_jsonb(t)::text AS doc FROM tickets t")
            data = cur.fetchone()["doc"]
        self.assertNotIn("private-cookie", data)
        self.assertNotIn("abc.xyz", data)
        self.assertNotIn("synthetic-secret", data)
        self.assertIn("[redacted]", data)

    def test_protected_documents_and_body_limits(self):
        with TestClient(app) as visitor:
            self.assertEqual(visitor.get("/docs/payments").status_code, 401)
            self.assertEqual(visitor.post("/v1/auth/login", content="x"*16385).status_code, 413)
        doc = self.client.get("/docs/payments", headers={"Accept": "application/json"})
        self.assertIn("body", doc.json())
        self.assertEqual(doc.headers["cache-control"], "no-store")
        self.assertIn("frame-ancestors", doc.headers["content-security-policy"])

    def test_signin_throttled_before_password_hash(self):
        with TestClient(app, client=(uuid.uuid4().hex, 7000)) as client, patch(
            "snaptriage.auth.login", return_value=None
        ) as login:
            for _ in range(11):
                result = client.post("/v1/auth/login", data={"username": "x", "password": "y"})
            self.assertEqual(result.status_code, 429)
            self.assertIn("retry-after", result.headers)
            self.assertEqual(login.call_count, 10)
