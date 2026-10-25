import hashlib
import json
import struct
import subprocess
import sys
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from academic_crawler.local import media

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
WORD = "5\t1\t1\t1\t1\t1\t1\t2\t20\t10\t89.5\t<친구> & 자료\n"


def write_wave(path, *, channels=1, rate=16000, width=2, count=16000):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(channels)
        stream.setsampwidth(width)
        stream.setframerate(rate)
        stream.writeframes(b"\0" * (count * channels * width))


def probe_data(**overrides):
    return {"format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "2.000"},
            "streams": [{"codec_type": "video", "width": 1920, "height": 1080},
                        {"codec_type": "audio", "channels": 2, "sample_rate": "48000"}], **overrides}


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source.bin"
    path.write_bytes(b"fake owned media bytes")
    work = tmp_path / "work"
    work.mkdir()
    return path, work


@pytest.fixture
def native(monkeypatch):
    calls = []
    state = {"probe": probe_data(), "tsv": (HEADER + WORD).encode(),
             "segments": [SimpleNamespace(start=0, end=1.5, text=" <친구> & 안녕 ")], "pcm_count": 32000}

    def run(args, **kwargs):
        calls.append((args, kwargs))
        if "-show_entries" in args:
            return json.dumps(state["probe"]).encode()
        if args[0].endswith("ffmpeg"):
            output = Path(args[-1])
            if output.suffix == ".wav":
                write_wave(output, count=state["pcm_count"])
            else:
                output.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1280, 720) + b"fake")
            return b""
        if args[0].endswith("tesseract"):
            return state["tsv"]
        raise AssertionError(args)

    monkeypatch.setattr(media, "_run", run)
    monkeypatch.setattr(media.shutil, "which", lambda name: f"/native/{name}")
    monkeypatch.setattr(media.models, "path", lambda key: Path("/fake/owned/model"))
    monkeypatch.setattr(media, "runtime_status", lambda: {"ffmpeg": {"ready": True, "version": "8.0"}})
    monkeypatch.setattr(media, "_whisper", lambda: SimpleNamespace(transcribe=lambda audio, **kwargs:
                        (iter(state["segments"]), SimpleNamespace(language="ko"))))
    return calls, state


def test_probe_sanitized_shape_and_whitelists(source, native):
    path, _ = source
    calls, _ = native
    assert media.probe(path) == {"duration_ms": 2000, "format": "mov", "has_audio": True, "has_video": True,
                                 "audio": {"channels": 2, "sample_rate": 48000},
                                 "video": {"width": 1920, "height": 1080}}
    args, kwargs = calls[0]
    assert args[args.index("-protocol_whitelist") + 1] == "file,pipe"
    assert args[args.index("-format_whitelist") + 1] == media.DEMUXERS
    assert "tags" not in " ".join(args) and kwargs == {}


@pytest.mark.parametrize("data", [
    probe_data(format={"format_name": "hls", "duration": "2"}),
    probe_data(format={"format_name": "wav", "duration": "nan"}),
    probe_data(format={"format_name": "wav", "duration": "inf"}),
    probe_data(format={"format_name": "wav", "duration": "1800.001"}),
    probe_data(format={"format_name": "wav", "duration": "0"}),
    probe_data(streams=[]), probe_data(streams=[{"codec_type": "subtitle"}]),
    probe_data(streams=[{"codec_type": "audio", "channels": 9, "sample_rate": 16000}]),
    probe_data(streams=[{"codec_type": "audio", "channels": True, "sample_rate": 16000}]),
    probe_data(streams=[{"codec_type": "audio", "channels": 1, "sample_rate": 192001}]),
    probe_data(streams=[{"codec_type": "video", "width": 8193, "height": 1}]),
    probe_data(streams=[{"codec_type": "video", "width": 8192, "height": 8192}]),
    probe_data(streams=[{"codec_type": "audio", "channels": 1, "sample_rate": 1}] * 17),
    {"format": {}, "streams": []}, [],
])
def test_probe_rejects_bounds_before_decode_or_model(source, native, data):
    calls, state = native
    state["probe"] = data
    with pytest.raises(ValueError):
        media.transcribe(source[0], work_dir=source[1])
    assert len(calls) == 1


