import io,json,sys
from dataclasses import asdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap
import pytest
from PIL import Image,ImageDraw
from lume.model import Layout,Context,Book,ConversionError
from lume.devices import Device,send_file

@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    import lume.storage as storage,lume.engine as engine,lume.covers as covers
    monkeypatch.setattr(storage,'DATA',tmp_path/'data')
    monkeypatch.setattr(engine,'ROOT',tmp_path/'engine')
    cache=tmp_path/'covers';cache.mkdir()
    monkeypatch.setattr(covers,'cache_dir',lambda:cache)

@pytest.mark.parametrize('transport',['usb','mtp'])
@pytest.mark.parametrize('failure',['prepare','sync','history'])
def test_auxiliary_failure_does_not_lose_verified_transfer(tmp_path,monkeypatch,transport,failure):
    import lume.covers as covers,lume.cover_sync as sync,lume.wpd as wpd,lume.devices as devices
    source=tmp_path/'book.txt';source.write_text('保持正文，不重新转换。',encoding='utf-8')
    target=tmp_path/'documents';target.mkdir()
    def fail(*a,**kw):raise OSError('test auxiliary failure')
    monkeypatch.setattr(covers,'thumbnail_for',fail if failure=='prepare' else lambda p:('thumbnail_12345678_PDOC_portrait.jpg',b'cover'))
    monkeypatch.setattr(sync,'store_usb_cover',fail if failure=='sync' else lambda *a:{'verified':True})
    monkeypatch.setattr(wpd,'upload_thumbnail',fail if failure=='sync' else lambda *a:{'verified':True})
    monkeypatch.setattr(wpd,'upload',lambda *a:{'path':'documents/book.txt','verified':True})
    if failure=='history':monkeypatch.setattr(devices,'record_send',fail)
    device=Device('Test',transport,str(target) if transport=='usb' else json.dumps({'id':'test','storage':'s'}))
    receipt=send_file(source,device,detailed=True)
    assert receipt['path'] and receipt['verified'] and receipt['warnings']
    if transport=='usb':assert Path(receipt['path']).read_bytes()==source.read_bytes()


def test_real_send_error_is_not_converted_to_warning(tmp_path,monkeypatch):
    import lume.wpd as wpd
    source=tmp_path/'book.txt';source.write_text('body',encoding='utf-8')
    def fail(*a):raise ConversionError('commit failed')
    monkeypatch.setattr(wpd,'upload',fail)
    with pytest.raises(ConversionError,match='commit failed'):
        send_file(source,Device('Test','mtp',json.dumps({'id':'test','storage':'s'})),detailed=True)


def test_mtp_error_reports_stage_and_code(monkeypatch):
    import lume.wpd as wpd
    def fail(source,device,storage,progress):
        progress('提交文件到 Kindle')
        raise OSError(-2147467259,'unspecified')
    monkeypatch.setattr(wpd,'_upload',fail)
    with pytest.raises(ConversionError,match='提交文件到 Kindle.*0x80004005'):
        wpd.upload('book.kfx','test','storage')


def test_actual_error_precedes_font_notices():
    from lume.result_details import result_details
    text=result_details({'output':'book.kfx','send_error':'提交文件失败','warnings':['缺字说明','Kindle 阅读设置可以覆盖书内字体和行距；复杂版式建议预览确认。']})
    assert text.index('提交文件失败')<text.index('缺字说明')
    assert 'Kindle 阅读设置可以覆盖' not in text
    assert '不影响发送' in text and '重新发送' in text
    direct=result_details({'operation':'send','output':'original.txt','send_error':'commit failed'})
    assert '原文件已保留' in direct and '转换完成' not in direct


