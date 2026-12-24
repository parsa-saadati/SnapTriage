"""Remove common credentials before text enters the database or model context."""
import re

COOKIES = re.compile(r"(?im)^([ \t]*(?:set-)?cookie[ \t]*:)[^\r\n]*")
BEARER = re.compile(r"(?i)\b(Bearer|Basic)[ \t]+[A-Za-z0-9._~+/\-=]+")
ASSIGNMENT = re.compile(
    r"""(?ix)(\b(?:api[_-]?key|password|access[_-]?token|refresh[_-]?token|secret|token)\b
         ["']?[ \t]*[:=][ \t]*)(?:"(?:\\.|[^"\\\n])*"|'[^'\n]*'|[^\s&,;]+)"""
)


def scrub(value):
    masked = BEARER.sub(r"\1 [redacted]", COOKIES.sub(r"\1 [redacted]", value))
    return ASSIGNMENT.sub(r'\1"[redacted]"', masked)
