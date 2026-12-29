"""Chinese novel structure and conservative hard-wrap recovery."""
from collections import Counter
import hashlib
import re
from html import escape
from pathlib import Path
from .model import Book, ConversionError

DIGITS = '零〇一二三四五六七八九十百千万两'
NUM = rf'[{DIGITS}\d]{{1,16}}'
CHAPTER = re.compile(rf'^第({NUM})([章节回部篇集])(.*)$')
VOLUME = re.compile(rf'^(?:第{NUM}卷|卷\s*{NUM}|(?:part|book)\s*[\dIVXLC]+)(.*)$', re.I)
NUMBERED = re.compile(r'^(?:【(\d{1,5})】|\[(\d{1,5})\]|(\d{1,5})(?:[.、．]|\s+|$))')
STOP = set('。！？”…」』）》】!?~～.—；：:〕)〉"')
PROTECTED = re.compile(r'^(?:[=*_—─\-]{3}|https?://|www\.|作者[:：]|下载|书名[:：])',re.I)


def integer(text):
    if text.isdecimal():
        return int(text)
    if not any(ch in text for ch in '十百千万'):
        value = text.translate(str.maketrans('零〇一二三四五六七八九两','001234567892'))
        return int(value) if value.isdecimal() else None
    total = section = digit = 0
    for ch in text.replace('两','二').replace('〇','零'):
        if ch in '零一二三四五六七八九':
            digit = '零一二三四五六七八九'.index(ch)
        elif ch == '万':
            total += (section + digit) * 10000
            section = digit = 0
        elif ch in '十百千':
            section += (digit or 1) * {'十':10,'百':100,'千':1000}[ch]
            digit = 0
        else:
            return None
    return total + section + digit


def find_headings(stream, layout, pattern, markdown, ctx):
    manual = bool(layout.chapter_pattern)
    plain = manual or markdown or layout.txt_mode == 'original'
    titles = {}
    candidates = []
    ordinary = []
    depths = Counter()
    for i, line in enumerate(stream):
        if i % 4096 == 0:
            ctx.check()
        text = line.strip()
        if not text or len(text)>100:
            continue
        if markdown and re.match(r'^#{1,6}\s+', text):
            titles[i] = (re.sub(r'^#{1,6}\s+', '', text),False,None)
            continue
        depth = len(line)-len(line.lstrip())
        if pattern.match(text):
            vol = VOLUME.match(text)
            match = CHAPTER.match(text)
            if not plain and match and match[2]=='节' and re.match(r'课|是|，|。|一下课|[\u4e00-\u9fff]{1,6}课(?:上|下|前|后|时|结束|开始|[。，])',match[3]):
                continue
            if not plain and vol and re.match(r'完结|结束',vol[1]):
                continue
            number = integer(match[1]) if match else None
            if not plain and match:
                ordinary.append((i,depth,match[3]))
                depths[depth]+=1
            titles[i] = (text,bool(vol and not manual),number)
        elif not plain and len(text)<=65:
            numbered = NUMBERED.match(text)
            if numbered:
                candidates.append((i,depth,int(next(v for v in numbered.groups() if v)),text))
    for i,depth,suffix in ordinary:
        if len(ordinary)>8 and depths[depth]<len(ordinary)*.035 and suffix and not suffix[0].isspace():
            if re.search(r'[。；，]|没过去|课后',suffix):
                titles.pop(i)
    numeric_lines=sorted([(i,number) for i,(_,_,number) in titles.items() if number is not None]
                         +[(i,n) for i,_,n,_ in candidates])
    conventional=set(titles)
    positions={i:index for index,(i,_) in enumerate(numeric_lines)}
    for index,(i,depth,number,text) in enumerate(candidates):
        around=candidates[max(0,index-5):index+6]
        nearby=sum(abs(j-i)>=12 and abs(d-depth)<=1 and 0<abs(n-number)<=9
                   and (j-i)*(n-number)>0 for j,d,n,_ in around)
        short=sum(abs(j-i)>=2 and d==depth and 0<abs(n-number)<=4
                  and (j-i)*(n-number)>0 for j,d,n,_ in around)
        pos=positions[i]
        window=numeric_lines[max(0,pos-2):pos+3]
        mixed=sum(abs(j-i)>=2 and 0<abs(n-number)<=3 and (j-i)*(n-number)>0 for j,n in window)
        # In a long novel a short sequence is often an in-story list.
        # Only relax spacing if a conventional chapter anchors that sequence.
        anchored=any(j in conventional and abs(j-i)>=2 and 0<abs(n-number)<=3 and (j-i)*(n-number)>0
                     for j,n in window)
        compact=(mixed>=2 and anchored) or (len(numeric_lines)<=10 and short>=2)
        if nearby>=2 or (compact and not text.endswith(('。','；'))):
            titles[i]=(text,False,number)
    return titles


