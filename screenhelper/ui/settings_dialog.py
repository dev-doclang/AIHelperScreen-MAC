"""Hộp thoại cấu hình trực tiếp tại máy Mac (khóa mật khẩu SHA-256 có salt, tách Model chính & Model nhanh)."""
from __future__ import annotations

import hashlib
import hmac
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
import yaml

from ..config import Config, user_data_dir
from ..llm.client import LLMClient

_SETTINGS_PW_SALT = "AIScreenHelper_CfgLock_v1:"
_SETTINGS_PW_SHA256 = "0a3b11df2259b865d1a6e8a6cc4a7c9b4e13d1cbbe3047c1108328bd0c0c9083"


def verify_settings_password(candidate: str) -> bool:
    """Kiểm tra mật khẩu quản trị cố định (so khớp hằng thời gian) để mở Cấu hình kết nối AI."""
    digest = hashlib.sha256((_SETTINGS_PW_SALT + (candidate or "")).encode("utf-8")).hexdigest()
    return hmac.compare_digest(digest, _SETTINGS_PW_SHA256)


SETTINGS_DARK_QSS = """
QDialog {
    background-color: #111114;
    color: #F4F4F5;
    font-family: ".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Segoe UI";
}
QLabel { color: #A1A1AA; font-size: 12px; font-weight: 500; }
QLabel#sectionHint { color: #71717A; font-size: 11.5px; }
QLineEdit, QPlainTextEdit {
    background-color: #18181E;
    color: #F4F4F5;
    border: 1px solid #2A2A34;
    border-radius: 7px;
    padding: 6px 9px;
    font-size: 12.5px;
}
QLineEdit:focus, QPlainTextEdit:focus {
    border-color: #52525E;
}
QPushButton {
    background-color: #1D1D24;
    color: #E4E4E7;
    border: 1px solid #2E2E38;
    border-radius: 7px;
    padding: 6px 14px;
    font-size: 12px;
}
QPushButton:hover { background-color: #26262F; }
QPushButton#linkToggle {
    background: transparent;
    border: none;
    color: #71717A;
    text-align: left;
    padding: 2px 0;
    font-size: 11.5px;
}
QPushButton#linkToggle:hover { color: #D4D4D8; }
QPushButton#primaryBtn {
    background-color: #F4F4F5;
    color: #09090B;
    border: none;
    font-weight: 600;
}
"""


