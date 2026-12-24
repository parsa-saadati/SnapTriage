"""Exercise the service through HTTP using the configured development database."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4
from unittest.mock import patch

import httpx
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from snaptriage import auth, db


def run_http(username, password):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "snaptriage.api:app",
                            "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT)
    try:
        with httpx.Client(base_url=base, timeout=3, trust_env=False) as client:
            for _ in range(50):
                if api.poll() is not None:
                    raise RuntimeError("API exited during startup")
                try:
                    if client.get("/openapi.json").is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("API did not become ready")
            signed = client.post("/v1/auth/login", data={"username": username, "password": password})
            client.headers["Authorization"] = "Bearer " + signed.raise_for_status().json()["access_token"]
            for case in ("01", "18"):
                payload = json.loads((ROOT / "fixtures" / f"{case}.input.json").read_text(encoding="utf8"))
                response = client.post("/v1/tickets", files={k: (None, v) for k, v in payload.items()},
                                       headers={"Idempotency-Key": f"smoke-{uuid4()}"})
                assert response.status_code == 202, response.status_code
                url = response.json()["url"]
                for _ in range(20):
                    subprocess.run([sys.executable, "-m", "snaptriage.worker", "--once"],
                                   cwd=ROOT, check=True, timeout=15)
                    result = client.get(url).raise_for_status().json()
                    if result["status"] in ("Ready", "Needs Human Review"):
                        break
                assert result["status"] == "Ready", result["status"]
                link = result["outcome"]["related_doc_url"]
                assert link == ("/docs/payments#callback" if case == "01" else None)
                print(f"{case} Ready {url} related_doc_url={link}")
            assert len(client.get("/v1/tickets").raise_for_status().json()["items"]) == 2
            assert client.post("/v1/auth/logout").status_code == 204
            assert client.get("/v1/tickets").status_code == 401
    finally:
        api.terminate()
        api.wait(timeout=10)


def main():
    name = "snapsmoke_" + uuid4().hex
    schema = sql.Identifier(name)
    with db.connection() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    try:
        with patch.dict(os.environ, PGOPTIONS="-c search_path=" + name):
            db.migrate()
            from snaptriage.retrieval import seed
            seed()
            password = uuid4().hex
            auth.create_operator("smoke", "smoke", "operator", password)
            run_http("smoke", password)
    finally:
        with db.connection() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


if __name__ == "__main__":
    main()
