#!/usr/bin/env python3
"""Owner-only moves of completed video downloads into Jellyfin."""
import json
import logging
import os
import re
from pathlib import Path
import secrets
import sqlite3
import stat
import sys
import threading
import time
import unicodedata
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DOWNLOADS = Path(os.getenv('IMPORT_DOWNLOADS', '/downloads'))
STATE = Path(os.getenv('IMPORT_STATE', '/state'))
ASSETS = Path(__file__).parent
USB_UUID = 'e440863e-34ce-4c29-b05a-c5dfda01a743'
AUDIO = {'.mp3', '.m4b', '.m4a', '.aac', '.flac', '.ogg', '.opus', '.wav', '.wma'}
VIDEO = {'.mkv', '.mp4', '.avi', '.mov', '.m4v', '.webm', '.ts', '.mpg', '.mpeg'}
SUPPORT = {'.srt', '.ass', '.ssa', '.vtt', '.sub', '.idx', '.sup', '.jpg', '.jpeg', '.png', '.webp', '.cue', '.txt', '.nfo', '.opf', '.json'}
lock = threading.Lock()

def database():
    db = sqlite3.connect(STATE / 'imports.sqlite')
    db.row_factory = sqlite3.Row
    return db

def initialize():
    STATE.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, source TEXT, '
                   'author TEXT, title TEXT, status TEXT, message TEXT, created REAL)')
        db.execute('CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY, '
                   'author TEXT, title TEXT, metadata TEXT, expires REAL)')
        db.execute("UPDATE jobs SET status='interrupted', message=? WHERE status='copying'",
                   ('Import interrupted. Check the library before retrying.',))

def storage_ready(library=None):
    if (DOWNLOADS / '.homelab-torrent-volume').read_text().strip() != USB_UUID:
        raise ValueError('The torrent USB is unavailable.')
    if library is not None and library.stat().st_dev in (STATE.stat().st_dev, DOWNLOADS.stat().st_dev):
        raise ValueError('Jellyfin libraries must be on the expected library drive.')
    if (DOWNLOADS / 'complete').is_symlink():
        raise ValueError('The completed download folder cannot be a symbolic link.')

def component(value):
    if not isinstance(value, str):
        raise ValueError('Enter a title.')
    value = value.strip()
    if (not value or value.startswith('.') or len(value) > 180
            or any(c in value for c in '/\\\x00') or any(ord(c) < 32 for c in value)):
        raise ValueError('Use a plain author or title without slashes.')
    return value

def source_files(source):
    if source.is_symlink():
        raise ValueError('Symbolic links cannot be imported.')
    paths = [source] if source.is_file() else sorted(source.rglob('*'))
    files = []
    for path in paths:
        if path.is_symlink():
            raise ValueError('Symbolic links cannot be imported.')
        info = path.stat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Only ordinary audio files can be imported.')
        if path.suffix.lower() in AUDIO | VIDEO | SUPPORT:
            files.append((path, info.st_size, info.st_mtime_ns))
    if not any(path.suffix.lower() in AUDIO | VIDEO for path, _, _ in files):
        raise ValueError('No supported audio or video files found. Extract archives first.')
    return files

def torrents():
    request = urllib.request.Request('http://127.0.0.1:8080/api/v2/torrents/info',
                                     headers={'Host': 'torrents.shelfgoblin.dev'})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)

def ensure_complete(source, current):
    for torrent in current:
        path = Path(torrent.get('content_path') or torrent.get('save_path') or '/invalid')
        if path == source or path.is_relative_to(source) or source.is_relative_to(path):
            state = torrent.get('state', '')
            if (torrent.get('progress', 0) < 1 or state.endswith('DL')
                    or state.startswith('checking') or state in ('error', 'missingFiles')):
                raise ValueError('This torrent is still downloading or being checked.')

def media_kind(source, files=None):
    files = files if files is not None else source_files(source)
    videos = [p for p, _, _ in files if p.suffix.lower() in VIDEO]
    if not videos:
        return 'audiobook'
    if any(p.suffix.lower() in AUDIO for p, _, _ in files):
        raise ValueError('Separate audio and video into individual completed-download folders.')
    return 'tv' if any(re.search(r'(?i)S\d{1,2}E\d{1,3}', p.stem) for p in videos) else 'movie'


