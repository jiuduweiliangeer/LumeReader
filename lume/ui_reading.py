"""Offline reading dashboard using the same Qt theme as the bookshelf."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta

from PyQt6.QtCore import Qt, QRectF, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QTableWidget,
                             QTableWidgetItem, QHeaderView, QAbstractItemView, QToolTip,
                             QStyledItemDelegate, QSizePolicy, QLineEdit, QDialog, QFormLayout)

from . import reading_stats as stats
from .ui_parts import card, label, button
from .device_library import device_key


def duration(ms, exact=False):
    if not ms:
        return '—'
    seconds = ms//1000
    h, rem = divmod(seconds,3600)
    m, s = divmod(rem,60)
    if exact:
        return f'{h:02d}:{m:02d}:{s:02d}' if seconds else '< 1 秒'
    if h:
        return f'{h} 小时 {m} 分'
    return f'{m} 分 {s} 秒' if m else f'{s} 秒' if s else '< 1 秒'


def combo(width):
    box = QComboBox()
    box.setFixedWidth(width)
    box.setStyleSheet('QComboBox {min-height:22px;padding:4px 8px;}')
    return box


NO_ACTIVITY = '#e9eeec'
ACTIVITY_ONLY = '#b2ddc4'
TIMED_COLORS = ('#54a881', '#34865f', '#1d6247')


def activity_color(item):
    if not item:
        return NO_ACTIVITY
    if not item.ms:
        return ACTIVITY_ONLY
    minutes = item.ms // 60000
    return TIMED_COLORS[0 if minutes < 30 else 1 if minutes < 60 else 2]


def activity_hint(item):
    if not item:
        return '无阅读记录'
    if not item.ms:
        return '当日有阅读活动'
    text = '估算阅读时长 '+duration(item.ms,True)
    if item.turns:
        text += f' · 翻页 {item.turns} 次'
    return text


def activity_legend():
    row = QHBoxLayout()
    row.setSpacing(4)
    for colors, text in [((NO_ACTIVITY,), '无记录'), ((ACTIVITY_ONLY,), '有阅读活动'),
                         (TIMED_COLORS, '估算时长')]:
        if row.count():
            row.addSpacing(6)
        for color in colors:
            swatch = QWidget()
            swatch.setFixedSize(10,10)
            swatch.setStyleSheet(f'background:{color};border-radius:2px;')
            row.addWidget(swatch)
        caption = label(text,'Muted')
        if colors == TIMED_COLORS:
            caption.setToolTip('由浅至深分别为不足 30 分钟、30 至 59 分钟、1 小时及以上。')
        row.addWidget(caption)
    return row


class ActivityChart(QWidget):
    """Annual activity by weekday, monthly activity by day, both with hover details."""
    choose_month = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumHeight(98)
        self.cells = []
        self.days = {}
        self.year = date.today().year
        self.month = 0

    def change(self, days, year, month):
        self.days, self.year, self.month = days, year, month
        self.cells.clear()
        self.unsetCursor()
        QToolTip.hideText()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.cells.clear()
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        def caption(x,y,text):
            p.setPen(QColor('#62796e'))
            p.drawText(int(x),int(y),text)
        def draw(rect,day,color):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(rect,2,2)
            self.cells.append((rect,day))
        if self.month:
            count = monthrange(self.year,self.month)[1]
            step = (self.width()-8)/count
            peak = max([v.ms for v in self.days.values()]+[1])
            base = self.height()-22
            for i in range(count):
                d = date(self.year,self.month,i+1)
                item = self.days.get(d)
                x = 4+i*step
                if item and item.ms:
                    h = max(8,(base-7)*item.ms/peak)
                    rect = QRectF(x,base-h,step*.74,h)
                else:
                    # An activity marker has no duration and should not look like a short bar.
                    rect = QRectF(x+step*.37-3,base-6,6,6)
                draw(rect,d,activity_color(item))
                self.cells[-1] = (QRectF(x,0,step,self.height()),d)
                if i%2 == 0 or step>28:
                    caption(x+step*.37-3*len(str(i+1)),base+16,str(i+1))
        else:
            start = date(self.year,1,1)
            end = date(self.year,12,31)
            offset = start.weekday()
            cols = ((end-start).days+offset)//7+1
            step = (self.width()-32)/cols
            row = (self.height()-20)/7
            for n in (0,2,4,6):
                caption(0,20+row*(n+.5)+4,'周'+'一二三四五六日'[n])
            for i in range((end-start).days+1):
                day = start+timedelta(days=i)
                x = 31+((i+offset)//7)*step
                y = 20+day.weekday()*row
                if day.day == 1:
                    caption(x,12,f'{day.month}月')
                draw(QRectF(x,y,step-2,row-2),day,activity_color(self.days.get(day)))
        p.end()

    def mouseMoveEvent(self,event):
        for rect, day in self.cells:
            if rect.contains(event.position()):
                item = self.days.get(day)
                text = activity_hint(item)
                self.setCursor(Qt.CursorShape.PointingHandCursor if not self.month else Qt.CursorShape.ArrowCursor)
                QToolTip.showText(event.globalPosition().toPoint(),day.isoformat()+'\n'+text,self)
                return
        QToolTip.hideText()

    def mousePressEvent(self,event):
        if not self.month and event.button() == Qt.MouseButton.LeftButton:
            for rect,day in self.cells:
                if rect.contains(event.position()):
                    self.choose_month.emit(day.month)
                    break


class RankBar(QStyledItemDelegate):
    def paint(self,painter,option,index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        r = QRectF(option.rect).adjusted(9,0,-12,0)
        r.setTop(option.rect.center().y()-3)
        r.setHeight(6)
        painter.setBrush(QColor('#e8f1ec'))
        painter.drawRoundedRect(r,3,3)
        r.setWidth(max(2,r.width()*index.data(Qt.ItemDataRole.UserRole)))
        painter.setBrush(QColor('#419675'))
        painter.drawRoundedRect(r,3,3)
        painter.restore()


def book_status(rec):
    return '历史' if 'file' in rec else '在架' if rec['present'] else '已删除'


class StatsDialog(QDialog):
    def __init__(self,parent,caption,title,value,subtitle):
        super().__init__(parent)
        self.setWindowTitle(caption)
        self.setMinimumWidth(440)
        self.resize(490,320)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(22,20,22,18)
        self.box.setSpacing(12)
        heading = label(title,'Section',True)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.box.addWidget(heading)
        panel,content = card()
        content.setSpacing(6)
        content.addWidget(label(subtitle,'Muted'))
        content.addWidget(label(value,'Title'))
        self.form = QFormLayout()
        self.form.setHorizontalSpacing(28)
        self.form.setVerticalSpacing(9)
        content.addLayout(self.form)
        self.box.addWidget(panel)

    def field(self,name,value):
        self.form.addRow(label(name,'Muted'),label(value,'',True))

    def explain(self,description):
        self.box.addWidget(label(description,'Muted',True))
        self.box.addWidget(button('关闭',self.accept,'Primary'),0,Qt.AlignmentFlag.AlignRight)


class ReadingPanel(QWidget):
    def __init__(self,owner):
        super().__init__()
        self.owner = owner
        self.data = stats.Report()
        self.active = False
        self.auto_key = ''
        self.setObjectName('ReadingPanel')
        box = QVBoxLayout(self)
        head = QHBoxLayout()
        head.addWidget(label('阅读统计','Title'))
        head.addStretch()
        self.breakdown = button('计时明细',self.show_totals)
        head.addWidget(self.breakdown)
        self.devices = combo(228)
        self.devices.currentIndexChanged.connect(self.select_device)
        head.addWidget(self.devices)
        self.sync_button = button('同步统计',self.refresh,'Primary')
        head.addWidget(self.sync_button)
        box.addLayout(head)
        self.subtitle = label('连接 Kindle 后自动同步，拔线后仍可查看历史。','Muted')
        box.addWidget(self.subtitle)
        self.status = label('','Muted',True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.status)

        metrics, row = card()
        row.setContentsMargins(16,12,16,12)
        items = QHBoxLayout()
        self.values = []
        self.titles = []
        for i,title in enumerate(('累计阅读时长','在架书籍','历史阅读记录','阅读天数')):
            group = QVBoxLayout()
            group.setSpacing(3)
            self.titles.append(label(title,'Muted'))
            group.addWidget(self.titles[-1])
            value = label('—')
            value.setStyleSheet('font-size:21px;font-weight:600;color:#226b50;')
            self.values.append(value)
            group.addWidget(value)
            items.addLayout(group,6 if i==0 else 4)
        row.addLayout(items)
        box.addWidget(metrics)

        calendar, self.chart_box = card()
        self.chart_box.setContentsMargins(16,10,16,10)
        self.chart_box.setSpacing(6)
        period = QHBoxLayout()
        self.chart_title = label('阅读日历','Section')
        period.addWidget(self.chart_title)
        self.calendar_tip = label('点击日期查看当月','Muted')
        period.addWidget(self.calendar_tip)
        period.addStretch()
        self.back_to_year = button('← 返回全年',lambda: self.month.setCurrentIndex(0))
        self.back_to_year.setStyleSheet('padding:6px 12px;color:#226b50;font-weight:600;')
        self.back_to_year.setToolTip('返回全年热力图（Esc）')
        self.back_to_year.setShortcut('Esc')
        self.back_to_year.hide()
        period.addWidget(self.back_to_year)
        self.year = combo(92)
        self.month = combo(86)
        self.month.addItem('全年')
        self.month.addItems([str(i)+' 月' for i in range(1,13)])
        for c in (self.year,self.month):
            c.currentIndexChanged.connect(self.period_changed)
            period.addWidget(c)
        self.chart_box.addLayout(period)
        self.chart = ActivityChart()
        self.chart.choose_month.connect(self.month.setCurrentIndex)
        self.chart_box.addWidget(self.chart)
        self.period_summary = label('','Muted',True)
        footer = QHBoxLayout()
        footer.setSpacing(12)
        footer.addWidget(self.period_summary,1)
        footer.addLayout(activity_legend())
        self.chart_box.addLayout(footer)
        self.period_summary.setToolTip('同一次阅读中，相邻翻页间隔不超过 3 分钟时计入估算。只有划线或阅读位置的日期只计天数。')
        box.addWidget(calendar)

        panel, content = card()
        content.setContentsMargins(14,10,14,10)
        content.setSpacing(6)
        top = QHBoxLayout()
        self.ranking = label('书籍阅读时长','Section')
        top.addWidget(self.ranking)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('搜索书名')
        self.search.setMaximumWidth(228)
        self.search.setMinimumWidth(90)
        self.search.setStyleSheet('min-height:22px;padding:4px 8px;')
        self.search.textChanged.connect(self.show_books)
        top.addWidget(self.search)
        self.scope = combo(142)
        self.scope.addItems(['全部记录','在架书籍','历史阅读记录'])
        self.scope.currentIndexChanged.connect(self.show_books)
        top.addWidget(self.scope)
        self.detail = button('单本详情',self.show_book)
        top.addWidget(self.detail)
        content.addLayout(top)
        self.table = QTableWidget(0,5)
        self.table.setHorizontalHeaderLabels(['书名','累计时长','相对时长','平均词数 / 分','状态'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        for col,width in enumerate((110,170,116,94),1):
            self.table.setColumnWidth(col,width)
        self.table.setItemDelegateForColumn(2,RankBar(self.table))
        self.table.setMinimumHeight(88)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
        self.table.cellDoubleClicked.connect(lambda *_:self.show_book())
        self.table.itemSelectionChanged.connect(
            lambda:self.detail.setEnabled(bool(self.table.selectedItems())))
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        content.addWidget(self.table,1)
        self.empty = label('','Muted',True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(self.empty,1)
        box.addWidget(panel,1)
        try:
            self.reload()
        except Exception as exc:
            self.status.setText('无法读取本地统计 · '+str(exc))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not hasattr(self,'chart'):
            return
        self.table.setColumnHidden(2,self.width()<840)
        self.table.setColumnHidden(3,self.width()<630)
        self.chart.setFixedHeight(max(103,min(208,(self.height()-210)//4)))
        self.devices.setFixedWidth(174 if self.width()<730 else 286)
        self.search.setMaximumWidth(144 if self.width()<740 else 228)

    def reload(self,report=None):
        profiles = stats.devices()
        self.devices.blockSignals(True)
        self.devices.clear()
        for key,name in profiles:
            display = name.replace('Kindle Paperwhite Signature Edition','Paperwhite 签名版')
            self.devices.addItem(display+(' · '+key[:4] if len(profiles)>1 else ''),key)
        if report:
            self.devices.setCurrentIndex(self.devices.findData(report.key))
        self.devices.blockSignals(False)
        self.devices.setVisible(bool(profiles))
        self.select_device(report=report)

    def select_device(self,index=0,report=None):
        key = self.devices.currentData()
        same = self.data.key == key
        try:
            self.data = report or (stats.report(key) if key else stats.Report())
        except Exception as exc:
            self.status.setText('无法读取本地统计 · '+str(exc))
            return
        r = self.data
        self.status.setText(('上次同步 '+r.synced.replace('T',' ') + (' · '+r.warning if r.warning else ''))
                            if key else '尚无记录 · 请连接并解锁 Kindle')
        self.breakdown.setEnabled(bool(key))
        shelf, history = r.shelf, r.history
        self.scope.setItemText(0,f'全部记录 ({len(shelf)+len(history)})')
        self.scope.setItemText(1,f'在架书籍 ({len(shelf)})')
        self.scope.setItemText(2,f'历史记录 ({len(history)})')
        values = (duration(r.total),f'{len(shelf)} 本',f'{len(history)} 条',f'{len(r.days)} 天')
        for widget,value in zip(self.values,values):
            widget.setText(value if key else '—')
        self.values[0].setToolTip('Kindle 计时合计 · '+duration(r.total,True)+'\n包含在架和历史记录，不重复累加每日估算。')
        self.values[1].setToolTip('当前书架上有计时记录的书籍。')
        self.values[2].setToolTip('包括已删除的书籍和仅保留计时文件的历史记录。')
        self.values[3].setToolTip('有翻页、阅读位置或摘抄记录的日期。未同步的历史可能不完整。')
        years = sorted({d.year for d in r.days} or {date.today().year}, reverse=True)
        old = self.year.currentData()
        self.year.blockSignals(True)
        self.year.clear()
        for year in years:
            self.year.addItem(f'{year} 年',year)
        if same and old in years:
            self.year.setCurrentIndex(years.index(old))
        self.year.blockSignals(False)
        if not same:
            self.search.clear()
            self.month.setCurrentIndex(0)
            self.scope.setCurrentIndex(0)
        self.period_changed()
        self.show_books()

    def period_changed(self):
        year,month = self.year.currentData(),self.month.currentIndex()
        days = {d:v for d,v in self.data.days.items() if d.year==year and (not month or d.month==month)}
        self.chart_title.setText('每日阅读活动' if month else '阅读日历')
        self.back_to_year.setVisible(month > 0)
        self.calendar_tip.setVisible(month == 0)
        self.chart.change(days,year,month)
        timed = [v for v in days.values() if v.ms]
        turns = sum(v.turns for v in days.values())
        text = f'阅读 {len(days)} 天' if days else '无阅读记录'
        if turns:
            text += f' · 翻页 {turns} 次'
        if timed:
            text += f' · {len(timed)} 天合计约 {duration(sum(v.ms for v in timed))}'
        self.period_summary.setText(text)

    def show_books(self):
        scope = self.scope.currentIndex()
        if scope == 1:
            rows = self.data.shelf
        elif scope == 2:
            rows = self.data.history
        else:
            rows = sorted(self.data.books+self.data.loose,key=lambda r:-r['ms'])
        term = self.search.text().strip().casefold()
        self.rows = rows = [r for r in rows if term in r['title'].casefold()]
        self.ranking.setText('历史阅读记录' if scope==2 else '书籍阅读时长')
        self.table.clearSelection()
        self.detail.setEnabled(False)
        self.table.setRowCount(len(rows))
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.empty.setText('没有符合条件的计时记录')
        for i,rec in enumerate(rows):
            speed = round(rec['words']*60000/rec['ms']) if rec['words'] and rec['ms']>=60000 else 0
            status = book_status(rec)
            title = rec['title']
            for col,text in enumerate((title,duration(rec['ms'],True),'',str(speed) if speed else '—',status)):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole,rec['ms']/rows[0]['ms'])
                item.setToolTip(title+' · '+rec['format']+'\n累计 '+duration(rec['ms'],True)+
                                ('\n最近位置记录 '+rec['last_day'] if rec['last_day'] else '')+
                                '\n速度按 Kindle 记录的词数估算')
                self.table.setItem(i,col,item)
        if rows:
            self.table.selectRow(0)
        self.table.scrollToTop()

    def show_totals(self):
        r = self.data
        dialog = StatsDialog(self,'Kindle 计时明细',r.name,duration(r.total,True),'累计阅读时长')
        for title,rows,unit in [('在架书籍',r.shelf,'本'),('历史阅读记录',r.history,'条')]:
            dialog.field(f'{title} · {len(rows)} {unit}',duration(sum(b['ms'] for b in rows),True))
        dialog.field('最长连续阅读',f'{stats.longest_streak(r.days)} 天')
        dialog.explain('累计时长包含在架和历史记录。重复同步只计一次，书籍不同版本的计时可能重叠。每日估算不另计。')
        dialog.exec()

    def show_book(self):
        row = self.table.currentRow()
        if not 0 <= row < len(self.rows):
            return
        rec = self.rows[row]
        dialog = StatsDialog(self,'单本阅读详情',rec['title'],duration(rec['ms'],True),
                             rec['format']+'   ·   '+book_status(rec))
        words = rec['words']
        speed = round(words*60000/rec['ms']) if words and rec['ms']>=60000 else None
        dialog.field('Kindle 计词',f'{words:,}' if words else '—')
        dialog.field('平均阅读速度',f'{speed} 词 / 分钟' if speed else '记录不足')
        dates = rec['dates']
        dialog.field('阅读位置记录','、'.join(dates[-8:]) if dates else '没有日期记录')
        dialog.explain('Kindle 只保留了计时文件。这条历史记录已计入累计阅读时长。' if 'file' in rec
                       else '时长来自 Kindle 的书内计时器。阅读位置日期可能不完整，词数以 Kindle 的分词方式为准。')
        dialog.exec()

    def update_actions(self):
        o = self.owner
        self.sync_button.setEnabled(bool(o.current_device()) and not
                                    (self.active or o._device_busy or o._batch_busy or o._scanning))
        if not o.current_device():
            self.auto_key = ''
            self.sync_button.setToolTip('连接并解锁 Kindle 后同步')
        else:
            self.sync_button.setToolTip('同步当前设备 · '+o.current_device().name)

    def on_connected(self):
        key = device_key(self.owner.current_device())
        if key and self.auto_key != key and self.sync_button.isEnabled():
            self.refresh()

    def refresh(self):
        o = self.owner
        device = o.current_device()
        if not device or not self.sync_button.isEnabled():
            return
        self.auto_key = device_key(device)
        self.active = o._device_busy = True
        self.devices.setEnabled(False)
        self.status.setText('正在同步阅读统计…')
        o.update_actions()
        def finish():
            self.active = o._device_busy = False
            self.devices.setEnabled(True)
            o.update_actions()
        def failed(message):
            finish()
            self.auto_key = ''
            self.status.setText('同步未完成，已保留原记录 · '+message)
        def done(result):
            finish()
            try:
                self.reload(result)
            except Exception as exc:
                self.status.setText('无法显示本地统计 · '+str(exc))
        o.task(lambda progress:stats.sync(device,progress),done,failed,self.status.setText)
