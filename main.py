import os
import sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

import license_manager
from srt_tts_app import DARK_QSS, SrtTtsWindow


class LicenseDialog(QDialog):
    def __init__(self, msg: str):
        super().__init__()
        self.setWindowTitle("ENI SRT → Voice Studio — License")
        self.setFixedSize(480, 310)
        self.setStyleSheet(DARK_QSS + """
            QDialog { background-color: #0b0f19; }
            QLineEdit {
                background-color: #0f172a;
                border: 1px solid rgba(148, 163, 184, 0.3);
                border-radius: 8px;
                padding: 8px 12px;
                color: #f8fafc;
                font-size: 13px;
            }
            QLineEdit:focus { border-color: #38bdf8; }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)

        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        title = QLabel("🔐 ENI SRT → Voice Studio")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #f8fafc;")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)

        status_lbl = QLabel(f"ស្ថានភាព: {msg}")
        col = "#10b981" if "Active" in msg else "#fbbf24"
        status_lbl.setStyleSheet(f"color: {col}; font-size: 12px; font-weight: 600;")
        status_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(status_lbl)

        hwid = license_manager.get_machine_id()
        hwid_row = QHBoxLayout()
        self.hwid_edit = QLineEdit(hwid)
        self.hwid_edit.setReadOnly(True)
        btn_copy = QPushButton("📋 Copy HWID")
        btn_copy.clicked.connect(lambda: (QApplication.clipboard().setText(hwid), btn_copy.setText("✅ Copied")))
        hwid_row.addWidget(self.hwid_edit, 1)
        hwid_row.addWidget(btn_copy)
        lay.addLayout(hwid_row)

        self.key_edit = QLineEdit()
        self.key_edit.setPlaceholderText("បញ្ចូល License Key នៅទីនេះ...")
        lay.addWidget(self.key_edit)

        btn_act = QPushButton("Activate License")
        btn_act.setObjectName("PrimaryBtn")
        btn_act.clicked.connect(self._activate)
        lay.addWidget(btn_act)

        root.addWidget(card)

    def _activate(self):
        key = self.key_edit.text().strip()
        if not key:
            QMessageBox.warning(self, "Error", "សូមបញ្ចូល License Key!")
            return
        with open(license_manager.LICENSE_FILE, "w", encoding="utf-8") as f:
            f.write(key)
        ok, msg, _ = license_manager.check_license_active()
        if ok:
            QMessageBox.information(self, "Success", f"Activate ជោគជ័យ! ({msg})")
            self.accept()
        else:
            QMessageBox.critical(self, "Invalid License", msg)


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)
    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    is_active, msg, _ = license_manager.check_license_active()
    if not is_active:
        dlg = LicenseDialog(msg)
        if dlg.exec() != QDialog.Accepted:
            sys.exit(0)

    win = SrtTtsWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
