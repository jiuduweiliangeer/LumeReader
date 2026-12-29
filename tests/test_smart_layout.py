import io
import json
import os
import sys
from pathlib import Path
from dataclasses import asdict
from zipfile import ZipFile

import pytest
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap
from lume.clippings import parse_clippings
from lume.device_library import list_books, remove_books, DeviceBook
from lume.devices import Device, send_file
from lume.engine import convert
from lume.local_history import trash_outputs
from lume.model import Layout, Context, ConversionError
from lume.readers import read_book, read_txt
from lume.text_layout import paragraphs
from lume.util import body_root


@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    from lume import engine,storage,paths
    monkeypatch.setattr(engine,'ROOT',tmp_path/'engine')
    monkeypatch.setattr(paths,'USER_ROOT',tmp_path/'user')
    monkeypatch.setattr(storage,'DATA',tmp_path/'data')


def test_mixed_chapters_and_anomalies(tmp_path):
    source=tmp_path/'novel.txt'
    body='风吹过，夜色渐深。'*35
    lines=['卷一 归来','第一章 夜色','第一节物理课结束后，他走在路上。','第三节课课间。',body,
           '第三章 归途','第一节物理课结束后，他走在路上。','第三节课课间。',body,'第三章 同号','下雨了。','第二卷 远行','第一章 出发','正文。']
    source.write_text('\n'.join(lines),encoding='utf-8')
    book=read_txt(source,Layout(),Context())
    assert [t.level for t in book.toc]==[1,2,2,2,1,2]
    assert lines[2] in book.chapters[1].body and lines[3] in book.chapters[1].body
    assert sum(ch.body.count(body) for ch in book.chapters)==2
    for reason in ('疑似缺章','编号重复','正文重复'):
        assert reason in '\n'.join(book.warnings)
    assert source.read_text(encoding='utf-8')=='\n'.join(lines)


def test_numbered_titles_and_manual_pattern(tmp_path):
    src=tmp_path/'novel.txt'
    src.write_text('1.山\n看见山。\n2、海\n看见海。\n【3】月\n看见月。',encoding='utf-8')
    assert [t.title for t in read_txt(src,Layout(),Context()).toc]==['1.山','2、海','【3】月']
    assert len(read_txt(src,Layout(txt_mode='original'),Context()).toc)==1
    assert len(read_txt(src,Layout(chapter_pattern='^2、'),Context()).toc)==2


def test_repair_modes_and_preservation():
    lines=['　　她在海边看见一只','白色的小鸟。','','　　海风吹来。']
    assert paragraphs(lines,'smart')==['她在海边看见一只白色的小鸟。','海风吹来。']
    assert paragraphs(lines,'original')==[s.strip() for s in lines if s]
    assert paragraphs(['甲。','乙。','','丙。'],'blank')==['甲。乙。','丙。']
    line='一行没有段落线索的文字很长却在这里突然'
    assert paragraphs([line,'换行。'],'deep')==[line+'换行。']
    assert paragraphs([line,'换行。'],'smart')==[line,'换行。']
    assert paragraphs(['我在这里','你在哪里','再见'],'smart')==['我在这里','你在哪里','再见']


@pytest.mark.parametrize('fmt',['txt','fb2','pdf','html','epub','kfx','azw3','mobi'])
def test_nested_paragraphs_and_inline_art(tmp_path,fmt):
    from lume.kindle_formats import find_kindlegen
    if fmt in ('azw3','mobi') and not find_kindlegen():pytest.skip('KindleGen unavailable')
    Image.new('RGB',(42,28),'red').save(tmp_path/'ill.jpg')
    src=tmp_path/'book.html'
    src.write_text('<html><body><style>.invisible{color:red}</style><h1>开头</h1>'
                   '<div>独立文字<p>段落文字</p>末尾文字</div><ol><li><p>脚注内容</p></li></ol>'
                   '<p>前文<img src="ill.jpg"/>后文</p>'
                   '<svg width="42" height="28"><image width="42" height="28" xlink:href="ill.jpg"/></svg>'
                   '</body></html>',encoding='utf-8')
    result=convert(src,tmp_path/'out',fmt)
    assert not any('完整性检查' in w for w in result.warnings), result.warnings
    path=Path(result.output)
    if fmt=='pdf':
        import pymupdf
        with pymupdf.open(path) as doc:
            text=''.join(page.get_text() for page in doc)
    elif fmt=='txt':
        text=path.read_text(encoding='utf-8')
    else:
        book=read_book(path,Layout(),Context(),tmp_path)
        text=''.join(''.join(body_root(ch.body).itertext()) for ch in book.chapters)
    text=''.join(text.split())
    for part in ('独立文字','段落文字','末尾文字','脚注内容','前文','后文'):
        assert text.count(part)==1
    assert 'color:red' not in text


