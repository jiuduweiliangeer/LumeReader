"""Fill selected-font gaps from bundled faces without changing other glyphs."""
from itertools import groupby
import hashlib
import io
from pathlib import Path
import re
import unicodedata
import uuid
from lxml import etree
from .model import Resource,Cancelled
from .util import body_root,fragment


def required_codepoints(chars):
    # Zero-width controls and variation selectors have no standalone glyph.
    return {ord(c) for c in chars if not c.isspace()
            and unicodedata.category(c) not in ('Cf','Cc','Cs')
            and not 0xfe00<=ord(c)<=0xfe0f and not 0xe0100<=ord(c)<=0xe01ef}


def add_fallbacks(book,missing,selected,cache_dir,ctx):
    from fontTools.ttLib import TTFont
    from fontTools import subset
    from .fonts import BUNDLED,FONT_ROOT
    remaining=set(missing)
    families={}
    for _,name in BUNDLED:
        if not remaining: break
        path=FONT_ROOT/name
        if not path.is_file() or path.resolve()==Path(selected).resolve(): continue
        ctx.check()
        try:
            with TTFont(path,recalcTimestamp=False) as font:
                available=remaining & set(font.getBestCmap() or {})
                if not available: continue
                key=hashlib.sha256(path.read_bytes()+repr(sorted(available)).encode()+b'lume-fallback-v1').hexdigest()
                cached=Path(cache_dir)/(key+'.font')
                if cached.is_file(): data=cached.read_bytes()
                else:
                    options=subset.Options()
                    options.layout_features=['*']
                    options.recalc_timestamp=False
                    subsetter=subset.Subsetter(options=options)
                    subsetter.populate(unicodes=available)
                    subsetter.subset(font)
                    output=io.BytesIO();font.save(output);data=output.getvalue()
                    cached.parent.mkdir(parents=True,exist_ok=True)
                    temporary=cached.with_name(cached.name+'.'+uuid.uuid4().hex+'.tmp')
                    temporary.write_bytes(data);temporary.replace(cached)
        except Cancelled: raise
        except Exception:
            # An unavailable optional fallback must not prevent conversion.
            continue
        family='LumeFallback'+str(len(book.font_fallbacks))
        href='fonts/'+family.lower()+('.otf' if data[:4]==b'OTTO' else '.ttf')
        book.resources[href]=Resource(href,data,'font/otf' if data[:4]==b'OTTO' else 'font/ttf')
        book.font_fallbacks.append((family,href))
        families.update((chr(code),family) for code in available)
        remaining-=available
    supplied=len(missing)-len(remaining)
    if supplied:
        book.warnings.append(f'所选字体缺少的 {supplied} 个字符已用内置备用字体补齐，其余文字保留所选字体。')
    if remaining:
        examples=' '.join(chr(c) if unicodedata.category(chr(c))[0]!='C' else f'U+{c:04X}' for c in sorted(remaining)[:12])
        book.warnings.append(f'所选字体和内置备用字体仍缺少 {len(remaining)} 个字符：{examples}。这些字符交由 Kindle 默认字体显示，不影响发送；可换用包含这些字符的字体。')
        families.update((chr(code),'serif') for code in remaining)
    apply_fallback_runs(book,families,ctx)


def apply_fallback_runs(book,families,ctx):
    if not families:return
    pattern=re.compile('['+re.escape(''.join(families))+']')
    def replace_text(node,tail=False):
        text=node.tail if tail else node.text
        if not text or not pattern.search(text):return
        parent=node.getparent() if tail else node
        if parent is None:return
        position=parent.index(node)+1 if tail else 0
        if tail:node.tail=''
        else:node.text=''
        previous=node if tail else None
        for family,characters in groupby(text,key=lambda c:families.get(c)):
            value=''.join(characters)
            if family:
                span=etree.Element('span')
                span.set('style',f'font-family:{family} !important')
                span.text=value
                parent.insert(position,span);position+=1;previous=span
            elif previous is not None:
                previous.tail=(previous.tail or '')+value
            else:
                parent.text=(parent.text or '')+value
    for chapter in book.chapters:
        ctx.check()
        root=body_root(chapter.body)
        for node in list(root.iter()):
            if not isinstance(node.tag,str):continue
            if node.tag not in ('svg','math','style','script') and not any(a.tag in ('svg','math','style','script') for a in node.iterancestors()):
                replace_text(node)
            if not any(a.tag in ('svg','math','style','script') for a in node.iterancestors()):
                replace_text(node,True)
        chapter.body=fragment(root)
