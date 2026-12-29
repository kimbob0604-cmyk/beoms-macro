"""매일 갱신: 수집 → 빌드. 클라우드(GitHub Actions daily.yml)가 약 30분마다 돌린다(gpu, ref 는 07시와 19시 차례만).

  python3 run_daily.py          # 전부
  python3 run_daily.py --build  # 빌드만

수집기 하나가 실패해도 나머지는 계속하고, 실패는 status.json 에 남아 화면 위에 경고로 뜬다.
한국 폭 지표는 KRX Open API(다음 날 08시쯤)에서 전 종목 일봉을 직접 받아 채운다. 신용잔고·예탁금은 금융투자협회가 하루 늦게 올린다.
KRX 선물·옵션도 다음 날 아침에 올라온다. 외국인 선물 순매수는 장 마감 뒤(15:50 이후) 실행 때 그날 값 한 점을 쌓는다(과거를 내주는 곳이 없다).
"""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import gate

ROOT = Path(__file__).resolve().parent
JOBS = [('market', ['collect_market.py']), ('vol', ['collect_vol.py']), ('breadth', ['collect_breadth.py']), ('trend', ['collect_trend.py']),
        ('fred', ['collect_fred.py']), ('kr', ['collect_kr.py']), ('sent', ['collect_sent.py']), ('ib', ['collect_ib.py']), ('deriv', ['collect_deriv.py']),
        ('gpu', ['collect_gpu.py']), ('ref', ['collect_ref.py']), ('alert', ['collect_alert.py']), ('alert_calc', ['alert_calc.py']), ('liq', ['collect_liq.py']), ('cpi', ['collect_cpi.py']), ('hist', ['collect_hist.py']),
        ('rates', ['collect_rates.py']), ('snap', ['collect_snap.py'])]     # gpu·ref 는 07·19시 차례에만 실제로 부른다(slot.py)


def main():
    log = ROOT / 'logs' / f'{datetime.now():%Y-%m-%d}.log'
    log.parent.mkdir(exist_ok=True)
    jobs = [] if '--build' in sys.argv else JOBS
    built = None                                   # build 를 부르기 직전에 정해 build 와 build_short 가 같이 쓴다
    env = dict(os.environ)
    results = {}                                  # gate.py 가 읽는 이번 실행 결과
    report = log.parent / 'run_report.json'
    report.unlink(missing_ok=True)                # 중간에 죽으면 앞 실행 보고가 남지 않게
    bad = 0
    with log.open('a', encoding='utf-8') as f:
        for name, cmd in [*jobs, ('build', ['build.py']), ('build_short', ['build_short.py']), ('build_sim', ['build_sim.py']), ('build_regime', ['build_regime.py']), ('build_desk', ['build_desk.py']), ('ledger', ['ledger.py'])]:   # build_short 는 build 뒤 (build 가 catalog 를 새로 쓴 뒤 바스켓 계열을 더한다). build_sim 과 ledger(판정 원장)는 실패해도 배포를 막지 않는다(gate.BUILDS 에 없다)
            f.write(f'\n[{datetime.now():%H:%M:%S}] {name}\n')
            f.flush()
            if name == 'build':
                built = env['MACRO_BUILT'] = datetime.now().strftime('%Y-%m-%d %H:%M')
            try:
                r = subprocess.run([sys.executable, *cmd], cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=1800)
            except subprocess.TimeoutExpired:
                f.write('시간 초과(30분)\n')
                r = subprocess.CompletedProcess(cmd, 124)
            results[name] = r.returncode
            if r.returncode:
                bad += 1
                if not name.startswith('build') and name != 'ledger':       # 수집 실패를 기록 (build 가 status.json 에 싣는다)
                    import store
                    store.log(store.connect(), name, False, f'종료 코드 {r.returncode}')
            print(f'{name}: {"정상" if not r.returncode else f"실패({r.returncode})"}')
        report.write_text(json.dumps({'built': built, 'jobs': results}), encoding='utf-8')
        blocked = gate.check()[0] if jobs else []      # 배포가 막힐 데이터로는 알림도 보내지 않는다(보냈다는 기록도 남기지 않아 다음 정상 실행이 보낸다)
        if blocked:
            f.write(f'\n[{datetime.now():%H:%M:%S}] 배포 점검에 걸려 알림과 차트북을 건너뜀: {"; ".join(blocked)[:600]}\n')
            print('알림: 배포 점검에 걸려 건너뜀')
        elif jobs:    # 알림(꺼져 있으면 아무것도 보내지 않는다)
            subprocess.run([sys.executable, 'alert.py'], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, timeout=600)   # 정기 보고는 차트 캡처로 1~2분
            f.write(f'\n[{datetime.now():%H:%M:%S}] brief\n')
            f.flush()
            subprocess.run([sys.executable, 'brief.py'], cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=300)      # 세 층 글(기본은 화면에만, MACRO_TG_TIERS=me 면 본인에게도)
            f.write(f'\n[{datetime.now():%H:%M:%S}] chartbook\n')
            f.flush()
            subprocess.run([sys.executable, 'chartbook.py', 'auto'], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, timeout=600)   # 07시대 하루 한 번(야데니식 차트북)
    if '--report' in sys.argv:      # 출처별로 됐는지·막혔는지 (클라우드 시험용)
        import sqlite3
        c = sqlite3.connect(ROOT / 'db' / 'macro.db')
        print('\n출처별 결과 (오늘):')
        for at, job, ok, msg in c.execute("SELECT max(at), job, ok, msg FROM runlog WHERE at>=date('now','localtime') GROUP BY job ORDER BY job"):
            print(f'  {"됨  " if ok else "막힘"} {job:14s} {at[11:16]}  {msg}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
