"""상담 엔진을 별도 프로세스에서 돌린다: 한 턴에 120초, DB 연결은 넘기지 않는다.

엔진 프로세스는 예열(E5 모델·약 이름 사전·DB 캐시, agents/integrations/warmup.py)을 마친 채 살아 있고
다음 턴에 다시 쓴다 (#168: 턴마다 새 프로세스를 띄우면 매번 E5를 다시 올려 검색 턴이 80~90초 걸렸다).
시간 초과·오류·연결 끊김이 난 프로세스는 버리고(terminate→kill) 다음 턴에 새로 띄운다.
동시에 도는 턴은 최대 CHAT_MAX_WORKERS개(기본 2, _capacity), 쉬는 프로세스도 같은 수.
"""
import logging
import multiprocessing
import os
import sys
import threading
import time
import traceback
from fastapi import HTTPException

def _max_workers():
    # 엔진 프로세스마다 E5-large(약 2.3GB)를 올리므로 메모리 4GB 서버는 1 (#174)
    try:
        return max(1, int(os.getenv('CHAT_MAX_WORKERS', '2')))
    except ValueError:
        return 2


MAX_WORKERS = _max_workers()
_capacity = threading.BoundedSemaphore(MAX_WORKERS)
_idle = []                  # 쉬는 엔진 프로세스 (_Worker)
_idle_lock = threading.Lock()
log = logging.getLogger(__name__)


def _report_slow_turn(thread_id):
    frame = sys._current_frames().get(thread_id)
    if frame is not None:
        stack = traceback.extract_stack(frame)
        log.warning('Diagnosis worker slow: %s', ' > '.join(
            f'{os.path.basename(item.filename)}:{item.lineno}:{item.name}' for item in stack[-24:]))


def _run_job(conn, state, content):
    watchdog = threading.Timer(90, _report_slow_turn, args=(threading.get_ident(),))
    watchdog.daemon = True
    watchdog.start()
    try:
        from dataclasses import replace
        from agents.core import progress
        from agents.core.config import load_config
        from agents.conversation.chat_service import create_chat, send_message
        from agents.core.persistence import dict_to_session, session_to_dict
        from agents.conversation.state_codec import encode, decode
        bundle, _ = create_chat(replace(load_config(), show_reasoning=False, enable_agent_trace=False))
        bundle.session = dict_to_session(state)
        bundle.agent._last_pipeline_result = decode(state.get('_pipeline_result'))
        with progress.use_sink(lambda event: conn.send({'progress': event})):   # 진행 표시 (#168)
            progress.stage('start')
            updated, reply, debug, sources, trace = send_message(bundle, content)
        updated.session.has_recommendation = updated.agent._last_pipeline_result is not None
        saved_state = session_to_dict(updated.session)
        saved_state['_pipeline_result'] = encode(updated.agent._last_pipeline_result)
        conn.send({'state': saved_state, 'content': reply,
                   'metadata': {k: v for k, v in {'debug_trace': debug, 'data_sources': sources, 'reasoning_trace': trace}.items() if v is not None}})
    except Exception as exc:
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        log.error('Diagnosis worker failed: type=%s location=%s:%s function=%s',
                  type(exc).__name__, os.path.basename(frame.filename), frame.lineno, frame.name)
        conn.send({'error': 'engine_failed'})
    finally:
        watchdog.cancel()


def _serve(conn):
    """엔진 프로세스: 예열한 뒤 턴을 하나씩 받아 처리한다. None을 받으면 끝낸다."""
    if os.getenv('WARMUP_ON_START', 'true').lower() in {'1', 'true', 'yes'}:
        try:
            from agents.integrations.warmup import warm_up
            warm_up()
        except Exception:
            log.warning('Diagnosis worker warmup failed', exc_info=True)
    try:
        while True:
            job = conn.recv()
            if job is None:
                break
            _run_job(conn, *job)
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        conn.close()


class _Worker:
    def __init__(self):
        ctx = multiprocessing.get_context('spawn')
        self.conn, child = ctx.Pipe(duplex=True)
        self.process = ctx.Process(target=_serve, args=(child,), daemon=True, name='pillmate-engine')
        self.process.start()
        child.close()

    def alive(self):
        return self.process.is_alive()

    def close(self, graceful=False):
        try:
            if graceful and self.alive():
                self.conn.send(None)
                self.process.join(timeout=2)
        except Exception:
            pass
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=2)
            if self.process.is_alive():
                self.process.kill()
                self.process.join()
        self.process.close()
        self.conn.close()


def _take():
    with _idle_lock:
        while _idle:
            worker = _idle.pop()
            if worker.alive():
                return worker
            worker.close()
    return _Worker()


def _give_back(worker):
    with _idle_lock:
        if len(_idle) < MAX_WORKERS and worker.alive():
            _idle.append(worker)
            return
    worker.close(graceful=True)


def prestart():
    """서버 기동 때 엔진 프로세스 하나를 미리 띄워 예열해 둔다 (첫 질문이 콜드 스타트를 기다리지 않게)."""
    with _idle_lock:
        if not _idle:
            _idle.append(_Worker())


def shutdown():
    with _idle_lock:
        workers, _idle[:] = list(_idle), []
    for worker in workers:
        worker.close(graceful=True)


def run_turn(state, content, timeout=120, on_progress=None):
    """엔진에 한 턴을 맡긴다. on_progress는 진행 이벤트(agents.core.progress)를 받는다."""
    if not _capacity.acquire(blocking=False):
        raise HTTPException(503, {'code': 'failed', 'message': '상담 서버가 사용 중입니다. 잠시 후 다시 실행해주세요.'})
    worker = None
    reusable = False
    try:
        deadline = time.monotonic() + timeout
        worker = _take()
        worker.conn.send((state, content))
        while True:
            if not worker.conn.poll(max(0, deadline-time.monotonic())):
                log.warning('Diagnosis worker timeout: limit=%ss', timeout)
                raise HTTPException(504, {'code': 'failed', 'message': f'{timeout}초 안에 상담을 완료하지 못했습니다. 다시 실행해주세요.'})
            result = worker.conn.recv()
            if 'progress' not in result:
                break
            if on_progress:
                try:
                    on_progress(result['progress'])
                except Exception:
                    pass
        if result.get('error'):
            reusable = True   # 엔진 오류는 그 턴만 실패. 프로세스는 멀쩡하다
            raise HTTPException(502, {'code': 'failed', 'message': '상담 응답 생성에 실패했습니다.'})
        reusable = True
        return result
    except (EOFError, OSError, BrokenPipeError):
        raise HTTPException(502, {'code': 'failed', 'message': '상담 처리 연결이 종료되었습니다.'}) from None
    finally:
        if worker is not None:
            if reusable:
                _give_back(worker)
            else:
                worker.close()
        _capacity.release()
