"""Build offline reference inputs in the API's multipart format."""
import json
from pathlib import Path


def load_parts(case_id, root=Path(__file__).resolve().parent):
    if case_id not in {f"{n:02}" for n in range(1, 21)}:
        raise ValueError("Unknown reference case")
    ticket = json.loads((root / f"{case_id}.input.json").read_text(encoding="utf-8"))
    if set(ticket) - {"description", "image", "log_text"}:
        raise ValueError("Unexpected field in reference input")
    parts = {"description": (None, ticket["description"])}
    if "log_text" in ticket:
        parts["log_text"] = (None, ticket["log_text"])
    if "image" in ticket:
        if ticket["image"] != f"images/{case_id}.png":
            raise ValueError("Invalid attachment path")
        parts["image"] = ("attachment.png", (root / ticket["image"]).read_bytes(), "image/png")
    if len(parts) < 2:
        raise ValueError("Missing evidence")
    return parts
