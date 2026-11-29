"""Local FastAPI entry point and SQLite research history."""

import json
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Literal

import requests
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from .client import PROJECT_ROOT, FuyaoClient, FuyaoError
from .deployment import DeploymentGuard, public_mode
from .ifind import enabled as ifind_enabled
from .ifind import status as ifind_status
from .materials import DEMO_URL, KNOWN_REPORTS, MAX_PDF
from .plans import DEMO, METRICS, make_plan, model_configured, question
from .research import _call_error, run_research


app = FastAPI(title="ThesisLens", docs_url=None, redoc_url=None)
app.add_middleware(DeploymentGuard, max_pdf_bytes=MAX_PDF)
app.mount("/static", StaticFiles(directory=PROJECT_ROOT / "web"), name="static")
DB = PROJECT_ROOT / "artifacts" / "research.sqlite3"


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB)
    db.execute("CREATE TABLE IF NOT EXISTS research (id TEXT PRIMARY KEY, title TEXT, at TEXT, state TEXT, data TEXT, saved INTEGER DEFAULT 0, owner TEXT)")
    if not any(column[1] == "owner" for column in db.execute("PRAGMA table_info(research)")):
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not any(column[1] == "owner" for column in db.execute("PRAGMA table_info(research)")):
                db.execute("ALTER TABLE research ADD COLUMN owner TEXT")
    return db


class Input(BaseModel):
    thesis: str = Field(min_length=4, max_length=600)


class Question(BaseModel):
    id: str | None = Field(default=None, pattern=r"^Q[1-9]\d{0,5}$")
    claim_id: Literal["A", "B", "C", "D"] | None = None
    metric: str
    direction: Literal["up", "down", "stable", "small", "review"]
    importance: Literal["关键", "重要", "辅助"]
    title: str = Field(min_length=2, max_length=250)
    relation: str = Field(default="", max_length=250)
    reverse: str = Field(default="", max_length=250)
    criterion: str = Field(default="", max_length=250)
    evidence_needed: str = Field(default="", max_length=250)
    threshold: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)


class Claim(BaseModel):
    id: Literal["A", "B", "C", "D"]
    title: str = Field(min_length=2, max_length=600)
    kind: Literal["fact", "cause"]
    criterion: str = Field(default="", max_length=250)


class Plan(BaseModel):
    thesis: str = Field(min_length=4, max_length=600)
    subject: str = Field(min_length=2, max_length=50)
    structured: str = Field(min_length=2, max_length=300)
    base: int = Field(ge=2005, le=2099)
    year: int = Field(ge=2006, le=2099)
    benchmark: str = Field(default="", max_length=80)
    notes: list[str] = Field(default_factory=list, max_length=8)
    claims: list[Claim] = Field(default_factory=list, max_length=4)
    questions: list[Question] = Field(min_length=1, max_length=8)
    model: str = Field(default="", max_length=200)
    model_mode: Literal["model", "hybrid", "rules"] | None = None


def trading_request(text):
    return re.search(r"该不该买|买不买|该买入|该卖出|[能是否想该]买入吗|[能是否想该]卖出吗|现在.{0,5}[买卖]吗|买入价|卖出价|涨跌预测|上涨概率|收益预测|仓位建议|保证收益|必涨|能涨到多少", text)


@app.get("/")
def home():
    return FileResponse(PROJECT_ROOT / "web" / "index.html")


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/api/status")
def status(request: Request):
    local = request.state.local_direct
    if public_mode():
        mcp = {"state": "disabled", "label": "公开环境已关闭"}
    elif local or not ifind_enabled():
        mcp = ifind_status()
    else:
        mcp = {"state": "local_only", "label": "仅本机直连"}
    return {"fuyao": FuyaoClient().credential_configured, "model": model_configured(),
            "ifind": mcp, "uploads_enabled": local,
            "demo": DEMO, "demo_url": DEMO_URL,
            "materials": [{**report, "thscode": code, "period": year} for (code, year), report in KNOWN_REPORTS.items()],
            "metrics": {key: {"label": item[0], "route": item[1]} for key, item in METRICS.items()}}


@app.post("/api/plan")
def draft(data: Input):
    thesis = data.thesis.strip()
    if len(thesis) < 4:
        raise HTTPException(422, "请写下想验证的投资判断。")
    if trading_request(thesis):
        raise HTTPException(422, "本工具仅做证据研究。请把交易请求改写为可验证的判断，例如：公司的经营现金流是否走强？")
    return make_plan(thesis)


