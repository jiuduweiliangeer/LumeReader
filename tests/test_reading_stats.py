from datetime import datetime, date
import os
from pathlib import Path
import sqlite3
import struct
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')

from lume import reading_stats as stats, storage
from lume.reading_data import Snapshot, TIMER, parse_metrics, collect, page_turns
from lume.devices import Device


def ms(value):
    return int(datetime.fromisoformat(value).timestamp()*1000)


def metric(elapsed, when='2026-03-01T10:00:00'):
    return (TIMER+struct.pack('>bqbqbq',2,0,2,elapsed,2,240)+
            b'page.history.record\x03\x00\x00\x03xyz\x02'+struct.pack('>q',ms(when)))


@pytest.fixture
def kindle(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DATA',tmp_path/'local')
    root=tmp_path/'reader'
    docs=root/'documents'
    docs.mkdir(parents=True)
    (docs/'清晨.kfx').write_bytes(b'example')
    side=docs/'清晨.sdr'
    side.mkdir()
    (side/'a.yjf').write_bytes(metric(3603000))
    (side/'b.azw3f').write_bytes(metric(45000))
    (docs/'My Clippings.txt').write_text('清晨\n- 您的标注 | 添加于 2026年3月7日\n\n私人摘抄\n==========\n',encoding='utf8')
    cache=root/'system/fmcache'
    cache.mkdir(parents=True)
    db=sqlite3.connect(cache/'fmcache.db')
    db.execute('create table records(schema_name text,created_timestamp integer,reading_session_id integer)')
    start=ms('2026-03-02T12:00:00')
    db.executemany("insert into records values('ereader_book_page_turn',?,?)",
                   [(start+x*1000,sid) for x,sid in ((0,1),(24,1),(24,1),(60,1),(65,2),(400,2))])
    db.commit()
    db.close()
    return Device('模拟 Kindle','usb',str(docs))


def test_krds_truncated_and_empty():
    assert parse_metrics(metric(23000)) == (23000,240,{'2026-03-01'})
    assert parse_metrics(TIMER+b'\x02') == (0,0,set())
    assert parse_metrics(metric(-5))[0]==0
    assert parse_metrics(b'page.history.record\x03\x00\xff\xff')[2]==set()
    with pytest.raises(ValueError):
        page_turns(b'not a database')


def test_idempotent_and_private(kindle):
    root=Path(kindle.path).parent
    def before():
        return {p:p.read_bytes() for p in root.rglob('*') if p.is_file()}
    files=before()
    first=stats.sync(kindle)
    second=stats.sync(kindle)
    assert first.books==second.books
    assert second.total==3648000 and len(second.books)==1
    assert len(second.loose)==1 and second.loose[0]['ms']==45000
    assert len(second.days)==3 and stats.longest_streak(second.days)==2
    assert sum(v.turns for v in second.days.values())==5
    assert sum(v.ms for v in second.days.values())==60000
    assert second.books[0]['dates']==['2026-03-01']
    assert files==before()
    assert '私人摘抄'.encode() not in (storage.DATA/'reading.sqlite3').read_bytes()


def test_deleted_after_sync_and_offline(kindle):
    docs=Path(kindle.path)
    r=stats.sync(kindle)
    (docs/'清晨.kfx').unlink()
    (docs/'清晨.sdr/a.yjf').write_bytes(metric(4000000,'2026-03-08T11:00:00'))
    (docs.parent/'system/fmcache/fmcache.db').unlink()
    r=stats.sync(kindle)
    assert r.total==4045000 and not r.books[0]['present']
    assert not r.shelf and len(r.history)==2
    assert len(r.loose)==1 and len(r.books[0]['dates'])==2
    assert sum(x.turns for x in r.days.values())==5
    (docs/'清晨.sdr/a.yjf').unlink()
    assert stats.sync(kindle).total==4045000
    assert stats.report(r.key).books==r.books
    (docs/'清晨.kfx').touch()
    (docs/'清晨.sdr/a.yjf').write_bytes(metric(2500))
    synced=stats.sync(kindle)
    assert synced.books[0]['present'] and synced.total==4045000


def test_orphan_becomes_linked_and_profiles_are_separate(kindle):
    docs=Path(kindle.path)
    (docs/'清晨.kfx').unlink()
    first=stats.sync(kindle)
    assert first.total==3648000 and len(first.history)==2 and not first.shelf
    (docs/'清晨.kfx').touch()
    assert stats.sync(kindle).total==3648000
    assert len(stats.report(first.key).loose)==1
    stats.merge('second','second',Snapshot())
    assert stats.report('second').total==0
    assert len(stats.devices())==2


def test_duplicate_timer_copy_is_counted_once(kindle):
    side=Path(kindle.path)/'清晨.sdr'
    (side/'copy.mbs').write_bytes((side/'a.yjf').read_bytes())
    for _ in range(2):
        result=stats.sync(kindle)
        assert result.total==3648000 and len(result.history)==1 and len(result.shelf)==1
    (Path(kindle.path)/'清晨.kfx').unlink()
    result=stats.sync(kindle)
    assert result.total==3648000 and len(result.history)==2 and not result.shelf
    from lume.ui_reading import book_status
    assert book_status(result.history[0])=='已删除'


def test_midnight_and_session_boundaries():
    one=ms('2026-01-30T23:59:30')
    days=stats.build_days([],[(one,'a'),(one+90000,'a'),(one+95000,'b'),(one+300000,'b')])
    assert days[date(2026,1,30)].ms==30000
    assert days[date(2026,1,31)].ms==60000
    assert stats.longest_streak([])==0


def test_corrupt_database_does_not_replace_archive(kindle):
    stats.sync(kindle)
    db=Path(kindle.path).parent/'system/fmcache/fmcache.db'
    db.write_bytes(b'corrupt')
    assert collect(kindle).warnings
    assert sum(d.turns for d in stats.sync(kindle).days.values())==5


def test_calendar_activity_colors_and_hints():
    from lume.ui_reading import activity_hint, activity_color, NO_ACTIVITY, ACTIVITY_ONLY, TIMED_COLORS
    assert activity_color(None)==NO_ACTIVITY and activity_hint(None)=='无阅读记录'
    for sample in (stats.Day(sources={'clip'}),stats.Day(sources={'page'}),stats.Day(turns=1)):
        assert activity_color(sample)==ACTIVITY_ONLY
        assert activity_hint(sample)=='当日有阅读活动'
    for minutes,level in ((1,0),(29,0),(30,1),(59,1),(60,2),(90,2)):
        sample=stats.Day(ms=minutes*60000,turns=14)
        assert activity_color(sample)==TIMED_COLORS[level]
        assert '估算阅读时长' in activity_hint(sample) and '翻页 14 次' in activity_hint(sample)


def test_ui_activity_sync_and_filter(kindle,monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from lume.ui import MainWindow,apply_theme
    from lume import device_library
    app=QApplication.instance() or QApplication([])
    apply_theme(app)
    monkeypatch.setattr(MainWindow,'refresh_devices',lambda self:None)
    monkeypatch.setattr(device_library,'refresh_books',device_library.list_books)
    monkeypatch.setattr(MainWindow,'task',lambda self,fn,done,fail,progress=None:done(fn(progress)))
    w=MainWindow()
    w.device_timer.stop()
    w.show()
    w.nav[4].click()
    panel=w.reading
    w.device_combo.addItem(kindle.name,kindle)
    assert panel.data.total==3648000 and w.stack.currentWidget()==panel
    assert panel.table.rowCount()==2
    panel.search.setText('找不到')
    assert panel.table.rowCount()==0 and not panel.detail.isEnabled()
    panel.search.clear()
    assert [t.text() for t in panel.titles]==['累计阅读时长','在架书籍','历史阅读记录','阅读天数']
    assert [v.text() for v in panel.values]==['1 小时 0 分','1 本','1 条','3 天']
    panel.scope.setCurrentIndex(1)
    assert panel.table.rowCount()==1 and panel.table.item(0,4).text()=='在架'
    panel.scope.setCurrentIndex(2)
    assert panel.table.item(0,4).text()=='历史'
    assert panel.table.rowCount()==1 and panel.detail.isEnabled()
    for width,height in [(800,540),(1340,900),(2560,1392),(800,540)]:
        w.sidebar.set_collapsed(False)
        w.resize(width,height)
        app.processEvents()
        assert panel.table.horizontalScrollBar().maximum()==0
        assert panel.table.height()>=88
        assert panel.chart.width()>=500
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QSignalSpy, QTest
    assert not panel.back_to_year.isVisible()
    for use_escape in (False,True):
        app.processEvents()
        target=next(rect for rect,day in panel.chart.cells if day==date(2026,3,2))
        QTest.mouseClick(panel.chart,Qt.MouseButton.LeftButton,pos=target.center().toPoint())
        app.processEvents()
        assert panel.back_to_year.isVisible() and panel.chart.month==3
        assert not panel.calendar_tip.isVisible()
        assert '翻页 5 次' in panel.period_summary.text()
        if use_escape:
            # QPushButton animates a shortcut activation before emitting clicked.
            clicked=QSignalSpy(panel.back_to_year.clicked)
            QTest.keyClick(panel.chart,Qt.Key.Key_Escape)
            assert len(clicked) or clicked.wait(1000)
        else:
            QTest.mouseClick(panel.back_to_year,Qt.MouseButton.LeftButton)
        app.processEvents()
        assert not panel.back_to_year.isVisible()
        assert panel.month.currentIndex()==panel.chart.month==0
        assert panel.calendar_tip.isVisible()
        assert panel.chart.year==2026 and len(panel.chart.cells)==365
        assert panel.scope.currentIndex()==2
    w.device_combo.clear()
    assert not panel.sync_button.isEnabled() and panel.data.total==3648000
    w.close()
