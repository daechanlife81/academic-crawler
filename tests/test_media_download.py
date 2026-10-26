import hashlib
import io
import json
import socket
from types import SimpleNamespace

import pytest

from academic_crawler.local import media_download as download


def address(ip="93.184.216.34", port=443):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
    return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr)


class Response(io.BytesIO):
    def __init__(self, data=b"media bytes", *, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Type": "audio/wav", **(headers or {})}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def isclosed(self):
        return self.closed


@pytest.fixture
def transport(monkeypatch):
    responses, requests, resolutions, connections = [], [], [], []

    def resolve(host, port, timeout):
        resolutions.append((host, port, timeout))
        return [address()]

    class Connection:
        def __init__(self, host, port, secure, addresses, deadline):
            self.sock = SimpleNamespace(settimeout=lambda timeout: None)
            self.closed = False
            connections.append(self)
            self.details = (host, port, secure, addresses)

        def request(self, method, target, headers):
            requests.append((method, target, headers))

        def getresponse(self):
            return responses.pop(0)

        def close(self):
            self.closed = True

    monkeypatch.setattr(download, "_resolve", resolve)
    monkeypatch.setattr(download, "_PinnedConnection", Connection)
    return responses, requests, resolutions, connections


def test_download_streams_hashes_atomically_and_only_fixed_headers(tmp_path, transport, monkeypatch):
    responses, requests, resolutions, connections = transport
    destination = tmp_path / "source.bin"
    destination.write_bytes(b"previous bytes")

    class Observed(Response):
        def read(self, count):
            assert destination.read_bytes() == b"previous bytes"
            assert 0 < count <= 65536
            return super().read(count)

    responses.append(Observed(b"audio data", headers={"Content-Length": "10"}))
    progress = []
    result = download.download("https://example.org/audio?signature=secret", destination, progress=progress.append)
    assert destination.read_bytes() == b"audio data"
    assert result == {"source_url": "https://example.org/audio?signature=secret",
                      "final_url": "https://example.org/audio?signature=secret", "bytes": 10,
                      "sha256": hashlib.sha256(b"audio data").hexdigest(), "content_type": "audio/wav"}
    assert requests == [("GET", "/audio?signature=secret", {"Accept-Encoding": "identity", "Connection": "close"})]
    assert len(resolutions) == 1 and all(connection.closed for connection in connections)
    assert progress == [{"stage": "download", "bytes": 10}] and not list(tmp_path.glob(".media-*"))


@pytest.mark.parametrize("url", ["file:///tmp/a", "ftp://example.org/a", "data:audio", "/relative", "https://",
                                 "https://user:secret@example.org/a", "https://example.org:0/a",
                                 "https://example.org:65536/a", "https://example.org:bad/a", "https://example.org/a\nsecret",
                                 "https://example.org/\x7f", "https://exa mple.org/a", "https://example.org\\evil/a",
                                 "https://[fe80::1%eth0]/a", "https://example.org/" + "a" * 2000, None])
def test_bad_urls_fail_before_dns_or_file_access(tmp_path, transport, url):
    with pytest.raises(ValueError) as error:
        download.download(url, tmp_path / "source.bin")
    assert "secret" not in str(error.value) and not transport[2]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "192.168.1.1", "169.254.1.1", "0.0.0.0",
                                "224.0.0.1", "240.0.0.1", "::1", "::", "fc00::1", "fe80::1", "ff02::1",
                                "::ffff:127.0.0.1", "::ffff:10.0.0.1"])
def test_every_dns_address_must_be_public(monkeypatch, ip):
    monkeypatch.setattr(download.socket, "getaddrinfo", lambda *args, **kwargs: [address(), address(ip)])
    with pytest.raises(ValueError, match="공개"):
        download._resolve("example.org", 443, 1)


