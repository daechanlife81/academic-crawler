"""서버 소유 미디어의 제한된 로컬 음성 인식·프레임 문자 인식."""

import hashlib
import json
import math
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import threading
import time
import wave
from contextlib import contextmanager, suppress
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit

from . import models
from .transcripts import _reference

MAX_BYTES = 250 * 1024 * 1024
MAX_DURATION_MS = 1_800_000
MAX_FRAMES = 30
MAX_SEGMENTS = 5000
MAX_TEXT = 200_000
MAX_PCM_BYTES = 16_000 * 2 * 1800 + 4096
MAX_FRAME_BYTES = 8 * 1024 * 1024
DEMUXERS = "mov,matroska,wav,flac,mp3,ogg,aac"
_FORMATS = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2", "matroska", "webm", "wav", "flac", "mp3", "ogg", "aac"}
_LOCK = threading.Lock()
_WHISPER = None


class _MediaError(ValueError):
    pass


@contextmanager
def _temporary(work_dir, prefix):
    temporary = tempfile.TemporaryDirectory(prefix=prefix, dir=work_dir)
    try:
        yield temporary.name
    except BaseException:
        with suppress(OSError):
            temporary.cleanup()
        raise
    else:
        temporary.cleanup()


def _tool(name):
    executable = shutil.which(name)
    if not executable:
        raise _MediaError(f"{name} 실행 파일이 없습니다. 설치 후 다시 실행하세요.")
    return executable


