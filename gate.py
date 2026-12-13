"""배포 직전 점검: 수집과 빌드가 끝까지 됐고 화면 데이터가 온전한지 확인한다. 하나라도 걸리면 종료 코드 1 = 배포하지 않는다.

  python3 gate.py          # run_daily.py 가 남긴 logs/run_report.json 과 public/data 를 본다

막는 것: 빌드 실패, 핵심 수집 실패, 필수 파일 없음이나 깨짐, 이번 실행이 아닌 빌드 시각, 핵심 구성 부족.
핵심이 아닌 수집기 실패는 경고만 한다(그 값은 DB 에 쌓인 앞선 값이 그대로 쓰인다).
"""
import json
import sys
from pathlib import Path

import config

REPORT = config.ROOT / 'logs' / 'run_report.json'
CORE = ('market', 'vol', 'breadth', 'fred', 'kr', 'sent', 'alert_calc')   # 실패하면 배포를 막는 수집기 (alert_calc 는 화면 파일을 직접 쓴다)
BUILDS = ('build', 'build_short')
# build.py 와 build_short.py 가 한 번의 실행에서 같은 시각(MACRO_BUILT)으로 쓰는 파일
STAMPED = ('monitor', 'today', 'timing', 'sector', 'glossary', 'status', 'weight', 'flow', 'sentiment', 'credit', 'ib', 'cta', 'deriv', 'trend', 'bond', 'ref', 'short')
OTHERS = ('alert_calc', 'catalog', 'kr_catalog', 'kr_sector')       # 수집기가 쓰거나 시각이 따로인 파일
MIN_PARTS = 4                                                      # 국면 두 축 각각 값이 있어야 하는 구성 수(6개 중)
MIN_COUNT = {'monitor': 40, 'ratios': 12, 'regions': 10, 'series': 300, 'catalog': 300, 'files': 300}


def _strict(text):
    def bad(x):
        raise ValueError(f'브라우저가 읽지 못하는 값 {x}')
    return json.loads(text, parse_constant=bad)


def load_data(data, errors):
    out = {}
    for name in STAMPED + OTHERS:
        p = data / f'{name}.json'
        if not p.is_file():
            errors.append(f'파일 없음: {name}.json')
            continue
        try:
            out[name] = _strict(p.read_text(encoding='utf-8'))
        except (ValueError, UnicodeDecodeError) as e:
            errors.append(f'파일 깨짐: {name}.json ({e})')
    return out


def check_report(path, errors, warns):
    """수집과 빌드 결과. 돌려주는 값은 이번 빌드 시각"""
    try:
        rep = json.loads(path.read_text(encoding='utf-8'))
        jobs, built = rep['jobs'], rep['built']
    except (OSError, ValueError, KeyError, TypeError):
        errors.append(f'실행 보고가 없다: {path.name} (run_daily.py 가 끝까지 돌지 못했다)')
        return None
    for name in BUILDS:
        if jobs.get(name) != 0:
            errors.append(f'빌드 실패 또는 안 돎: {name} (코드 {jobs.get(name)})')
    for name, rc in jobs.items():
        if rc and name not in BUILDS:
            (errors if name in CORE else warns).append(f'{"핵심 " if name in CORE else ""}수집 실패: {name} (코드 {rc})')
    return built


def check_content(D, data, errors):
    def need(ok, msg):
        if not ok:
            errors.append(msg)

    def get(name, *path):
        v = D.get(name)
        for k in path:
            v = v.get(k) if isinstance(v, dict) else None
        return v

    if 'today' in D:
        for axis, label in (('risk', '위험선호'), ('liq', '유동성과 크레딧')):
            need(get('today', 'regime', axis) is not None, f'국면 {label} 점수가 없다')
            parts = get('today', 'regime', f'{axis}_parts') or {}
            have = sum(v is not None for v in parts.values())
            need(have >= MIN_PARTS, f'국면 {label} 구성이 {have}개뿐이다(최소 {MIN_PARTS})')
    if 'monitor' in D:
        n = len(get('monitor', 'rows') or [])
        need(n >= MIN_COUNT['monitor'], f'크로스에셋 표가 {n}행뿐이다')
    if 'timing' in D:
        for side, size in (('bottom', 8), ('hot', 5)):
            conds = get('timing', 'boards', side, 'conds') or []
            need(len(conds) == size, f'{side} 신호판 조건이 {len(conds)}개다(있어야 할 수 {size})')
    if 'timing' in D:
        need(bool(get('timing', 'alert')), '투기 온도계가 빠졌다(build_alert 실패)')
    if 'sector' in D:
        for key in ('ratios', 'regions'):
            n = len(get('sector', key) or [])
            need(n >= MIN_COUNT[key], f'섹터 {key} 가 {n}개뿐이다')
    if 'trend' in D:
        need(bool(get('trend', 'idx')), '추세추종 지수 표가 비었다')
    if 'short' in D:
        need(bool(get('short', 'pairs')), '숏커버 페어가 비었다')
    if 'status' in D:
        n = get('status', 'n_series') or 0
        need(n >= MIN_COUNT['series'], f'계열이 {n}개뿐이다')
    if 'catalog' in D:
        n = len(D['catalog']) if isinstance(D['catalog'], list) else 0
        need(n >= MIN_COUNT['catalog'], f'계열 목록이 {n}개뿐이다')
    n = sum(1 for _ in (data / 's').glob('*.json')) if (data / 's').is_dir() else 0
    need(n >= MIN_COUNT['files'], f'계열 파일(s/)이 {n}개뿐이다')


def check(data=None, report=None):
    """(오류 목록, 경고 목록)"""
    data, report = Path(data or config.DATA), Path(report or REPORT)
    errors, warns = [], []
    built = check_report(report, errors, warns)
    D = load_data(data, errors)
    if built:
        for name in STAMPED:
            if name in D:
                got = D[name].get('built') if isinstance(D[name], dict) else None
                if got != built:
                    errors.append(f'빌드 시각이 다르다: {name}.json = {got}, 이번 실행 = {built}')
    check_content(D, data, errors)
    return errors, warns


def main():
    errors, warns = check()
    ci = '::{}::' if 'GITHUB_ACTIONS' in __import__('os').environ else '{}: '
    for w in warns:
        print(ci.format('warning') + w)
    for e in errors:
        print(ci.format('error') + e)
    print(f'gate: {"배포 차단" if errors else "통과"} (오류 {len(errors)}, 경고 {len(warns)})')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
