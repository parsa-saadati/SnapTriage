import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from snaptriage import auth, db, queue
from snaptriage.api import app
from snaptriage.worker import process_one
from tests.support import ApiDatabaseCase, load_fixture


class LogFlow(ApiDatabaseCase):

    def test_reference_cases(self):
        for case, link in (("01", "/docs/payments#callback"), ("18", None)):
            with self.subTest(case=case):
                payload = load_fixture(case)
                submit = self.post(payload, case)
                self.assertEqual(submit.status_code, 202)
                url = submit.json()["url"]
                self.assertEqual(self.client.get(url).json()["status"], "Queued")
                self.drain()
                ticket = self.client.get(url).json()
                self.assertEqual(ticket["status"], "Ready")
                result = ticket["outcome"]
                self.assertEqual((result["severity"], result["owner_team"]), ("Medium", "Backend"))
                self.assertEqual(result["related_doc_url"], link)
                index = 2 if case == "01" else 1
                self.assertEqual(result["evidence"], [{"id": "E1", "source": f"log:{index}",
                                 "quote": payload["log_text"].splitlines()[index-1]}])
                if link:
                    self.assertIn('id="callback"', self.client.get(link).text)

    def test_concurrent_replays(self):
        payload = load_fixture("01")
        with ThreadPoolExecutor(6) as pool:
            responses = list(pool.map(lambda _: self.post(payload), range(6)))
        self.assertTrue(all(r.status_code == 202 for r in responses))
        self.assertEqual(len({r.json()["id"] for r in responses}), 1)
        self.assertEqual(self.post(load_fixture("18")).status_code, 409)
        self.drain()
        self.assertFalse(process_one())

    def test_worker_failure_leaves_job_for_retry(self):
        url = self.post(load_fixture("18")).json()["url"]
        abandoned = queue.claim()
        self.assertFalse(process_one())
        with db.connection() as cur:
            cur.execute("UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second'")
        self.drain()
        self.assertFalse(queue.finish(abandoned, []))
        self.assertEqual(self.client.get(url).json()["status"], "Ready")

    def test_unknown_and_ambiguous(self):
        for n, log in enumerate(("timeout", load_fixture("01")["log_text"] + "\n" + load_fixture("18")["log_text"])):
            url = self.post({"description": "error", "log_text": log}, str(n)).json()["url"]
            self.drain()
            ticket = self.client.get(url).json()
            self.assertEqual(ticket["status"], "Needs Human Review")
            self.assertTrue(ticket["outcome"]["question"])

    def test_invalid_input_is_not_queued(self):
        for patch_value, code in (({"description": " "}, 422), ({"log_text": " "}, 422),
                                  ({"log_text": "آ" * 16385}, 413), ({"image": "extra"}, 422)):
            self.assertEqual(self.post(load_fixture("01") | patch_value).status_code, code)
        self.assertFalse(process_one())

    def test_scope_of_key_and_read(self):
        payload = load_fixture("01")
        ticket = db.submit("env_a", **payload, key="one")
        other = db.submit("env_b", **payload, key="one")
        self.assertNotEqual(ticket["id"], other["id"])
        self.assertIsNone(db.fetch("env_b", ticket["id"]))
        self.assertEqual(self.client.get(ticket["url"]).status_code, 404)

    def test_isolation_and_filters_over_http(self):
        payload = load_fixture("01")
        files = {k: (None, v) for k, v in payload.items()}
        first = self.post(payload).json()
        b_headers = self.headers["bob"] | {"Idempotency-Key": "one", "X-Environment": "local-demo"}
        second = self.client.post("/v1/tickets", files=files, headers=b_headers).json()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.client.get(second["url"]).status_code, 404)
        foreign = self.client.get(first["url"], headers=b_headers)
        absent = self.client.get("/v1/tickets/" + str(uuid.uuid4()), headers=b_headers)
        self.assertEqual((foreign.status_code, foreign.json()["message"]), (404, absent.json()["message"]))
        self.drain()
        queued = self.post(load_fixture("18"), "two").json()
        self.assertEqual([r["id"] for r in self.client.get("/v1/tickets?environment=local-demo",
                         headers=b_headers).json()["items"]], [second["id"]])
        listing = self.client.get("/v1/tickets?limit=1").json()
        self.assertEqual(listing["items"][0]["id"], queued["id"])
        self.assertEqual(listing["next_offset"], 1)
        next_page = self.client.get("/v1/tickets?limit=1&offset=1").json()
        self.assertEqual(next_page["items"][0]["id"], first["id"])
        self.assertIsNone(next_page["next_offset"])
        filtered = self.client.get("/v1/tickets?status=Ready&severity=Medium&owner_team=Backend").json()
        self.assertEqual([r["id"] for r in filtered["items"]], [first["id"]])
        for query in ("status=Needs%20Human%20Review", "owner_team=Billing", "severity=Critical"):
            self.assertEqual(self.client.get("/v1/tickets?" + query).json()["items"], [])
        self.assertEqual(self.client.get("/v1/metrics").status_code, 403)
        self.assertEqual(self.client.get("/v1/metrics", headers=b_headers).json(),
                         {"ticket_count": 1, "by_status": {"Ready": 1}})
        self.assertEqual(self.client.get("/v1/metrics", headers=self.headers["dana"]).json()["ticket_count"], 2)

    def test_login_logout_expiry_and_error_envelope(self):
        with TestClient(app) as user:
            payload = load_fixture("01")
            for response in (user.get("/v1/tickets"), user.get("/v1/metrics"),
                             user.post("/v1/tickets", files={k: (None,v) for k,v in payload.items()}),
                             user.post("/v1/auth/login", data={"username":"alice","password":"wrong"})):
                self.assertEqual(response.status_code, 401)
                body = response.json()
                self.assertEqual(body["code"], "authentication_required")
                self.assertEqual(str(uuid.UUID(body["request_id"])), response.headers["X-Request-ID"])
                self.assertTrue(body["message"])
            username = uuid.uuid4().hex
            password = uuid.uuid4().hex
            auth.create_operator(username, "local-demo", "operator", password)
            for expire in (False, True):
                signed = user.post("/v1/auth/login", data={"username":username,"password":password})
                self.assertEqual(signed.headers["Cache-Control"], "no-store")
                token = signed.json()["access_token"]
                user.headers["Authorization"] = "Bearer " + token
                self.assertEqual(user.get("/v1/tickets").status_code, 200)
                if expire:
                    with db.connection() as cur:
                        cur.execute("UPDATE operator_sessions SET expires_at=now() WHERE token_hash=%s",
                                    (auth.token_digest(token),))
                else:
                    self.assertEqual(user.post("/v1/auth/logout").status_code, 204)
                self.assertEqual(user.get("/v1/tickets").status_code, 401)
        for field in ("severity=High", "offset=-1", "limit=101"):
            response = self.client.get("/v1/tickets?" + field)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["code"], "invalid_input")