def test_files_and_workdir_symlinks_empty_and_bytes_rejected_before_native(source, native, monkeypatch):
    path, work = source
    calls, _ = native
    link = work / "linked.bin"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        media.probe(link)
    monkeypatch.setattr(media, "MAX_BYTES", path.stat().st_size - 1)
    with pytest.raises(ValueError):
        media.probe(path)
    monkeypatch.setattr(media, "MAX_BYTES", 250 * 1024 * 1024)
    worklink = work.parent / "worklink"
    worklink.symlink_to(work, target_is_directory=True)
    with pytest.raises(ValueError):
        media.transcribe(path, work_dir=worklink)
    path.write_bytes(b"")
    with pytest.raises(ValueError):
        media.probe(path)
    assert not calls


def test_asr_exact_pcm_array_settings_timing_provenance_and_cleanup(source, native, monkeypatch):
    path, work = source
    calls, state = native
    seen = []

    def transcribe(audio, **kwargs):
        assert isinstance(audio, np.ndarray) and audio.dtype == np.float32 and audio.shape == (32000,)
        assert np.isfinite(audio).all() and np.max(np.abs(audio)) <= 1
        seen.append(kwargs)
        return iter(state["segments"]), SimpleNamespace(language="ko")

    monkeypatch.setattr(media, "_whisper", lambda: SimpleNamespace(transcribe=transcribe))
    result = media.transcribe(path, work_dir=work, name=" 강의 ", media_url="https://example.org/v", language="ko")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    row, = result["documents"]
    assert row == {"source": "media:asr", "kind": "transcript", "title": "", "content": "<친구> & 안녕",
                   "url": "https://example.org/v", "date": "", "platform_id": f"{digest}:1",
                   "cue_id": f"{digest}:1", "parent_title": "강의", "parent_url": "https://example.org/v",
                   "media_sha256": digest, "start_ms": 0, "end_ms": 1500}
    assert seen == [{"language": "ko", "beam_size": 5, "vad_filter": True, "condition_on_previous_text": False}]
    info = result["info"]
    assert info["detected_language"] == "ko" and info["settings"]["pcm"] == "s16le"
    assert info["model"]["revision"] == media.models.MODEL_SPECS["whisper"]["revision"]
    assert {"numpy", "faster-whisper", "ctranslate2", "onnxruntime"} == set(info["runtime_versions"])
    assert not list(work.iterdir()) and str(work) not in json.dumps(result, ensure_ascii=False)
    args = calls[1][0]
    assert "-nostdin" in args and args[args.index("-c:a") + 1] == "pcm_s16le"
    assert calls[1][1]["timeout"] == 120
    assert "-t" not in args and args[args.index("-map_metadata") + 1] == "-1"
    assert args[args.index("-fs") + 1] == str(media.MAX_PCM_BYTES)
    assert info["decoded_duration_ms"] == 2000 and info["probe"]["duration_ms"] == 2000


@pytest.mark.parametrize("language", ["ja", "", False, 1, ["ko"]])
def test_unsupported_asr_languages_rejected_before_native(source, native, language):
    with pytest.raises(ValueError, match="auto/ko/en"):
        media.transcribe(source[0], work_dir=source[1], language=language)
    assert not native[0]


@pytest.mark.parametrize("name,url", [("x" * 501, ""), ("bad\nname", ""), (None, ""),
                                      ("", "https://user:pass@example.org/v"), ("", "file:///secret"),
                                      ("", "https://example.org/" + "x" * 2000)])
def test_references_are_bounded_before_native(source, native, name, url):
    with pytest.raises(ValueError):
        media.transcribe(source[0], work_dir=source[1], name=name, media_url=url)
    assert not native[0]


@pytest.mark.parametrize("start,end", [(float("nan"), 1), (0, float("inf")), (-1, 1), (1, 1),
                                      (0, 2.101), (0.0001, 0.0002), (True, 1)])
def test_asr_invalid_times_are_never_silently_kept(source, native, start, end):
    native[1]["segments"] = [SimpleNamespace(start=start, end=end, text="literal")]
    with pytest.raises(ValueError):
        media.transcribe(source[0], work_dir=source[1])
    assert not list(source[1].iterdir())


