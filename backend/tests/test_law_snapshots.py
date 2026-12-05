import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from app.services.law_snapshots import LawSnapshots


def snapshot():
    return {'status':'live', 'law_api_status':'live', 'fetched_at':'2026.12.06 03:27',
            'collected_at_epoch':time.time(), 'core':{'pipa':{'source':'live','changes':[{'title':'verified'}]}}, 'related':[]}


def test_warm_and_stale_requests_never_wait_for_provider(tmp_path):
    release, started = Event(), Event()
    calls = []
    def collect(*args):
        calls.append(args); started.set(); release.wait(5)
        return snapshot()
    cache = LawSnapshots(tmp_path, tmp_path / 'seed', collect, ttl=1)
    old = snapshot(); old['collected_at_epoch'] -= 20
    (tmp_path / 'law_cache___90.json').write_text(json.dumps(old))
    try:
        start = time.monotonic()
        first = cache.request(90)
        assert time.monotonic() - start < 0.5
        assert first['data_available'] and first['refreshing']
        assert first['core']['pipa']['changes'][0]['title'] == 'verified'
        assert first['law_api_status'] == 'cached'
        assert started.wait(1)
        with ThreadPoolExecutor(max_workers=8) as clients:
            results = list(clients.map(lambda _: cache.request(90), range(20)))
        assert all(result['refreshing'] for result in results)
        assert len(calls) == 1
    finally:
        release.set(); cache.executor.shutdown(wait=True)
    # Newly collected data survives process restart and is immediately reusable.
    restored = LawSnapshots(tmp_path, tmp_path/'seed', lambda *args: (_ for _ in ()).throw(AssertionError('unexpected collection')), ttl=300)
    try:
        result = restored.request(90)
        assert result['law_api_status'] == 'live'
        assert not result['refreshing']
    finally:
        restored.executor.shutdown(wait=True)


def test_cold_custom_query_is_pending_then_gets_real_data(tmp_path):
    release = Event()
    def collect(*args):
        release.wait(5)
        return snapshot()
    cache = LawSnapshots(tmp_path, tmp_path/'seed', collect)
    try:
        start = time.monotonic()
        pending = cache.request(7, '2026-11-01', '2026-11-30')
        assert time.monotonic() - start < 0.5
        assert pending['status'] == 'refreshing'
        assert pending['data_available'] is False and pending['core'] == {}
    finally:
        release.set(); cache.executor.shutdown(wait=True)
    assert cache._read(cache.key(7, '2026-11-01', '2026-11-30'))['core']['pipa']['source'] == 'live'


def test_failed_collection_preserves_previous_snapshot_and_backs_off(tmp_path):
    calls = []
    def fail(*args):
        calls.append(args)
        raise RuntimeError('provider unavailable')
    old = snapshot(); old['collected_at_epoch'] -= 500
    path = tmp_path/'law_cache___30.json'; path.write_text(json.dumps(old))
    cache = LawSnapshots(tmp_path, tmp_path/'seed', fail)
    cache.request(30)
    cache.executor.shutdown(wait=True)
    result = cache.request(30)
    assert result['data_available'] and not result['refreshing']
    assert 'provider unavailable' in result['last_refresh_error']
    assert json.loads(path.read_text()) == old
    assert len(calls) == 1


def test_http_cold_query_returns_without_blocking_and_validates_dates(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    release = Event()
    def collect(*args):
        release.wait(5)
        return snapshot()
    cache = LawSnapshots(tmp_path, tmp_path/'seed', collect)
    monkeypatch.setattr(main, '_law_snapshots', cache)
    try:
        with TestClient(main.app) as client:
            start = time.monotonic()
            response = client.get('/api/v1/law-monitoring?from_date=2026-11-01&to_date=2026-11-30')
            assert time.monotonic() - start < 1
            assert response.status_code == 200 and response.json()['refreshing']
            assert client.get('/api/v1/law-monitoring?from_date=2026-11-01').status_code == 400
            assert client.get('/api/v1/law-monitoring?from_date=bad&to_date=2026-11-30').status_code == 400
    finally:
        release.set(); cache.executor.shutdown(wait=True)
