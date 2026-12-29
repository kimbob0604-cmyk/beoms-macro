"""한국 금리(ECOS)·신용잔고·예탁금·반대매매(금융투자협회) + 중국 신용잔고(이스트머니 공개 자료) → macro.db.
python3 collect_kr.py [--full]   처음(또는 --full)은 2010년부터, 그 뒤는 최근 60일.
python3 collect_kr.py --kofia-export   (맥 전용) 금투협 최근 60일을 받아 logs/kofia.json 으로 — mac_kofia.sh 가 저장소 inputs/kofia.json 으로 올린다

금투협(freesis)은 2026-11-27 낮부터 GitHub 서버 접속을 막는다(30분마다 부른 뒤). 그래서
  ① 저장소 inputs/kofia.json(맥이 하루 네 번 올림)이 DB 보다 새로우면 먼저 그것으로 채우고
  ② 직접 부르기는 3시간에 한 번만, 연결 대기 15초로 시도한다(막힌 동안 매번 기다리지 않게, 풀리면 다시 직접 받게).
"""
import json
import os
import sys
from datetime import date, datetime, timedelta

import requests

import config
import store

UA = {'User-Agent': 'Mozilla/5.0', 'Content-Type': 'application/json'}
ECOS_ITEMS = {'국고채(3년)': ('ktb3y', '국고채 3년'), '국고채(10년)': ('ktb10y', '국고채 10년'), '회사채(3년, AA-)': ('corp_aa', '회사채 3년 AA-'),
              '회사채(3년, BBB-)': ('corp_bbb', '회사채 3년 BBB-'), 'CD(91일)': ('cd91', 'CD 91일'), '콜금리(1일, 전체거래)': ('call', '콜금리')}


def ecos(c, start):
    k = config.key('ECOS_KEY')
    if not k:
        return 0, 'ECOS 열쇠 없음'
    rows, s, e = {}, start.replace('-', ''), date.today().strftime('%Y%m%d')
    for page in range(0, 60):
        a, b = page * 10000 + 1, (page + 1) * 10000
        j = requests.get(f'https://ecos.bok.or.kr/api/StatisticSearch/{k}/json/kr/{a}/{b}/817Y002/D/{s}/{e}/', timeout=60).json()
        got = j.get('StatisticSearch', {}).get('row', [])
        for r in got:
            it = ECOS_ITEMS.get(r['ITEM_NAME1'])
            if it and r['DATA_VALUE'] not in (None, ''):
                t = r['TIME']
                rows.setdefault(it, []).append((f'{t[:4]}-{t[4:6]}-{t[6:]}', float(r['DATA_VALUE'])))
        if len(got) < 10000:
            break
    n = 0
    for (key, name), v in rows.items():
        n += store.put(c, f'kr:{key}', v, name=name, grp='한국 금리', unit='%', source='한국은행 ECOS', freq='매일', use='비중', diff=1, dec=3)
    c.commit()
    import pandas as pd
    g = lambda key: pd.Series(dict(store.get(c, f'kr:{key}')), dtype=float)
    for key, a, b, name in (('corp_spread', 'corp_aa', 'ktb3y', '회사채 AA- − 국고 3년'), ('bbb_spread', 'corp_bbb', 'ktb3y', '회사채 BBB- − 국고 3년'), ('ktb_curve', 'ktb10y', 'ktb3y', '국고 10년 − 3년')):
        x = pd.concat([g(a), g(b)], axis=1).dropna()
        if len(x):
            n += store.put(c, f'kr:{key}', list(((x.iloc[:, 0] - x.iloc[:, 1]) * 100).round(1).items()), name=name, grp='한국 금리', unit='bp', source='ECOS(계산)', freq='매일', use='비중', diff=1, dec=1)
    return n, ''


KOFIA_OBJ = {'credit': 'STATSCU0100000070BO', 'fund': 'STATSCU0100000060BO'}     # 신용공여 잔고 · 증시자금 추이
KOFIA_FILE = config.ROOT / 'inputs' / 'kofia.json'
KOFIA_OK_DAYS = 4        # 클라우드에서 직접 막혀도 자료가 이 날수 안이면 성공으로 둔다(금투협은 하루 늦게 나오고, 주말을 끼면 3~4일)
KOFIA_EVERY = 170          # 분: 직접 부르기 간격(클라우드)


