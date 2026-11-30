"""GPU 임대가격 → macro.db (2026-11-30 사용자: 매일 GPU 임대가격 변화를 범스매크로에).

  python3 collect_gpu.py [--force]     # 3시간 안에 받았으면 건너뛴다(--force 면 다시)

세 갈래로 받는다. 하나가 실패해도 나머지는 계속한다.
① GetDeploying 공개 자료(CC BY 4.0, 출처 표시 조건): 클라우드 약 100곳의 GPU 1장·1시간 온디맨드 가격 '주간 중앙값'.
   1년치(53주) 이력이 있어 이것을 본 계열로 쓴다. 이번 주 값은 매일 다시 계산돼 바뀐다(주 시작 월요일 날짜로 저장).
② Vast.ai 장터: 지금 빌릴 수 있는(비어 있는) 검증된 온디맨드 매물의 1장당 중앙값과 빈 GPU 수. 매일 쌓는다(이력은 2026-11-30부터).
   빈 GPU 수가 줄면 그만큼 빌려 갔다는 뜻 — 수급이 빡빡해지는 신호. 한 번에 최대 64건만 돌려줘 표본이 작다(H100 은 10건 안팎).
③ RunPod 게시가(보안 클라우드): 가격표라 자주 안 바뀌지만, 바뀐 날이 곧 '가격 인상·인하' 사건이다. 매일 쌓는다.
"""
import io
import json
import sys
import time
import warnings
from datetime import datetime, timedelta, timezone

import requests

import store

warnings.filterwarnings('ignore')
KST = timezone(timedelta(hours=9))
UA = {'User-Agent': 'Mozilla/5.0 (beoms-macro)', 'Accept': 'application/json'}
EVERY_H = 3
# 화면에 쓰는 이름: (GetDeploying slug, Vast.ai gpu_name, RunPod id)
GPUS = {
    'h100': ('H100', 'nvidia-h100', 'H100 SXM', 'NVIDIA H100 80GB HBM3'),
    'h200': ('H200', 'nvidia-h200', 'H200', 'NVIDIA H200'),
    'b200': ('B200', 'nvidia-b200', 'B200', 'NVIDIA B200'),
    'b300': ('B300', 'nvidia-b300', None, 'NVIDIA B300 SXM6 AC'),
    'gb200': ('GB200', 'nvidia-gb200', None, None),
    'a100': ('A100', 'nvidia-a100', 'A100 SXM4', 'NVIDIA A100-SXM4-80GB'),
    'l40s': ('L40S', 'nvidia-l40s', 'L40S', 'NVIDIA L40S'),
    'pro6000': ('RTX PRO 6000', 'nvidia-rtx-pro-6000', 'RTX PRO 6000 WS', 'NVIDIA RTX PRO 6000 Blackwell Server Edition'),
    'rtx5090': ('RTX 5090', 'nvidia-rtx-5090', 'RTX 5090', 'NVIDIA GeForce RTX 5090'),
    'rtx4090': ('RTX 4090', 'nvidia-rtx-4090', 'RTX 4090', 'NVIDIA GeForce RTX 4090'),
    'mi300x': ('MI300X', 'amd-mi300x', None, 'AMD Instinct MI300X OAM'),
}
GRP = 'GPU 임대가격'


def getdeploying(c, today):
    import pandas as pd
    r = requests.get('https://getdeploying.com/dataset/gpu-prices/weekly.csv', headers=UA, timeout=60)
    r.raise_for_status()
    d = pd.read_csv(io.StringIO(r.text))
    d = d[d.billing_type == 'ON_DEMAND']
    n = 0
    for k, (name, slug, _, _) in GPUS.items():
        x = d[d.gpu_slug == slug].sort_values('date')
        if x.empty:
            continue
        n += store.put(c, f'gpu:gd:{k}', [(str(a), float(b)) for a, b in zip(x.date, x.median_price)],
                       name=f'{name} 임대가격 (클라우드 중앙값)', grp=GRP, unit='$/시간', source='GetDeploying (CC BY 4.0)', freq='주간', use='섹터', diff=0, dec=2,
                       note='GPU 1장·1시간 온디맨드 가격의 공급사 중앙값. 이번 주 값은 매일 바뀐다')
        n += store.put(c, f'gpu:gd:{k}:d', [(today, float(x.median_price.iloc[-1]))],     # 날마다 본 이번 주 중앙값 → 매일 변화
                       name=f'{name} 임대가격 (클라우드 중앙값, 매일 기록)', grp=GRP, unit='$/시간', source='GetDeploying (CC BY 4.0)', freq='매일', use='섹터', diff=0, dec=2,
                       note='그날 받은 이번 주 중앙값. 2026-11-30부터 쌓는다')
        n += store.put(c, f'gpu:gd:{k}:n', [(str(a), float(b)) for a, b in zip(x.date, x.provider_count)],
                       name=f'{name} 가격을 낸 클라우드 수', grp=GRP, unit='곳', source='GetDeploying (CC BY 4.0)', freq='주간', use='섹터', diff=1, dec=0)
    return n


