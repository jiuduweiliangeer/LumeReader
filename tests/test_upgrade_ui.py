import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import pytest
from PyQt6.QtWidgets import QApplication,QDialog
from PyQt6.QtCore import Qt
from lume.ui import MainWindow
from lume.devices import Device

@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])

@pytest.fixture
def window(app,tmp_path,monkeypatch):
    import lume.storage as storage
    monkeypatch.setattr(storage,'DATA',tmp_path/'data')
    monkeypatch.setattr(MainWindow,'refresh_devices',lambda *a,**kw:None)
    monkeypatch.setattr(MainWindow,'refresh_library',lambda *a,**kw:None)
    w=MainWindow();w.device_timer.stop()
    yield w
    w.busy(False);w.close()


def test_recommendation_is_visible_before_queue_starts(window,monkeypatch,tmp_path):
    import lume.kindle_formats as formats
    monkeypatch.setattr(formats,'find_kindlegen',lambda *a:'kindlegen.exe')
    window.device_combo.addItem('Voyage',Device('Voyage','usb',str(tmp_path),model='voyage'))
    window.device_changed()
    assert window.output_format.currentData()=='azw3'
    assert 'Voyage' in window.recommendation_hint.text()
    assert 'AZW3' in window.recommendation_hint.text()
    window.output_format.setCurrentIndex(window.output_format.findData('kfx'))
    window.device_changed()
    assert window.output_format.currentData()=='kfx','Periodic device refresh must keep the user override'
    assert window.layout_for_source('book.txt')['kfx_mode']=='legacy'
    window.device_model.setCurrentIndex(window.device_model.findData('paperwhite6'))
    assert window.output_format.currentData()=='kfx'
    window.device_combo.clear()
    assert window.output_format.currentData()=='kfx'


def test_preset_retains_cover_and_font(window,tmp_path):
    from lume.fonts import available_fonts
    from PIL import Image
    cover=tmp_path/'cover.png';Image.new('RGB',(30,40),'green').save(cover)
    window.set_cover(str(cover))
    font=list(available_fonts(tmp_path))[0][1]
    window.font_combo.setCurrentIndex(window.font_combo.findData(font))
    window.preset_combo.setCurrentIndex(window.preset_combo.findData('voyage'))
    layout=window.layout_options()
    assert layout.screen_profile=='voyage' and layout.line_height==1.5 and layout.margin==14
    assert layout.cover_path==str(cover) and layout.font_path==font


def test_batch_per_book_covers_are_distinct_and_direct_send_unchanged(window,tmp_path,monkeypatch):
    from PIL import Image
    books=[];covers=[]
    for i in range(2):
        book=tmp_path/f'{i}.txt';book.write_text('第一章\n正文。',encoding='utf-8');books.append(str(book))
        cover=tmp_path/f'{i}.png';Image.new('RGB',(30,40),('red','blue')[i]).save(cover);covers.append(str(cover))
    window.add_files(books)
    monkeypatch.setattr(window,'choose_batch_cover_mode',lambda count:'individual')
    monkeypatch.setattr(window,'edit_cover_choices',lambda books:True)
    window.book_covers=dict(zip(books,covers))
    window.output_format.setCurrentIndex(window.output_format.findData('epub'))
    jobs=[];monkeypatch.setattr(window.runner,'start',lambda value:jobs.extend(value))
    window.start_conversion()
    assert [j['layout']['cover_path'] for j in jobs]==covers
    window.busy(False);jobs.clear()
    window.device_combo.addItem('Kindle',Device('Kindle','usb',str(tmp_path)))
    window.start_direct_send()
    assert len(jobs)==2 and all(j['operation']=='send' and 'layout' not in j for j in jobs)


