"""Tasks & Campaigns Tab — multi-threaded dispatcher UI and real-time logs."""
from __future__ import annotations

import json
from typing import Any

from PyQt6.QtCore import QObject, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from tikauto.core.browser.manager import BrowserManager
from tikauto.core.workers.engine import WorkerEngine
from tikauto.core.workers.models import Job, JobEvent, JobStatus, LogLevel
from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.integrations.campaign_sender import (
    distribute_targets_to_accounts,
    load_collected_targets_for_campaign,
    parse_manual_targets,
)
from tikauto.integrations.registry import get_available_adapters

_STATUS_COLORS: dict[JobStatus, tuple[str, str]] = {
    JobStatus.QUEUED: ("#6c757d", "#e9ecef"),       # Xám
    JobStatus.RUNNING: ("#0d6efd", "#cfe2ff"),      # Xanh dương
    JobStatus.PAUSED: ("#fd7e14", "#ffe5d0"),       # Cam
    JobStatus.COMPLETED: ("#198754", "#d1e7dd"),    # Xanh lá
    JobStatus.STOPPED: ("#dc3545", "#f8d7da"),      # Đỏ nhạt
    JobStatus.FAILED: ("#842029", "#f5c2c7"),       # Đỏ đậm
    JobStatus.INTERRUPTED: ("#664d03", "#fff3cd"),  # Vàng đất
}

_STATUS_VN: dict[JobStatus, str] = {
    JobStatus.QUEUED: "Chờ chạy",
    JobStatus.RUNNING: "Đang chạy",
    JobStatus.PAUSED: "Tạm dừng",
    JobStatus.COMPLETED: "Hoàn thành",
    JobStatus.STOPPED: "Đã dừng",
    JobStatus.FAILED: "Lỗi",
    JobStatus.INTERRUPTED: "Bị ngắt",
}

_LEVEL_COLORS: dict[LogLevel, str] = {
    LogLevel.DEBUG: "#6c757d",
    LogLevel.INFO: "#0d6efd",
    LogLevel.WARNING: "#d97706",
    LogLevel.ERROR: "#dc3545",
}


class _EngineBridge(QObject):
    """Bridges non-Qt WorkerEngine callbacks onto Qt GUI thread safely via signals."""
    job_event_received = pyqtSignal(object)
    job_status_changed = pyqtSignal(str, object, float)
    queue_updated = pyqtSignal()


