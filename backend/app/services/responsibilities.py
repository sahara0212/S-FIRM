"""책무구조 원문과 기존 업무규칙에 근거한 조직장별 배분 검토안. DB 변경·법률 판정 없음."""
import re

TITLES = {'CEO':'대표이사', 'CCO':'준법감시인', 'CRO':'위험관리책임자',
          'CPO':'개인정보보호책임자', 'CISO':'정보보호최고책임자',
          'CDO':'최고데이터책임자', 'CSO':'소비자보호책임자',
          'CFO':'최고재무책임자', 'CHIEF_AUDIT':'감사총괄'}

PROFILES = {
    'CEO': ('전사 의사결정과 이행 감독', ['담당 조직의 조치 계획과 필요한 인력·예산을 검토합니다.', '미해결 위험과 조치 결과를 보고받고 후속 의사결정을 기록합니다.'], ['의사결정·보고 기록', '조치 계획·이행 결과']),
    'CCO': ('준법 검토와 개선조치 추적', ['인용 근거와 내부 업무규칙의 적합성을 검토합니다.', '업무규칙상 승인·보고 조건을 확인하고 개선조치 이행을 추적합니다.'], ['준법 검토 기록', '승인·개선조치 이력']),
    'CRO': ('위험 평가와 대응 관리', ['관련 위험의 영향도와 통제 수준을 평가합니다.', '위험 대응 계획과 잔여 위험의 처리 결과를 확인합니다.'], ['위험 평가서', '위험 대응·점검 기록']),
    'CISO': ('시스템 보안통제와 기술적 조치 확인', ['관련 시스템의 접근통제·보안 설정과 점검 결과를 확인합니다.', '이상 징후에 대한 차단·보고·개선 결과를 확인합니다.'], ['보안통제 설정·테스트 결과', '탐지·조치 로그']),
    'CPO': ('개인정보 처리 절차와 보호조치 관리', ['해당 개인정보의 수집·이용·제공 절차와 고지·동의 기록을 확인합니다.', '처리 과정의 보호조치와 정보주체 요청 대응 결과를 확인합니다.'], ['처리 절차·고지 기록', '보호조치·요청 대응 기록']),
    'CDO': ('데이터 처리·전송 기준과 운영 관리', ['대상 데이터의 처리 경로와 적용 표준·품질 기준을 확인합니다.', '기준 위반을 예방하는 운영 절차와 시정 처리 결과를 확인합니다.'], ['데이터 처리·전송 목록', '기준 점검표·시정 이력']),
    'CSO': ('고객 안내와 권익 보호 관리', ['관련 서비스의 고객 안내와 이의신청 절차를 확인합니다.', '고객 불이익과 민원에 대한 처리·개선 결과를 확인합니다.'], ['고객 안내·교육 자료', '민원·이의신청 처리 기록']),
    'CFO': ('재무 관련 내부통제 관리', ['관련 재무 업무의 승인·검증 절차와 통제를 확인합니다.', '오류·예외 처리 및 시정 결과를 검토합니다.'], ['승인·검증 기록', '오류·시정 이력']),
    'CHIEF_AUDIT': ('독립적 점검과 시정 확인', ['담당 조직의 이행 증적과 통제 운영을 독립적으로 점검합니다.', '발견사항의 시정 계획과 완료 근거를 확인합니다.'], ['감사·점검 기록', '시정 완료 증적']),
}


def _duties(executive):
    return [str(d.get('description') or '') if isinstance(d, dict) else str(d)
            for d in (executive.get('duties') or []) if d]


def build_responsibilities(act, executives, structure=None):
    executives = [e for e in executives if isinstance(e, dict)] if isinstance(executives, list) else []
    mapping = act.duty_mapping
    rule = mapping.business_rule if mapping else None
    actions = [str(a) for a in (rule.actions or [])] if rule else []
    roles = {}
    if mapping:
        for tier, value in enumerate((mapping.first_duty, mapping.second_duty, mapping.third_duty), 1):
            if value and value.strip():
                roles.setdefault(value.strip(), []).append(tier)
    owners = []
    api_transfer = 'API' in (act.name or '').upper() and '전송' in (act.name or '')
    for code, tiers in roles.items():
        matches = [e for e in executives if code.casefold() in {
            str(e.get(key) or '').strip().casefold() for key in ('std_code','role_code','role')
        }]
        executive = matches[0] if len(matches) == 1 else {}
        status = 'matched' if len(matches) == 1 else ('ambiguous' if matches else 'unregistered')
        profile_code = str(executive.get('std_code') or code).upper()
        scope, proposed, evidence = PROFILES.get(profile_code, (
            '등록된 담당 책무에 따른 이행 관리',
            ['해당 이슈에 적용되는 담당 범위와 필요한 조치를 확인합니다.', '조치 결과와 확인 자료를 정리하고 보고 대상을 지정합니다.'],
            ['담당 범위 확인 기록', '조치·보고 기록']))
        if api_transfer and profile_code == 'CDO':
            scope = '신용정보 전송 경로와 표준 API 사용 관리'
            proposed = ['신용정보 전송 경로·API 목록을 관리하고 표준 규격 사용 여부를 확인합니다.', '비표준 요청의 전송 차단 여부와 재전송 처리 결과를 확인합니다.']
            evidence = ['API 목록·규격 점검표', '전송·차단·재전송 이력']
        elif api_transfer and profile_code == 'CISO':
            scope = 'API 게이트웨이의 검증·차단 통제 관리'
            proposed = ['API 게이트웨이의 규격 검증·차단·접근통제 설정을 점검합니다.', '비표준 API 탐지 시 차단·보고 기록을 확인하고 기술적 원인을 개선합니다.']
            evidence = ['게이트웨이 정책·테스트 결과', '탐지·차단·조치 로그']
        # Only an explicit actor at the start is attributed. A recipient such as
        # "CISO에 보고" does not establish that CISO owns the whole action.
        aliases = {code, str(executive.get('std_code') or ''), str(executive.get('role') or '')} - {''}
        explicit = [a for a in actions if any(re.match(
            r'^\s*' + re.escape(alias) + r'(?=\s|가|이\s|는|은|의|승인|검토|점검)', a, re.I)
            for alias in aliases)]
        owners.append({
            'role_code':code, 'tiers':tiers,
            'position':executive.get('role') or TITLES.get(code, code),
            'name':executive.get('name'),
            'organization':executive.get('organization') or executive.get('department'),
            'structure_status':status, 'candidate_count':len(matches),
            'registered_duties':[d for d in _duties(executive) if d],
            'scope':scope, 'proposed_actions':proposed, 'evidence_to_check':evidence,
            'rule_actions':explicit,
        })
    return {
        'prohibition_id':act.id, 'owners':owners,
        'mapping_confirmed':bool(mapping and mapping.confirmed),
        'mapping_note':mapping.mapping_note if mapping else None,
        'structure_available':bool(structure),
        'structure_parsed_at':structure.parsed_at.isoformat() if structure and structure.parsed_at else None,
        'rule':{'name':rule.name, 'code':rule.rule_code, 'actions':actions,
                'system_guide':rule.system_guide} if rule else None,
        'allocation_status':'review_draft',
    }
