# S-FIRM — 책무구조도·내부통제 운영 MVP

금융 AI GRC 판정과 법령 변화가 책무·점검·개선·보고로 이어지는 운영 워크벤치입니다.

> 현재 상태: [PROJECT_STATUS.md](PROJECT_STATUS.md) · [통합 검증 #3](https://github.com/sahara0212/S-FIRM/issues/3)  
> 분류: 핵심 유지·개발. 공개 저장소에는 가명·공개 가능한 자료만 둡니다.

## 구현된 구성

- FastAPI 백엔드: 인증, 고객, 문서, 분석, 점검, 개선, 보고, 템플릿, GRC 가져오기 API.
- `frontend/index.html`: 책무구조도 운영 화면.
- 국가법령정보 연계와 live/cached/error 구분. 등록된 네트워크·API 설정에 따라 시드 캐시를 사용할 수 있습니다.
- 시드 근거 조문 교정, 미확인 근거 표시, 사용자 수정값 보호.
- 기밀 가드와 backend 테스트 CI, 정적 프론트 Pages 배포 워크플로.

## 로컬 실행

Python 3.11 환경에서 저장소 루트 기준:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd backend
../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

브라우저: `http://127.0.0.1:8000/`. 외부 API 키와 실행 환경은 별도로 설정하며 실제 값은 커밋하지 않습니다.

## 검증

```bash
python scripts/check_confidential.py
cd backend
python -m pytest -q
```

pytest/httpx 등 테스트 의존성은 CI 설정을 참고합니다. Pages는 프론트 정적 화면 배포이며 FastAPI 실행 환경과 별개입니다.

기존 README의 법령 수·조항 수·테스트 수와 같은 목표 수치는 이번 코드 조사로 실운영 규모가 확인되지 않아 구현 완료 지표로 사용하지 않습니다. 현재 근거와 남은 검증은 상태 문서에서 관리합니다.
