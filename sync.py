"""macro.db 를 실행 사이에 이어 준다: 저장소 릴리스(macrodb)에 압축·암호화한 사본을 올리고, 다음 실행이 받아 쓴다.

하루씩 쌓는 값(풋콜·옵션·선물 수급·받은 날 표시)은 DB 에만 있어서, 클라우드(GitHub Actions)는 매번 받기 → 수집 → 빌드 → 올리기 순서로 돈다.
암호(MACRO_DB_PASS) 없이는 열 수 없다.

세대 보관(2026-12-30): 예전에는 첨부 하나(macro.db.xz.enc)를 지우고 다시 올렸다. 올리다 끊기면 원본이 사라진다.
지금은 올릴 때마다 새 이름(macro-<시각>.db.xz.enc)으로 올리고, 다 올라간 뒤에 오래된 것을 지운다. 남기는 것은 최근 3개와 최근 7일의 하루 마지막 것.
받을 때는 가장 새것부터 열어 보고, 깨졌으면 그 앞 세대로 내려간다. meta.json 은 참고용이고(누가 올렸나, 해시), 없어도 첨부 목록만으로 돈다.

  python3 sync.py push            # 지금 DB 를 올린다 (맥에서 처음 한 번, 그 뒤로는 클라우드가)
  python3 sync.py pull [--force]  # 올라가 있는 DB 를 받아 db/macro.db 로 (맥에서 로컬 화면을 최신으로 볼 때). 로컬이 더 새로우면 --force 없이는 안 받는다
  python3 sync.py fresh 100       # 마지막으로 올린 지 100분 안이면 skip=true (예약이 겹쳐 돌 때 건너뛰기용)
  python3 sync.py status
"""
import hashlib
import json
import lzma
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import config

TAG, ASSET, META = 'macrodb', 'macro.db.xz.enc', 'meta.json'      # ASSET 은 세대 보관 전의 옛 이름(남아 있으면 마지막 후보로 쓴다)
GEN = re.compile(r'^macro-(\d+)\.db\.xz\.enc$')
KEEP_RECENT, KEEP_DAYS = 3, 7
STAMP = config.DB.parent / 'sync.json'
ITER, MAGIC = 200_000, b'BMD1'


def slug():
    if os.environ.get('GITHUB_REPOSITORY'):
        return os.environ['GITHUB_REPOSITORY']
    url = subprocess.run(['git', 'remote', 'get-url', 'origin'], cwd=config.ROOT, capture_output=True, text=True).stdout.strip()
    if not url:
        raise SystemExit('sync: 저장소(origin)가 아직 없다')
    return url.split('github.com')[-1].lstrip(':/').removesuffix('.git')


def gh(*args, **kw):
    return subprocess.run(['gh', *args, '-R', slug()], capture_output=True, text=True, **kw)


def _key(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, ITER, 32)


def seal(pw, data):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return MAGIC + salt + nonce + AESGCM(_key(pw, salt)).encrypt(nonce, data, MAGIC)


def unseal(pw, blob):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if blob[:4] != MAGIC:
        raise ValueError('사본 형식이 다르다')
    return AESGCM(_key(pw, blob[4:20])).decrypt(blob[20:32], blob[32:], MAGIC)


def password():
    pw = config.key('MACRO_DB_PASS')
    if not pw:
        raise SystemExit('sync: MACRO_DB_PASS 가 없다 (이 폴더 .env 또는 저장소 비밀값)')
    return pw


def assets():
    """릴리스에 붙은 파일 이름들. 릴리스가 없으면 빈 목록"""
    r = gh('release', 'view', TAG, '--json', 'assets', '-q', '.assets[].name')
    return r.stdout.split() if r.returncode == 0 else []


def generations(names):
    """[(올린 시각, 이름)] 오래된 것부터"""
    return sorted((int(m.group(1)), n) for n in names for m in [GEN.match(n)] if m)


def keep(gens, now=None):
    """남길 세대 이름: 최근 KEEP_RECENT 개 + 최근 KEEP_DAYS 일의 하루 마지막 것"""
    now = now or time.time()
    out = {n for _, n in gens[-KEEP_RECENT:]}
    last = {}
    for at, n in gens:
        if now - at <= KEEP_DAYS * 86400:
            last[time.strftime('%Y-%m-%d', time.gmtime(at + 9 * 3600))] = n      # 한국 날짜 기준
    return out | set(last.values())


