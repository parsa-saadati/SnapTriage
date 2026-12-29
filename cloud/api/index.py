"""Public guest API. Only synthetic tickets belong here. No outbound integrations."""
import hashlib
import json
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from vercel.blob import sync as blob

from snaptriage import evidence, privacy, visual_signals

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "docs/product").exists():
    ROOT = ROOT.parent
COOKIE = "__Host-snaptriage"
TTL = 3600
PREFIX = "guest-v1/"
app = FastAPI(title="SnapTriage Guest API", docs_url=None, redoc_url=None, openapi_url=None)


def stamp():
    return datetime.now(timezone.utc).isoformat()


def pack(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def fail(status, message):
    return JSONResponse({"message": message}, status_code=status, headers={"Cache-Control": "no-store"})


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method not in ("GET", "POST"):
        return fail(405, "درخواست نامعتبر است.")
    if request.method == "POST":
        origin = request.headers.get("origin", "")
        if (origin != "https://" + request.headers.get("host", "")
                or request.headers.get("x-snaptriage") != "guest"
                or request.headers.get("content-type", "").split(";")[0] != "application/json"):
            return fail(403, "درخواست باید از همین صفحه ارسال شود.")
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or len(size) > 6 or int(size) > 24576:
            return fail(413, "حجم درخواست بیش از حد مجاز است.")
        if len(await request.body()) > 24576:
            return fail(413, "حجم درخواست بیش از حد مجاز است.")
    try:
        response = await call_next(request)
    except Exception as exc:
        logging.warning("guest_request_failed type=%s", type(exc).__name__)
        return fail(503, "سرویس موقتاً در دسترس نیست. نسخهٔ مرورگری را امتحان کنید.")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(HTTPException)
async def error(request, exc):
    response = fail(exc.status_code, exc.detail)
    if isinstance(exc, ConcurrentUpdate):
        issue(response, *exc.current)
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return fail(422, "شرح و لاگ را کوتاه‌تر کنید و قالب ورودی را بررسی کنید.")


def cipher():
    return Fernet(os.environ["SNAPTRIAGE_SESSION_KEY"].encode())


def issue(response, sid, revision, expires):
    token = cipher().encrypt(pack([sid, revision, expires])).decode()
    response.set_cookie(COOKIE, token, max_age=max(1, expires - int(time.time())),
                        httponly=True, secure=True, samesite="strict", path="/")


def identity(request):
    try:
        sid, version, expires = json.loads(cipher().decrypt(request.cookies.get(COOKIE, "").encode(), ttl=TTL))
        if time.time() < expires:
            return sid, version, expires
    except (InvalidToken, ValueError):
        pass
    return None


@app.get("/v1/me")
def me(request: Request, response: Response):
    current = identity(request)
    if not current:
        current = (uuid4().hex, 0, int(time.time()) + TTL)
        issue(response, *current)
    return dict(username="Guest", role="guest", environment="FastAPI", expires_at=current[2])


def key(sid, version):
    return f"{PREFIX}{sid}/{version}.bin"


class ConcurrentUpdate(HTTPException):
    def __init__(self, sid, version, expires):
        super().__init__(409, "نسخهٔ جدیدتری از تیکت وجود دارد. صفحه را بازخوانی کنید.")
        self.current = (sid, version, expires)


class Workspace:
    """Immutable encrypted snapshots with create-only writes, scoped to one signed cookie."""
    def __init__(self, request: Request, response: Response):
        current = identity(request)
        if not current:
            raise HTTPException(401, "نشست مهمان پایان یافت. صفحه را بازخوانی کنید.")
        self.sid, self.version, self.expires = current
        self.response = response
        self.rows = []
        if self.version:
            raw = blob.get_blob(key(self.sid, self.version), access="private").body
            sid, revision, self.rows = json.loads(cipher().decrypt(raw))
            if (sid, revision) != (self.sid, self.version):
                raise HTTPException(503, "خواندن اطلاعات ممکن نیست.")

    def find(self, tid):
        for row in self.rows:
            if row["id"] == str(tid):
                return row
        raise HTTPException(404, "تیکت در نشست شما پیدا نشد.")

    def save(self):
        if self.version >= 20:
            raise HTTPException(429, "سقف تغییرات نشست پر شده است. نسخهٔ مرورگری را امتحان کنید.")
        version = self.version + 1
        data = cipher().encrypt(pack([self.sid, version, self.rows]))
        if len(data) > 160000:
            raise HTTPException(413, "فضای گزارش‌های این نشست پر شده است.")
        try:
            blob.put_blob(key(self.sid, version), data, access="private", allow_overwrite=False,
                          add_random_suffix=False, cache_control_max_age=60)
        except blob.BlobError as exc:
            if exc.status_code in (400, 409, 412):
                # If a write succeeded but the response was lost, restore the committed revision.
                saved = blob.get_blob(key(self.sid, version), access="private").body
                sid, found, _ = json.loads(cipher().decrypt(saved))
                if (sid, found) == (self.sid, version):
                    raise ConcurrentUpdate(sid, found, self.expires) from None
            raise
        issue(self.response, self.sid, version, self.expires)


@lru_cache(maxsize=1)
def documents():
    folder = ROOT / "docs/product"
    catalog = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
    return [dict(doc, doc_id=k, chunk_id=f"{k}:{doc['version']}:0",
                 body=(folder / doc["path"]).read_text(encoding="utf-8"))
            for k, doc in catalog.items()]


@app.get("/docs/{slug}")
def document(slug: str):
    for doc in documents():
        if doc["url"].split("#")[0] == "/docs/" + slug:
            return doc
    raise HTTPException(404, "سند پیدا نشد.")


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    description: str = Field(min_length=1, max_length=600)
    log: str = Field(default="", max_length=4096)
    lines: list[str] = Field(default_factory=list, max_length=24)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["claim", "resolve", "reopen", "release"]
    revision: int = Field(ge=0, strict=True)


def analyze(report):
    history, calls = [], []

    def step(stage, model, fn):
        start = stamp()
        history.append(dict(stage=stage, event="started", at=start, attempt=1))
        value = fn()
        end = stamp()
        history.append(dict(stage=stage, event="completed", at=end, attempt=1))
        calls.append(dict(stage=stage, model=model, attempt=1, started_at=start, ended_at=end,
                          cost_usd=0, tariff="local"))
        return value

    description, log = privacy.scrub(report.description), privacy.scrub(report.log)
    if not log and not any(line.strip() for line in report.lines):
        raise HTTPException(422, "برای تحلیل، لاگ یا تصویر خوانا لازم است.")
    if len(log.splitlines()) > 50 or sum(map(len, report.lines)) > 4096:
        raise HTTPException(413, "لاگ یا متن تصویر بیش از حد طولانی است.")
    obs = {}
    if log:
        obs["log"] = step("log", "Log parser", lambda: evidence.extract_log(log))
    if report.lines:
        findings = [dict(quote=privacy.scrub(line[:500]), location=f"line {n}")
                    for n, line in enumerate(report.lines, 1) if line.strip()]
        obs["image"] = step("image", "Visual signals", lambda: visual_signals.classify(findings))
    # Each verified route names its exact document. Never drop it on a weak keyword match.
    obs["search"] = step("search", "Product catalog", documents)
    job = dict(description=description, log_text=log, observations=obs)
    status, outcome = step("merge", "SnapTriage rules", lambda: evidence.merge(job))
    if status == "Needs Human Review":
        outcome["customer_reply_draft"] = outcome.get("question")
    return dict(id=str(uuid4()), description=description, status=status, outcome=outcome,
                severity=outcome.get("severity"), owner_team=outcome.get("owner_team"),
                created_at=history[0]["at"], updated_at=history[-1]["at"], calls=calls,
                history=history, actions=[], revision=0, assignee=None, resolved_at=None)


@app.post("/v1/tickets", status_code=201)
def submit(body: Report, workspace: Workspace = Depends(),
           idempotency_key: UUID = Header()):
    digest = hashlib.sha256(pack(body.model_dump())).hexdigest()
    for item in workspace.rows:
        if item["key"] == str(idempotency_key):
            if item["digest"] != digest:
                raise HTTPException(409, "کلید تکراری با اطلاعات متفاوت ارسال شد.")
            return {"id": item["id"], "status": item["status"]}
    if len(workspace.rows) >= 5:
        raise HTTPException(429, "سقف ۵ تیکت این نشست پر شد. می‌توانید نسخهٔ مرورگری را ادامه دهید.")
    row = analyze(body)
    row.update(key=str(idempotency_key), digest=digest)
    workspace.rows.insert(0, row)
    workspace.save()
    return {"id": row["id"], "status": row["status"]}


@app.get("/v1/tickets")
def inbox(q: str = Query("", max_length=128), status: str = "", severity: str = "",
          owner_team: str = "", scope: str = "", workspace: Workspace = Depends()):
    fields = ("id", "description", "status", "created_at", "updated_at", "assignee",
              "resolved_at", "severity", "owner_team", "revision")
    items = []
    for r in workspace.rows:
        if any(v and r[k] != v for k, v in (("status", status), ("severity", severity), ("owner_team", owner_team))):
            continue
        if scope and scope not in ("resolved", "open", "unassigned", "mine"):
            continue
        if scope and (scope == "resolved") != bool(r["resolved_at"]):
            continue
        if scope in ("mine", "unassigned") and bool(r["assignee"]) != (scope == "mine"):
            continue
        if q.lower() in r["description"].lower() or r["id"].startswith(q.lower()):
            items.append({k: r[k] for k in fields})
    return dict(items=items, next_offset=None)


@app.get("/v1/tickets/{tid}")
def detail(tid: UUID, workspace: Workspace = Depends()):
    return {k: v for k, v in workspace.find(tid).items() if k not in ("digest", "key", "calls")}


@app.get("/v1/tickets/{tid}/usage")
def usage(tid: UUID, workspace: Workspace = Depends()):
    return workspace.find(tid)["calls"]


@app.post("/v1/tickets/{tid}/actions")
def update(tid: UUID, body: Action, workspace: Workspace = Depends()):
    t = workspace.find(tid)
    allowed = {"reopen"} if t["resolved_at"] else {"resolve", "release"} if t["assignee"] else {"claim"}
    if body.action not in allowed or body.revision != t["revision"]:
        raise HTTPException(409, "وضعیت تیکت تغییر کرده است. آن را بازخوانی کنید.")
    t["assignee"] = "Guest" if body.action in ("claim", "resolve") else None
    t["resolved_at"] = stamp() if body.action == "resolve" else None
    t["revision"] += 1
    t["actions"].append(dict(action=body.action, actor="Guest", at=stamp(), revision=t["revision"]))
    workspace.save()
    return {"revision": t["revision"]}


@app.get("/v1/metrics")
def metrics(workspace: Workspace = Depends()):
    rows = workspace.rows
    calls = [c for r in rows for c in r["calls"]]
    seconds = sum((datetime.fromisoformat(r["updated_at"]) - datetime.fromisoformat(r["created_at"])).total_seconds()
                  for r in rows) / max(1, len(rows))
    return dict(tickets=len(rows), reviews=sum(r["status"] == "Needs Human Review" for r in rows),
                finished=len(rows), resolved=sum(bool(r["resolved_at"]) for r in rows),
                analysis_seconds=seconds, total_seconds=seconds, calls=len(calls),
                stages=[dict(stage=s, count=sum(c["stage"] == s for c in calls))
                        for s in sorted({c["stage"] for c in calls})])


@app.get("/api/cleanup")
def cleanup(request: Request):
    secret = os.environ.get("CRON_SECRET")
    if not secret or not secrets.compare_digest(request.headers.get("authorization", ""), "Bearer " + secret):
        raise HTTPException(403, "دسترسی ندارید.")
    cutoff = time.time() - TTL - 300
    expired = [b.pathname for b in blob.query_blobs(prefix=PREFIX)
               if b.pathname.startswith(PREFIX) and b.uploaded_at.timestamp() < cutoff]
    for i in range(0, len(expired), 500):
        blob.delete_blob(expired[i:i + 500])
    return {"deleted": len(expired)}


@app.get("/api/health")
def health():
    return {"service": "SnapTriage", "runtime": "FastAPI", "documents": len(documents())}
