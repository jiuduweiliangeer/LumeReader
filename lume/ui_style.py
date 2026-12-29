"""Book formatting and cover controls for the local library."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QBoxLayout,QCheckBox,QComboBox,QDialog,QDoubleSpinBox,QFrame,
    QGridLayout,QHBoxLayout,QLineEdit,QScrollArea,QSizePolicy,QVBoxLayout,QWidget)

from .presets import PRESETS
from .ui_parts import CoverPreview,ReaderPreview,button,label


class Stepper(QFrame):
    def __init__(self,title,low,high,step,unit):
        super().__init__()
        self.setObjectName('Stepper')
        self.setStyleSheet("""
            QFrame#Stepper {background:#f7faf8;border:1px solid #dfe7e1;border-radius:8px;}
            QDoubleSpinBox {background:transparent;border:none;padding:0;min-height:26px;}
            QPushButton {border:none;background:transparent;padding:0;color:#347158;font-size:17px;}
            QPushButton:hover {background:#e2eee7;}
            QPushButton:disabled {color:#b4c3ba;}
        """)
        row=QHBoxLayout(self)
        row.setContentsMargins(2,2,2,2)
        row.setSpacing(0)
        self.value=QDoubleSpinBox()
        self.value.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value.setAccessibleName(title)
        self.value.setRange(low,high)
        self.value.setSingleStep(step)
        self.value.setDecimals(2 if step<1 else 0)
        self.value.setSuffix(unit)
        self.value.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        minus=button('−',self.value.stepDown)
        plus=button('+',self.value.stepUp)
        for control,verb in ((minus,'减小'),(plus,'增大')):
            control.setFixedSize(28,30)
            control.setAccessibleName(verb+title)
            control.setAutoRepeat(True)
        row.addWidget(minus)
        row.addWidget(self.value,1)
        row.addWidget(plus)
        self.value.valueChanged.connect(lambda v:minus.setEnabled(v>low))
        self.value.valueChanged.connect(lambda v:plus.setEnabled(v<high))
        minus.setEnabled(False)


def divider():
    line=QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet('background:#e5ece8;border:none;')
    return line


class StyleForm(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.pane=QWidget()
        self.pane.setObjectName('StylePane')
        self.pane.setStyleSheet('QWidget#StylePane {background:white;}')
        self.body=QVBoxLayout(self.pane)
        self.body.setContentsMargins(0,0,0,0)
        self.grid=QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.body.setSpacing(3)
        self.grid.setVerticalSpacing(3)
        self.cover=CoverPreview()
        self.cover.setMinimumSize(48,64)
        self.cover_row=QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.cover_controls=QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.cover.setStyleSheet('background:#edf4ef;color:#62826e;border:1px solid #dbe8df;border-radius:5px;')
        self.setWidget(self.pane)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_cover()

    def fit_cover(self):
        height=self.viewport().height()
        width=self.viewport().width()
        # Budget the spacing against window height so switching to the taller
        # workspace header does not take that extra space out of the picture.
        slots=max(1,self.body.count()-1+self.grid.rowCount()-1)
        available=height-self.body.minimumSize().height()+self.cover_row.minimumSize().height()
        free=available+slots*self.body.spacing()
        target=max(80,round((self.window().height()-600)*.6))
        gap=max(2,min(16,(free-target)//slots))
        self.body.setSpacing(gap)
        self.grid.setVerticalSpacing(gap)
        remaining=max(self.cover_row.minimumSize().height(),free-slots*gap)
        source=self.cover.source
        aspect=source.width()/source.height() if source else .73
        side_width=round(width*.54)
        # Stack only when the image below the controls will be at least as large.
        expanded=source is not None and remaining>=max(210,side_width/aspect+60)
        direction=QBoxLayout.Direction
        self.cover_row.setDirection(direction.BottomToTop if expanded else direction.LeftToRight)
        self.cover_row.setSpacing(10 if expanded else 14)
        self.cover_controls.setDirection(direction.LeftToRight if expanded else direction.TopToBottom)
        self.cover_controls.setSpacing(8 if expanded else 5)
        self.cover_controls.setStretch(0,1 if expanded else 0)
        limit=width if expanded else min(side_width,round(remaining*max(.73,aspect)))
        self.cover.setMaximumWidth(max(48,limit))


class Inspector(QFrame):
    def __init__(self):
        super().__init__()
        self.form=StyleForm()

    def sizeHint(self):
        size=super().sizeHint()
        source=self.form.cover.source
        if source:
            # Once the image fits at full panel width, extra height cannot enlarge it.
            width=self.form.viewport().width()
            size.setHeight(max(810,593+round(width*source.height()/source.width())))
        else:
            size.setHeight(740)
        return size


class StyleControls:
    def build_inspector(self):
        self.inspector=Inspector()
        self.inspector.setObjectName('Card')
        box=QVBoxLayout(self.inspector)
        box.setContentsMargins(16,11,16,11)
        box.setSpacing(10)
        heading=QHBoxLayout()
        heading.addWidget(label('阅读样式','Section'),1)
        self.open_preview=button('预览效果',self.show_reading_preview)
        self.open_preview.setStyleSheet('padding:6px 12px;color:#276b50;')
        heading.addWidget(self.open_preview)
        box.addLayout(heading)
        self.style_scroll=form=self.inspector.form
        box.addWidget(form,1)
        body=form.body
        device=QHBoxLayout()
        device.addWidget(label('机型预设','Muted'))
        self.preset_combo=QComboBox()
        for key,profile in PRESETS.items():
            self.preset_combo.addItem(profile['name'],key)
        self.preset_combo.currentIndexChanged.connect(self.use_preset)
        device.addWidget(self.preset_combo,1)
        body.addLayout(device)
        body.addWidget(divider())
        paragraph=QHBoxLayout()
        paragraph.addWidget(label('正文排版','Section'),1)
        self.reset_style=button('恢复预设',self.use_preset,'Quiet')
        self.reset_style.setToolTip('恢复当前机型的字号、间距、缩进和页面留白')
        paragraph.addWidget(self.reset_style)
        body.addLayout(paragraph)
        self.spins={}
        for i,(key,title,low,high,step,unit) in enumerate((
            ('font_size','字号基准',10,40,1,' px'),('line_height','行间距',1,3,.05,' 倍'),
            ('paragraph_gap','段后距离',0,3,.05,' em'),('indent','首行缩进',0,4,.5,' 字'))):
            column=QVBoxLayout()
            column.setSpacing(4)
            column.addWidget(label(title,'Muted'))
            control=Stepper(title,low,high,step,unit)
            self.spins[key]=control.value
            control.value.valueChanged.connect(self.update_preview)
            column.addWidget(control)
            form.grid.addLayout(column,i//2,i%2)
        body.addLayout(form.grid)
        align=QHBoxLayout()
        self.indent_mode=QComboBox()
        for title,mode in [('只补齐缺失缩进','missing'),('统一首行缩进','all'),('取消首行缩进','none')]:
            self.indent_mode.addItem(title,mode)
        self.indent_mode.currentIndexChanged.connect(self.update_preview)
        align.addWidget(self.indent_mode,3)
        self.alignment=QComboBox()
        self.alignment.addItem('两端对齐','justify')
        self.alignment.addItem('左对齐','left')
        self.alignment.currentIndexChanged.connect(self.update_preview)
        align.addWidget(self.alignment,2)
        body.addLayout(align)
        body.addWidget(divider())
        fonts=QHBoxLayout()
        fonts.addWidget(label('正文字体','Section'),1)
        self.font_file=button('导入 TTF / OTF…',self.choose_font,'Quiet')
        fonts.addWidget(self.font_file)
        body.addLayout(fonts)
        self.font_combo=QComboBox()
        self.font_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.font_combo.currentIndexChanged.connect(self.font_changed)
        body.addWidget(self.font_combo)
        self.subset=QCheckBox('只嵌入本书用到的字形')
        self.subset.setChecked(True)
        body.addWidget(self.subset)
        body.addWidget(divider())
        self.cover_preview=form.cover
        form.cover_row.addWidget(self.cover_preview,1)
        details=QVBoxLayout()
        details.setSpacing(5)
        details.addWidget(label('书籍封面','Section'))
        self.cover_default=label('保留原书封面','Muted')
        details.addWidget(self.cover_default)
        self.cover_source=''
        self.cover_path=QLineEdit()
        self.cover_path.setReadOnly(True)
        self.cover_path.setAccessibleName('封面文件')
        self.cover_path.setStyleSheet('padding:0;border:none;background:white;color:#597166;min-height:18px;')
        details.addWidget(self.cover_path)
        actions=QHBoxLayout()
        self.cover_choose=button('选择图片…',self.choose_cover)
        self.cover_choose.setStyleSheet('padding:6px 12px;')
        actions.addWidget(self.cover_choose)
        self.cover_clear=button('清除',lambda:self.set_cover(''),'Quiet')
        actions.addWidget(self.cover_clear)
        form.cover_controls.addLayout(details,1)
        form.cover_controls.addLayout(actions)
        actions.setAlignment(Qt.AlignmentFlag.AlignLeft)
        controls=QVBoxLayout()
        controls.setSpacing(0)
        controls.addStretch()
        controls.addLayout(form.cover_controls)
        controls.addStretch()
        form.cover_row.addLayout(controls)
        body.addLayout(form.cover_row,1)
        self.preview_dialog=QDialog(self)
        self.preview_dialog.setWindowTitle('阅读效果预览')
        self.preview_dialog.setWindowFlags(self.preview_dialog.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint)
        area=self.screen().availableGeometry()
        self.preview_dialog.resize(min(620,area.width()-32),min(840,area.height()-70))
        preview_box=QVBoxLayout(self.preview_dialog)
        self.preview=ReaderPreview()
        preview_box.addWidget(self.preview,1)
        preview_box.addWidget(label('排版示意 · 实际效果随 Kindle 阅读设置变化','Muted',True))

    def show_reading_preview(self):
        self.select_preview()
        self.update_preview()
        if self.preview_dialog.isMinimized():
            self.preview_dialog.showNormal()
        else:
            self.preview_dialog.show()
        self.preview_dialog.raise_()
        self.preview_dialog.activateWindow()