def kofia(obj, start):
    body = {'dmSearch': {'tmpV40': '1000000', 'tmpV41': '1', 'tmpV1': 'D', 'tmpV45': start.replace('-', ''), 'tmpV46': date.today().strftime('%Y%m%d'), 'OBJ_NM': obj}}
    r = requests.post('https://freesis.kofia.or.kr/meta/getMetaDataList.do', json=body, headers=UA, timeout=(15, 60))
    r.raise_for_status()
    if 'json' not in r.headers.get('content-type', ''):      # 점검 때는 안내 HTML 을 준다
        raise RuntimeError('금투협 점검 중(안내 화면)' if '점검' in r.content.decode('utf-8', 'ignore') else f'JSON 아님 {r.headers.get("content-type")}')
    return r.json().get('ds1', [])


def kofia_rows(start):
    return {k: kofia(o, start) for k, o in KOFIA_OBJ.items()}


def credit(c, start, got=None):
    d = lambda x: f'{x[:4]}-{x[4:6]}-{x[6:]}'
    jo = lambda v: None if v is None else v / 1e6        # 백만원 → 조원
    n = 0
    got = got or kofia_rows(start)
    rows = got['credit']                                 # 신용공여 잔고
    for key, f, name in (('credit', 'TMPV2', '신용거래융자 잔고'), ('credit_kospi', 'TMPV3', '신용거래융자 — 유가증권'), ('credit_kosdaq', 'TMPV4', '신용거래융자 — 코스닥'), ('stock_loan', 'TMPV9', '예탁증권 담보융자')):
        n += store.put(c, f'kr:{key}', [(d(r['TMPV1']), jo(r[f])) for r in rows], name=name, grp='한국 수급', unit='조원', source='금융투자협회', freq='매일', use='타이밍,비중', diff=0, dec=2)
    rows = got['fund']                                   # 증시자금 추이
    for key, f, name, unit, conv, dec in (('deposit', 'TMPV2', '투자자 예탁금', '조원', jo, 2), ('misu', 'TMPV5', '위탁매매 미수금', '조원', jo, 3),
                                          ('forced', 'TMPV6', '반대매매 금액', '억원', lambda v: None if v is None else v / 100, 0), ('forced_pct', 'TMPV7', '미수금 대비 반대매매 비중', '%', lambda v: v, 1)):
        n += store.put(c, f'kr:{key}', [(d(r['TMPV1']), conv(r[f])) for r in rows], name=name, grp='한국 수급', unit=unit, source='금융투자협회', freq='매일', use='타이밍', diff=1 if unit == '%' else 0, dec=dec)
    c.commit()
    import pandas as pd
    g = lambda key: pd.Series(dict(store.get(c, f'kr:{key}')), dtype=float)
    x = pd.concat([g('credit'), g('deposit')], axis=1).dropna()
    if len(x):
        n += store.put(c, 'kr:credit_ratio', list((x.iloc[:, 0] / x.iloc[:, 1] * 100).round(2).items()), name='신용잔고 ÷ 예탁금', grp='한국 수급', unit='%', source='금융투자협회(계산)', freq='매일', use='비중', diff=1, dec=1)
    return n


def china(c, full):
    rows = []
    for p in range(1, 12 if full else 2):
        j = requests.get('https://datacenter-web.eastmoney.com/api/data/v1/get', params={'reportName': 'RPTA_RZRQ_LSHJ', 'columns': 'DIM_DATE,RZRQYE', 'sortColumns': 'dim_date', 'sortTypes': -1, 'pageSize': 500, 'pageNumber': p},
                         headers={'User-Agent': 'Mozilla/5.0'}, timeout=40).json()
        data = (j.get('result') or {}).get('data') or []
        rows += [(x['DIM_DATE'][:10], x['RZRQYE'] / 1e8) for x in data if x.get('RZRQYE')]
        if len(data) < 500:
            break
    return store.put(c, 'cn:margin', rows, name='중국 신용잔고 (융자융권)', grp='해외 수급', unit='억위안', source='이스트머니 공개 자료', freq='매일', use='흐름,비중', diff=0, dec=0)