def test_missing_glyphs_get_real_embedded_fallback(tmp_path):
    from lume.fonts import FONT_ROOT
    from lume.typography import normalized_book,stylesheet
    from lume.util import body_root
    from lume.kindle_formats import write_kfx
    from lume.readers import read_book
    from fontTools.ttLib import TTFont
    book=Book('测试')
    text='前〚㓦〛后强调䩺尾㬋'
    book.add_chapter('正文','<p>前〚㓦〛后<em>强调䩺</em>尾㬋</p>')
    layout=Layout(font_path=str(FONT_ROOT/'LXGWWenKai-Regular.ttf'))
    normalized_book(book,layout,Context(),tmp_path/'fonts')
    assert ''.join(body_root(book.chapters[0].body).itertext())==text
    assert len(book.font_fallbacks)==1
    family,href=book.font_fallbacks[0]
    with TTFont(io.BytesIO(book.resources[href].data)) as font:
        assert {ord(c) for c in '〚㓦〛䩺'}<=set(font.getBestCmap())
    css=stylesheet(layout,book)
    assert family in css
    import cssselect2
    from lume.typography import matcher_for,computed_style
    wrapper=cssselect2.ElementWrapper.from_html_root(body_root('<p>正文</p>'))
    wrapper.etree_element.tag='body'
    assert computed_style(wrapper,matcher_for(css))['font-family']=='LumeEmbedded, serif'
    assert 'font-family:serif' in book.chapters[0].body
    assert any('㬋' in w for w in book.warnings)
    output=tmp_path/'fallback.kfx';write_kfx(book,output,layout,Context())
    restored=read_book(output,Layout(),Context(),str(tmp_path/'decode'))
    assert text in ''.join(''.join(body_root(ch.body).itertext()) for ch in restored.chapters)
    assert any(r.data==book.resources[href].data for r in restored.resources.values())
    assert not any('Kindle 阅读设置可以覆盖' in w for w in book.warnings)


def test_format_controls_are_not_reported_as_missing_glyphs(tmp_path):
    from lume.fonts import FONT_ROOT
    from lume.typography import normalized_book
    book=Book('测试');book.add_chapter('正文','<p>中文\u200b\u200d\ufe0f\ufeff</p>')
    normalized_book(book,Layout(font_path=str(FONT_ROOT/'LXGWWenKai-Regular.ttf')),Context(),tmp_path)
    assert not book.warnings