def test_epub_svg_image_and_publisher_font_roundtrip(tmp_path):
    from lume.fonts import FONT_ROOT
    from kfxlib.yj_book import YJ_Book
    from lume.model import Book,Resource
    from lume.writers import write_epub
    data=io.BytesIO()
    Image.new('RGB',(143,212),'orange').save(data,format='JPEG')
    book=Book('验证')
    book.resources['images/picture.jpg']=Resource('images/picture.jpg',data.getvalue(),'image/jpeg')
    book.add_chapter('正文','<p style="font-family:Old !important">正文之前</p>'
                     '<svg xmlns:xlink="http://www.w3.org/1999/xlink" width="143" height="212">'
                     '<image xlink:href="../images/picture.jpg" width="143" height="212"/></svg>'
                     '<p>正文之后</p>')
    src=tmp_path/'source.epub'
    write_epub(book,src,Layout(),Context())
    layout=Layout(font_path=str(FONT_ROOT/'LXGWWenKai-Regular.ttf'))
    result=convert(src,tmp_path,'kfx',layout)
    assert not any('完整性检查' in w for w in result.warnings)
    k=YJ_Book(result.output)
    k.get_metadata()
    meta=str(next(f.value for f in k.fragments if str(f.ftype)=='$490'))
    assert "override_kindle_font', $307: False" in meta
    assert any(str(f.ftype)=='$262' for f in k.fragments)
    restored=read_book(Path(result.output),Layout(),Context(),tmp_path)
    assert any(Image.open(io.BytesIO(r.data)).size==(143,212)
               for r in restored.resources.values() if r.media_type=='image/jpeg')
    epub=convert(src,tmp_path/'out','epub',layout)
    with ZipFile(epub.output) as z:
        assert b'LumeEmbedded' in z.read('OEBPS/styles/reader.css')
        for n in z.namelist():
            if n.endswith('.xhtml'):
                assert b'font-family:' not in z.read(n)


def test_integrity_warning_can_be_disabled(tmp_path,monkeypatch):
    import lume.engine as engine
    src=tmp_path/'test.html'
    src.write_text('<p>不能丢失的内容</p><img src="absent.jpg">',encoding='utf8')
    monkeypatch.setattr(engine,'write_html',lambda b,p,l,c:p.write_text('<body><section>空</section></body>',encoding='utf-8'))
    result=convert(src,tmp_path,'html')
    assert any('字符未匹配' in w for w in result.warnings)
    assert any('插图' in w for w in result.warnings)
    assert not convert(src,tmp_path,'html',Layout(verify_output=False)).warnings


def test_location_is_not_page():
    items,_=parse_clippings('一本书\n- 您在第 123 位置的标注\n\n划线\n==========\n一本书\n- 第 10 页的笔记 | 第 51-53 个位置\n\n笔记')
    assert [(i.page,i.location) for i in items]==[('','123'),('10','51-53')]


def test_changed_local_output_is_protected(tmp_path):
    src=tmp_path/'book.txt'
    src.write_text('完整正文',encoding='utf8')
    r=convert(src,tmp_path,'txt')
    output=Path(r.output)
    output.write_bytes(b'X'*r.size)
    receipt=trash_outputs([asdict(r)],tmp_path/'trash')
    assert receipt['errors'] and output.exists()


def test_usb_replace_rechecks_same_size_and_keeps_source(tmp_path):
    folder=tmp_path/'documents'
    folder.mkdir()
    device=Device('test','usb',str(folder))
    source=tmp_path/'book (1).txt'
    source.write_bytes(b'NEW')
    dest=folder/'book.txt'
    dest.write_bytes(b'OLD')
    original=list_books(device)['books'][0]
    dest.write_bytes(b'ABC')
    os.utime(dest,(1000000000,1000000000))
    with pytest.raises(ConversionError):
        remove_books(device,[original],None)
    with pytest.raises(ConversionError):
        send_file(source,device,replace_book=original)
    assert dest.read_bytes()==b'ABC'
    snapshot=list_books(device)['books'][0]
    send_file(source,device,replace_book=asdict(snapshot))
    assert dest.read_bytes()==source.read_bytes()==b'NEW'
    assert Path(send_file(source,device,preferred_name='book.txt')).name=='book (1).txt'
    assert len(list_books(device)['books'])==2


