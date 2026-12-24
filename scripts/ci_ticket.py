"""Create the synthetic recovery sample inside the disposable CI Compose project."""

import json
import os
import uuid

import httpx
from compose_smoke import load_parts, submit

from snaptriage import auth, github


def main():
    repo = "snaptriage-ci/fixture"
    if (
        github.repository() != repo
        or os.environ.get("SNAPTRIAGE_GITHUB_MODE") != "connector"
    ):
        raise RuntimeError(
            "The recovery fixture requires the isolated CI repository setting."
        )
    operator = "ci-" + uuid.uuid4().hex
    password = uuid.uuid4().hex
    auth.create_operator(operator, operator, "operator", password)
    with httpx.Client(
        base_url="http://api:8000", timeout=10, trust_env=False
    ) as client:
        login = client.post(
            "/v1/auth/login", data={"username": operator, "password": password}
        )
        client.headers["Authorization"] = (
            "Bearer " + login.raise_for_status().json()["access_token"]
        )
        files = load_parts("02") | {"image": load_parts("06")["image"]}
        ticket = submit(client, files)
        assert (
            ticket["status"] == "Ready" and ticket["outcome"]["severity"] == "Critical"
        )
        endpoint = f"/v1/tickets/{ticket['id']}/github-issue"
        client.post(f"/v1/tickets/{ticket['id']}/actions",
                    json={"action": "claim", "revision": 0}).raise_for_status()
        preview = client.get(endpoint).raise_for_status().json()
        approval = {"digest": preview["digest"]}
        assert client.post(endpoint, json=approval).status_code == 202
        job = github.claim()
        assert (
            job and str(job["ticket_id"]) == ticket["id"] and job["action"] == "create"
        )
        url = f"https://github.com/{repo}/issues/1"

        def fake_github(request):
            assert (
                request.method == "POST" and request.url.path == f"/repos/{repo}/issues"
            )
            data = json.loads(request.content)
            assert data == preview["payload"]
            return httpx.Response(201, json=dict(data, number=1, html_url=url))

        with httpx.Client(transport=httpx.MockTransport(fake_github)) as transport:
            github.dispatch(job, transport)
        receipt = client.post(endpoint, json=approval)
        assert receipt.status_code == 200 and receipt.json()["url"] == url
        assert set(receipt.json()["labels"]) == {"severity:critical", "team:backend"}
        print(ticket["id"])


if __name__ == "__main__":
    main()