def remote_meta(names=None):
    """가장 새 사본의 정보 {at, by, asset, sha, …}. 올라간 것이 없으면 None"""
    names = assets() if names is None else names
    meta = None
    if META in names:
        with tempfile.TemporaryDirectory() as tmp:
            r = gh('release', 'download', TAG, '-p', META, '-D', tmp, '--clobber')
            p = Path(tmp) / META
            try:
                meta = json.loads(p.read_text()) if r.returncode == 0 and p.exists() else None
            except ValueError:
                meta = None
    gens = generations(names)
    if gens:
        at, name = gens[-1]
        if meta and meta.get('asset') == name:
            return meta
        return {'at': at, 'by': '?', 'asset': name, 'sha': None, 'size': None}      # meta.json 이 없거나 앞 세대 것: 첨부 이름으로 안다
    if meta and ASSET in names:
        return {**meta, 'asset': ASSET}                                             # 세대 보관 전에 올린 것
    return None


def pack(pw):
    """지금 DB 의 일관된 사본 → 압축 → 암호화. (암호문, 원본 크기)"""
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / 'snap.db'
        src, dst = sqlite3.connect(str(config.DB), timeout=120), sqlite3.connect(str(snap))
        src.backup(dst)                     # 다른 프로세스가 쓰는 중이어도 일관된 사본
        dst.execute('VACUUM')
        dst.close()
        src.close()
        raw = snap.read_bytes()
    return seal(pw, lzma.compress(raw, preset=3)), len(raw)


def push():
    pw = password()
    t0 = time.time()
    blob, size = pack(pw)
    name = f'macro-{int(time.time())}.db.xz.enc'
    meta = {'at': int(time.time()), 'by': 'cloud' if os.environ.get('GITHUB_ACTIONS') else 'mac', 'db': size, 'size': len(blob), 'sha': hashlib.sha256(blob).hexdigest(), 'asset': name}
    with tempfile.TemporaryDirectory() as tmp:
        a, m = Path(tmp) / name, Path(tmp) / META
        a.write_bytes(blob)
        m.write_text(json.dumps(meta))
        if gh('release', 'view', TAG).returncode != 0:
            r = gh('release', 'create', TAG, '--prerelease', '--title', 'DB 사본 (암호화)', '--notes', '수집 실행 사이에 이어 쓰는 DB 사본입니다. 암호화되어 있어 열 수 없습니다. 최근 몇 세대만 남기고 지웁니다.')
            if r.returncode != 0:
                raise SystemExit(f'sync: 릴리스 만들기 실패 — {r.stderr.strip()[:200]}')
        r = gh('release', 'upload', TAG, str(a), timeout=1800)       # 새 이름이라 앞 세대를 건드리지 않는다. 여기서 끊겨도 앞 것이 그대로 남는다
        if r.returncode != 0:
            raise SystemExit(f'sync: 올리기 실패 — {r.stderr.strip()[:200]}')
        r = gh('release', 'upload', TAG, '--clobber', str(m), timeout=300)
        if r.returncode != 0:
            print(f'sync push: meta.json 올리기 실패(첨부 목록으로 대신 안다) — {r.stderr.strip()[:120]}')
    STAMP.write_text(json.dumps(meta))
    dropped = prune()
    print(f'sync push: DB {size / 1e6:.0f}MB → {len(blob) / 1e6:.0f}MB, {time.time() - t0:.0f}초' + (f', 옛 세대 {dropped}개 지움' if dropped else ''))
    return 0


def prune():
    """새 사본이 올라간 뒤에만 부른다. 남길 세대 밖의 것을 지운다(실패해도 다음 실행이 다시 지운다). 지운 수"""
    names = assets()
    gens = generations(names)
    if not gens:
        return 0
    stay, n = keep(gens), 0
    drop = [name for _, name in gens if name not in stay]
    if ASSET in names and len(gens) >= KEEP_RECENT:      # 옛 이름의 사본은 새 세대가 세 번 올라간 뒤에 지운다
        drop.append(ASSET)
    for name in drop:
        if gh('release', 'delete-asset', TAG, name, '-y').returncode == 0:
            n += 1
    return n


def _open(pw, name, sha=None):
    """첨부 하나를 받아 연다. 원본 DB 바이트"""
    with tempfile.TemporaryDirectory() as tmp:
        r = gh('release', 'download', TAG, '-p', name, '-D', tmp, '--clobber', timeout=1800)
        if r.returncode != 0:
            raise RuntimeError(f'받기 실패 — {r.stderr.strip()[:200]}')
        blob = (Path(tmp) / name).read_bytes()
    if sha and hashlib.sha256(blob).hexdigest() != sha:
        raise RuntimeError('받은 파일이 깨졌다 (해시 불일치)')
    return lzma.decompress(unseal(pw, blob))


