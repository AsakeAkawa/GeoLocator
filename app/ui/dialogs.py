"""Small dialogs: export options."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QVBoxLayout,
)


class ExportDialog(QDialog):
    FORMATS = [("PNG 位图（.png）", "PNG"), ("TIFF 位图（.tif，LZW 压缩）", "TIFF"),
               ("PDF 矢量（.pdf）", "PDF"), ("SVG 矢量（.svg）", "SVG")]

    def __init__(self, parent, project):
        super().__init__(parent)
        self.setWindowTitle("导出地图")
        self.setMinimumWidth(490)
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 20)
        v.setSpacing(14)
        title = QLabel("导出地图")
        title.setObjectName("panelTitle")
        sub = QLabel("300–600 dpi 位图　·　矢量 PDF / SVG")
        sub.setObjectName("panelSubtitle")
        v.addWidget(title)
        v.addWidget(sub)
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.fmt = QComboBox()
        for label, val in self.FORMATS:
            self.fmt.addItem(label, val)
        form.addRow("格式：", self.fmt)
        self.dpi = QComboBox()
        self.dpi.setEditable(True)
        self.dpi.addItems(["300", "600"])
        self.dpi.setCurrentText("300")
        self.dpi.lineEdit().setValidator(QIntValidator(72, 1200, self))
        form.addRow("分辨率 (DPI)：", self.dpi)
        self.w = QDoubleSpinBox(); self.w.setRange(30, 600); self.w.setDecimals(1); self.w.setSingleStep(1.0); self.w.setSuffix(" mm"); self.w.setValue(project.page_w)
        self.h = QDoubleSpinBox(); self.h.setRange(30, 600); self.h.setDecimals(1); self.h.setSingleStep(1.0); self.h.setSuffix(" mm"); self.h.setValue(project.page_h)
        form.addRow("页面宽：", self.w)
        form.addRow("页面高：", self.h)
        v.addLayout(form)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setObjectName("infoLabel")
        v.addWidget(self.info)
        hint = QLabel("说明：位图按 300 或 600 dpi 输出；PDF/SVG 保留矢量线条与文字轮廓（字形转为曲线，不依赖对方字体）；地形晕渲为位图。导出会使用上方的页面尺寸。")
        hint.setWordWrap(True)
        hint.setObjectName("hintLabel")
        v.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("选择保存位置")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
        bb.button(QDialogButtonBox.Ok).setObjectName("primaryButton")
        bb.button(QDialogButtonBox.Cancel).setObjectName("pearlButton")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.fmt.currentIndexChanged.connect(self._update_info)
        self.dpi.currentTextChanged.connect(self._update_info)
        self.w.valueChanged.connect(self._update_info)
        self.h.valueChanged.connect(self._update_info)
        self._update_info()

    def _update_info(self, *args):
        val = self.dpi.currentText().strip()
        try:
            dpi = int(val)
        except Exception:
            dpi = 300
        f = self.fmt.currentData()
        w = max(1, int(round(self.w.value() / 25.4 * dpi)))
        h = max(1, int(round(self.h.value() / 25.4 * dpi)))
        if f in ("PNG", "TIFF"):
            self.info.setText(f"输出像素：{w} × {h} px（{dpi} dpi），约 {w*h/1e6:.1f} 百万像素。")
        else:
            self.info.setText(f"矢量输出；内部按 {dpi} dpi 换算画布（{w} × {h} 参考像素），放大不损失清晰度。")

    def values(self):
        try:
            dpi = int(self.dpi.currentText().strip())
        except Exception:
            dpi = 300
        dpi = max(72, min(1200, dpi))
        return {"fmt": self.fmt.currentData(), "dpi": dpi, "w": self.w.value(), "h": self.h.value()}
