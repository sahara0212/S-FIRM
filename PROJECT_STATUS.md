# 현재 상태 — 2026-11-30

- 분류: 핵심 유지·개발 / 책무구조도·내부통제 운영 MVP
- 조사 기준: `cfe5eb54390cd45cc9542615e9b9ba8bd971b621` (`main`)
- 최근 변경: GRC 판정 가져오기, 공개 자료 정리·기밀 가드, 시드 법적 근거 교정과 미검증 표시.
- 구현: FastAPI API·DB·시드·법령 수집/캐시·분석·점검·개선·보고 코드 및 단일 HTML 프론트.
- 검증: [기준 커밋 CI 성공](https://github.com/sahara0212/S-FIRM/actions/runs/36307645075). 이번 정리에서 테스트를 새로 실행하지 않았다.
- 배포 기록: 기준 커밋의 Railway status에 `sfirm-control-board.up.railway.app`, `web-production-307cf.up.railway.app` 성공 기록이 있다. 현재 가동·로그인·데이터 정확성은 미검증이며 두 주소의 역할도 확인 대상이다.
- 로컬: README 절차로 FastAPI `http://127.0.0.1:8000/`. Digital Lawyer 기본 S-FIRM URL은 8766이므로 함께 띄울 때 포트를 명시적으로 맞춘다.
- 제한: 캐시 데이터가 실시간 수집을 의미하지 않는다. 미검증 법적 근거는 원문 확인 전 확정하지 않는다.

## 다음 검증 및 버전

[통합 검증 #3](https://github.com/sahara0212/S-FIRM/issues/3): 가상 GRC 결과 가져오기 → 책무/조치 연결 → 보고 → 법령 상태 확인.

[demo-2026-11-30 사전 릴리스](https://github.com/sahara0212/S-FIRM/releases/tag/demo-2026-11-30)를 기준 커밋에 생성했다. CI 확인 범위와 운영 E2E 미확인 범위를 릴리스에 명시했다. 안정 릴리스는 통합 검증 뒤 지정한다.

기능·URL·검증 결과 변경 시 README와 이 문서를 함께 갱신한다.
