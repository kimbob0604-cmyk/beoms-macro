"""KIS 토큰: 적어 둔 만료가 아니라 토큰 안의 실제 만료를 본다.  python3 -m unittest tests.test_kis_token"""
import base64
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import collect_deriv as cd


def jwt(exp):
    return 'h.' + base64.urlsafe_b64encode(json.dumps({'exp': exp}).encode()).decode().rstrip('=') + '.s'


class Fake:
    calls = 0

    def post(self, *a, **k):
        self.calls += 1
        return self

    def json(self):
        return {'access_token': 'new', 'expires_in': 86400}


class TokenExpiry(unittest.TestCase):
    def run_with(self, tok, expires):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'a' / 'macro'
            (root / '.cache').mkdir(parents=True)
            (root / '.cache' / 'kis_token.json').write_text(json.dumps({'token': tok, 'expires': expires}), encoding='utf-8')
            db = Path(d) / 'x.db'
            s = Fake()
            with mock.patch.object(cd.config, 'ROOT', root), mock.patch.object(cd.config, 'DASH', Path(d) / 'a' / 'dash'), \
                    mock.patch.object(cd.config, 'key', lambda k: 'x'), mock.patch.object(cd.store, 'connect', lambda: closing(sqlite3.connect(db))):
                return cd.kis_token(s), s.calls

    def test_dead_token_is_replaced(self):
        self.assertEqual(self.run_with(jwt(time.time() - 60), time.time() + 8000), ('new', 1))

    def test_live_token_is_reused(self):
        t = jwt(time.time() + 7200)
        self.assertEqual(self.run_with(t, time.time() + 8000), (t, 0))
        self.assertEqual(self.run_with('opaque', time.time() + 8000), ('opaque', 0))


if __name__ == '__main__':
    unittest.main()
