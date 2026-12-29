"""텔레그램 세 층: L1 긴급, L2 브리핑, L3 주간.  계획: 대시보드 저장소 docs/macro-hf-plan.md 4.5 (P5)

  python3 brief.py            # run_daily.py 가 alert.py 뒤에 부른다
  python3 brief.py --dry      # 지금 만들 글을 화면에만 찍는다 (기록도 발송도 하지 않는다)

글은 매 실행마다 만들어 화면용 brief.json(원장 탭의 '새 형식 브리핑')에 싣는다. 텔레그램으로 내보내는 것은 따로 켠다.
  MACRO_TG_TIERS  없음 = 보내지 않는다(기본). 지금 형식(alert.py)과 화면에서 견주는 동안의 값
                  me   = 본인에게만 보낸다. 지금 형식은 그대로 나간다 = 병행
그룹방에는 보내지 않는다. 지금 형식을 끄는 것과 그룹방을 L2 로 돌리는 것은 병행 뒤에 따로 정한다.

L1 긴급   일어났을 때. 하루 3건 상한, 같은 주제는 3일 쉰다. 국면 칸 전환(완충을 넘었을 때만), 신호판 새로 켜짐, 평소의 3배 넘는 움직임
L2 브리핑 07:30(미국 마감 뒤), 16:00(한국 마감 뒤). 결론, 이례, 금리, 크레딧, 포지션, 한국, 일정. 자료가 없는 칸은 뺀다
L3 주간   토요일 09:00. 한 주의 국면 변화, 바뀐 판정, 보낸 알림과 그 뒤 지수, 다음 주 일정
"""
import json
import os
import re
import statistics
import sys
from datetime import date, datetime, timedelta

import alert
import config
import ledger
import store

CAP, REST = 3, 3                  # L1 하루 상한, 같은 주제 쉬는 날 수
BIG_CUT = 3.0                     # 평소 하루 변화의 몇 배부터 긴급인가
MIN_N = 10                        # 과거 분포를 숫자로 적는 최소 사건 수
L2_SLOTS = ((7, 30), (16, 0))
L3_SLOT = (5, 9, 0)               # 토요일 09:00
WINDOW = 90
KR_KEYS = ('sent:krfg', 'kr:', 'drv:')        # 이 계열의 '그 뒤'는 KOSPI 로, 나머지는 S&P500 으로 본다
esc, num = alert.esc, alert.num


def plain(text):
    return re.sub(r'<[^>]+>', '', text).replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&').replace('&quot;', '"').replace('&#x27;', "'")


def J(name):
    try:
        return json.loads((config.DATA / name).read_text(encoding='utf-8'))
    except Exception:
        return None


# ── 과거 이런 날 뒤 ──
def after_big(vals, target, z_now, horizon=20, window=250, cut=BIG_CUT, gap=20):
    """vals, target = [(날짜, 값)]. 그 계열이 평소의 cut 배 넘게 같은 쪽으로 움직인 날들 뒤 target 의 horizon 거래일 수익률(%) 목록.
    평소 = 직전 window 번 변화의 표준편차(그날은 넣지 않는다). gap 거래일 안에 다시 난 것은 같은 사건으로 친다."""
    tdays = [d for d, _ in target]
    tval = dict(target)
    pos = {d: i for i, d in enumerate(tdays)}
    df = [(vals[i][0], vals[i][1] - vals[i - 1][1]) for i in range(1, len(vals))]
    out, last = [], -10 ** 9
    for i in range(window, len(df) - 1):                 # 마지막 날(오늘)은 사건에 넣지 않는다
        past = [x for _, x in df[i - window:i]]
        sd = statistics.pstdev(past)
        if not sd or abs(df[i][1] / sd) < cut or (df[i][1] > 0) != (z_now > 0) or i - last < gap:
            continue
        last = i
        d = next((x for x in tdays if x >= df[i][0]), None)
        if d is None or pos[d] + 1 + horizon >= len(tdays):
            continue
        a, b = tval[tdays[pos[d] + 1]], tval[tdays[pos[d] + 1 + horizon]]         # 다음 거래일 종가에 들어간다
        if a:
            out.append((b / a - 1) * 100)
    return out


