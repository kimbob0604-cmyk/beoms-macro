"""한국 물가확산지수 → macro.db.  계획: 대시보드 저장소 docs/yieldnspread-ref.md §5-3 (YIELD & SPREAD 채널의 '소비자물가 vs 물가확산지수' 차트 참고, 계산은 자체)

  python3 collect_cpi.py          # 하루 한 번이면 충분(월간 자료): 최근 26개월
  python3 collect_cpi.py --full   # 2000년부터 다시

출처: 한국은행 ECOS 901Y009 '소비자물가지수(품목별)' — 458개 품목(6자리 코드)·가중치(천분비), 월간. 근원은 901Y010 'DB'(식료품 및 에너지 제외).
계산 (매달, 458개 품목 중 그달 값이 있는 것)
  cpi:di       확산지수 = (전월보다 오른 품목 수 + 보합 품목 수 × 0.5) ÷ 품목 수 × 100.  50 위 = 오르는 품목이 더 많다
  cpi:di_w     같은 식을 가중치로 (오른 품목의 가중치 합 비중)
  cpi:di6 · cpi:di12   확산지수 6·12개월 평균 (매달 들쭉날쭉해서 평균으로 본다)
  cpi:over2    전년비 2%(물가목표)를 넘는 품목 비중 (%)
  cpi:yoy · cpi:core_yoy   소비자물가 총지수·근원(식료품·에너지 제외) 전년비 (%)
"""
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta

import requests

import config
import store

API = 'https://ecos.bok.or.kr/api/StatisticSearch'
META = dict(grp='물가', source='한국은행 ECOS 901Y009 (자체 계산)', freq='월간', use='흐름', diff=1)


def fetch(k, stat, fr, to, item=''):
    out, a, step = [], 1, 100000
    while True:
        url = f'{API}/{k}/json/kr/{a}/{a + step - 1}/{stat}/M/{fr}/{to}' + (f'/{item}' if item else '')
        j = requests.get(url, timeout=(15, 180)).json()
        s = j.get('StatisticSearch')
        if not s:
            raise RuntimeError(f"ECOS {stat}: {j.get('RESULT', {}).get('MESSAGE', j)}")
        out += s['row']
        if len(out) >= s['list_total_count']:
            return out
        a += step


def mdate(t):
    return f'{t[:4]}-{t[4:6]}-01'


def due(c):
    if os.environ.get('MACRO_FORCE') or not config.STANDALONE or '--full' in sys.argv:
        return True
    row = c.execute("SELECT v FROM kv WHERE k='cpi_at'").fetchone()
    return not row or datetime.now() - datetime.strptime(row[0], '%Y-%m-%d %H:%M') >= timedelta(hours=12)


def main():
    k = config.key('ECOS_KEY')
    c = store.connect()
    c.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)')
    if not k:
        store.log(c, 'cpi', False, 'ECOS_KEY 없음')
        return 1
    if not due(c):
        print('cpi: 건너뜀 — 12시간에 한 번')
        return 0
    full = '--full' in sys.argv or c.execute("SELECT count(*) FROM series WHERE key='cpi:di'").fetchone()[0] < 100
    fr = '199901' if full else (date.today().replace(day=1) - timedelta(days=800)).strftime('%Y%m')
    to = date.today().strftime('%Y%m')
    try:
        rows = fetch(k, '901Y009', fr, to)
        core = fetch(k, '901Y010', fr, to, 'DB')
    except Exception as e:
        store.log(c, 'cpi', False, f'{type(e).__name__}: {str(e)[:160]}')
        print('cpi: 실패', e)
        return 1
    V, W, tot = defaultdict(dict), {}, {}
    for r in rows:
        cd, v = r['ITEM_CODE1'], r['DATA_VALUE']
        if v in (None, '', '-'):
            continue
        if cd == '0':
            tot[r['TIME']] = float(v)
        elif len(cd) == 6:                                    # 품목(잎)만
            V[r['TIME']][cd] = float(v)
            if r.get('WGT') not in (None, ''):
                W[cd] = float(r['WGT'])
    months = sorted(V)
    di, diw, over2 = [], [], []
    for i, t in enumerate(months[1:], 1):
        p, q = V[months[i - 1]], V[t]
        ks = [x for x in q if x in p]
        if len(ks) < 200:
            continue
        up = sum(1 for x in ks if q[x] > p[x]); fl = sum(1 for x in ks if q[x] == p[x])
        di.append((mdate(t), (up + 0.5 * fl) / len(ks) * 100))
        ws = sum(W.get(x, 0) for x in ks)
        if ws:
            diw.append((mdate(t), sum(W.get(x, 0) * (1 if q[x] > p[x] else .5 if q[x] == p[x] else 0) for x in ks) / ws * 100))
        ly = f'{int(t[:4]) - 1}{t[4:]}'
        if ly in V:
            ky = [x for x in q if x in V[ly] and V[ly][x]]
            if len(ky) >= 200:
                over2.append((mdate(t), sum(1 for x in ky if q[x] / V[ly][x] - 1 > 0.02) / len(ky) * 100))
    roll = lambda s, n: [(s[i][0], sum(v for _, v in s[i - n + 1:i + 1]) / n) for i in range(n - 1, len(s))]
    yoy = lambda d: [(mdate(t), (d[t] / d[f'{int(t[:4]) - 1}{t[4:]}'] - 1) * 100) for t in sorted(d) if f'{int(t[:4]) - 1}{t[4:]}' in d]
    cd = {r['TIME']: float(r['DATA_VALUE']) for r in core if r['DATA_VALUE'] not in (None, '', '-')}
    n = 0
    for key, s, nm, unit, dec, note in (
            ('cpi:di', di, '물가확산지수 (전월 대비)', '', 1, '458개 품목 중 전월보다 오른 품목 비중(보합은 절반). 50 위면 오르는 품목이 더 많다'),
            ('cpi:di_w', diw, '물가확산지수 (가중)', '', 1, '같은 식을 품목 가중치로'),
            ('cpi:di6', roll(di, 6), '물가확산지수 6개월 평균', '', 1, ''), ('cpi:di12', roll(di, 12), '물가확산지수 12개월 평균', '', 1, ''),
            ('cpi:over2', over2, '전년비 2% 넘는 품목 비중', '%', 1, '물가목표(2%)보다 빠르게 오르는 품목이 얼마나 넓게 퍼졌나'),
            ('cpi:yoy', yoy(tot), '소비자물가 전년비', '%', 1, '총지수'), ('cpi:core_yoy', yoy(cd), '근원물가 전년비 (식료품·에너지 제외)', '%', 1, '')):
        n += store.put(c, key, s, name=nm, unit=unit, dec=dec, note=note, **META)
    c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('cpi_at', datetime.now().strftime('%Y-%m-%d %H:%M')))
    c.commit()
    last = di[-1] if di else ('–', 0)
    msg = f'{n}행 · {last[0][:7]} 확산지수 {last[1]:.1f} · 품목 {len(V[months[-1]]) if months else 0}개'
    store.log(c, 'cpi', True, msg)
    print('cpi:', msg)
    return 0


if __name__ == '__main__':
    sys.exit(main())