def kofia_job(c, start, full):
    """금투협: 저장소 파일(맥이 올린 것)이 더 새로우면 먼저 채우고, 직접 부르기는 3시간에 한 번(클라우드). 맥에서는 매번 직접."""
    have = (c.execute("SELECT max(date) FROM series WHERE key='kr:credit'").fetchone() or [None])[0] or ''
    n, note = 0, []
    if KOFIA_FILE.exists():
        f = json.loads(KOFIA_FILE.read_text(encoding='utf-8'))
        last = max((r['TMPV1'] for r in f['rows']['credit']), default='')
        last = f'{last[:4]}-{last[4:6]}-{last[6:]}' if last else ''
        if last > have:
            n += credit(c, start, f['rows'])
            note.append(f'맥 파일({f["at"]}, ~{last[5:]})')
            have = last
    cloud = os.environ.get('GITHUB_ACTIONS') == 'true'
    if cloud and not full and os.environ.get('MACRO_FORCE') != '1':
        prev = c.execute("SELECT at FROM runlog WHERE job='kr.credit' AND msg NOT LIKE '건너뜀%' ORDER BY at DESC LIMIT 1").fetchone()
        if prev and datetime.now() - datetime.fromisoformat(prev[0]) < timedelta(minutes=KOFIA_EVERY):
            return n, '건너뜀' + (f' · {note[0]}로 채움' if note else '') + f' — 직접 부르기는 약 3시간에 한 번(마지막 {prev[0][11:16]}), 자료 ~{have[5:]}'
    try:
        k = credit(c, start)
    except Exception as e:
        if note:                         # 파일로는 채웠다 — 성공으로 둔다
            return n, f'{note[0]} · 직접은 막힘({type(e).__name__})'
        if cloud and have and (date.today() - date.fromisoformat(have)).days <= KOFIA_OK_DAYS:
            # GitHub 서버는 11-27부터 금투협에 막혀 있고 맥이 하루 네 번 올려 준다 — 자료가 아직 새로우면 실패로 띄우지 않는다
            return n, f'직접은 막힘({type(e).__name__}) · 맥 파일로 받은 자료 ~{have[5:]} 그대로'
        raise
    return n + k, f'금투협 {k}행' + (f' · {note[0]}' if note else '')


def export():
    """맥: 금투협 최근 60일 원자료를 logs/kofia.json 으로 (mac_kofia.sh 가 저장소에 올림)"""
    start = (date.today() - timedelta(days=60)).isoformat()
    got = kofia_rows(start)
    out = config.ROOT / 'logs' / 'kofia.json'
    out.parent.mkdir(exist_ok=True)
    keep = lambda rows: [{k: r.get(k) for k in ('TMPV1', 'TMPV2', 'TMPV3', 'TMPV4', 'TMPV5', 'TMPV6', 'TMPV7', 'TMPV9')} for r in rows]
    out.write_text(json.dumps({'at': datetime.now().strftime('%m-%d %H:%M'), 'rows': {k: keep(v) for k, v in got.items()}}, ensure_ascii=False), encoding='utf-8')
    print(f'kofia: {out} · 신용 {len(got["credit"])}일 · 자금 {len(got["fund"])}일 · 마지막 {max(r["TMPV1"] for r in got["credit"])}')
    return 0


def main():
    if '--kofia-export' in sys.argv:
        return export()
    c = store.connect()
    full = '--full' in sys.argv or not c.execute("SELECT 1 FROM series WHERE key='kr:credit' LIMIT 1").fetchone()
    start = '2010-01-01' if full else (date.today() - timedelta(days=60)).isoformat()
    out, bad = [], 0
    for name, fn in (('kr.ecos', lambda: ecos(c, start)[0]), ('kr.credit', lambda: kofia_job(c, start, full)), ('kr.china', lambda: china(c, full))):
        try:
            n = fn()
            n, msg = n if isinstance(n, tuple) else (n, f'{n}행')
            c.commit()
            store.log(c, name, True, msg)
            out.append(f'{name} {msg}')
        except Exception as e:
            store.log(c, name, False, f'{type(e).__name__}: {e}')
            out.append(f'{name} 실패({type(e).__name__})')
            bad += 1
    print('kr:', ' · '.join(out))
    return 1 if bad == 3 else 0      # 세 곳이 다 막히면 실패(배포 점검이 본다)


if __name__ == '__main__':
    sys.exit(main())
