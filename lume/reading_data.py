"""Read the Kindle's exposed reading metadata. No changes are made on the device."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import struct
import tempfile
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path, PurePosixPath

from .clippings import parse_clippings
from .device_library import _book_file, _mtp_chunks, device_key

FORMATS = {'.yjf': ('.kfx', '.azw8'), '.azw3f': ('.azw3', '.azw'), '.mbs': ('.mobi', '.prc', '.azw')}
TIMER = b'\xfe\x00\x00\x0btimer.model'
PAGE = re.compile(rb'page\.history\.record\x03\x00(..)', re.S)
MIB = 1024 * 1024


@dataclass
class Snapshot:
    books: dict = field(default_factory=dict)
    loose: dict = field(default_factory=dict)
    links: dict = field(default_factory=dict)
    dates: set = field(default_factory=set)
    timers: dict = field(default_factory=dict)
    activity: set = field(default_factory=set)
    turns: dict = field(default_factory=dict)
    warnings: set = field(default_factory=set)
    complete: bool = True


def fingerprint(device):
    # A WPD storage object ID or drive letter can change across connections.
    identity = device_key(device)
    if device.kind == 'mtp':
        identity = 'mtp:' + json.loads(device.path)['id'].casefold()
    elif Path(device.path).name.casefold() == 'documents':
        root = Path(device.path).resolve().parent
        if root == root.parent:
            import ctypes
            import os
            if os.name == 'nt':
                serial = ctypes.c_uint32()
                if ctypes.windll.kernel32.GetVolumeInformationW(
                        str(root), None, 0, ctypes.byref(serial), None, None, None, 0) and serial.value:
                    identity = 'usb:' + str(serial.value)
    return hashlib.sha256(identity.encode()).hexdigest()[:24]


def valid_stamp(ms):
    return type(ms) is int and 1167609600000 <= ms < 4102444800000


def parse_metrics(blob):
    """Read typed KRDS timer and page history records, ignoring unknown objects."""
    elapsed = words = 0
    pos = blob.find(TIMER)
    if pos >= 0:
        offset = pos + len(TIMER)
        if offset + 27 <= len(blob):
            t1, version, t2, ms, t3, count = struct.unpack_from('>bqbqbq', blob, offset)
            if (t1, t2, t3) == (2, 2, 2) and 0 <= version <= 10 and 0 < ms < 10**12 and count >= 0:
                elapsed, words = ms, count
    dates = set()
    for match in PAGE.finditer(blob):
        offset = match.end() + int.from_bytes(match[1], 'big')
        if offset + 9 <= len(blob) and blob[offset] == 2:
            stamp = int.from_bytes(blob[offset+1:offset+9], 'big')
            if valid_stamp(stamp):
                dates.add(datetime.fromtimestamp(stamp/1000).date().isoformat())
    return elapsed, words, dates


def clipping_date(value):
    match = re.search(r'(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})', value)
    try:
        if match:
            return date(*map(int, match.groups())).isoformat()
        match = re.search(r'([A-Za-z]+) (\d{1,2}), (\d{4})', value)
        if match:
            months = 'jan feb mar apr may jun jul aug sep oct nov dec'.split()
            return date(int(match[3]), months.index(match[1][:3].lower())+1, int(match[2])).isoformat()
    except ValueError:
        pass
    return ''


@contextmanager
def _cache_db(raw):
    if not raw.startswith(b'SQLite format 3\x00'):
        raise ValueError('invalid reading cache')
    # The supported Python 3.9 runtime lacks Connection.deserialize.
    with tempfile.TemporaryDirectory(prefix='lume-reading-') as tmp:
        path = Path(tmp) / 'snapshot.db'
        path.write_bytes(raw)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA temp_store=MEMORY')
            import time
            deadline = time.monotonic()+8
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
            yield db


def page_turns(raw):
    """Keep only timestamps and anonymous session boundaries, never the event payloads."""
    with _cache_db(raw) as db:
        fields = {r[1] for r in db.execute('PRAGMA table_info(records)')}
        if not {'created_timestamp','schema_name'} <= fields:
            raise ValueError('unsupported event schema')
        session = 'reading_session_id' if 'reading_session_id' in fields else 'NULL'
        query = ('SELECT created_timestamp,' + session +
                 " FROM records WHERE schema_name='ereader_book_page_turn' LIMIT 500000")
        result = {}
        for stamp, sid in db.execute(query):
            if valid_stamp(stamp):
                result[stamp] = str(sid) if sid is not None else ''
        return result


@contextmanager
def _reader(device):
    """Yield the documents node, optional system node, directory and bounded read functions."""
    if device.kind == 'mtp':
        from .wpd import Session
        info = json.loads(device.path)
        with Session() as session:
            content = session.open(info['id'])
            storage, docs = session.documents(content, info['storage'])
            def listing(parent):
                for obj in session.children(content, parent['id']):
                    yield obj['name'], obj['is_folder'], obj
            def load(obj, limit):
                # WPD can report stale sizes for a live database. Read to EOF.
                data = bytearray()
                for block in _mtp_chunks(session, content, obj):
                    if len(data)+len(block) > limit:
                        raise ValueError('metadata too large')
                    data.extend(block)
                return bytes(data)
            yield docs, storage, listing, load
        return

    if device.kind != 'usb':
        raise ValueError('不支持的连接方式')
    docs = Path(device.path).resolve(strict=True)
    def listing(parent):
        for path in parent.iterdir():
            if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
                continue
            if path.is_dir() or path.is_file():
                yield path.name, path.is_dir(), path
    def load(path, limit):
        with path.open('rb') as stream:
            data = stream.read(limit+1)
        if len(data) > limit:
            raise ValueError('metadata too large')
        return data
    yield docs, docs.parent if docs.name.casefold() == 'documents' else None, listing, load


def collect(device, progress=lambda _: None):
    snap = Snapshot()
    with _reader(device) as (docs, root, listing, load):
        folders, clips = [], []
        pending = [(docs, '')]
        while pending:
            parent, prefix = pending.pop()
            for name, folder, obj in listing(parent):
                if not name or name.startswith('.') or '/' in name or '\\' in name:
                    continue
                path = PurePosixPath(prefix + name)
                if folder:
                    if path.suffix.casefold() == '.sdr':
                        folders.append((str(path.with_suffix('')), obj))
                    elif len(path.parts) < 32:
                        pending.append((obj, str(path)+'/'))
                    else:
                        snap.complete = False
                elif name.casefold() == 'my clippings.txt':
                    clips.append(obj)
                elif _book_file(name):
                    snap.books[str(path).casefold()] = path.stem

        for i, (original, folder) in enumerate(folders):
            stem = original.casefold()
            if i % 25 == 0:
                progress(f'正在读取书籍计时 · {i+1} / {len(folders)}')
            try:
                for name, is_dir, obj in listing(folder):
                    kind = PurePosixPath(name).suffix.casefold()
                    if is_dir or kind not in FORMATS:
                        continue
                    elapsed, words, dates = parse_metrics(load(obj, 2*MIB))
                    snap.activity.update((day,'page') for day in dates)
                    # An orphaned .sdr can belong to a prior conversion or deleted copy.
                    keys = [stem+ext for ext in FORMATS[kind] if stem+ext in snap.books]
                    if not elapsed:
                        continue
                    file = stem+'/'+name.casefold()
                    snap.dates.update((file,day) for day in dates)
                    if not keys:
                        # Keep residual files separately. Their book identities are uncertain.
                        primary = stem + FORMATS[kind][0]
                        snap.loose[file] = (
                            primary, PurePosixPath(original).name, elapsed, words, max(dates,default=''))
                    if len(keys) != 1:
                        continue
                    key = keys[0]
                    snap.links[file] = key
                    previous = snap.timers.get(key, (0,0,''))
                    timer = max((elapsed,words), previous[:2])
                    snap.timers[key] = (*timer, max(dates | {previous[2]}))
            except Exception:
                snap.warnings.add('部分书籍计时未能读取')
        for obj in clips:
            try:
                records, _ = parse_clippings(load(obj, 32*MIB))
                for record in records:
                    day = clipping_date(record.added)
                    if day:
                        snap.activity.add((day,'clip'))
            except Exception:
                snap.warnings.add('摘抄日期未能读取')
        progress('正在核对翻页记录…')
        try:
            node = root
            for name in ('system','fmcache','fmcache.db'):
                if node is None:
                    break
                node = next((obj for label, folder, obj in listing(node)
                             if label.casefold() == name and folder == (name != 'fmcache.db')), None)
            if node is not None:
                snap.turns = page_turns(load(node, 48*MIB))
            if not snap.turns:
                snap.warnings.add('设备未提供近期翻页记录')
        except Exception:
            snap.warnings.add('近期翻页记录未能读取')
        if not snap.complete:
            snap.warnings.add('部分子目录过深')
    return snap
