"""Classify OCR findings from either the server or the on-device recognizer."""
import re


def classify(findings):
    text = "\n".join(f["quote"] for f in findings)
    state = "readable" if findings else "unreadable"
    signal = "none"
    if any(word in text for word in ("هواشناسی", "آب‌وهوا", "آفتابی")):
        state, findings = "irrelevant", []
    elif "تمدید" in text and re.search(r"\d+[/-]\d+[/-]\d+", text):
        signal = "renewal_date_visible"
    elif "رسید" in text and "موفق" in text:
        signal = "receipt_available"
    entity = re.search(r"\b(?:sub|ord|demo)-[0-9]+\b", text)
    return dict(state=state, signal=signal, entity=entity.group() if entity else None, findings=findings)
