"""Cửa sổ "Viết kịch bản từ ý tưởng": gõ ý tưởng, app viết sẵn kịch bản để sửa rồi đưa vào tab Hoạt hình."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSpinBox, QVBoxLayout,
)

from .. import story_writer


class StoryDialog(QDialog):
    def __init__(self, parent=None, idea: str = "", offline: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Viết kịch bản từ ý tưởng")
        self.resize(720, 640)
        self.draft: story_writer.Draft | None = None
        self._seed = 0

        self.idea = QLineEdit(idea)
        self.idea.setPlaceholderText("vd. Hoàng tử ếch, 1 phút  •  Mèo và Chó đi câu cá, 2 phút")
        self.idea.returnPressed.connect(self._write)
        self.seconds = QSpinBox()
        self.seconds.setRange(0, story_writer.MAX_SECONDS)
        self.seconds.setSingleStep(15)
        self.seconds.setSuffix(" giây")
        self.seconds.setSpecialValueText("Theo ý tưởng (mặc định 60 giây)")
        self.offline = QCheckBox("Nhân vật dùng giọng offline (không cần mạng)")
        self.offline.setChecked(offline)
        self.offline.toggled.connect(lambda _on: self.draft and self._run())
        hint = QLabel("Truyện mẫu có sẵn: " + ", ".join(story_writer.tale_titles()) + ". Ý tưởng khác được "
                      "viết theo khung chung (mở đầu, gặp khó, cố gắng, thành công, bài học), tự chọn nền "
                      "và hoá trang theo tên con vật trong ý tưởng. App viết bằng mẫu câu có sẵn trên máy, "
                      "không gửi gì lên mạng.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")

        self.write_btn = QPushButton("Viết")
        self.write_btn.clicked.connect(self._write)
        self.again_btn = QPushButton("Viết bản khác")
        self.again_btn.setToolTip("Cùng ý tưởng, chọn cách nói khác cho các câu")
        self.again_btn.clicked.connect(self._again)
        self.again_btn.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(self.idea, 1)
        row.addWidget(self.write_btn)
        row.addWidget(self.again_btn)

        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Kịch bản sẽ hiện ở đây. Sửa tuỳ ý trước khi bấm “Dùng kịch bản này”.")
        self.text.textChanged.connect(self._update_estimate)
        self.info = QLabel("")
        self.info.setWordWrap(True)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Dùng kịch bản này")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Huỷ")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        form = QFormLayout()
        form.addRow("Ý tưởng", row)
        form.addRow("Độ dài", self.seconds)
        form.addRow("", self.offline)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.info)
        lay.addWidget(self.buttons)

    def script(self) -> str:
        return self.text.toPlainText()

    def title(self) -> str:
        return self.draft.title if self.draft else ""

    def _write(self):
        self._seed = 0
        self._run()

    def _again(self):
        self._seed += 1
        self._run()

    def _run(self):
        try:
            self.draft = story_writer.write_script(self.idea.text(), self.seconds.value() or None, self._seed,
                                                    offline=self.offline.isChecked())
        except ValueError as e:
            self.info.setText(str(e))
            return
        self.text.setPlainText(self.draft.script)  # gọi _update_estimate
        self.again_btn.setEnabled(True)

    def _update_estimate(self):
        script = self.script()
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(script.strip()))
        if not script.strip():
            self.info.setText("")
            return
        lines = [f"Dài khoảng {story_writer.estimate_seconds(script):.0f} giây khi bật giọng đọc (ước tính "
                 "theo số tiếng, video thật có thể lệch vài giây tuỳ giọng)."]
        lines += self.draft.notes if self.draft else []
        self.info.setText("\n".join(lines))
