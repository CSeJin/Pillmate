"""진행 중인 상담 요청의 진행 이벤트 (#168). 프로세스 메모리에 잠깐 둔다 (API 프로세스 하나 기준).

키는 (회원 ID, client_request_id). 끝난 요청은 TTL 동안 남겨 마지막 폴링이 결과를 볼 수 있게 한다.
"""
import threading
import time

TTL_SECONDS = 600
MAX_EVENTS = 200
_lock = threading.Lock()
_store: dict = {}


def _cleanup(now):
    for key in [k for k, v in _store.items() if now - v['touched'] > TTL_SECONDS]:
        _store.pop(key, None)


def start(key):
    now = time.monotonic()
    with _lock:
        _cleanup(now)
        _store[key] = {'started': now, 'touched': now, 'events': [], 'done': False}


def add(key, event):
    now = time.monotonic()
    with _lock:
        entry = _store.get(key)
        if not entry or len(entry['events']) >= MAX_EVENTS:
            return
        entry['events'].append({**event, 'seq': len(entry['events']) + 1,
                                'elapsed_ms': int((now - entry['started']) * 1000)})
        entry['touched'] = now


def finish(key):
    with _lock:
        entry = _store.get(key)
        if entry:
            entry['done'] = True
            entry['touched'] = time.monotonic()


def get(key, after=0):
    with _lock:
        entry = _store.get(key)
        if not entry:
            return {'known': False, 'done': False, 'events': []}
        return {'known': True, 'done': entry['done'], 'events': [e for e in entry['events'] if e['seq'] > after]}
