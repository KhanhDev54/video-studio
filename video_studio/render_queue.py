"""Hàng đợi dựng: xếp nhiều video (mỗi việc một bộ cài đặt) rồi dựng lần lượt, ví dụ để chạy qua đêm.

Hàng đợi được lưu vào file JSON sau mỗi thay đổi, nên tắt app hoặc mất điện giữa chừng thì mở lại
vẫn còn; việc đang dựng dở trở lại trạng thái chờ. Một việc lỗi không làm dừng cả hàng: lỗi được ghi
lại cạnh việc đó và hàng đợi chạy tiếp việc sau. Bấm dừng thì việc đang dựng trở lại trạng thái chờ."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .pipeline import Cancelled, render_batch
from .scenes import render_scenes
from .settings import RenderSettings, margins_for

QUEUE_FILE = Path.home() / ".video_studio" / "queue.json"
KINDS = ("scenes", "cut")
PENDING, RUNNING, DONE, FAILED = "pending", "running", "done", "failed"
STATUSES = (PENDING, RUNNING, DONE, FAILED)
KIND_LABELS = {"scenes": "Hoạt hình", "cut": "Cắt ghép"}
STATUS_ICONS = {PENDING: "⏳", RUNNING: "▶", DONE: "✓", FAILED: "✗"}

Progress = Callable[[float, str], None]


def _noop(_f: float, _m: str) -> None:
    pass


def scene_outputs(settings: RenderSettings, out_dir: str | Path, base: str
                  ) -> list[tuple[RenderSettings, Path]]:
    """Các file một lần xuất hoạt hình sẽ ghi: bản chính, cộng bản Shorts 9:16 nếu bật và khung
    chính không phải khung dọc. Tên mới nếu file đã có, để không ghi đè video đã xuất."""
    out_dir = Path(out_dir)
    out, i = out_dir / f"{base}_hoathinh.mp4", 2
    while out.exists() or out.with_name(out.stem + "_shorts.mp4").exists():
        out, i = out_dir / f"{base}_hoathinh_{i}.mp4", i + 1
    jobs = [(settings, out)]
    if settings.scene.also_shorts and settings.output.width >= settings.output.height:
        shorts = RenderSettings.from_dict(settings.to_dict())
        margins_for(shorts, 1080, 1920)  # phụ đề chừa chỗ cho nút của Shorts như khi dựng thẳng 9:16
        shorts.output.width, shorts.output.height = 1080, 1920
        jobs.append((shorts, out.with_name(out.stem + "_shorts.mp4")))
    return jobs


@dataclass
class QueueJob:
    kind: str  # "scenes" (hoạt hình theo kịch bản) hoặc "cut" (cắt ghép footage)
    settings: dict  # RenderSettings.to_dict() lúc thêm vào hàng
    out_dir: str
    base_name: str = "video"
    clips: list[str] = field(default_factory=list)  # chỉ dùng cho "cut"
    count: int = 1  # số phiên bản, chỉ dùng cho "cut"
    label: str = ""
    status: str = PENDING
    message: str = ""
    outputs: list[str] = field(default_factory=list)
    started: float = 0.0
    finished: float = 0.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def render_settings(self) -> RenderSettings:
        return RenderSettings.from_dict(self.settings)

    @classmethod
    def from_dict(cls, data: dict) -> "QueueJob":
        """Đọc một việc từ file hàng đợi; file có thể bị sửa tay nên kiểm tra kỹ từng trường."""
        if not isinstance(data, dict):
            raise ValueError("Việc trong hàng đợi sai định dạng")
        kind, status = data.get("kind"), data.get("status", PENDING)
        if kind not in KINDS or status not in STATUSES:
            raise ValueError(f"Việc trong hàng đợi sai loại hoặc trạng thái: {kind!r}, {status!r}")
        settings = data.get("settings")
        RenderSettings.from_dict(settings)  # kiểm tra cài đặt như khi mở preset
        clips, outputs = data.get("clips", []), data.get("outputs", [])
        count = data.get("count", 1)
        strings = [data.get(k, "") for k in ("out_dir", "base_name", "label", "message", "id")]
        if (not all(isinstance(x, str) for x in strings)
                or not isinstance(clips, list) or not all(isinstance(c, str) for c in clips)
                or not isinstance(outputs, list) or not all(isinstance(o, str) for o in outputs)
                or isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 100):
            raise ValueError("Việc trong hàng đợi có trường sai kiểu")
        times = [data.get(k, 0.0) for k in ("started", "finished")]
        if not all(isinstance(t, (int, float)) and not isinstance(t, bool) for t in times):
            raise ValueError("Việc trong hàng đợi có thời gian sai kiểu")
        job = cls(kind=kind, settings=settings, out_dir=data.get("out_dir", ""),
                  base_name=data.get("base_name") or "video", clips=clips, count=count,
                  label=data.get("label", ""), status=status, message=data.get("message", ""),
                  outputs=outputs, started=float(times[0]), finished=float(times[1]))
        if data.get("id"):
            job.id = data["id"]
        return job

    def describe(self) -> str:
        """Một dòng cho danh sách: trạng thái, loại, tên, kết quả hoặc lỗi."""
        text = f"{STATUS_ICONS[self.status]} [{KIND_LABELS[self.kind]}] {self.label or self.base_name}"
        if self.label and self.label != self.base_name:  # hai việc cùng tiêu đề vẫn phân biệt được
            text += f" ({self.base_name})"
        silence = self.settings.get("cut", {}).get("remove_silence", False)  # chỉ có một cách cắt
        if self.kind == "cut" and self.count > 1 and not silence:
            text += f" ×{self.count}"
        if self.status == DONE:
            took = _duration(self.finished - self.started)
            text += f" · xong {len(self.outputs)} file" + (f" trong {took}" if took else "")
        elif self.message:
            text += f" · {self.message}"
        return text


def _duration(seconds: float) -> str:
    if seconds <= 0:
        return ""
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h} giờ {m} phút" if h else (f"{m} phút {s} giây" if m else f"{s} giây")


def job_label(settings: RenderSettings, kind: str, base: str) -> str:
    """Tên dễ nhận ra cho một việc: tiêu đề video, không có thì câu đầu kịch bản, rồi tên file."""
    if settings.title.text.strip():
        return settings.title.text.strip().splitlines()[0][:60]
    if kind == "scenes":
        for line in settings.scene.script.splitlines():
            line = line.strip()
            if line and not line.startswith(("[", "#")) and "=" not in line:
                head, sep, rest = line.partition(":")
                if sep and rest.strip() and len(head.split()) <= 4:  # "Kể: ...", "Mèo (vui): ..." -> bỏ tên
                    line = rest.strip()
                return line[:60]
    return base


def run_job(job: QueueJob, progress: Progress = _noop, cancel: threading.Event | None = None) -> list[Path]:
    """Dựng một việc. Tên file chọn lúc bắt đầu dựng để không ghi đè file xuất ra trong lúc chờ."""
    settings = job.render_settings()
    base = job.base_name.strip() or "video"
    if job.kind == "cut":
        if not job.clips:
            raise ValueError("Việc cắt ghép không có video nguồn")
        missing = [c for c in job.clips if not Path(c).is_file()]
        if missing:
            raise ValueError(f"Không tìm thấy video nguồn: {missing[0]}")
        return render_batch(job.clips, settings, job.out_dir, job.count, base, progress=progress, cancel=cancel)
    outputs = scene_outputs(settings, job.out_dir, base)
    done: list[Path] = []
    for k, (s, path) in enumerate(outputs):
        def sub(f: float, m: str, k=k) -> None:
            progress((k + f) / len(outputs), f"[{k + 1}/{len(outputs)}] {m}" if len(outputs) > 1 else m)
        done.append(render_scenes(s, path, progress=sub, cancel=cancel))
    return done


class RenderQueue:
    """Danh sách việc dựng, lưu ra file sau mỗi thay đổi. Giao diện thêm/xoá/đổi thứ tự trong lúc
    luồng dựng đang chạy hàng đợi, nên mọi thao tác đi qua một khoá."""

    def __init__(self, path: str | Path = QUEUE_FILE):
        self.path = Path(path)
        self.jobs: list[QueueJob] = []
        self.skipped = 0  # số việc hỏng trong file, bị bỏ qua khi mở
        self._lock = threading.RLock()
        self.load()

    # ---------- lưu / đọc ----------
    def load(self) -> None:
        with self._lock:
            self.jobs, self.skipped = [], 0
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return
            except (OSError, ValueError):
                self.skipped = 1
                return
            for item in data.get("jobs", []) if isinstance(data, dict) else []:
                try:
                    job = QueueJob.from_dict(item)
                except (ValueError, TypeError):
                    self.skipped += 1
                    continue
                if job.status == RUNNING:  # app tắt giữa chừng: dựng lại việc đó
                    job.status, job.message = PENDING, "Bị ngắt giữa chừng, sẽ dựng lại"
                self.jobs.append(job)

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}_{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps({"version": 1, "jobs": [asdict(j) for j in self.jobs]},
                                      ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)  # ghi một lần: mất điện giữa chừng không làm hỏng file cũ

    # ---------- sửa hàng đợi ----------
    def add(self, kind: str, settings: RenderSettings, out_dir: str | Path, base_name: str = "video", *,
            clips: list[str] | None = None, count: int = 1, label: str = "") -> QueueJob:
        if kind not in KINDS:
            raise ValueError(f"Loại việc không hợp lệ: {kind!r}")
        if kind == "cut" and not clips:
            raise ValueError("Việc cắt ghép cần ít nhất một video nguồn")
        base = base_name.strip() or "video"
        job = QueueJob(kind=kind, settings=settings.to_dict(), out_dir=str(out_dir), base_name=base,
                       clips=[str(c) for c in clips or []], count=max(1, min(100, int(count))),
                       label=label or job_label(settings, kind, base))
        with self._lock:
            self.jobs.append(job)
            self.save()
        return job

    def remove(self, job_id: str) -> bool:
        """Xoá một việc; việc đang dựng thì không xoá được (bấm dừng trước)."""
        with self._lock:
            for i, job in enumerate(self.jobs):
                if job.id == job_id and job.status != RUNNING:
                    del self.jobs[i]
                    self.save()
                    return True
        return False

    def move(self, job_id: str, step: int) -> bool:
        with self._lock:
            ids = [j.id for j in self.jobs]
            if job_id not in ids:
                return False
            i = ids.index(job_id)
            k = i + step
            if not 0 <= k < len(self.jobs):
                return False
            self.jobs[i], self.jobs[k] = self.jobs[k], self.jobs[i]
            self.save()
            return True

    def retry(self, job_id: str) -> bool:
        """Đưa việc lỗi (hoặc đã xong) về hàng chờ để dựng lại."""
        with self._lock:
            for job in self.jobs:
                if job.id == job_id and job.status in (DONE, FAILED):
                    job.status, job.message, job.outputs = PENDING, "", []
                    self.save()
                    return True
        return False

    def clear_finished(self) -> int:
        with self._lock:
            before = len(self.jobs)
            self.jobs = [j for j in self.jobs if j.status not in (DONE, FAILED)]
            self.save()
            return before - len(self.jobs)

    def snapshot(self) -> list[QueueJob]:
        """Bản sao để giao diện vẽ danh sách mà không giữ khoá."""
        with self._lock:
            return [QueueJob(**asdict(j)) for j in self.jobs]

    def pending_count(self) -> int:
        with self._lock:
            return sum(j.status == PENDING for j in self.jobs)

    def _next(self) -> QueueJob | None:
        with self._lock:
            return next((j for j in self.jobs if j.status == PENDING), None)

    # ---------- chạy ----------
    def run(self, progress: Progress = _noop, cancel: threading.Event | None = None,
            runner: Callable[..., list[Path]] = run_job) -> tuple[int, int]:
        """Dựng lần lượt mọi việc đang chờ, kể cả việc được thêm vào trong lúc chạy.
        Trả (số việc xong, số việc lỗi). Bấm dừng: việc đang dựng trở lại hàng chờ, rồi Cancelled."""
        done = failed = 0
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            job = self._next()
            if job is None:
                return done, failed
            with self._lock:
                job.status, job.message, job.outputs = RUNNING, "Đang dựng", []
                job.started, job.finished = time.time(), 0.0
                self.save()
            position = done + failed + 1
            total = position + self.pending_count()
            name = job.label or job.base_name

            def sub(f: float, m: str) -> None:
                progress(f, f"Việc {position}/{total} · {name}: {m}")

            progress(0.0, f"Việc {position}/{total} · {name}")
            try:
                outputs = runner(job, sub, cancel)
            except Cancelled:
                with self._lock:
                    job.status, job.message = PENDING, "Đã dừng giữa chừng, sẽ dựng lại"
                    self.save()
                raise
            except Exception as e:  # một việc lỗi không làm dừng cả hàng đợi chạy qua đêm
                with self._lock:
                    job.status, job.message, job.finished = FAILED, f"Lỗi: {e}", time.time()
                    self.save()
                failed += 1
                continue
            with self._lock:
                job.status, job.message, job.finished = DONE, "", time.time()
                job.outputs = [str(p) for p in outputs]
                self.save()
            done += 1