def dist_line(rets, name, horizon=20):
    if len(rets) < MIN_N:
        return f'과거 이런 날 뒤 {name} {horizon}일: 표본 부족 (n={len(rets)})'
    q = statistics.quantiles(rets, n=4)
    return f'과거 이런 날 뒤 {name} {horizon}일: 중앙 {num(q[1], 1, True)}%, 사분위 {num(q[0], 1, True)}~{num(q[2], 1, True)}% (n={len(rets)})'


# ── L1 ──
def urgent(T, prev):
    """[(주제, 글)] 지금 긴급으로 볼 것. prev = 지난 실행 때의 상태(없으면 처음이라 보내지 않는다)"""
    out = []
    R = T['regime']
    for tag, word, cell, extra in (('cell', '국면', R.get('cell'), f"위험선호 {num(R.get('risk'))}, 유동성과 크레딧 {num(R.get('liq'))}"),
                                   ('macro', '성장·물가 국면', (R.get('macro') or {}).get('cell'), f"성장 {num((R.get('macro') or {}).get('growth'))}, 물가 {num((R.get('macro') or {}).get('infl'))}")):
        was = (prev or {}).get(tag)
        if prev is not None and was and cell and was != cell:
            out.append((f'cell:{tag}', '\n'.join([f'<b>[긴급] {word} 칸 전환</b>', f'{esc(was)} → <b>{esc(cell)}</b>. {extra}',
                                                  '완충(45~55)을 넘어서 바뀐 것만 알린다. 칸이 그 뒤 수익률을 갈랐는지는 국면 탭의 성과표에서 본다',
                                                  f'<a href="{alert.SITE}regime.html">국면 탭</a>'])))
    for side, word, link in (('bottom', '바닥 신호', 'timing.html'), ('hot', '과열 신호', 'timing.html')):
        new = [x for x in T[side]['on'] if prev is not None and x not in (prev.get(side) or [])]
        if new:
            out.append((f'sig:{side}', '\n'.join([f'<b>[긴급] {word} 새로 켜짐</b>', esc(', '.join(new)), f"지금 {T[side]['count']}/{T[side]['max']}개 켜짐",
                                                  f'<a href="{alert.SITE}{link}">타이밍 탭에서 과거 근거 보기</a>'])))
    for k, name in alert.BIG:
        z = alert.zmove(k)
        if z is None or abs(z) < BIG_CUT:
            continue
        s = alert.series(k)
        kr = k.startswith(KR_KEYS)
        tgt_key, tgt_name = ('kr:kospi', 'KOSPI') if kr else ('px:spx', 'S&P500')
        rets = after_big(s, alert.series(tgt_key), z) if alert.series(tgt_key) else []
        out.append((f'move:{k}', '\n'.join([f"<b>[긴급] {esc(name)} {'급등' if z > 0 else '급락'}</b>", f'{esc(alert.move(k, 2) or "")}. 평소 하루 변화의 {abs(z):.1f}배 ({s[-1][0][5:].replace('-', '/')} 기준)',
                                            esc(dist_line(rets, tgt_name)), '확인: 같은 방향으로 이틀 이어지는지, 다른 자산도 같이 움직였는지'])))
    return out


def state_of(T):
    R = T['regime']
    return {'cell': R.get('cell'), 'macro': (R.get('macro') or {}).get('cell'), 'bottom': T['bottom']['on'], 'hot': T['hot']['on']}


def allowed(c, topic, now):
    """하루 상한과 쉬는 시간. True 면 보내도 된다"""
    day = now.strftime('%Y-%m-%d')
    if c.execute("SELECT count(*) FROM alerted WHERE key LIKE ?", (f'l1:{day}:%',)).fetchone()[0] >= CAP:
        return False
    since = (now - timedelta(days=REST)).strftime('%Y-%m-%d')
    return not c.execute("SELECT 1 FROM alerted WHERE key LIKE ? AND substr(key, 4, 10) > ?", (f'l1:%:{topic}', since)).fetchone()