class SettingsPasswordDialog(QDialog):
    """Hộp thoại xác thực mật khẩu trước khi mở Cấu hình kết nối AI."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowCloseButtonHint,
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle("Xác thực cấu hình AI")
        self.setFixedWidth(360)
        self.setStyleSheet(SETTINGS_DARK_QSS)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hint = QLabel("Nhập mật khẩu quản trị để mở Cấu hình kết nối AI:")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_edit.setPlaceholderText("Mật khẩu")
        self.pw_edit.returnPressed.connect(self._check)
        lay.addWidget(self.pw_edit)

        self.err_lbl = QLabel("")
        self.err_lbl.setStyleSheet("color: #F87171; font-size: 11.5px;")
        self.err_lbl.hide()
        lay.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_cancel)

        self.btn_ok = QPushButton("Mở khóa")
        self.btn_ok.setObjectName("primaryBtn")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._check)
        btns.addWidget(self.btn_ok)
        lay.addLayout(btns)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.pw_edit.setFocus()

    def _check(self) -> None:
        if verify_settings_password(self.pw_edit.text()):
            self.err_lbl.hide()
            self.accept()
            return
        self.err_lbl.setText("Mật khẩu không đúng. Vui lòng thử lại.")
        self.err_lbl.show()
        self.pw_edit.selectAll()
        self.pw_edit.setFocus()


class SettingsDialog(QDialog):
    saved = Signal()
    _probe_done = Signal(bool, str)

    def __init__(self, config: Config, parent: QWidget | None = None) -> None:
        super().__init__(
            None,
            Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowCloseButtonHint,
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle("Cấu hình kết nối AI (macOS Client)")
        self.setMinimumWidth(496)
        self.setStyleSheet(SETTINGS_DARK_QSS)
        self._cfg = config
        self._probe_done.connect(self._on_probe_done)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        layout.addWidget(QLabel("API Base URL (máy chủ AI)"))
        self.url_edit = QLineEdit(str(config.llm.get("base_url", "")))
        self.url_edit.setPlaceholderText("http://192.168.10.65:8000/v1")
        layout.addWidget(self.url_edit)

        layout.addWidget(QLabel("API Key"))
        self.key_edit = QLineEdit(str(config.llm.get("api_key", "")))
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Nhập API Key")
        layout.addWidget(self.key_edit)

        row_models = QHBoxLayout()
        col_main = QVBoxLayout()
        col_main.addWidget(QLabel("Model chính (phân tích lỗi)"))
        self.model_edit = QLineEdit(str(config.llm.get("model", "qwen3.5-9b")))
        self.model_edit.setPlaceholderText("vd: qwen3.5-9b")
        col_main.addWidget(self.model_edit)
        row_models.addLayout(col_main, 1)

        col_fast = QVBoxLayout()
        col_fast.addWidget(QLabel("Model nhanh (gợi ý, để trống = dùng chung)"))
        self.fast_model_edit = QLineEdit(str(config.llm.get("fast_model", "")))
        self.fast_model_edit.setPlaceholderText("vd: qwen-fast")
        col_fast.addWidget(self.fast_model_edit)
        row_models.addLayout(col_fast, 1)
        layout.addLayout(row_models)

        has_fast_ep = bool(str(config.llm.get("fast_base_url") or "").strip() or str(config.llm.get("fast_api_key") or "").strip())
        self.btn_fast_ep = QPushButton(
            ("▾ " if has_fast_ep else "▸ ") + "Máy chủ / API Key riêng cho Model nhanh (tùy chọn)"
        )
        self.btn_fast_ep.setObjectName("linkToggle")
        self.btn_fast_ep.clicked.connect(self._toggle_fast_ep)
        layout.addWidget(self.btn_fast_ep)

        self.fast_ep_box = QWidget()
        fe_lay = QVBoxLayout(self.fast_ep_box)
        fe_lay.setContentsMargins(0, 0, 0, 2)
        fe_lay.setSpacing(6)
        fe_lay.addWidget(QLabel("Fast API Base URL (để trống = dùng chung URL chính)"))
        self.fast_url_edit = QLineEdit(str(config.llm.get("fast_base_url", "")))
        self.fast_url_edit.setPlaceholderText("http://192.168.10.65:8001/v1")
        fe_lay.addWidget(self.fast_url_edit)
        fe_lay.addWidget(QLabel("Fast API Key (để trống = dùng chung API Key chính)"))
        self.fast_key_edit = QLineEdit(str(config.llm.get("fast_api_key", "")))
        self.fast_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        fe_lay.addWidget(self.fast_key_edit)
        self.fast_ep_box.setVisible(has_fast_ep)
        layout.addWidget(self.fast_ep_box)

        row_misc = QHBoxLayout()
        col_h = QVBoxLayout()
        col_h.addWidget(QLabel("Phím tắt kích hoạt (vd: cmd+shift+space)"))
        self.hotkey_edit = QLineEdit(str(config.get("ui.hotkey", "cmd+shift+space")))
        col_h.addWidget(self.hotkey_edit)
        row_misc.addLayout(col_h, 1)

        col_e = QVBoxLayout()
        col_e.addWidget(QLabel("Email nhận phiếu IT"))
        self.it_email_edit = QLineEdit(str(config.get("it.email", "helpdesk@anhkhuewatch.com.vn")))
        col_e.addWidget(self.it_email_edit)
        row_misc.addLayout(col_e, 1)
        layout.addLayout(row_misc)

        layout.addWidget(QLabel("Tên bộ phận liên hệ IT"))
        self.it_edit = QLineEdit(str(config.get("it.contact", "Bộ phận IT Helpdesk")))
        layout.addWidget(self.it_edit)

        existing_sources = config.get("central.sources", []) or []
        existing_feed = str(config.get("update.feed_url", "") or "").strip()
        has_adv = bool(existing_sources or existing_feed)
        self.btn_adv = QPushButton(
            ("▾ " if has_adv else "▸ ") + "Cập nhật từ xa & Nguồn đồng bộ tập trung (Tùy chọn nâng cao)"
        )
        self.btn_adv.setObjectName("linkToggle")
        self.btn_adv.clicked.connect(self._toggle_advanced)
        layout.addWidget(self.btn_adv)

        self.adv_box = QWidget()
        adv_lay = QVBoxLayout(self.adv_box)
        adv_lay.setContentsMargins(0, 0, 0, 0)
        adv_lay.setSpacing(4)
        adv_lay.addWidget(QLabel("Địa chỉ kiểm tra cập nhật tự động cho macOS (chứa version.json + gói .zip)"))
        self.update_url_edit = QLineEdit(existing_feed)
        self.update_url_edit.setPlaceholderText("https://updatemac.doclang.io.vn/")
        adv_lay.addWidget(self.update_url_edit)

        row_upd_auth = QHBoxLayout()
        col_uu = QVBoxLayout()
        col_uu.addWidget(QLabel("Tài khoản tải cập nhật (nếu có)"))
        self.update_user_edit = QLineEdit(str(config.get("update.username", "") or ""))
        self.update_user_edit.setPlaceholderText("vd: akw")
        col_uu.addWidget(self.update_user_edit)
        row_upd_auth.addLayout(col_uu, 1)

        col_up = QVBoxLayout()
        col_up.addWidget(QLabel("Mật khẩu tải cập nhật"))
        self.update_pass_edit = QLineEdit(str(config.get("update.password", "") or ""))
        self.update_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        col_up.addWidget(self.update_pass_edit)
        row_upd_auth.addLayout(col_up, 1)
        adv_lay.addLayout(row_upd_auth)

        hint = QLabel("Nguồn tập trung (để trống nếu chỉ dùng cấu hình tại máy Mac này; cấu hình tại máy luôn được ưu tiên hơn):")
        hint.setObjectName("sectionHint")
        hint.setWordWrap(True)
        adv_lay.addWidget(hint)
        self.sources_edit = QPlainTextEdit("\n".join(existing_sources))
        self.sources_edit.setPlaceholderText("http://192.168.10.65:7020/central/\n/Volumes/AIScreenHelper/central")
        self.sources_edit.setFixedHeight(56)
        adv_lay.addWidget(self.sources_edit)
        self.adv_box.setVisible(has_adv)
        layout.addWidget(self.adv_box)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QHBoxLayout()
        self.btn_test = QPushButton("Kiểm tra kết nối")
        self.btn_test.clicked.connect(self._test_conn)
        btns.addWidget(self.btn_test)
        btns.addStretch(1)

        btn_cancel = QPushButton("Đóng")
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_cancel)

        btn_save = QPushButton("Lưu cấu hình")
        btn_save.setObjectName("primaryBtn")
        btn_save.setDefault(True)
        btn_save.clicked.connect(self._save)
        btns.addWidget(btn_save)
        layout.addLayout(btns)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()

    def _toggle_fast_ep(self) -> None:
        vis = not self.fast_ep_box.isVisible()
        self.fast_ep_box.setVisible(vis)
        self.btn_fast_ep.setText(
            ("▾ " if vis else "▸ ") + "Máy chủ / API Key riêng cho Model nhanh (tùy chọn)"
        )
        self.adjustSize()

    def _toggle_advanced(self) -> None:
        vis = not self.adv_box.isVisible()
        self.adv_box.setVisible(vis)
        self.btn_adv.setText(
            ("▾ " if vis else "▸ ") + "Cập nhật từ xa & Nguồn đồng bộ tập trung (Tùy chọn nâng cao)"
        )
        self.adjustSize()

    def _test_conn(self) -> None:
        url = self.url_edit.text().strip()
        key = self.key_edit.text().strip()
        model = self.model_edit.text().strip() or "qwen3.5-9b"
        fast_model = self.fast_model_edit.text().strip()
        fast_url = self.fast_url_edit.text().strip() or url
        fast_key = self.fast_key_edit.text().strip() or key

        self.btn_test.setEnabled(False)
        self.status_lbl.setStyleSheet("color: #60A5FA;")
        self.status_lbl.setText("Đang kiểm tra kết nối máy chủ AI...")

        def run() -> None:
            parts: list[str] = []
            ok_all = True
            try:
                cli = LLMClient(base_url=url, api_key=key, model=model, timeout_s=15, max_tokens=30)
                res = cli.chat_stream([{"role": "user", "content": "Trả lời ngắn: OK"}])
                parts.append(f"Model chính ({model}): OK ({res.elapsed_s}s)")
            except Exception as e:
                ok_all = False
                parts.append(f"Model chính ({model}): LỖI — {e}")

            if fast_model or fast_url != url:
                fm = fast_model or model
                try:
                    fcli = LLMClient(base_url=fast_url, api_key=fast_key, model=fm, timeout_s=12, max_tokens=30)
                    fres = fcli.chat_stream([{"role": "user", "content": "Trả lời ngắn: OK"}])
                    parts.append(f"Model nhanh ({fm}): OK ({fres.elapsed_s}s)")
                except Exception as e:
                    ok_all = False
                    parts.append(f"Model nhanh ({fm}): LỖI — {e}")

            self._probe_done.emit(ok_all, "\n".join(parts))

        threading.Thread(target=run, daemon=True).start()

    def _on_probe_done(self, ok: bool, msg: str) -> None:
        self.btn_test.setEnabled(True)
        self.status_lbl.setStyleSheet("color: #34D399;" if ok else "color: #F87171;")
        self.status_lbl.setText(msg)

    def _save(self) -> None:
        sources = [ln.strip() for ln in self.sources_edit.toPlainText().splitlines() if ln.strip()]
        override = {
            "llm": {
                "base_url": self.url_edit.text().strip().rstrip("/"),
                "api_key": self.key_edit.text().strip(),
                "model": self.model_edit.text().strip() or "qwen3.5-9b",
                "fast_model": self.fast_model_edit.text().strip(),
                "fast_base_url": self.fast_url_edit.text().strip().rstrip("/"),
                "fast_api_key": self.fast_key_edit.text().strip(),
            },
            "ui": {"hotkey": self.hotkey_edit.text().strip() or "cmd+shift+space"},
            "it": {
                "contact": self.it_edit.text().strip() or "Bộ phận IT Helpdesk",
                "email": self.it_email_edit.text().strip() or "helpdesk@anhkhuewatch.com.vn",
            },
            "central": {"sources": sources},
            "update": {
                "feed_url": self.update_url_edit.text().strip(),
                "username": self.update_user_edit.text().strip(),
                "password": self.update_pass_edit.text(),
            },
        }
        out_path = user_data_dir() / "config.yaml"
        out_path.write_text(yaml.safe_dump(override, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.saved.emit()
        self.accept()
