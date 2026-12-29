#!/bin/zsh
# 맥에서 하루 네 번(launchd com.kimbob.beomsmacro.kofia): 금투협(freesis) 신용잔고·예탁금·반대매매 최근 60일을 받아
# 저장소 inputs/kofia.json 으로 바로 올린다(GitHub API — 맥의 작업 폴더·git 은 건드리지 않음).
# 금투협이 2026-11-27 부터 GitHub 서버 접속을 막아서, 클라우드 수집(collect_kr.py)은 이 파일이 DB 보다 새로우면 그것으로 채운다.
cd "$HOME/Beom's Macro" || exit 1
mkdir -p logs
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
# Homebrew 기본 python3 이 새 판으로 바뀌면 패키지가 없어 수집이 멈춘다(2026-12-13 3.15 로 바뀜) → requests 가 깔린 것을 골라 쓴다
PY=""
for p in /opt/homebrew/bin/python3.14 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3 python3; do
  if "$p" -c 'import requests' 2>/dev/null; then PY="$p"; break; fi
done
{
  echo "=== $(date '+%F %T')"
  if [ -z "$PY" ]; then
    echo "requests 가 깔린 python3 을 찾지 못했다"
  elif "$PY" collect_kr.py --kofia-export; then
    repo=kimbob0604-cmyk/beoms-macro
    new=$(base64 < logs/kofia.json | tr -d '\n')
    sha=$(gh api "repos/$repo/contents/inputs/kofia.json" -q .sha 2>/dev/null)
    old=$(gh api "repos/$repo/contents/inputs/kofia.json" -q .content 2>/dev/null | tr -d '\n' | base64 -d 2>/dev/null | python3 -c 'import json,sys;print(json.dumps(json.load(sys.stdin)["rows"],sort_keys=True))' 2>/dev/null)
    cur=$(python3 -c 'import json;print(json.dumps(json.load(open("logs/kofia.json"))["rows"],sort_keys=True))')
    if [ "$old" = "$cur" ]; then
      echo "바뀐 것 없음"
    else
      gh api -X PUT "repos/$repo/contents/inputs/kofia.json" -f message="맥 수집 $(date '+%F %H:%M'): 금투협 신용·예탁금·반대매매 (GitHub 서버에서 막힘)" \
        -f content="$new" ${sha:+-f} ${sha:+sha=$sha} -q .commit.sha && echo "올림"   # zsh 는 ${…} 를 단어로 나누지 않아 -f 와 값을 따로 펼친다(한 덩어리로 넘기면 ' sha' 가 되어 2026-11-30 17:50 부터 422)
    fi
  fi
} >> logs/mac_kofia.log 2>&1
