"""Turn product signals into a decision whose references resolve on the server."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    severity: Literal["Low", "Medium", "Critical"]
    owner_team: Literal["Frontend", "Backend", "Billing"]
    hypothesis: str = Field(min_length=1, max_length=600)
    next_action: str = Field(min_length=1, max_length=600)
    evidence_ids: list[str] = Field(min_length=1)
    chunk_id: str | None


def report_signals(text):
    return [dict(re.findall(r"([a-z_]+)=([^\s]+)", line)) for line in text.splitlines()]


def number(row, field):
    try:
        value = float(row[field])
        return value if abs(value) < 1e16 else 0
    except (KeyError, ValueError):
        return 0


def count(row, field):
    value = row.get(field, "")
    return int(value) if re.fullmatch(r"[0-9]{1,15}", value) else 0


def critical(log):
    rows = report_signals(log)
    lines = log.splitlines()
    for index, r in enumerate(rows):
        failed, total = count(r, "callback_failed_orders"), count(r, "total_orders")
        if (
            r.get("endpoint", "").partition("?")[0].rstrip("/") == "/payment/callback"
            and 1 < failed <= total
            and failed / total >= 0.5
            and 1 < count(r, "distinct_customers") <= total
            and r.get("window")
        ):
            return (
                "Backend",
                "D1",
                "برای چند مشتری، دست‌کم نیمی از بازگشت‌های پرداخت در بازهٔ ثبت‌شده ناموفق بوده است.",
            )
        if (
            r.get("duplicate_settled_debits") == "true"
            and count(r, "affected_orders") > 1
        ):
            settled = {}
            for entry in rows:
                if (
                    entry.get("direction") == "debit"
                    and entry.get("state") == "settled"
                    and entry.get("order")
                    and entry.get("entry")
                ):
                    settled.setdefault(entry["order"], set()).add(entry["entry"])
            if any(len(v) > 1 for v in settled.values()):
                return (
                    "Billing",
                    "D3",
                    "تطبیق دفتر مالی، برداشت‌های قطعی تکراری را در چند سفارش نشان می‌دهد.",
                )
        if (
            r.get("queue") == "activation"
            and r.get("state") == "halted"
            and any(
                a.get("window") == r.get("window")
                and a.get("window")
                and count(a, "paid_accounts_without_access") > 1
                for a in rows
            )
        ):
            return (
                "Backend",
                "D6",
                "توقف صف با قطع دسترسی حساب‌های پرداخت‌شده در همان بازه همراه است.",
            )
        if (
            r.get("cancellation") == "confirmed"
            and r.get("cancelled_before_renewal") == "true"
            and count(r, "distinct_customers") > 1
        ):
            if any(
                count(a, "bank_debits_settled") > 1
                and count(a, "renewed_debts") >= count(a, "bank_debits_settled")
                and (
                    j == index
                    or (r.get("cohort") and a.get("cohort") == r["cohort"])
                    or (
                        j == index + 1
                        and lines[j].split()[:1] == ["same_cohort"]
                        and not a.get("cohort")
                    )
                )
                for j, a in enumerate(rows)
            ):
                return (
                    "Billing",
                    "D9",
                    "برداشت قطعی پس از لغو تمدید برای چند مشتری ثبت شده است.",
                )
    return None


def extra_signal(job):
    log, desc = job["log_text"], job["description"]
    rows = report_signals(log)
    for row in rows:
        if (
            row.get("applied") == "true"
            and row.get("valid_until")
            and any(a.get("at", "") > row["valid_until"] for a in rows)
        ):
            return (
                "Medium",
                "Billing",
                "D4",
                "قانون تخفیف بعد از زمان اعتبار اعمال شده است.",
            )
        if row.get("event") == "gateway_session_expired" and any(
            a.get("order") == row.get("order") and a.get("callback_received") == "false"
            for a in rows
        ):
            return (
                "Medium",
                "Backend",
                "D5",
                "نشست درگاه منقضی شده و بازگشت همان سفارش ثبت نشده است.",
            )
        if (
            row.get("queue") == "activation"
            and row.get("state") == "stalled"
            and any(
                a.get("account") == row.get("account") and a.get("payment") == "settled"
                for a in rows
            )
        ):
            return (
                "Medium",
                "Backend",
                "D6",
                "کار فعال‌سازی حساب پرداخت‌شده متوقف شده است.",
            )
        if "applied_credit" in row and number(row, "expected_credit") > number(
            row, "applied_credit"
        ):
            return (
                "Medium",
                "Billing",
                "D8",
                "اعتبار استفاده‌نشده به‌طور کامل در صورتحساب اعمال نشده است.",
            )
        if "applied_rate" in row and any(
            a.get("tax_table") == row.get("invoice_table")
            and a.get("account") == row.get("account")
            and "active_rate" in a
            and number(a, "active_rate") != number(row, "applied_rate")
            for a in rows
        ):
            return (
                "Medium",
                "Billing",
                "D8",
                "نرخ محاسبه با جدول فعال همان حساب متفاوت است.",
            )
        if "overlay" in row.get("target", "") and row.get("request_started") == "false":
            return (
                "Medium",
                "Frontend",
                "D2",
                "لایهٔ منو رویداد کلیک را دریافت کرده و دانلود شروع نشده است.",
            )
    image = job["observations"].get("image", {})
    if image.get("state") == "readable":
        words = " ".join(f["quote"] for f in image["findings"])
        if (
            "موبایل" in desc
            and "پرداخت" in desc
            and any(w in words for w in ("رضایت", "کوکی", "پذیرش"))
        ):
            return (
                "Medium",
                "Frontend",
                "D2",
                "گزارش کاربر و پنجرهٔ رضایت، پوشانده‌شدن مسیر پرداخت را محتمل می‌کنند.",
            )
        if "رسید" in desc and "عنوان" in desc and "ادامه" in words:
            return (
                "Low",
                "Frontend",
                "D2",
                "هم‌پوشانی عنوان رسید گزارش شده و کنترل ادامه دیده می‌شود.",
            )
        if (
            "رسید" in desc
            and ("هزارگان" in desc or "یک‌تکه" in desc)
            and re.search(r"\d{5,}", words)
        ):
            return (
                "Low",
                "Frontend",
                "D2",
                "مبلغ قابل خواندن است اما گروه‌بندی رقم‌ها در رسید دیده نمی‌شود.",
            )
        if "ماه" in desc and re.search(
            r"April|January|March|May|June|July|August|October|November|December|February|September",
            words,
            re.I,
        ):
            return "Low", "Frontend", "D7", "نام ماه با زبان صفحهٔ صورتحساب هم‌خوان نیست."
    return None


def finalize(job, evidence, severity, team, hypothesis, action, doc):
    candidates = job["observations"].get("search", [])
    section = next((r for r in candidates if r["doc_id"] == doc), None)
    proposed = Decision(
        severity=severity,
        owner_team=team,
        hypothesis=hypothesis,
        next_action=action,
        evidence_ids=[e["id"] for e in evidence],
        chunk_id=section["chunk_id"] if section else None,
    )
    return materialize(proposed, evidence, candidates, job["description"])


def materialize(proposed, evidence, candidates, description):
    choice = Decision.model_validate(proposed)
    refs = {e["id"]: e for e in evidence}
    docs = {r["chunk_id"]: r for r in candidates}
    if any(i not in refs for i in choice.evidence_ids) or (
        choice.chunk_id is not None and choice.chunk_id not in docs
    ):
        raise ValueError("invalid evidence or document reference")
    reply = (
        "گزارشتان ثبت شد. لطفاً زمان رخداد و شمارهٔ پیگیری را برای بررسی بفرستید."
        if re.search(r"[\u0600-\u06ff]", description)
        else "We received your report. Please share the time of the incident and the reference number."
    )
    return "Ready", {
        "severity": choice.severity,
        "owner_team": choice.owner_team,
        "root_cause_hypothesis": choice.hypothesis,
        "next_action": choice.next_action,
        "customer_reply_draft": reply,
        "evidence": [refs[i] for i in dict.fromkeys(choice.evidence_ids)],
        "related_doc_url": docs[choice.chunk_id]["url"] if choice.chunk_id else None,
        "chunk_id": choice.chunk_id,
    }
