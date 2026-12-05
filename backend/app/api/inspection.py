"""이행점검 API — 업무규칙별 월별 점검 결과 등록/조회"""
from datetime import datetime
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import BusinessRule, DutyMapping, ProhibitedAct, InspectionCheck, AnalysisSession, Client

router = APIRouter(prefix="/api/v1/inspection", tags=["inspection"])

VALID_RESULTS = {"적정", "개선필요", "해당없음", "미점검"}
VALID_METHODS = {"대면", "비대면", "해당없음"}


def validate_period(period):
    if not isinstance(period, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period):
        raise HTTPException(400, "기간은 YYYY-MM 형식이어야 합니다.")


def client_rules(db, client_id):
    if not db.get(Client, client_id):
        raise HTTPException(404, "고객사를 찾을 수 없습니다.")
    return (db.query(BusinessRule)
            .join(DutyMapping, BusinessRule.duty_mapping_id == DutyMapping.id)
            .join(ProhibitedAct, DutyMapping.prohibited_act_id == ProhibitedAct.id)
            .join(AnalysisSession, ProhibitedAct.session_id == AnalysisSession.id)
            .filter(AnalysisSession.client_id == client_id))


# ── Pydantic 스키마 ────────────────────────────────────────────────────────────
class CheckUpsert(BaseModel):
    client_id: str
    rule_id:   str
    period:    str           # YYYY-MM
    result:    str = "미점검"
    method:    str = "대면"
    note:      Optional[str] = None
    checked_by: Optional[str] = None

class CheckOut(BaseModel):
    id: str
    client_id: str
    rule_id: str
    period: str
    result: str
    method: str
    note: Optional[str]
    checked_by: Optional[str]
    updated_at: datetime

    class Config:
        from_attributes = True


# ── 기간별 점검 현황 조회 ───────────────────────────────────────────────────────
@router.get("/{client_id}/{period}")
def get_inspection_period(client_id: str, period: str, db: Session = Depends(get_db)):
    """
    특정 고객사의 특정 기간(YYYY-MM) 이행점검 목록.
    업무규칙 전체 목록 + 각 규칙의 점검 결과를 JOIN해서 반환.
    """
    validate_period(period)
    rules = client_rules(db, client_id).all()

    # 해당 기간 점검 결과 맵핑
    checks = db.query(InspectionCheck).filter(
        InspectionCheck.client_id == client_id,
        InspectionCheck.period == period,
    ).all()
    check_map = {c.rule_id: c for c in checks}

    items = []
    for r in rules:
        c = check_map.get(r.id)
        dm = r.duty_mapping
        pa = dm.prohibited_act if dm else None
        items.append({
            "rule_id":    r.id,
            "rule_code":  r.rule_code or "-",
            "name":       r.name,
            "law_name":   pa.law_name if pa else "",
            "article":    pa.article if pa else "",
            "priority":   pa.priority if pa else "LOW",
            "first_duty": dm.first_duty if dm else "",
            "result":     c.result if c else "미점검",
            "method":     c.method if c else "대면",
            "note":       c.note if c else "",
            "checked_by": c.checked_by if c else "",
            "checked_at": c.checked_at.isoformat() if (c and c.checked_at) else None,
            "check_id":   c.id if c else None,
            "wf_step": c.wf_step or 0 if c else 0,
            "workflow_history": c.workflow_history or [] if c else [],
        })

    # 요약 통계
    total  = len(items)
    done   = sum(1 for i in items if i["result"] in ("적정", "해당없음"))
    needs  = sum(1 for i in items if i["result"] == "개선필요")
    未점검 = sum(1 for i in items if i["result"] == "미점검")

    return {
        "period":  period,
        "client_id": client_id,
        "summary": {"total": total, "done": done, "needs_improvement": needs, "not_checked": 未점검},
        "items":   items,
    }