# ── L2 ──
def bp(a, b):
    return None if a is None or b is None else round((a - b) * 100)


def steps_word(v):
    return '–' if v is None else '동결' if abs(v) < 0.25 else f"{'인상' if v > 0 else '인하'} {abs(v):.1f}회분"


def briefing(T, now, word):
    R, RT, SN, TM = T['regime'], J('rates.json'), J('snap.json'), J('timing.json') or {}
    L = [f"<b>{word} 브리핑 {now.month}/{now.day}({alert.DAYS[now.weekday()]})</b>"]
    w1 = f"위험선호가 한 주 새 {num(R.get('risk_w1'))} → {num(R.get('risk'))}" if R.get('risk_w1') is not None and R.get('risk') is not None and abs(R['risk'] - R['risk_w1']) >= 5 else None
    L.append('결론: ' + alert.summary_line(T) + (f'. {w1}' if w1 else '') + ('. 다만 구성이 엇갈린다' if R.get('risk_split') or R.get('liq_split') else ''))
    big = alert.big_moves(3, 1.5)
    L.append('이례: ' + (' / '.join(big) if big else '평소의 1.5배 넘게 움직인 것 없음'))
    if RT:
        t = {x['k']: x for x in RT['curve']['tenors']}
        P = RT.get('path')
        ch = lambda k: (lambda v: '보합' if not v else f'{v:+d}bp'.replace('-', '−'))(bp(t[k]['now'], t[k]['d1']))
        L.append(f"금리: 미 10년 {t['10y']['now']:.2f}%({ch('10y')}), 2년 {t['2y']['now']:.2f}%({ch('2y')}) [{RT['curve']['day'][5:].replace('-', '/')} 기준]"
                 + (f". 정책 경로 {P['far']}까지 {steps_word(P['steps_far'])}" + (f" (1주 전 {steps_word(P['steps_far_w1'])})" if P.get('steps_far_w1') is not None else '') if P else ''))
    cr = [x for x in (f"하이일드 {alert.move('fred:hy_oas', 2, '%p')}" if alert.series('fred:hy_oas') else '', f"AI 크레딧 스트레스 {alert.move('credit:ai_stress')}" if alert.series('credit:ai_stress') else '') if x]
    if cr:
        L.append('크레딧: ' + esc(', '.join(cr)))
    po = [x for x in (f"CTA 주식 {alert.move('cta:eq', 0, '%')}" if alert.series('cta:eq') else '', f"DIX {alert.move('flow:dix', 1, '%')}" if alert.series('flow:dix') else '') if x]
    spy = next((s for s in ((SN or {}).get('vol') or {}).get('syms', []) if s['sym'] == 'SPY'), None)
    if spy:
        po.append(f"S&P 1개월 변동성 {spy['m1']:.1f}%, 기울기 {spy['skew_m1']:.1f}%p" if spy.get('skew_m1') is not None else f"S&P 1개월 변동성 {spy['m1']:.1f}%")
    if po:
        L.append('포지션: ' + esc(', '.join(po)))
    A = TM.get('alert') or {}
    L.append(f"한국: 바닥 {T['bottom']['count']}/{T['bottom']['max']}, 과열 {T['hot']['count']}/{T['hot']['max']}" + (f"({esc(', '.join(T['hot']['on']))})" if T['hot']['on'] else '')
             + (f". 투기 온도 {num(A['temp'])}, 경보 기준 {num(A.get('hot', 90))}" if A.get('temp') is not None else ''))
    us = (now - timedelta(hours=14)).date()                                  # 한국 아침은 미국의 전날
    ev = [e for e in (RT or {}).get('calendar', []) if us.isoformat() <= e['date'] <= (us + timedelta(days=1)).isoformat() and (e['kind'] == '발표' or not e['title'].startswith('Bill'))]
    if ev:
        L.append('일정(미국 날짜): ' + esc(', '.join(f"{e['date'][5:].replace('-', '/')} {e['title']}" for e in ev[:6])))
    L.append(f'<a href="{alert.SITE}">화면에서 보기</a>')
    return '\n'.join(L)


