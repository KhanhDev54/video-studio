"""Quy trình dựng: voice -> chọn đoạn -> chuẩn hoá từng đoạn -> nối -> chèn chữ + trộn âm."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import branding, captions, offline_tts, silence, timeline, transcribe, voice
from .media import NO_WINDOW, probe, require_ffmpeg
from .planner import Segment, plan_segments
from .settings import RenderSettings, validate

Progress = Callable[[float, str], None]


class Cancelled(Exception):
    pass


@dataclass
class VoiceTrack:
    path: Path
    duration: float
    cues: list[captions.Cue]


def _noop(_f: float, _m: str) -> None:
    pass


def _run(cmd: list[str], cancel: threading.Event | None, cwd: Path | None = None) -> str:
    """Chạy ffmpeg, dừng được giữa chừng. Trả về stderr (đã giải mã)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=cwd,
                            creationflags=NO_WINDOW)
    while True:
        try:
            _, err = proc.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                proc.kill()
                proc.communicate()
                raise Cancelled()
    text = err.decode("utf-8", "replace")
    if proc.returncode != 0:
        tail = text.strip().splitlines()[-8:]
        raise RuntimeError("ffmpeg lỗi:\n" + "\n".join(tail))
    return text


def _check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def prepare_voice(settings: RenderSettings, workdir: Path, cancel: threading.Event | None = None,
                  progress: Progress | None = None) -> VoiceTrack | None:
    v = settings.voice
    if not v.enabled:
        return None
    if v.source == "file":
        # Giọng tự thu: không có mốc từng từ nên phụ đề chia đều lời thoại theo độ dài file.
        path = Path(v.file_path)
        if not v.file_path.strip() or not path.is_file():
            raise ValueError("Chưa chọn file thu âm cho voice hoặc file không tồn tại")
        duration = probe(path).duration
        if duration <= 0:
            raise ValueError(f"File thu âm {path.name} không có âm thanh")
        if settings.subtitle.transcribe and not settings.subtitle.srt_file.strip():  # mốc từng từ từ file thu
            words = transcribe.transcribe(path, settings.subtitle.whisper_model, cancel=cancel)
            # Có kịch bản: giữ đúng chữ của kịch bản, chỉ lấy thời gian từ Whisper
            words = captions.align_words(v.text, words) or words
            return VoiceTrack(path, duration, captions.group_words(words, settings.subtitle.max_words))
        return VoiceTrack(path, duration, captions.even_cues(v.text, duration, settings.subtitle.max_words))
    out = Path(workdir) / "voice.mp3"
    offline_tts.prepare([v.voice], progress, cancel)  # lần đầu: tải mô hình giọng offline, có tiến độ
    words = voice.synthesize(v.text, v.voice, v.rate, out, pitch=v.pitch)
    cues = captions.group_words(words, settings.subtitle.max_words)
    return VoiceTrack(out, probe(out).duration, cues)


def _video_filter(settings: RenderSettings) -> str:
    o = settings.output
    if o.fit == "pad":
        fit = (f"scale={o.width}:{o.height}:force_original_aspect_ratio=decrease,"
               f"pad={o.width}:{o.height}:(ow-iw)/2:(oh-ih)/2")
    else:
        fit = f"scale={o.width}:{o.height}:force_original_aspect_ratio=increase,crop={o.width}:{o.height}"
    return f"{fit},fps={o.fps},setsar=1,format=yuv420p"


CUT_FADE = 0.03  # giây; mờ âm thật ngắn ở hai đầu mỗi đoạn để chỗ cắt không bị "lụp bụp"


def _edge_fades(duration: float) -> str:
    d = min(CUT_FADE, duration / 4)
    return f"afade=t=in:d={d:.3f},afade=t=out:st={max(0.0, duration - d):.3f}:d={d:.3f}"


