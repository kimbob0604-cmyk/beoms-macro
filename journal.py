"""판단 로그 — 위클리·아침에 건 판단을 날짜와 함께 남기고, 마감일에 채점해 적중률을 쌓는다.

파일: private/journal.json (git 제외 — 이 저장소는 공개라서).
숫자 조건은 DB 값으로 자동 채점 '초안'을 낸다. 판정은 사람이 grade 로 확정한다.

조건 문법  "<값> <연산> <숫자|값>"  (연산: >= <= > <)
  idx:KOSPI / idx:KOSDAQ      대시보드 history.db 지수 종가
  px:vix, kr:forced_pct ...   macro.db series 의 key 그대로
  board:bottom / board:hot    타이밍 탭 바닥·과열 신호 개수 (public/data/timing.json)
  예) "idx:KOSPI >= 5392"   "board:bottom >= 7"   "px:vix < vol:vix3m"
모드: any(기간 중 한 번이라도, 기본) / all(기간 내내) / last(마감일 값)

  python3 journal.py add --due 2026-12-04 --kind 이벤트 --text "..." [--action "..."] [--cond "idx:KOSPI >= 5392" --mode any] [--made 2026-11-28] [--src "위클리 11월 4주차"]
                         [--conf 70] [--void "px:vix > 30"]     # 확신도(%)와 무효화 조건(같은 문법). 무효화 조건에 닿으면 auto 가 알려 준다
  python3 journal.py list [--open]
  python3 journal.py auto                       # 조건 있는 미채점 항목 자동 확인(초안만 기록)
  python3 journal.py grade J0003 적중 "11/24 5,006 으로 회복, 외국인은 순매도"
  python3 journal.py grade J0004 이월 --due 2026-12-04
  python3 journal.py stats                      # 적중률 + 확신도별 적중률(확신도를 적은 것만. 70% 라고 한 판단이 실제로 70% 맞는지)
  python3 journal.py md --from 2026-11-23 --to 2026-11-29   # 위클리 부록 B 채점표
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import config

FILE = config.ROOT / 'private' / 'journal.json'
TIMING = config.DATA / 'timing.json'
KST = timezone(timedelta(hours=9))
KINDS = ['매크로', '이벤트', '국면규칙', '수급', '종목', '가격']
VERDICTS = ['적중', '부분', '오답', '미발생', '이월']
OPS = {'>=': lambda a, b: a >= b, '<=': lambda a, b: a <= b, '>': lambda a, b: a > b, '<': lambda a, b: a < b}


# ---------- 저장 ----------
def load():
    if FILE.exists():
        return json.loads(FILE.read_text(encoding='utf-8'))
    return {'note': '판단 로그. 판정: 적중·부분·오답·미발생·이월. 적중률 = (적중 + 부분×0.5) / (적중+부분+오답)', 'entries': []}


def save(j):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding='utf-8')


def today():
    return datetime.now(KST).strftime('%Y-%m-%d')


def next_id(j):
    n = max([int(e['id'][1:]) for e in j['entries']] or [0]) + 1
    return f'J{n:04d}'


# ---------- 값 읽기 ----------
def series(src, start, end):
    """{날짜: 값} — start 초과 ~ end 이하"""
    if src.startswith('idx:'):
        with sqlite3.connect(f'file:{config.HIST_DB}?mode=ro', uri=True) as c:
            rows = c.execute('select date, close from hidx where code=? and date>? and date<=? order by date',
                             (src[4:], start, end)).fetchall()
    elif src.startswith('board:'):
        h = json.loads(TIMING.read_text())['boards'][src[6:]]['hist']
        rows = [(d, v) for d, v in zip(h['d'], h['v']) if start < d <= end]
    else:
        with sqlite3.connect(f'file:{config.DB}?mode=ro', uri=True) as c:
            rows = c.execute('select date, value from series where key=? and date>? and date<=? order by date',
                             (src, start, end)).fetchall()
    return {d: v for d, v in rows if v is not None}


def parse(cond):
    m = re.fullmatch(r'\s*(\S+)\s*(>=|<=|>|<)\s*(\S+)\s*', cond or '')
    if not m:
        raise ValueError(f'조건 문법: "<값> <연산> <숫자|값>" — 받은 것: {cond!r}')
    left, op, right = m.groups()
    try:
        right = float(right.replace(',', ''))
    except ValueError:
        pass
    return left, op, right


def check(e):
    """조건이 있으면 기간 값으로 초안 판정. 반환: dict 또는 None"""
    if not e.get('cond'):
        return None
    left, op, right = parse(e['cond'])
    end = min(e['due'], today())
    L = series(left, e['made'], end)
    R = series(right, e['made'], end) if isinstance(right, str) else None
    pts = []
    for d in sorted(L):
        rv = right if R is None else R.get(d)
        if rv is None:
            continue
        pts.append((d, L[d], rv, OPS[op](L[d], rv)))
    if not pts:
        return {'state': '값 없음', 'checked': today()}
    mode = e.get('mode', 'any')
    hits = [p for p in pts if p[3]]
    closed = e['due'] <= max(p[0] for p in pts)       # 마감일 값까지 들어왔는가
    if mode == 'any':
        met = bool(hits)
        final = met or closed
        where = hits[0] if hits else pts[-1]
    elif mode == 'all':
        met = len(hits) == len(pts)
        final = (not met) or closed
        where = next((p for p in pts if not p[3]), pts[-1])
    else:  # last
        met, final, where = pts[-1][3], closed, pts[-1]
    fmt = lambda x: f'{x:,.2f}'.rstrip('0').rstrip('.') if isinstance(x, float) else str(x)
    return {'state': ('충족' if met else '미충족') + ('' if final else ' (진행 중)'), 'met': met, 'final': final,
            'at': where[0], 'value': fmt(where[1]), 'vs': fmt(where[2]), 'n': len(pts), 'checked': today()}


# ---------- 명령 ----------
def cmd_add(a, j):
    if a.kind not in KINDS:
        sys.exit(f'--kind 는 {KINDS} 중 하나')
    if a.cond:
        parse(a.cond)
    if a.void:
        parse(a.void)
    if a.conf is not None and not 1 <= a.conf <= 99:
        sys.exit('--conf 는 1~99 (%)')
    e = {'id': next_id(j), 'made': a.made or today(), 'due': a.due, 'kind': a.kind, 'text': a.text,
         'action': a.action or '', 'cond': a.cond or '', 'mode': a.mode, 'src': a.src or '',
         'conf': a.conf, 'void': a.void or '',
         'verdict': None, 'result': '', 'graded': None, 'auto': None, 'history': []}
    j['entries'].append(e)
    save(j)
    print(f"{e['id']} 추가: [{e['kind']}] {e['text']} (마감 {e['due']})")


def cmd_list(a, j):
    for e in j['entries']:
        if a.open and e['verdict'] not in (None, '이월'):
            continue
        v = e['verdict'] or '미채점'
        auto = f" · 자동: {e['auto']['state']}" if e.get('auto') else ''
        print(f"{e['id']} {e['made']}→{e['due']} [{e['kind']}] {v}{auto}\n    {e['text']}" +
              (f"\n    행동: {e['action']}" if e['action'] else '') + (f"\n    조건: {e['cond']} ({e['mode']})" if e['cond'] else '') +
              (f"\n    확신도: {e['conf']}%" if e.get('conf') else '') + (f"\n    무효화: {e['void']}" + (f" → {e['void_hit']['at']} 에 닿음" if e.get('void_hit') else '') if e.get('void') else ''))


def cmd_auto(a, j):
    n = 0
    for e in j['entries']:
        if e['verdict'] not in (None, '이월'):
            continue
        if e.get('void'):                                   # 무효화 조건: 기간 중 한 번이라도 닿았는가
            v = check({**e, 'cond': e['void'], 'mode': 'any'})
            e['void_hit'] = {'at': v['at'], 'value': v['value'], 'vs': v['vs']} if v and v.get('met') else None
            if e['void_hit']:
                print(f"{e['id']} 무효화 조건 도달 — {v['at']} {v['value']} vs {v['vs']} ({e['void']})  | {e['text'][:50]}")
        if not e.get('cond'):
            continue
        e['auto'] = check(e)
        n += 1
        r = e['auto']
        detail = f" — {r['at']} {r['value']} vs {r['vs']}" if 'at' in r else ''
        print(f"{e['id']} {r['state']}{detail}  | {e['text'][:50]}")
    save(j)
    print(f'{n}건 확인 (판정은 grade 로 확정)')


def cmd_grade(a, j):
    e = next((x for x in j['entries'] if x['id'] == a.id), None)
    if not e:
        sys.exit(f'{a.id} 없음')
    if a.verdict not in VERDICTS:
        sys.exit(f'판정은 {VERDICTS} 중 하나')
    e['history'].append({'on': today(), 'verdict': a.verdict, 'result': a.result or '', 'due': e['due']})
    if a.verdict == '이월':
        if not a.due:
            sys.exit('이월은 --due 새 마감일이 필요')
        e['due'], e['verdict'] = a.due, '이월'
    else:
        e['verdict'], e['result'], e['graded'] = a.verdict, a.result or '', today()
    save(j)
    print(f"{e['id']} → {e['verdict']} {('(새 마감 ' + e['due'] + ')') if a.verdict == '이월' else ''}")


def rate(es):
    c = {v: sum(e['verdict'] == v for e in es) for v in VERDICTS}
    den = c['적중'] + c['부분'] + c['오답']
    return c, (round((c['적중'] + 0.5 * c['부분']) / den * 100) if den else None), den


def calibration(done, edges=(1, 50, 60, 70, 80, 90, 100)):
    """확신도 구간별 실제 적중률 [(아래, 위, 건수, 적중률)]. 확신도를 적었고 적중·부분·오답으로 판정된 것만"""
    out = []
    for lo, hi in zip(edges, edges[1:]):
        es = [e for e in done if e.get('conf') and lo <= e['conf'] < hi and e['verdict'] in ('적중', '부분', '오답')]
        if es:
            _, r, den = rate(es)
            out.append((lo, hi - 1, den, r))
    return out


def cmd_stats(a, j):
    done = [e for e in j['entries'] if e['verdict'] in ('적중', '부분', '오답', '미발생')]
    c, r, den = rate(done)
    print(f'전체: 채점 {len(done)}건 · 적중 {c["적중"]} 부분 {c["부분"]} 오답 {c["오답"]} 미발생 {c["미발생"]} · 적중률 {r if r is not None else "-"}%')
    for k in KINDS:
        es = [e for e in done if e['kind'] == k]
        if es:
            c, r, den = rate(es)
            print(f'  {k}: {den}건 적중률 {r if r is not None else "-"}% (적중 {c["적중"]} 부분 {c["부분"]} 오답 {c["오답"]} 미발생 {c["미발생"]})')
    months = sorted({e['graded'][:7] for e in done if e['graded']})
    for m in months:
        c, r, den = rate([e for e in done if (e['graded'] or '')[:7] == m])
        print(f'  {m}: {den}건 적중률 {r if r is not None else "-"}%')
    for lo, hi, n, got in calibration(done):
        print(f'  확신도 {lo}~{hi}%: {n}건 · 실제 적중률 {got}%')
    print(f"미채점 {sum(e['verdict'] in (None, '이월') for e in j['entries'])}건")


def cmd_md(a, j):
    es = [e for e in j['entries'] if a.start <= e['due'] <= a.end or
          any(a.start <= h['due'] <= a.end for h in e['history'])]
    color = {'적중': 'green_bg', '부분': 'orange_bg', '오답': 'red_bg'}
    print('| 번호 | 판단 (건 날) | 결과 | 판정 |\n|---|---|---|---|')
    for e in es:
        v = e['verdict'] or '미채점'
        auto = e.get('auto') or {}
        res = e['result'] or ((f"자동: {auto['state']}" + (f" ({auto['at'][5:].replace('-', '/')} {auto['value']} vs {auto['vs']})" if 'at' in auto else '')) if auto else '')
        vv = f'<span color="{color[v]}">{v}</span>' if v in color else v
        print(f"| {e['id']} | {e['text']} ({e['made'][5:].replace('-', '/')}) | {res} | {vv} |")
    done = [e for e in j['entries'] if e['verdict'] in ('적중', '부분', '오답')]
    c, r, den = rate(done)
    print(f'\n누적: {den}건 · 적중률 {r if r is not None else "-"}% (적중 {c["적중"]} · 부분 {c["부분"]} · 오답 {c["오답"]})')


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    p = sp.add_parser('add')
    p.add_argument('--made'), p.add_argument('--due', required=True), p.add_argument('--kind', required=True)
    p.add_argument('--text', required=True), p.add_argument('--action'), p.add_argument('--cond')
    p.add_argument('--mode', default='any', choices=['any', 'all', 'last']), p.add_argument('--src')
    p.add_argument('--conf', type=int), p.add_argument('--void')
    p = sp.add_parser('list')
    p.add_argument('--open', action='store_true')
    sp.add_parser('auto')
    p = sp.add_parser('grade')
    p.add_argument('id'), p.add_argument('verdict'), p.add_argument('result', nargs='?'), p.add_argument('--due')
    sp.add_parser('stats')
    p = sp.add_parser('md')
    p.add_argument('--from', dest='start', required=True), p.add_argument('--to', dest='end', required=True)
    a = ap.parse_args()
    j = load()
    {'add': cmd_add, 'list': cmd_list, 'auto': cmd_auto, 'grade': cmd_grade, 'stats': cmd_stats, 'md': cmd_md}[a.cmd](a, j)


if __name__ == '__main__':
    main()
