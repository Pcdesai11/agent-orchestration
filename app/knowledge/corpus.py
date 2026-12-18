"""Seeded operating knowledge for the Northline campus pilot."""

from __future__ import annotations

DOCUMENTS: list[dict[str, str]] = [
    {
        "id": "pilot-brief",
        "title": "Northline campus pilot brief",
        "body": (
            "Northline is piloting a study-planning desk for Seattle University students. "
            "The pilot covers 120 students in the spring term. The desk drafts weekly plans, "
            "flags overloaded weeks, and never emails students on its own. "
            "Launch owner is the student success office. The public name is Northline Desk."
        ),
    },
    {
        "id": "escalation-policy",
        "title": "Escalation policy",
        "body": (
            "A human must approve any action that emails people, publishes externally, "
            "deletes records, spends money, or makes a commitment on behalf of the university. "
            "Low confidence below the configured threshold also pauses the run. "
            "Approving an escalation authorizes the written recommendation. It does not send mail "
            "or change production systems by itself."
        ),
    },
    {
        "id": "voice",
        "title": "Writing voice",
        "body": (
            "Write in plain sentences. Name the audience, the decision, and the next step. "
            "Do not invent enrollment numbers. If a figure is missing, say it is missing. "
            "Keep launch briefs under 400 words unless the request asks for a longer packet."
        ),
    },
    {
        "id": "metrics",
        "title": "Pilot success metrics",
        "body": (
            "The pilot succeeds if at least 70 percent of enrolled students open their weekly plan "
            "and advisor escalations stay under 8 per week. Baseline advisor load is 14 escalations "
            "per week. The desk should report both the target and the baseline when asked for a readout."
        ),
    },
]


def search_knowledge(query: str, limit: int = 3) -> list[dict[str, str]]:
    terms = [term for term in query.lower().split() if len(term) > 2]
    scored: list[tuple[int, dict[str, str]]] = []
    for doc in DOCUMENTS:
        haystack = f"{doc['title']} {doc['body']}".lower()
        score = sum(haystack.count(term) for term in terms) if terms else 1
        if score:
            scored.append((score, doc))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [doc for _, doc in scored[:limit]]
