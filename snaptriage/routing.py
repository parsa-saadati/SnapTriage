"""Exact routing for structured application events. No expressions or executable config."""
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)
    service: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,80}$")
    code: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,80}$")
    severity: Literal["Low", "Medium"]
    team: Literal["Backend", "Frontend", "Billing"]
    hypothesis: str = Field(min_length=1, max_length=600)
    next_action: str = Field(min_length=1, max_length=600)
    doc_id: str | None = None


@lru_cache(maxsize=1)
def routes():
    path = Path(__file__).resolve().parents[1] / "config/routes.json"
    rules = TypeAdapter(list[Rule]).validate_json(path.read_bytes())
    mapping = {(r.service, r.code): r for r in rules}
    if len(mapping) != len(rules):
        raise ValueError("Duplicate service/code pair in routes.json")
    return mapping


def match(line):
    if "service" not in line or "code" not in line:
        return None
    if line.lstrip().startswith("{"):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            return None
    else:
        event = dict(re.findall(r"(?:^|\s)(service|code|error_code)=(\S+)", line))
    service, code = event.get("service"), event.get("code", event.get("error_code"))
    if isinstance(service, str) and isinstance(code, str):
        return routes().get((service, code))
    return None