def test_asr_clamps_only_rounding_tolerance_silence_and_segment_limit(source, native, monkeypatch):
    state = native[1]
    state["segments"] = [SimpleNamespace(start=0, end=2.001, text="text")]
    result = media.transcribe(source[0], work_dir=source[1])
    assert result["documents"][0]["end_ms"] == 2000 and result["info"]["endpoint_clamped"]
    state["segments"] = []
    result = media.transcribe(source[0], work_dir=source[1])
    assert result["documents"] == [] and "없습니다" in result["notice"][-1]
    monkeypatch.setattr(media, "MAX_SEGMENTS", 1)
    state["segments"] = [SimpleNamespace(start=0, end=1, text="text")] * 2
    with pytest.raises(ValueError, match="5,000"):
        media.transcribe(source[0], work_dir=source[1])


def test_one_local_only_model_and_serialized_lazy_generators(source, native, monkeypatch):
    monkeypatch.setattr(media, "_whisper", _original_whisper)
    monkeypatch.setattr(media, "_WHISPER", None)
    calls, active, maximum = [], 0, 0
    entered, release = Event(), Event()

    class Model:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))

        def transcribe(self, audio, **kwargs):
            def generate():
                nonlocal active, maximum
                active += 1
                maximum = max(maximum, active)
                entered.set()
                assert release.wait(5)
                yield SimpleNamespace(start=0, end=1, text="text")
                active -= 1
            return generate(), SimpleNamespace(language="en")

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Model))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(media.transcribe, source[0], work_dir=source[1])
        assert entered.wait(5)
        second = pool.submit(media.transcribe, source[0], work_dir=source[1])
        release.set()
        assert first.result(timeout=10)["documents"] and second.result(timeout=10)["documents"]
    assert maximum == 1 and len(calls) == 1
    assert calls[0][1] == {"device": "cpu", "compute_type": "int8", "cpu_threads": 4,
                          "num_workers": 1, "local_files_only": True}


_original_whisper = media._whisper


@pytest.mark.parametrize("failure", [ValueError, RuntimeError])
def test_model_failures_are_sanitized_and_pcm_removed(source, native, monkeypatch, failure):
    def broken(*args, **kwargs):
        raise failure("secret signed?token=private /private/cache")

    monkeypatch.setattr(media, "_whisper", broken)
    with pytest.raises(ValueError) as error:
        media.transcribe(source[0], work_dir=source[1])
    assert "secret" not in str(error.value) and "/private" not in str(error.value)
    assert not list(source[1].iterdir())


@pytest.mark.parametrize("kwargs", [{"channels": 2}, {"rate": 8000}, {"width": 1}, {"count": 0}, {"count": 48001}])
def test_pcm_validates_shape_rate_s16le_and_duration(tmp_path, kwargs):
    path = tmp_path / "pcm.wav"
    write_wave(path, **kwargs)
    with pytest.raises(ValueError):
        media._pcm(path, 2000)


def test_pcm_rejects_truncation_and_oversize(tmp_path, monkeypatch):
    path = tmp_path / "pcm.wav"
    write_wave(path)
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(ValueError, match="불완전"):
        media._pcm(path, 2000)
    monkeypatch.setattr(media, "MAX_PCM_BYTES", 1)
    with pytest.raises(ValueError, match="크기"):
        media._pcm(path, 2000)


