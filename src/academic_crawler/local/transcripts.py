"""UTF-8 SRT/WebVTT 바이트를 시간 정보가 있는 로컬 문서로 바꾼다."""

import hashlib
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from .refine import clean_text

MAX_BYTES = 2 * 1024 * 1024
MAX_CUES = 5000


def _error(cue: int, line: int, reason: str) -> ValueError:
    return ValueError(f"자막 {cue}번, {line}행: {reason}")


def _timestamp(value: str, format: str, cue: int, line: int) -> int:
    pattern = r"([0-9]{2,}):([0-9]{2}):([0-9]{2}),([0-9]{3})" if format == "srt" else \
        r"(?:([0-9]{2,}):)?([0-9]{2}):([0-9]{2})\.([0-9]{3})"
    match = re.fullmatch(pattern, value)
    if not match:
        raise _error(cue, line, "시간 형식이 올바르지 않습니다.")
    try:
        hours, minutes, seconds, millis = (int(part or 0) for part in match.groups())
    except ValueError:
        raise _error(cue, line, "시간 형식이 올바르지 않습니다.") from None
    if minutes > 59 or seconds > 59:
        raise _error(cue, line, "시간 범위가 올바르지 않습니다.")
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def _reference(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("media_url: HTTP(S) 주소가 필요합니다.")  # noqa: TRY004 - 공개 입력 오류는 ValueError로 통일한다.
    value = value.strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0
    except ValueError:
        valid = False
    if not valid or any(character.isspace() or ord(character) < 32 for character in value):
        raise ValueError("media_url: HTTP(S) 주소가 필요합니다.")
    return value


def parse(data: bytes, filename: str, *, name: str = "", media_url: str = "") -> dict:
    if not isinstance(data, bytes):
        raise ValueError("자막 파일 바이트가 필요합니다.")  # noqa: TRY004 - 공개 입력 오류는 ValueError로 통일한다.
    if len(data) > MAX_BYTES:
        raise ValueError("자막 파일은 2MiB 이하여야 합니다.")
    if not isinstance(filename, str) or not filename or not isinstance(name, str):
        raise ValueError("파일명과 미디어 제목은 문자열이어야 합니다.")
    filename = PurePosixPath(filename.replace("\\", "/")).name
    format = PurePosixPath(filename).suffix.lower().removeprefix(".")
    if format not in ("srt", "vtt"):
        raise ValueError("SRT 또는 WebVTT(.srt/.vtt) 파일만 지원합니다.")
    media_url = _reference(media_url)
    media_title = name.strip() or PurePosixPath(filename).stem
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("UTF-8 자막 파일만 지원합니다.") from None
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    position, notices = 0, []
    if format == "vtt":
        if not re.fullmatch(r"WEBVTT(?:[ \t][^\n]*)?", lines[0]) or "-->" in lines[0]:
            raise _error(1, 1, "WebVTT 헤더가 필요합니다.")
        position = 1
        while position < len(lines) and lines[position].strip():
            if "-->" in lines[position]:
                raise _error(1, position + 1, "헤더 뒤 빈 줄이 필요합니다.")
            position += 1
        notices.append("WebVTT는 텍스트와 시간만 가져옵니다. 헤더·NOTE/STYLE/REGION 블록과 표시 설정은 검색하지 않습니다.")

    digest = hashlib.sha256(data).hexdigest()
    documents = []
    while position < len(lines):
        if not lines[position].strip():
            position += 1
            continue
        start = position
        while position < len(lines) and lines[position].strip():
            position += 1
        block = lines[start:position]
        if format == "vtt" and (re.fullmatch(r"NOTE(?:[ \t].*)?", block[0]) or block[0] in ("STYLE", "REGION")):
            continue
        ordinal = len(documents) + 1
        if ordinal > MAX_CUES:
            raise ValueError("자막은 5,000개 이하여야 합니다.")
        timing = 0 if "-->" in block[0] else 1
        cue_id = str(ordinal) if timing == 0 else block[0]
        if timing and format == "srt" and not re.fullmatch(r"[0-9]+", cue_id):
            raise _error(ordinal, start + 1, "SRT 자막 번호가 올바르지 않습니다.")
        if timing >= len(block):
            raise _error(ordinal, start + 1, "시간 줄이 필요합니다.")
        match = re.fullmatch(r"([^ \t]+)[ \t]+-->[ \t]+([^ \t]+)(?:[ \t]+(.*))?", block[timing])
        if not match or (format == "srt" and match.group(3)):
            raise _error(ordinal, start + timing + 1, "시간 줄이 올바르지 않습니다.")
        start_ms = _timestamp(match.group(1), format, ordinal, start + timing + 1)
        end_ms = _timestamp(match.group(2), format, ordinal, start + timing + 1)
        if end_ms <= start_ms:
            raise _error(ordinal, start + timing + 1, "종료 시간은 시작 시간보다 커야 합니다.")
        for offset, payload in enumerate(block[timing + 1:], timing + 1):
            if "-->" in payload:
                raise _error(ordinal, start + offset + 1, "자막 사이 빈 줄이 필요합니다.")
        content = clean_text("\n".join(block[timing + 1:]))
        if not content:
            raise _error(ordinal, start + timing + 1, "자막 본문이 필요합니다.")
        documents.append({"source": "media:subtitle", "kind": "transcript", "title": "", "content": content,
                          "url": media_url, "date": "", "platform_id": f"{digest}:{ordinal}",
                          "parent_title": media_title, **({"parent_url": media_url} if media_url else {}),
                          "cue_id": cue_id, "start_ms": start_ms, "end_ms": end_ms})
    if not documents:
        raise ValueError("사용할 수 있는 자막이 없습니다.")
    return {"documents": documents,
            "info": {"kind": "transcript", "filename": filename, "file_sha256": digest, "format": format,
                     "cue_count": len(documents), "media_url": media_url, "media_title": media_title},
            "notice": notices}