def media_year(source):
    if media_kind(source) == 'audiobook':
        return None
    from video_import import release_match
    match = release_match(source.name)
    return int(match[1]) if match else None


def media_name(source):
    if media_kind(source) != 'audiobook':
        from video_import import guess
        return guess(source, source_files(source))[1]
    return source.stem if source.is_file() else source.name


def identity_text(value, title=False):
    if not isinstance(value, str):
        return ''
    if title:
        # Edition filenames often append a series position; retain actual title numbers.
        value = re.sub(r'\s*[\[(]book\s+0*\d+[\])]\s*$', '', value, flags=re.I)
    return ''.join(c for c in unicodedata.normalize('NFKC', value).casefold() if c.isalnum())


def existing_video(source, metadata=None):
    if media_kind(source) not in ('movie', 'tv'):
        return None
    from video_import import existing
    return existing(sys.modules[__name__], source, metadata)


def catalog():
    storage_ready()
    current = torrents()  # Fail closed if completion cannot be checked.
    with database() as db:
        imported = {row['source'] for row in db.execute(
            "SELECT DISTINCT source FROM jobs WHERE status IN ('done','cleanup_required')")}
    result = []
    for source in sorted((DOWNLOADS / 'complete').iterdir()):
        if source.name.startswith('.') or source.name in imported:
            continue
        try:
            ensure_complete(source, current)
            files = source_files(source)
            kind = media_kind(source, files)
            if kind == 'audiobook':
                continue
            try:
                duplicate = existing_video(source)
            except Exception as error:
                logging.warning('Jellyfin duplicate lookup deferred (%s)', type(error).__name__)
                duplicate = None
            if duplicate:
                continue
        except ValueError:
            continue
        result.append({'source': source.name, 'title': media_name(source),
                       'bytes': sum(size for _, size, _ in files), 'kind': kind,
                       'year': media_year(source)})
    return result

def update_job(job, status, message):
    with database() as db:
        db.execute('UPDATE jobs SET status=?, message=? WHERE id=?', (status, message, job))

def metadata_search(payload):
    if payload.get('kind') not in ('movie', 'tv'):
        raise ValueError('Choose a movie or TV episode.')
    from video_import import search
    return search(sys.modules[__name__], payload)


def reviewed_metadata(payload, author, title):
    if payload.get('manual') is True:
        year = int(payload['year']) if payload.get('year') else None
        if year is not None and not 1800 <= year <= 2200:
            raise ValueError('Enter a valid release year.')
        return {'kind': payload.get('kind'), 'title': title, 'year': year, 'provider_ids': {}, 'authors': []}
    with database() as db:
        review = db.execute('SELECT * FROM reviews WHERE id=? AND expires>?',
                            (payload.get('review', ''), time.time())).fetchone()
    if not review or (review['author'], review['title']) != (author, title):
        raise ValueError('Review a Jellyfin match or confirm the metadata manually.')
    return json.loads(review['metadata'])

