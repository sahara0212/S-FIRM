import json
import os
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv
load_dotenv(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".env")), override=False)
import anthropic
from app.services.law_api import fetcher
from app.core.analyzer import analyzer
from app.db.database import init_db, engine
from sqlalchemy import text
from app.db.seed import seed_initial_data
from app.api import clients as clients_router
from app.api import documents as documents_router
from app.api import analysis as analysis_router
from app.api import inspection as inspection_router
from app.api import improvement as improvement_router
from app.api import reports as reports_router
from app.api import templates as templates_router
from app.api import auth as auth_router
from app.api import grc_import as grc_import_router
from app.api import exports as exports_router
from app.services.scheduler import create_scheduler



# Resolve paths relative to this file (works regardless of cwd)
_BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_FRONTEND_INDEX = os.path.join(_BASE_DIR, "frontend", "index.html")
_DOCS_DIR = os.path.join(_BASE_DIR, "docs")

_scheduler = create_scheduler()

@asynccontextmanager
async def lifespan(app: FastAPI):
    enabled = os.getenv("SFIRM_SCHEDULER_ENABLED", "1").lower() not in {"0", "false", "off"}
    if enabled:
        _scheduler.start()
    try:
        yield
    finally:
        if enabled:
            _scheduler.shutdown()

app = FastAPI(title="S-FIRM Compliance API", version="2.0", lifespan=lifespan)

# DB 테이블 생성 + 초기 데이터 시드 (앱 시작 시 1회)
init_db()
seed_initial_data()

