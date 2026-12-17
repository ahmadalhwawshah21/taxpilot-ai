"""Streamlit user interface. Run: streamlit run app.py"""
import pandas as pd
import streamlit as st

from taxpilot.agent import TaxPilotAgent
from taxpilot.llm import LLMClient
from taxpilot.report import save_run, to_excel, to_markdown

st.set_page_config(page_title="TaxPilot AI", page_icon="🧾", layout="wide")
st.title("🧾 TaxPilot AI")
st.caption("AI-powered tax analysis & auditing agent – MVP (Phase 4). Results are drafts for accountant review.")

with st.sidebar:
    st.header("AI model")
    key = st.text_input("LLM API key (optional)", type="password",
                        help="Leave empty to run in offline rule-based mode.")
    base = st.text_input("Base URL", value="https://generativelanguage.googleapis.com/v1beta/openai")
    model = st.text_input("Model", value="gemini-2.5-flash")
    st.divider()
    use_samples = st.checkbox("Use sample data (data/ folder)", value=True)

goal = st.text_input("Goal", "Analyze this quarter's invoices, calculate sales and income tax, and flag possible tax errors.")
uploads = st.file_uploader("Upload invoices (.xlsx, .csv, .json)", accept_multiple_files=True)

if st.button("▶ Run agent", type="primary"):
    files = [(u.name, u.getvalue()) for u in uploads or []]
    if use_samples and not files:
        for name in ["sample_sales_q4.xlsx", "sample_purchases_q4.csv"]:
            files.append((name, open(f"data/{name}", "rb").read()))
    if not files:
        st.error("Upload at least one file or tick 'Use sample data'.")
        st.stop()

    agent = TaxPilotAgent(llm=LLMClient(api_key=key or None, base_url=base, model=model))
    with st.spinner("Agent is working…"):
        result = agent.run(files, goal)
    run_id = save_run(result)

    colour = {"ready_for_approval": "green", "needs_review": "orange", "failed": "red"}[result.status]
    st.markdown(f"### Status: :{colour}[{result.status.replace('_', ' ')}]  ·  AI mode: `{result.llm_mode}`  ·  run #{run_id}")
    st.info(result.narrative)

    if result.summary:
        items = list(result.summary.items())
        for i in range(0, len(items), 4):
            cols = st.columns(4)
            for c, (k, v) in zip(cols, items[i:i + 4]):
                c.metric(k.replace("_", " ").title() + " (JOD)", f"{v:,.2f}")

    t1, t2, t3, t4 = st.tabs(["🧠 Agent trace", "⚠️ Audit findings", "📝 Review queue", "📄 Records"])
    with t1:
        icons = {"observe": "👁️", "plan": "🗺️", "act": "🛠️", "verify": "✅", "escalate": "🙋", "recover": "🔁"}
        for s in result.steps:
            line = f"{icons.get(s.stage, '•')} **{s.stage.upper()}** – {s.action}: {s.result}"
            st.markdown(line if s.ok else f":orange[{line}]")
    with t2:
        if result.findings:
            st.dataframe(pd.DataFrame(result.findings), width="stretch")
        else:
            st.write("No findings.")
    with t3:
        if not result.review_queue.empty:
            cols = [c for c in ["invoice_id", "type", "party", "category", "amount", "issue"] if c in result.review_queue]
            st.dataframe(result.review_queue[cols].astype(str), width="stretch")
        else:
            st.write("Nothing to review.")
    with t4:
        if not result.records.empty:
            cols = [c for c in ["invoice_id", "date", "type", "party", "category", "amount", "rate", "calc_tax"] if c in result.records]
            st.dataframe(result.records[cols].astype(str), width="stretch")
        else:
            st.write("No records.")

    c1, c2 = st.columns(2)
    c1.download_button("⬇ Excel report", to_excel(result), "taxpilot_report.xlsx")
    c2.download_button("⬇ Markdown report", to_markdown(result), "taxpilot_report.md")
