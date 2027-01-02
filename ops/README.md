# 운영 (EC2 백엔드·PostgreSQL, #195)

EC2 한 대(메모리 3.7GB, EBS 25GB)에 PostgreSQL 15(5433: `drug_rag`·`drug_app`)와 백엔드 컨테이너가 같이 돈다.

| 파일 | 하는 일 | 실행 |
| --- | --- | --- |
| `deploy_backend.sh` | 자원 확인 → pull → 마이그레이션 확인 → 디스크 예측 → 옛 컨테이너·이미지 삭제 → 빌드 → builder prune → run → 헬스 체크 | ubuntu, 배포할 때마다 |
| `pg_tuning.sql` | `shared_buffers` 256MB · `effective_cache_size` 1GB · `pg_prewarm` preload | postgres, 1회 + 재시작 |
| `pg_prewarm.sql` | 효능·허가 부분 HNSW 인덱스를 버퍼에 올림 | postgres, 튜닝 후 1회·인덱스 재생성 후 |
| `backend_mem.sh` | 백엔드 컨테이너 프로세스별 메모리 (API·임베딩·엔진) | ubuntu, `CHAT_MAX_WORKERS` 정할 때 (#196) |
| `../evaluation/load/locustfile.py` | 상담 부하 테스트 (약 확인·추천·응급, 동시 1·2·4) | 사용자 PC (#196) |
| `../de/db/app/ops/install_cron.sh` | 회원 DB 백업(S3)·cleanup·reclaim_leases cron 등록 | root, 1회 (파일 바꾸면 다시) |

## 배포

```bash
cd ~/Pillmate
ops/deploy_backend.sh --check   # 바꾸지 않고 자원·마이그레이션·디스크만 확인
ops/deploy_backend.sh
```

| 멈추는 곳 | 백엔드 | 할 일 |
| --- | --- | --- |
| 커밋 안 된 변경 | 그대로 | `git status` |
| 미적용 마이그레이션 | 그대로 | `de/db/app/README.md` 4단계 `./migrate.sh` 후 다시 |
| 디스크 부족 (빌드 캐시 정리 후에도 < 6GB) | 그대로 | 출력된 정리 명령 |
| 빌드 실패·헬스 체크 실패 | **멈춤** | 출력된 되돌리기 명령 (`git checkout <이전> && ops/deploy_backend.sh --no-pull`) |

- 빌드하는 동안(수 분) 백엔드가 멈춘다. 디스크 때문에 옛 이미지를 먼저 지우기 때문이다
- 기준값은 환경변수로 바꾼다: `MIN_FREE_GB`(6) · `MIN_MEM_MB`(2600) · `HEALTH_TIMEOUT`(180)
- 마이그레이션 확인은 `sudo -n -u postgres psql`(peer)로 한다. sudo 비밀번호를 묻는 서버면 `--skip-migrate-check`

## PostgreSQL 메모리 (1회)

```bash
sudo -u postgres psql -X -p 5433 -v ON_ERROR_STOP=1 -f ops/pg_tuning.sql
pg_lsclusters && sudo pg_ctlcluster 15 main restart
sudo -u postgres psql -X -p 5433 -d drug_rag -f ops/pg_prewarm.sql
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-pillmate.conf && sudo sysctl --system | grep swappiness
sudo swapoff -a && sudo swapon -a    # 이미 나간 스왑 회수 (available > Swap used 일 때만)
free -m
```

| 항목 | 전 | 후 | 이유 |
| --- | --- | --- | --- |
| `shared_buffers` | 160MB | 256MB | 효능 92MB + 허가 부분 77MB 인덱스 = 169MB |
| `effective_cache_size` | 5GB | 1GB | 실제 메모리(3.7GB, 백엔드 2.8GB)에 맞춤. 플래너 추정값 |
| `shared_preload_libraries` | — | `+pg_prewarm` | 재시작 뒤 버퍼 자동 복원 |
| `vm.swappiness` (OS) | 60 | 10 | 빌드·E5 로드로 메모리가 모자랄 때 shared_buffers를 스왑으로 내보내지 않고 파일 캐시를 먼저 버리게 함. 배포 2회 뒤 postgres 공유 메모리 86MB가 스왑에 있었고, 처음 보는 질문이 최대 956ms |

스왑 확인: `sudo awk '/^Swap:/{s+=$2} END{print int(s/1024) " MB"}' /proc/$(pgrep -o -u postgres postgres)/smaps` (postmaster의 공유 메모리 중 스왑으로 나간 양)

## 정기 작업 (cron, postgres)

| 시각 (한국) | 작업 | 로그 |
| --- | --- | --- |
| 매일 03:30 | `backup.sh` → `s3://<버킷>/backup/drug_app/` | `/var/log/postgresql/drug_app_backup.log` |
| 매일 03:50 | `cleanup.sql` (세션·요청·카카오 가입 대기) | `drug_app_cleanup.log` |
| 10분마다 | `reclaim_leases.sql` (drug_app, drug_app_test) | `drug_app_reclaim.log` |

등록·확인: `de/db/app/README.md` 7단계.

## GitHub Actions 자동 배포 — 보류

| 검토 | 내용 |
| --- | --- |
| 보안 그룹 | GitHub 호스트 러너 IP는 수천 개 CIDR이라 22번을 사실상 전체 공개해야 한다 |
| 키 | EC2 키를 Secrets에 두면 docker 그룹(= root 권한) 셸이 CI에 생긴다 |
| 중단 | 배포 중 수 분 멈추므로 문서만 바꾼 PR 머지에도 서비스가 끊긴다 |
| 대안 | 필요해지면 OIDC → IAM 역할 → SSM Run Command(인바운드 포트 없음)로 `ops/deploy_backend.sh` 실행, `paths` 필터로 백엔드 변경만 |
