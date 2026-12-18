from __future__ import annotations

import ast
import operator
from typing import Any, Callable

from app.knowledge.corpus import search_knowledge
from app.memory.store import get_memory_store
from app.orchestration.policies import scan_policy

_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def safe_calculate(expression: str) -> float:
    """Evaluate a numeric expression. Names, calls, and attributes are rejected."""

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return float(_UNARY[type(node.op)](_eval(node.operand)))
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            return float(_BINOPS[type(node.op)](_eval(node.left), _eval(node.right)))
        raise ValueError("Only numeric expressions are allowed")

    tree = ast.parse(expression, mode="eval")
    return _eval(tree)


class ToolRuntime:
    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self.calls: list[dict[str, Any]] = []

    def call(self, name: str, **kwargs: Any) -> Any:
        handler = self._handlers().get(name)
        if handler is None:
            raise ValueError(f"Unknown tool: {name}")
        result = handler(**kwargs)
        self.calls.append({"tool": name, "args": kwargs, "result": result})
        return result

    def _handlers(self) -> dict[str, Callable[..., Any]]:
        return {
            "search_memory": self.search_memory,
            "remember_fact": self.remember_fact,
            "search_knowledge": self.search_knowledge,
            "calculate": self.calculate,
            "policy_scan": self.policy_scan,
        }

    def search_memory(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        return get_memory_store().search(query, limit=limit)

    def remember_fact(self, content: str, kind: str = "fact") -> dict[str, Any]:
        return get_memory_store().remember(content, kind=kind, source_task_id=self.task_id)

    def search_knowledge(self, query: str, limit: int = 3) -> list[dict[str, str]]:
        return search_knowledge(query, limit=limit)

    def calculate(self, expression: str) -> dict[str, Any]:
        return {"expression": expression, "value": safe_calculate(expression)}

    def policy_scan(self, text: str) -> dict[str, Any]:
        return scan_policy(text)