@app.post("/api/research")
async def execute(request: Request, plan: str = Form(...), demo: bool = Form(False), pdf: UploadFile | None = File(None)):
    try:
        incoming = Plan.model_validate_json(plan)
    except ValidationError:
        raise HTTPException(422, "请补齐命题、研究标的、年度和至少一个子问题。") from None
    if not incoming.subject.strip() or trading_request(incoming.thesis + " " + incoming.structured + " " + " ".join(q.title for q in incoming.questions)):
        raise HTTPException(422, "请确认可验证的研究命题与标的。本工具仅提供研究支持。")
    if not 0 < incoming.year - incoming.base <= 9:
        raise HTTPException(422, "基准年须早于研究年，两者相差最多九年。")
    clean = incoming.model_dump()
    clean["benchmark"] = f"同一公司 {incoming.base} 财年"
    legacy = not incoming.claims
    if legacy:
        clean["claims"] = [{"id": "A", "title": incoming.thesis, "kind": "fact", "criterion": ""}]
    if any(not c["title"].strip() or trading_request(c["title"]) for c in clean["claims"]):
        raise HTTPException(422, "请填写可验证的核心判断。")
    claim_ids = {c["id"] for c in clean["claims"]}
    if len(claim_ids) != len(clean["claims"]):
        raise HTTPException(422, "核心判断 ID 不得重复。")
    clean["questions"] = []
    seen = set()
    for index, item in enumerate(incoming.questions, 1):
        if item.metric not in METRICS:
            raise HTTPException(422, "存在未知的证据指标。")
        qid, cid = item.id or (f"Q{index}" if legacy else None), item.claim_id or ("A" if legacy else None)
        if not qid or qid in seen or cid not in claim_ids or not item.title.strip():
            raise HTTPException(422, "请保留唯一的子问题 ID，并为每项指定核心判断。")
        seen.add(qid)
        direction = item.direction
        if (item.metric in ("attribution", "valuation", "other") and direction != "review"
                or item.metric == "nonrecurring" and direction not in ("small", "review")
                or item.metric != "nonrecurring" and direction == "small"
                or item.threshold is not None and direction == "review"):
            raise HTTPException(422, f"{qid} 的指标、验证方向或判断幅度不兼容，请在高级选项中修改。")
        clean["questions"].append({"id": qid, "claim_id": cid, **question(item.metric, direction, item.importance,
                                        title=item.title.strip(), relation=item.relation.strip(), reverse=item.reverse.strip(),
                                        criterion=item.criterion.strip(), evidence_needed=item.evidence_needed.strip(), threshold=item.threshold)})
    if claim_ids != {q["claim_id"] for q in clean["questions"]}:
        raise HTTPException(422, "每项核心判断至少需要一个子问题。")
    allow_ifind = request.state.local_direct and ifind_enabled()
    owner = request.state.research_owner
    attachment = None
    if pdf:
        if not request.state.local_direct:
            await pdf.close()
            raise HTTPException(403, "公开演示使用官方已登记的年报，PDF 上传仅限本机。")
        content = await pdf.read(MAX_PDF + 1)
        await pdf.close()
        if len(content) > MAX_PDF:
            raise HTTPException(413, "PDF 大小不能超过 20 MB。")
        if not content.startswith(b"%PDF-"):
            raise HTTPException(422, "上传内容不是有效的 PDF。")
        attachment = (Path((pdf.filename or "报告.pdf").replace("\\", "/")).name[:150], content)

    def stream():
        try:
            for event in run_research(clean, attachment, demo, allow_ifind=allow_ifind):
                if result := event.get("result"):
                    result["id"] = uuid.uuid4().hex
                    with closing(connect()) as db, db:
                        db.execute("INSERT INTO research (id,title,at,state,data,owner) VALUES (?,?,?,?,?,?)", (
                            result["id"], clean["thesis"], result["at"], result["summary"]["status"], json.dumps(result, ensure_ascii=False), owner,
                        ))
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except ValueError as exc:
            yield json.dumps({"error": str(exc)[:180]}, ensure_ascii=False) + "\n"
        except (FuyaoError, requests.RequestException) as exc:
            yield json.dumps({"error": "标的确认失败。" + _call_error(exc)}, ensure_ascii=False) + "\n"
        except Exception:
            yield json.dumps({"error": "研究执行异常，请检查本地服务后重新验证。"}, ensure_ascii=False) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get("/api/history")
def history(request: Request):
    with closing(connect()) as db:
        return [dict(zip(("id", "title", "at", "status"), row)) for row in db.execute(
            "SELECT id,title,at,state FROM research WHERE saved=1 AND COALESCE(owner,'local')=? AND (? OR COALESCE(json_extract(data,'$.ifind_private'),0)=0) ORDER BY at DESC LIMIT 50",
            (request.state.research_owner, request.state.local_direct))]


@app.get("/api/history/{run_id}")
def read(run_id: str, request: Request):
    with closing(connect()) as db:
        found = db.execute("SELECT data FROM research WHERE id=? AND saved=1 AND COALESCE(owner,'local')=? AND (? OR COALESCE(json_extract(data,'$.ifind_private'),0)=0)",
                           (run_id, request.state.research_owner, request.state.local_direct)).fetchone()
    if not found:
        raise HTTPException(404, "研究记录不存在。")
    return json.loads(found[0])


@app.post("/api/history/{run_id}")
def save(run_id: str, request: Request):
    with closing(connect()) as db, db:
        if not db.execute("UPDATE research SET saved=1 WHERE id=? AND COALESCE(owner,'local')=? AND (? OR COALESCE(json_extract(data,'$.ifind_private'),0)=0)",
                          (run_id, request.state.research_owner, request.state.local_direct)).rowcount:
            raise HTTPException(404, "研究结果不存在。")
    return {"saved": True}
