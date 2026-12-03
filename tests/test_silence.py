import subprocess

import pytest

from video_studio import silence
from video_studio.media import probe, require_ffmpeg
from video_studio.pipeline import render_one
from video_studio.settings import RenderSettings


def test_speech_spans_padding_merge_and_tail():
    # nói 0-1, lặng 1-3, nói 3-4, lặng 4-5 (tới hết file)
    assert silence.speech_spans(5, [(1, 3), (4, float("inf"))], 0.15) == [(0.0, 1.15), (2.85, 1.3)]
    # khoảng lặng ngắn hơn 2*padding: hai câu dính lại thành một
    assert silence.speech_spans(4, [(1, 1.2)], 0.15) == [(0.0, 4.0)]
    # im lặng cả file: không còn gì
    assert silence.speech_spans(3, [(0, float("inf"))], 0.15) == []
    # mẩu tiếng quá ngắn (tiếng cạch) bị bỏ
    assert silence.speech_spans(5, [(0, 2), (2.05, float("inf"))], 0.0) == []


@pytest.fixture
def talking_clip(tmp_path):
    clip = tmp_path / "nói chuyện.mp4"
    tone = "sin(300*2*PI*t)*0.5*(lt(t,1)+between(t,3,4))"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=5:r=30",
                    "-f", "lavfi", "-i", f"aevalsrc='{tone}':d=5:s=44100", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip)], check=True)
    return clip


def test_detect_silences(talking_clip):
    found = silence.detect_silences(require_ffmpeg()[0], talking_clip, -35, 0.5)
    assert len(found) == 2
    (a, b), (c, d) = found
    assert a == pytest.approx(1, abs=0.1) and b == pytest.approx(3, abs=0.1)
    assert c == pytest.approx(4, abs=0.1) and d >= 4.9  # tuỳ bản FFmpeg: hết file hoặc vô cực


def test_render_removes_silence(talking_clip, tmp_path):
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset = 160, 90, "ultrafast"
    s.title.enabled, s.subtitle.enabled = False, False
    s.cut.remove_silence, s.cut.silence_padding = True, 0.15
    s.cut.target_duration = 30  # bị bỏ qua ở chế độ này
    out = render_one([talking_clip], s, tmp_path / "gon.mp4", seed=1)
    assert probe(out).duration == pytest.approx(2.45, abs=0.2)


def test_render_silent_only_clip_explains(tmp_path):
    clip = tmp_path / "lặng.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=2",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "2", str(clip)], check=True)
    s = RenderSettings()
    s.output.width, s.output.height = 160, 90
    s.cut.remove_silence = True
    with pytest.raises(ValueError, match="Không còn đoạn nào có tiếng"):
        render_one([clip], s, tmp_path / "x.mp4")
