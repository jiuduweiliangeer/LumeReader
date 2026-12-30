"""Per-device offline archive of reading counters and deduplicated activity."""
from __future__ import annotations

import hashlib
import sqlite3
from contextlib import contextmanager, closing
from dataclasses import dataclass, field
from datetime import datetime, date, timedelta

from . import storage
from .reading_data import collect, fingerprint

MAX_GAP = 180_000


@dataclass
class Day:
    ms: int = 0
    turns: int = 0
    sources: set = field(default_factory=set)


@dataclass
class Report:
    key: str = ''
    name: str = ''
    synced: str = ''
    warning: str = ''
    days: dict = field(default_factory=dict)
    loose: list = field(default_factory=list)
    books: list = field(default_factory=list)

    @property
    def shelf(self):
        return [r for r in self.books if r['present']]

    @property
    def history(self):
        return sorted([r for r in self.books if not r['present']] + self.loose,
                      key=lambda r: -r['ms'])

    @property
    def total(self):
        return sum(b['ms'] for b in self.books + self.loose)


def longest_streak(dates):
    longest = run = 0
    last = None
    for day in sorted(dates):
        run = run+1 if last and day-last == timedelta(days=1) else 1
        longest = max(longest, run)
        last = day
    return longest


def build_days(events, turns):
    days = {}
    for value, source in events:
        days.setdefault(date.fromisoformat(value), Day()).sources.add(source)
    previous = session = None
    for stamp, sid in turns:  # chronological, one row per timestamp
        current = datetime.fromtimestamp(stamp/1000)
        day = days.setdefault(current.date(), Day())
        day.turns += 1
        if previous is not None and sid and sid == session and 0 < stamp-previous <= MAX_GAP:
            start = datetime.fromtimestamp(previous/1000)
            if start.date() == current.date():
                day.ms += stamp-previous
            else:
                midnight = int(datetime.combine(current.date(), datetime.min.time()).timestamp()*1000)
                days[start.date()].ms += midnight-previous
                day.ms += stamp-midnight
        previous, session = stamp, sid
    return days


