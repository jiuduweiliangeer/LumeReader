"""TXT paragraph modes for settings and the comparison view."""
from dataclasses import replace
from pathlib import Path
from PyQt6.QtCore import Qt,pyqtSignal
from PyQt6.QtWidgets import QButtonGroup,QFrame,QPushButton,QComboBox,QDialog,QHBoxLayout,QVBoxLayout,QPlainTextEdit

from .model import Context
from .readers import detect_encoding,read_txt
from .ui_parts import button,label
from .util import body_root

MODES={
    'smart':'智能排版（推荐）',
    'deep':'深度修复',
    'original':'保留原分行',
    'blank':'按空行分段',
}
MODE_GUIDE='https://github.com/jiuduweiliangeer/LumeReader/blob/main/README.md#txt-智能排版'


def mode_guide():
    link=label(f'<a style="color:#28775f;text-decoration:underline" href="{MODE_GUIDE}">查看模式说明 ↗</a>')
    link.setOpenExternalLinks(True)
    link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    link.setToolTip('在浏览器中打开 GitHub 上的 TXT 排版说明')
    return link


class ModeStrip(QFrame):
    """TXT conversion policy, shared by all books in the current batch."""
    currentIndexChanged=pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName('TextModes')
        self.setAccessibleName('TXT 排版')
        self.setStyleSheet("""
            QFrame#TextModes {background:#f0f4f2;border-radius:8px;}
            QFrame#TextModes QPushButton {border:none;background:transparent;
                border-radius:6px;color:#49655a;padding:6px 5px;}
            QFrame#TextModes QPushButton:hover {background:#e2eee7;}
            QFrame#TextModes QPushButton:checked {background:#316f57;color:white;font-weight:600;}
        """)
        row=QHBoxLayout(self)
        row.setContentsMargins(3,3,3,3)
        row.setSpacing(2)
        self.group=QButtonGroup(self)
        for index,title in enumerate(MODES.values()):
            choice=QPushButton(title)
            choice.setCheckable(True)
            choice.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(choice,index)
            row.addWidget(choice,3 if index==0 else 2)
        self.setMaximumWidth(570)
        self.group.idToggled.connect(self._selection_changed)

    def _selection_changed(self,index,checked):
        if checked:
            self.currentIndexChanged.emit(index)

    def findData(self,key):
        return list(MODES).index(key) if key in MODES else -1

    def currentData(self):
        return list(MODES)[max(0,self.group.checkedId())]

    def setCurrentIndex(self,index):
        choice=self.group.button(index)
        if choice is not None:
            choice.setChecked(True)


def compare_text(path,layout,context):
    layout.validate()
    encoding=detect_encoding(path,layout.encoding)
    with open(path,encoding=encoding) as stream:
        raw=stream.read(16000)
    book=read_txt(path,replace(layout,encoding=encoding),context)
    parts=[]
    size=0
    for ch in book.chapters:
        for el in body_root(ch.body):
            text=''.join(el.itertext())
            if el.tag=='p' and layout.indent_mode!='none':
                text='　'*round(layout.indent)+text
            parts.append(text)
            size+=len(text)
            if size>=16000:
                break
        if size>=16000:
            break
    return raw,'\n'.join(parts)[:16000],book.warnings,len(book.toc),book.txt_merged_lines


class TextComparison(QDialog):
    def __init__(self,owner,path):
        super().__init__(owner)
        self.owner=owner
        self.path=path
        self.options=owner.layout_options()
        self.context=Context()
        self.results={}
        self.setWindowTitle('TXT 对照预览 · '+Path(path).name)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint)
        area=owner.screen().availableGeometry()
        self.resize(min(1020,area.width()-32),min(700,area.height()-70))
        box=QVBoxLayout(self)
        box.setContentsMargins(18,16,18,16)
        box.setSpacing(10)
        head=QHBoxLayout()
        head.addWidget(label('TXT 排版','Section'))
        self.mode=QComboBox()
        for key,title in MODES.items():
            self.mode.addItem(title,key)
        self.mode.setCurrentIndex(self.mode.findData(self.options.txt_mode))
        head.addWidget(self.mode)
        head.addStretch()
        head.addWidget(mode_guide())
        box.addLayout(head)
        self.summary=QPlainTextEdit()
        self.summary.setReadOnly(True)
        box.addWidget(self.summary)
        row=QHBoxLayout()
        self.editors=[]
        for title in ('原文开头','排版后'):
            column=QVBoxLayout()
            column.addWidget(label(title,'Section'))
            editor=QPlainTextEdit()
            editor.setReadOnly(True)
            editor.setStyleSheet('QPlainTextEdit {font-size:14px;color:#263b3b;background:#ffffff;}')
            self.editors.append(editor)
            column.addWidget(editor)
            row.addLayout(column,1)
        box.addLayout(row,1)
        footer=QHBoxLayout()
        footer.addWidget(label('所选模式用于本批 TXT 转换。直接发送保留原文件。','Muted',True),1)
        footer.addWidget(button('关闭',self.reject))
        self.apply=button('使用此模式',self.accept,'Primary')
        self.apply.setDefault(True)
        footer.addWidget(self.apply)
        box.addLayout(footer)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.finished.connect(self.finish)

    def finish(self,result):
        self.context.cancelled.set()
        if result==QDialog.DialogCode.Accepted:
            self.owner.txt_mode.setCurrentIndex(self.owner.txt_mode.findData(self.mode.currentData()))

    def refresh(self):
        mode=self.mode.currentData()
        if mode in self.results:
            self.display(self.results[mode])
            return
        self.mode.setEnabled(False)
        self.apply.setEnabled(False)
        self.summary.setMaximumHeight(46)
        self.summary.setPlainText('正在整理正文并检查目录…')
        self.editors[1].clear()
        options=replace(self.options,txt_mode=mode,join_lines=mode=='blank')
        def done(result):
            if self.context.cancelled.is_set():return
            self.results[mode]=result
            self.display(result)
        def failed(message):
            if self.context.cancelled.is_set():return
            self.mode.setEnabled(True)
            self.summary.setMaximumHeight(100)
            self.summary.setPlainText('预览失败。'+message)
        self.owner.task(lambda progress:compare_text(self.path,options,self.context),done,failed)

    def display(self,result):
        raw,processed,notes,count,merged=result
        self.mode.setEnabled(True)
        self.apply.setEnabled(True)
        self.summary.setMaximumHeight(104 if len(notes)>1 else 46)
        self.summary.setPlainText(f'目录 {count} 项 · 全书合并 {merged} 处断行 · '+'  '.join(notes))
        self.editors[0].setPlainText(raw)
        self.editors[1].setPlainText(processed)
