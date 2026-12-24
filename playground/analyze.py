"""Run the same evidence and routing rules as the server in a browser worker."""
import json
from snaptriage import evidence, privacy, visual_signals


def analyze(raw, documents):
    data = json.loads(raw)
    log = privacy.scrub(data["log"])
    findings = [{"quote": privacy.scrub(line[:1000]), "location": f"line {n}"}
                for n, line in enumerate(data["lines"], 1) if line.strip()][:24]
    observations = {"log": evidence.extract_log(log), "search": documents}
    if data["image"]:
        observations["image"] = visual_signals.classify(findings)
    description = privacy.scrub(data["description"])
    status, outcome = evidence.merge(dict(description=description, log_text=log, observations=observations))
    if status == "Needs Human Review":
        outcome["customer_reply_draft"] = outcome["question"]
    doc = next((doc for doc in documents if doc["url"] == outcome.get("related_doc_url")), None)
    return json.dumps(dict(status=status, description=description, outcome=outcome, document=doc))