@contextmanager
def archive():
    storage.DATA.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(storage.DATA/'reading.sqlite3', timeout=8)) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS devices(
                key TEXT PRIMARY KEY, name TEXT, synced TEXT, warning TEXT);
            CREATE TABLE IF NOT EXISTS counters(
                device TEXT, book TEXT, stem TEXT, title TEXT, format TEXT, ms INTEGER, words INTEGER,
                last_day TEXT, present INTEGER, PRIMARY KEY(device,book));
            CREATE TABLE IF NOT EXISTS residual(
                device TEXT, file TEXT, book TEXT, title TEXT, format TEXT, ms INTEGER,
                words INTEGER, last_day TEXT, PRIMARY KEY(device,file));
            CREATE TABLE IF NOT EXISTS links(
                device TEXT, file TEXT, book TEXT, PRIMARY KEY(device,file));
            CREATE TABLE IF NOT EXISTS book_days(
                device TEXT, file TEXT, day TEXT, PRIMARY KEY(device,file,day));
            CREATE TABLE IF NOT EXISTS activity(
                device TEXT, day TEXT, source TEXT, PRIMARY KEY(device,day,source));
            CREATE TABLE IF NOT EXISTS turns(
                device TEXT, stamp INTEGER, session TEXT, PRIMARY KEY(device,stamp));
        """)
        with db:
            yield db


def book_id(path):
    return hashlib.sha256(path.encode()).hexdigest()


def merge(key, name, snap):
    synced = datetime.now().isoformat(timespec='seconds')
    with archive() as db:
        db.execute('INSERT OR REPLACE INTO devices VALUES(?,?,?,?)',
                   (key, name, synced, ' · '.join(sorted(snap.warnings))))
        if snap.complete:
            db.execute('UPDATE counters SET present=0 WHERE device=?', (key,))
        db.executemany('UPDATE counters SET present=1 WHERE device=? AND book=?',
                       ((key,book_id(path)) for path in snap.books))
        # Values are cumulative. Preserve the high water mark after cache resets.
        db.executemany("""
            INSERT INTO counters VALUES(?,?,?,?,?,?,?,?,1)
            ON CONFLICT(device,book) DO UPDATE SET
              words=CASE WHEN excluded.ms >= ms THEN excluded.words ELSE words END,
              ms=max(ms,excluded.ms), last_day=max(last_day,excluded.last_day), present=1
        """, ((key,book_id(path),book_id(path.rsplit('.',1)[0]),snap.books[path],path.rsplit('.',1)[-1].upper(),ms,words,day)
               for path,(ms,words,day) in snap.timers.items()))
        db.executemany("""
            INSERT INTO residual VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(device,file) DO UPDATE SET
              words=CASE WHEN excluded.ms >= ms THEN excluded.words ELSE words END,
              ms=max(ms,excluded.ms), last_day=max(last_day,excluded.last_day)
        """, ((key,book_id(name),book_id(primary.rsplit('.',1)[0]),title,primary.rsplit('.',1)[1].upper(),ms,words,day)
               for name,(primary,title,ms,words,day) in snap.loose.items()))
        db.executemany('INSERT OR REPLACE INTO links VALUES(?,?,?)',
                       ((key,book_id(file),book_id(path)) for file,path in snap.links.items()))
        db.executemany('INSERT OR IGNORE INTO book_days VALUES(?,?,?)',
                       ((key,book_id(file),day) for file,day in snap.dates))
        # A book may be removed between syncs, leaving a newer counter in the same file.
        for rec in db.execute("""
            SELECT l.book,r.ms,r.words,r.last_day FROM residual r JOIN links l
              ON r.device=l.device AND r.file=l.file WHERE r.device=?""",(key,)):
            db.execute("""UPDATE counters SET ms=?,words=?,last_day=max(last_day,?)
                          WHERE device=? AND book=? AND ms<?""",
                       (rec['ms'],rec['words'],rec['last_day'],key,rec['book'],rec['ms']))
        db.executemany('INSERT OR IGNORE INTO activity VALUES(?,?,?)',
                       ((key,day,source) for day,source in snap.activity))
        db.executemany('INSERT OR IGNORE INTO turns VALUES(?,?,?)',
                       ((key,stamp,sid) for stamp,sid in snap.turns.items()))


def devices():
    if not (storage.DATA/'reading.sqlite3').exists():
        return []
    with archive() as db:
        return [(r['key'],r['name']) for r in db.execute('SELECT * FROM devices ORDER BY synced DESC')]


def report(key):
    with archive() as db:
        row = db.execute('SELECT * FROM devices WHERE key=?', (key,)).fetchone()
        if not row:
            return Report()
        result = Report(**dict(row))
        result.days = build_days(
            db.execute('SELECT day,source FROM activity WHERE device=?', (key,)),
            db.execute('SELECT stamp,session FROM turns WHERE device=? ORDER BY stamp', (key,)))
        result.books = [dict(r) for r in db.execute(
            'SELECT * FROM counters WHERE device=? ORDER BY ms DESC,title', (key,))]
        result.loose = [dict(r) for r in db.execute("""
            SELECT * FROM residual r WHERE device=? AND NOT EXISTS
            (SELECT 1 FROM links l WHERE l.device=r.device AND l.file=r.file)
            ORDER BY ms DESC,title""",(key,))]
        dates = {}
        for file,day,book in db.execute('''SELECT d.file,d.day,l.book FROM book_days d
                LEFT JOIN links l ON d.device=l.device AND d.file=l.file WHERE d.device=?''',(key,)):
            dates.setdefault(book or file, set()).add(day)
        for rec in result.books+result.loose:
            rec['dates'] = sorted(dates.get(rec.get('file',rec['book']),set()))
        # A copied timer can survive alongside a different format of the same book.
        # Prefer an in-library record when the counters and recorded dates agree.
        seen = set()
        def distinct(rec):
            stem = rec.get('stem', rec['book'])
            signature = (stem, rec['ms'], rec['words'], tuple(rec['dates']))
            if not rec['words'] or not rec['dates']:
                return True
            if signature in seen:
                return False
            seen.add(signature)
            return True

        retained = {r['book'] for r in sorted(result.books, key=lambda r: -r['present'])
                    if distinct(r)}
        result.books = [r for r in result.books if r['book'] in retained]
        result.loose = [r for r in result.loose if distinct(r)]
        return result


def sync(device, progress=lambda _: None):
    key = fingerprint(device)
    snap = collect(device, progress)
    merge(key, device.name, snap)
    return report(key)
