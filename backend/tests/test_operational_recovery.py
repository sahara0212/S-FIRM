import io
import uuid

import pytest
from fastapi import HTTPException
from app.db.database import SessionLocal
from app.db.models import Client, AnalysisSession, ProhibitedAct, DutyMapping, BusinessRule
from app.api.inspection import get_inspection_period, get_summary, upsert_check, CheckUpsert
from app.api.improvement import auto_create, carryover
from app.services.doc_parser import extract_text


def make_rule(db):
    client = Client(name='synthetic-' + str(uuid.uuid4()))
    db.add(client); db.flush()
    session = AnalysisSession(client_id=client.id, label='synthetic')
    db.add(session); db.flush()
    act = ProhibitedAct(session_id=session.id, name='synthetic')
    db.add(act); db.flush()
    mapping = DutyMapping(prohibited_act_id=act.id)
    db.add(mapping); db.flush()
    rule = BusinessRule(duty_mapping_id=mapping.id, name='synthetic')
    db.add(rule); db.commit()
    return client.id, rule.id


def test_inspection_isolation_and_improvement_workflow():
    with SessionLocal() as db:
        first, rule = make_rule(db)
        second, other_rule = make_rule(db)
        assert [i['rule_id'] for i in get_inspection_period(first, '2026-12', db)['items']] == [rule]
        assert get_summary(first, '2026-12', db)['results']['미점검'] == 1
        with pytest.raises(HTTPException) as err:
            upsert_check(CheckUpsert(client_id=second, rule_id=rule, period='2026-12'), db)
        assert err.value.status_code == 404
        check = upsert_check(CheckUpsert(client_id=first, rule_id=rule, period='2026-12', result='개선필요'), db)
        assert auto_create({'client_id':second, 'period':'2026-12', 'check_ids':[check['id']]}, db)['created'] == 0
        body = {'client_id':first, 'period':'2026-12', 'check_ids':[check['id'], check['id']]}
        assert auto_create(body, db)['created'] == 1
        assert auto_create(body, db)['created'] == 0
        assert carryover(first, '2026-12', '2027-01', db)['carried_count'] == 1
        assert carryover(first, '2026-12', '2027-01', db)['carried_count'] == 0
        assert carryover(first, '2027-01', '2027-02', db)['carried_count'] == 1


def test_document_formats_and_empty_pdf():
    from docx import Document
    from pptx import Presentation
    from openpyxl import Workbook
    from pypdf import PdfWriter
    assert extract_text('test.txt', '책무'.encode('cp949')) == '책무'
    document = Document(); document.add_paragraph('synthetic duty')
    output = io.BytesIO(); document.save(output)
    assert 'synthetic duty' in extract_text('test.docx', output.getvalue())
    presentation = Presentation(); slide = presentation.slides.add_slide(presentation.slide_layouts[1]); slide.shapes.title.text = 'synthetic rule'
    output = io.BytesIO(); presentation.save(output)
    assert 'synthetic rule' in extract_text('test.pptx', output.getvalue())
    workbook = Workbook(); workbook.active.append(['synthetic inspection'])
    output = io.BytesIO(); workbook.save(output)
    assert 'synthetic inspection' in extract_text('test.xlsx', output.getvalue())
    writer = PdfWriter(); writer.add_blank_page(width=100, height=100)
    output = io.BytesIO(); writer.write(output)
    with pytest.raises(ValueError, match='OCR'):
        extract_text('scan.pdf', output.getvalue())


def test_quarter_report_snapshot_and_approval():
    from app.api.reports import get_report, upsert_report, ReportUpsert, update_status, StatusUpdate
    with SessionLocal() as db:
        client, rule = make_rule(db)
        report = get_report(client, '2026-Q4', db)
        assert report['inspection_summary']['total'] == 3
        assert report['inspection_summary']['not_checked'] == 3
        upsert_check(CheckUpsert(client_id=client, rule_id=rule, period='2026-12', result='해당없음'), db)
        report_id = upsert_report(ReportUpsert(client_id=client, quarter='2026-Q4'), db)['id']
        assert get_report(client, '2026-Q4', db)['inspection_summary']['completion_rate'] == 33
        with pytest.raises(HTTPException) as err:
            update_status(report_id, StatusUpdate(status='결재완료', actor='test'), db)
        assert err.value.status_code == 409
        update_status(report_id, StatusUpdate(status='검토완료', actor='test reviewer'), db)
        update_status(report_id, StatusUpdate(status='결재완료', actor='test approver'), db)
        with pytest.raises(HTTPException) as err:
            upsert_report(ReportUpsert(client_id=client, quarter='2026-Q4'), db)
        assert err.value.status_code == 409
        with pytest.raises(HTTPException):
            get_report(client, '2026-Q5', db)


