"""Operator actions are serialized separately from worker leases and triage timing."""
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import db


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["claim", "release", "resolve", "reopen"]
    revision: int = Field(ge=0, strict=True)


def apply(operator, ticket_id, request):
    key = str(ticket_id)
    with db.connection() as cur:
        cur.execute("""SELECT status,assignee,resolved_at,revision FROM tickets
                       WHERE environment=%s AND id=%s FOR UPDATE""", (operator.environment, key))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "تیکت پیدا نشد.")
        owner = row["assignee"]
        action = request.action
        allowed = {"reopen"} if row["resolved_at"] else {"resolve", "release"} if owner else {"claim"}
        if (row["status"] not in ("Ready", "Needs Human Review")
                or request.revision != row["revision"] or action not in allowed):
            raise HTTPException(409, "وضعیت تیکت تغییر کرده یا این عملیات مجاز نیست. تیکت را بازخوانی کنید.")
        if owner and owner != operator.username and operator.role != "lead":
            raise HTTPException(403, "فقط مسئول تیکت یا مسئول فنی اجازهٔ این تغییر را دارد.")
        if action == "claim":
            owner = operator.username
        elif action in ("release", "reopen"):
            owner = None
        cur.execute("""UPDATE tickets SET revision=revision+1, assignee=%s,
                       resolved_at=CASE WHEN %s THEN clock_timestamp() END
                       WHERE id=%s RETURNING revision,assignee,resolved_at""",
                    (owner, action == "resolve", key))
        result = cur.fetchone()
        cur.execute("""INSERT INTO ticket_actions(ticket_id,revision,actor,action)
                       VALUES (%s,%s,%s,%s)""", (key, result["revision"], operator.username, action))
        return result