class _SelectAccountsDialog(QDialog):
    """Dialog to pick which active accounts and which task kind to run in a campaign."""

    def __init__(
        self,
        owner_user_id: str,
        db: LocalDatabase,
        available_tasks: list[tuple[str, str, str]],
        initial_kind: str = "account_health",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Khởi tạo chiến dịch tác vụ")
        self.setMinimumSize(600, 660)
        self.resize(660, 810)
        self._owner = owner_user_id
        self._db = db
        self._available_tasks = available_tasks
        self._initial_kind = initial_kind
        self._selected_ids: list[str] = []
        self._selected_kind: str = initial_kind
        self._config: dict[str, Any] = {}
        self._per_account_configs: dict[str, dict[str, Any]] = {}
        self._campaign_summary: dict[str, Any] = {}
        self._checkboxes: list[tuple[QCheckBox, str]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QDialog { background: #f3f5fb; }
            QLabel { color: #1d2640; font-size: 13px; }
            QLabel#title { font-size: 16px; font-weight: 700; color: #1d2640; }
            QLabel#muted { color: #66718a; font-size: 12px; }
            QScrollArea { border: 1px solid #d8deea; border-radius: 6px; background: white; }
            QComboBox {
                min-height: 34px;
                padding: 0 10px;
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
                font-weight: 600;
            }
            QComboBox QAbstractItemView {
                background-color: #ffffff;
                color: #1d2640;
                border: 1px solid #d8deea;
                selection-background-color: #ede9fe;
                selection-color: #3b28cc;
            }
            QGroupBox {
                font-weight: 700;
                color: #1d2640;
                border: 1px solid #d8deea;
                border-radius: 8px;
                margin-top: 10px;
                padding-top: 14px;
                background-color: #ffffff;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px;
                color: #5145ce;
                font-size: 13px;
                font-weight: 700;
            }
            QSpinBox, QDoubleSpinBox {
                min-height: 30px;
                padding: 0 6px;
                border: 1px solid #d8deea;
                border-radius: 5px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
                font-weight: 600;
            }
            QLineEdit {
                min-height: 32px;
                padding: 0 10px;
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
            }
            QLineEdit:focus { border-color: #5145ce; }
            QCheckBox { color: #1d2640; font-size: 13px; spacing: 6px; }
            QTextEdit {
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 12px;
                padding: 6px;
            }
            QPushButton { min-height: 32px; padding: 0 12px; border-radius: 6px;
                          border: 1px solid #d8deea; background: white; color: #33405a; }
            QPushButton:hover { background: #f2f0ff; }
            QPushButton#primary { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#primary:hover { background: #4034b3; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        title = QLabel("Cấu hình & Khởi chạy chiến dịch")
        title.setObjectName("title")
        layout.addWidget(title)

        # Task Selection
        task_box = QVBoxLayout()
        task_box.setSpacing(4)
        task_box.addWidget(QLabel("Loại tác vụ thực thi:"))
        self._task_combo = QComboBox()
        for kind, name, desc in self._available_tasks:
            self._task_combo.addItem(f"{name} [{kind}]", kind)
        # Select initial if exists
        idx = self._task_combo.findData(self._initial_kind)
        if idx >= 0:
            self._task_combo.setCurrentIndex(idx)
        self._task_combo.currentIndexChanged.connect(self._on_task_changed)
        task_box.addWidget(self._task_combo)

        self._task_desc_label = QLabel("")
        self._task_desc_label.setObjectName("muted")
        self._task_desc_label.setWordWrap(True)
        task_box.addWidget(self._task_desc_label)
        layout.addLayout(task_box)

        # -------------------------------------------------------------------
        # Scenario Configuration Box (Specifically for account_warming)
        # -------------------------------------------------------------------
        self._warming_box = QGroupBox("⚙ Cấu hình kịch bản Nuôi nick & Tương tác")
        w_layout = QFormLayout(self._warming_box)
        w_layout.setContentsMargins(12, 14, 12, 12)
        w_layout.setSpacing(10)

        # 1. Duration
        self._duration_spin = QSpinBox()
        self._duration_spin.setRange(1, 360)
        self._duration_spin.setValue(5)
        self._duration_spin.setSuffix(" phút")
        w_layout.addRow("Thời lượng chạy:", self._duration_spin)

        # 2. Probability Row (Like & Comment)
        prob_row = QHBoxLayout()
        self._like_spin = QSpinBox()
        self._like_spin.setRange(0, 100)
        self._like_spin.setValue(30)
        self._like_spin.setSuffix(" %")
        prob_row.addWidget(QLabel("Thả tim:"))
        prob_row.addWidget(self._like_spin)
        prob_row.addSpacing(15)

        self._comment_spin = QSpinBox()
        self._comment_spin.setRange(0, 100)
        self._comment_spin.setValue(15)
        self._comment_spin.setSuffix(" %")
        prob_row.addWidget(QLabel("Bình luận:"))
        prob_row.addWidget(self._comment_spin)
        prob_row.addStretch()
        w_layout.addRow("Xác suất tương tác:", prob_row)

        # 3. Delay Range
        delay_row = QHBoxLayout()
        self._min_delay_spin = QSpinBox()
        self._min_delay_spin.setRange(1, 120)
        self._min_delay_spin.setValue(3)
        self._min_delay_spin.setSuffix(" giây")
        delay_row.addWidget(QLabel("Từ:"))
        delay_row.addWidget(self._min_delay_spin)
        delay_row.addSpacing(10)

        self._max_delay_spin = QSpinBox()
        self._max_delay_spin.setRange(2, 300)
        self._max_delay_spin.setValue(8)
        self._max_delay_spin.setSuffix(" giây")
        delay_row.addWidget(QLabel("Đến:"))
        delay_row.addWidget(self._max_delay_spin)
        delay_row.addStretch()
        w_layout.addRow("Khoảng nghỉ xem video:", delay_row)

        # 4. Comments Pool with Spin Text
        self._comments_text = QTextEdit()
        self._comments_text.setPlaceholderText("Nhập nội dung bình luận (hỗ trợ Spin Text {A|B}, mỗi dòng 1 mẫu)...")
        self._comments_text.setPlainText(
            "{Video hay quá|Tuyệt vời|Quá đỉnh|Hay thật sự} {ạ|bạn ơi|shop ơi|nè} {❤️|👍|🔥}\n"
            "{Nội dung rất ý nghĩa|Rất hữu ích|Học hỏi được nhiều} {cảm ơn bạn|chúc bạn ngày mới tốt lành}!\n"
            "{Thả tim cho bạn|Ủng hộ kênh nhé|Theo dõi nhau nhé} {bạn ơi|ạ}!"
        )
        self._comments_text.setFixedHeight(80)
        w_layout.addRow("Bình luận mẫu (Spin Text):", self._comments_text)

        layout.addWidget(self._warming_box)

        # -------------------------------------------------------------------
        # Crawler Configuration Box (Specifically for data_crawler)
        # -------------------------------------------------------------------
        self._crawler_box = QGroupBox("🕸 Cấu hình kịch bản Thu thập dữ liệu (Crawl)")
        c_layout = QFormLayout(self._crawler_box)
        c_layout.setContentsMargins(12, 14, 12, 12)
        c_layout.setSpacing(10)

        self._crawl_mode_combo = QComboBox()
        self._crawl_mode_combo.addItem("Quét theo Từ khóa (Keyword Search)", "keyword_search")
        self._crawl_mode_combo.addItem("Quét người bình luận Video (Commenters)", "video_commenters")
        self._crawl_mode_combo.addItem("Quét Follower của kênh", "profile_followers")
        self._crawl_mode_combo.addItem("Quét Following của kênh", "profile_following")
        self._crawl_mode_combo.currentIndexChanged.connect(self._on_crawl_mode_changed)
        c_layout.addRow("Chế độ quét:", self._crawl_mode_combo)

        self._crawl_target_input = QLineEdit()
        c_layout.addRow("Từ khóa / Link đích:", self._crawl_target_input)

        limits_row = QHBoxLayout()
        self._crawl_max_spin = QSpinBox()
        self._crawl_max_spin.setRange(1, 5000)
        self._crawl_max_spin.setValue(50)
        self._crawl_max_spin.setSuffix(" mục tiêu")
        limits_row.addWidget(QLabel("Tối đa:"))
        limits_row.addWidget(self._crawl_max_spin)
        limits_row.addSpacing(15)

        self._crawl_delay_spin = QDoubleSpinBox()
        self._crawl_delay_spin.setRange(0.5, 60.0)
        self._crawl_delay_spin.setSingleStep(0.5)
        self._crawl_delay_spin.setDecimals(1)
        self._crawl_delay_spin.setValue(2.5)
        self._crawl_delay_spin.setSuffix(" giây")
        limits_row.addWidget(QLabel("Nghỉ cuộn trang:"))
        limits_row.addWidget(self._crawl_delay_spin)
        limits_row.addStretch()
        c_layout.addRow("Giới hạn & Tốc độ:", limits_row)

        dedup_row = QHBoxLayout()
        self._crawl_skip_dup_cb = QCheckBox("Bỏ qua trùng lặp")
        self._crawl_skip_dup_cb.setChecked(True)
        self._crawl_dedup_scope_combo = QComboBox()
        self._crawl_dedup_scope_combo.addItem("Trong cùng nguồn quét", "source")
        self._crawl_dedup_scope_combo.addItem("Toàn bộ kho dữ liệu", "all")
        self._crawl_skip_dup_cb.toggled.connect(self._crawl_dedup_scope_combo.setEnabled)
        dedup_row.addWidget(self._crawl_skip_dup_cb)
        dedup_row.addSpacing(10)
        dedup_row.addWidget(self._crawl_dedup_scope_combo, 1)
        c_layout.addRow("Chống trùng lặp:", dedup_row)

        self._on_crawl_mode_changed()
        layout.addWidget(self._crawler_box)

        # -------------------------------------------------------------------
        # Campaign Sender Configuration Box (Specifically for campaign_sender)
        # -------------------------------------------------------------------
        self._campaign_box = QGroupBox("📣 Cấu hình Chiến dịch Tin nhắn / Bình luận")
        m_layout = QFormLayout(self._campaign_box)
        m_layout.setContentsMargins(12, 14, 12, 12)
        m_layout.setSpacing(10)

        self._camp_mode_combo = QComboBox()
        self._camp_mode_combo.addItem("Gửi tin nhắn trực tiếp (DM)", "direct_message")
        self._camp_mode_combo.addItem("Bình luận vào video mới nhất", "latest_video_comment")
        m_layout.addRow("Loại chiến dịch:", self._camp_mode_combo)

        self._camp_target_type_combo = QComboBox()
        self._camp_target_type_combo.addItem("Dữ liệu đã Crawl (collected_targets)", "collected")
        self._camp_target_type_combo.addItem("Dán danh sách thủ công (@username / link)", "manual")
        self._camp_target_type_combo.currentIndexChanged.connect(self._on_campaign_source_type_changed)
        m_layout.addRow("Nguồn mục tiêu:", self._camp_target_type_combo)

        self._camp_collected_panel = QWidget()
        cp_layout = QHBoxLayout(self._camp_collected_panel)
        cp_layout.setContentsMargins(0, 0, 0, 0)
        cp_layout.setSpacing(8)
        self._camp_source_combo = QComboBox()
        self._camp_source_combo.addItem("Tất cả nguồn đã thu thập", "")
        self._load_campaign_sources()
        self._camp_source_combo.currentIndexChanged.connect(self._refresh_campaign_targets_preview)
        self._camp_only_unsent_cb = QCheckBox("Chỉ lấy mục tiêu chưa gửi")
        self._camp_only_unsent_cb.setChecked(True)
        self._camp_only_unsent_cb.toggled.connect(self._refresh_campaign_targets_preview)
        cp_layout.addWidget(self._camp_source_combo, 1)
        cp_layout.addWidget(self._camp_only_unsent_cb)
        m_layout.addRow("Lọc kho dữ liệu:", self._camp_collected_panel)

        self._camp_manual_panel = QWidget()
        mp_layout = QVBoxLayout(self._camp_manual_panel)
        mp_layout.setContentsMargins(0, 0, 0, 0)
        self._camp_manual_text = QTextEdit()
        self._camp_manual_text.setPlaceholderText(
            "Mỗi dòng một @username, username hoặc link hồ sơ TikTok…"
        )
        self._camp_manual_text.setFixedHeight(68)
        self._camp_manual_text.textChanged.connect(self._refresh_campaign_targets_preview)
        mp_layout.addWidget(self._camp_manual_text)
        m_layout.addRow("Danh sách mục tiêu:", self._camp_manual_panel)

        self._camp_count_label = QLabel("")
        self._camp_count_label.setObjectName("muted")
        m_layout.addRow("Khả dụng:", self._camp_count_label)

        self._camp_messages_text = QTextEdit()
        self._camp_messages_text.setPlaceholderText(
            "Nhập mẫu nội dung (mỗi dòng 1 mẫu, hỗ trợ Spin Text {A|B} và biến {username}, {display_name})…"
        )
        self._camp_messages_text.setPlainText(
            "{Chào {display_name}|Hello {username}|Xin chào bạn}, {rất vui được kết nối với bạn|chúc bạn một ngày tốt lành nhé}!\n"
            "{Chào bạn {username}|Hi {display_name}}, {kênh của bạn nội dung rất hay|mình rất thích các video của bạn} {👍|❤️|✨}"
        )
        self._camp_messages_text.setFixedHeight(74)
        m_layout.addRow("Nội dung (Spin Text):", self._camp_messages_text)

        camp_limits_row = QHBoxLayout()
        self._camp_max_spin = QSpinBox()
        self._camp_max_spin.setRange(1, 500)
        self._camp_max_spin.setValue(20)
        self._camp_max_spin.setSuffix(" lượt/nick")
        camp_limits_row.addWidget(QLabel("Tối đa:"))
        camp_limits_row.addWidget(self._camp_max_spin)
        camp_limits_row.addSpacing(12)

        self._camp_min_delay_spin = QSpinBox()
        self._camp_min_delay_spin.setRange(1, 180)
        self._camp_min_delay_spin.setValue(5)
        self._camp_min_delay_spin.setSuffix(" giây")
        camp_limits_row.addWidget(QLabel("Nghỉ từ:"))
        camp_limits_row.addWidget(self._camp_min_delay_spin)

        self._camp_max_delay_spin = QSpinBox()
        self._camp_max_delay_spin.setRange(2, 360)
        self._camp_max_delay_spin.setValue(15)
        self._camp_max_delay_spin.setSuffix(" giây")
        camp_limits_row.addWidget(QLabel("đến:"))
        camp_limits_row.addWidget(self._camp_max_delay_spin)
        camp_limits_row.addStretch()
        m_layout.addRow("Giới hạn & Nghỉ:", camp_limits_row)

        self._on_campaign_source_type_changed()
        layout.addWidget(self._campaign_box)
        self._on_task_changed()

        # Accounts Selection Header
        acct_hdr = QHBoxLayout()
        acct_hdr.addWidget(QLabel("Tích chọn các tài khoản tham gia:"))
        acct_hdr.addStretch()
        select_all_btn = QPushButton("Chọn tất cả")
        select_all_btn.clicked.connect(self._select_all)
        deselect_all_btn = QPushButton("Bỏ chọn tất cả")
        deselect_all_btn.clicked.connect(self._deselect_all)
        acct_hdr.addWidget(select_all_btn)
        acct_hdr.addWidget(deselect_all_btn)
        layout.addLayout(acct_hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        item_layout = QVBoxLayout(container)
        item_layout.setContentsMargins(12, 10, 12, 10)
        item_layout.setSpacing(6)

        conn = self._db.connect()
        try:
            rows = conn.execute(
                """
                SELECT id, external_id, username, status
                FROM managed_accounts
                WHERE owner_user_id = ?
                  AND status NOT IN ('quota_suspended')
                ORDER BY created_at DESC
                """,
                (self._owner,),
            ).fetchall()
        finally:
            conn.close()

        for r in rows:
            text = f"UID: {r['external_id']}"
            if r["username"]:
                text += f" ({r['username']})"
            text += f" · [{r['status']}]"
            cb = QCheckBox(text)
            cb.setChecked(True)
            self._checkboxes.append((cb, r["id"]))
            item_layout.addWidget(cb)

        if not rows:
            empty_lbl = QLabel("Chưa có tài khoản khả dụng để chạy tác vụ.")
            empty_lbl.setStyleSheet("color: #66718a; font-style: italic;")
            item_layout.addWidget(empty_lbl)

        item_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        bottom.addStretch()
        cancel_btn = QPushButton("Hủy")
        cancel_btn.clicked.connect(self.reject)
        confirm_btn = QPushButton("🚀 Bắt đầu chạy ngay")
        confirm_btn.setObjectName("primary")
        confirm_btn.clicked.connect(self._on_confirm)
        bottom.addWidget(cancel_btn)
        bottom.addWidget(confirm_btn)
        layout.addLayout(bottom)

    def _on_task_changed(self) -> None:
        cur_kind = self._task_combo.currentData()
        desc = ""
        for kind, _, d in self._available_tasks:
            if kind == cur_kind:
                desc = d
                break
        self._task_desc_label.setText(desc or "Tác vụ chạy thông qua proxy riêng của từng tài khoản.")
        if hasattr(self, "_warming_box"):
            self._warming_box.setVisible(cur_kind == "account_warming")
        if hasattr(self, "_crawler_box"):
            self._crawler_box.setVisible(cur_kind == "data_crawler")
        if hasattr(self, "_campaign_box"):
            self._campaign_box.setVisible(cur_kind == "campaign_sender")

    def _load_campaign_sources(self) -> None:
        conn = self._db.connect()
        try:
            rows = conn.execute(
                """
                SELECT DISTINCT source
                FROM collected_targets
                WHERE owner_user_id = ?
                ORDER BY source ASC
                """,
                (self._owner,),
            ).fetchall()
        finally:
            conn.close()
        for r in rows:
            if r[0]:
                self._camp_source_combo.addItem(str(r[0]), str(r[0]))

    def _on_campaign_source_type_changed(self) -> None:
        if not hasattr(self, "_camp_target_type_combo"):
            return
        is_collected = self._camp_target_type_combo.currentData() == "collected"
        self._camp_collected_panel.setVisible(is_collected)
        self._camp_manual_panel.setVisible(not is_collected)
        self._refresh_campaign_targets_preview()

    def _refresh_campaign_targets_preview(self) -> None:
        if not hasattr(self, "_camp_count_label"):
            return
        target_type = self._camp_target_type_combo.currentData()
        if target_type == "collected":
            src = str(self._camp_source_combo.currentData() or "")
            only_unsent = self._camp_only_unsent_cb.isChecked()
            targets = load_collected_targets_for_campaign(
                self._db,
                self._owner,
                source=src,
                only_unsent=only_unsent,
            )
            self._camp_count_label.setText(
                f"Tìm thấy {len(targets)} mục tiêu hợp lệ trong kho (tự động chia đều cho các nick)."
            )
        else:
            targets = parse_manual_targets(self._camp_manual_text.toPlainText())
            self._camp_count_label.setText(
                f"Đã nhận diện {len(targets)} username hợp lệ từ danh sách nhập tay."
            )

    def _on_crawl_mode_changed(self) -> None:
        if not hasattr(self, "_crawl_mode_combo"):
            return
        mode = self._crawl_mode_combo.currentData()
        placeholders = {
            "keyword_search": "Nhập từ khóa tìm kiếm (ví dụ: thoi trang nu, review cong nghe)…",
            "video_commenters": "Dán link video TikTok (ví dụ: https://www.tiktok.com/@user/video/7123…)…",
            "profile_followers": "Nhập @username hoặc link kênh TikTok mục tiêu…",
            "profile_following": "Nhập @username hoặc link kênh TikTok mục tiêu…",
        }
        self._crawl_target_input.setPlaceholderText(
            placeholders.get(mode, "Nhập từ khóa hoặc đường dẫn mục tiêu…")
        )

    def _select_all(self) -> None:
        for cb, _ in self._checkboxes:
            cb.setChecked(True)

    def _deselect_all(self) -> None:
        for cb, _ in self._checkboxes:
            cb.setChecked(False)

    def _on_confirm(self) -> None:
        selected_ids = [aid for cb, aid in self._checkboxes if cb.isChecked()]
        selected_kind = str(self._task_combo.currentData() or "dummy_test")
        self._per_account_configs = {}
        self._campaign_summary = {}

        if selected_kind == "campaign_sender":
            if not selected_ids:
                QMessageBox.warning(
                    self,
                    "Chưa chọn tài khoản",
                    "Vui lòng tích chọn ít nhất 1 tài khoản để phân bổ mục tiêu chiến dịch.",
                )
                return

            messages_pool = [
                line.strip()
                for line in self._camp_messages_text.toPlainText().splitlines()
                if line.strip()
            ]
            if not messages_pool:
                QMessageBox.warning(
                    self,
                    "Thiếu nội dung",
                    "Vui lòng nhập ít nhất 1 mẫu tin nhắn / bình luận.",
                )
                self._camp_messages_text.setFocus()
                return

            target_type = str(self._camp_target_type_combo.currentData() or "collected")
            if target_type == "collected":
                src = str(self._camp_source_combo.currentData() or "")
                targets = load_collected_targets_for_campaign(
                    self._db,
                    self._owner,
                    source=src,
                    only_unsent=self._camp_only_unsent_cb.isChecked(),
                )
            else:
                targets = parse_manual_targets(self._camp_manual_text.toPlainText())

            if not targets:
                QMessageBox.warning(
                    self,
                    "Không có mục tiêu",
                    "Không tìm thấy mục tiêu nào phù hợp để chạy chiến dịch.",
                )
                return

            max_per_acct = self._camp_max_spin.value()
            assigned = distribute_targets_to_accounts(selected_ids, targets, max_per_acct)
            if not assigned:
                QMessageBox.warning(
                    self,
                    "Không thể phân bổ",
                    "Danh sách mục tiêu hoặc tài khoản không hợp lệ.",
                )
                return

            camp_mode = str(self._camp_mode_combo.currentData() or "direct_message")
            min_d = min(self._camp_min_delay_spin.value(), self._camp_max_delay_spin.value())
            max_d = max(self._camp_min_delay_spin.value(), self._camp_max_delay_spin.value())

            for aid, chunk in assigned.items():
                self._per_account_configs[aid] = {
                    "campaign_mode": camp_mode,
                    "targets": chunk,
                    "messages_pool": messages_pool,
                    "max_actions_per_account": max_per_acct,
                    "min_delay_sec": min_d,
                    "max_delay_sec": max_d,
                }

            self._campaign_summary = {
                "campaign_mode": camp_mode,
                "total_targets": sum(len(chunk) for chunk in assigned.values()),
                "active_accounts": len(assigned),
                "requested_accounts": len(selected_ids),
            }
            self._config = {}
            selected_ids = list(assigned.keys())
        elif selected_kind == "data_crawler":
            target_input = self._crawl_target_input.text().strip()
            if not target_input:
                QMessageBox.warning(
                    self,
                    "Thiếu thông tin",
                    "Vui lòng nhập Từ khóa hoặc Đường dẫn mục tiêu cần thu thập.",
                )
                self._crawl_target_input.setFocus()
                return
            self._config = {
                "crawl_mode": str(self._crawl_mode_combo.currentData() or "keyword_search"),
                "target_input": target_input,
                "max_items": self._crawl_max_spin.value(),
                "scroll_delay_sec": round(self._crawl_delay_spin.value(), 2),
                "skip_duplicates": self._crawl_skip_dup_cb.isChecked(),
                "dedup_scope": str(self._crawl_dedup_scope_combo.currentData() or "source"),
            }
        elif selected_kind == "account_warming":
            comments = [
                line.strip()
                for line in self._comments_text.toPlainText().splitlines()
                if line.strip()
            ]
            self._config = {
                "duration_minutes": self._duration_spin.value(),
                "like_probability": self._like_spin.value(),
                "comment_probability": self._comment_spin.value(),
                "min_delay_sec": min(self._min_delay_spin.value(), self._max_delay_spin.value()),
                "max_delay_sec": max(self._min_delay_spin.value(), self._max_delay_spin.value()),
                "comments_pool": comments,
            }
        else:
            self._config = {}

        self._selected_ids = selected_ids
        self._selected_kind = selected_kind
        self.accept()

    def get_selected_ids(self) -> list[str]:
        return self._selected_ids

    def get_selected_kind(self) -> str:
        return self._selected_kind

    def get_config(self) -> dict[str, Any]:
        return self._config

    def get_per_account_configs(self) -> dict[str, dict[str, Any]]:
        return self._per_account_configs

    def get_campaign_summary(self) -> dict[str, Any]:
        return self._campaign_summary


class TasksTab(QWidget):
    """
    Main tasks and campaigns tab.
    Provides batch campaign launching, individual job controls (pause/resume/stop),
    global controls (start all, pause all, stop all), and real-time event logs.
    """

    def __init__(
        self,
        engine: WorkerEngine,
        owner_user_id: str,
        db: LocalDatabase | None = None,
        entitlements: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._owner = owner_user_id
        self._db = db or get_database()
        self._entitlements = entitlements or {}

        # Thread-safe event bridge
        self._bridge = _EngineBridge()
        self._bridge.job_event_received.connect(self._on_event_received)
        self._bridge.job_status_changed.connect(self._on_status_changed)
        self._bridge.queue_updated.connect(self._on_queue_updated)

        self._engine.add_event_listener(self._bridge.job_event_received.emit)
        self._engine.add_status_listener(self._bridge.job_status_changed.emit)
        self._engine.add_queue_listener(self._bridge.queue_updated.emit)

        # Local cache for table row mapping: job_id -> table row index
        self._job_row_map: dict[str, int] = {}

        self._build_ui()
        self._populate_task_kinds()
        self.refresh()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QLabel { color: #1d2640; font-size: 13px; }
            QLabel#title { font-size: 18px; font-weight: 700; color: #1d2640; }
            QLabel#section-title { font-size: 14px; font-weight: 700; color: #1d2640; }
            QLabel#muted { color: #66718a; }
            QTableWidget {
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
                gridline-color: #eaedf4;
                selection-background-color: #ede9fe;
                selection-color: #3b28cc;
            }
            QTableWidget::viewport {
                background-color: #ffffff;
            }
            QTableCornerButton::section {
                background-color: #f0f2f8;
                border: 1px solid #d8deea;
            }
            QHeaderView {
                background-color: #f0f2f8;
                background: #f0f2f8;
                border: none;
            }
            QHeaderView::section {
                background-color: #f0f2f8;
                color: #1d2640;
                padding: 7px 6px;
                border: none;
                border-bottom: 2px solid #d8deea;
                border-right: 1px solid #e2e6ef;
                font-weight: 700;
                font-size: 13px;
            }
            QPushButton { min-height: 32px; padding: 0 12px; border-radius: 6px;
                          border: 1px solid #d8deea; background: white; color: #33405a; font-size: 13px; }
            QPushButton:hover { background: #f2f0ff; }
            QPushButton#primary { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#primary:hover { background: #4034b3; }
            QPushButton#primary:disabled { background: #aaa5dc; }
            QPushButton#danger { color: #a52a43; border-color: #f0d2d9; background: white; }
            QPushButton#danger:hover { background: #fdf0f3; }
            QPushButton#warning { color: #b45309; border-color: #fde68a; background: #fffbeb; font-weight: 600; }
            QPushButton#warning:hover { background: #fef3c7; }
            QPushButton#success { color: #15803d; border-color: #bbf7d0; background: #f0fdf4; font-weight: 600; }
            QPushButton#success:hover { background: #dcfce7; }
            QPushButton#view { background: #ede9fe; color: #5145ce; border: 1px solid #c4b5fd; font-weight: 700; }
            QPushButton#view:hover { background: #ddd6fe; }
            QPushButton#view_active { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#view_active:hover { background: #4034b3; }
            QComboBox {
                min-height: 32px;
                padding: 0 10px;
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
            }
            QComboBox QAbstractItemView {
                background-color: #ffffff;
                color: #1d2640;
                border: 1px solid #d8deea;
                selection-background-color: #ede9fe;
                selection-color: #3b28cc;
            }
            QFrame#card { background: white; border: 1px solid #e2e6ef; border-radius: 12px; }
            QProgressBar { border: 1px solid #d8deea; border-radius: 4px; text-align: center;
                           background: #f8f9fc; height: 16px; font-size: 11px; font-weight: 600; color: #1d2640; }
            QProgressBar::chunk { background-color: #5145ce; border-radius: 3px; }
        """)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(12)

        main_card = QFrame()
        main_card.setObjectName("card")
        card_layout = QVBoxLayout(main_card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)

        # -------------------------------------------------------------------
        # TOP TOOLBAR: Quick campaign creation & Global controls
        # -------------------------------------------------------------------
        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)

        title = QLabel("Tác vụ & Chiến dịch")
        title.setObjectName("title")
        top_bar.addWidget(title)

        top_bar.addSpacing(15)

        top_bar.addWidget(QLabel("Tác vụ:"))
        self._task_kind_combo = QComboBox()
        self._task_kind_combo.addItem("Dummy Test (10 bước giả lập)", "dummy_test")
        top_bar.addWidget(self._task_kind_combo)

        self._launch_btn = QPushButton("🚀 Chạy ngay cho tài khoản…")
        self._launch_btn.setObjectName("primary")
        self._launch_btn.clicked.connect(self._open_launch_dialog)
        top_bar.addWidget(self._launch_btn)

        top_bar.addStretch(1)

        # Global Control Buttons
        self._start_all_btn = QPushButton("▶ Chạy tất cả")
        self._start_all_btn.setObjectName("success")
        self._start_all_btn.clicked.connect(self._engine.start_all)
        top_bar.addWidget(self._start_all_btn)

        self._pause_all_btn = QPushButton("⏸ Tạm dừng tất cả")
        self._pause_all_btn.setObjectName("warning")
        self._pause_all_btn.clicked.connect(self._engine.pause_all)
        top_bar.addWidget(self._pause_all_btn)

        self._stop_all_btn = QPushButton("⏹ Dừng tất cả")
        self._stop_all_btn.setObjectName("danger")
        self._stop_all_btn.clicked.connect(self._confirm_stop_all)
        top_bar.addWidget(self._stop_all_btn)

        card_layout.addLayout(top_bar)

        # Slot Quota Status Header
        self._slot_status_label = QLabel("Đang tải thông tin luồng…")
        self._slot_status_label.setStyleSheet("color: #493dbd; font-weight: 650; font-size: 13px;")
        card_layout.addWidget(self._slot_status_label)

        # -------------------------------------------------------------------
        # SPLITTER: Top = Jobs Table, Bottom = Real-time Logs
        # -------------------------------------------------------------------
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        # Top section: Jobs Table
        jobs_container = QWidget()
        jobs_vbox = QVBoxLayout(jobs_container)
        jobs_vbox.setContentsMargins(0, 0, 0, 0)
        jobs_vbox.setSpacing(6)

        jobs_header = QHBoxLayout()
        jobs_title = QLabel("Danh sách tác vụ:")
        jobs_title.setObjectName("section-title")
        jobs_header.addWidget(jobs_title)
        jobs_header.addStretch()
        refresh_jobs_btn = QPushButton("🔄 Tải lại danh sách")
        refresh_jobs_btn.clicked.connect(self.refresh_jobs_table)
        jobs_header.addWidget(refresh_jobs_btn)
        jobs_vbox.addLayout(jobs_header)

        self._jobs_table = QTableWidget()
        self._jobs_table.setColumnCount(7)
        self._jobs_table.setHorizontalHeaderLabels([
            "Mã Job", "Tài khoản", "Tác vụ", "Tiến độ", "Trạng thái", "Bắt đầu lúc", "Thao tác"
        ])
        self._jobs_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._jobs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._jobs_table.verticalHeader().setVisible(False)

        j_header = self._jobs_table.horizontalHeader()
        j_header.setStretchLastSection(False)
        j_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)  # Mã Job
        j_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)      # Tài khoản
        j_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)  # Tác vụ
        j_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)        # Tiến độ
        j_header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)  # Trạng thái
        j_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)  # Bắt đầu lúc
        j_header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)        # Thao tác

        self._jobs_table.setColumnWidth(0, 90)   # Mã Job
        self._jobs_table.setColumnWidth(2, 140)  # Tác vụ
        self._jobs_table.setColumnWidth(3, 130)  # Tiến độ
        self._jobs_table.setColumnWidth(4, 115)  # Trạng thái
        self._jobs_table.setColumnWidth(5, 95)   # Bắt đầu lúc
        self._jobs_table.setColumnWidth(6, 210)  # Thao tác
        jobs_vbox.addWidget(self._jobs_table, 1)

        splitter.addWidget(jobs_container)

        # Bottom section: Real-time Event Logs Table
        logs_container = QWidget()
        logs_vbox = QVBoxLayout(logs_container)
        logs_vbox.setContentsMargins(0, 6, 0, 0)
        logs_vbox.setSpacing(6)

        logs_header = QHBoxLayout()
        logs_title = QLabel("Nhật ký thực thi thời gian thực (Real-time Logs):")
        logs_title.setObjectName("section-title")
        logs_header.addWidget(logs_title)

        logs_header.addStretch()

        self._auto_scroll_cb = QCheckBox("Tự động cuộn")
        self._auto_scroll_cb.setChecked(True)
        logs_header.addWidget(self._auto_scroll_cb)

        clear_logs_btn = QPushButton("🗑 Xóa màn hình log")
        clear_logs_btn.clicked.connect(self._clear_logs)
        logs_header.addWidget(clear_logs_btn)

        logs_vbox.addLayout(logs_header)

        self._logs_table = QTableWidget()
        self._logs_table.setColumnCount(6)
        self._logs_table.setHorizontalHeaderLabels([
            "Thời gian", "Mã Job", "Tài khoản", "Mức độ", "Mã sự kiện", "Nội dung chi tiết"
        ])
        self._logs_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._logs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._logs_table.verticalHeader().setVisible(False)

        l_header = self._logs_table.horizontalHeader()
        l_header.setStretchLastSection(True)
        l_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)  # Thời gian
        l_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)  # Mã Job
        l_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)  # Tài khoản
        l_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)  # Mức độ
        l_header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)  # Mã sự kiện
        l_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)      # Nội dung chi tiết

        self._logs_table.setColumnWidth(0, 150)
        self._logs_table.setColumnWidth(1, 85)
        self._logs_table.setColumnWidth(2, 130)
        self._logs_table.setColumnWidth(3, 85)
        self._logs_table.setColumnWidth(4, 150)
        logs_vbox.addWidget(self._logs_table, 1)

        splitter.addWidget(logs_container)
        splitter.setSizes([340, 240])

        card_layout.addWidget(splitter, 1)
        root_layout.addWidget(main_card)

    # -----------------------------------------------------------------------
    # Data Refresh & Rendering
    # -----------------------------------------------------------------------

    def refresh(self) -> None:
        """Fully reload slot status, jobs table, and latest logs."""
        self._update_slot_status()
        self.refresh_jobs_table()
        self.refresh_logs_table()

    def _update_slot_status(self) -> None:
        active = self._engine.active_worker_count
        max_w = self._engine.max_workers
        self._slot_status_label.setText(
            f"⚡ Số luồng đang chạy: {active} / {max_w}  ·  (Giới hạn tối đa theo gói cước: {max_w} luồng)"
        )

    def refresh_jobs_table(self) -> None:
        """Reload all jobs from engine database."""
        jobs = self._engine.get_all_jobs(limit=250)
        self._job_row_map.clear()
        self._jobs_table.setRowCount(len(jobs))

        for row_idx, job in enumerate(jobs):
            self._job_row_map[job.id] = row_idx
            self._render_job_row(row_idx, job)

    def _render_job_row(self, row_idx: int, job: Job) -> None:
        # Col 0: ID ngắn
        short_id = job.id[:8]
        id_item = QTableWidgetItem(short_id)
        id_item.setToolTip(job.id)
        id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        id_item.setForeground(QColor("#1d2640"))
        self._jobs_table.setItem(row_idx, 0, id_item)

        # Col 1: Account
        acct_text = job.account_uid
        if job.account_username:
            acct_text += f" ({job.account_username})"
        acct_item = QTableWidgetItem(acct_text)
        acct_item.setForeground(QColor("#1d2640"))
        self._jobs_table.setItem(row_idx, 1, acct_item)

        # Col 2: Task Kind
        kind_item = QTableWidgetItem(job.kind)
        kind_item.setForeground(QColor("#1d2640"))
        self._jobs_table.setItem(row_idx, 2, kind_item)

        # Col 3: Progress Bar Widget
        progress_bar = QProgressBar()
        progress_bar.setRange(0, 100)
        pct = int(round(job.progress_percent))
        progress_bar.setValue(pct)
        if job.status == JobStatus.COMPLETED:
            progress_bar.setValue(100)
        self._jobs_table.setCellWidget(row_idx, 3, progress_bar)

        # Col 4: Status Badge
        status_text = _STATUS_VN.get(job.status, job.status.value)
        status_item = QTableWidgetItem(status_text)
        status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        fg_col, bg_col = _STATUS_COLORS.get(job.status, ("#000000", "#ffffff"))
        status_item.setForeground(QColor(fg_col))
        status_item.setBackground(QColor(bg_col))
        self._jobs_table.setItem(row_idx, 4, status_item)

        # Col 5: Started At
        started_text = job.started_at or job.created_at
        if started_text and "T" in started_text:
            started_text = started_text.split("T")[1][:8]
        started_item = QTableWidgetItem(started_text or "—")
        started_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        started_item.setForeground(QColor("#1d2640"))
        self._jobs_table.setItem(row_idx, 5, started_item)

        # Col 6: Actions Widget
        actions_widget = QWidget()
        act_layout = QHBoxLayout(actions_widget)
        act_layout.setContentsMargins(4, 2, 4, 2)
        act_layout.setSpacing(6)

        job_id = job.id
        if job.status == JobStatus.RUNNING:
            bm = BrowserManager.get_instance()
            if bm.has_session(job_id):
                is_vis = bm.is_visible(job_id)
                view_btn = QPushButton("👁 Ẩn" if is_vis else "👁 Xem")
                view_btn.setObjectName("view_active" if is_vis else "view")
                view_btn.setToolTip("Ẩn cửa sổ trình duyệt xuống chạy ngầm" if is_vis else "Mở cửa sổ trình duyệt lên xem trực tiếp")
                view_btn.clicked.connect(lambda _, jid=job_id: self._toggle_browser_view(jid))
                act_layout.addWidget(view_btn)

            pause_btn = QPushButton("⏸ Tạm dừng")
            pause_btn.setObjectName("warning")
            pause_btn.clicked.connect(lambda _, jid=job_id: self._engine.pause_job(jid))
            stop_btn = QPushButton("⏹ Dừng")
            stop_btn.setObjectName("danger")
            stop_btn.clicked.connect(lambda _, jid=job_id: self._engine.stop_job(jid))
            act_layout.addWidget(pause_btn)
            act_layout.addWidget(stop_btn)
        elif job.status == JobStatus.PAUSED:
            resume_btn = QPushButton("▶ Tiếp tục")
            resume_btn.setObjectName("success")
            resume_btn.clicked.connect(lambda _, jid=job_id: self._engine.resume_job(jid))
            stop_btn = QPushButton("⏹ Dừng")
            stop_btn.setObjectName("danger")
            stop_btn.clicked.connect(lambda _, jid=job_id: self._engine.stop_job(jid))
            act_layout.addWidget(resume_btn)
            act_layout.addWidget(stop_btn)
        elif job.status == JobStatus.QUEUED:
            stop_btn = QPushButton("Hủy")
            stop_btn.setObjectName("danger")
            stop_btn.clicked.connect(lambda _, jid=job_id: self._engine.stop_job(jid))
            act_layout.addWidget(stop_btn)
        else:
            # Completed, Stopped, Failed, Interrupted: Option to re-run
            rerun_btn = QPushButton("🔄 Chạy lại")
            rerun_btn.clicked.connect(lambda _, j=job: self._rerun_job(j))
            act_layout.addWidget(rerun_btn)

        act_layout.addStretch()
        self._jobs_table.setCellWidget(row_idx, 6, actions_widget)

    def refresh_logs_table(self) -> None:
        """Reload recent event logs from database."""
        events = self._engine.get_recent_events(limit=150)
        self._logs_table.setRowCount(len(events))
        # Events returned descending, render top-to-bottom
        for row_idx, ev in enumerate(events):
            self._render_log_row(row_idx, ev)

    def _render_log_row(self, row_idx: int, ev: JobEvent) -> None:
        # Col 0: Timestamp
        ts = ev.created_at
        if ts and "T" in ts:
            ts = ts.replace("T", " ")[:19]
        ts_item = QTableWidgetItem(ts)
        ts_item.setForeground(QColor("#1d2640"))
        self._logs_table.setItem(row_idx, 0, ts_item)

        # Col 1: Job ID
        jid_item = QTableWidgetItem(ev.job_id[:8])
        jid_item.setToolTip(ev.job_id)
        jid_item.setForeground(QColor("#1d2640"))
        self._logs_table.setItem(row_idx, 1, jid_item)

        # Col 2: Account
        acct_item = QTableWidgetItem(ev.account_uid or "System")
        acct_item.setForeground(QColor("#1d2640"))
        self._logs_table.setItem(row_idx, 2, acct_item)

        # Col 3: Level Badge
        lvl_item = QTableWidgetItem(ev.level.value.upper())
        lvl_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        color_hex = _LEVEL_COLORS.get(ev.level, "#1d2640")
        lvl_item.setForeground(QColor(color_hex))
        self._logs_table.setItem(row_idx, 3, lvl_item)

        # Col 4: Event Code
        code_item = QTableWidgetItem(ev.event_code)
        code_item.setForeground(QColor("#1d2640"))
        self._logs_table.setItem(row_idx, 4, code_item)

        # Col 5: Message
        msg_item = QTableWidgetItem(ev.message)
        msg_item.setForeground(QColor("#1d2640"))
        self._logs_table.setItem(row_idx, 5, msg_item)

    # -----------------------------------------------------------------------
    # Signal Handlers (Gui Thread)
    # -----------------------------------------------------------------------

    @pyqtSlot(object)
    def _on_event_received(self, event: JobEvent) -> None:
        """Prepend or append new event to logs table smoothly."""
        row_idx = self._logs_table.rowCount()
        self._logs_table.insertRow(row_idx)
        self._render_log_row(row_idx, event)

        if self._auto_scroll_cb.isChecked():
            self._logs_table.scrollToBottom()

    @pyqtSlot(str, object, float)
    def _on_status_changed(self, job_id: str, status: JobStatus, progress: float) -> None:
        """Update job status and progress bar in real-time."""
        self._update_slot_status()
        row_idx = self._job_row_map.get(job_id)
        if row_idx is not None and row_idx < self._jobs_table.rowCount():
            # Update status badge
            status_text = _STATUS_VN.get(status, status.value)
            status_item = QTableWidgetItem(status_text)
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            fg_col, bg_col = _STATUS_COLORS.get(status, ("#000000", "#ffffff"))
            status_item.setForeground(QColor(fg_col))
            status_item.setBackground(QColor(bg_col))
            self._jobs_table.setItem(row_idx, 4, status_item)

            # Update progress bar if value provided
            if progress >= 0.0:
                p_widget = self._jobs_table.cellWidget(row_idx, 3)
                if isinstance(p_widget, QProgressBar):
                    p_widget.setValue(int(round(progress)))

            # If finished or stopped, re-render actions cell
            if status in (JobStatus.COMPLETED, JobStatus.STOPPED, JobStatus.FAILED, JobStatus.INTERRUPTED, JobStatus.PAUSED, JobStatus.RUNNING):
                self.refresh_jobs_table()
        else:
            # New job appeared
            self.refresh_jobs_table()

    @pyqtSlot()
    def _on_queue_updated(self) -> None:
        """Slot counts or queue length changed."""
        self._update_slot_status()
        self.refresh_jobs_table()

    # -----------------------------------------------------------------------
    # User Actions
    # -----------------------------------------------------------------------

    def _populate_task_kinds(self) -> None:
        """Populate task selector dropdown based on user subscription entitlements."""
        current = self._task_kind_combo.currentData()
        self._task_kind_combo.blockSignals(True)
        self._task_kind_combo.clear()
        self._task_kind_combo.addItem("Dummy Test (10 bước giả lập)", "dummy_test")
        features = self._entitlements.get("features", {})
        adapters = get_available_adapters(features)
        for a in adapters:
            self._task_kind_combo.addItem(f"{a.display_name} [{a.kind}]", a.kind)

        # Restore selection if still available
        idx = self._task_kind_combo.findData(current)
        if idx >= 0:
            self._task_kind_combo.setCurrentIndex(idx)
        elif self._task_kind_combo.count() > 1:
            self._task_kind_combo.setCurrentIndex(1)
        self._task_kind_combo.blockSignals(False)

    def _open_launch_dialog(self) -> None:
        """Pick accounts and queue campaign with selected adapter."""
        features = self._entitlements.get("features", {})
        adapters = get_available_adapters(features)
        available_tasks: list[tuple[str, str, str]] = [
            ("dummy_test", "Dummy Test (Giả lập)", "Tác vụ 10 bước kiểm thử bộ điều phối đa luồng"),
        ]
        for a in adapters:
            available_tasks.append((a.kind, a.display_name, a.description))

        cur_kind = self._task_kind_combo.currentData() or "account_health"
        dialog = _SelectAccountsDialog(
            self._owner,
            self._db,
            available_tasks=available_tasks,
            initial_kind=cur_kind,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected_ids = dialog.get_selected_ids()
            if not selected_ids:
                QMessageBox.information(self, "Chưa chọn", "Vui lòng tích chọn ít nhất 1 tài khoản.")
                return

            kind = dialog.get_selected_kind()
            idx = self._task_kind_combo.findData(kind)
            if idx >= 0:
                self._task_kind_combo.setCurrentIndex(idx)

            if kind == "campaign_sender":
                per_acct_cfgs = dialog.get_per_account_configs()
                summary = dialog.get_campaign_summary()
                created_ids = [
                    self._engine.submit_job(aid, kind=kind, config=cfg)
                    for aid, cfg in per_acct_cfgs.items()
                ]
                QMessageBox.information(
                    self,
                    "Khởi tạo chiến dịch thành công",
                    f"Đã phân bổ {summary.get('total_targets', 0)} mục tiêu (không trùng lặp) "
                    f"cho {len(created_ids)} tài khoản.\n"
                    f"Loại chiến dịch: {summary.get('campaign_mode', '')}\n"
                    f"Hệ thống sẽ chạy đồng thời tối đa {self._engine.max_workers} luồng theo gói cước của bạn.",
                )
            else:
                config = dialog.get_config()
                created_ids = self._engine.submit_batch(selected_ids, kind=kind, config=config)
                QMessageBox.information(
                    self,
                    "Khởi tạo chiến dịch thành công",
                    f"Đã đưa {len(created_ids)} tác vụ vào hàng đợi thực thi.\n"
                    f"Loại tác vụ: {kind}\n"
                    f"Hệ thống sẽ chạy đồng thời tối đa {self._engine.max_workers} luồng theo gói cước của bạn.",
                )
            self.refresh()

    def _confirm_stop_all(self) -> None:
        confirm = QMessageBox.question(
            self,
            "Xác nhận Dừng tất cả",
            "Bạn có chắc muốn dừng ngay lập tức toàn bộ tác vụ đang chạy và hủy hàng đợi?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            self._engine.stop_all()
            self.refresh()

    def _clear_logs(self) -> None:
        self._logs_table.setRowCount(0)

    def update_max_workers(self, new_max: int) -> None:
        """Propagate quota updates from license updates."""
        self._engine.update_max_workers(new_max)
        self._update_slot_status()

    def update_entitlements(self, entitlements: dict[str, Any]) -> None:
        """Propagate quota & feature updates from license updates."""
        self._entitlements = entitlements
        new_max = int(entitlements.get("max_workers", 1))
        self.update_max_workers(new_max)
        self._populate_task_kinds()

    def _rerun_job(self, job: Job) -> None:
        """Re-submit a finished/stopped job preserving its saved JSON configuration."""
        try:
            cfg = json.loads(job.config_json) if job.config_json else {}
        except (ValueError, TypeError):
            cfg = {}
        self._engine.submit_job(job.account_id, job.kind, cfg)

    def _toggle_browser_view(self, job_id: str) -> None:
        """Toggle browser window between hidden (background) and visible (on-screen)."""
        bm = BrowserManager.get_instance()
        bm.toggle_visibility(job_id)
        self.refresh_jobs_table()
