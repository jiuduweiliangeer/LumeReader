"""Reflow simple PDF pages; preserve complex or scanned pages without lost art."""
from html import escape
from pathlib import Path
import re
from .model import Book,Resource,ConversionError


# PDF font maps may contain NUL or other non-XML characters. libxml's HTML
# fragment parser can stop at NUL and silently discard everything after it.
INVALID_TEXT=re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def pdf_text(value):
    return INVALID_TEXT.sub('�',value)


def area(rect):
    return max(0,rect.width)*max(0,rect.height)


def complex_page(page,blocks):
    import pymupdf
    if page.rotation:return True
    text=[b for b in blocks if b['type']==0]
    # Raw image bytes omit soft masks, vector drawings and positioned labels.
    drawings=page.get_drawings()
    if len(drawings)>=8 or any(any(item[0]=='c' for item in d['items']) for d in drawings):return True
    # A large drawing/table is not represented by get_text('dict').
    if any(area(pymupdf.Rect(d['rect']))>area(page.rect)*.01 for d in drawings):return True
    for block in text:
        if any(abs(line.get('dir',(1,0))[1])>.05 for line in block.get('lines',[])):return True
    # Significant side-by-side text is ambiguous without its original geometry.
    columns=[pymupdf.Rect(b['bbox']) for b in text if len(b.get('lines',[]))>=2]
    for i,left in enumerate(columns):
        for right in columns[i+1:]:
            overlap=min(left.y1,right.y1)-max(left.y0,right.y0)
            if overlap>min(left.height,right.height)*.5 and (left.x1+8<right.x0 or right.x1+8<left.x0):return True
    # OCR over a scanned page must not produce both a duplicate scan and text.
    for b in blocks:
        if b['type']==1 and area(pymupdf.Rect(b['bbox']))>area(page.rect)*.6:return True
    return False


def page_images(page,index,layout,ctx):
    import pymupdf
    from .presets import PRESETS
    rect=page.rect
    ratio=PRESETS[layout.screen_profile]['ratio']
    height=rect.width/ratio if rect.height>rect.width*2.2 else rect.height
    top=rect.y0;part=0
    while top<rect.y1-.01:
        ctx.check()
        bottom=min(top+height,rect.y1)
        clip=pymupdf.Rect(rect.x0,top,rect.x1,bottom)
        # Bound memory even for a one-page browser print thousands of points tall.
        scale=min(2.0,1600/max(clip.width,1),2400/max(clip.height,1))
        pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=clip,alpha=False,colorspace=pymupdf.csRGB)
        href=f'assets/page{index+1:05d}-{part+1:03d}.png'
        yield Resource(href,pix.tobytes('png'),'image/png')
        top=bottom;part+=1


def reflow_page(page,index,blocks,book,ctx):
    import pymupdf
    parts=[]
    unmapped=0
    for number,block in enumerate(blocks):
        ctx.check()
        if block['type']==1:
            # Render the composed picture, preserving its mask, rotation and background.
            clip=pymupdf.Rect(block['bbox'])*page.rotation_matrix
            clip &= page.rect
            if clip.is_empty:continue
            scale=min(2.0,1600/max(clip.width,1),2400/max(clip.height,1))
            pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=clip,alpha=False,colorspace=pymupdf.csRGB)
            href=f'assets/page{index+1:05d}-image{number}.png'
            book.resources[href]=Resource(href,pix.tobytes('png'),'image/png')
            parts.append('<div><img src="../'+href+'"/></div>')
            continue
        lines=[]
        for line in block.get('lines',[]):
            value,count=INVALID_TEXT.subn('\ufffd',''.join(span['text'] for span in line['spans']))
            unmapped+=count
            lines.append(value.strip())
        value=''
        for line in lines:
            if not line:continue
            # CJK lines join directly; Latin words keep a word boundary.
            separator=' ' if value[-1:].isascii() and line[:1].isascii() else ''
            if value.endswith('-') and re.match('[a-z]',line):value=value[:-1]+line
            else:value+=(separator if value else '')+line
        if value.strip():parts.append('<p>'+escape(value)+'</p>')
    if unmapped:
        book.warnings.append(f'PDF 第 {index+1} 页有 {unmapped} 个字符无法提取，已用 � 标记；选择「保留原页」可保留原有外观。')
    return '\n'.join(parts)


def read_pdf(path,layout,ctx):
    import pymupdf
    with pymupdf.open(path) as doc:
        if doc.needs_pass:raise ConversionError('PDF 已加密，请先提供可读取的 PDF。')
        book=Book(pdf_text(doc.metadata.get('title') or Path(path).stem),pdf_text(doc.metadata.get('author') or '佚名'))
        page_toc={}
        for level,title,page in doc.get_toc():page_toc.setdefault(page,[]).append((level,title))
        scanned=preserved=reflowed_complex=0
        for i,page in enumerate(doc):
            ctx.update(5+15*i/max(len(doc),1),f'提取 PDF · {i+1}/{len(doc)} 页')
            title=pdf_text(page_toc.get(i+1,[(1,f'第 {i+1} 页')])[0][1])
            # Extract once; render pictures with their PDF masks and transforms.
            blocks=page.get_text('dict',sort=True,flags=pymupdf.TEXTFLAGS_DICT)['blocks']
            has_text=any(b['type']==0 and any(s['text'].strip() for l in b.get('lines',[]) for s in l['spans']) for b in blocks)
            complex_layout=has_text and layout.pdf_mode!='pages' and complex_page(page,blocks)
            keep_page=not has_text or layout.pdf_mode=='pages' or (layout.pdf_mode=='auto' and complex_layout)
            if keep_page:
                if not has_text:scanned+=1
                else:preserved+=1
                parts=[]
                for resource in page_images(page,i,layout,ctx):
                    book.resources[resource.href]=resource
                    parts.append('<div><img src="../'+resource.href+'" alt="'+escape(title)+'"/></div>')
                body='\n'.join(parts)
            else:
                body=reflow_page(page,i,blocks,book,ctx)
                if complex_layout:reflowed_complex+=1
            book.add_chapter(title,body)
        if reflowed_complex:book.warnings.append(f'{reflowed_complex} 页含图表或多栏布局，已按所选方式重排文字；需要保留图形与相对位置时，请选择 PDF「保留原页」。')
        if scanned:book.warnings.append(f'{scanned} 页没有文本层，已按图片保留；图片内文字不应用字体、缩进和行距。')
        if preserved:book.warnings.append(f'{preserved} 页已按原页图片保留图表与位置；图片内文字不应用排版设置。如需修改字体，可在设置中选择 PDF「文字重排」。')
        return book
