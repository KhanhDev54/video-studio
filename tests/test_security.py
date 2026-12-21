"""Preset và nhanvat.json là file có thể chia sẻ: giá trị lạ không được lọt vào lệnh FFmpeg."""

import json

import pytest

from video_studio import lipsync
from video_studio.settings import PresetStore, RenderSettings, validate


@pytest.mark.parametrize("section, key, value", [
    ("output", "fps", "30,metadata=mode=print:file=pwned.txt"),
    ("output", "width", "320:flags=bicubic"),
    ("output", "fit", "crop,metadata=mode=print:file=pwned.txt"),
    ("output", "preset", "ultrafast -i x"),
    ("audio", "original_volume", "0.3,ametadata=mode=print:file=pwned.txt"),
    ("cut", "silence_db", "-35dB:d=1,ametadata"),
    ("title", "font", "Arial,72\nStyle: X"),
    ("title", "color", "#FF\nDia"),
    ("voice", "rate", "+0%\"; x"),
    ("audio", "loudness", "yes"),
    ("output", "crf", 1e400),
])
def test_preset_rejects_values_that_reach_ffmpeg(tmp_path, section, key, value):
    data = RenderSettings().to_dict()
    data[section][key] = value
    (tmp_path / "chia_se.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        PresetStore(tmp_path).load("chia_se")


def test_preset_accepts_old_number_forms():
    s = RenderSettings.from_dict({"output": {"fps": 25.0}, "audio": {"music_volume": 1}})
    assert s.output.fps == 25 and isinstance(s.output.fps, int)
    assert s.audio.music_volume == 1.0 and isinstance(s.audio.music_volume, float)


def test_render_checks_settings_set_in_code():
    s = RenderSettings()
    s.output.preset = "ultrafast,x"
    with pytest.raises(ValueError):
        validate(s)


def _cast(tmp_path, cfg):
    char = tmp_path / "cast" / "Mèo"
    char.mkdir(parents=True)
    for name in ("body", "mouth_X", "mouth_D"):
        (char / f"{name}.png").write_bytes(b"")
    (char / "nhanvat.json").write_text(json.dumps(cfg), encoding="utf-8")
    return tmp_path / "cast"


@pytest.mark.parametrize("cfg", [
    {"volume": "1,ametadata=mode=print:file=pwned.txt"},
    {"volume": 1e9},
    {"rate": "fast"},
    {"pitch": "+10Hz,x"},
    {"faces": "up"},
    {"voice": ["vi-VN-HoaiMyNeural"]},
    ["not", "an", "object"],
])
def test_cast_config_rejects_bad_values(tmp_path, cfg):
    with pytest.raises(ValueError):
        lipsync.load_cast(_cast(tmp_path, cfg))


def test_cast_config_accepts_valid(tmp_path):
    cast = lipsync.load_cast(_cast(tmp_path, {"voice": "vi-VN-NamMinhNeural", "rate": "+5%",
                                             "pitch": "-10Hz", "volume": 1, "faces": "right"}))
    m = cast["mèo"]
    assert (m.voice, m.rate, m.pitch, m.volume, m.faces) == ("vi-VN-NamMinhNeural", "+5%", "-10Hz", 1.0, "right")


def test_windows_does_not_search_current_dir_for_tools(monkeypatch):
    import importlib
    import sys

    from video_studio import media

    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    importlib.reload(media)
    import os
    assert os.environ.get("NoDefaultCurrentDirectoryInExePath") == "1"
