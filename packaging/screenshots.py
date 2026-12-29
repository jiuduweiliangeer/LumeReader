
"""Build public screenshots from self-authored text and a simulated library."""
import os,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
(root/'build-support').mkdir(exist_ok=True)
data=Path(tempfile.mkdtemp(prefix='screenshot-',dir=root/'build-support'))
os.environ['LUME_DATA_DIR']=str(data)
os.environ['QT_QPA_PLATFORM']='offscreen'
sys.path.insert(0,str(root))
import bootstrap
from dataclasses import asdict
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from lume.ui import MainWindow
from lume.ui_theme import apply_theme
from lume.ui_parts import load_system_fonts
from lume.engine import convert
from lume.model import Layout
from lume.devices import Device
from lume.device_library import DeviceBook
# Disable all hardware operations for documentation screenshots.
MainWindow.refresh_devices=lambda self,*args,**kwargs:None
MainWindow.refresh_library=lambda self,*args,**kwargs:None

sample=root/'examples'/'阅读示例.txt'
outputs=[]
for fmt in ('epub','pdf','kfx'):
    outputs.append(convert(sample,data/'books',fmt,Layout(cover_path=str(root/'lume'/'assets'/'lume.png'))))
app=QApplication([])
load_system_fonts();apply_theme(app)
window=MainWindow([str(sample),outputs[0].output,outputs[1].output])
window.device_timer.stop()
window.sidebar.set_collapsed(False)
window.resize(1390,930)
window.show()
window.device_combo.blockSignals(True)
window.device_combo.addItem('Kindle Paperwhite · 演示设备',Device('Kindle Paperwhite · 演示设备','usb',str(data/'documents')))
window.device_combo.setCurrentIndex(window.device_combo.count()-1)
window.device_combo.blockSignals(False)
window.device_status.setText('● Kindle 已连接')
window.library.set_books({'books':[
    DeviceBook('demo-1','清晨的书桌.kfx','清晨的书桌.kfx',892136),
    DeviceBook('demo-2','河岸散步.azw3','散文/河岸散步.azw3',1348021),
    DeviceBook('demo-3','阅读笔记.pdf','资料/阅读笔记.pdf',2469130),
    DeviceBook('demo-4','夜航故事.mobi','小说/夜航故事.mobi',732801)],'free':24*1024**3})
window.library.message.setText('演示书架 · 删除时可选择备份，保留批注和阅读记录。')
window.queue.check_all(True)
window.queue.selectRow(0);window.select_preview()
window.set_cover(str(root/'lume'/'assets'/'lume.png'))
window.output_path.setText('C:\\Users\\Reader\\Documents\\Lume Books')
window.history=[asdict(r) for r in outputs]
window.refresh_history()
window.update_actions()
dest=root/'docs'/'images';dest.mkdir(parents=True,exist_ok=True)
def capture(name):
    for _ in range(4):app.processEvents()
    assert window.grab().save(str(dest/name))
capture('cover.png')
window.set_cover('')
capture('workspace.png')
window.workspace_tabs.setCurrentIndex(1)
window.library.table.item(0,0).setCheckState(Qt.CheckState.Checked)
window.library.table.item(1,0).setCheckState(Qt.CheckState.Checked)
capture('kindle-library.png')
window.switch(1)
window.history_table.item(0,0).setCheckState(Qt.CheckState.Checked)
# Avoid leaking any real machine paths even in a self-authored demo.
window.notes.setPlainText('C:\\Users\\Reader\\Documents\\Lume Books\\阅读示例.epub\n\n已完成 · 目录、封面与正文已生成。')
capture('completed.png')
window.switch(3)
window.font_dir.setText(r'C:\Users\Reader\Documents\Fonts')
window.resize(1180,850)
capture('settings.png')
from lume.ui_txt import TextComparison,compare_text
preview_file=data/'阅读示例.txt'
preview_file.write_text('''第一章 清晨的书桌
　　清晨，窗外的树影落在
书桌上。一杯温水，一本书，还有
等待整理的几段文字。

　　她翻开昨天读到的那一页，发现
页角夹着一张旧车票。

第二章 沿着河岸
　　雨刚停，她沿着河边的小路一直走到了
渡口。

　　河水缓缓流过旧桥，行人带着各自的
故事经过。''',encoding='utf-8')
dialog=TextComparison(window,str(preview_file))
dialog.resize(960,570)
dialog.display(compare_text(dialog.path,dialog.options,dialog.context))
dialog.show()
app.processEvents()
assert dialog.grab().save(str(dest/'txt-comparison.png'))
dialog.reject()
print('Public screenshots generated:',len(list(dest.glob('*.png'))))
app.quit()