def test_cover_wizard_requires_each_choice_and_cancel_is_transactional(app):
    from lume.ui_covers import CoverWizard
    prior={'first.txt':''}
    wizard=CoverWizard(['first.txt','second.epub','third.azw3'],prior)
    wizard.complete()
    assert wizard.result()!=QDialog.DialogCode.Accepted and wizard.list.currentRow()==1
    wizard.keep();wizard.move(1);wizard.keep();wizard.complete()
    assert wizard.result()==QDialog.DialogCode.Accepted and len(wizard.choices)==3
    assert prior=={'first.txt':''}
    cancelled=CoverWizard(['first.txt'],prior);cancelled.keep();cancelled.reject()
    assert prior=={'first.txt':''}


def test_help_preserves_chinese_tables_and_image_dimensions(app,tmp_path):
    from lume.help_view import DocumentBrowser,markdown_html
    path=tmp_path/'help.md'
    path.write_text('# 中文帮助\n\n这是正文与设置说明。\n\n| 格式 | 需要安装 |\n|---|---|\n| KFX | 不需要 |\n\n<img src="icon.png" width="88">',encoding='utf-8')
    browser=DocumentBrowser();browser.display(path)
    assert all(text in browser.toPlainText() for text in ('中文帮助','这是正文与设置说明','需要安装','不需要'))
    assert 'width="88"' in markdown_html(path.read_text(encoding='utf-8'))
    browser.close()


def test_clipping_search_and_filter_keep_book_grouping(window):
    from lume.clippings import Clipping
    panel=window.clippings
    panel.records=[Clipping('第一本','作者','highlight','春日山色'),Clipping('第一本','作者','note','我的想法'),Clipping('第二本','','highlight','另一段')]
    panel.refresh()
    assert panel.books.count()==2 and '春日山色' in panel.reader.toPlainText()
    panel.kind.setCurrentIndex(panel.kind.findData('note'))
    assert '我的想法' in panel.reader.toPlainText() and '春日山色' not in panel.reader.toPlainText()
    panel.search.setText('另一段')
    assert panel.books.count()==1 and '第二本' in panel.book_title.text()
def test_clippings_paginate_large_books(window):
    from lume.clippings import Clipping
    panel=window.clippings
    panel.records=[Clipping('同一本书','','highlight',f'摘抄标记 {i:04}',str(i)) for i in range(205)]
    panel.refresh()
    assert '共 205 条' in panel.page_label.text()
    assert '摘抄标记 0099' in panel.reader.toPlainText() and '摘抄标记 0100' not in panel.reader.toPlainText()
    panel.change_page(2)
    assert '摘抄标记 0204' in panel.reader.toPlainText() and not panel.next_page.isEnabled()
    assert '摘抄标记 0000' not in panel.reader.toPlainText()


def test_clippings_import_runs_in_worker_and_deduplicates(window,app):
    import time
    from lume.clippings import load_library
    data='书名 (作者)\n- Your Highlight | Location 42 | Added on 2026-11-14\n\n后台导入测试。\n==========\n'.encode('utf-8')
    def wait():
        limit=time.monotonic()+10
        while window.clippings.locked or window.tasks:
            app.processEvents();time.sleep(.005)
            assert time.monotonic()<limit
    window.clippings.import_data(lambda:data,'本地验证');wait()
    assert len(window.clippings.records)==1 and len(load_library())==1
    window.clippings.import_data(lambda:data,'本地验证');wait()
    assert len(window.clippings.records)==1 and '已存在 1 条' in window.clippings.status.text()
def test_navigation_collapses_and_clippings_controls_are_compact(window,app):
    window.resize(1340,900);window.show();window.switch(2);app.processEvents()
    window.sidebar.set_collapsed(True);app.processEvents()
    assert window.sidebar.width()==60 and all(b.text()=='' for b in window.nav)
    assert window.clippings.splitter.widget(0).width()<=240
    assert window.clippings.scope.lineEdit().alignment() & Qt.AlignmentFlag.AlignHCenter
    window.sidebar.toggle.click();app.processEvents()
    assert window.sidebar.width()==152 and window.nav[2].text()=='摘抄'
    assert not any(b.text().startswith(('01','02','03','04')) for b in window.nav)
    assert window.config['sidebar_collapsed'] is False


