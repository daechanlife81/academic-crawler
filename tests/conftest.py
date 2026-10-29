import os
import socket

import pytest

from academic_crawler.local import llm_backend

# web/app.py 의 load_dotenv() 가 상위 폴더의 .env 까지 찾아 진짜 키를 읽어 온다 → 테스트마다 지운다
PAID_KEYS = ("SERPER_API_KEY", "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET", "KAKAO_REST_KEY", "YOUTUBE_API_KEY", "KCI_API_KEY",
             "TYPESAFE_API_KEY", "OPENALEX_API_KEY")
# TEXTOM 계정 기능은 기본으로 숨긴다. mcp_server 가 import 때 도구를 고르므로 테스트 모듈보다 먼저 정한다
os.environ["ACRAWL_TEXTOM"] = "0"
LOOPBACK = {"127.0.0.1", "::1", "localhost", b"127.0.0.1", b"::1", b"localhost", None}


@pytest.fixture(autouse=True)
def no_paid_calls(monkeypatch):
    """유료 API 키를 지우고 바깥 네트워크 연결을 막는다. respx 는 소켓보다 위에서 가로채므로 모의 응답은 그대로 된다."""
    for key in PAID_KEYS:
        monkeypatch.delenv(key, raising=False)
    # Copilot 은 gh 로그인 토큰을 빌려 쓴다 → 테스트에서는 진짜 토큰을 읽지 않는다
    for key in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(llm_backend, "_copilot_token", lambda: None)
    connect, getaddrinfo = socket.socket.connect, socket.getaddrinfo

    def guarded_connect(self, address):
        if isinstance(address, tuple) and address[0] not in LOOPBACK:
            raise RuntimeError(f"테스트에서 외부 네트워크 연결을 막았습니다: {address[0]}")
        return connect(self, address)

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host not in LOOPBACK:
            raise RuntimeError(f"테스트에서 외부 네트워크 연결을 막았습니다: {host}")
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
