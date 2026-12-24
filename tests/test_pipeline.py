import io
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from fixtures import load_parts
from snaptriage import db, queue, uploads, vision
from snaptriage.api import app
from snaptriage.worker import process_one
from tests.support import ApiDatabaseCase, load_fixture


class Pipeline(ApiDatabaseCase):
    def test_invalid_files_and_metadata(self):
        sample = load_parts("06")["image"][1]
        image = Image.new("1", (4000, 4001))
        pixels = io.BytesIO()
        image.save(pixels, format="PNG")
        for data, mime, expected in [(b"text", "image/png", 415), (sample[:80], "image/png", 422),
                                     (sample, "image/jpeg", 415), (pixels.getvalue(), "image/png", 413),
                                     (b"x" * (uploads.MAX_IMAGE + 1), "image/png", 413),
                                     (b"x" * (uploads.MAX_BODY + 1), "image/png", 413)]:
            response = self.client.post("/v1/tickets", files={"description": (None,"test"), "image": ("a.png", data, mime)})
            self.assertEqual(response.status_code, expected)
        self.assertFalse(process_one())
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "private-metadata")
        source = io.BytesIO()
        Image.new("RGB", (3, 3)).save(source, format="PNG", pnginfo=info)
        clean, mime = uploads.sanitize(source.getvalue(), "image/png")
        self.assertEqual(mime, "image/png")
        self.assertNotIn(b"private-metadata", clean)
        jpg = io.BytesIO()
        Image.new("RGB", (4, 5)).save(jpg, format="JPEG")
        self.assertEqual(uploads.sanitize(jpg.getvalue(), "image/jpeg")[1], "image/jpeg")

    def test_real_redis_concurrency_and_proxy(self):
        # Unique peer also isolates this run from other Redis users. No database flush.
        peer = "fd00::" + uuid.uuid4().hex[:4] + ":" + uuid.uuid4().hex[:4]
        trusted_proxy = "192.0.2.1"
        wrapped = ProxyHeadersMiddleware(app, trusted_hosts=[trusted_proxy])
        files = load_parts("10")
        with TestClient(wrapped, client=(peer, 7000), headers=self.headers["alice"]) as direct:
            def send(i):
                return direct.post("/v1/tickets", files=files, headers={"X-Forwarded-For": f"198.51.100.{i+1}"})
            with ThreadPoolExecutor(6) as pool:
                responses = list(pool.map(send, range(6)))
        self.assertEqual(sorted(r.status_code for r in responses), [202]*5 + [429])
        limited = next(r for r in responses if r.status_code == 429)
        self.assertTrue(1 <= int(limited.headers["Retry-After"]) <= 60)
        with TestClient(wrapped, client=(trusted_proxy, 7000), headers=self.headers["alice"]) as proxy:
            self.assertEqual(proxy.post("/v1/tickets", files=files, headers={"X-Forwarded-For": peer}).status_code, 429)
        with db.connection() as cur:
            cur.execute("SELECT count(*) AS n FROM jobs")
            self.assertEqual(cur.fetchone()["n"], 5)

    def test_redis_outage_leaves_log_route_available(self):
        with patch.dict(os.environ, REDIS_URL="redis://127.0.0.1:1/0"):
            response = self.client.post("/v1/tickets", files=load_parts("10"))
            self.assertEqual((response.status_code, response.json()["code"]), (503,"rate_limiter_unavailable"))
            self.assertFalse(process_one())
            self.assertEqual(self.post(load_fixture("01")).status_code, 202)

    def test_mixed_evidence_and_stage_checkpoint(self):
        files = load_parts("18") | {"image": load_parts("06")["image"]}
        unique = "test-" + uuid.uuid4().hex
        with TestClient(app, client=(unique, 7000), headers=self.headers["alice"]) as user:
            for mode in ("unreadable", "conflict"):
                submitted = user.post("/v1/tickets", files=files, headers={"Idempotency-Key": mode})
                self.assertEqual(submitted.status_code, 202)
                self.assertEqual(submitted.json()["id"], user.post("/v1/tickets", files=files,
                                 headers={"Idempotency-Key": mode}).json()["id"])
                url = submitted.json()["url"]
                process_one()  # log only
                first = user.get(url).json()
                self.assertEqual(first["observations"]["log"][0]["line"], 1)
                visual = {"state":"unreadable","signal":"none","entity":None,"findings":[]}
                if mode == "conflict":
                    visual = {"state":"readable", "signal":"receipt_available", "entity":"demo-18",
                              "findings":[{"quote":"رسید قابل دریافت است", "location":"header"}]}
                with patch("snaptriage.vision.extract", return_value=visual) as provider:
                    self.drain()
                    provider.assert_called_once()
                    args = provider.call_args.args
                    self.assertIsInstance(args[0], bytes)
                    self.assertEqual(args[1:], ("image/png",))
                result = user.get(url).json()
                self.assertEqual(result["status"], "Ready" if mode == "unreadable" else "Needs Human Review")
                if mode == "conflict":
                    self.assertEqual(result["outcome"]["reason"], "conflicting_evidence")
                self.assertEqual(result["outcome"]["evidence"][0]["quote"], load_fixture("18")["log_text"])
                self.assertEqual([e["stage"] for e in result["history"] if e["event"] == "completed"],
                                 ["log","image","search","merge"])

    def test_retry_budget_and_retry_after(self):
        ticket = db.submit("local-demo","image","",None,b"test","image/png")
        with patch("snaptriage.vision.extract", side_effect=vision.ProviderError("vision_transient", True, 30)) as call:
            for n in range(3):
                self.assertTrue(process_one())
                if n < 2:
                    self.assertFalse(process_one())
                    with db.connection() as cur:
                        cur.execute("SELECT next_run >= now()+interval '28 seconds' AS delayed FROM jobs")
                        self.assertTrue(cur.fetchone()["delayed"])
                        cur.execute("UPDATE jobs SET next_run=now()")
            self.assertFalse(process_one())
            self.assertEqual(call.call_count, 3)
        result = self.client.get(ticket["url"]).json()
        self.assertEqual(result["status"], "Needs Human Review")
        self.assertEqual([e["attempt"] for e in result["history"] if e["event"]=="started"], [1,2,3])

    def test_lost_owner_before_and_after_call(self):
        self.post(load_fixture("01"))
        for n in range(3):
            stale = queue.claim()
            self.assertEqual(stale["attempts"], n+1)
            with db.connection() as cur:
                cur.execute("UPDATE jobs SET lease_until=now()-interval '1 second'")
            self.assertFalse(queue.renew(stale))
            self.assertFalse(queue.finish(stale, []))
        self.assertTrue(process_one())
        self.assertFalse(process_one())
        ticket = self.client.get("/v1/tickets").json()["items"][0]
        self.assertEqual(ticket["status"], "Needs Human Review")

    def test_worker_process_exits_after_image_call(self):
        payload = load_fixture("18")
        ticket = db.submit("local-demo", payload["description"], payload["log_text"], None, b"test", "image/png")
        self.assertTrue(process_one())
        # Stop the child after its provider call and before the result checkpoint.
        child = """
import os
from unittest.mock import patch
from snaptriage import queue, vision, worker
def stop_before_commit(job, result):
    assert job['stage'] == 'image' and result['state'] == 'unreadable'
    os._exit(23)
with patch.object(vision, 'extract', return_value={'state':'unreadable'}), patch.object(queue, 'finish', stop_before_commit):
    worker.process_one()
"""
        self.assertEqual(subprocess.run([sys.executable, "-c", child], timeout=10).returncode, 23)
        self.assertFalse(process_one())
        with db.connection() as cur:
            cur.execute("UPDATE jobs SET lease_until=now()-interval '1 second'")
        with patch.object(vision, "extract", side_effect=vision.ProviderError("vision_refused")):
            self.drain()
        recovered = self.client.get(ticket["url"]).json()
        self.assertEqual(recovered["status"], "Ready")
        self.assertEqual(recovered["observations"]["image"]["reason"], "vision_refused")
        starts = [(e["stage"],e["attempt"]) for e in recovered["history"] if e["event"] == "started"]
        self.assertEqual(starts, [("log",1),("image",1),("image",2),("search",1),("merge",1)])

    def test_heartbeat_during_slow_provider(self):
        db.submit("local-demo", "image", "", None, b"test", "image/png")
        entered, release = threading.Event(), threading.Event()
        def slow(*args):
            entered.set()
            release.wait(7)
            return {"state":"unreadable","signal":"none","entity":None,"findings":[]}
        with patch.object(queue, "LEASE_SECONDS", 1), patch.object(vision, "extract", side_effect=slow):
            with ThreadPoolExecutor(1) as pool:
                result = pool.submit(process_one)
                try:
                    self.assertTrue(entered.wait(3))
                    time.sleep(1.5)
                    self.assertIsNone(queue.claim())
                finally:
                    release.set()
                self.assertTrue(result.result())
        self.drain()

    def test_gemini_contract(self):
        captured = []
        def respond(request):
            captured.append(json.loads(request.content))
            return httpx.Response(200, json={"candidates":[{"content":{"parts":[{"text":json.dumps({
                "state":"readable","signal":"none","entity":None,"findings":[{"quote":"E502","location":"top"}]})}]}}]})
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            got = vision.gemini(b"abc","image/png","test-model","test-only",client)
        self.assertEqual(got.findings[0].quote, "E502")
        self.assertEqual(captured[0]["contents"][0]["parts"], [{"inlineData":{"mimeType":"image/png","data":"YWJj"}}])
        for response, code in [(httpx.Response(429,headers={"Retry-After":"31"}), "vision_transient"),
                               (httpx.Response(200,json={"candidates":[]}), "vision_refused"),
                               (httpx.Response(200,json={"candidates":[{"content":{"parts":[{"text":"{}"}]}}]}), "vision_invalid_output")]:
            with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
                with self.assertRaises(vision.ProviderError) as err:
                    vision.gemini(b"abc","image/png","test-model","test-only",client)
            self.assertEqual(err.exception.code, code)
            if response.status_code == 429:
                self.assertEqual(err.exception.retry_after, 31)