def test_note_target_picker_imports_selected_vault(window,app,tmp_path,monkeypatch):
    import time
    import lume.ui_note_transfer as ui
    from lume.note_transfer import NoteTarget
    from lume.clippings import Clipping
    vault=tmp_path/'vault';(vault/'.obsidian').mkdir(parents=True)
    monkeypatch.setattr(ui,'discover_targets',lambda:[NoteTarget('obsidian','Obsidian','vault',detected=True,libraries=[str(vault)])])
    dialog=ui.NoteTransferDialog(window,[Clipping('书名','','highlight','测试导入正文。','12')])
    limit=time.monotonic()+10
    while not dialog.start_button.isEnabled():
        app.processEvents();time.sleep(.005);assert time.monotonic()<limit
    dialog.open_target.setChecked(False)
    assert dialog.destination.currentText()==str(vault)
    dialog.start()
    while dialog.running or window.tasks:
        app.processEvents();time.sleep(.005);assert time.monotonic()<limit
    assert '已导入' in dialog.receipt and len(list(vault.rglob('*.md')))==1
    assert dialog.result()==QDialog.DialogCode.Accepted
@pytest.mark.parametrize('count,choice,expected',[(2,'shared',2),(2,None,0),(1,'unused',1)])
def test_cover_question_only_occurs_on_batch_conversion(window,tmp_path,monkeypatch,count,choice,expected):
    paths=[]
    for i in range(count):
        p=tmp_path/f'book{i}.txt';p.write_text('第一章\n正文。',encoding='utf-8');paths.append(str(p))
    calls=[]
    monkeypatch.setattr(window,'choose_batch_cover_mode',lambda n:calls.append(n) or choice)
    window.add_files(paths)
    assert calls==[] and not hasattr(window,'individual_covers')
    window.output_format.setCurrentIndex(window.output_format.findData('epub'))
    jobs=[];monkeypatch.setattr(window.runner,'start',lambda value:jobs.extend(value))
    window.start_conversion()
    assert calls==([2] if count==2 else [])
    assert len(jobs)==expected and len(window.sources)==count
    assert all(Path(p).is_file() for p in paths)

def test_integrated_compiler_has_no_install_prompt_and_recommends_voyage(window,tmp_path,monkeypatch):
    import lume.paths as paths
    bundle=tmp_path/'bundle';compiler=bundle/'tools'/'kindlegen.exe'
    compiler.parent.mkdir(parents=True);compiler.write_bytes(b'MZ-test-only')
    monkeypatch.setattr(paths,'APP_ROOT',bundle)
    window.kindlegen.clear();window.compiler_changed()
    assert '已内置' in window.compiler_status.text()
    assert window.compiler_status.toolTip()==str(compiler)
    window.device_combo.addItem('Voyage',Device('Voyage','usb',str(tmp_path),model='voyage'))
    window.device_changed()
    assert window.output_format.currentData()=='azw3'
    assert '就绪' in window.hint.text() and '需要 KindleGen' not in window.hint.text()


def test_expired_compiler_setting_reports_automatic_recovery(window,tmp_path,monkeypatch):
    import lume.paths as paths
    compiler=tmp_path/'bundle'/'tools'/'kindlegen.exe'
    compiler.parent.mkdir(parents=True);compiler.write_bytes(b'MZ-test-only')
    monkeypatch.setattr(paths,'APP_ROOT',compiler.parent.parent)
    window.kindlegen.setText(str(tmp_path/'old install'/'kindlegen.exe'))
    window.compiler_changed()
    assert window._compiler_path==str(compiler)
    assert '已自动使用内置组件' in window.compiler_status.text()


def test_pdf_import_mode_is_saved_and_used_in_conversion(window):
    from lume.storage import load_json
    window.pdf_mode.setCurrentIndex(window.pdf_mode.findData('pages'))
    assert window.save_settings(notify=False)
    assert load_json('settings.json',{})['layout']['pdf_mode']=='pages'
    assert window.layout_for_source('test.pdf')['pdf_mode']=='pages'
    window.preset_combo.setCurrentIndex(window.preset_combo.findData('voyage'))
    assert window.layout_options().pdf_mode=='pages'


