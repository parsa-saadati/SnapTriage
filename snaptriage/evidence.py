import re

from . import decision, routing


def extract_log(log):
    evidence = []
    for n, line in enumerate(log.splitlines(), 1):
        kind, subject = "other", None
        order = re.search(r"\border=([\w-]+)", line)
        if order:
            subject = order[1]
        if re.search(r"POST /payment/callback -> 500\b", line):
            kind = "callback_failure"
        elif re.search(r"GET /receipt -> 500 error=template_read\b", line):
            kind = "receipt_failure"
        elif cancelled := re.search(r"GET /subscription/([\w-]+) -> 200 state=cancelled next_renewal=null\b", line):
            kind, subject = "cancelled", cancelled[1]
        elif not routing.match(line) and not re.search(r"error|fail|expired|settled|tax|credit|state=|target=|queue=|status=|خطا|=\S+.*\s+\w+=", line, re.I):
            continue
        evidence.append({"id": f"E{len(evidence)+1}", "line": n, "kind": kind, "subject": subject})
    return evidence


def merge(job):
    observed = job["observations"]
    lines = job["log_text"].splitlines()
    log = observed.get("log", [])
    image = observed.get("image", {})
    evidence = [{"id": item["id"], "source": f"log:{item['line']}", "quote": lines[item["line"]-1]} for item in log]
    for finding in image.get("findings", []):
        evidence.append({"id": f"E{len(evidence)+1}", "source": "image:" + finding["location"], "quote": finding["quote"]})
    def review(reason, question="شناسهٔ سفارش، زمان رخداد و تصویر یا لاگ همان مرحله را می‌فرستید؟"):
        return "Needs Human Review", {"reason": reason, "question": question,
                                       "evidence": evidence}
    signals = {(item["kind"], item["subject"]) for item in log if item["kind"] != "other"}
    quoted_lines = {item["line"] for item in log}
    proof = decision.critical("\n".join(line if n in quoted_lines else "" for n, line in enumerate(lines, 1)))
    if len(signals) > 1:
        if proof and proof[1] == "D1" and {kind for kind, _ in signals} == {"callback_failure"} and not image.get("entity"):
            # Failures on several orders corroborate the aggregate callback incident.
            signals = {("callback_failure", None)}
        else:
            return review("conflicting_evidence")
    kind, subject = next(iter(signals), ("other", None))
    visual, entity = image.get("signal", "none"), image.get("entity")
    if image.get("state") == "readable" and subject and entity and subject != entity:
        return review("conflicting_entities")
    if kind == "receipt_failure" and visual == "receipt_available":
        return review("conflicting_evidence")
    if visual == "payment_control_obscured" and kind != "other":
        return review("conflicting_evidence")
    matched = {rule for item in log if (rule := routing.match(lines[item["line"] - 1]))}
    if matched:
        if len(matched) > 1 or proof or signals or visual != "none":
            return review("conflicting_evidence")
        rule = matched.pop()
        relevant = [e for e in evidence if e["source"].startswith("log:")
                    and routing.match(e["quote"]) == rule]
        state, outcome = decision.finalize(job, relevant, rule.severity, rule.team, rule.hypothesis,
                                           rule.next_action, rule.doc_id)
        return state, {**outcome, "decision_source": "configured_route"}
    if proof:
        team, doc, hypothesis = proof
        if kind != "other" and (kind, doc) != ("callback_failure", "D1"):
            return review("conflicting_evidence")
        if visual == "payment_control_obscured":
            return review("conflicting_evidence")
        action = ("ثبت‌های مالی مربوط به همین رخداد را تطبیق دهید." if team == "Billing"
                  else "رویدادهای سرویس در بازهٔ گزارش را بررسی کنید.")
        state, outcome = decision.finalize(job, evidence, "Critical", team, hypothesis, action, doc)
        return state, {**outcome, "decision_source": "verified_critical_rule"}
    severity, team, doc = "Medium", "Backend", None
    if kind == "callback_failure":
        hypothesis, action = "احتمال خطا در پردازش بازگشت از درگاه وجود دارد.", "رویداد بازگشت همین سفارش بررسی شود."
        doc = "D1"
    elif kind == "receipt_failure":
        hypothesis, action = "احتمال خطا در خواندن قالب رسید وجود دارد.", "بارگذاری قالب همین رسید بررسی شود."
    elif kind == "cancelled" and visual == "renewal_date_visible" and subject == entity:
        severity, team, doc = "Low", "Frontend", "D7"
        hypothesis, action = "تاریخ تمدید اشتراک لغوشده در صفحه مانده است.", "به‌روزرسانی نمایش همین اشتراک بررسی شود."
    elif visual == "payment_control_obscured":
        team, doc = "Frontend", "D2"
        hypothesis, action = "یک لایهٔ رابط دکمهٔ پرداخت را پوشانده است.", "ترتیب لایه‌ها در نمای موبایل بررسی شود."
    elif extra := decision.extra_signal(job):
        severity, team, doc, hypothesis = extra
        action = {"Billing":"ثبت‌های مالی مربوط به همین رخداد را تطبیق دهید.", "Backend":"رویدادهای سرویس در بازهٔ گزارش را بررسی کنید.", "Frontend":"رفتار صفحه را با وضعیت ثبت‌شده تطبیق دهید."}[team]
    else:
        if "پیامک" in job["description"]:
            return review("unverified_debits", "شمارهٔ پیگیری و وضعیت نهایی هر دو تراکنش در دفتر مالی چیست؟")
        if image.get("state") == "irrelevant":
            return review("irrelevant_image", "در کدام مرحله خطا رخ داد و می‌توانید تصویر همان صفحهٔ خطا را بفرستید؟")
        return review("insufficient_evidence")
    return decision.finalize(job, evidence, severity, team, hypothesis, action, doc)
