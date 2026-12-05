from datetime import datetime, timezone
from app.services import law_api


def test_monitoring_uses_korea_date_in_utc_server(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime(2026, 12, 5, 18, 20, tzinfo=timezone.utc)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    monkeypatch.setattr(law_api, 'datetime', Clock)
    fetcher = law_api.LawMonitoringFetcher()
    monkeypatch.setattr(fetcher, 'search_law', lambda *args, **kwargs: [])
    core = fetcher.fetch_monitoring_data(days=7)
    assert all(item['last_fetched'] == '2026.12.06 03:20' for item in core.values())
    # 한국에서 이미 시작된 오늘 시행 건을 UTC의 전날로 누락하지 않는다.
    monkeypatch.setattr(fetcher, 'search_law', lambda *args, **kwargs: [{'effective_date':'20261206','promulgation_date':'20261206'}])
    related = fetcher.fetch_related_data(days=7)
    assert all(item['changes'] == 1 for item in related)
