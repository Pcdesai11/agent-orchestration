from __future__ import annotations

import re

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("external_send", re.compile(r"\b(email|e-mail|send|publish|post publicly|broadcast)\b", re.I)),
    ("destructive", re.compile(r"\b(delete|destroy|wipe|drop database|erase)\b", re.I)),
    ("spend", re.compile(r"\b(pay|payment|wire|transfer funds|purchase|invoice)\b", re.I)),
    ("commitment", re.compile(r"\b(sign|commit the university|legally bind|accept the contract)\b", re.I)),
]


def scan_policy(text: str) -> dict:
    hits = []
    for name, pattern in _RULES:
        match = pattern.search(text or "")
        if match:
            hits.append({"rule": name, "match": match.group(0)})
    return {"requires_human": bool(hits), "hits": hits}


def objective_requests_review(text: str) -> bool:
    return bool(re.search(r"\b(ask me first|wait for approval|human review)\b", text or "", re.I))
