import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

from video_studio import timeline
from video_studio.media import MediaInfo
from video_studio.pipeline import render_one
from video_studio.planner import Segment
from video_studio.settings import RenderSettings


def _infos(a: Path, b: Path):
    return {a: MediaInfo(a, 10.0, True, 640, 360), b: MediaInfo(b, 4.0, False, 360, 640)}


def test_xmeml_places_segments_back_to_back(tmp_path):
    a, b = tmp_path / "phỏng vấn & 1.mp4", tmp_path / "cảnh phụ.mp4"
    segs = [Segment(a, 1.0, 2.0), Segment(b, 0.5, 1.5), Segment(a, 6.0, 1.0)]
    root = ET.fromstring(timeline.build_xmeml(segs, _infos(a, b), 30, 1080, 1920).split("\n", 2)[2])
    seq = root.find("sequence")
    assert seq.findtext("duration") == "135"
    clips = seq.findall("media/video/track/clipitem")
    assert [(c.findtext("start"), c.findtext("end"), c.findtext("in"), c.findtext("out")) for c in clips] == [
        ("0", "60", "30", "90"), ("60", "105", "15", "60"), ("105", "135", "180", "210")]
    # file khai báo đầy đủ một lần, các lần sau chỉ tham chiếu id
    full = [f for f in seq.iter("file") if f.find("pathurl") is not None]
    assert len(full) == 2
    url = full[0].findtext("pathurl")
    assert url.startswith("file://localhost/")
    assert Path(unquote(urlparse(url).path)).name == a.name
    # clip không có âm thanh thì không có trên track audio; mỗi clip có âm thanh nằm ở 2 kênh
    tracks = seq.findall("media/audio/track")
    assert [len(t.findall("clipitem")) for t in tracks] == [2, 2]


def test_xmeml_opens_in_opentimelineio(tmp_path):
    otio = pytest.importorskip("opentimelineio")
    try:
        otio.adapters.from_name("fcp_xml")
    except Exception:
        pytest.skip("chưa cài otio-fcp-adapter")
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    xml = tmp_path / "t.xml"
    xml.write_text(timeline.build_xmeml([Segment(a, 1.0, 2.0), Segment(b, 0.0, 1.0)], _infos(a, b), 25, 1920, 1080),
                   encoding="utf-8")
    tl = otio.adapters.read_from_file(str(xml), adapter_name="fcp_xml")
    video = tl.video_tracks()[0]
    assert [c.source_range.start_time.to_seconds() for c in video] == [1.0, 0.0]
    assert tl.duration().to_seconds() == 3.0


def test_render_writes_timeline_when_asked(tmp_path):
    clip = tmp_path / "noi.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=160x90:d=4",
                    "-f", "lavfi", "-i", "sine=d=1,apad=pad_dur=1,aloop=loop=1:size=88200", "-t", "4",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip)],
                   check=True)
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 160, 90, "ultrafast", 25
    s.title.enabled = s.subtitle.enabled = False
    s.audio.loudness = False
    s.cut.remove_silence, s.cut.export_timeline = True, True
    out = render_one([clip], s, tmp_path / "ra.mp4")
    xml = out.with_name("ra_timeline.xml")
    assert xml.is_file()
    clips = ET.parse(xml).getroot().findall("sequence/media/video/track/clipitem")
    assert len(clips) >= 2  # tiếng - lặng - tiếng: ít nhất hai đoạn
    s.cut.export_timeline = False
    out2 = render_one([clip], s, tmp_path / "khong.mp4")
    assert not out2.with_name("khong_timeline.xml").exists()