def vast(c, today):
    import statistics as st
    n = 0
    for k, (name, _, g, _) in GPUS.items():
        if not g:
            continue
        q = {'verified': {'eq': True}, 'rentable': {'eq': True}, 'rented': {'eq': False}, 'type': 'on-demand', 'gpu_name': {'eq': g}, 'limit': 1000}
        r = requests.put('https://console.vast.ai/api/v0/search/asks/', json={'q': q}, headers=UA, timeout=60)
        r.raise_for_status()
        o = [x for x in r.json().get('offers', []) if x.get('num_gpus') and x.get('dph_total')]
        if len(o) < 3:
            continue
        per = [x['dph_total'] / x['num_gpus'] for x in o]
        n += store.put(c, f'gpu:vast:{k}', [(today, st.median(per))], name=f'{name} 장터 호가 (Vast.ai 중앙값)', grp=GRP, unit='$/시간', source='Vast.ai', freq='매일', use='섹터', diff=0, dec=2,
                       note='지금 빌릴 수 있는 검증 매물의 1장당 시간 가격 중앙값(최대 64건)')
        n += store.put(c, f'gpu:vast:{k}:free', [(today, sum(x['num_gpus'] for x in o))], name=f'{name} 장터 빈 GPU 수 (Vast.ai)', grp=GRP, unit='장', source='Vast.ai', freq='매일', use='섹터', diff=1, dec=0,
                       note='줄면 빌려 갔다는 뜻(수급이 빡빡). 한 번에 최대 64건까지만 보여 상한이 있다')
        time.sleep(0.5)
    return n


def runpod(c, today):
    r = requests.post('https://api.runpod.io/graphql', json={'query': 'query { gpuTypes { id securePrice } }'}, headers=UA, timeout=60)
    r.raise_for_status()
    px = {g['id']: g['securePrice'] for g in r.json()['data']['gpuTypes']}
    n = 0
    for k, (name, _, _, rid) in GPUS.items():
        v = px.get(rid) if rid else None
        if v:
            n += store.put(c, f'gpu:runpod:{k}', [(today, v)], name=f'{name} 게시가 (RunPod)', grp=GRP, unit='$/시간', source='RunPod', freq='매일', use='섹터', diff=0, dec=2,
                           note='보안 클라우드 온디맨드 가격표. 바뀐 날이 가격 인상·인하')
    return n


def main():
    c = store.connect()
    last = c.execute("SELECT max(fetched_at) FROM meta WHERE key LIKE 'gpu:%'").fetchone()[0]
    if last and '--force' not in sys.argv and datetime.now() - datetime.strptime(last, '%Y-%m-%d %H:%M') < timedelta(hours=EVERY_H):
        print(f'gpu: 건너뜀 — {EVERY_H}시간에 한 번(마지막 {last[11:]})')
        return 0
    today = datetime.now(KST).strftime('%Y-%m-%d')
    out = []
    for name, fn in (('gpu.getdeploying', lambda: getdeploying(c, today)), ('gpu.vast', lambda: vast(c, today)), ('gpu.runpod', lambda: runpod(c, today))):
        try:
            n = fn()
            c.commit()
            store.log(c, name, n > 0, f'{n}행')
            out.append(f'{name} {n}')
        except Exception as e:
            store.log(c, name, False, f'{type(e).__name__}: {e}')
            out.append(f'{name} 실패({type(e).__name__})')
    print('gpu:', ' · '.join(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
