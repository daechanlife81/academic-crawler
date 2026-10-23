"""로그인된 Chrome(DevTools 포트)에서 TEXTOM 세션을 빌려온다. 비밀번호는 다루지 않는다."""

import json
import os
from dataclasses import dataclass

import httpx
import websocket

ORIGIN = "https://www.textom.co.kr"


class SessionError(RuntimeError):
    pass


@dataclass
class TextomSession:
    cookies: dict[str, str]
    user_id: str


def _cdp(ws_url: str, method: str, params: dict | None = None) -> dict:
    ws = websocket.create_connection(ws_url, timeout=10, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                if "error" in msg:
                    raise SessionError(f"CDP {method}: {msg['error']}")
                return msg["result"]
    finally:
        ws.close()


def from_cdp(endpoint: str | None = None) -> TextomSession:
    endpoint = endpoint or os.environ.get("TEXTOM_CDP", "http://127.0.0.1:9223")
    try:
        targets = httpx.get(f"{endpoint}/json/list", timeout=5).json()
    except httpx.HTTPError as e:
        raise SessionError(f"Chrome DevTools({endpoint})에 연결할 수 없습니다: {e}") from e

    page = next((t for t in targets if t.get("type") == "page" and t.get("url", "").startswith(ORIGIN)), None)
    if page is None:
        raise SessionError(f"{endpoint} 의 Chrome 에 열린 TEXTOM 탭이 없습니다. 브라우저에서 TEXTOM 에 로그인해 두세요.")

    ws_url = page["webSocketDebuggerUrl"]
    cookies = _cdp(ws_url, "Network.getCookies", {"urls": [ORIGIN]})["cookies"]
    result = _cdp(ws_url, "Runtime.evaluate", {
        "expression": "localStorage.getItem('user_id') || sessionStorage.getItem('user_id') || ''",
        "returnByValue": True,
    })
    user_id = result["result"].get("value") or ""
    if not user_id:
        raise SessionError("TEXTOM 에 로그인되어 있지 않습니다. 브라우저에서 다시 로그인하세요.")
    return TextomSession(cookies={c["name"]: c["value"] for c in cookies}, user_id=user_id)
