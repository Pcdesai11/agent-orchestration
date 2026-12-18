"""Deterministic provider used when no model key is configured.

It follows the same JSON contracts as the live models so the graph, tools,
memory, and escalation path can be exercised offline.
"""

from __future__ import annotations

import json
from typing import Any

from app.orchestration.policies import scan_policy


def complete_json(role: str, system: str, user: str) -> dict[str, Any]:
    payload = _extract_payload(user)
    if role == "supervisor":
        return _supervisor(payload)
    if role == "researcher":
        return _researcher(payload)
    if role == "analyst":
        return _analyst(payload)
    if role == "writer":
        return _writer(payload)
    if role == "reviewer":
        return _reviewer(payload)
    if role == "synthesizer":
        return _synthesizer(payload)
    raise ValueError(f"Unknown offline role: {role}")


def _extract_payload(user: str) -> dict[str, Any]:
    marker = "STATE_JSON:"
    if marker in user:
        raw = user.split(marker, 1)[1].strip()
        return json.loads(raw)
    return {"objective": user}


def _supervisor(state: dict[str, Any]) -> dict[str, Any]:
    objective = state.get("objective", "")
    decision = state.get("human_decision") or {}
    outputs = state.get("specialist_outputs") or {}
    policy = scan_policy(objective)
    approved = decision.get("action") == "approve"
    rejected = decision.get("action") == "reject"

    if rejected:
        return {
            "next": "finish",
            "reason": "A person rejected the proposed action.",
            "instruction": "Close the task without taking the proposed action.",
            "confidence": 0.9,
        }
    if (policy["requires_human"] or state.get("force_review")) and not approved and not state.get("escalated"):
        rules = ", ".join(hit["rule"] for hit in policy["hits"]) or "requested review"
        return {
            "next": "escalate",
            "reason": f"Policy requires a person before this proceeds ({rules}).",
            "instruction": "Pause and ask a person to approve, reject, or revise.",
            "confidence": 0.86,
        }
    if "researcher" not in outputs:
        return {
            "next": "researcher",
            "reason": "The desk needs source notes before it can recommend anything.",
            "instruction": "Collect memory and operating notes that bear on the request.",
            "confidence": 0.84,
        }
    if "analyst" not in outputs:
        return {
            "next": "analyst",
            "reason": "The notes need a structured reading against the pilot targets.",
            "instruction": "Compare the request with known metrics and constraints.",
            "confidence": 0.82,
        }
    review = outputs.get("reviewer") or {}
    if "writer" not in outputs or review.get("verdict") == "revise":
        return {
            "next": "writer",
            "reason": "A draft is required, or the reviewer asked for a revision.",
            "instruction": "Write the deliverable from the research and analysis.",
            "confidence": 0.8,
        }
    if "reviewer" not in outputs or review.get("verdict") == "revise":
        return {
            "next": "reviewer",
            "reason": "The draft has not been checked against policy and voice.",
            "instruction": "Approve, request a revision, or escalate.",
            "confidence": 0.83,
        }
    if review.get("verdict") == "escalate" and not approved:
        return {
            "next": "escalate",
            "reason": review.get("notes") or "The reviewer asked for a person.",
            "instruction": "Pause for a human decision.",
            "confidence": 0.7,
        }
    return {
        "next": "finish",
        "reason": "Research, analysis, draft, and review are complete.",
        "instruction": "Write the final answer.",
        "confidence": float(review.get("confidence") or 0.8),
    }


def _researcher(state: dict[str, Any]) -> dict[str, Any]:
    memory = state.get("tool_results", {}).get("search_memory") or []
    knowledge = state.get("tool_results", {}).get("search_knowledge") or []
    notes = []
    for hit in memory[:3]:
        snippet = str(hit.get("content") or "").replace("\n", " ")
        notes.append(f"Memory: {snippet[:220]}")
    for doc in knowledge:
        notes.append(f"{doc.get('title')}: {doc.get('body')}")
    if not notes:
        notes.append("No stored memory or operating note matched this request.")
    recalled = bool(memory)
    return {
        "summary": "Collected prior memory and operating notes." if recalled else "Collected operating notes.",
        "details": "\n".join(notes),
        "confidence": 0.86 if knowledge or memory else 0.55,
        "needs_escalation": False,
        "escalation_reason": "",
        "memory_writes": [],
        "recalled_memory": recalled,
    }


