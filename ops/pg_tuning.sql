-- ============================================================
-- pg_tuning.sql — EC2 PostgreSQL 15(5433) 메모리 설정 (#195, #90에서 미룸)
-- ============================================================
-- 실행 (EC2):  sudo -u postgres psql -X -p 5433 -v ON_ERROR_STOP=1 -f ops/pg_tuning.sql
--              pg_lsclusters                                  ← 포트 5433 클러스터 이름 확인 (보통 main)
--              sudo pg_ctlcluster 15 <이름> restart             ← shared_buffers·preload는 재시작해야 적용 (백엔드 DB 연결 잠깐 끊김)
--              sudo -u postgres psql -X -p 5433 -d drug_rag -f ops/pg_prewarm.sql
-- 되돌리기:    ALTER SYSTEM RESET shared_buffers; ALTER SYSTEM RESET effective_cache_size;
--              ALTER SYSTEM RESET shared_preload_libraries;  → 재시작
--
-- 메모리 3.7GB 나눔 (백엔드와 같은 서버):
--   백엔드 컨테이너 ≈ 2.8GB (E5-large 2.3GB + 엔진·API, CHAT_MAX_WORKERS=1)
--   PostgreSQL shared_buffers 256MB  ← 효능 HNSW 92MB + 허가 부분 HNSW 77MB = 169MB가 다 들어가고 힙 일부 여유
--   나머지 ≈ 0.6GB: OS 페이지 캐시·연결별 work_mem(4MB)·sshd 등
--   더 키우면 E5 로드 순간 OOM killer가 postgres를 죽일 수 있다. 올리기 전 free -m·docker stats 확인
-- effective_cache_size 1GB: 플래너 추정값일 뿐(메모리를 잡지 않음). 기존 5GB는 실제 메모리보다 컸다
-- pg_prewarm autoprewarm: 버퍼에 있던 블록 목록을 5분마다 저장했다가 재시작 때 다시 읽는다
--   → 재시작 직후 "처음 보는 질문"이 디스크에서 인덱스를 읽는 시간을 줄인다
-- ============================================================
\echo '변경 전'
SELECT name, setting, unit, source FROM pg_settings
WHERE name IN ('shared_buffers', 'effective_cache_size', 'work_mem', 'shared_preload_libraries');

ALTER SYSTEM SET shared_buffers = '256MB';
ALTER SYSTEM SET effective_cache_size = '1GB';

-- 기존 preload 목록(예: pg_stat_statements)을 지우지 않고 pg_prewarm만 더한다
SELECT CASE
         WHEN current_setting('shared_preload_libraries') ~ '(^|,\s*)pg_prewarm(\s*,|$)'
           THEN current_setting('shared_preload_libraries')
         WHEN current_setting('shared_preload_libraries') = '' THEN 'pg_prewarm'
         ELSE current_setting('shared_preload_libraries') || ',pg_prewarm'
       END AS libs \gset
ALTER SYSTEM SET shared_preload_libraries = :'libs';

\echo '재시작 후 적용될 값 (postgresql.auto.conf)'
SELECT name, setting, pending_restart FROM pg_settings
WHERE name IN ('shared_buffers', 'effective_cache_size', 'shared_preload_libraries');
