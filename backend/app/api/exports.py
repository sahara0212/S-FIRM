"""업무규칙을 실제 파일로 내려받는다."""
import io
import json
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session
from app.db.database import get_db
from app.db.models import BusinessRule, DutyMapping, ProhibitedAct, AnalysisSession
from app.api.analysis import _get_session, _rule_to_out

router = APIRouter()

@router.get('/api/v1/clients/{client_id}/sessions/{session_id}/export')
def export_rules(client_id: str, session_id: str, format: str = Query('json'), db: Session = Depends(get_db)):
    _get_session(client_id, session_id, db)
    rows = (db.query(BusinessRule).join(DutyMapping).join(ProhibitedAct)
            .filter(ProhibitedAct.session_id == session_id).all())
    data = [_rule_to_out(rule) for rule in rows]
    if format == 'json':
        return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type='application/json', headers={'Content-Disposition':'attachment; filename="rules.json"'})
    if format != 'xlsx':
        raise HTTPException(400, '지원 형식: json, xlsx')
    from openpyxl import Workbook
    book = Workbook(); sheet = book.active; sheet.title = '업무규칙'
    sheet.append(['규칙 코드', '업무규칙', '설명', '상태', '시스템 반영 가이드'])
    for rule in rows:
        values = [rule.rule_code, rule.name, rule.description, rule.status, rule.system_guide]
        # 외부 문서의 수식이 Excel에서 실행되지 않도록 텍스트로 저장한다.
        sheet.append([("'" + value) if isinstance(value, str) and value.startswith(('=', '+', '-', '@')) else value for value in values])
    output = io.BytesIO(); book.save(output)
    return Response(output.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={'Content-Disposition':'attachment; filename="rules.xlsx"'})
