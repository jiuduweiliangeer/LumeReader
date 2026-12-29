"""Non-blocking diagnostics for lost text and raster illustrations."""
from collections import Counter
import unicodedata
from zipfile import ZipFile
from lxml import etree, html
from .model import Cancelled, Context, Layout
from .util import body_root, resolve_href


class Inventory:
    def __init__(self):
        self.chars = Counter()
        self.images = 0

    def add(self, text):
        text = unicodedata.normalize("NFKC", text)
        self.chars.update("".join(text.split()).replace("\u200b", "").replace("\xad", ""))

    def document(self, root, href="", resources=None):
        for style in root.xpath(".//style|.//script"):
            style.drop_tree()
        self.add("".join(root.itertext()))
        for image in root.xpath(".//img|.//svg//image"):
            ref = image.get("src") or image.get("href") or image.get("xlink:href") or ""
            target = resolve_href(href, ref) if href and ref else None
            if (resources is None or ref.startswith("data:image/") or
                    (target and target[0] in resources)):
                self.images += 1


def inventory(book, ctx, check_links=False):
    result = Inventory()
    for ch in book.chapters:
        ctx.check()
        result.document(body_root(ch.body), ch.href, book.resources if check_links else None)
    return result


def kfx_inventory(fragments, ctx):
    """Use the generator's serialized content records, avoiding a second KFX conversion."""
    from kfxgen.kfxlib_minimal.ion import IS
    result = Inventory()
    content, image = IS("$146"), IS("$175")

    def inspect_story(value):
        if isinstance(value, dict):
            if image in value:
                result.images += 1
            # Inline pictures keep adjacent text directly in the storyline.
            content_items=value.get(content)
            if isinstance(content_items,list):
                for part in content_items:
                    if type(part) is str:
                        result.add(part)
            for child in value.values():
                if isinstance(child, (list, dict)):
                    inspect_story(child)
        elif isinstance(value, list):
            for child in value:
                inspect_story(child)

    for fragment in fragments:
        kind = str(fragment.ftype)
        if kind == "$145":
            ctx.check()
            result.add("".join(fragment.value.get(content, [])))
        elif kind == "$259":
            inspect_story(fragment.value)
        elif kind == "$756":
            for entry in fragment.value.get(content, []):
                result.add(entry[IS("$145")])
    return result


def output_inventory(path, book, fmt, ctx):
    result = Inventory()
    if fmt == "txt":
        result.add(path.read_text(encoding="utf-8").split("\n\n", 2)[-1])
    elif fmt == "epub":
        with ZipFile(path) as archive:
            names = set(archive.namelist())
            for chapter in book.chapters:
                ctx.check()
                href = "OEBPS/" + chapter.href
                root = html.document_fromstring(archive.read(href), parser=html.HTMLParser(encoding="utf-8"))
                result.document(root.find("body"), href, names)
    elif fmt == "html":
        doc = html.document_fromstring(path.read_text(encoding="utf-8"))
        for section in doc.xpath("//body/section"):
            result.document(section, resources={})
    elif fmt == "fb2":
        doc = etree.parse(str(path), etree.XMLParser(resolve_entities=False, no_network=True))
        ids = {"#" + name for name in doc.xpath("/*/*[local-name()='binary']/@id")}
        for section in doc.xpath("/*/*[local-name()='body']"):
            result.add("".join(section.itertext()))
            for image in section.xpath(".//*[local-name()='image']"):
                if image.get("{http://www.w3.org/1999/xlink}href") in ids:
                    result.images += 1
    elif fmt == "pdf":
        import pymupdf
        with pymupdf.open(path) as doc:
            for index, page in enumerate(doc):
                ctx.check()
                if not index and book.cover_href in book.resources:
                    continue
                result.add(page.get_text())
                result.images += len(page.get_image_info())
    elif fmt in ("azw3", "mobi"):
        from .readers import read_book
        check = Context(cancelled=ctx.cancelled)
        check.cancel_file = ctx.cancel_file
        decoded = read_book(path, Layout(), check, path.parent)
        result = inventory(decoded, ctx, check_links=True)
    return result


def verify(book, path, fmt, ctx, fragments=None):
    try:
        ctx.update(94, "核对正文与插图")
        expected = inventory(book, ctx)
        if fmt == "kfx":
            actual = kfx_inventory(fragments, ctx)
            if book.cover_href in book.resources:
                actual.images -= 1
        else:
            actual = output_inventory(path, book, fmt, ctx)
        ctx.check()
        missing = sum((expected.chars - actual.chars).values())
        if missing:
            book.warnings.append(f"完整性检查：回读时有 {missing} 个字符未匹配，请核对正文及特殊符号。")
        if fmt != "txt" and expected.images > actual.images:
            book.warnings.append(f"完整性检查：原文引用 {expected.images} 张插图，输出识别到 {max(0, actual.images)} 张，请核对。")
    except Cancelled:
        raise
    except Exception as exc:
        book.warnings.append(f"完整性检查未完成，请预览确认。{str(exc)[:160]}")
