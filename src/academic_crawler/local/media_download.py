"""공개 IP에 고정 연결하는 직접 미디어 다운로드. 프록시·쿠키·사이트 추출은 없다."""

import hashlib
import http.client
import ipaddress
import os
import queue
import re
import socket
import ssl
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

MAX_BYTES = 250 * 1024 * 1024
TOTAL_TIMEOUT = 120
SOCKET_TIMEOUT = 10


class _DownloadError(ValueError):
    pass


def _url(value):
    if (not isinstance(value, str) or not value or len(value) > 2000
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)):
        raise _DownloadError("직접 다운로드할 HTTP(S) 주소가 필요합니다.")
    try:
        parts = urlsplit(value)
        host = parts.hostname
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if (parts.scheme not in ("http", "https") or not host or parts.username is not None
                or parts.password is not None or parts.port == 0 or "\\" in value or "%" in host):
            raise _DownloadError("url")
        host = host.encode("idna").decode("ascii")
        if len(host) > 253 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:" for c in host):
            raise _DownloadError("host")
        target = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        target.encode("ascii")
    except (ValueError, UnicodeError):
        raise _DownloadError("직접 다운로드할 HTTP(S) 주소 형식이 올바르지 않습니다.") from None
    return host, port, parts.scheme == "https", target


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _DownloadError("미디어 다운로드 제한 시간(120초)을 넘었습니다.")
    return min(SOCKET_TIMEOUT, remaining)


def _resolve(host, port, timeout):
    result = queue.Queue(maxsize=1)

    def resolve():
        try:
            result.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except Exception:  # noqa: BLE001 -- resolver details may contain private hostnames.
            result.put(None)

    threading.Thread(target=resolve, daemon=True).start()
    try:
        addresses = result.get(timeout=timeout)
    except queue.Empty:
        raise _DownloadError("미디어 주소 DNS 확인 시간이 초과되었습니다.") from None
    if not addresses:
        raise _DownloadError("미디어 주소의 공개 IP를 확인할 수 없습니다.")
    checked = []
    for family, kind, protocol, _, address in addresses:
        try:
            ip = ipaddress.ip_address(address[0])
            effective = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip
            if family not in (socket.AF_INET, socket.AF_INET6) or not effective.is_global or effective.is_reserved or effective.is_multicast:
                raise _DownloadError("unsafe")
        except ValueError:
            raise _DownloadError("공개 인터넷 IP의 미디어 주소만 다운로드할 수 있습니다.") from None
        checked.append((family, kind, protocol, address))
    return checked


class _PinnedConnection(http.client.HTTPConnection):
    def __init__(self, host, port, secure, addresses, deadline):
        super().__init__(host, port, timeout=_remaining(deadline))
        self._secure, self._addresses, self._deadline = secure, addresses, deadline

    def connect(self):
        for family, kind, protocol, address in self._addresses:
            connection = socket.socket(family, kind, protocol)
            try:
                connection.settimeout(_remaining(self._deadline))
                connection.connect(address)
                if self._secure:
                    connection.settimeout(_remaining(self._deadline))
                    connection = ssl.create_default_context().wrap_socket(connection, server_hostname=self.host)
                self.sock = connection
                return
            except OSError:
                connection.close()
            except _DownloadError:
                connection.close()
                raise
        raise OSError("public media connection failed")


def _abort(connection):
    transport = getattr(connection, "_transport", connection.sock)
    if transport is not None:
        try:
            transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        transport.close()


def download(url: str, destination: Path, *, progress=None) -> dict:
    """완료한 바이트만 원자적으로 교체한다. 반환 URL은 로컬 출처 기록용이다."""
    _url(url)
    destination = Path(destination)
    if destination.is_symlink() or destination.parent.is_symlink() or not destination.parent.is_dir():
        raise _DownloadError("다운로드 저장 위치가 안전한 전용 폴더여야 합니다.")
    source, current, temporary = url, url, None
    deadline = time.monotonic() + TOTAL_TIMEOUT
    try:
        for redirect in range(6):
            host, port, secure, target = _url(current)
            addresses = _resolve(host, port, _remaining(deadline))
            connection = _PinnedConnection(host, port, secure, addresses, deadline)
            timer = threading.Timer(max(0, deadline - time.monotonic()), _abort, args=(connection,))
            timer.daemon = True
            timer.start()
            response = None
            try:
                connection.request("GET", target, headers={"Accept-Encoding": "identity", "Connection": "close"})
                transport = connection._transport = connection.sock
                transport.settimeout(_remaining(deadline))
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if redirect == 5 or not location:
                        raise _DownloadError("미디어 다운로드 리디렉션 한도를 넘었거나 주소가 없습니다.")
                    current = urljoin(current, location)
                    _url(current)
                    continue
                if response.status != 200:
                    raise _DownloadError("미디어 서버에서 완전한 파일을 받지 못했습니다.")
                content_type = (response.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
                if (not re.fullmatch(r"(?:audio|video)/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}", content_type)
                        and content_type != "application/octet-stream"):
                    raise _DownloadError("직접 오디오·비디오 파일 MIME 형식만 지원합니다.")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise _DownloadError("압축된 HTTP 미디어 응답은 지원하지 않습니다.")
                length = response.getheader("Content-Length")
                encoding = response.getheader("Transfer-Encoding")
                if encoding and (encoding.lower().strip() != "chunked" or length is not None):
                    raise _DownloadError("HTTP 미디어 길이 형식이 올바르지 않습니다.")
                if length is not None:
                    if not length.isascii() or not length.isdecimal() or len(length) > 12:
                        raise _DownloadError("HTTP 미디어 길이 형식이 올바르지 않습니다.")
                    length = int(length)
                    if length > MAX_BYTES:
                        raise _DownloadError("미디어 파일은 250MiB 이하여야 합니다.")
                checksum, count = hashlib.sha256(), 0
                with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".media-", delete=False) as stream:
                    temporary = Path(stream.name)
                    while not response.isclosed():
                        transport.settimeout(_remaining(deadline))
                        chunk = response.read(min(65_536, MAX_BYTES + 1 - count))
                        _remaining(deadline)
                        if not chunk:
                            break
                        count += len(chunk)
                        if count > MAX_BYTES:
                            raise _DownloadError("미디어 파일은 250MiB 이하여야 합니다.")
                        checksum.update(chunk)
                        stream.write(chunk)
                        if progress:
                            progress({"stage": "download", "bytes": count})
                    _remaining(deadline)
                    if not count or (length is not None and length != count):
                        raise _DownloadError("미디어 파일이 비어 있거나 일부만 다운로드되었습니다.")
                os.replace(temporary, destination)
                return {"source_url": source, "final_url": current, "bytes": count,
                        "sha256": checksum.hexdigest(), "content_type": content_type}
            finally:
                timer.cancel()
                if response is not None:
                    response.close()
                connection.close()
    except _DownloadError:
        raise
    except Exception:  # noqa: BLE001 -- transport exceptions can expose signed URLs and paths.
        raise _DownloadError("미디어 다운로드에 실패했습니다. 공개 파일 주소·연결·저장 공간을 확인하세요.") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                raise _DownloadError("다운로드 임시 파일을 정리할 수 없습니다. 저장 권한을 확인하세요.") from None
