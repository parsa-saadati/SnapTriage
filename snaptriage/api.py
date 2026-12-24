import hashlib
import html
from pathlib import Path
import logging
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.datastructures import UploadFile

from . import auth, db, github, uploads, usage, workflow


class ApiError(BaseModel):
    code: str
    message: str
    request_id: UUID


app = FastAPI(title="SnapTriage", version="1.0.0",
              responses={n: {"model": ApiError} for n in (401, 403, 404, 409, 413, 415, 422, 429, 500, 503)})


def error(request, status, code, message, headers=None):
    request_id = request.state.request_id
    route = request.scope.get("route")
    logging.getLogger("uvicorn.error").log(
        logging.ERROR if status >= 500 else logging.INFO,
        "request_id=%s method=%s route=%s status=%s code=%s",
        request_id, request.method, getattr(route, "path", "unmatched"), status, code,
    )
    return JSONResponse(status_code=status, content={"code": code, "message": message,
                        "request_id": request_id}, headers={**(headers or {}), "X-Request-ID": request_id,
                                                            "Cache-Control": "no-store"})


@app.middleware("http")
async def identify_request(request: Request, call_next):
    request.state.request_id = str(uuid4())
    path = request.scope["path"].rstrip("/")
    if request.method == "POST" and path != "/v1/tickets":
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 16384:
                return error(request, 413, "payload_too_large", "حجم درخواست بیش از حد مجاز است.")
            body.extend(part)
        request._body = bytes(body)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if path not in ("/docs", "/redoc", "/docs/oauth2-redirect"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'"
        )

    response.headers["X-Request-ID"] = request.state.request_id
    if request.url.path.startswith(("/v1/", "/docs/")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    codes = {400: "bad_request", 401: "authentication_required", 403: "forbidden",
             404: "not_found", 405: "method_not_allowed", 409: "idempotency_conflict",
             413: "payload_too_large", 415: "unsupported_media", 422: "invalid_input",
             429: "image_rate_limited", 503: "rate_limiter_unavailable"}
    if request.url.path.endswith("/github-issue"):
        codes[409] = "publication_conflict"
    if request.url.path.endswith("/actions"):
        codes[409] = "workflow_conflict"
    if request.url.path.endswith("/login"):
        codes[429] = "login_rate_limited"
    return error(request, exc.status_code, codes.get(exc.status_code, "http_error"), exc.detail, exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    fields = ", ".join(str(e["loc"][-1]) for e in exc.errors() if e["loc"])
    return error(request, 422, "invalid_input", f"مقدار ورودی را بررسی کنید ({fields}).")


@app.exception_handler(Exception)
async def internal_error(request, exc):
    return error(request, 500, "internal_error", "خطای داخلی سرویس. شناسهٔ پیگیری را نگه دارید.")


@app.get("/health/ready", include_in_schema=False)
def ready():
    with db.connection() as cur:
        cur.execute("SELECT 1 FROM schema_migrations LIMIT 1")
    return {"status": "ready"}


@app.post("/v1/auth/login")
def sign_in(request: Request, form: OAuth2PasswordRequestForm = Depends()):
    uploads.reserve("login", request.client.host, 10)
    token = auth.login(form.username, form.password)
    if not token:
        raise HTTPException(401, "نام کاربری یا رمز معتبر نیست.", headers={"WWW-Authenticate": "Bearer"})
    return {"access_token": token, "token_type": "bearer", "expires_in": auth.SESSION_SECONDS}


@app.post("/v1/auth/logout", status_code=204)
def sign_out(token: str = Depends(auth.bearer), operator: auth.Operator = Depends(auth.current_operator)):
    auth.revoke(token)
    return Response(status_code=204)


@app.post("/v1/tickets", status_code=202, openapi_extra={"requestBody": {"required": True, "content": {
    "multipart/form-data": {"schema": {"type": "object", "required": ["description"],
        "anyOf": [{"required": ["image"]}, {"required": ["log_text"]}],
        "properties": {"description": {"type": "string"}, "log_text": {"type": "string"},
                       "image": {"type": "string", "format": "binary"}}}}}}})
async def create_ticket(request: Request,
                        idempotency_key: str | None = Header(None, max_length=128),
                        operator: auth.Operator = Depends(auth.current_operator)):
    if idempotency_key is not None and not idempotency_key.strip():
        raise HTTPException(422, "کلید تکرار خالی است.")
    form = await uploads.parse_form(request)
    try:
        if set(form) - {"description", "image", "log_text"} or len(form.multi_items()) != len(form):
            raise HTTPException(422, "فیلد ناشناخته یا تکراری است.")
        description, log_text, image = form.get("description", ""), form.get("log_text", ""), form.get("image")
        if not isinstance(description, str) or not isinstance(log_text, str):
            raise HTTPException(422, "شرح و لاگ باید متنی باشند.")
        description = description.strip()
        if not description or "\x00" in description + log_text or (not log_text.strip() and image is None):
            raise HTTPException(422, "شرح و دست‌کم یک تصویر یا لاگ لازم است.")
        if len(description.encode()) > 8192 or len(log_text.encode()) > 32768:
            raise HTTPException(413, "شرح تا ۸ KiB و لاگ تا ۳۲ KiB پذیرفته می‌شود.")
        clean = mime = digest = None
        if image is not None:
            if not isinstance(image, UploadFile):
                raise HTTPException(422, "ضمیمه باید فایل تصویر باشد.")
            raw = await image.read(uploads.MAX_IMAGE + 1)
            if len(raw) > uploads.MAX_IMAGE:
                raise HTTPException(413, "حجم تصویر بیشتر از ۵ MiB است.")
            await run_in_threadpool(uploads.reserve_image, request.client.host)
            clean, mime = await run_in_threadpool(uploads.sanitize, raw, image.content_type)
            digest = hashlib.sha256(raw).hexdigest()
    finally:
        await form.close()
    try:
        return await run_in_threadpool(db.submit, operator.environment, description, log_text if log_text.strip() else "",
                                       idempotency_key, clean, mime, digest)
    except db.KeyConflict:
        raise HTTPException(409, "این کلید قبلاً برای ورودی دیگری استفاده شده است.") from None


@app.get("/v1/tickets")
def list_tickets(status: Literal["Queued", "Analyzing Log", "Analyzing Image", "Searching Docs", "Generating Triage",
                                "Ready", "Needs Human Review"] | None = None,
                 severity: Literal["Low", "Medium", "Critical"] | None = None,
                 owner_team: Literal["Frontend", "Backend", "Billing"] | None = None,
                 q: str = Query("", max_length=128, pattern=r"^[^\x00]*$"),
                 scope: Literal["mine", "unassigned", "open", "resolved"] | None = None,
                 limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0, le=2**63-1),
                 operator: auth.Operator = Depends(auth.current_operator)):
    return db.list_tickets(operator.environment, status, severity, owner_team, limit, offset,
                           q.strip(), scope, operator.username)


@app.get("/v1/metrics")
def metrics(days: int | None = Query(None,ge=1,le=365), operator: auth.Operator = Depends(auth.require_lead)):
    """Current ticket counts in the authenticated technical lead's environment."""
    return usage.report(operator.environment,days) if days else db.status_counts(operator.environment)


@app.get("/v1/tickets/{ticket_id}")
def read_ticket(ticket_id: UUID, operator: auth.Operator = Depends(auth.current_operator)):
    ticket = db.fetch(operator.environment, ticket_id)
    if ticket is None:
        raise HTTPException(404, "تیکت پیدا نشد.")
    return ticket


@app.get("/docs/{slug}",response_class=HTMLResponse,include_in_schema=False)
def product_doc(slug: str, request: Request, operator: auth.Operator = Depends(auth.current_operator)):
    with db.connection() as cur:
        cur.execute("SELECT title,body,url FROM product_documents WHERE split_part(url,'#',1)=%s",("/docs/"+slug,))
        row=cur.fetchone()
    if not row:
        raise HTTPException(404,"سند پیدا نشد.")
    if request.headers.get("accept") == "application/json":
        return JSONResponse(dict(row))
    title=html.escape(row["title"])
    anchor=html.escape(row["url"].split("#")[-1])
    return f'<html lang="fa" dir="rtl"><meta charset="UTF-8"><title>{title}</title><main style="max-width:52rem;margin:3rem auto;font:18px/2 sans-serif"><h1 id="{anchor}">{title}</h1>'+''.join(
        '<p>'+html.escape(p)+'</p>' for p in row["body"].split("\n\n") if not p.startswith('#'))+'</main></html>'


@app.post("/v1/tickets/{ticket_id}/actions")
def take_action(ticket_id: UUID, body: workflow.Action, operator: auth.Operator = Depends(auth.current_operator)):
    return workflow.apply(operator, ticket_id, body)


@app.get("/v1/me")
def me(operator: auth.Operator=Depends(auth.current_operator)):
    return operator


@app.get("/v1/tickets/{ticket_id}/usage")
def ticket_usage(ticket_id: UUID, operator: auth.Operator=Depends(auth.require_lead)):
    data=usage.details(operator.environment,ticket_id)
    if data is None:
        raise HTTPException(404,"تیکت پیدا نشد.")
    return data


class PublishApproval(BaseModel):
    digest: str = Field(min_length=1, max_length=64)
    confirm_retry: bool=False


@app.get("/v1/tickets/{ticket_id}/github-issue")
def issue_preview(ticket_id: UUID,operator: auth.Operator=Depends(auth.current_operator)):
    return github.preview(operator.environment,ticket_id)


@app.post("/v1/tickets/{ticket_id}/github-issue",status_code=202)
def issue_publish(ticket_id: UUID,body: PublishApproval,response: Response,operator: auth.Operator=Depends(auth.current_operator)):
    result=github.approve(operator,ticket_id,body.digest,body.confirm_retry)
    if result["state"]=="published":
        response.status_code=200
    return result


STATIC=Path(__file__).with_name("static")
if not STATIC.is_dir():
    STATIC=Path(__file__).resolve().parents[1]/"web/dist"
if (STATIC/"assets").is_dir():
    app.mount("/assets",StaticFiles(directory=STATIC/"assets"),name="assets")


@app.get("/",include_in_schema=False)
def workbench():
    if not (STATIC/"index.html").exists():
        raise HTTPException(503,"رابط اپراتور را با npm run build در پوشهٔ web بسازید.")
    return FileResponse(STATIC/"index.html",headers={"Cache-Control":"no-cache"})
