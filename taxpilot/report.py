"""Report generation (Excel workbook + Markdown) and a SQLite audit trail of every run."""
from __future__ import annotations

import io
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "taxpilot_runs.db"


def to_markdown(result) -> str:
    lines = [f"# TaxPilot AI – Analysis Report",
             f"Generated: {datetime.now():%Y-%m-%d %H:%M}  |  Status: **{result.status}**  |  AI mode: {result.llm_mode}",
             "", f"**Goal:** {result.goal}", "", "## Summary", result.narrative, "", "## Figures"]
    for k, v in result.summary.items():
        lines.append(f"- {k.replace('_', ' ').title()}: {v}")
    lines += ["", f"## Audit findings ({len(result.findings)})"]
    for f in result.findings:
        lines.append(f"- [{f['severity'].upper()}] {f['invoice_id']}: {f['finding']}")
    lines += ["", f"## Records for accountant review ({len(result.review_queue)})"]
    for _, r in result.review_queue.iterrows():
        lines.append(f"- {r.get('invoice_id')}: {r.get('issue')}")
    lines += ["", "> Draft for professional review. No tax filing or payment was made."]
    return "\n".join(lines)


def to_excel(result) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        pd.DataFrame([{"item": k, "value": str(v)} for k, v in result.summary.items()]).to_excel(xl, "Summary", index=False)
        if not result.records.empty:
            cols = [c for c in ["invoice_id", "date", "type", "party", "category", "amount", "rate", "calc_tax"] if c in result.records]
            result.records[cols].astype(str).to_excel(xl, "Records", index=False)
        pd.DataFrame(result.findings or [{"finding": "none"}]).to_excel(xl, "Audit findings", index=False)
        (result.review_queue.astype(str) if not result.review_queue.empty
         else pd.DataFrame([{"issue": "none"}])).to_excel(xl, "Review queue", index=False)
        pd.DataFrame([s.__dict__ for s in result.steps]).to_excel(xl, "Agent trace", index=False)
    return buf.getvalue()


def save_run(result, db_path: Path = DB_PATH) -> int:
    con = sqlite3.connect(db_path)
    con.execute("""CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, created TEXT, goal TEXT,
                   status TEXT, llm_mode TEXT, summary TEXT, findings INTEGER, review INTEGER, trace TEXT)""")
    cur = con.execute("INSERT INTO runs (created, goal, status, llm_mode, summary, findings, review, trace) "
                      "VALUES (?,?,?,?,?,?,?,?)",
                      (datetime.now().isoformat(timespec="seconds"), result.goal, result.status, result.llm_mode,
                       json.dumps({k: str(v) for k, v in result.summary.items()}),
                       len(result.findings), len(result.review_queue),
                       json.dumps([s.__dict__ for s in result.steps])))
    con.commit()
    run_id = cur.lastrowid
    con.close()
    return run_id