def test_resending_completed_book_replaces_old_error(window,tmp_path,monkeypatch):
    from lume.storage import load_json
    source=tmp_path/'book.txt';source.write_text('正文',encoding='utf-8')
    result={'source':'original.epub','output':str(source),'title':'书名','chapters':3,
            'seconds':1.2,'size':source.stat().st_size,'warnings':['缺字提示'],
            'send_error':'old commit error'}
    window.remember_result(result)
    window.history_table.item(0,0).setCheckState(Qt.CheckState.Checked)
    assert window.history_table.item(0,1).text()=='发送失败'
    window.device_combo.addItem('Kindle',Device('Kindle','usb',str(tmp_path)))
    import lume.devices as devices
    monkeypatch.setattr(devices,'send_file',lambda *a,**kw:{'path':'documents/book.txt','warnings':['cover warning']})
    monkeypatch.setattr(window,'task',lambda fn,done,*a:done(fn(lambda text:None)))
    window.send_history()
    stored=load_json('history.json',[])[0]
    assert stored['device_path']=='documents/book.txt' and 'send_error' not in stored
    assert stored['chapters']==3 and stored['warnings']==['缺字提示']
    assert stored['transfer_warnings']==['cover warning']
    assert window.history_table.item(0,1).text()=='转换并发送'
    window.history_table.selectRow(0);window.show_notes()
    assert 'old commit error' not in window.notes.toPlainText()
    assert 'cover warning' in window.notes.toPlainText()

@pytest.mark.parametrize('choice',['备份后删除','直接删除','取消'])
def test_device_delete_dialog_applies_choice_to_entire_selection(window,tmp_path,monkeypatch,choice):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication,QMessageBox
    import lume.device_library as library
    import lume.ui_library as ui
    monkeypatch.setattr(ui,'ROOT',tmp_path)
    documents=tmp_path/'documents';documents.mkdir()
    for name in ('one.txt','two.txt','My Clippings.txt'):
        (documents/name).write_text(name,encoding='utf-8')
    device=Device('USB 测试书架','usb',str(documents))
    books=library.list_books(device)['books']
    monkeypatch.setattr(window,'current_device',lambda:device)
    monkeypatch.setattr(window.library,'selected',lambda:books)
    def run_operation(fn,message,reload):
        assert reload
        fn(lambda text:None)
    monkeypatch.setattr(window,'device_operation',run_operation)
    if choice!='备份后删除':
        monkeypatch.setattr(library,'export_books',lambda *args:pytest.fail('unexpected backup'))
    def choose():
        dialog=QApplication.activeModalWidget()
        next(b for b in dialog.buttons() if b.text()==choice).click()
    QTimer.singleShot(0,choose)
    window.remove_selection()
    assert all((documents/b.name).exists()==(choice=='取消') for b in books)
    assert (documents/'My Clippings.txt').is_file()
    backups=tmp_path/'data'/'device-backups'
    assert backups.exists()==(choice=='备份后删除')
    if backups.exists():
        assert len(list(backups.rglob('backup.json')))==1
        assert {p.read_text() for p in backups.rglob('*.txt')}=={'one.txt','two.txt'}


def test_update_check_retry_current_and_new_release(window, monkeypatch):
    from lume import __version__, updates
    from lume.ui_updates import ReleaseDialog
    from PyQt6.QtWidgets import QPushButton
    from PyQt6.QtGui import QDesktopServices
    calls = []
    def task(fn, done, failed):
        assert not window.updates_button.isEnabled()
        try:
            done(fn(None))
        except ValueError as exc:
            failed(str(exc))
    monkeypatch.setattr(window, 'task', task)
    def offline():
        raise ValueError('无法连接 GitHub，请检查网络后重试。')
    monkeypatch.setattr(updates, 'fetch_latest_release', offline)
    window.updates_button.click()
    assert '检查网络' in window.update_status.text() and window.updates_button.isEnabled()
    monkeypatch.setattr(updates, 'fetch_latest_release', lambda: updates.Release('v'+__version__, ''))
    window.updates_button.click()
    assert '暂无更新' in window.update_status.text()
    url = updates.RELEASES + '/download/v9.0.0/LumeReader-9.0.0-Setup-x64.exe'
    release = updates.Release('v9.0.0', '## 新版说明\n\n可以选择是否备份', url)
    monkeypatch.setattr(updates, 'fetch_latest_release', lambda: release)
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: calls.append(url.toString()))
    window.updates_button.click()
    dialog = window.findChild(ReleaseDialog)
    assert '可以选择是否备份' in dialog.notes.toPlainText()
    next(b for b in dialog.findChildren(QPushButton) if b.text() == '下载安装包').click()
    assert calls == [url]
    dialog.close()


