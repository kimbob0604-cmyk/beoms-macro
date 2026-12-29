"""DB 사본 주고받기(sync.py): 올리다 끊겨도 앞 세대가 남고, 새 사본이 깨졌으면 앞 세대로 받는지. GitHub 는 부르지 않고 가짜 릴리스로 시험한다."""
import contextlib
import io
import shutil
import sqlite3
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import config
import sync


class FakeRelease:
    """gh release view/create/upload/download/delete-asset 을 폴더 하나로 흉내 낸다"""

    def __init__(self, root):
        self.dir = Path(root) / 'release'
        self.fail_upload = None          # 이 글자가 이름에 든 파일은 올리다 실패한다
        self.calls = []

    def __call__(self, *args, **kw):
        self.calls.append(args)
        R = lambda rc=0, out='', err='': types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)
        cmd = args[1]
        if cmd == 'create':
            self.dir.mkdir(parents=True)
            return R()
        if not self.dir.exists():
            return R(1, err='release not found')
        if cmd == 'view':
            return R(out='\n'.join(sorted(p.name for p in self.dir.iterdir())) + '\n' if '--json' in args else '')
        if cmd == 'upload':
            for f in [a for a in args[3:] if not a.startswith('--')]:
                dst = self.dir / Path(f).name
                if dst.exists():
                    if '--clobber' not in args:
                        return R(1, err='asset exists')
                    dst.unlink()                         # 실제 gh 도 지우고 올린다
                if self.fail_upload and self.fail_upload in dst.name:
                    return R(1, err='upload failed')
                shutil.copy(f, dst)
            return R()
        if cmd == 'download':
            name, out = args[args.index('-p') + 1], Path(args[args.index('-D') + 1])
            if not (self.dir / name).exists():
                return R(1, err='no assets match')
            shutil.copy(self.dir / name, out / name)
            return R()
        if cmd == 'delete-asset':
            (self.dir / args[3]).unlink()
            return R()
        raise AssertionError(args)


class Sync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.gh = FakeRelease(root)
        self.clock = [1_800_000_000]
        for p in (mock.patch.object(config, 'DB', root / 'db' / 'macro.db'), mock.patch.object(sync, 'STAMP', root / 'db' / 'sync.json'),
                  mock.patch.object(sync, 'gh', self.gh), mock.patch.object(sync, 'password', lambda: 'test-pass'), mock.patch.object(sync, 'ITER', 10),
                  mock.patch.object(sync.time, 'time', lambda: self.clock[0])):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        (root / 'db').mkdir()

    def write(self, value):
        c = sqlite3.connect(config.DB)
        c.execute('CREATE TABLE IF NOT EXISTS t (v TEXT)')
        c.execute('DELETE FROM t')
        c.execute('INSERT INTO t VALUES (?)', (value,))
        c.commit()
        c.close()

    def read(self):
        c = sqlite3.connect(config.DB)
        try:
            return c.execute('SELECT v FROM t').fetchone()[0]
        finally:
            c.close()

    def run_(self, fn, *a):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = fn(*a)
        return rc, out.getvalue()

    def push(self, value, step=1800):
        self.write(value)
        self.clock[0] += step
        return self.run_(sync.push)

    def forget(self):
        """다른 기계(다음 클라우드 실행)처럼: DB 와 받은 표시가 없다"""
        config.DB.unlink(missing_ok=True)
        sync.STAMP.unlink(missing_ok=True)

    def names(self):
        return sorted(p.name for p in self.gh.dir.iterdir())

    def test_push_then_pull_roundtrip(self):
        self.assertEqual(self.push('첫째')[0], 0)
        self.forget()
        self.assertEqual(self.run_(sync.pull)[0], 0)
        self.assertEqual(self.read(), '첫째')

    def test_failed_upload_keeps_previous_copy(self):
        self.push('첫째')
        before = self.names()
        self.write('둘째')
        self.clock[0] += 1800
        self.gh.fail_upload = 'macro-'
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            sync.push()
        self.assertEqual(self.names(), before)                       # 앞 세대와 meta.json 이 그대로다
        self.gh.fail_upload = None
        self.forget()
        self.assertEqual(self.run_(sync.pull)[0], 0)
        self.assertEqual(self.read(), '첫째')

    def test_meta_lost_still_pulls_newest(self):
        self.push('첫째')
        self.push('둘째')
        (self.gh.dir / sync.META).unlink()                           # meta.json 을 지우고 못 올린 경우
        self.forget()
        self.assertEqual(self.run_(sync.pull)[0], 0)
        self.assertEqual(self.read(), '둘째')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sync.remote_meta()['at'], self.clock[0])  # 건너뛰기 판단(fresh)이 쓰는 시각도 첨부 이름에서 나온다

    def test_corrupt_newest_falls_back_to_previous(self):
        self.push('첫째')
        self.push('둘째')
        newest = sync.generations(self.names())[-1][1]
        (self.gh.dir / newest).write_bytes(b'BMD1' + b'\0' * 64)      # 올라가다 깨진 파일
        self.forget()
        rc, out = self.run_(sync.pull)
        self.assertEqual(rc, 0)
        self.assertEqual(self.read(), '첫째')
        self.assertIn('앞 세대', out)

    def test_legacy_single_asset_is_read_and_later_removed(self):
        self.write('옛것')
        blob, size = sync.pack('test-pass')
        self.gh.dir.mkdir(parents=True)
        (self.gh.dir / sync.ASSET).write_bytes(blob)
        (self.gh.dir / sync.META).write_text('{"at": %d, "by": "cloud", "db": %d, "size": %d, "sha": "%s"}' % (self.clock[0], size, len(blob), __import__('hashlib').sha256(blob).hexdigest()))
        self.forget()
        self.assertEqual(self.run_(sync.pull)[0], 0)
        self.assertEqual(self.read(), '옛것')
        self.push('새것 1')
        self.push('새것 2')
        self.assertIn(sync.ASSET, self.names())                      # 새 세대가 세 번 올라가기 전에는 옛 사본을 둔다
        self.push('새것 3')
        self.assertNotIn(sync.ASSET, self.names())

    def test_prune_keeps_recent_and_one_per_day(self):
        for i in range(60):                                          # 6시간마다 60번 = 15일
            self.push(f'v{i}', step=6 * 3600)
        gens = sync.generations(self.names())
        self.assertEqual(gens[-1][0], self.clock[0])
        self.assertLessEqual(len(gens), sync.KEEP_RECENT + sync.KEEP_DAYS + 1)
        self.assertGreaterEqual(len(gens), sync.KEEP_DAYS)
        self.assertGreaterEqual(self.clock[0] - gens[0][0], 6 * 86400)   # 엿새 넘게 전 것까지 남아 있다
        self.assertLessEqual(self.clock[0] - gens[0][0], sync.KEEP_DAYS * 86400)
        self.forget()
        self.run_(sync.pull)
        self.assertEqual(self.read(), 'v59')

    def test_pull_skips_when_already_latest(self):
        self.push('첫째')
        rc, out = self.run_(sync.pull)
        self.assertEqual(rc, 0)
        self.assertIn('이미 최신', out)


if __name__ == '__main__':
    unittest.main()