# ── 점검 결과 등록/수정 (upsert) ───────────────────────────────────────────────
@router.post("/upsert")
def upsert_check(body: CheckUpsert, db: Session = Depends(get_db)):
    validate_period(body.period)
    if not client_rules(db, body.client_id).filter(BusinessRule.id == body.rule_id).first():
        raise HTTPException(404, "해당 고객사의 업무규칙을 찾을 수 없습니다.")
    if body.result not in VALID_RESULTS:
        raise HTTPException(400, f"result는 {VALID_RESULTS} 중 하나여야 합니다.")
    if body.method not in VALID_METHODS:
        raise HTTPException(400, f"method는 {VALID_METHODS} 중 하나여야 합니다.")

    existing = db.query(InspectionCheck).filter(
        InspectionCheck.client_id == body.client_id,
        InspectionCheck.rule_id   == body.rule_id,
        InspectionCheck.period    == body.period,
    ).first()

    now = datetime.utcnow()
    if existing:
        if existing.wf_step:
            raise HTTPException(409, "검토 요청 이후 점검 결과는 변경할 수 없습니다.")
        existing.result     = body.result
        existing.method     = body.method
        existing.note       = body.note
        existing.checked_by = body.checked_by
        existing.checked_at = now
        existing.updated_at = now
        db.commit()
        db.refresh(existing)
        return {"status": "updated", "id": existing.id}
    else:
        check = InspectionCheck(
            client_id  = body.client_id,
            rule_id    = body.rule_id,
            period     = body.period,
            result     = body.result,
            method     = body.method,
            note       = body.note,
            checked_by = body.checked_by,
            checked_at = now,
        )
        db.add(check)
        db.commit()
        db.refresh(check)
        return {"status": "created", "id": check.id}


# ── 기간별 요약 (대시보드용) ────────────────────────────────────────────────────
@router.get("/summary/{client_id}/{period}")
def get_summary(client_id: str, period: str, db: Session = Depends(get_db)):
    items = get_inspection_period(client_id, period, db)["items"]
    counts = {value: 0 for value in VALID_RESULTS}
    methods = {value: 0 for value in VALID_METHODS}
    for item in items:
        counts[item["result"]] += 1
        if item["check_id"]:
            methods[item["method"]] += 1
    return {"period": period, "results": counts, "methods": methods,
            "total": len(items), "total_checked": sum(bool(i["check_id"]) for i in items)}


class WorkflowAdvance(BaseModel):
    client_id: str
    rule_id: str
    period: str
    expected_step: int


@router.post("/workflow/advance")
def advance_workflow(body: WorkflowAdvance, authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    from app.api.auth import me
    token = authorization.removeprefix("Bearer ") if authorization else None
    user = me(token=token, db=db)
    validate_period(body.period)
    if user["client_id"] and user["client_id"] != body.client_id:
        raise HTTPException(403, "다른 고객사의 점검을 처리할 수 없습니다.")
    allowed = {0: {"부서원", "책무담당자"}, 1: {"부서장", "책무담당자"}, 2: {"팀장·책무임원", "책무담당자"}}
    if user["role"] not in allowed.get(body.expected_step, set()):
        raise HTTPException(403, "해당 단계의 처리 권한이 없습니다.")
    check = db.query(InspectionCheck).filter_by(client_id=body.client_id, rule_id=body.rule_id, period=body.period).first()
    if not check or check.result == "미점검":
        raise HTTPException(409, "점검 결과를 먼저 저장하세요.")
    if (check.wf_step or 0) != body.expected_step:
        raise HTTPException(409, "다른 사용자가 단계를 변경했습니다. 새로고침하세요.")
    history = list(check.workflow_history or [])
    history.append({"step": body.expected_step + 1, "actor": user["display_name"], "user_id": user["id"], "at": datetime.utcnow().isoformat()})
    check.workflow_history = history
    check.wf_step = body.expected_step + 1
    check.updated_at = datetime.utcnow()
    db.commit()
    return {"wf_step": check.wf_step, "workflow_history": history}
