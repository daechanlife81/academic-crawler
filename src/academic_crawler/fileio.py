"""파일 잠금과 원자적 쓰기. 웹 서버(스레드)·MCP 서버·CLI 가 같은 파일을 쓰므로 스레드와 프로세스 양쪽을 막아야 한다."""

import fcntl
import os
import tempfile
from contextlib import contextmanager, suppress
from pathlib import Path


@contextmanager
def locked(path: Path):
    """잠금 파일을 열어 배타 잠금을 잡고 블록이 끝나면 푼다. flock 은 열린 파일마다 잠그므로 같은 프로세스의 다른 스레드도 막는다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def write_text_atomic(path: Path, text: str) -> None:
    """같은 폴더의 임시 파일에 쓴 뒤 바꿔치기한다. 읽는 쪽은 반만 쓰인 파일을 보지 않는다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with suppress(FileNotFoundError):
            os.unlink(tmp)
        raise