def test_frames_uniform_schedule_literal_text_boxes_scores_and_empty_frames(source, native):
    result = media.frames(source[0], work_dir=source[1], max_frames=3, name="강의")
    assert [frame["time_ms"] for frame in result["frames"]] == [0, 666, 1333]
    assert [frame["filename"] for frame in result["frames"]] == [f"frame-{i:03}.png" for i in range(1, 4)]
    frame = result["frames"][0]
    assert (frame["width"], frame["height"], frame["text"], frame["confidence"]) == (1280, 720, "<친구> & 자료", 89.5)
    assert frame["words"] == [{"text": "<친구> & 자료", "x": 1, "y": 2, "width": 20, "height": 10, "confidence": 89.5}]
    assert result["info"]["confidence_kind"] == "ocr_engine_word_mean"
    assert "start_ms" not in result["documents"][0]
    assert result["documents"][0]["frame_index"] == 1 and result["documents"][0]["time_ms"] == 0
    assert result["documents"][0]["frame_sha256"] == frame["sha256"]
    assert str(source[1]) not in json.dumps(result, ensure_ascii=False)
    for path in source[1].iterdir():
        path.unlink()
    native[1]["tsv"] = HEADER.encode()
    empty = media.frames(source[0], work_dir=source[1], max_frames=2)
    assert len(empty["frames"]) == 2 and not empty["documents"]
    assert all(frame["text"] == "" and frame["confidence"] is None for frame in empty["frames"])
    assert "빈 프레임" in empty["notice"][-1]


@pytest.mark.parametrize("value", [0, 31, True, 1.0, "10"])
def test_frame_count_strict_before_native(source, native, value):
    with pytest.raises(ValueError):
        media.frames(source[0], work_dir=source[1], max_frames=value)
    assert not native[0]


@pytest.mark.parametrize("word", [WORD.replace("89.5", "nan"), WORD.replace("89.5", "101"),
                                  WORD.replace("89.5", "-2"), WORD.replace("\t20\t10", "\t2000\t10"),
                                  WORD.replace("\t20\t10", "\t0\t10"), WORD.replace("자료", "자료\x00"),
                                  WORD.replace("자료", "a" * 2001), "invalid row\n"])
def test_bad_ocr_rows_fail_and_partial_frames_are_removed(source, native, word):
    native[1]["tsv"] = (HEADER + word).encode()
    with pytest.raises(ValueError):
        media.frames(source[0], work_dir=source[1], max_frames=1)
    assert not list(source[1].iterdir())


def test_ocr_skips_negative_engine_scores_preserves_lines_and_enforces_rows(monkeypatch):
    data = HEADER + WORD + WORD.replace("\t89.5\t", "\t-1\t") + WORD.replace("\t1\t1\t1\t1\t1\t", "\t1\t1\t1\t2\t1\t")
    content, words, score = media._ocr(data.encode(), 1280, 720)
    assert len(words) == 2 and content == "<친구> & 자료\n<친구> & 자료" and score == 89.5
    with pytest.raises(ValueError):
        media._ocr((HEADER + WORD * 20001).encode(), 1280, 720)
    monkeypatch.setattr(media, "MAX_TEXT", 1)
    with pytest.raises(ValueError):
        media._ocr((HEADER + WORD).encode(), 1280, 720)


def test_no_audio_video_or_missing_tools_fail_before_inference(source, native, monkeypatch):
    native[1]["probe"]["streams"] = [{"codec_type": "video", "width": 1280, "height": 720}]
    with pytest.raises(ValueError, match="오디오"):
        media.transcribe(source[0], work_dir=source[1])
    native[1]["probe"]["streams"] = [{"codec_type": "audio", "channels": 1, "sample_rate": 16000}]
    with pytest.raises(ValueError, match="비디오"):
        media.frames(source[0], work_dir=source[1])
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="ffprobe.*설치"):
        media.probe(source[0])


def test_runtime_versions_hide_paths(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda name: "/private/bin/" + name)
    monkeypatch.setattr(media, "_run", lambda args, **kwargs:
                        ((Path(args[0]).name + (" " if "tesseract" in args[0] else " version ") + "8.0\n/private/build").encode()))
    result = media.runtime_status()
    assert all(value == {"ready": True, "version": "8.0"} for value in result.values())
    assert "/private" not in json.dumps(result)