def test_duplicate_decisions_and_conversion_targets(window,tmp_path,monkeypatch):
    from lume.device_library import DeviceBook
    from dataclasses import asdict
    src=tmp_path/'书.txt'
    src.write_text('第一章\n正文',encoding='utf-8')
    window.add_files([str(src)])
    window.device_combo.addItem('Kindle',Device('Kindle','usb',str(tmp_path)))
    old=DeviceBook('book','书.kfx','书.kfx',100,'v1')
    window.library.set_books({'books':[old]})
    targets={0:'书.kfx',1:'书.kfx',2:'另一部.kfx'}
    for choice,expected in [('both',{0:None,1:None,2:None}),('skip',{2:None}),(None,{}),
                            ('replace',{0:asdict(old),1:None,2:None})]:
        monkeypatch.setattr(window,'choose_duplicates',lambda *a:choice)
        assert window.send_plan(targets)==expected
    jobs=[]
    monkeypatch.setattr(window.runner,'start',lambda value:jobs.extend(value))
    window.output_format.setCurrentIndex(window.output_format.findData('kfx'))
    window.start_conversion(True)
    assert jobs[0]['replace_book']==asdict(old)


def test_txt_preview_and_modes(window,tmp_path,monkeypatch):
    from PyQt6.QtWidgets import QPlainTextEdit
    src=tmp_path/'书.txt'
    src.write_text('第一章\n一段\n原文\n\n另一段。',encoding='utf-8')
    window.add_files([str(src)])
    window.txt_mode.setCurrentIndex(window.txt_mode.findData('blank'))
    monkeypatch.setattr(window,'task',lambda fn,done,fail:done(fn(None)))
    texts=[]
    monkeypatch.setattr(QDialog,'exec',lambda dialog:texts.extend(
        e.toPlainText() for e in dialog.findChildren(QPlainTextEdit)))
    window.preview_txt()
    assert any('一段\n原文' in t for t in texts)
    assert any('一段原文' in t for t in texts)


def test_responsive_workspace_keeps_style_selection(window,app,tmp_path):
    from lume.ui_theme import apply_theme
    apply_theme(app)
    src=tmp_path/'示例.txt'
    src.write_text('第一章\n正文。',encoding='utf-8')
    window.add_files([str(src)])
    window.sidebar.set_collapsed(False)
    window.show()
    window.open_preview.click()
    window.spins['line_height'].setValue(1.75)
    for width,height in [(1340,900),(800,540),(1200,800),(1920,1080),(880,640),(1280,720)]:
        window.resize(width,height)
        app.processEvents()
        assert window.width()==width and window.height()==height
        assert window.workspace_tabs.isTabVisible(2)==(width<1077)
        assert window.queue.viewport().height()>=window.queue.verticalHeader().defaultSectionSize()
        for control in (window.convert_button,window.send_convert_button,window.direct_send_button):
            assert control.isVisible()
            assert window.rect().contains(control.mapTo(window,control.rect().bottomRight()))
        if width<1077:
            window.workspace_tabs.setCurrentIndex(2)
            app.processEvents()
        assert window.preview.isVisible()
        bounds=window.preview.parentWidget().rect()
        assert bounds.contains(window.preview.geometry())
        assert window.preview.geometry().bottom()<window.preview.parentWidget().layout().itemAt(1).widget().y()
        assert window.layout_options().line_height==1.75
    window.resize(1024,630)
    window.sidebar.set_collapsed(True)
    app.processEvents()
    assert not window.workspace_tabs.isTabVisible(2)
    assert window.preview.isVisible()