def test_resolver_accepts_public_ipv4_ipv6_and_mapped_public(monkeypatch):
    values = [address(), address("2606:4700:4700::1111"), address("::ffff:93.184.216.34")]
    monkeypatch.setattr(download.socket, "getaddrinfo", lambda *args, **kwargs: values)
    assert download._resolve("example.org", 443, 1) == [(family, kind, protocol, sockaddr)
                                                        for family, kind, protocol, _, sockaddr in values]


def test_resolver_errors_and_timeout_are_sanitized(monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("signed secret endpoint")

    monkeypatch.setattr(download.socket, "getaddrinfo", broken)
    with pytest.raises(ValueError) as error:
        download._resolve("example.org", 443, 1)
    assert "secret" not in str(error.value)
    monkeypatch.setattr(download.queue.Queue, "get", lambda *args, **kwargs: (_ for _ in ()).throw(download.queue.Empty()))
    with pytest.raises(ValueError, match="시간"):
        download._resolve("example.org", 443, 1)


def test_actual_socket_is_pinned_to_verified_ip_with_original_hostname_tls(monkeypatch):
    sockets, wrapped, dns = [], [], []

    class Socket:
        def __init__(self, family, kind, protocol):
            self.details, self.connected, self.closed = (family, kind, protocol), None, False
            sockets.append(self)

        def settimeout(self, timeout):
            assert 0 < timeout <= 10

        def connect(self, target):
            self.connected = target

        def close(self):
            self.closed = True

    def wrap(sock, server_hostname):
        wrapped.append(server_hostname)
        return sock

    monkeypatch.setattr(download.socket, "socket", Socket)
    monkeypatch.setattr(download.socket, "getaddrinfo", lambda *args: dns.append(args))
    monkeypatch.setattr(download.ssl, "create_default_context", lambda: SimpleNamespace(wrap_socket=wrap))
    verified = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ("93.184.216.34", 443))]
    connection = download._PinnedConnection("original.example", 443, True, verified, download.time.monotonic() + 120)
    connection.connect()
    assert sockets[0].connected == ("93.184.216.34", 443) and wrapped == ["original.example"]
    assert not dns
    connection.close()
    assert sockets[0].closed


def test_relative_redirect_resolves_and_checks_each_host(tmp_path, transport):
    transport[0].extend([Response(status=302, headers={"Location": "../final"}), Response()])
    result = download.download("https://example.org/first/start", tmp_path / "source.bin")
    assert result["final_url"] == "https://example.org/final" and len(transport[2]) == 2
    assert [request[1] for request in transport[1]] == ["/first/start", "/final"]
    assert all(connection.closed for connection in transport[3])


def test_private_redirect_is_rejected_before_connect(tmp_path, transport, monkeypatch):
    transport[0].append(Response(status=302, headers={"Location": "http://127.0.0.1/private?secret=1"}))
    original = download._resolve

    def resolve(host, port, timeout):
        if host == "127.0.0.1":
            raise download._DownloadError("공개 IP가 아닙니다.")
        return original(host, port, timeout)

    monkeypatch.setattr(download, "_resolve", resolve)
    with pytest.raises(ValueError, match="공개") as error:
        download.download("https://example.org/a", tmp_path / "source.bin")
    assert len(transport[3]) == 1 and not list(tmp_path.iterdir()) and "secret" not in str(error.value)


@pytest.mark.parametrize("response", [Response(status=404), Response(status=206),
    Response(headers={"Content-Type": "text/html"}), Response(headers={"Content-Encoding": "gzip"}),
    Response(headers={"Content-Length": "262144001"}), Response(headers={"Content-Length": "-1"}),
    Response(headers={"Content-Length": "5, 5"}), Response(headers={"Content-Length": "10", "Transfer-Encoding": "chunked"}),
    Response(headers={"Transfer-Encoding": "gzip, chunked"}), Response(b"tiny", headers={"Content-Length": "100"}),
    Response(b""), Response(status=302, headers={"Location": "file:///secret"}),
])
def test_bad_responses_preserve_destination_and_remove_partial(tmp_path, transport, response):
    destination = tmp_path / "source.bin"
    destination.write_bytes(b"original")
    transport[0].append(response)
    with pytest.raises(ValueError):
        download.download("https://example.org/a", destination)
    assert destination.read_bytes() == b"original" and not list(tmp_path.glob(".media-*"))
    assert all(connection.closed for connection in transport[3])