def test_native_output_failure_timeout_and_output_limit_are_sanitized(monkeypatch):
    created = []
    state = {"data": b"bounded", "code": 0, "timeout": False}

    class Process:
        def __init__(self, args, **kwargs):
            assert kwargs["shell"] is False and kwargs["stderr"] == subprocess.DEVNULL
            kwargs["stdout"].write(state["data"])
            kwargs["stdout"].flush()
            self.code, self.killed = None, False
            created.append(self)

        def wait(self, timeout=None):
            if state["timeout"] and not self.killed:
                raise subprocess.TimeoutExpired("secret", timeout)
            self.code = state["code"]
            return self.code

        def poll(self):
            return self.code

        def kill(self):
            self.killed = True

    monkeypatch.setattr(media.subprocess, "Popen", Process)
    assert media._run(["fake"]) == b"bounded"
    state["data"] = b"oversized"
    with pytest.raises(ValueError, match="출력 한도"):
        media._run(["fake"], max_output=1)
    assert created[-1].killed
    state["data"], state["code"] = b"", 1
    with pytest.raises(ValueError) as error:
        media._run(["fake"])
    assert "secret" not in str(error.value)
    state["timeout"] = True
    ticks = iter([0, 1, 2])
    monkeypatch.setattr(media.time, "monotonic", lambda: next(ticks))
    with pytest.raises(ValueError, match="제한 시간"):
        media._run(["fake"], timeout=0.5)
    assert created[-1].killed


def test_native_failure_removes_partially_decoded_pcm(source, native, monkeypatch):
    original = media._run

    def fail_decode(args, **kwargs):
        if args[0].endswith("ffmpeg"):
            Path(args[-1]).write_bytes(b"partial")
            raise media._MediaError("미디어 처리 제한 시간을 넘었습니다.")
        return original(args, **kwargs)

    monkeypatch.setattr(media, "_run", fail_decode)
    with pytest.raises(ValueError, match="제한 시간"):
        media.transcribe(source[0], work_dir=source[1])
    assert not list(source[1].iterdir())


def test_later_ocr_failure_removes_already_committed_frames(source, native, monkeypatch):
    original = media._run
    count = 0

    def fail_later(args, **kwargs):
        nonlocal count
        if args[0].endswith("tesseract"):
            count += 1
            if count == 2:
                raise media._MediaError("미디어 처리 제한 시간을 넘었습니다.")
        return original(args, **kwargs)

    monkeypatch.setattr(media, "_run", fail_later)
    with pytest.raises(ValueError, match="제한 시간"):
        media.frames(source[0], work_dir=source[1], max_frames=3)
    assert count == 2 and not list(source[1].iterdir())


@pytest.mark.parametrize("data", [b"not a png", b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1281, 720)])
def test_frame_png_header_and_dimensions_are_bounded(tmp_path, data):
    path = tmp_path / "frame.png"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        media._png(path)


def test_failed_segment_closes_generator_before_releasing_model_lock(source, native, monkeypatch):
    closed = []

    def segments():
        try:
            yield SimpleNamespace(start=-1, end=1, text="invalid")
        finally:
            closed.append(media._LOCK.locked())

    monkeypatch.setattr(media, "_whisper", lambda: SimpleNamespace(transcribe=lambda *args, **kwargs:
                        (segments(), SimpleNamespace(language="ko"))))
    with pytest.raises(ValueError):
        media.transcribe(source[0], work_dir=source[1])
    assert closed == [True]


def test_pcm_rejects_exact_ffmpeg_file_cap_before_model(source, native, monkeypatch):
    # A capped WAV can be complete and valid while containing only a successful prefix.
    monkeypatch.setattr(media, "MAX_PCM_BYTES", 32044)
    native[1]["pcm_count"] = 16000
    model_calls = []
    monkeypatch.setattr(media, "_whisper", lambda: model_calls.append(True))
    with pytest.raises(ValueError, match="크기"):
        media.transcribe(source[0], work_dir=source[1])
    assert not model_calls and not list(source[1].iterdir())


@pytest.mark.parametrize("probe_ms,decoded_samples", [(2001, 16000), (2000, 48016)])
def test_materially_short_or_long_decode_rejected_before_model(source, native, monkeypatch, probe_ms, decoded_samples):
    native[1]["probe"]["format"]["duration"] = str(probe_ms / 1000)
    original = media._run
    model_calls = []

    def decode(args, **kwargs):
        if args[0].endswith("ffmpeg"):
            write_wave(Path(args[-1]), count=decoded_samples)
            return b""
        return original(args, **kwargs)

    monkeypatch.setattr(media, "_run", decode)
    monkeypatch.setattr(media, "_whisper", lambda: model_calls.append(True))
    with pytest.raises(ValueError, match="길이"):
        media.transcribe(source[0], work_dir=source[1])
    assert not model_calls and not list(source[1].iterdir())