def _run(args, *, timeout=30, max_output=65_536):
    """네이티브 출력은 파일로 받고 메모리·출력 크기·실행 시간을 제한한다."""
    process = None
    try:
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                                       shell=False)
            deadline = time.monotonic() + timeout
            while True:
                if os.fstat(output.fileno()).st_size > max_output:
                    raise _MediaError("미디어 처리 출력 한도를 넘었습니다.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _MediaError("미디어 처리 제한 시간을 넘었습니다.")
                try:
                    code = process.wait(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if code:
                raise _MediaError("미디어 처리 도구가 파일을 처리하지 못했습니다.")
            output.seek(0)
            data = output.read(max_output + 1)
            if len(data) > max_output:
                raise _MediaError("미디어 처리 출력 한도를 넘었습니다.")
            return data
    except OSError:
        raise _MediaError("미디어 처리 도구를 실행할 수 없습니다.") from None
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()


def runtime_status() -> dict:
    result = {}
    for name in ("ffmpeg", "ffprobe", "tesseract"):
        version = None
        if shutil.which(name):
            try:
                output = _run([_tool(name), "--version" if name == "tesseract" else "-version"],
                              timeout=5, max_output=16_384).decode("ascii", errors="replace")
                match = re.match(rf"{name} (?:version )?([0-9A-Za-z.+_-]{{1,60}})(?:\s|$)", output)
                if match:
                    version = match.group(1)
            except ValueError:
                pass
        result[name] = {"ready": version is not None, "version": version}
    return result


def _file(path):
    path = Path(path)
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
            raise _MediaError("미디어는 비어 있지 않은 일반 파일이며 250MiB 이하여야 합니다.")
    except OSError:
        raise _MediaError("미디어 원본 파일을 읽을 수 없습니다.") from None
    return path


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise _MediaError("미디어 수치 정보가 올바르지 않습니다.")
    try:
        number = float(value)
        if not math.isfinite(number):
            raise _MediaError("nonfinite")
        return number
    except (ValueError, OverflowError):
        raise _MediaError("미디어 수치 정보가 유한한 값이어야 합니다.") from None


def _integer(value, minimum, maximum):
    number = _number(value)
    if not number.is_integer() or not minimum <= number <= maximum:
        raise _MediaError("미디어 수치 정보가 허용 범위를 벗어났습니다.")
    return int(number)


def _input_args(path):
    return ["-protocol_whitelist", "file,pipe", "-format_whitelist", DEMUXERS,
            "-probesize", "5000000", "-analyzeduration", "10000000", "-i", str(path)]


def probe(path: Path) -> dict:
    path = _file(path)
    output = _run([_tool("ffprobe"), "-v", "error", "-max_alloc", "67108864", *_input_args(path),
                   "-show_entries", "format=format_name,duration:stream=codec_type,width,height,channels,sample_rate",
                   "-of", "json"])
    try:
        value = json.loads(output)
        streams, format = value["streams"], value["format"]
        names = format["format_name"].split(",")
        if not names or not set(names).issubset(_FORMATS):
            raise _MediaError("지원하지 않는 미디어 컨테이너입니다.")
        duration = _number(format["duration"])
        if not 0 < duration <= MAX_DURATION_MS / 1000:
            raise _MediaError("미디어 길이는 0초 초과 30분 이하여야 합니다.")
        duration_ms = round(duration * 1000)
        if duration_ms < 1 or not isinstance(streams, list) or not 1 <= len(streams) <= 16:
            raise _MediaError("미디어 길이·스트림 개수가 허용 범위를 벗어났습니다.")
        result = {"duration_ms": duration_ms, "format": names[0], "has_audio": False, "has_video": False}
        for stream in streams:
            if stream["codec_type"] == "video":
                width, height = (_integer(stream[key], 1, 8192) for key in ("width", "height"))
                if width * height > 32_000_000:
                    raise _MediaError("미디어 영상 픽셀 한도(32M)를 넘었습니다.")
                result.setdefault("video", {"width": width, "height": height})
                result["has_video"] = True
            elif stream["codec_type"] == "audio":
                channels = _integer(stream["channels"], 1, 8)
                rate = _integer(stream["sample_rate"], 1, 192_000)
                result.setdefault("audio", {"channels": channels, "sample_rate": rate})
                result["has_audio"] = True
        if not result["has_audio"] and not result["has_video"]:
            raise _MediaError("오디오 또는 비디오 스트림이 필요합니다.")
        return result
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError):
        raise _MediaError("미디어 검사 결과를 읽을 수 없습니다.") from None


def _prepare(path, work_dir, name, media_url):
    if (not isinstance(name, str) or len(name) > 500 or any(ord(c) < 32 for c in name)):
        raise _MediaError("미디어 제목은 제어 문자가 없는 500자 이하 문자열이어야 합니다.")
    if not isinstance(media_url, str) or len(media_url) > 2000:
        raise _MediaError("media_url: 2,000자 이하 HTTP(S) 참조 주소가 필요합니다.")
    reference = _reference(media_url)
    if reference:
        parts = urlsplit(reference)
        if parts.username is not None or parts.password is not None or "\\" in reference or "\x7f" in reference:
            raise _MediaError("media_url: 인증 정보 없는 HTTP(S) 참조 주소가 필요합니다.")
    path, work_dir = _file(path), Path(work_dir)
    try:
        if work_dir.is_symlink() or not work_dir.is_dir():
            raise _MediaError("미디어 작업 폴더는 전용 일반 폴더여야 합니다.")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        raise _MediaError("미디어 원본·작업 폴더를 읽을 수 없습니다.") from None
    return path, work_dir, name.strip(), reference, digest, probe(path)


def _versions():
    import numpy as np

    result = {"numpy": np.__version__}
    for distribution in ("faster-whisper", "ctranslate2", "onnxruntime"):
        try:
            result[distribution] = metadata.version(distribution)
        except metadata.PackageNotFoundError:
            result[distribution] = None
    return result


def _whisper():
    global _WHISPER
    snapshot = models.path("whisper")
    if _WHISPER is None:
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise _MediaError(f"음성 인식 실행 도구가 없습니다. {models.INSTALL_HINT}로 설치하세요.") from None
        _WHISPER = WhisperModel(str(snapshot), device="cpu", compute_type="int8", cpu_threads=4,
                                num_workers=1, local_files_only=True)
    return _WHISPER


def _pcm(path, duration_ms):
    import numpy as np

    try:
        if path.is_symlink() or path.stat().st_size >= MAX_PCM_BYTES:
            raise _MediaError("변환된 오디오 크기 한도를 넘었습니다.")
        with wave.open(str(path), "rb") as stream:
            count = stream.getnframes()
            if (stream.getnchannels() != 1 or stream.getsampwidth() != 2 or stream.getframerate() != 16_000
                    or stream.getcomptype() != "NONE" or count < 1):
                raise _MediaError("변환된 오디오는 제한된 mono 16kHz PCM s16le 형식이어야 합니다.")
            if count > MAX_DURATION_MS * 16 or abs(count - duration_ms * 16) > 16_000:
                raise _MediaError("변환된 오디오 길이가 30분 한도 또는 검사 길이와의 허용 차이(1초)를 벗어났습니다.")
            data = stream.readframes(count)
            if len(data) != count * 2:
                raise _MediaError("변환된 오디오가 불완전합니다.")
        return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    except (wave.Error, EOFError, OSError):
        raise _MediaError("변환된 PCM 오디오를 읽을 수 없습니다.") from None


def transcribe(path: Path, *, work_dir: Path, name: str = "", media_url: str = "",
               language: str | None = None, progress=None) -> dict:
    try:
        return _transcribe(path, work_dir=work_dir, name=name, media_url=media_url, language=language, progress=progress)
    except _MediaError:
        raise
    except Exception:  # noqa: BLE001 -- preparation, native runtime and cleanup can expose local paths.
        raise _MediaError("로컬 음성 인식에 실패했습니다. 모델 준비·실행 도구·미디어를 확인하세요.") from None


def _transcribe(path, *, work_dir, name, media_url, language, progress):
    if language not in (None, "auto", "ko", "en"):
        raise _MediaError("음성 인식 언어는 auto/ko/en 중 하나여야 합니다.")
    language = None if language in (None, "auto") else language
    path, work_dir, title, reference, digest, details = _prepare(path, work_dir, name, media_url)
    if not details["has_audio"]:
        raise _MediaError("음성 인식에는 오디오 스트림이 필요합니다.")
    settings = {"device": "cpu", "compute_type": "int8", "cpu_threads": 4, "num_workers": 1,
                "language": language or "auto", "beam_size": 5, "vad_filter": True,
                "condition_on_previous_text": False, "sample_rate": 16_000, "channels": 1, "pcm": "s16le",
                "endpoint_tolerance_ms": 1, "duration_tolerance_ms": 1000}
    documents, count, clamped, characters = [], 0, False, 0
    with _temporary(work_dir, ".asr-") as temporary:
        pcm = Path(temporary) / "audio.wav"
        if progress:
            progress({"stage": "decode"})
        _run([_tool("ffmpeg"), "-nostdin", "-v", "error", "-max_alloc", "67108864", *_input_args(path),
              "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
              "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", "-fs", str(MAX_PCM_BYTES),
              "-n", str(pcm)], timeout=120)
        audio = _pcm(pcm, details["duration_ms"])
        decoded_duration_ms = len(audio) / 16
        try:
            with _LOCK:
                segments, detected = _whisper().transcribe(audio, language=language, beam_size=5, vad_filter=True,
                                                           condition_on_previous_text=False)
                detected_language = detected.language
                if detected_language is not None and (not isinstance(detected_language, str)
                        or not re.fullmatch(r"[a-z]{2,3}", detected_language)):
                    raise _MediaError("음성 인식 감지 언어 형식이 올바르지 않습니다.")
                try:
                    for count, segment in enumerate(segments, 1):
                        if count > MAX_SEGMENTS:
                            raise _MediaError("음성 인식 구간은 5,000개 이하여야 합니다.")
                        start, end = _number(segment.start), _number(segment.end)
                        if not 0 <= start < end or end * 1000 > decoded_duration_ms + 1:
                            raise _MediaError("음성 인식 구간 시간이 미디어 범위를 벗어났습니다.")
                        start_ms, end_ms = round(start * 1000), round(end * 1000)
                        if end_ms > decoded_duration_ms:
                            end_ms, clamped = math.floor(decoded_duration_ms), True
                        if end_ms <= start_ms:
                            raise _MediaError("음성 인식 구간의 밀리초 범위가 올바르지 않습니다.")
                        text = segment.text
                        if not isinstance(text, str) or "\x00" in text or len(text) > 20_000:
                            raise _MediaError("음성 인식 구간 텍스트 한도를 넘었습니다.")
                        text = text.strip()
                        characters += len(text)
                        if characters > 1_000_000:
                            raise _MediaError("음성 인식 전체 텍스트 한도를 넘었습니다.")
                        if text:
                            identifier = f"{digest}:{count}"
                            documents.append({"source": "media:asr", "kind": "transcript", "title": "", "content": text,
                                              "url": reference, "date": "", "platform_id": identifier, "cue_id": identifier,
                                              "parent_title": title, **({"parent_url": reference} if reference else {}),
                                              "media_sha256": digest, "start_ms": start_ms, "end_ms": end_ms})
                        if progress:
                            progress({"stage": "transcribe", "segments": count})
                finally:
                    close = getattr(segments, "close", None)
                    if close is not None:
                        close()
        except _MediaError:
            raise
        except Exception:  # noqa: BLE001 -- runtime exceptions may expose local paths.
            raise _MediaError("로컬 음성 인식에 실패했습니다. 모델 준비·실행 도구·미디어를 확인하세요.") from None
    spec = models.MODEL_SPECS["whisper"]
    return {"documents": documents,
            "info": {"kind": "transcript", "media_sha256": digest, "media_title": title, "media_url": reference,
                     "probe": details, "decoded_duration_ms": decoded_duration_ms,
                     "segment_count": count, "cue_count": len(documents),
                     "detected_language": detected_language, "endpoint_clamped": clamped,
                     "model": {"repo": spec["repo"], "revision": spec["revision"]}, "settings": settings,
                     "runtime_versions": _versions(), "runtime": runtime_status()},
            "notice": ["자동 음성 인식에는 오인식이 있을 수 있으며 화자를 추정하지 않습니다."] +
                      ([] if documents else ["인식된 음성 텍스트가 없습니다. 데이터셋을 만들지 않습니다."])}


def _png(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FRAME_BYTES:
        raise _MediaError("추출 프레임 크기 한도를 넘었습니다.")
    with path.open("rb") as stream:
        header = stream.read(24)
        if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            raise _MediaError("추출된 PNG 프레임이 올바르지 않습니다.")
        width, height = struct.unpack(">II", header[16:24])
        if not 1 <= width <= 1280 or not 1 <= height <= 1280:
            raise _MediaError("프레임은 긴 변 1280px 이하여야 합니다.")
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return width, height, digest


def _ocr(data, width, height):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _MediaError("OCR 출력은 UTF-8이어야 합니다.") from None
    rows = text.splitlines()
    header = ["level", "page_num", "block_num", "par_num", "line_num", "word_num", "left", "top", "width", "height", "conf", "text"]
    if not rows or rows[0].split("\t") != header or len(rows) > 20_001:
        raise _MediaError("OCR TSV 헤더·행 한도가 올바르지 않습니다.")
    words, lines, characters = [], {}, 0
    for row in rows[1:]:
        fields = row.split("\t")
        if len(fields) != 12:
            raise _MediaError("OCR TSV 행 형식이 올바르지 않습니다.")
        numbers = [_integer(value, 0, 10_000_000) for value in fields[:10]]
        level, page, block, paragraph, line, _, x, y, w, h = numbers
        confidence = _number(fields[10])
        literal = fields[11]
        if (not 1 <= level <= 5 or not -1 <= confidence <= 100 or x + w > width or y + h > height
                or len(literal) > 2000 or any(ord(c) < 32 or ord(c) == 127 for c in literal)):
            raise _MediaError("OCR 단어 좌표·점수·텍스트가 허용 범위를 벗어났습니다.")
        if level != 5 or confidence < 0 or not literal.strip():
            continue
        if not w or not h:
            raise _MediaError("OCR 단어 상자는 넓이·높이가 양수여야 합니다.")
        characters += len(literal)
        if characters > MAX_TEXT:
            raise _MediaError("OCR 프레임 텍스트 한도를 넘었습니다.")
        words.append({"text": literal, "x": x, "y": y, "width": w, "height": h, "confidence": confidence})
        lines.setdefault((page, block, paragraph, line), []).append(literal)
    content = "\n".join(" ".join(words) for words in lines.values())
    confidence = sum(word["confidence"] for word in words) / len(words) if words else None
    return content, words, confidence


def frames(path: Path, *, work_dir: Path, name: str = "", media_url: str = "", max_frames: int = 10,
           progress=None) -> dict:
    if type(max_frames) is not int or not 1 <= max_frames <= MAX_FRAMES:
        raise _MediaError("프레임 수는 1~30 정수여야 합니다.")
    path, work_dir, title, reference, digest, details = _prepare(path, work_dir, name, media_url)
    if not details["has_video"]:
        raise _MediaError("프레임 문자 인식에는 비디오 스트림이 필요합니다.")
    tessdata, executable = models.path("ocr"), _tool("tesseract")
    extracted, documents, created = [], [], []
    count = min(max_frames, details["duration_ms"])
    try:
        with _temporary(work_dir, ".ocr-") as temporary:
            for offset in range(count):
                index, time_ms = offset + 1, details["duration_ms"] * offset // count
                filename = f"frame-{index:03}.png"
                output, final = Path(temporary) / filename, work_dir / filename
                if final.exists() or final.is_symlink():
                    raise _MediaError("프레임 작업 폴더에 같은 이름의 파일이 있습니다.")
                _run([_tool("ffmpeg"), "-nostdin", "-v", "error", "-max_alloc", "67108864",
                      "-ss", str(time_ms / 1000), *_input_args(path), "-map", "0:v:0", "-an", "-sn", "-dn",
                      "-frames:v", "1", "-vf", "scale=w='min(1280,iw)':h='min(1280,ih)':force_original_aspect_ratio=decrease",
                      "-c:v", "png", "-f", "image2", "-fs", str(MAX_FRAME_BYTES), "-n", str(output)], timeout=30)
                width, height, frame_sha = _png(output)
                data = _run([executable, str(output), "stdout", "--tessdata-dir", str(tessdata),
                             "-l", "kor+eng", "--oem", "1", "-c", "tessedit_create_tsv=1"],
                            timeout=30, max_output=2 * 1024 * 1024)
                content, words, confidence = _ocr(data, width, height)
                os.replace(output, final)
                created.append(final)
                extracted.append({"index": index, "time_ms": time_ms, "filename": filename, "sha256": frame_sha,
                                  "width": width, "height": height, "text": content, "words": words,
                                  "confidence": confidence})
                if content:
                    documents.append({"source": "media:ocr", "kind": "visual_text", "title": "", "content": content,
                                      "url": reference, "date": "", "parent_title": title,
                                      **({"parent_url": reference} if reference else {}),
                                      "platform_id": f"{digest}:frame:{index}", "media_sha256": digest,
                                      "frame_index": index, "time_ms": time_ms, "frame_sha256": frame_sha})
                if progress:
                    progress({"stage": "frames", "frame": index, "total": count})
    except Exception as error:
        for output in created:
            with suppress(OSError):
                output.unlink(missing_ok=True)
        if isinstance(error, _MediaError):
            raise
        raise _MediaError("프레임 문자 인식에 실패했습니다. 모델·실행 도구·저장 공간을 확인하세요.") from None
    spec = models.MODEL_SPECS["ocr"]
    return {"documents": documents, "frames": extracted,
            "info": {"kind": "visual_text", "media_sha256": digest, "media_title": title, "media_url": reference,
                     "probe": details, "frame_count": count, "document_count": len(documents),
                     "model": {"repo": spec["repo"], "revision": spec["revision"]},
                     "settings": {"sampling": "uniform_start_inclusive_end_exclusive", "max_frames": max_frames,
                                  "longest_edge": 1280, "languages": "kor+eng", "oem": 1, "tessedit_create_tsv": True},
                     "runtime": runtime_status(), "confidence_kind": "ocr_engine_word_mean"},
            "notice": ["일부 시점의 문자만 인식합니다. 프레임 사이의 사건·사람·장면을 추정하지 않습니다.",
                       "OCR 점수는 엔진의 단어 점수이며 정확성 확률이 아닙니다."] +
                      ([] if documents else ["표본 프레임에서 인식된 문자가 없습니다. 빈 프레임은 보존합니다."])}
