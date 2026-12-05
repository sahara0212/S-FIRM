from types import SimpleNamespace as NS
import pytest
from fastapi import HTTPException
from app.services.responsibilities import build_responsibilities


def act_with_mapping(first='CDO', second='CISO', third='CCO'):
    rule = NS(name='표준 API 전송 관리', rule_code='TEST-API',
              actions=['전송 요청 시스템이 API 규격 확인', 'CISO에 즉시 보고', 'CCO 승인 후 표준 API로 재전송'],
              system_guide='게이트웨이 규격 확인 및 로그 기록')
    mapping = NS(first_duty=first, second_duty=second, third_duty=third, confirmed=False,
                 mapping_note='담당자 확인 전', business_rule=rule)
    return NS(id='synthetic-act', name='비표준 API를 통한 신용정보 전송 금지', duty_mapping=mapping)


def test_uses_registered_positions_and_separates_original_from_proposals():
    act = act_with_mapping()
    executives = [
        {'role':'데이터본부장', 'role_code':'B1', 'std_code':'CDO', 'name':'테스트 담당자', 'duties':[{'description':'등록된 신용정보 책무'}]},
        {'role':'테크본부장', 'std_code':'CISO', 'duties':['등록된 보안 책무']},
        {'role':'준법추진본부장', 'role_code':'CCO', 'duties':[]},
    ]
    result = build_responsibilities(act, executives)
    first, security, compliance = result['owners']
    assert first['position'] == '데이터본부장' and first['name'] == '테스트 담당자'
    assert first['registered_duties'] == ['등록된 신용정보 책무']
    assert '표준 API' in first['scope'] and first['proposed_actions']
    assert security['position'] == '테크본부장'
    assert security['rule_actions'] == []  # recipient is not the actor
    assert compliance['rule_actions'] == ['CCO 승인 후 표준 API로 재전송']
    assert result['rule']['actions'] == act.duty_mapping.business_rule.actions
    assert result['allocation_status'] == 'review_draft' and not result['mapping_confirmed']


def test_missing_ambiguous_and_repeated_roles_are_not_invented():
    act = act_with_mapping(first='CDO', second='CDO', third='CUSTOM')
    result = build_responsibilities(act, [{'role':'첫 후보','std_code':'CDO'}, {'role':'둘째 후보','std_code':'CDO'}])
    assert len(result['owners']) == 2
    first, missing = result['owners']
    assert first['tiers'] == [1,2] and first['structure_status'] == 'ambiguous'
    assert first['name'] is None and not first['registered_duties']
    assert missing['structure_status'] == 'unregistered' and missing['name'] is None
    assert not result['structure_available']
    act.duty_mapping = None
    assert build_responsibilities(act, [])['owners'] == []


def test_internal_role_code_resolves_to_registered_standard_profile():
    result = build_responsibilities(act_with_mapping('B1', None, None),
                                    [{'role':'데이터조직장','role_code':'B1','std_code':'CDO','duties':None}])
    assert '표준 API' in result['owners'][0]['scope']
    assert result['owners'][0]['registered_duties'] == []


def test_responsibility_endpoint_rejects_other_client_or_session():
    from app.db.database import SessionLocal
    from app.db.models import Client, AnalysisSession, ProhibitedAct, DutyStructure
    from app.api.analysis import get_responsibilities
    with SessionLocal() as db:
        one, two = Client(name='synthetic one'), Client(name='synthetic two')
        db.add_all([one,two]); db.flush()
        first = AnalysisSession(client_id=one.id,label='one')
        second = AnalysisSession(client_id=two.id,label='two')
        db.add_all([first,second]); db.flush()
        act = ProhibitedAct(session_id=first.id,name='synthetic act')
        db.add(act); db.commit()
        with pytest.raises(HTTPException) as err:
            get_responsibilities(two.id,second.id,act.id,db)
        assert err.value.status_code == 404
        result = get_responsibilities(one.id,first.id,act.id,db)
        assert result['owners'] == [] and not result['structure_available']