def test_decoded_audio_over_thirty_minutes_rejected_before_read_or_model(source, native, monkeypatch):
    class LongWave:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def getnchannels(self):
            return 1

        def getsampwidth(self):
            return 2

        def getframerate(self):
            return 16000

        def getcomptype(self):
            return "NONE"

        def getnframes(self):
            return 28_800_001

        def readframes(self, count):
            raise AssertionError("overlong audio must fail before reading samples")

    assert media.MAX_DURATION_MS == 1_800_000
    native[1]["probe"]["format"]["duration"] = "1800"
    original = media._run
    model_calls = []

    def decode(args, **kwargs):
        if args[0].endswith("ffmpeg"):
            Path(args[-1]).write_bytes(b"fake WAV header")
            return b""
        return original(args, **kwargs)

    monkeypatch.setattr(media, "_run", decode)
    monkeypatch.setattr(media.wave, "open", lambda *args: LongWave())
    monkeypatch.setattr(media, "_whisper", lambda: model_calls.append(True))
    with pytest.raises(ValueError, match="길이"):
        media.transcribe(source[0], work_dir=source[1])
    assert not model_calls and not list(source[1].iterdir())


@pytest.mark.parametrize("decoded_samples,segment_end,expected_end,clamped", [
    (16000, 1.001, 1000, True), (48000, 3.001, 3000, True), (32000, 1.5, 1500, False),
])
def test_asr_records_decoded_duration_and_bounds_endpoints_against_audio(source, native, monkeypatch,
                                                                       decoded_samples, segment_end, expected_end, clamped):
    original = media._run
    native[1]["segments"] = [SimpleNamespace(start=0, end=segment_end, text="text")]

    def decode(args, **kwargs):
        if args[0].endswith("ffmpeg"):
            write_wave(Path(args[-1]), count=decoded_samples)
            return b""
        return original(args, **kwargs)

    monkeypatch.setattr(media, "_run", decode)
    result = media.transcribe(source[0], work_dir=source[1])
    assert result["info"]["probe"]["duration_ms"] == 2000
    assert result["info"]["decoded_duration_ms"] == decoded_samples / 16
    assert result["documents"][0]["end_ms"] == expected_end
    assert result["info"]["endpoint_clamped"] is clamped


def test_asr_rejects_segment_beyond_decoded_audio_even_within_probe(source, native):
    native[1]["pcm_count"] = 16000
    native[1]["segments"] = [SimpleNamespace(start=0, end=1.5, text="text")]
    with pytest.raises(ValueError, match="구간 시간"):
        media.transcribe(source[0], work_dir=source[1])


@pytest.mark.parametrize("operation", ["transcribe", "frames"])
@pytest.mark.parametrize("stage", ["create", "cleanup"])
def test_public_media_temp_creation_and_cleanup_errors_are_sanitized(source, native, monkeypatch, operation, stage):
    original = media.tempfile.TemporaryDirectory

    def temporary(*args, **kwargs):
        if stage == "create":
            raise OSError("/private/user/secret-media-path")
        instance = original(*args, **kwargs)
        cleanup = instance.cleanup

        def fail_cleanup():
            cleanup()
            raise OSError("/private/user/secret-media-path")

        instance.cleanup = fail_cleanup
        return instance

    monkeypatch.setattr(media.tempfile, "TemporaryDirectory", temporary)
    with pytest.raises(ValueError) as error:
        getattr(media, operation)(source[0], work_dir=source[1])
    assert "/private" not in str(error.value) and "secret" not in str(error.value)
    assert not list(source[1].iterdir())