def test_http_health_and_logout_body():
    from app.main import app
    from app.api.auth import _TOKEN_STORE
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        assert client.get('/api/v1/health').json()['database'] == 'connected'
        _TOKEN_STORE['synthetic-token'] = 'synthetic-user'
        assert client.post('/api/v1/auth/logout', json={'token':'synthetic-token'}).status_code == 200
        assert 'synthetic-token' not in _TOKEN_STORE


def test_workflow_auth_roles_and_persistence():
    from app.api.inspection import advance_workflow, WorkflowAdvance
    from app.api.auth import _TOKEN_STORE
    from app.db.models import User, InspectionCheck
    with SessionLocal() as db:
        client, rule = make_rule(db)
        check_id = upsert_check(CheckUpsert(client_id=client, rule_id=rule, period='2026-12', result='적정'), db)['id']
        payload = WorkflowAdvance(client_id=client, rule_id=rule, period='2026-12', expected_step=0)
        with pytest.raises(HTTPException) as err:
            advance_workflow(payload, None, db)
        assert err.value.status_code == 401
        tokens = []
        for index, role in enumerate(['부서원','부서장','팀장·책무임원']):
            user = User(username=str(uuid.uuid4()), password_hash='synthetic', display_name='test', role=role, client_id=client)
            db.add(user); db.commit()
            token = str(uuid.uuid4()); _TOKEN_STORE[token] = user.id; tokens.append(token)
        for step, token in enumerate(tokens):
            payload.expected_step = step
            if step == 0:
                with pytest.raises(HTTPException) as err:
                    advance_workflow(payload, 'Bearer ' + tokens[1], db)
                assert err.value.status_code == 403
            assert advance_workflow(payload, 'Bearer '+token, db)['wf_step'] == step + 1
        db.expire_all()
        check = db.get(InspectionCheck, check_id)
        assert check.wf_step == 3 and len(check.workflow_history) == 3
        with pytest.raises(HTTPException) as err:
            upsert_check(CheckUpsert(client_id=client, rule_id=rule, period='2026-12', result='미점검'), db)
        assert err.value.status_code == 409
        for token in tokens: _TOKEN_STORE.pop(token)


def test_real_exports_and_rule_ownership():
    from app.api.exports import export_rules
    from app.api.analysis import update_rule, RuleUpdate
    from openpyxl import load_workbook
    with SessionLocal() as db:
        client, rule_id = make_rule(db)
        rule = db.get(BusinessRule, rule_id)
        session_id = rule.duty_mapping.prohibited_act.session_id
        response = export_rules(client, session_id, 'xlsx', db)
        workbook = load_workbook(io.BytesIO(response.body))
        assert workbook.active.cell(2, 2).value == 'synthetic'
        other, other_rule = make_rule(db)
        with pytest.raises(HTTPException) as err:
            update_rule(client, session_id, other_rule, RuleUpdate(status='completed'), db)
        assert err.value.status_code == 404


def test_regeneration_preserves_inspection_records():
    from app.api.analysis import _ensure_regeneration_safe
    from app.services.pipeline_runner import run_and_save
    from app.db.models import DutyStructure
    with SessionLocal() as db:
        client, rule_id = make_rule(db)
        rule = db.get(BusinessRule, rule_id)
        session = rule.duty_mapping.prohibited_act.session
        upsert_check(CheckUpsert(client_id=client, rule_id=rule_id, period='2026-12', result='적정'), db)
        with pytest.raises(HTTPException) as err:
            _ensure_regeneration_safe(session.id, db)
        assert err.value.status_code == 409
        assert 'error' in run_and_save(client, session, DutyStructure(client_id=client), db)
        assert db.get(BusinessRule, rule_id) is not None