def test_chunked_size_limit_and_exact_boundary(tmp_path, transport, monkeypatch):
    monkeypatch.setattr(download, "MAX_BYTES", 10)
    transport[0].append(Response(b"0123456789", headers={"Transfer-Encoding": "chunked"}))
    assert download.download("https://example.org/a", tmp_path / "source.bin")["bytes"] == 10
    transport[0].append(Response(b"01234567890", headers={"Transfer-Encoding": "chunked"}))
    with pytest.raises(ValueError, match="250MiB"):
        download.download("https://example.org/a", tmp_path / "oversized.bin")
    assert not (tmp_path / "oversized.bin").exists() and not list(tmp_path.glob(".media-*"))


def test_redirect_limit_transport_errors_deadline_and_symlink_cleanup(tmp_path, transport, monkeypatch):
    transport[0].extend(Response(status=302, headers={"Location": "/again"}) for _ in range(6))
    with pytest.raises(ValueError, match="리디렉션"):
        download.download("https://example.org/a", tmp_path / "source.bin")
    assert len(transport[3]) == 6

    class Broken(Response):
        def read(self, count):
            raise ValueError("secret?token=private /private/path")

    transport[0].append(Broken())
    with pytest.raises(ValueError) as error:
        download.download("https://example.org/a", tmp_path / "source.bin")
    assert "secret" not in str(error.value) and not list(tmp_path.glob(".media-*"))
    with pytest.raises(ValueError, match="제한 시간"):
        download._remaining(download.time.monotonic() - 1)
    original = tmp_path / "original"
    original.write_bytes(b"original")
    link = tmp_path / "source.bin"
    link.symlink_to(original)
    with pytest.raises(ValueError, match="저장 위치"):
        download.download("https://example.org/a", link)
    assert original.read_bytes() == b"original"
    assert "secret" not in json.dumps([connection.details[:3] for connection in transport[3]])


def test_connection_close_response_retains_verified_transport_for_reads_and_deadline(tmp_path, transport, monkeypatch):
    connection_class = download._PinnedConnection
    original = connection_class.getresponse

    def close_response_connection(self):
        response = original(self)
        self.sock = None  # HTTPConnection does this for HTTP/1.0 and Connection: close.
        return response

    monkeypatch.setattr(connection_class, "getresponse", close_response_connection)
    transport[0].append(Response(b"complete audio"))
    result = download.download("https://example.org/audio", tmp_path / "source.bin")
    assert result["bytes"] == 14 and (tmp_path / "source.bin").read_bytes() == b"complete audio"
    actions = []
    retained = SimpleNamespace(shutdown=lambda how: actions.append("shutdown"), close=lambda: actions.append("close"))
    download._abort(SimpleNamespace(sock=None, _transport=retained))
    assert actions == ["shutdown", "close"]


@pytest.fixture
def real_response_transport(monkeypatch):
    state = {"wire": b"", "sockets": [], "closed_timeout_attempts": 0}

    class ResponseFile(io.BytesIO):
        def __init__(self, owner):
            super().__init__(state["wire"])
            self.owner = owner

        def close(self):
            if not self.closed:
                super().close()
                self.owner.file_open = False
                self.owner.finish_close()

    class Socket:
        def __init__(self, family, kind, protocol):
            self.closed = self.close_requested = self.file_open = False
            state["sockets"].append(self)

        def connect(self, address):
            assert address == ("93.184.216.34", 80)

        def sendall(self, data):
            assert not self.closed

        def makefile(self, mode):
            assert mode == "rb" and not self.closed
            self.file_open = True
            return ResponseFile(self)

        def settimeout(self, timeout):
            if self.closed:
                state["closed_timeout_attempts"] += 1
                raise OSError("closed fake descriptor")
            assert 0 < timeout <= 10

        def shutdown(self, how):
            self.close()

        def close(self):
            self.close_requested = True
            self.finish_close()

        def finish_close(self):
            # Match socket.makefile ownership: Connection.close defers descriptor closure.
            if self.close_requested and not self.file_open:
                self.closed = True

    monkeypatch.setattr(download, "_resolve", lambda host, port, timeout:
                        [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ("93.184.216.34", 80))])
    monkeypatch.setattr(download.socket, "socket", Socket)
    return state


