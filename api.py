"""FastAPI backend. Run: uvicorn api:app --reload   → docs at http://127.0.0.1:8000/docs"""
import json

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from taxpilot.agent import TaxPilotAgent
from taxpilot.report import save_run, to_markdown

app = FastAPI(title="TaxPilot AI API", version="0.4.0")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/analyze")
async def analyze(goal: str = Form(...), files: list[UploadFile] = File(...)):
    payload = [(f.filename, await f.read()) for f in files]
    if not payload:
        raise HTTPException(400, "No files uploaded")
    result = TaxPilotAgent().run(payload, goal)
    run_id = save_run(result)
    body = {
        "run_id": run_id,
        "status": result.status,
        "llm_mode": result.llm_mode,
        "tasks": result.tasks,
        "summary": {k: str(v) for k, v in result.summary.items()},
        "findings": result.findings,
        "review_queue": result.review_queue.astype(str).to_dict("records"),
        "narrative": result.narrative,
        "trace": [s.__dict__ for s in result.steps],
        "report_markdown": to_markdown(result),
    }
    # make every value JSON-safe (Decimal, NaN, numpy types)
    return json.loads(json.dumps(body, default=str).replace("NaN", "null"))
