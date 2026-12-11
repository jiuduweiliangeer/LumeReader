from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout
from markdown_it import MarkdownIt

from . import __version__
from .help_view import CSS, DocumentBrowser
from .ui_parts import button, label


class ReleaseDialog(QDialog):
    def __init__(self, release, parent=None):
        super().__init__(parent)
        self.setWindowTitle('轻阅 · 软件更新')
        self.resize(720, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        layout.addWidget(label(f'发现新版本 {release.tag}', 'Title'))
        layout.addWidget(label(f'当前版本 v{__version__}　·　更新内容', 'Muted'))
        self.notes = DocumentBrowser(self)
        renderer = MarkdownIt('commonmark', {'html': False}).enable('table').disable('image')
        notes = renderer.render(release.notes or '此版本未填写更新说明。')
        self.notes.setHtml(f'<html><head><style>{CSS}</style></head><body>{notes}</body></html>')
        layout.addWidget(self.notes, 1)
        url = release.installer_url or release.page_url
        link = label(url, 'Muted', True)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(link)
        actions = QHBoxLayout()
        if release.installer_url:
            actions.addWidget(button('查看发布页', lambda: QDesktopServices.openUrl(QUrl(release.page_url))))
        actions.addStretch()
        actions.addWidget(button('关闭', self.reject))
        actions.addWidget(button('下载安装包' if release.installer_url else '前往发布页下载',
                                 lambda: QDesktopServices.openUrl(QUrl(url)), 'Primary'))
        layout.addLayout(actions)