# ── L3 ──
def weekly(c, T, now):
    wk = (now - timedelta(days=7)).strftime('%Y-%m-%d %H:%M')
    was = ledger.state(c, wk)
    R = T['regime']
    L = [f"<b>주간 정리 {now.month}/{now.day}</b>"]
    cell0 = (was.get('regime.cell') or {}).get('text')
    L.append(f"국면: {esc(cell0)} → <b>{esc(R.get('cell') or '자료 부족')}</b>" if cell0 and cell0 != R.get('cell') else f"국면: <b>{esc(R.get('cell') or '자료 부족')}</b> 유지" + (f" ({R['since'][5:].replace('-', '/')}부터)" if R.get('since') else ''))
    for m, nm, v in (('regime.risk', '위험선호', R.get('risk')), ('regime.liq', '유동성과 크레딧', R.get('liq'))):
        v0 = (was.get(m) or {}).get('value')
        if v is not None:
            L.append(f"  {nm} {num(v0)} → {num(v)}" if v0 is not None else f"  {nm} {num(v)}")
    changed = c.execute('SELECT count(*), count(DISTINCT metric) FROM verdict WHERE at>?', (wk,)).fetchone()
    L.append(f'바뀐 판정: {changed[1]}개 지표에서 {changed[0]}번')
    kinds = c.execute('SELECT kind, count(*) FROM sent WHERE at>? AND dest IN (?, ?) GROUP BY kind ORDER BY 2 DESC', (wk, 'me', 'stock')).fetchall()
    L.append('보낸 알림: ' + (', '.join(f'{k} {n}건' for k, n in kinds) if kinds else '없음'))
    sc = score(c)
    for h in (20, 60):
        s = sc[str(h)]
        L.append(f"  {h}일 채점: " + (', '.join(f"{k} n={v['n']} KOSPI {num(v['kospi'], 1, True)}%" for k, v in s['by'].items()) if s['by'] else f"아직 {h}거래일이 지난 알림이 없다 (대기 {s['waiting']}건)"))
    nxt = [e for e in (J('rates.json') or {}).get('calendar', []) if now.strftime('%Y-%m-%d') <= e['date'] <= (now + timedelta(days=8)).strftime('%Y-%m-%d') and (e['kind'] == '발표' or not e['title'].startswith('Bill'))]
    L.append('다음 주(미국 날짜): ' + (esc(', '.join(f"{e['date'][5:].replace('-', '/')} {e['title']}" for e in nxt[:10])) if nxt else '잡힌 일정 자료 없음'))
    L.append(f'<a href="{alert.SITE}ledger.html">원장에서 그때 화면 다시 보기</a>')
    return '\n'.join(L)


def score(c, kinds=('signal', 'l1', 'al', 'liq')):
    """보낸 알림의 그 뒤 지수. 보낼 때 적어 둔 수준(sent.basis)과 20, 60거래일 뒤 종가를 견준다"""
    out = {}
    px = {k: c.execute('SELECT date, value FROM series WHERE key=? ORDER BY date', (k,)).fetchall() for k in ('kr:kospi', 'px:spx')}
    rows = c.execute(f"SELECT at, kind, basis FROM sent WHERE dest='me' AND kind IN ({','.join('?' * len(kinds))})", kinds).fetchall()
    for h in (20, 60):
        by, waiting = {}, 0
        for at, kind, bs in rows:
            b = json.loads(bs or '{}')
            got = {}
            for k in px:
                if k not in b:
                    continue
                later = [v for d, v in px[k] if d > b[k]['date']]
                if len(later) >= h and b[k]['value']:
                    got[k] = (later[h - 1] / b[k]['value'] - 1) * 100
            if len(got) < 2:
                waiting += 1
                continue
            by.setdefault(kind, []).append(got)
        out[str(h)] = {'waiting': waiting, 'by': {k: {'n': len(v), 'kospi': sum(x['kr:kospi'] for x in v) / len(v), 'spx': sum(x['px:spx'] for x in v) / len(v)} for k, v in by.items()}}
    return out