def test_mtp_refuses_changed_identity_and_requires_backup(tmp_path,monkeypatch):
    import lume.device_library as library
    import lume.wpd as wpd
    device=Device('Kindle','mtp',json.dumps({'id':'test','storage':'storage'}))
    source=tmp_path/'book.txt'
    source.write_bytes(b'new')
    snapshot=DeviceBook('1','book.txt','book.txt',3,'old')
    class Session:
        def children(self,*args):
            return [dict(id='1',size=3,name='book.txt',revision='new')]
    with pytest.raises(ConversionError):
        library._mtp_validate(Session(),None,{'id':'docs'},snapshot)
    def failed(*args):
        raise ConversionError('备份失败')
    monkeypatch.setattr(library,'export_books',failed)
    monkeypatch.setattr(wpd,'upload',lambda *args:pytest.fail('must not write'))
    with pytest.raises(ConversionError,match='备份失败'):
        send_file(source,device,replace_book=snapshot)


def test_mixed_numbering(tmp_path):
    source=tmp_path/'mixed.txt'
    source.write_text('第一章 开始\n正文。\n2.继续\n正文。\n第三章 结尾\n正文。', encoding='utf-8')
    assert [t.title for t in read_txt(source,Layout(),Context()).toc]==['第一章 开始','2.继续','第三章 结尾']


def test_mtp_replace_uses_update_and_readback(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from lume import device_library,wpd
    data=b'original'
    source=tmp_path/'book.txt'
    source.write_bytes(b'updated text')
    device=Device('Kindle','mtp',json.dumps({'id':'test','storage':'storage'}))
    target=DeviceBook('1','book.txt','book.txt',len(data),'id1')
    updates=[]
    class Session:
        com=SimpleNamespace(COMError=OSError)
        port=SimpleNamespace(IPortableDeviceContent2=object)
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def open(self,device_id):return self
        def documents(self,*args):return {'id':'storage'},{'id':'docs'}
        def children(self,*args):return [dict(id='1',name='book.txt',size=len(data),revision='id1')]
        def Properties(self):raise OSError()
        def key(self,n,*args):return n
        def values(self):return self
        def SetStringValue(self,*args):pass
        def SetUnsignedLargeIntegerValue(self,*args):pass
        def QueryInterface(self,*args):return self
        def UpdateObjectWithPropertiesAndData(self,object_id,*args):
            updates.append(object_id)
            self.buffer=io.BytesIO()
            return self,None
        def RemoteWrite(self,block,size):return self.buffer.write(bytes(block[:size]))
        def Commit(self,flags):
            nonlocal data
            data=self.buffer.getvalue()
        def Transfer(self):return self
        def GetStream(self,*args):
            self.reader=io.BytesIO(data)
            return None,self
        def RemoteRead(self,size):
            block=self.reader.read(size)
            return block,len(block)
    monkeypatch.setattr(wpd,'Session',Session)
    receipt=send_file(source,device,detailed=True,replace_book=target)
    assert receipt['verified'] and updates==['1'] and data==source.read_bytes()
    assert next((tmp_path/'user'/'data'/'device-backups').rglob('book.txt')).read_bytes()==b'original'


def test_declaration_cache_does_not_leak_between_chapters():
    from lume.typography import declarations
    first=declarations("color:red")
    first['color']=('green',False)
    assert declarations("color:red")=={'color':('red',False)}


def test_inline_numbered_list_is_not_a_new_chapter(tmp_path):
    source=tmp_path/'list.txt'
    lines=[]
    for number in range(1,21):
        lines.extend([f'{number}.章节标题']+['故事继续。']*20)
        if number==15:
            lines.extend(['1.第一件事','','2.第二件事','','3.第三件事','','4.第四件事'])
    source.write_text('\n'.join(lines),encoding='utf-8')
    book=read_txt(source,Layout(),Context())
    assert len(book.toc)==20
    assert '第四件事' in book.chapters[14].body