def _render_segment(ffmpeg: str, seg: Segment, has_audio: bool, settings: RenderSettings,
                    out: Path, cancel: threading.Event | None) -> None:
    o = settings.output
    cmd = [ffmpeg, "-y", "-v", "error", "-ss", f"{seg.start:.3f}", "-t", f"{seg.duration:.3f}", "-i", str(seg.path)]
    use_original = has_audio and settings.audio.keep_original
    if not use_original:
        cmd += ["-f", "lavfi", "-t", f"{seg.duration:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
    cmd += ["-map", "0:v:0", "-map", "0:a:0" if use_original else "1:a:0",
            "-vf", _video_filter(settings),
            "-af", f"aresample=44100,aformat=channel_layouts=stereo,{_edge_fades(seg.duration)}",
            "-c:v", "libx264", "-preset", o.preset, "-crf", str(o.crf),
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(out)]
    _run(cmd, cancel)


def finish_video(ffmpeg: str, work: Path, parts: list[Path], duration: float, cues: list[captions.Cue],
                 settings: RenderSettings, base_volume: float, extra_audio: list[tuple[Path, float]],
                 cancel: threading.Event | None, voice_index: int | None = None,
                 bubbles: list[captions.Bubble] = (), bumpers: branding.Bumpers | None = None) -> Path:
    """Nối các đoạn (cùng codec) trong `work`, vẽ tiêu đề + phụ đề, trộn âm thanh của đoạn
    (âm lượng base_volume) với các track thêm và nhạc nền. `voice_index` là vị trí track lời đọc
    (0 = âm thanh của đoạn, 1.. = extra_audio) để hạ nhạc nền khi có lời. Trả về file trong `work`.

    Có logo (settings.brand) thì đặt logo ở góc phần chính; `bumpers` (branding.make_bumpers) được
    nối vào hai đầu sau khi vẽ chữ, nên mốc của `cues`/`bubbles` vẫn tính từ đầu phần chính."""
    (work / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    _run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
          "-c", "copy", "base.mp4"], cancel, cwd=work)

    o = settings.output
    ass = captions.build_ass(o.width, o.height, duration, settings.title, settings.subtitle, cues,
                             bubbles=bubbles)
    (work / "captions.ass").write_text(ass, encoding="utf-8")

    a = settings.audio
    inputs = ["-i", "base.mp4"]
    mix = [f"[0:a]volume={base_volume}[a0]"]
    labels = ["[a0]"]
    for path, volume in extra_audio:
        inputs += ["-i", str(Path(path).resolve())]
        mix.append(f"[{len(labels)}:a]volume={volume}[a{len(labels)}]")
        labels.append(f"[a{len(labels)}]")
    if a.music_path:
        inputs += ["-stream_loop", "-1", "-i", str(Path(a.music_path).resolve())]
        n = len(labels)
        if a.duck_music and voice_index is not None:
            # Tách track lời đọc (trước khi chỉnh âm lượng) làm tín hiệu điều khiển:
            # nhạc bị nén xuống khi có lời.
            v = voice_index
            mix[v] = mix[v].replace(f"[{v}:a]", f"[{v}:a]asplit=2[vin][sc];[vin]", 1)
            mix.append(f"[{n}:a]volume={a.music_volume}[m];"
                       f"[m][sc]sidechaincompress=threshold=0.02:ratio=10:attack=30:release=500[a{n}]")
        else:
            mix.append(f"[{n}:a]volume={a.music_volume}[a{n}]")
        labels.append(f"[a{n}]")
    audio = mix + [f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0[am]"]
    total = duration
    ends: dict[str, int] = {}  # "intro"/"outro" -> chỉ số đầu vào của đoạn mở đầu/kết thúc
    if bumpers is not None and bumpers.any:
        # Phần chính cắt đúng `duration`, rồi nối đoạn mở đầu/kết thúc (cùng khung, fps, âm thanh)
        audio[-1] = audio[-1].replace("[am]", "[amain]")
        audio.append(f"[amain]aresample={branding.SAMPLE_RATE},aformat=channel_layouts=stereo,"
                     f"apad,atrim=duration={duration:.3f},asetpts=PTS-STARTPTS[amt]")
        seq = []
        for which, path, length in (("intro", bumpers.intro, bumpers.intro_duration), ("main", None, 0.0),
                                    ("outro", bumpers.outro, bumpers.outro_duration)):
            if which == "main":
                seq.append("[amt]")
            elif path is not None:
                ends[which] = _input_count(inputs)
                inputs += ["-i", str(Path(path).resolve())]
                seq.append(f"[{ends[which]}:a]")
                total += length
        audio.append(f"{''.join(seq)}concat=n={len(seq)}:v=0:a=1[am]")
    level = ""
    if a.loudness:
        measured = _measure_loudness(ffmpeg, work, inputs, audio, total, a.loudness_target, cancel)
        if measured is not None:
            level = (f"loudnorm=I={a.loudness_target}:TP={TRUE_PEAK}:LRA={LOUDNESS_RANGE}"
                     f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
                     f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
                     f":offset={measured['target_offset']}:linear=true,aresample=48000,")
    video = ["[0:v]null[main]"]
    b = settings.brand
    if b.logo.strip() and b.watermark:
        n_in = _input_count(inputs)
        inputs += branding.watermark_input(settings, duration)
        video.append(branding.watermark_filter(settings, n_in, duration))
        video.append("[wm]subtitles=captions.ass[vs]")
    else:
        video.append("[main]subtitles=captions.ass[vs]")
    if ends:
        video.append(f"[vs]trim=duration={duration:.3f},setpts=PTS-STARTPTS[vt]")
        seq = ([f"[{ends['intro']}:v]"] if "intro" in ends else []) + ["[vt]"] + \
              ([f"[{ends['outro']}:v]"] if "outro" in ends else [])
        video.append(f"{''.join(seq)}concat=n={len(seq)}:v=1:a=0[v]")
    else:
        video[-1] = video[-1].replace("[vs]", "[v]")
    graph = ";".join(video + audio + [f"[am]{level}anull[a]"])
    out = work / "final.mp4"
    _run([ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", graph,
          "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
          "-c:v", "libx264", "-preset", o.preset, "-crf", str(o.crf),
          "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out.name], cancel, cwd=work)
    return out


def _input_count(inputs: list[str]) -> int:
    return sum(1 for x in inputs if x == "-i")


TRUE_PEAK = -1.5  # dBTP, chừa khoảng cho bộ mã hoá AAC
LOUDNESS_RANGE = 11  # LU, mặc định của loudnorm


def _measure_loudness(ffmpeg: str, work: Path, inputs: list[str], audio_graph: list[str], duration: float,
                      target: float, cancel: threading.Event | None) -> dict | None:
    """Lượt 1 của loudnorm: đo độ to bản trộn cuối (chỉ âm thanh, nhanh). None nếu gần như im lặng
    (không có gì để chuẩn hoá) hoặc ffmpeg không in kết quả đo."""
    graph = ";".join(audio_graph + [f"[am]loudnorm=I={target}:TP={TRUE_PEAK}:LRA={LOUDNESS_RANGE}"
                                    f":print_format=json[a]"])
    err = _run([ffmpeg, "-hide_banner", "-nostats", "-v", "info", *inputs, "-filter_complex", graph,
                "-map", "[a]", "-t", f"{duration:.3f}", "-f", "null", "-"], cancel, cwd=work)
    found = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", err)
    if not found:
        return None
    m = json.loads(found[-1])
    try:
        if not math.isfinite(float(m["input_i"])) or float(m["input_i"]) < -70:
            return None
        float(m["input_tp"]), float(m["input_lra"]), float(m["input_thresh"]), float(m["target_offset"])
    except (KeyError, ValueError):
        return None
    return m


def write_srt(settings: RenderSettings, cues: list[captions.Cue], video: Path, offset: float = 0.0
              ) -> Path | None:
    """`offset`: độ dài đoạn mở đầu của kênh, để mốc phụ đề khớp video đã nối đoạn mở đầu."""
    if not (settings.subtitle.export_srt and cues):
        return None
    srt = video.with_suffix(".srt")
    srt.write_text(captions.build_srt(branding.shift_cues(cues, offset)), encoding="utf-8")
    return srt


def _speech_segments(ffmpeg: str, infos: dict, settings: RenderSettings,
                     cancel: threading.Event | None) -> list[Segment]:
    """Chế độ bỏ khoảng lặng: mọi clip theo thứ tự đã chọn, chỉ giữ phần có tiếng.
    Clip không có âm thanh được giữ nguyên."""
    c = settings.cut
    segments: list[Segment] = []
    for path, info in infos.items():
        _check(cancel)
        if not info.has_audio:
            segments.append(Segment(path, 0.0, round(info.duration, 3)))
            continue
        quiet = silence.detect_silences(ffmpeg, path, c.silence_db, c.min_silence, cancel)
        segments += [Segment(path, a, d) for a, d in silence.speech_spans(info.duration, quiet, c.silence_padding)]
    if not segments:
        raise ValueError("Không còn đoạn nào có tiếng sau khi bỏ khoảng lặng. "
                         "Thử hạ ngưỡng im lặng (vd. -45 dB).")
    return segments


def check_inputs(settings: RenderSettings) -> None:
    """Kiểm tra file đầu vào trước khi dựng, để lỗi hiện ngay thay vì sau vài phút dựng."""
    validate(settings)
    music = settings.audio.music_path.strip()
    if music and not Path(music).is_file():
        raise ValueError(f"Không tìm thấy file nhạc nền {music}")
    branding.check_inputs(settings)


def _keeps_speech(settings: RenderSettings) -> bool:
    return settings.audio.keep_original and settings.audio.original_volume > 0


def _transcribe_parts(ffmpeg: str, work: Path, parts: list[Path], settings: RenderSettings,
                      cancel: threading.Event | None, progress: Progress = _noop) -> list[captions.Cue]:
    """Phụ đề từ tiếng nói trong chính các đoạn đã cắt (đúng mốc của video sau khi ghép)."""
    (work / "speech_list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    _run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "speech_list.txt", "-vn",
          "-ac", "1", "-ar", "16000", "speech.wav"], cancel, cwd=work)
    words = transcribe.transcribe(work / "speech.wav", settings.subtitle.whisper_model, cancel=cancel,
                                  progress=lambda f: progress(f, f"Chép lời bằng Whisper {int(f * 100)}%"))
    _check(cancel)
    return captions.group_words(words, settings.subtitle.max_words)


def render_one(clips: list[str | Path], settings: RenderSettings, out_path: str | Path, *,
               seed: int | None = None, voice_track: VoiceTrack | None = None,
               progress: Progress = _noop, cancel: threading.Event | None = None) -> Path:
    """Dựng một video. Nếu bật voice mà không truyền voice_track thì tự tạo voice."""
    ffmpeg, _ = require_ffmpeg()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="vstudio_"))
    try:
        check_inputs(settings)
        # phụ đề đã sửa: đọc trước để file hỏng báo lỗi ngay, không phải chờ dựng xong
        fixed_cues = captions.load_srt(settings.subtitle.srt_file) if settings.subtitle.srt_file.strip() else None
        progress(0.02, "Đọc thông tin clip")
        infos = {Path(c): probe(c) for c in clips}
        _check(cancel)

        if voice_track is None and settings.voice.enabled:
            progress(0.05, "Tạo giọng đọc")
            voice_track = prepare_voice(settings, work, cancel, lambda f, m: progress(0.05, m))
        _check(cancel)

        if voice_track is not None:
            target = voice_track.duration + 0.5
            cues = voice_track.cues
        else:
            target = settings.cut.target_duration
            cues = []

        if settings.cut.remove_silence:
            progress(0.06, "Tìm khoảng lặng")
            segments = _speech_segments(ffmpeg, infos, settings, cancel)
        else:
            segments = plan_segments([(p, i.duration) for p, i in infos.items()], settings.cut, target, seed)
        parts: list[Path] = []
        for n, seg in enumerate(segments):
            _check(cancel)
            progress(0.1 + 0.7 * n / len(segments), f"Cắt đoạn {n + 1}/{len(segments)}")
            part = work / f"part_{n:03d}.mp4"
            _render_segment(ffmpeg, seg, infos[seg.path].has_audio, settings, part, cancel)
            parts.append(part)

        duration = sum(s.duration for s in segments)
        if fixed_cues is not None:
            cues = fixed_cues
        elif voice_track is None and settings.subtitle.transcribe and _keeps_speech(settings):
            progress(0.8, "Chép lời tiếng nói trong video (Whisper, lần đầu tải mô hình có thể lâu)")
            cues = _transcribe_parts(ffmpeg, work, parts, settings, cancel,
                                     lambda f, m: progress(0.8 + 0.02 * f, m))
        progress(0.82, "Nối đoạn")
        a = settings.audio
        extra = [(voice_track.path, settings.voice.volume)] if voice_track is not None else []
        bumpers = branding.make_bumpers(ffmpeg, settings, work, cancel)
        progress(0.88, "Chèn chữ và trộn âm thanh")
        tmp_out = finish_video(ffmpeg, work, parts, duration, cues, settings,
                               a.original_volume if a.keep_original else 0, extra, cancel,
                               voice_index=1 if voice_track is not None else None, bumpers=bumpers)
        shutil.move(str(tmp_out), out_path)
        write_srt(settings, cues, out_path, bumpers.intro_duration)
        if settings.cut.export_timeline:
            o = settings.output
            timeline.write_timeline(segments, infos, o.fps, o.width, o.height, out_path)
        progress(1.0, "Xong")
        return out_path
    finally:
        shutil.rmtree(work, ignore_errors=True)