def test_pdf_transparency_is_composited(tmp_path):
    import pymupdf
    from lume.readers import read_pdf
    image=Image.new('RGBA',(40,40),(0,0,0,0));ImageDraw.Draw(image).rectangle((10,10,30,30),fill=(255,0,0,255))
    raw=io.BytesIO();image.save(raw,format='PNG')
    source=tmp_path/'mask.pdf'
    with pymupdf.open() as doc:
        page=doc.new_page(width=300,height=400)
        page.insert_text((20,30),'Text with a transparent illustration.')
        page.insert_image(pymupdf.Rect(30,60,110,140),stream=raw.getvalue())
        doc.save(source)
    book=read_pdf(source,Layout(),Context())
    assert 'Text with a transparent illustration.' in book.chapters[0].body
    image=Image.open(io.BytesIO(next(iter(book.resources.values())).data))
    assert image.mode=='RGB' and image.getpixel((0,0))==(255,255,255)
    assert image.getpixel((image.width//2,image.height//2))==(255,0,0)


def test_pdf_vector_diagram_preserved_through_kfx(tmp_path):
    import pymupdf
    from lume.engine import convert
    from lume.readers import read_book
    source=tmp_path/'diagram.pdf'
    with pymupdf.open() as doc:
        page=doc.new_page(width=300,height=400)
        page.insert_text((20,30),'A diagram with a caption')
        page.draw_circle((150,160),70,color=(1,0,0),fill=(0,1,0))
        doc.save(source)
    result=convert(source,tmp_path/'out','kfx')
    assert any('原页图片' in w for w in result.warnings)
    restored=read_book(Path(result.output),Layout(),Context(),str(tmp_path/'decode'))
    pictures=[r for r in restored.resources.values() if r.media_type.startswith('image/')]
    assert pictures
    with Image.open(io.BytesIO(pictures[0].data)) as image:
        pixel=image.convert('RGB').getpixel((image.width//2,int(image.height*.4)))
        assert pixel[1]>230 and pixel[0]<25 and pixel[2]<25
    reflow=read_book(source,Layout(pdf_mode='reflow'),Context(),str(tmp_path))
    assert 'A diagram with a caption' in reflow.chapters[0].body


def test_long_pdf_is_bounded_and_split_without_missing_bottom(tmp_path):
    import pymupdf
    from lume.readers import read_pdf
    source=tmp_path/'long.pdf'
    with pymupdf.open() as doc:
        page=doc.new_page(width=300,height=1400)
        page.draw_rect(pymupdf.Rect(0,1300,300,1400),fill=(0,0,1),color=(0,0,1))
        doc.save(source)
    book=read_pdf(source,Layout(pdf_mode='pages'),Context())
    pictures=list(book.resources.values())
    assert len(pictures)>1
    for resource in pictures:
        with Image.open(io.BytesIO(resource.data)) as image:assert image.width<=1601 and image.height<=2401
    with Image.open(io.BytesIO(pictures[-1].data)) as last:assert last.getpixel((last.width//2,last.height-2))==(0,0,255)


def test_pdf_null_font_mapping_does_not_truncate_text_or_images(tmp_path,monkeypatch):
    import pymupdf
    from lume.engine import convert
    from lume.readers import read_book
    from lume.util import body_root
    source=tmp_path/'font-map.pdf'
    raw=io.BytesIO();Image.new('RGB',(30,30),'red').save(raw,format='PNG')
    with pymupdf.open() as doc:
        page=doc.new_page(width=300,height=400)
        page.insert_text((20,30),'Before unknown mapping')
        page.insert_text((20,70),'After unknown mapping')
        page.insert_image(pymupdf.Rect(20,100,50,130),stream=raw.getvalue())
        doc.save(source)
    original=pymupdf.Page.get_text
    def with_null(page,option='text',*args,**kwargs):
        value=original(page,option,*args,**kwargs)
        if option=='dict':
            value['blocks'][0]['lines'][0]['spans'][0]['text']+='\x00'
        return value
    monkeypatch.setattr(pymupdf.Page,'get_text',with_null)
    result=convert(source,tmp_path/'out','kfx',Layout(pdf_mode='reflow'))
    restored=read_book(Path(result.output),Layout(),Context(),str(tmp_path/'decode'))
    text=''.join(''.join(body_root(ch.body).itertext()) for ch in restored.chapters)
    assert 'Before unknown mapping' in text and 'After unknown mapping' in text
    assert '\ufffd' in text
    assert any(r.media_type.startswith('image/') for r in restored.resources.values())
    assert any('1 个字符无法提取' in w for w in result.warnings)


def test_epub_body_styles_do_not_become_kfx_text(tmp_path):
    from lume.engine import convert
    from lume.model import Resource
    from lume.readers import read_book, read_epub
    from lume.util import body_root
    from lume.writers import write_epub
    book = Book('Illustrated')
    image = io.BytesIO()
    Image.new('RGB', (42, 34), 'red').save(image, format='PNG')
    href = 'assets/art.png'
    book.resources[href] = Resource(href, image.getvalue(), 'image/png')
    rule = '.art {width:42px}'
    book.add_chapter('Chapter', f'<div><style>{rule}</style>Before<img class="art" src="../{href}"/>After</div>')
    src = tmp_path/'art.epub'
    write_epub(book, src, Layout(), Context())
    chapter = read_epub(src, Layout(), Context()).chapters[0]
    assert rule in chapter.css and rule not in chapter.body
    result = convert(src, tmp_path, 'kfx')
    decoded = read_book(Path(result.output), Layout(), Context(), tmp_path/'decoded')
    markup = body_root(''.join(ch.body for ch in decoded.chapters))
    visible = ''.join(markup.itertext())
    assert 'Before' in visible and 'After' in visible and '.art' not in visible
    assert len(markup.xpath('.//img[@src]')) == 1
