import pytest

from app.orchestration.policies import scan_policy
from app.tools.runtime import safe_calculate


def test_calculator_evaluates_arithmetic():
    assert safe_calculate("14 - 8") == 6
    assert safe_calculate("(2 + 3) * 4") == 20


def test_calculator_rejects_code():
    with pytest.raises(ValueError):
        safe_calculate("__import__('os').system('echo hi')")


def test_policy_flags_external_send():
    result = scan_policy("Email the launch brief to every student")
    assert result["requires_human"] is True
    assert result["hits"][0]["rule"] == "external_send"


def test_policy_allows_internal_draft():
    result = scan_policy("Draft a launch brief for the campus pilot")
    assert result["requires_human"] is False