def render_batch(clips: list[str | Path], settings: RenderSettings, out_dir: str | Path, count: int,
                 base_name: str = "video", *, progress: Progress = _noop,
                 cancel: threading.Event | None = None) -> list[Path]:
    """Dựng `count` phiên bản với cách cắt khác nhau; voice chỉ tạo một lần rồi dùng lại."""
    out_dir = Path(out_dir)
    results: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="vstudio_voice_") as vdir:
        progress(0.0, "Chuẩn bị")
        track = prepare_voice(settings, Path(vdir), cancel, lambda f, m: progress(0.0, m))
        if settings.cut.remove_silence and count > 1:
            # bỏ khoảng lặng giữ nguyên thứ tự nên chỉ có một cách cắt: N bản sẽ giống hệt nhau
            progress(0.0, "Bỏ khoảng lặng chỉ có một cách cắt nên chỉ xuất 1 video")
            count = 1
        number = 0
        for i in range(count):
            _check(cancel)
            number += 1
            while (out_dir / f"{base_name}_{number:02d}.mp4").exists():  # không ghi đè video đã xuất
                number += 1
            name = out_dir / f"{base_name}_{number:02d}.mp4"

            def sub(f: float, m: str, i=i) -> None:
                progress((i + f) / count, f"[{i + 1}/{count}] {m}")

            results.append(render_one(clips, settings, name, seed=number, voice_track=track,
                                      progress=sub, cancel=cancel))
    return results
