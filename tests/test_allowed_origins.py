"""허용 출처 (#167): CORS와 상태 변경 요청 출처 확인이 같은 APP_ALLOWED_ORIGINS 목록을 쓴다."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from backend.services import auth


def req(origin):
    return SimpleNamespace(headers={'origin': origin} if origin else {})


def test_default_includes_new_web_and_old_vite():
    with patch.dict('os.environ', {}, clear=False):
        import os
        os.environ.pop('APP_ALLOWED_ORIGINS', None)
        origins = auth.allowed_origins()
    assert {'http://localhost:3000', 'http://127.0.0.1:3000', 'http://localhost:5173'} <= set(origins)


def test_env_list_is_trimmed():
    with patch.dict('os.environ', {'APP_ALLOWED_ORIGINS': ' https://pillmate-web.vercel.app/ , http://localhost:3000 ,'}):
        assert auth.allowed_origins() == ['https://pillmate-web.vercel.app', 'http://localhost:3000']
        auth.origin_check(req('https://pillmate-web.vercel.app'))
        with pytest.raises(HTTPException) as exc:
            auth.origin_check(req('https://evil.example'))
        assert exc.value.status_code == 403
        with pytest.raises(HTTPException):
            auth.origin_check(req(None))


def test_cors_uses_same_list():
    from fastapi.middleware.cors import CORSMiddleware
    from backend.main import app
    cors = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
    assert cors.kwargs['allow_origins'] == auth.allowed_origins()
    assert cors.kwargs['allow_credentials'] is True
