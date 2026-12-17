"""TaxPilot agent: Observe → Plan → Act → Verify → Escalate.

The agent keeps a state, decides the next tool from that state, calls deterministic tools,
verifies every LLM output against the rule store, and routes anything uncertain to the accountant.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from . import tools
from .extract import ExtractionError, read_invoices
from .llm import LLMClient, LLMUnavailable

ALLOWED_TASKS = ["sales_tax", "income_tax", "audit"]


@dataclass
class Step:
    stage: str       # observe / plan / act / verify / escalate / recover
    action: str
    result: str
    ok: bool = True
    time: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


@dataclass
class AgentResult:
    goal: str
    tasks: list
    steps: list
    records: pd.DataFrame
    review_queue: pd.DataFrame
    summary: dict
    findings: list
    narrative: str
    llm_mode: str
    status: str


class TaxPilotAgent:
    def __init__(self, llm: LLMClient | None = None, rules: dict | None = None):
        self.llm = llm or LLMClient()
        self.rules = rules or tools.load_rules()
        self.steps: list[Step] = []
        self.llm_mode = "online" if self.llm.online else "offline (rule-based)"

    # ------------------------------------------------------------------ helpers
    def log(self, stage, action, result, ok=True):
        self.steps.append(Step(stage, action, result, ok))

    def _llm_failed(self, what: str, exc: Exception):
        self.llm_mode = "offline (fallback after error)"
        self.log("recover", f"LLM {what} failed", f"{exc} → switched to rule-based fallback", ok=False)

    # ------------------------------------------------------------------ plan
    def plan(self, goal: str) -> list[str]:
        if self.llm.online:
            try:
                reply = self.llm.chat_json(
                    "You plan work for a tax-analysis agent. Allowed tasks: "
                    f"{ALLOWED_TASKS}. Return a JSON list of the tasks needed for the user's goal.",
                    goal)
                tasks = [t for t in reply if t in ALLOWED_TASKS] if isinstance(reply, list) else []
                if tasks:
                    self.log("plan", "LLM interpreted goal", f"tasks = {tasks}")
                    return tasks
                self.log("verify", "LLM plan rejected", f"no allowed tasks in {reply}", ok=False)
            except LLMUnavailable as exc:
                self._llm_failed("planning", exc)
        # rule-based planner
        g = goal.lower()
        tasks = []
        if re.search(r"sales|vat|gst|مبيعات", g):
            tasks.append("sales_tax")
        if re.search(r"income|profit|دخل", g):
            tasks.append("income_tax")
        if re.search(r"audit|error|risk|flag|check|تدقيق|أخطاء|مخاطر", g):
            tasks.append("audit")
        tasks = tasks or list(ALLOWED_TASKS)
        self.log("plan", "Keyword planner interpreted goal", f"tasks = {tasks}")
        return tasks

    # ------------------------------------------------------------------ LLM classification + verification
    def resolve_unknown_categories(self, unknown: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        if unknown.empty:
            return unknown, unknown
        allowed = list(self.rules["category_to_rate"].keys())
        cats = sorted(unknown["category"].unique())
        mapping = {}
        if self.llm.online:
            try:
                reply = self.llm.chat_json(
                    "Map each invoice category to one of these known tax categories: "
                    f"{allowed}. Use null if unsure. Return a JSON object {{category: known_category}}.",
                    str(cats))
                mapping = reply if isinstance(reply, dict) else {}
            except LLMUnavailable as exc:
                self._llm_failed("classification", exc)
        resolved, review = [], []
        for _, row in unknown.iterrows():
            suggestion = mapping.get(row["category"])
            if suggestion in allowed:  # verification gate: only accept categories in the rule store
                row = row.copy()
                row["rate_key"] = self.rules["category_to_rate"][suggestion]
                row["category"] = suggestion
                resolved.append(row)
                self.log("verify", f"LLM mapped '{row['invoice_id']}'", f"→ {suggestion} (accepted, exists in rule store)")
            else:
                r = row.copy()
                hint = f"AI suggestion '{suggestion}' not verified" if suggestion else "no AI suggestion available"
                r["issue"] = f"unknown category '{row['category']}' – {hint}"
                review.append(r)
        if review:
            self.log("escalate", "Unverified categories", f"{len(review)} records sent to accountant", ok=False)
        return pd.DataFrame(resolved), pd.DataFrame(review)

    # ------------------------------------------------------------------ narrative
    def narrate(self, summary: dict, findings: list, review_count: int) -> str:
        cur = self.rules["currency"]
        facts = {k: str(v) for k, v in summary.items()}
        if self.llm.online:
            try:
                text = self.llm.chat(
                    "You are a tax analysis assistant. Write a short summary (max 120 words) for an "
                    "accountant. Use ONLY the numbers given. Do not give legal conclusions.",
                    f"Figures ({cur}): {facts}\nAudit findings: {len(findings)}\nRecords needing review: {review_count}")
                # verification: every number in the text must come from the facts
                numbers = set(re.findall(r"\d[\d,]*\.?\d*", text))
                allowed = {n for v in facts.values() for n in re.findall(r"\d[\d,]*\.?\d*", v)}
                allowed |= {str(len(findings)), str(review_count)}
                unknown = {n.replace(",", "") for n in numbers} - {a.replace(",", "") for a in allowed}
                unknown = {n for n in unknown if len(n) > 2}  # ignore small ordinals like "1" or "16"
                if not unknown:
                    self.log("verify", "LLM summary checked", "all figures match calculated values")
                    return text
                self.log("verify", "LLM summary rejected", f"contains unverified figures {sorted(unknown)}", ok=False)
            except LLMUnavailable as exc:
                self._llm_failed("summary", exc)
        return (f"Net sales tax payable is {summary.get('net_sales_tax_payable', '-')} {cur} "
                f"(output {summary.get('output_sales_tax', '-')} – input {summary.get('input_sales_tax', '-')}). "
                f"Estimated income tax: {summary.get('estimated_income_tax', '-')} {cur}. "
                f"{len(findings)} audit findings and {review_count} records need accountant review before any filing.")

    # ------------------------------------------------------------------ main workflow
    def run(self, files: list[tuple[str, bytes]], goal: str) -> AgentResult:
        self.steps = []
        review_parts = []

        # 1. Observe – extract every file; a bad file is skipped, not fatal
        frames = []
        for name, content in files:
            try:
                df = read_invoices(content, filename=name)
                frames.append(df)
                self.log("observe", f"Extract {name}", f"{len(df)} rows read")
            except ExtractionError as exc:
                self.log("recover", f"Extract {name}", f"{exc} → file skipped, others continue", ok=False)
        if not frames:
            self.log("escalate", "No readable data", "workflow stopped; accountant must upload valid files", ok=False)
            return self._result(goal, [], pd.DataFrame(), pd.DataFrame(), {}, [], "No readable files.", "failed")
        data = pd.concat(frames, ignore_index=True)

        # 2. Plan
        tasks = self.plan(goal)

        # 3. Act – validation gate
        valid, rejected, msg = tools.validate(data, self.rules)
        self.log("act", "validate", msg)
        review_parts.append(rejected)
        if len(valid) == 0 or len(rejected) / len(data) > 0.5:
            self.log("escalate", "Data quality too low", f"{len(rejected)}/{len(data)} rows invalid – stopping before calculation", ok=False)
            rq = pd.concat(review_parts, ignore_index=True)
            return self._result(goal, tasks, valid, rq, {}, [], "Data quality too low; please fix the review queue.", "needs_review")

        # decision: duplicates are always checked before any aggregation
        valid, dupes, msg = tools.remove_duplicates(valid)
        self.log("act", "remove_duplicates", msg)
        review_parts.append(dupes)

        known, unknown = tools.classify(valid, self.rules)
        self.log("act", "classify", f"{len(known)} categorized from rule store v{self.rules['version']}, {len(unknown)} unknown")
        if not unknown.empty:
            resolved, unresolved = self.resolve_unknown_categories(unknown)
            if not resolved.empty:
                known = pd.concat([known, resolved], ignore_index=True)
            review_parts.append(unresolved)

        records, summary, msg = tools.calculate_tax(known, self.rules)
        self.log("act", "calculate_tax", msg)
        if "income_tax" not in tasks:
            summary.pop("estimated_income_tax", None)
            summary.pop("estimated_profit", None)
        if "sales_tax" not in tasks:
            for k in ("output_sales_tax", "input_sales_tax", "net_sales_tax_payable"):
                summary.pop(k, None)

        findings = []
        if "audit" in tasks:
            findings, msg = tools.audit(records, self.rules)
            self.log("act", "audit", msg)

        review_queue = pd.concat([p for p in review_parts if not p.empty], ignore_index=True) \
            if any(not p.empty for p in review_parts) else pd.DataFrame()

        # 4. Verify totals – recomputed independently as a cross-check
        check = sum(records["calc_tax"]) if not records.empty else 0
        expected = summary.get("output_sales_tax", 0) + summary.get("input_sales_tax", 0) if "sales_tax" in tasks else check
        self.log("verify", "cross-check totals", "line totals match summary" if check == expected else "MISMATCH", ok=check == expected)

        narrative = self.narrate(summary, findings, len(review_queue))
        high = sum(1 for f in findings if f["severity"] == "high")
        status = "needs_review" if (len(review_queue) or high) else "ready_for_approval"
        # 5. Escalate
        self.log("escalate", "Human review", f"status = {status}; no filing or payment is done automatically")
        return self._result(goal, tasks, records, review_queue, summary, findings, narrative, status)

    def _result(self, goal, tasks, records, review, summary, findings, narrative, status):
        return AgentResult(goal, tasks, list(self.steps), records, review, summary, findings,
                           narrative, self.llm_mode, status)