@pytest.mark.parametrize("chunked", [False, True])
def test_real_http_response_completion_closes_socket_without_timeout_after_close(tmp_path, real_response_transport, chunked):
    state = real_response_transport
    content = b"synthetic audio bytes" * 1898 + b"0123456789"
    assert len(content) == 39868
    if chunked:
        headers = b"Transfer-Encoding: chunked\r\n"
        body = f"{len(content):x}\r\n".encode() + content + b"\r\n0\r\n\r\n"
    else:
        headers = f"Content-Length: {len(content)}\r\n".encode()
        body = content
    state["wire"] = b"HTTP/1.1 200 OK\r\nContent-Type: audio/mp3\r\nConnection: close\r\n" + headers + b"\r\n" + body
    destination = tmp_path / "source.bin"
    destination.write_bytes(b"previous complete file")
    progress = []
    result = download.download("http://public.example/audio.mp3", destination, progress=progress.append)
    assert destination.read_bytes() == content
    assert result["bytes"] == len(content) and result["sha256"] == hashlib.sha256(content).hexdigest()
    assert progress[-1] == {"stage": "download", "bytes": len(content)}
    assert len(state["sockets"]) == 1 and state["sockets"][0].closed
    assert state["closed_timeout_attempts"] == 0 and not list(tmp_path.glob(".media-*"))


@pytest.mark.parametrize("chunked", [False, True])
def test_real_http_response_truncation_still_fails_and_preserves_destination(tmp_path, real_response_transport, chunked):
    state = real_response_transport
    content = b"only a partial body"
    if chunked:
        headers = b"Transfer-Encoding: chunked\r\n"
        body = f"{len(content) + 5:x}\r\n".encode() + content
    else:
        headers = f"Content-Length: {len(content) + 5}\r\n".encode()
        body = content
    state["wire"] = b"HTTP/1.1 200 OK\r\nContent-Type: audio/mp3\r\nConnection: close\r\n" + headers + b"\r\n" + body
    destination = tmp_path / "source.bin"
    destination.write_bytes(b"previous complete file")
    with pytest.raises(ValueError):
        download.download("http://public.example/audio.mp3", destination)
    assert destination.read_bytes() == b"previous complete file"
    assert all(sock.closed for sock in state["sockets"])
    assert state["closed_timeout_attempts"] == 0 and not list(tmp_path.glob(".media-*"))


def test_closed_completed_response_still_checks_total_deadline_before_commit(tmp_path, real_response_transport, monkeypatch):
    state = real_response_transport
    state["wire"] = (b"HTTP/1.1 200 OK\r\nContent-Type: audio/mp3\r\nConnection: close\r\n"
                     b"Content-Length: 5\r\n\r\naudio")
    destination = tmp_path / "source.bin"
    destination.write_bytes(b"previous complete file")
    clock = [0.0]
    monkeypatch.setattr(download.time, "monotonic", lambda: clock[0])

    def progress(event):
        clock[0] = 121.0

    with pytest.raises(ValueError, match="제한 시간"):
        download.download("http://public.example/audio.mp3", destination, progress=progress)
    assert destination.read_bytes() == b"previous complete file"
    assert state["sockets"][0].closed and state["closed_timeout_attempts"] == 0
    assert not list(tmp_path.glob(".media-*"))
