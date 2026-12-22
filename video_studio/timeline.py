"""Xuất các đoạn đã cắt thành timeline XML (Final Cut Pro 7 XML / xmeml) để dựng tiếp trong
Premiere Pro hoặc DaVinci Resolve: mỗi đoạn là một clip trỏ về file gốc, đúng điểm vào/ra, nối
liền nhau. Ý tưởng từ auto-editor (public domain); định dạng do Apple công bố, Premiere
(File > Import) và Resolve (File > Import > Timeline) đều đọc được.

Timeline chỉ có các đoạn cắt từ footage gốc; tiêu đề, phụ đề, giọng đọc và nhạc nền không có
trong đó (phụ đề dùng file .srt xuất kèm)."""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from .planner import Segment


def _rate(fps: int) -> str:
    return f"<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>"


def _pathurl(path: Path) -> str:
    # Premiere cần dạng file://localhost/...; as_uri() đã mã hoá dấu cách và chữ có dấu.
    return "file://localhost/" + Path(path).resolve().as_uri().removeprefix("file://").lstrip("/")


def build_xmeml(segments: list[Segment], infos: dict, fps: int, width: int, height: int,
                name: str = "Video Studio") -> str:
    """`infos`: Path -> media.MediaInfo (độ dài, có âm thanh không, kích thước của file gốc).
    Mọi mốc tính theo số khung ở `fps` của video xuất."""
    files: dict[Path, str] = {}
    video, audio = [], {1: [], 2: []}
    pos = 0
    for n, seg in enumerate(segments, 1):
        info = infos[seg.path]
        a, b = round(seg.start * fps), round((seg.start + seg.duration) * fps)
        if b <= a:
            continue
        length = round(info.duration * fps)
        if seg.path not in files:
            fid = f"file-{len(files) + 1}"
            files[seg.path] = fid
            media = (f"<video><samplecharacteristics><width>{info.width}</width><height>{info.height}</height>"
                     f"</samplecharacteristics></video>")
            if info.has_audio:
                media += ("<audio><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate>"
                          "</samplecharacteristics><channelcount>2</channelcount></audio>")
            file_xml = (f'<file id="{fid}"><name>{escape(seg.path.name)}</name>'
                        f"<pathurl>{escape(_pathurl(seg.path))}</pathurl>{_rate(fps)}"
                        f"<duration>{length}</duration><media>{media}</media></file>")
        else:
            file_xml = f'<file id="{files[seg.path]}"/>'
        common = (f"<name>{escape(seg.path.name)}</name><enabled>TRUE</enabled><duration>{length}</duration>"
                  f"{_rate(fps)}<start>{pos}</start><end>{pos + b - a}</end><in>{a}</in><out>{b}</out>")
        video.append(f'<clipitem id="clip-v{n}">{common}{file_xml}</clipitem>')
        if info.has_audio:
            for ch in (1, 2):
                audio[ch].append(f'<clipitem id="clip-a{ch}-{n}">{common}<file id="{files[seg.path]}"/>'
                                 f"<sourcetrack><mediatype>audio</mediatype><trackindex>{ch}</trackindex>"
                                 f"</sourcetrack></clipitem>")
        pos += b - a
    tracks_a = "".join(f"<track>{''.join(audio[ch])}</track>" for ch in (1, 2))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
            f'<sequence id="sequence-1"><name>{escape(name)}</name><duration>{pos}</duration>{_rate(fps)}'
            "<media><video><format><samplecharacteristics>"
            f"{_rate(fps)}<width>{width}</width><height>{height}</height>"
            "<pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>"
            f"<track>{''.join(video)}</track></video>"
            "<audio><format><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate>"
            f"</samplecharacteristics></format>{tracks_a}</audio></media></sequence></xmeml>\n")


def write_timeline(segments: list[Segment], infos: dict, fps: int, width: int, height: int,
                   video: Path) -> Path:
    path = video.with_name(video.stem + "_timeline.xml")
    path.write_text(build_xmeml(segments, infos, fps, width, height, video.stem), encoding="utf-8")
    return path
