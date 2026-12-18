from typing import Any, TypedDict


class DeskState(TypedDict, total=False):
    task_id: str
    objective: str
    specialist_outputs: dict[str, Any]
    tool_trace: list[dict[str, Any]]
    next_agent: str
    supervisor_reason: str
    instruction: str
    confidence: float
    step_count: int
    escalated: bool
    escalation_id: str
    escalation_reason: str
    human_decision: dict[str, Any]
    force_review: bool
    final_answer: str
    status: str
