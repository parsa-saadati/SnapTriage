import argparse
import getpass
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from psycopg2.errors import UniqueViolation

from .db import connection

bearer = OAuth2PasswordBearer(tokenUrl="/v1/auth/login")
SESSION_SECONDS = 8 * 3600


@dataclass(frozen=True)
class Operator:
    username: str
    environment: str
    role: str


def _password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2)


def create_operator(username, environment, role, password):
    for name in (username, environment):
        if not name.strip() or name != name.strip() or len(name) > 128 or "\x00" in name:
            raise ValueError("Use a nonempty name up to 128 characters without surrounding spaces.")
    if role not in ("operator", "lead") or not 12 <= len(password) <= 256:
        raise ValueError("Choose operator/lead and a password of 12 to 256 characters.")
    salt = secrets.token_bytes(16)
    digest = _password_hash(password, salt)
    with connection() as cur:
        cur.execute("INSERT INTO operators(username,environment,role,salt,password_hash) VALUES (%s,%s,%s,%s,%s)",
                    (username, environment, role, salt, digest))


def manage_operator(username, environment, new_password=None):
    """Disable an account or set a fresh password and enable it, revoking all old sessions."""
    if new_password is not None and not 12 <= len(new_password) <= 256:
        raise ValueError("Choose a password of 12 to 256 characters.")
    salt = secrets.token_bytes(16)
    digest = _password_hash(new_password, salt) if new_password else secrets.token_bytes(64)
    with connection() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(411, hashtext(%s))", (username,))
        cur.execute("""UPDATE operators SET salt=%s,password_hash=%s,disabled=%s
                       WHERE username=%s AND environment=%s""",
                    (salt, digest, new_password is None, username, environment))
        if not cur.rowcount:
            raise ValueError("Account not found in this environment.")
        cur.execute("DELETE FROM operator_sessions WHERE username=%s", (username,))


def login(username, password):
    if len(username) > 128 or "\x00" in username or len(password) > 256:
        return None
    with connection() as cur:
        cur.execute("SELECT salt,password_hash FROM operators WHERE username=%s AND NOT disabled", (username,))
        row = cur.fetchone()
    # Unknown usernames take the same password derivation path.
    salt = bytes(row["salt"]) if row else bytes(16)
    candidate = _password_hash(password, salt)
    if not row or not hmac.compare_digest(candidate, bytes(row["password_hash"])):
        return None
    token = secrets.token_urlsafe(32)
    with connection() as cur:
        # A concurrent reset must never leave a new session authenticated by the old password.
        cur.execute("SELECT pg_advisory_xact_lock(411, hashtext(%s))", (username,))
        cur.execute("SELECT 1 FROM operators WHERE username=%s AND NOT disabled AND salt=%s",
                    (username, salt))
        if not cur.fetchone():
            return None
        cur.execute("DELETE FROM operator_sessions WHERE expires_at <= now()")
        cur.execute("""
            INSERT INTO operator_sessions(token_hash,username,expires_at)
            VALUES (%s,%s,now() + %s * interval '1 second')
        """, (token_digest(token), username, SESSION_SECONDS))
    return token


def token_digest(token):
    return hashlib.sha256(token.encode()).digest()


def current_operator(token: str = Depends(bearer)):
    with connection() as cur:
        cur.execute("""
            SELECT o.username,o.environment,o.role FROM operator_sessions s
            JOIN operators o ON o.username=s.username
            WHERE s.token_hash=%s AND s.expires_at > now() AND NOT o.disabled
        """, (token_digest(token),))
        row = cur.fetchone()
    if not row:
        raise HTTPException(401, "برای ادامه دوباره وارد شوید.", headers={"WWW-Authenticate": "Bearer"})
    return Operator(**row)


def require_lead(operator: Operator = Depends(current_operator)):
    if operator.role != "lead":
        raise HTTPException(403, "مشاهدهٔ شاخص‌ها به نقش مسئول فنی نیاز دارد.")
    return operator


def revoke(token):
    with connection() as cur:
        cur.execute("DELETE FROM operator_sessions WHERE token_hash=%s", (token_digest(token),))


def main():
    parser = argparse.ArgumentParser(description="Manage a SnapTriage account")
    parser.add_argument("username")
    parser.add_argument("environment")
    parser.add_argument("--role", choices=("operator","lead"), default="operator")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--disable", action="store_true", help="Disable login and revoke sessions")
    actions.add_argument("--reset", action="store_true", help="Reset password and reactivate")
    args = parser.parse_args()
    if args.disable:
        try:
            return manage_operator(args.username, args.environment)
        except ValueError as exc:
            parser.error(str(exc))
    password = getpass.getpass("New password: ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords do not match.")
    try:
        if args.reset:
            return manage_operator(args.username, args.environment, password)
        create_operator(args.username, args.environment, args.role, password)
    except UniqueViolation:
        parser.error("Username already exists.")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
