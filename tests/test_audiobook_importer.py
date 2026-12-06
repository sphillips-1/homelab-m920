"""Verify that retired audiobook operations stay unavailable and import routes require authorization."""
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import urllib.request
import urllib.error
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('importer', ROOT / 'services/qbittorrent-m920/importer.py')
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'complete' / 'Book'
        self.source.mkdir(parents=True)
        (self.source / 'track.mp3').write_bytes(b'audio fixture')
        (self.source / 'cover.jpg').write_bytes(b'cover fixture')
        (self.source / 'unrelated.exe').write_bytes(b'do not copy')
        for name, value in [('DOWNLOADS', self.root), ('STATE', self.root / 'state'),
                            ('storage_ready', lambda: None), ('torrents', lambda: [])]:
            p = patch.object(app, name, value)
            p.start()
            self.addCleanup(p.stop)
        app.initialize()

    def test_completed_audiobook_cannot_be_listed_or_imported(self):
        with patch.object(app, 'storage_ready'), patch.object(app, 'torrents', return_value=[]):
            self.assertEqual(app.catalog(), [])
            with self.assertRaisesRegex(ValueError, 'movie or TV episode'):
                app.start_job({'source': 'Book', 'kind': 'audiobook', 'title': 'Title', 'manual': True})

    def test_http_requires_verified_identity_and_same_origin(self):
        server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        for path, headers, body in [
            ('/imports/api/downloads', {}, None),
            ('/imports/api/import', {'X-Authentik-Email': 'owner@example.invalid',
                                    'X-Authentik-Groups': 'torrent-users',
                                    'Content-Type': 'application/json',
                                    'Origin': 'https://evil.example.invalid'}, b'{}'),
            ('/imports/api/import', {'X-Authentik-Email': 'reader@example.invalid',
                                    'X-Authentik-Groups': 'books-users'}, b'{}'),
        ]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(urllib.request.Request(base + path, data=body,
                                                             headers=headers))
            self.assertEqual(error.exception.code, 403)

    def test_metadata_review_is_required_and_cannot_be_reused_with_edits(self):
        with self.assertRaises(ValueError):
            app.reviewed_metadata({}, 'Movie', 'Title')
        with app.database() as db:
            db.execute('INSERT INTO reviews VALUES (?, ?, ?, ?, ?)',
                       ('match', 'Movie', 'Title', json.dumps({'title': 'Title'}), 9999999999))
        self.assertEqual(app.reviewed_metadata({'review': 'match'}, 'Movie', 'Title'),
                         {'title': 'Title'})
        with self.assertRaises(ValueError):
            app.reviewed_metadata({'review': 'match'}, 'Movie', 'Different title')
        self.assertEqual(app.reviewed_metadata({'manual': True, 'kind': 'movie', 'year': '2024'}, 'Movie', 'Title'),
                         {'kind': 'movie', 'title': 'Title', 'year': 2024, 'provider_ids': {}, 'authors': []})

    def test_audiobook_metadata_search_is_unavailable(self):
        with patch.object(urllib.request, 'urlopen') as fetch:
            with self.assertRaisesRegex(ValueError, 'movie or TV episode'):
                app.metadata_search({'kind': 'audiobook', 'author': 'Author', 'title': 'Title'})
            fetch.assert_not_called()

if __name__ == '__main__':
    unittest.main(verbosity=2)