def _analyst(state: dict[str, Any]) -> dict[str, Any]:
    research = (state.get("specialist_outputs") or {}).get("researcher", {})
    calc = state.get("tool_results", {}).get("calculate")
    details = research.get("details", "")
    gap = ""
    if calc:
        gap = (
            f" Advisor escalations would need to fall by {calc.get('value')} per week "
            "to move from the baseline of 14 to the target ceiling of 8."
        )
    return {
        "summary": "The request fits the campus pilot if it stays inside the escalation policy.",
        "details": (details[:1800] + gap).strip(),
        "confidence": 0.81,
        "needs_escalation": False,
        "escalation_reason": "",
        "memory_writes": [],
    }


def _writer(state: dict[str, Any]) -> dict[str, Any]:
    objective = state.get("objective", "")
    analysis = (state.get("specialist_outputs") or {}).get("analyst", {})
    research = (state.get("specialist_outputs") or {}).get("researcher", {})
    revision = ((state.get("specialist_outputs") or {}).get("reviewer") or {}).get("verdict") == "revise"
    opening = "Revised draft." if revision else "Draft."
    notes = (research.get("details") or "").strip()
    body = (
        f"{opening} Request: {objective}\n\n"
        f"What the notes support: {analysis.get('summary') or research.get('summary')}\n\n"
        f"{notes[:700]}\n\n"
        "Next step: anything that leaves the desk waits for a person."
    )
    return {
        "summary": "Drafted the deliverable from research and analysis.",
        "details": body,
        "confidence": 0.8,
        "needs_escalation": False,
        "escalation_reason": "",
        "memory_writes": [],
    }


def _reviewer(state: dict[str, Any]) -> dict[str, Any]:
    draft = ((state.get("specialist_outputs") or {}).get("writer") or {}).get("details", "")
    policy = scan_policy(state.get("objective", ""))
    draft_policy = scan_policy(draft)
    decision = state.get("human_decision") or {}
    if (policy["requires_human"] or draft_policy["requires_human"]) and decision.get("action") != "approve":
        return {
            "summary": "The draft touches an action that needs a person.",
            "details": draft,
            "verdict": "escalate",
            "notes": "Policy scan found an action that cannot proceed without approval.",
            "confidence": 0.78,
            "needs_escalation": True,
            "escalation_reason": "Reviewer held an external or irreversible action.",
            "memory_writes": [],
        }
    if len(draft) < 80:
        return {
            "summary": "The draft is too thin to send back.",
            "details": draft,
            "verdict": "revise",
            "notes": "Add the audience, the supporting notes, and the next step.",
            "confidence": 0.6,
            "needs_escalation": False,
            "escalation_reason": "",
            "memory_writes": [],
        }
    return {
        "summary": "The draft matches the notes and stays inside policy.",
        "details": draft,
        "verdict": "approve",
        "notes": "Approved for the final answer.",
        "confidence": 0.88,
        "needs_escalation": False,
        "escalation_reason": "",
        "memory_writes": [],
    }


def _synthesizer(state: dict[str, Any]) -> dict[str, Any]:
    decision = state.get("human_decision") or {}
    if decision.get("action") == "reject":
        note = decision.get("note") or "No note provided."
        return {
            "answer": f"Stopped. A person rejected the proposed action. Note: {note}",
            "confidence": 0.9,
            "memory": "A requested action was rejected by a human reviewer.",
        }
    writer = (state.get("specialist_outputs") or {}).get("writer") or {}
    research = (state.get("specialist_outputs") or {}).get("researcher") or {}
    recalled = " Prior memory was used." if research.get("recalled_memory") else ""
    approval = ""
    if decision.get("action") == "approve":
        approval = (
            " A person approved the held action. The system recorded that approval and did not "
            "send, publish, delete, or spend anything on its own."
        )
    if decision.get("action") == "revise":
        approval = f" A person asked for this revision: {decision.get('note') or 'revise the draft'}."
    answer = (writer.get("details") or "No draft was produced.") + recalled + approval
    return {
        "answer": answer.strip(),
        "confidence": 0.84,
        "memory": f"Completed request: {state.get('objective', '')[:240]}",
    }