def test_clippings_toolbar_reflows(window,app):
    window.show()
    window.switch(2)
    window.sidebar.set_collapsed(False)
    p=window.clippings
    for width in (800,1340,960,1920):
        window.resize(width,600)
        app.processEvents()
        for b in (p.local_import,p.device_import,p.transfer,p.save_file):
            assert b.width()>=b.minimumSizeHint().width()
        assert (p.scope.y()>p.local_import.y())==(width<1100)
        assert not p.scope.geometry().intersects(p.transfer.geometry())


def test_txt_comparison_switch_cancel_apply_and_cache(window,app,tmp_path,monkeypatch):
    from lume.ui_txt import TextComparison
    src=tmp_path/'sample.txt'
    src.write_text('第一章\n　　雨刚停，她沿着河边的小路一直走到了\n渡口。\n\n　　新的一段。',encoding='utf8')
    window.add_files([str(src)])
    window.txt_mode.group.button(window.txt_mode.findData('deep')).click()
    assert window.layout_options().txt_mode=='deep'
    calls=[]
    def task(fn,done,fail):
        calls.append(fn)
        done(fn(None))
    monkeypatch.setattr(window,'task',task)
    dialog=TextComparison(window,str(src))
    dialog.refresh()
    for mode in ('smart','original','blank','deep','original'):
        dialog.mode.setCurrentIndex(dialog.mode.findData(mode))
        assert dialog.apply.isEnabled()
        assert ('到了渡口。' in dialog.editors[1].toPlainText())==(mode!='original')
        assert '到了\n渡口。' in dialog.editors[0].toPlainText()
        assert f"合并 {int(mode!='original')} 处" in dialog.summary.toPlainText()
    assert len(calls)==4
    dialog.reject()
    assert window.layout_options().txt_mode=='deep'
    second=TextComparison(window,str(src))
    second.refresh()
    second.mode.setCurrentIndex(second.mode.findData('blank'))
    second.accept()
    assert window.layout_options().join_lines
    assert window.txt_mode.currentData()=='blank'
    window.remove_selected()
    assert not window.txt_mode.isVisible()


@pytest.mark.parametrize('size',[(800,400),(800,1200),(600,600)])
def test_cover_resizes_without_cropping(window,app,tmp_path,size):
    from PIL import Image
    from lume.ui_theme import apply_theme
    apply_theme(app)
    image=tmp_path/'封面.png'
    Image.new('RGB',size,'blue').save(image)
    window.sidebar.set_collapsed(True)
    window.show()
    window.set_cover(str(image))
    cover=window.cover_preview
    heights=[]
    for width,height in [(1024,630),(1280,800),(1920,1010),(2560,1392),(1024,630)]:
        window.resize(width,height)
        for _ in range(4):app.processEvents()
        pix=cover.pixmap()
        assert pix.devicePixelRatio()==cover.devicePixelRatioF()
        assert abs(pix.width()*size[1]-pix.height()*size[0])<=max(size)
        logical=pix.deviceIndependentSize()
        assert logical.width()<=cover.contentsRect().width()
        assert logical.height()<=cover.contentsRect().height()
        assert not cover.geometry().intersects(window.cover_choose.geometry())
        assert not cover.geometry().intersects(window.cover_clear.geometry())
        assert not window.style_scroll.horizontalScrollBar().maximum()
        assert not window.style_scroll.verticalScrollBar().maximum(), (width,height,window.style_scroll.viewport().size())
        assert window.layout_options().cover_path==str(image)
        heights.append(logical.height())
    assert heights[0]<heights[1]<heights[2]<=heights[3],heights
    # Landscape covers may already fill the entire sidebar at 1920 pixels.
    if size[1]>=size[0]:
        assert heights[3]>heights[2]
    assert heights[-1]==heights[0]
    window.cover_clear.click()
    assert cover.source is None and not window.layout_options().cover_path


