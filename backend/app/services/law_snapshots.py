"""Serve collected law data immediately; refresh independently of HTTP requests."""
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Lock
from zoneinfo import ZoneInfo

KST = ZoneInfo('Asia/Seoul')


class LawSnapshots:
    def __init__(self, directory, seed_directory, collect, ttl=300, retry_delay=60):
        self.directory = Path(directory)
        self.seed_directory = Path(seed_directory)
        self.collect = collect
        self.ttl = ttl
        self.retry_delay = retry_delay
        self.lock = Lock()
        self.pending = set()
        self.failures = {}
        # One collector bounds provider traffic and avoids duplicate full collections.
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='law-refresh')

    @staticmethod
    def key(days, from_date=None, to_date=None):
        return f'{from_date or ""}_{to_date or ""}_{days}'

    def _read(self, key):
        for directory in (self.directory, self.seed_directory):
            try:
                data = json.loads((directory / f'law_cache_{key}.json').read_text(encoding='utf-8'))
                if data.get('core') and data.get('status') == 'live':
                    return data
            except (OSError, ValueError, TypeError):
                continue
        return None

    @staticmethod
    def age(data):
        if not data:
            return None
        try:
            stamp = data.get('collected_at_epoch')
            if stamp is None:
                stamp = datetime.strptime(data['fetched_at'], '%Y.%m.%d %H:%M').replace(tzinfo=KST).timestamp()
            return max(0, time.time() - float(stamp))
        except (ValueError, TypeError, KeyError):
            return None

    def _refresh(self, key, days, from_date, to_date):
        temporary = None
        try:
            payload = self.collect(days, from_date, to_date)
            core = payload.get('core', {})
            if not core or not all(item.get('source') == 'live' for item in core.values()):
                raise ValueError(payload.get('law_api_message') or '일부 법령 수집에 실패했습니다.')
            payload['collected_at_epoch'] = time.time()
            self.directory.mkdir(parents=True, exist_ok=True)
            # Readers see either the previous complete snapshot or the new one.
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.directory, delete=False) as output:
                temporary = output.name
                json.dump(payload, output, ensure_ascii=False)
            os.replace(temporary, self.directory / f'law_cache_{key}.json')
            temporary = None
            with self.lock:
                self.failures.pop(key, None)
        except Exception as error:
            with self.lock:
                self.failures[key] = (time.monotonic(), str(error))
        finally:
            if temporary:
                Path(temporary).unlink(missing_ok=True)
            with self.lock:
                self.pending.discard(key)

    def request(self, days, from_date=None, to_date=None):
        key = self.key(days, from_date, to_date)
        data = self._read(key)
        age = self.age(data)
        stale = age is None or age >= self.ttl
        with self.lock:
            failure = self.failures.get(key)
            retry_ready = not failure or time.monotonic() - failure[0] >= self.retry_delay
            if stale and key not in self.pending and retry_ready and len(self.pending) < 8:
                self.pending.add(key)
                try:
                    self.executor.submit(self._refresh, key, days, from_date, to_date)
                except RuntimeError:
                    self.pending.discard(key)
            refreshing = key in self.pending
            error = failure[1] if failure else ''
        payload = dict(data) if data else {'status': 'refreshing', 'core': {}, 'related': [], 'fetched_at': None}
        payload.update({
            'data_available': bool(data),
            'served_from_cache': bool(data),
            'refreshing': refreshing,
            'cache_age_seconds': round(age) if age is not None else None,
            'law_api_status': 'live' if data and not stale else ('cached' if data else 'refreshing'),
            'period_data_verified': bool(data and not stale),
            'last_refresh_error': error,
            'law_api_message': error,
        })
        return payload

    def warm(self):
        for days in (7, 30, 90):
            self.request(days)
