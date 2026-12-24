"""Bộ đệm cảnh đã dựng: sửa một cảnh trong kịch bản rồi dựng lại thì chỉ cảnh đó được dựng lại.

Mỗi cảnh (các đoạn quay scene_NNN_KK.mp4, gồm hình và lời đọc của cảnh) được lưu theo một khoá
băm từ mọi thứ quyết định nội dung của nó: lời thoại và biểu cảm, file ảnh nền, file giọng đọc,
file của nhân vật xuất hiện trong cảnh, cài đặt khung hình và chuyển động, vị trí cảnh trong kịch
bản (nhịp chớp mắt, kiểu zoom/lia đổi theo vị trí) và mã nguồn của app. Đổi bất kỳ thứ nào thì khoá
đổi theo, cảnh được dựng lại; tiêu đề, phụ đề, nhạc nền được vẽ ở bước ghép nên không nằm trong khoá.

Bộ đệm nằm ở `~/.video_studio/scene_cache` (hoặc biến VSTUDIO_SCENE_CACHE), tự dọn cảnh dùng lâu
nhất khi vượt CACHE_LIMIT. Xoá cả thư mục lúc nào cũng được. Đặt VSTUDIO_SCENE_CACHE=off để tắt.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

CACHE_LIMIT = 2 * 1024 ** 3  # dung lượng tối đa, byte
_VERSION = 1  # tăng khi đổi cách lưu


def cache_dir() -> Path | None:
    """Thư mục bộ đệm, None khi bị tắt (VSTUDIO_SCENE_CACHE=off)."""
    env = os.environ.get("VSTUDIO_SCENE_CACHE", "").strip()
    if env.lower() in ("off", "0", "false", "no"):
        return None
    return Path(env) if env else Path.home() / ".video_studio" / "scene_cache"


@lru_cache(maxsize=1)
def code_version() -> str:
    """Băm mã nguồn của app (trừ giao diện): cập nhật app thì cảnh cũ không bị dùng lại sai."""
    h = hashlib.sha256()
    root = Path(__file__).resolve().parent
    for p in sorted(root.rglob("*.py")):
        if "gui" in p.relative_to(root).parts:
            continue
        h.update(p.relative_to(root).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()


class Fingerprints:
    """Băm nội dung file và thư mục, nhớ kết quả trong một lượt dựng (file chỉ đọc một lần).
    Theo nội dung chứ không theo tên hay ngày sửa: nhân vật hoá trang được vẽ lại vào thư mục tạm
    vẫn khớp, ảnh bị thay bằng ảnh khác cùng tên thì không khớp."""

    def __init__(self) -> None:
        self._memo: dict[tuple[str, str], str] = {}

    def file(self, path: str | Path | None) -> str | None:
        if path is None:
            return None
        key = ("f", str(path))
        if key not in self._memo:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            self._memo[key] = h.hexdigest()
        return self._memo[key]

    def folder(self, path: str | Path) -> str:
        key = ("d", str(path))
        if key not in self._memo:
            root = Path(path)
            h = hashlib.sha256()
            for p in sorted(root.rglob("*")):
                if p.is_file() and not p.name.startswith("."):
                    h.update(p.relative_to(root).as_posix().encode())
                    h.update(self.file(p).encode())
            self._memo[key] = h.hexdigest()
        return self._memo[key]


def make_key(parts: dict[str, Any]) -> str:
    data = json.dumps([_VERSION, code_version(), parts], ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def get(key: str, count: int, work: Path, stem: str) -> list[Path] | None:
    """Chép `count` đoạn đã lưu của cảnh vào `work` (tên stem_KK.mp4). Không có hoặc thiếu -> None."""
    d = cache_dir()
    if d is None:
        return None
    meta = d / f"{key}.json"
    try:
        if json.loads(meta.read_text(encoding="utf-8")).get("parts") != count:
            return None
        out = []
        for k in range(count):
            src, dst = d / f"{key}_{k:02d}.mp4", work / f"{stem}_{k:02d}.mp4"
            shutil.copyfile(src, dst)
            out.append(dst)
            os.utime(src)  # đánh dấu mới dùng để không bị dọn
        os.utime(meta)
    except (OSError, ValueError, TypeError, AttributeError):  # thiếu file, hỏng, đang bị ghi
        return None
    return out


def put(key: str, parts: list[Path]) -> None:
    """Lưu các đoạn của một cảnh vừa dựng xong. Lỗi ghi bộ đệm không làm hỏng việc dựng video."""
    d = cache_dir()
    if d is None:
        return
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = f".{os.getpid()}_{threading.get_ident()}.tmp"
        for k, p in enumerate(parts):  # ghi file tạm rồi đổi tên, file .json ghi sau cùng
            shutil.copyfile(p, d / f"{key}_{k:02d}.mp4{tmp}")
            os.replace(d / f"{key}_{k:02d}.mp4{tmp}", d / f"{key}_{k:02d}.mp4")
        (d / f"{key}.json{tmp}").write_text(json.dumps({"parts": len(parts)}), encoding="utf-8")
        os.replace(d / f"{key}.json{tmp}", d / f"{key}.json")
        prune(d)
    except OSError:
        pass


def prune(d: Path, limit: int = CACHE_LIMIT) -> None:
    """Xoá cảnh dùng lâu nhất (theo ngày sửa của file .json) cho tới khi tổng dung lượng <= limit."""
    groups: dict[str, list[Path]] = {}
    for p in d.iterdir():
        if p.is_file():
            groups.setdefault(p.name[:64], []).append(p)
    sizes = {k: sum(p.stat().st_size for p in ps) for k, ps in groups.items()}
    total = sum(sizes.values())

    def used(k: str) -> float:
        meta = d / f"{k}.json"
        return meta.stat().st_mtime if meta.is_file() else 0.0  # cảnh dở dang dọn trước

    for k in sorted(groups, key=used):
        if total <= limit:
            break
        for p in groups[k]:
            p.unlink(missing_ok=True)
        total -= sizes[k]