def test_style_panel_fits_maximized_work_areas(window,app,tmp_path):
    from lume.ui_theme import apply_theme
    apply_theme(app)
    src=tmp_path/'排版.txt'
    src.write_text('卷一 春天\n第一章 雨后\n'+'屋檐上还有几滴雨水。\n'*40,encoding='utf-8')
    window.show()
    window.add_files([str(src)])
    assert window.preview.title=='第一章 雨后'
    assert window.preview.paragraphs[0]=='屋檐上还有几滴雨水。'
    window.txt_mode.group.button(window.txt_mode.findData('deep')).click()
    window.spins['paragraph_gap'].setValue(.5)
    for collapsed in (True,False):
        window.sidebar.set_collapsed(collapsed)
        for width,height in [(2560,1392),(1280,655),(1536,793),(1920,1010),(1340,900),
                             (1366,700),(1180,800),(1080,685),(2560,1392)]:
            window.resize(width,height)
            for _ in range(3):app.processEvents()
            pane=window.style_scroll
            assert window.inspector.isVisible()
            assert not pane.horizontalScrollBar().maximum(), (width,height)
            assert not pane.verticalScrollBar().maximum(), (width,height)
            assert not window.cover_preview.geometry().intersects(window.cover_choose.geometry())
            assert not window.txt_mode.isVisible()
            for control in (window.cover_choose,window.cover_preview,window.font_combo,window.indent_mode,window.alignment,
                            window.subset,window.font_file,*window.spins.values()):
                assert control.isVisible()
                assert pane.viewport().rect().contains(control.mapTo(pane.viewport(),control.rect().bottomRight()))
            assert window.reset_style.isVisible()
            assert window.layout_options().paragraph_gap==.5
            assert window.layout_options().txt_mode=='deep'
    assert not window.preview_dialog.isVisible()
    window.open_preview.click()
    app.processEvents()
    assert window.preview_dialog.isVisible()
    before=window.preview.grab().toImage()
    window.spins['line_height'].setValue(2.0)
    app.processEvents()
    assert window.preview.grab().toImage()!=before
    window.reset_style.click()
    assert window.txt_mode.currentData()=='deep'
    window.clear_queue()
    assert window.preview.title!='第一章 雨后'
    assert not window.txt_mode.isVisible()


def test_txt_modes_in_settings_only_and_saved(window,app,tmp_path):
    from lume.ui_txt import MODES,MODE_GUIDE
    from lume.storage import settings
    from PyQt6.QtWidgets import QScrollArea
    from PyQt6.QtCore import QUrl
    window.show()
    assert not window.txt_mode.isVisible()
    assert window.layout_options().txt_mode=='smart'
    window.sidebar.set_collapsed(False)
    window.switch(3)
    for width,height in ((800,540),(1280,720),(2560,1392)):
        window.resize(width,height)
        app.processEvents()
        assert window.txt_mode.isVisible() and window.compare_button.isVisible()
        assert window.txt_help.isVisible() and window.txt_help.openExternalLinks()
        assert MODE_GUIDE in window.txt_help.text()
        url=QUrl(MODE_GUIDE)
        assert url.host()=='github.com' and url.fragment()=='txt-智能排版'
        assert window.save_options.isVisible()
        options=window.stack.widget(3).findChild(QScrollArea)
        assert not options.horizontalScrollBar().maximum()
        assert options.width()<=1121
        choices=window.txt_mode.group.buttons()
        assert len(choices)==4
        for choice in choices:
            assert choice.isVisible() and choice.width()>=choice.minimumSizeHint().width()
    for i,mode in enumerate(MODES):
        window.txt_mode.group.button(i).click()
        assert window.layout_options().txt_mode==mode
        assert window.layout_options().join_lines==(mode=='blank')
        assert sum(b.isChecked() for b in choices)==1
    window.save_options.click()
    assert settings()['layout']['txt_mode']=='blank'
    window.switch(0)
    assert not window.txt_mode.isVisible()
