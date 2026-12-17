"""End-to-end and error-handling tests. Run: pytest -q"""
from decimal import Decimal
from pathlib import Path

import pytest

from taxpilot.agent import TaxPilotAgent
from taxpilot.extract import ExtractionError, read_invoices
from taxpilot.llm import LLMClient, LLMUnavailable

DATA = Path(__file__).resolve().parent.parent / "data"
GOAL = "Analyze this quarter's invoices, calculate sales and income tax, and flag possible tax errors."


def sample_files(include_corrupt=False):
    names = ["sample_sales_q4.xlsx", "sample_purchases_q4.csv"] + (["corrupt_file.xlsx"] if include_corrupt else [])
    return [(n, (DATA / n).read_bytes()) for n in names]


class FakeLLM(LLMClient):
    """Scripted LLM used to test the verification gates without a real API key."""
    def __init__(self, replies):
        super().__init__(api_key="fake")
        self.replies = list(replies)

    def chat(self, system, user):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class BrokenLLM(LLMClient):
    def __init__(self):
        super().__init__(api_key="fake")

    def chat(self, system, user):
        raise LLMUnavailable("simulated timeout")


def offline_agent():
    return TaxPilotAgent(llm=LLMClient(api_key=""))


def test_full_workflow_offline():
    r = offline_agent().run(sample_files(), GOAL)
    s = r.summary
    assert s["total_sales"] == Decimal("18000.000")
    assert s["output_sales_tax"] == Decimal("1672.000")
    assert s["input_sales_tax"] == Decimal("664.000")
    assert s["net_sales_tax_payable"] == Decimal("1008.000")
    assert s["estimated_income_tax"] == Decimal("2770.000")
    assert len(r.review_queue) == 4          # missing amount, credit note, duplicate, unknown category
    assert len(r.findings) == 7
    assert any(f["severity"] == "high" and f["invoice_id"] == "S-1005" for f in r.findings)
    assert r.status == "needs_review"


def test_corrupt_file_is_skipped_and_workflow_continues():
    r = offline_agent().run(sample_files(include_corrupt=True), GOAL)
    assert any(s.stage == "recover" and "corrupt_file" in s.action for s in r.steps)
    assert r.summary["net_sales_tax_payable"] == Decimal("1008.000")


def test_unsupported_format_raises():
    with pytest.raises(ExtractionError):
        read_invoices(b"%PDF-1.4", filename="invoice.pdf")


def test_no_valid_files_stops_safely():
    r = offline_agent().run([("bad.xlsx", b"junk")], GOAL)
    assert r.status == "failed"


def test_llm_failure_falls_back_to_rules():
    r = TaxPilotAgent(llm=BrokenLLM()).run(sample_files(), GOAL)
    assert "fallback" in r.llm_mode
    assert r.summary["net_sales_tax_payable"] == Decimal("1008.000")


def test_llm_category_verified_against_rule_store():
    # plan ok, classification maps the unknown category to a valid one, summary text uses only real numbers
    llm = FakeLLM(['["sales_tax", "income_tax", "audit"]',
                   '{"training workshops": "education"}',
                   "Net sales tax payable is 1008.000 JOD."])
    r = TaxPilotAgent(llm=llm).run(sample_files(), GOAL)
    assert len(r.review_queue) == 3          # unknown category resolved by verified AI suggestion
    assert any(s.stage == "verify" and "accepted" in s.result for s in r.steps)


def test_llm_invented_category_is_rejected():
    llm = FakeLLM(['["sales_tax", "audit"]', '{"training workshops": "luxury_goods"}', "ok"])
    r = TaxPilotAgent(llm=llm).run(sample_files(), GOAL)
    assert any("not verified" in str(i) for i in r.review_queue["issue"])


def test_llm_summary_with_invented_number_is_rejected():
    llm = FakeLLM(['["sales_tax", "income_tax", "audit"]', '{}', "Net tax payable is 99999 JOD."])
    r = TaxPilotAgent(llm=llm).run(sample_files(), GOAL)
    assert "99999" not in r.narrative
    assert any("rejected" in s.action for s in r.steps)


def test_goal_drives_plan():
    r = offline_agent().run(sample_files(), "Only calculate the sales tax")
    assert r.tasks == ["sales_tax"]
    assert "estimated_income_tax" not in r.summary
    assert r.findings == []