def start_job(payload):
    source_name = payload.get('source')
    available = {item['source'] for item in catalog()}
    if source_name not in available:
        raise ValueError('Choose a completed movie or TV episode from the list.')
    source = DOWNLOADS / 'complete' / source_name
    kind = media_kind(source)
    if kind not in ('movie', 'tv'):
        raise ValueError('Choose a completed movie or TV episode from the list.')
    author = 'Movie' if kind == 'movie' else 'TV series'
    title = component(payload.get('title'))
    metadata = reviewed_metadata(payload, author, title)
    if metadata.get('kind') != kind:
        raise ValueError('Review metadata for the detected media type.')
    approval_id = payload.get('approval_id')
    if approval_id:
        from discord_approval import manual_job
        manual_job(sys.modules[__name__], approval_id, source_name)
    if not lock.acquire(blocking=False):
        raise ValueError('An import is already running. Wait for it to finish.')
    job = secrets.token_hex(16)
    try:
        duplicate = existing_video(DOWNLOADS / 'complete' / source_name, metadata)
        if duplicate:
            raise ValueError('Already in the Jellyfin library: ' + duplicate)
        with database() as db:
            db.execute('INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (job, source_name, author, title, 'copying', 'Preparing media transfer…', time.time()))
        if approval_id:
            manual_job(sys.modules[__name__], approval_id, source_name, job)
        from video_import import run_job as run_video_job
        threading.Thread(target=run_video_job, args=(sys.modules[__name__], job, source, metadata),
                         daemon=True).start()
    except Exception:
        lock.release()
        raise
    return {'id': job}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, data, kind='application/json'):
        body = json.dumps(data).encode() if kind == 'application/json' else data
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        return bool(self.headers.get('X-Authentik-Email')) and 'torrent-users' in (
            self.headers.get('X-Authentik-Groups', '').split('|'))

    def do_GET(self):
        if self.path == '/health':
            self.send(200, {'ok': True})
            return
        if not self.authorized():
            self.send(403, {'error': 'Sign in with your approved account.'})
            return
        try:
            if self.path == '/imports/api/downloads':
                self.send(200, catalog())
            elif self.path == '/imports/api/jobs':
                with database() as db:
                    rows = db.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 20').fetchall()
                self.send(200, [dict(row) for row in rows])
            elif self.path == '/imports/api/reviews' or self.path.startswith('/imports/api/reviews/'):
                from discord_approval import reviews
                key = self.path.removeprefix('/imports/api/reviews/') if self.path.startswith('/imports/api/reviews/') else None
                self.send(200, reviews(sys.modules[__name__], key))
            elif urllib.parse.urlsplit(self.path).path in (
                    '/imports/', '/imports/app.js', '/imports/style.css',
                    '/imports/reviews/', '/imports/reviews.js'):
                filename = {'/imports/': 'import.html', '/imports/app.js': 'import.js',
                            '/imports/style.css': 'import.css', '/imports/reviews/': 'reviews.html',
                            '/imports/reviews.js': 'reviews.js'}[urllib.parse.urlsplit(self.path).path]
                kind = {'import.html': 'text/html; charset=utf-8', 'import.js': 'text/javascript',
                        'import.css': 'text/css', 'reviews.html': 'text/html; charset=utf-8',
                        'reviews.js': 'text/javascript'}[filename]
                self.send(200, (ASSETS / filename).read_bytes(), kind)
            else:
                self.send(404, {'error': 'Not found'})
        except Exception as error:
            self.send(503, {'error': str(error) if isinstance(error, ValueError)
                           else 'Downloads or library storage are unavailable.'})

    def do_POST(self):
        if not self.authorized():
            self.send(403, {'error': 'Sign in with your approved account.'})
            return
        if (self.path not in ('/imports/api/import', '/imports/api/metadata', '/imports/api/finish-move') or
                self.headers.get('Origin') != 'https://torrents.shelfgoblin.dev' or
                self.headers.get('Content-Type') != 'application/json'):
            self.send(403, {'error': 'Invalid import request.'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length < 8192:
                raise ValueError('Invalid request size.')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('Invalid import request.')
            if self.path == '/imports/api/finish-move':
                from video_import import finish_move
                if not lock.acquire(blocking=False):
                    raise ValueError('An import is already running.')
                try:
                    finish_move(sys.modules[__name__], payload.get('job'))
                    self.send(200, {'ok': True})
                finally:
                    lock.release()
            elif self.path == '/imports/api/metadata':
                self.send(200, metadata_search(payload))
            else:
                self.send(202, start_job(payload))
        except (ValueError, TypeError) as error:
            self.send(400, {'error': str(error)})
        except Exception:
            self.send(503, {'error': 'Downloads or library storage are unavailable.'})

if __name__ == '__main__':
    os.umask(0o027)
    initialize()
    from discord_approval import run as run_discord_approval
    threading.Thread(target=run_discord_approval, args=(sys.modules[__name__],),
                     daemon=True).start()
    ThreadingHTTPServer(('127.0.0.1', 8092), Handler).serve_forever()
