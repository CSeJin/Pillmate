"""로컬 테스트 계정 스크립트 (#167): 로컬 회원 DB가 아니면 실행하지 않는다."""
import pytest

from backend.dev_seed import check_local


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "postgres"])
def test_local_hosts_allowed(host):
    check_local(host)


@pytest.mark.parametrize("host", ["43.200.194.39", "db.example.com", "", None])
def test_remote_hosts_refused(host):
    with pytest.raises(SystemExit):
        check_local(host)