def due(c, now, slots, tag):
    for hh, mm in slots:
        start = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if 0 <= (now - start).total_seconds() / 60 < WINDOW:
            key = f'{tag}:{now:%Y-%m-%d}:{hh:02d}'
            if not c.execute('SELECT 1 FROM alerted WHERE key=?', (key,)).fetchone():
                return key
    return None


def main():
    dry = '--dry' in sys.argv
    now = datetime.now(alert.KST)
    c = store.connect()
    c.executescript(ledger.SCHEMA)
    c.execute('CREATE TABLE IF NOT EXISTS alerted (key TEXT PRIMARY KEY, at TEXT)')
    try:
        T = alert.J('today.json')
    except Exception as e:
        print(f'brief: today.json 을 읽지 못했다 — {type(e).__name__}')
        return 1
    tiers = os.environ.get('MACRO_TG_TIERS', '').strip().lower()
    live = tiers == 'me' and config.key('MACRO_TG_ENABLED') == '1' and config.key('MACRO_TG_TOKEN') and config.key('MACRO_TG_CHAT')
    prev = alert.kv(c, 'brief_state')
    stamp = now.isoformat(timespec='seconds')
    made, sent = [], 0

    def out(kind, text, key):
        """글 하나를 기록하고, 켜져 있으면 보낸다. 보내지 못하면 열쇠를 남기지 않아 다음 실행이 다시 해 본다"""
        nonlocal sent
        made.append({'kind': kind, 'at': now.strftime('%Y-%m-%d %H:%M'), 'text': plain(text)})
        if dry:
            print(f'── {kind} ──\n{plain(text)}\n')
            return
        if live:
            r = alert.send(text)
            if r.status_code != 200:
                store.log(c, 'brief', False, f'{kind} {r.status_code} {r.text[:120]}')
                return
            sent += 1
            ledger.sent(c, kind, 'me', text)
        c.execute('INSERT OR IGNORE INTO alerted VALUES (?,?)', (key, stamp))

    for topic, text in urgent(T, prev):
        if allowed(c, topic, now):
            out('l1', text, f'l1:{now:%Y-%m-%d}:{topic}')
    k2 = due(c, now, L2_SLOTS, 'l2')
    if k2 or dry:
        out('l2', briefing(T, now, '아침' if now.hour < 12 else '마감'), k2 or 'l2:dry')
    k3 = due(c, now, (L3_SLOT[1:],), 'l3') if now.weekday() == L3_SLOT[0] else None
    if k3 or dry:
        out('l3', weekly(c, T, now), k3 or 'l3:dry')
    if dry:
        return 0
    alert.kv(c, 'brief_state', state_of(T))
    # 화면용: 이번에 만든 글 + 앞서 만든 것(층마다 최근 것)
    items = (made + [x for x in (alert.kv(c, 'brief_items') or []) if x not in made])[:30]
    alert.kv(c, 'brief_items', items)
    c.commit()
    config.DATA.mkdir(parents=True, exist_ok=True)
    (config.DATA / 'brief.json').write_text(json.dumps({'built': os.environ.get('MACRO_BUILT') or now.strftime('%Y-%m-%d %H:%M'), 'tiers': 'me' if live else 'off', 'items': items,
                                                        'preview': {'l2': plain(briefing(T, now, '아침' if now.hour < 12 else '마감')), 'l3': plain(weekly(c, T, now))}, 'score': score(c),
                                                        'rule': {'cap': CAP, 'rest': REST, 'cut': BIG_CUT, 'l2': [f'{h:02d}:{m:02d}' for h, m in L2_SLOTS], 'l3': '토요일 09:00'}}, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    store.log(c, 'brief', True, f"만든 글 {len(made)}건, 보낸 것 {sent}건 ({'켜짐' if live else '꺼짐'})")
    print(f"brief: 만든 글 {len(made)}건 ({', '.join(m['kind'] for m in made) or '없음'}) · 보낸 것 {sent}건 · 텔레그램 {'켜짐(본인)' if live else '꺼짐(화면에만)'}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