def paragraphs(lines, mode):
    tokens=[]
    blank=True
    for line in lines:
        text=line.strip()
        if not text:
            blank=True
            continue
        tokens.append((text,blank,line[0].isspace()))
        blank=False
    if mode=='original' or len(tokens)<2:
        return [t[0] for t in tokens]
    widths=Counter(len(t) for t,_,_ in tokens if len(t)>=16)
    width,count=widths.most_common(1)[0] if widths else (0,0)
    if count<max(4,len(tokens)*.105) or sum(n for w,n in widths.items() if w>width+1)>len(tokens)*.035:
        width=0
    marked=[]
    bare=[]
    for previous,(_,blank,indent) in zip(tokens,tokens[1:]):
        (marked if blank or indent else bare).append(previous[0][-1] in STOP)
    cues=(len(marked)>=4 and len(bare)>=3 and sum(marked)/len(marked)-sum(bare)/len(bare)>.39)
    if 3<=len(tokens)<=12 and marked and bare and all(marked) and not any(bare):
        cues=True
    reliable=cues and sum(bare)/len(bare)<.105
    broken=sum(marked)+sum(bare)<.76*(len(tokens)-1)
    result=[]
    for i,(text,blank,indent) in enumerate(tokens):
        if blank or (indent and mode!='blank'):
            result.append(text)
            continue
        prev=tokens[i-1][0]
        if mode=='blank':
            join=True
        elif PROTECTED.match(prev) or PROTECTED.match(text) or CHAPTER.match(text) or VOLUME.match(text):
            join=False
        elif width:
            join=len(prev)==width and (cues or prev[-1] not in STOP)
        elif cues:
            join=prev[-1] not in STOP or (reliable and len(prev)>=16)
        else:
            join=mode=='deep' and broken and prev[-1] not in STOP and len(prev)>=16 and text[0] not in '「“【『'
        if join:
            space = prev[-1].isascii() and text[0].isascii()
            result[-1]+= (' ' if space else '') + text
        else:
            result.append(text)
    return result


def read_novel(path, layout, ctx, encoding, default_pattern):
    book=Book(Path(path).stem)
    markdown=Path(path).suffix.lower()=='.md'
    pattern=re.compile(layout.chapter_pattern) if layout.chapter_pattern else default_pattern
    mode='blank' if layout.join_lines else layout.txt_mode
    if markdown and not layout.join_lines:
        mode='original'
    title='正文'
    in_volume=False
    level=1
    lines=[]
    length=0
    previous=None
    numbers=set()
    alerts=[]
    hashes={}
    total=max(Path(path).stat().st_size,1)
    def flush(keep_title):
        nonlocal lines,length
        parts=paragraphs(lines,mode)
        book.txt_merged_lines+=sum(1 for line in lines if line and not line.isspace())-len(parts)
        lines=[]
        length=0
        if not parts and not keep_title:
            return
        if parts and sum(map(len,parts))>=200:
            digest=hashlib.sha256(''.join(''.join(parts).split()).encode()).digest()
            if digest in hashes:
                alerts.append(f'正文重复：{title} 与 {hashes[digest]}')
            else:
                hashes[digest]=title
        content=''.join('<p>'+escape(t)+'</p>\n' for t in parts)
        book.add_chapter(title,'<h1>'+escape(title)+'</h1>\n'+content)
        book.toc[-1].level=level
    try:
        with open(path,encoding=encoding) as stream:
            titles=find_headings(stream,layout,pattern,markdown,ctx)
            stream.seek(0)
            explicit=False
            for i,line in enumerate(stream):
                if i%2000==0:
                    ctx.update(5+15*stream.buffer.tell()/total,f'读取文本 · {i:,} 行')
                if i in titles:
                    flush(explicit)
                    title,volume,number=titles[i]
                    title=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',title)
                    explicit=True
                    if volume:
                        in_volume=True
                        previous=None
                        numbers.clear()
                    level=2 if in_volume and not volume else 1
                    if number is not None:
                        if number in numbers:
                            alerts.append(f'编号重复：{title}')
                        elif previous is not None and number>previous+1:
                            alerts.append(f'疑似缺章：第 {previous} 章之后是第 {number} 章')
                        numbers.add(number)
                        previous=number
                    continue
                text=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',line.rstrip('\r\n'))
                lines.append(text)
                length+=len(text)
                if length>=120000:
                    flush(explicit)
                    explicit=False
                    title=re.sub(r'（续 \d+）$', '', title)+f'（续 {len(book.chapters)+1}）'
            flush(explicit)
    except UnicodeDecodeError as exc:
        raise ConversionError('文本解码失败，请在设置中指定 TXT 文本编码。') from exc
    if not book.chapters:
        raise ConversionError('文本没有可转换的正文。')
    book.warnings.append(f'文本编码：{encoding}')
    if alerts:
        book.warnings.append(f'目录检查发现 {len(alerts)} 项，请核对原书。已保留原文。\n'+'\n'.join(alerts[:20]))
    return book