@pytest.mark.parametrize("operation", ["transcribe", "frames"])
def test_cleanup_error_preserves_original_fixed_media_error(source, native, monkeypatch, operation):
    original_temp = media.tempfile.TemporaryDirectory
    original_run = media._run
    fixed = media._MediaError("미디어 처리 제한 시간을 넘었습니다.")

    def temporary(*args, **kwargs):
        instance = original_temp(*args, **kwargs)
        cleanup = instance.cleanup

        def fail_cleanup():
            cleanup()
            raise OSError("/private/user/secret-cleanup")

        instance.cleanup = fail_cleanup
        return instance

    def fail_native(args, **kwargs):
        if args[0].endswith("ffmpeg"):
            raise fixed
        return original_run(args, **kwargs)

    monkeypatch.setattr(media.tempfile, "TemporaryDirectory", temporary)
    monkeypatch.setattr(media, "_run", fail_native)
    with pytest.raises(ValueError) as error:
        getattr(media, operation)(source[0], work_dir=source[1])
    assert error.value is fixed
    assert not list(source[1].iterdir())


def test_ocr_failed_unlink_does_not_override_original_and_preserves_other_files(source, native, monkeypatch):
    work = source[1]
    preexisting = work / "frame-003.png"
    preexisting.write_bytes(b"preexisting frame")
    untouched = work / "other.txt"
    untouched.write_bytes(b"preexisting data")
    original_unlink = Path.unlink
    attempts = []

    def unlink(path, *args, **kwargs):
        if path == work / "frame-001.png":
            attempts.append(path.name)
            raise OSError("/private/user/secret-frame.png")
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", unlink)
        with pytest.raises(ValueError, match="같은 이름") as error:
            media.frames(source[0], work_dir=work, max_frames=3)
    assert "/private" not in str(error.value) and "secret" not in str(error.value)
    assert attempts == ["frame-001.png"]
    assert (work / "frame-001.png").exists() and not (work / "frame-002.png").exists()
    assert preexisting.read_bytes() == b"preexisting frame" and untouched.read_bytes() == b"preexisting data"
    (work / "frame-001.png").unlink()


def test_ocr_explicit_tsv_renderer_works_without_tessdata_config_files(source, native, tmp_path, monkeypatch):
    tessdata = tmp_path / "tessdata"
    tessdata.mkdir()
    for language in ("kor", "eng"):
        (tessdata / f"{language}.traineddata").write_bytes(b"fake pinned language data")
    assert not (tessdata / "configs").exists()
    monkeypatch.setattr(media.models, "path", lambda key: tessdata)
    original = media._run
    commands = []
    english = "5\t1\t1\t1\t2\t1\t2\t20\t40\t10\t97.25\tEnglish text\n"

    def render(args, **kwargs):
        if not args[0].endswith("tesseract"):
            return original(args, **kwargs)
        commands.append(args)
        assert args[args.index("--tessdata-dir") + 1] == str(tessdata)
        if "-c" in args and args[args.index("-c") + 1] == "tessedit_create_tsv=1":
            return (HEADER + WORD + english).encode()
        # Positional 'tsv' tries to read the absent configs/tsv and falls back to plain text.
        return "<친구> & 자료\nEnglish text\n".encode()

    monkeypatch.setattr(media, "_run", render)
    legacy = render(["/native/tesseract", "fake.png", "stdout", "--tessdata-dir", str(tessdata),
                     "-l", "kor+eng", "--oem", "1", "tsv"])
    with pytest.raises(ValueError, match="TSV 헤더"):
        media._ocr(legacy, 1280, 720)

    result = media.frames(source[0], work_dir=source[1], max_frames=1)
    document, = result["documents"]
    frame, = result["frames"]
    assert commands[-1][-2:] == ["-c", "tessedit_create_tsv=1"] and "tsv" not in commands[-1]
    assert result["info"]["settings"]["tessedit_create_tsv"] is True
    assert document["content"] == frame["text"] == "<친구> & 자료\nEnglish text"
    assert [word["text"] for word in frame["words"]] == ["<친구> & 자료", "English text"]
    assert frame["words"][1] == {"text": "English text", "x": 2, "y": 20, "width": 40,
                                  "height": 10, "confidence": 97.25}
    assert frame["confidence"] == (89.5 + 97.25) / 2
    assert document["source"] == "media:ocr" and document["kind"] == "visual_text"
    assert document["frame_index"] == 1 and document["time_ms"] == 0
    assert document["media_sha256"] == hashlib.sha256(source[0].read_bytes()).hexdigest()
    assert document["frame_sha256"] == frame["sha256"]
