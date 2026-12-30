from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QLineEdit
from qfluentwidgets import FluentIcon as FIF
from qfluentwidgets import LineEdit, SettingCard, TransparentToolButton
from qfluentwidgets.common.config import ConfigItem, qconfig


class LineEditSettingCard(SettingCard):
    """行输入卡片

    password=True 时输入框掩码显示(API Key 等敏感值), 右侧眼睛按钮
    可切换明文 —— 行业标准的"掩码+切换"体验, 防演示/录屏时泄密,
    同时不损失核对与编辑的便利性。
    """

    textChanged = pyqtSignal(str)

    def __init__(
        self,
        configItem: ConfigItem,
        icon,
        title: str,
        content: Optional[str] = None,
        placeholder: str = "",
        parent=None,
        password: bool = False,
    ):
        super().__init__(icon, title, content, parent)

        self.configItem = configItem

        self.lineEdit = LineEdit(self)
        self.lineEdit.setPlaceholderText(placeholder)
        self.hBoxLayout.addWidget(self.lineEdit, 1, Qt.AlignRight)  # type: ignore

        if password:
            self.lineEdit.setEchoMode(QLineEdit.Password)
            self.toggleBtn = TransparentToolButton(FIF.VIEW, self)
            self.toggleBtn.setFixedSize(28, 28)
            self.toggleBtn.setToolTip(self.tr("显示/隐藏"))
            self.toggleBtn.clicked.connect(self._toggleEcho)
            self.hBoxLayout.addWidget(self.toggleBtn, 0, Qt.AlignRight)  # type: ignore

        self.hBoxLayout.addSpacing(16)

        self.lineEdit.setMinimumWidth(280)

        self.setValue(qconfig.get(configItem))

        self.lineEdit.textChanged.connect(self.__onTextChanged)
        configItem.valueChanged.connect(self.setValue)

    def _toggleEcho(self):
        hidden = self.lineEdit.echoMode() == QLineEdit.Password
        self.lineEdit.setEchoMode(QLineEdit.Normal if hidden else QLineEdit.Password)
        self.toggleBtn.setIcon(FIF.HIDE if hidden else FIF.VIEW)

    def __onTextChanged(self, text: str):
        self.setValue(text)
        self.textChanged.emit(text)

    def setValue(self, value: str):
        qconfig.set(self.configItem, value)
        self.lineEdit.setText(value)
