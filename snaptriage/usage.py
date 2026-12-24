"""Call accounting is reserved before a remote request so lost responses stay unknown."""

import json
import os
from contextvars import ContextVar
from contextlib import contextmanager
from decimal import Decimal

from . import db

current_job = ContextVar("current_job", default=None)


@contextmanager
def local(job, model):
    counts = {"tokens": 0}
    if not job or not job.get("ticket_id"):
        yield counts
        return
    with db.connection() as cur:
        cur.execute(
            """INSERT INTO model_calls(ticket_id,stage,attempt,model,tariff,input_tokens,cached_tokens,
                    output_tokens,cost_usd) VALUES (%s,%s,%s,%s,'local',0,0,0,0) RETURNING id""",
            (job["ticket_id"], job["stage"], job["attempts"], model),
        )
        ident = cur.fetchone()["id"]
    error = None
    try:
        yield counts
    except Exception:
        error = "local_processing_error"
        raise
    finally:
        with db.connection() as cur:
            cur.execute(
                "UPDATE model_calls SET ended_at=clock_timestamp(),error_code=%s,input_tokens=%s WHERE id=%s",
                (error, counts["tokens"], ident),
            )


def remote_start(model):
    job = current_job.get()
    if not job:
        return None, {}
    prices = json.loads(os.getenv("SNAPTRIAGE_PRICES_JSON") or "{}").get(model, {})
    with db.connection() as cur:
        cur.execute(
            """INSERT INTO model_calls(ticket_id,stage,attempt,model,tariff)
                    VALUES (%s,%s,%s,%s,%s) RETURNING id""",
            (
                job["ticket_id"],
                job["stage"],
                job["attempts"],
                model,
                prices.get("version", "unpriced"),
            ),
        )
        return cur.fetchone()["id"], prices


def remote_end(call, metadata=None, error=None):
    ident, prices = call
    if ident is None:
        return
    inp = cached = out = cost = None
    if metadata and "promptTokenCount" in metadata and "totalTokenCount" in metadata:
        gross = max(0, int(metadata["promptTokenCount"]))
        cached = min(gross, max(0, int(metadata.get("cachedContentTokenCount", 0))))
        inp, out = gross - cached, max(0, int(metadata["totalTokenCount"]) - gross)
        if all(k in prices for k in ("version", "input", "cached", "output")):
            cost = (
                sum(
                    n * Decimal(str(prices[k]))
                    for n, k in [(inp, "input"), (cached, "cached"), (out, "output")]
                )
                / 1_000_000
            )
    with db.connection() as cur:
        cur.execute(
            """UPDATE model_calls SET ended_at=clock_timestamp(),input_tokens=%s,cached_tokens=%s,
                    output_tokens=%s,cost_usd=%s,error_code=%s WHERE id=%s""",
            (inp, cached, out, cost, error, ident),
        )


def report(environment, days):
    with db.connection() as cur:
        cur.execute(
            """WITH cohort AS (
            SELECT * FROM tickets WHERE environment=%s AND created_at>=now()-%s*interval '1 day'
        ), first_pick AS (
            SELECT ticket_id,min(at) AS picked FROM ticket_events WHERE event='started' GROUP BY ticket_id
        ) SELECT count(*) AS tickets, count(*) FILTER(WHERE status='Needs Human Review') AS reviews,
            count(*) FILTER(WHERE status IN ('Ready','Needs Human Review')) AS finished,
            avg(extract(epoch from picked-created_at)) AS queue_seconds,
            avg(extract(epoch from updated_at-picked)) FILTER(WHERE status IN ('Ready','Needs Human Review')) AS analysis_seconds,
            avg(extract(epoch from updated_at-created_at)) FILTER(WHERE status IN ('Ready','Needs Human Review')) AS total_seconds
            FROM cohort LEFT JOIN first_pick ON ticket_id=id""",
            (environment, days),
        )
        result = dict(cur.fetchone())
        cur.execute(
            """SELECT count(c.id) AS calls,count(*) FILTER(WHERE c.cost_usd IS NULL) AS unknown_calls,
                    coalesce(sum(c.cost_usd),0) AS known_usd,coalesce(sum(input_tokens),0) AS input_tokens,
                    coalesce(sum(cached_tokens),0) AS cached_tokens,coalesce(sum(output_tokens),0) AS output_tokens
                    FROM model_calls c JOIN tickets t ON t.id=c.ticket_id
                    WHERE environment=%s AND t.created_at>=now()-%s*interval '1 day'""",
            (environment, days),
        )
        result.update(cur.fetchone())
        cur.execute(
            """SELECT stage,count(*) FILTER(WHERE event='retry') AS retries,
                    count(*) FILTER(WHERE event IN ('retry','stopped','lease_expired')) AS errors FROM ticket_events e
                    JOIN tickets t ON e.ticket_id=t.id WHERE environment=%s AND t.created_at>=now()-%s*interval '1 day'
                    GROUP BY stage ORDER BY stage""",
            (environment, days),
        )
        result["stages"] = cur.fetchall()
        cur.execute(
            """SELECT coalesce(sum(cost_usd),0) AS known_usd,coalesce(sum(tokens),0) AS tokens
                     FROM index_runs WHERE at>=now()-%s*interval '1 day'""",
            (days,),
        )
        result["shared_index"] = cur.fetchone()
        result["days"] = days
        return result


def details(environment, ticket_id):
    with db.connection() as cur:
        cur.execute(
            "SELECT id FROM tickets WHERE id=%s AND environment=%s",
            (str(ticket_id), environment),
        )
        if not cur.fetchone():
            return None
        cur.execute(
            """SELECT stage,attempt,model,tariff,started_at,ended_at,input_tokens,cached_tokens,
                     output_tokens,cost_usd,error_code FROM model_calls WHERE ticket_id=%s ORDER BY id""",
            (str(ticket_id),),
        )
        return cur.fetchall()