def pull(force=False):
    pw = password()
    names = assets()
    meta = remote_meta(names)
    if not meta:
        print('sync pull: 올라가 있는 DB 가 없다')
        return 1
    mine = json.loads(STAMP.read_text()) if STAMP.exists() else {}
    same = (mine.get('asset') == meta['asset']) if mine.get('asset') else (meta.get('sha') and mine.get('sha') == meta['sha'])
    if config.DB.exists() and same:
        print('sync pull: 이미 최신')
        return 0
    if config.DB.exists() and not force and config.DB.stat().st_mtime > meta['at'] + 60:
        print('sync pull: 로컬 DB 가 올라가 있는 것보다 새롭다 — 그대로 둔다 (덮어쓰려면 --force, 올리려면 push)')
        return 2
    # 가장 새것부터. 깨졌거나 못 받으면 앞 세대로 내려간다
    older = [{'at': at, 'by': '?', 'asset': n, 'sha': None} for at, n in reversed(generations(names)) if n != meta['asset']]
    if ASSET in names and meta['asset'] != ASSET:
        older.append({'at': 0, 'by': '?', 'asset': ASSET, 'sha': None})
    raw, why = None, []
    for cand in [meta, *older]:
        try:
            raw = _open(pw, cand['asset'], cand.get('sha'))
            meta = cand
            break
        except Exception as e:
            why.append(f'{cand["asset"]}: {type(e).__name__} {str(e)[:80]}')
            print(f'sync pull: {why[-1]} → 앞 세대를 본다')
    if raw is None:
        raise SystemExit(f'sync: 받을 수 있는 사본이 없다 — {"; ".join(why)[:300]}')
    config.DB.parent.mkdir(exist_ok=True)
    if config.DB.exists():
        config.DB.replace(config.DB.with_suffix('.db.bak'))        # 직전 것 하나는 남긴다
    config.DB.write_bytes(raw)
    STAMP.write_text(json.dumps(meta))
    when = time.strftime('%m-%d %H:%M', time.localtime(meta['at'])) if meta['at'] else '세대 보관 전'
    print(f'sync pull: {meta["by"]} 가 {when} 에 올린 DB {len(raw) / 1e6:.0f}MB 를 받았다' + (f' (새 사본 {len(why)}개가 깨져 앞 세대를 씀)' if why else ''))
    return 0


def fresh(minutes):
    """이번 실행을 건너뛸지. 준비가 덜 됐을 때(비밀값·첫 DB 가 없음)도 실패로 두지 않고 건너뛴다 — 예약이 헛돌며 실패 메일을 쏟지 않게."""
    missing = [k for k in ('MACRO_DB_PASS', 'MACRO_PASS') if not config.key(k)]
    meta = None if missing else remote_meta()
    age = None if not meta else (time.time() - meta['at']) / 60
    if missing:
        skip, why = True, f'비밀값이 아직 없다({", ".join(missing)}) → 건너뜀'
    elif meta is None:
        skip, why = True, '올라가 있는 DB 가 없다(맥에서 python3 sync.py push 를 먼저) → 건너뜀'
    else:
        skip = age < minutes and os.environ.get('MACRO_FORCE') != '1'
        why = f'마지막으로 올린 지 {age:.0f}분 → {"건너뜀" if skip else "실행"}'
    print(f'{"::notice::" if os.environ.get("GITHUB_ACTIONS") else ""}sync fresh: {why}')
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write(f'skip={"true" if skip else "false"}\n')
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if cmd == 'push':
        return push()
    if cmd == 'pull':
        return pull('--force' in sys.argv)
    if cmd == 'fresh':
        return fresh(float(sys.argv[2]) if len(sys.argv) > 2 else 100)
    names = assets()
    meta = remote_meta(names)
    size = f' · {meta["size"] / 1e6:.0f}MB' if meta and meta.get('size') else ''
    print('올라가 있는 DB:', '없음' if not meta else f'{meta["by"]} · {time.strftime("%Y-%m-%d %H:%M", time.localtime(meta["at"]))}{size} · 세대 {len(generations(names))}개')
    return 0


if __name__ == '__main__':
    sys.exit(main())
