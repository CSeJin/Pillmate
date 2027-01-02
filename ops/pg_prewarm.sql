-- ============================================================
-- pg_prewarm.sql — 효능·허가 부분 인덱스를 버퍼에 올리기 (#195)
-- ============================================================
-- 실행 (EC2, pg_tuning.sql 적용·재시작 뒤 한 번):
--   sudo -u postgres psql -X -p 5433 -d drug_rag -f ops/pg_prewarm.sql
-- 이후에는 autoprewarm이 재시작 때 자동으로 다시 올린다. 인덱스를 다시 만든 뒤(#191 파이프라인 등)에도 한 번 실행
-- ============================================================
CREATE EXTENSION IF NOT EXISTS pg_prewarm;

SELECT c.relname, pg_size_pretty(pg_relation_size(c.oid)) AS size, pg_prewarm(c.oid) AS blocks
FROM pg_class c
WHERE c.relname IN ('drug_documents_v2_hnsw_drug_efficacy', 'drug_documents_v2_hnsw_permit_otc_summary');

SHOW shared_buffers;
SELECT current_setting('shared_preload_libraries') ~ 'pg_prewarm' AS autoprewarm_loaded;