# 라우터 등록
app.include_router(auth_router.router)
app.include_router(clients_router.router)
app.include_router(documents_router.router)
app.include_router(analysis_router.router)
app.include_router(inspection_router.router)
app.include_router(improvement_router.router)
app.include_router(reports_router.router)
app.include_router(templates_router.router)
app.include_router(grc_import_router.router)
app.include_router(exports_router.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 정적 파일 (매뉴얼 PDF 등)
if os.path.isdir(_DOCS_DIR):
    app.mount("/docs", StaticFiles(directory=_DOCS_DIR), name="docs")


@app.get("/api/v1/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "error", "database": "unavailable"}, status_code=503)
    return {"status": "ok", "database": "connected",
            "scheduler_running": _scheduler.running,
            "integrations": {"ai_configured": bool(os.getenv("ANTHROPIC_API_KEY")),
                             "law_account_configured": bool(os.getenv("OPEN_API_KEY"))},
            "persistent_volume_configured": bool(os.getenv("RAILWAY_VOLUME_MOUNT_PATH"))}


@app.get("/")
def read_index():
    return FileResponse(_FRONTEND_INDEX, headers={"Cache-Control": "no-store, max-age=0"})


# ── 법령 데이터 디스크 캐시 ────────────────────────────────────────────────
# 법제처 OPEN API는 호출 서버의 IP 사전 등록이 필요하다. 등록된 망에서 한 번
# 수집해 두면, 미등록 망(테더링 등)에서도 마지막 수집분을 그대로 보여준다.
_LAW_CACHE_DIR = os.getenv("SFIRM_DATA_DIR", os.path.join(
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")), "data"
))

def _law_cache_path(key: str) -> str:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in key)
    return os.path.join(_LAW_CACHE_DIR, f"law_cache_{safe}.json")

def _save_law_cache(key: str, payload: dict) -> None:
    try:
        os.makedirs(_LAW_CACHE_DIR, exist_ok=True)
        with open(_law_cache_path(key), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception as e:
        print(f"[LawCache] 저장 실패: {e}")

# 저장소에 포함되는 시드 캐시 — 등록된 망에서 수집해 커밋해 둔다.
# Railway처럼 IP가 등록되지 않은 환경에서도 실제 법령 데이터를 표시하기 위함.
_LAW_SEED_CACHE_DIR = os.path.join(os.path.dirname(__file__), "law_cache_seed")

def _load_law_cache(key: str) -> Optional[dict]:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in key)
    for path in (_law_cache_path(key),
                 os.path.join(_LAW_SEED_CACHE_DIR, f"law_cache_{safe}.json")):
        try:
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            print(f"[LawCache] 읽기 실패 {path}: {e}")
    return None


@app.get("/api/v1/law-monitoring")
def get_law_monitoring(
    days: int = Query(default=7, ge=1, le=365),
    from_date: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
    to_date:   Optional[str] = Query(default=None, description="YYYY-MM-DD"),
):
    """
    법제처 OpenAPI 실데이터 기반 핵심/유관 법령 모니터링.
    - days: 최근 N일 (기본 7)
    - from_date / to_date: 직접 기간 지정 (YYYY-MM-DD), 입력 시 days 무시
    """
    cache_key = f"{from_date or ''}_{to_date or ''}_{days}"
    fetcher.reset_circuit()
    try:
        core    = fetcher.fetch_monitoring_data(days=days, from_date=from_date, to_date=to_date)
        related = fetcher.fetch_related_data(days=days, from_date=from_date, to_date=to_date)
        has_live_source = any(item.get("source") == "live" for item in core.values())

        if has_live_source:
            payload = {
                "status": "live", "law_api_status": "live" if all(item.get("source") == "live" for item in core.values()) else "partial", "law_api_message": "",
                "core": core, "related": related,
                "fetched_at": core[next(iter(core))]["last_fetched"] if core else "",
            }
            _save_law_cache(cache_key, payload)
            return JSONResponse(payload)

        # 실시간 호출 실패 — 마지막으로 수집한 데이터가 있으면 그대로 사용한다.
        cached = _load_law_cache(cache_key)
        if cached:
            cached["law_api_status"]  = "cached"
            cached["period_data_verified"] = False
            cached["cache_warning"] = "마지막 수집분입니다. 현재 조회 기간의 변경 건수는 검증되지 않았습니다."
            cached["law_api_message"] = fetcher.last_error or ""
            return JSONResponse(cached)

        return JSONResponse({
            "status":  "live",
            "law_api_status": "error",
            "law_api_message": fetcher.last_error or "법령정보센터 데이터를 가져오지 못했습니다.",
            "core":    core,
            "related": related,
            "fetched_at": core[next(iter(core))]["last_fetched"] if core else "",
        })
    except Exception as e:
        return JSONResponse(
            {"status": "error", "message": str(e)},
            status_code=500,
        )


# ── 법령 버전 diff ────────────────────────────────────────────────────────
@app.get("/api/v1/law-diff/{law_id}")
def get_law_diff(law_id: str):
    """현행 ↔ 직전 버전 조문 비교"""
    try:
        data = fetcher.get_version_diff_data(law_id)
        if "error" in data:
            return JSONResponse(data, status_code=404)
        return JSONResponse(data)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# ── Claude AI 분석 (SSE 스트리밍) ────────────────────────────────────────
@app.post("/api/v1/law-analyze")
async def analyze_law(body: dict):
    """
    법령 변경 내용을 Claude로 분석. SSE 스트리밍으로 응답.
    body: { law_name, revision_type, curr_date, prev_date, diffs: [...] }
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return JSONResponse({"error": "ANTHROPIC_API_KEY가 설정되지 않았습니다."}, status_code=503)

    law_name     = body.get("law_name", "")
    revision_type = body.get("revision_type", "")
    curr_date    = body.get("curr_date", "")
    prev_date    = body.get("prev_date", "")
    diffs        = body.get("diffs", [])

    diff_text = "\n\n".join(
        f"[{d['article']} — {d.get('change_type','개정')}]\n"
        f"■ 이전:\n{d['before'][:600]}\n\n"
        f"■ 변경 후:\n{d['after'][:600]}"
        for d in diffs[:10]
    ) or "(변경 내용 없음)"

    prompt = f"""당신은 금융 컴플라이언스 전문가입니다.
아래는 '{law_name}'의 {revision_type} 내용입니다 ({prev_date} → {curr_date} 시행).

{diff_text}

다음 항목을 **한국어**로 분석해주세요:

## 1. 핵심 변경 요약
주요 개정 내용을 3~5개 불릿으로 간결하게 정리하세요.

## 2. 금융회사 영향도
이 개정이 금융회사(특히 준법감시 부서)에 미치는 영향을 서술하세요.

## 3. 즉시 조치 사항
담당 임원/부서가 지금 당장 해야 할 행동을 우선순위 순으로 나열하세요.

## 4. 위험 등급
HIGH / MEDIUM / LOW 중 하나를 선택하고 이유를 한 줄로 설명하세요."""

    client = anthropic.Anthropic(api_key=api_key)

    def stream():
        with client.messages.stream(
            model="claude-sonnet-4-6",
            max_tokens=1200,
            messages=[{"role": "user", "content": prompt}],
        ) as s:
            for text in s.text_stream:
                yield f"data: {text}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


# ── AI 규정 분류 분석 ──────────────────────────────────────────────────
@app.post("/api/v1/classify-regulation")
async def classify_regulation(body: dict):
    """
    업무규칙을 컴플라이언스 전문가 AI로 분류 분석.
    반환: { classification, reason, confidence, risk_level, affected_duties, action_required }
    """
    import json, re

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return JSONResponse({"error": "ANTHROPIC_API_KEY가 설정되지 않았습니다."}, status_code=503)

    system = """당신은 금융회사 내부통제 컴플라이언스 전문가입니다.
업무규칙 정보를 분석하여 규정 반영 유형을 분류하고 JSON만 반환하세요. 설명 없이 JSON만 출력하세요."""

    prompt = f"""다음 업무규칙을 분석하여 컴플라이언스 분류를 수행하세요.

규칙코드: {body.get('rule_code','')}
규칙명: {body.get('rule_name','')}
설명: {body.get('rule_description','')}
법령: {body.get('law_name','')} {body.get('article','')}
금지행위: {body.get('prohibition_name','')}
금지행위 설명: {body.get('prohibition_description','')}
우선순위: {body.get('priority','')}
발동조건: {body.get('trigger_condition','')}
1차 책임: {body.get('first_duty','')}

분류 기준:
- 사규필수반영: 법적 강제사항, HIGH 우선순위, "하여서는 아니 된다/금지/위반" 포함
- 규정규칙반영: 내부규정 개정 필요, MEDIUM 우선순위, 임원 책무 관련
- 매뉴얼가이드라인: 실무 가이드, LOW 우선순위, 권고사항

JSON 형식으로만 출력:
{{"classification":"사규필수반영|규정규칙반영|매뉴얼가이드라인","reason":"분류 근거 1~2문장","confidence":0.0~1.0,"risk_level":"HIGH|MEDIUM|LOW","affected_duties":["CCO"],"action_required":"즉시 조치사항 1문장"}}"""

    client = anthropic.Anthropic(api_key=api_key)
    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=512,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = msg.content[0].text.strip()
    m = re.search(r"\{[\s\S]+\}", raw)
    try:
        return JSONResponse(json.loads(m.group(0) if m else raw))
    except Exception:
        return JSONResponse({"classification": "규정규칙반영", "reason": raw[:200], "confidence": 0.7, "risk_level": "MEDIUM", "affected_duties": [], "action_required": ""})


# ── 기존 엔드포인트 유지 (하위호환) ──────────────────────────────────────
@app.get("/api/v1/updates")
def get_updates():
    raw_laws = fetcher.fetch_monitoring_data()
    results = []
    for k, v in raw_laws.items():
        analysis = analyzer.analyze({"title": v["name"], "type": "개정"})
        results.append({**v, **analysis})
    return results


@app.post("/api/v1/upload-context")
async def upload_context(file: UploadFile = File(...)):
    contents = await file.read()
    analyzer.set_context(contents.decode("utf-8"))
    return {"status": "success"}
