# Beom's Macro

매크로 전용 대시보드. 시장 전체의 위치(흐름·타이밍·비중·섹터)만 본다. Beom's Dashboard 와는 별도 사이트이고, 모든 화면은 이 안에서만 구현한다.
계획·지표별 출처 검증: `~/Beom's Dashboard/docs/macro-plan.md`.

구조: Python 수집기 → SQLite(`db/macro.db`) → `public/data/*.json` → 프레임워크 없는 정적 화면.

```bash
python3 run_daily.py            # 수집 8종(시세·변동성·한국 폭·FRED·한국 금리/수급·심리/포지션·IB 재료·파생) → 빌드. 하루 세 번 launchd 가 돌린다
python3 run_daily.py --build    # 빌드만
python3 serve.py                # http://127.0.0.1:8770 (이 컴퓨터에서만)

python3 collect_market.py [--full]    # 지수·변동성·금리·환율·원자재·ETF·해외 종목 (Yahoo Finance). 처음 받는 계열·--full 은 2005년부터, 그 뒤 최근 3개월
python3 collect_vol.py [--days N]     # VIX 기간구조(CBOE) + VKOSPI(KRX Open API, 하루치씩 → --days 로 과거 채우기)
python3 collect_breadth.py [--full]   # 한국 폭 지표(ADR·볼밴·RSI·신고가/신저가·이평선 위 비율) + 업종별 과매도 지도 + 페어용 종목 계열
python3 collect_fred.py [--full]      # 미국 금리·신용 스프레드·유동성·경기 (FRED). 순유동성·CP 스프레드·SOFR−IORB 는 여기서 계산
python3 collect_kr.py [--full]        # 한국 금리(ECOS) · 신용잔고·예탁금·반대매매(금융투자협회) · 중국 신용잔고(이스트머니)
python3 collect_sent.py               # CNN·크립토 공탐지수 · DIX/GEX · CBOE 풋콜 · S&P500 PER(multpl) · CFTC 포지션
python3 collect_trend.py [--seed]     # 추세추종: 지수 종가·거래량, 트렌드 템플릿·와인스타인 단계 비율(한국 전 종목·S&P500), 통과 종목 (--seed: 맥에서 과거 이력 → seed_trend.json.gz)
python3 collect_ib.py [--full]        # 국가 ETF 43개(글로벌 폭) · 나스닥÷NYSE 거래량 · 미국 공매도 잔고(FINRA)
python3 collect_deriv.py [krx|kis|opt] [--full]   # KRX 선물·옵션 일별 · 한국투자증권 대차/공매도/선물 수급 · 미국 옵션 체인. 처음엔 선물 750일·옵션 500일(10분쯤)
python3 build.py                      # 화면용 JSON (build2.py = 비중·수급·공탐지수·AI 크레딧, build3.py = IB 지표판·CTA 모델·파생·평단)
```

## 1단계 (2026-11-18)

| 탭 | 내용 |
|---|---|
| 오늘 (흐름) | 국면(위험선호 × 유동성·크레딧), 바닥·과열 신호 요약, 오늘 바뀐 것, 전일 미국 → 한국 민감도, 크로스에셋 모니터 42개 |
| 타이밍 | 바닥 신호판(6개 조건)·과열 신호판(5개), 과거 근거(2011년 이후 신호 뒤 KOSPI 1·3·6·12개월 수익률 vs 아무 날), ADR·볼밴 하단·RSI·신저가·이평선 위 비율·VIX 기간구조·VKOSPI 차트 |
| 섹터 | 상대강도 비율 14개, 지역·지수 수익률, 한국 업종별 과매도 지도(68개 업종 → 누르면 같은 화면에서 종목 목록) |
| 페어·상관 | 아무 두 계열 겹쳐 보기(수준·일간·주간 상관, 롤링 상관, 선행·후행, 괴리 z), 기본 페어, 닮은 지표 찾기, 지수 9개 주간 상관 히트맵 |
| 지표 사전 | 용도 배지·정의·식·읽는 법·출처, 계열별 기준일, 수집 기록 |

- 모든 지표 카드에 용도 배지(흐름·타이밍·비중·섹터), '지금 읽으면' 한 줄, 기준일 표시. 기준일이 5일 넘게 지나면 '늦음'. 머리의 상태 표시(정상·갱신 중·오류·오래됨 — 데이터가 12시간 넘게 지남)와 경고 띠가 수집 실패·받기 실패를 모든 탭에서 알린다(public/js/ui.js).
- 자료: `assets.py`(시세 계열 목록), `glossary.py`(지표 정의). 한국 종목 일봉·업종·지수는 기존 대시보드 DB(`history.db`·`dashboard.db`)를 **읽기만** 한다.
- 열쇠(KRX Open API)는 이 폴더 `.env` → 없으면 기존 프로젝트의 것을 이름으로 찾아 읽는다(`config.key`).

## 계산 메모

- 보통주만(코드 끝자리 0), 스팩 제외. RSI 는 거래 없는 날·상장폐지 뒤를 비운다(ewm 이 직전 값을 이어 붙이는 것 방지).
- '상위 5%' 기준은 그날 이전 750거래일로만 계산한다(미래 값 미사용). 신호 사건은 20거래일 안의 반복을 한 번으로 센다.
- 한국 폭 지표는 KRX Open API(다음 날 08시쯤)에서 빠진 날의 전 종목 일봉을 직접 받아 채운다(`kr_px`).
- 국면의 '유동성·크레딧' 축(2단계부터): 하이일드·CCC 스프레드 60일 변화(역), 연준 순유동성 13주 변화, NFCI(역), 달러 60일 변화(역), 실질금리 60일 변화(역)의 백분위 평균.
- 한국판 공탐지수·AI 크레딧 스트레스: 각 항목을 '그날까지의 최근 500일 중 몇 %'로 바꿔 평균(항목 4개 이상 있을 때만).
- ICE BofA 스프레드는 FRED 가 최근 3년치만 준다(2023-11~). 풋콜·PER 는 과거 값이 없어 하루씩 쌓는다.
- '늦음' 기준은 주기별: 매일 5일 · 주간 12일 · 격주 35일 · 월간 100일 · 분기 250일.
- 위험선호 지수(RAI식): 쌍마다 3개월 로그 상대수익률 → 최근 3년(756일) 평균·표준편차로 z → 평균(쌍 6개 이상일 때). '하위 5% 선'은 그날까지의 값으로만 정한다.
- CTA 추정 포지션: sign(P ÷ P[n일 전] − 1) 의 평균(n = 20·60·125·250) × min(1, 15% ÷ 60일 변동성). 신호가 바뀌는 가격 = 내일 신호의 기준(오늘 기준 n−1일 전 종가). 표의 매수·매도 표시는 오늘 신호라 기준가와 1거래일 어긋날 수 있다. 설명력은 자산마다 위험을 같게, 자산군 4개를 같은 비중으로 둔 포트폴리오의 주간 수익률과 CTA ETF 를 비교한다.
- 누적 VWAP: 기준일부터 Σ거래대금 ÷ Σ(거래대금 ÷ 수정 VWAP). 수정은 등락률을 거꾸로 곱해 마지막 종가에 맞춘다(분할·권리락 반영). 주체별 평단은 순매수한 날의 (순매수 수량 × 그날 VWAP) 평균 — 추정.
- 페어 z-점수: ln(A÷B) 의 250일 평균·표준편차. 과거 근거는 |z|≥2 인 날 반대로 서서 60거래일 들고 있었을 때(20일 안의 반복은 한 번).
- KRX 선물·옵션은 날짜별로 받고 `drv_done` 에 받은 날을 적어 이어받는다(값과 표시를 같이 저장). 통화 스왑 대용 = 달러선물 (차근월 ÷ 근월 − 1) 연율 − (CD 91일 − SOFR).

## 예약 (launchd)

2026-11-20 부터 **꺼 둠** — 수집은 클라우드(`.github/workflows/daily.yml`)가 같은 시각에 한다. 맥에서 최신을 보려면:

```bash
python3 sync.py pull && python3 run_daily.py --build      # 클라우드 DB 를 받아 로컬 화면(8770)을 다시 만든다
```

맥 예약을 다시 켜야 할 때(클라우드가 막혔을 때 등): `cp launchd/com.kimbob.beomsmacro.daily.plist ~/Library/LaunchAgents/ && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.kimbob.beomsmacro.daily.plist` — 단, 맥에서 모은 값은 `sync.py push` 를 해야 클라우드로 간다(클라우드가 그 사이 쌓은 값은 덮인다).

## 2단계 (2026-11-19)

| 탭 | 내용 |
|---|---|
| 비중 (새) | 국면의 유동성·크레딧 축 구성, 내 비중표(국면별 주식 비중을 직접 적음 — 브라우저 저장), 미국 신용 스프레드 6등급, 연준 순유동성·NFCI, 미국 금리(실질금리·기대인플레·기간프리미엄), 자금시장 스트레스, 한국 금리·회사채 스프레드, 주식위험프리미엄(숫자를 바꾸면 다시 계산), 경기 6개 |
| 수급 (새) | 한국 신용잔고·반대매매·예탁금(과거 근거 포함), 중국 신용잔고, CFTC 선물 포지션 7종(레버리지 펀드·자산운용, 3년 백분위), DIX·GEX(과거 근거 포함) |
| AI 크레딧 (새) | AI 크레딧 스트레스 지수(8항목), 기업 8곳의 주가·낙폭과 5년 CDS 보도값(화면에서 직접 추가 가능), 등급별 스프레드, 사모대출·레버리지론 ETF |
| 타이밍 | 한국판 공탐지수(8항목)·CNN 공탐지수·풋콜, 극단 공포·탐욕 뒤 KOSPI 과거 근거 추가 |
| 오늘 | 국면의 유동성·크레딧 축을 실제 스프레드·순유동성으로 교체, 새 경보(공탐지수 25·75, 하이일드 20일 +50bp, 신용잔고 5일 −3%, DIX 45%, 10년−2년 역전, 스트레스 80) |
| 페어·상관 | 기본 페어 8개 추가(KOSPI vs 한국·중국 신용잔고, S&P500 vs 하이일드 스프레드, 나스닥 vs 순유동성 등) |

- CDS 보도값은 `cds_input.json` 에 날짜·출처와 함께 한 줄씩 추가한다(개별 기업 CDS 는 무료 매일 자료가 없다).
- 열쇠: `FRED_KEY`, `ECOS_KEY`, `KRX_API_KEY` (`config.key` 가 기존 프로젝트에서 이름으로 찾는다).
- 과거 근거에서 나온 것: 한국판 공탐지수 극단 공포(20 이하)·신용잔고 급감은 그것만으로는 '아무 날'을 이기지 못했다 → 화면에 그대로 적어 둠.

## 3단계 (2026-11-20)

| 탭 | 내용 |
|---|---|
| IB 지표판 (새) | 하우스별 지표의 원래 정의와 우리가 만든 범위 표, 위험선호 지수(RAI식, 쌍 13개), 글로벌 폭 규칙(BofA식, 국가 ETF 43개), 패닉/유포리아식 지수(씨티식, 9개 중 6개) — 각각 구성요소·식·과거 근거 |
| 파생·평단 (새) | KOSPI200 선물 베이시스, 대차잔고, 종목별 공매도 비중·평단(45종목), VWAP·누적 VWAP·주체별 평단(시총 상위 30), KOSPI200 옵션 풋콜·스큐·행사가별 미결제, 미국 종목별 풋콜·내재변동성, 미국 공매도 잔고, 롱숏 페어 12개(z-점수·반감기·베타·과거 근거), 롱숏 쏠림, 통화 스왑 대용 |
| 수급 | CTA 추정 포지션(자산 13개, 신호가 바뀌는 가격, 실제 CTA ETF 와의 상관, 과거 근거), 변동성 제어 펀드 추정 노출 |
| 타이밍 | 바닥 신호판 6개 → 8개(반대매매 비중 상위 5%, 신용잔고 5일 −3% 추가 — 금융투자협회 자료가 하루 늦어 전날 값으로 판정) |
| 오늘 | 위험선호 지수·글로벌 폭·패닉/유포리아·CTA 요약, 새 경보(RAI ±1, 글로벌 폭 88%, CTA 매수/매도 전환, 베이시스 부호 전환, 대차잔고 5일 −3%) |
| 페어·상관 | 기본 페어 8개 추가(S&P500 vs 위험선호 지수·CTA, KOSPI vs 대차잔고·베이시스·풋콜 등) |

- 시세 계열을 2005년부터로 늘렸다(과거 근거용). 열쇠 추가: `KIS_APP_KEY`·`KIS_APP_SECRET`(조회 전용). 토큰은 다른 프로젝트가 받아 둔 캐시를 먼저 읽고, 없을 때만 새로 받아 이 폴더 `.cache/` 에 둔다.
- 과거 근거에서 나온 것: ① 위험선호 지수가 하위 5% 선 아래로 간 뒤(16번) S&P500 은 네 기간 모두 아무 날보다 좋았다 ② BofA 글로벌 폭 88% 신호는 1~6개월은 아무 날과 비슷했고 12개월 뒤에만 차이 ③ CTA 매도 전환 뒤 KOSPI 는 네 기간 모두 아무 날보다 낮았다(추세가 이어지는 시장) ④ 패닉/유포리아식의 패닉 신호는 4번뿐이라 통계로 못 쓴다 ⑤ 페어 되돌림은 이긴 비율이 대부분 50%대.
- 한계: 외국인 지수선물 순매수는 과거를 내주는 곳이 없어 16:40 실행 때 하루 한 점씩 쌓는다. 미국 종목별 풋콜·내재변동성도 오늘부터 쌓는다. 대차잔고는 3년치. AAII 설문은 자동 요청이 막혀 있어 뺐다. 대차 수수료·스왑(CFD·TRS) 물량·금리 스왑·공식 스왑포인트는 무료 출처가 없다.

## 4단계 (2026-11-20~) — 다른 주소 · 맥이 꺼져도 갱신 · 알림

저장소 https://github.com/kimbob0604-cmyk/beoms-macro (공개, 2026-11-20), 주소 https://kimbob0604-cmyk.github.io/beoms-macro/ (Pages = Actions 배포). 2026-11-20 19:43 첫 클라우드 실행·배포 성공(비밀값 7개 등록, 출처 전부 클라우드에서 됨). 이제 DB 의 기준은 클라우드다 — 맥에서는 `python3 sync.py pull` 로 받아 보고, `sync.py push` 는 다시 하지 않는다(클라우드가 쌓은 값을 덮는다).

```bash
python3 seed.py                       # (맥) 기존 대시보드 DB 에서 종목 일봉·이름·업종·수급을 macro.db 로 옮긴다. 클라우드로 넘기기 전에 한 번
MACRO_STANDALONE=1 python3 run_daily.py --report   # 기존 DB 없이 혼자 돌기(클라우드와 같은 경로) + 출처별 결과
python3 sync.py push | pull | status  # macro.db 를 저장소 릴리스 첨부로 올리고 받기 (압축·암호화, MACRO_DB_PASS)
python3 site_crypt.py _site           # 데이터를 암호로 잠근 배포본 (MACRO_PASS). 확인: python3 serve.py 8771 _site
python3 alert.py --dry                # 텔레그램으로 보낼 내용 미리 보기 (실제 발송은 MACRO_TG_ENABLED=1 일 때만)
```

- **혼자 돌기**(`config.STANDALONE`: 기존 대시보드 DB 가 없거나 `MACRO_STANDALONE=1`): 한국 폭 지표·업종 지도·페어·VWAP·주체별 평단을 `macro.db` 의 `kr_px`(전 종목 330거래일, 시총 상위 400은 780거래일, 페어·공매도 종목은 2012년부터)·`kr_name`·`kr_sector`·`kr_flow` 로 계산한다. 새 날은 KRX Open API(전 종목 일별, 다음 날 아침)와 한국투자증권 API(주체별 순매수)가 덧붙인다. 폭 지표는 330거래일로 계산해 마지막 70일쯤만 덮어쓴다.
  - 확인(11-20): 기존 DB 를 쓴 결과와 같은 날짜에서 폭 지표 차이 최대 0.08%p, 페어 z-점수·공매도 표 동일. HOME·`.env` 를 가린 사본 폴더에서 수집 8종 + 빌드 통과(약 3분).
  - 달라지는 점: 클라우드는 그날 전 종목 종가를 다음 날 아침에야 받는다 → 한국 폭 지표가 16:40·21:30 실행에서는 전날 기준이다(맥은 대시보드 DB 덕에 당일).
- **DB 이어 주기**: 릴리스 `macrodb` 에 `macro.db.xz.enc`(101MB → 35MB) + `meta.json`. 워크플로는 받기 → 수집 → 빌드 → 올리기. 한 번에 하나만 돈다.
- **암호 배포**: `site_crypt.py` 가 `public/data/**` 를 파일마다 AES-256-GCM 으로 잠가 `_site/data/**.enc` 로 두고 `mu.js` 의 `LOCKED` 를 켠다. 화면은 암호를 물어 브라우저 안에서 풀고 열쇠를 그 기기에 기억한다. salt 는 `lock_salt.txt`(비밀 아님).
- **워크플로** `.github/workflows/daily.yml`: 30분마다(20분 안에 올렸으면 건너뜀, 2026-11-24~). 배포가 '아티팩트 0개'로 실패하면 두 번 더 시도. KIS 토큰은 DB kv 표에 두고 다시 씀, 수동 실행에 `force`·`dry`(올리지 않고 출처별 결과만).
- **알림**: 2026-11-20 켬 — 봇 `@Beomjun_Macro_bot`, 1:1 대화로 보낸다(클라우드 실행 뒤, 새로 바뀐 것만). 클라우드는 `MACRO_TG_TOKEN` 이 있으면 켠다 — 끄려면 그 비밀값을 지운다(`MACRO_TG_ENABLED` 비밀값은 쓰지 않는다: 값 '1' 이 실행 기록의 숫자 1 을 모두 가려서). 맥에서 직접 보낼 때만 `.env` 에 `MACRO_TG_ENABLED=1`.
- **비밀값**(직접 등록): `KRX_API_KEY` · `FRED_KEY` · `ECOS_KEY` · `KIS_APP_KEY` · `KIS_APP_SECRET` · `MACRO_PASS` · `MACRO_DB_PASS`. 알림: `MACRO_TG_ENABLED=1` · `MACRO_TG_TOKEN` · `MACRO_TG_CHAT`. 맥에서 `sync.py`·`site_crypt.py` 를 쓰려면 이 폴더 `.env` 에도 두 암호를 적는다.
- 남은 순서: 비밀값 등록(`gh secret set <이름> -R kimbob0604-cmyk/beoms-macro`) + 이 폴더 `.env` 에 `MACRO_PASS`·`MACRO_DB_PASS` → 맥에서 `sync.py push` → 워크플로 `dry` 로 출처 시험 → 실제 실행·배포 확인 → 맥 예약 작업 끄기 → 알림 봇·방 정해 켜기.

## 운용 일지 (2026-11-28~, 맥 전용) — 위클리 개편 계획: `~/Beom's Dashboard/docs/weekly-workflow-plan.md`

개인 기록은 전부 `private/`(git 제외)에 둔다. 이 저장소가 공개라서다.

```bash
python3 journal.py add --due 2026-12-04 --kind 이벤트 --text "..." --cond "idx:KOSPI >= 5392"   # 판단 로그
python3 journal.py auto && python3 journal.py md --from 2026-11-30 --to 2026-12-06            # 채점 초안 → 위클리 부록 B
python3 journal.py grade J0001 오답 "11/27 바닥 신호 2개"                                       # 판정은 사람이
python3 paper.py set 2026-11-28 000660 10 "이유"     # 모의 롱온리 펀드: 판단일 코드 목표%(0~100, 0 청산, 숏 없음), 다음 거래일 시가 체결
python3 paper.py stance 2026-11-28 "중립"            # 그 주 기조 (매매 없이도 남김, 위클리 표 위에 나옴)
python3 paper.py neutral 2026-11-28                  # BM 비중 그대로 (KODEX 200·KODEX 코스닥150)
python3 paper.py md && python3 paper.py chart        # 위클리 2절 표·차트: 혼합 BM 대비 초과수익, 편입비, OW/UW, 액티브 셰어
python3 yri.py capture                               # 야데니 차트 개인 공부용 캡처 (공유·배포 금지, yri.py 도 git 제외)
```

- 판단 로그 조건 값: `idx:KOSPI`(대시보드 history.db), macro.db series key(`px:vix`, `kr:forced_pct`…), `board:bottom`·`board:hot`(timing.json). 숫자 조건은 자동 초안만 내고 판정은 `grade`.
- 모의 펀드(롱온리)는 시작일(2026-11-30) 이전·마지막 장 이전 판단을 받지 않는다(사후 편향 방지). 목표 합계 100% 초과·음수는 거부. BM = KOSPI200 94 · KOSDAQ150 6 (구성 종목 시총 비중). 지수 시가·종가: K200 네이버, KQ150 KRX Open API. 종목은 history.db, 없으면 네이버 일봉. BM 종목 비중은 KBJ 의 KODEX 200·KODEX 코스닥150 PDF(`private/paper/pdf/` 캐시). 비용 편도 15bp.
- 로컬 값이 최신이어야 채점이 맞다: `python3 sync.py pull && python3 run_daily.py --build` 먼저.

## 차트북 (야데니식 다시 그리기, 2026-11-28~)

야데니 'Selected Daily Markets' 의 **그림 방식만** 따와 공개 시세(야후·FRED)로 직접 그린다. 원본 이미지는 쓰지 않는다.
따온 것: 로그 축 · 50·200일선 · 고점 대비 −10% 조정 / −20% 약세장 음영 · 미국 경기침체 음영 · 범례에 '날짜 = 값' · 비율(A÷B) · 기준일 경로 겹치기.

```bash
python3 chartbook.py draw            # _chartbook/ 에 17장 + index.json (위클리·노션용 밝은 바탕은 --light)
python3 chartbook.py text            # 텔레그램으로 보낼 글·설명만 찍기
python3 chartbook.py send --all --preview   # 지금 [미리보기]로 전부 보내기 (MACRO_TG_TOKEN·MACRO_TG_CHAT 필요)
gh workflow run daily.yml -f chartbook=true # 클라우드에서 미리보기
```

- 17장: S&P500·KOSPI(50·200일선, 조정·약세장 음영) · 업종 11개(1주·연초 이후) · S&P 동일÷시총 · 나스닥100 시총÷동일 · MAGS÷XMAG · SPMO÷SPY · 성장÷가치 · 중소형÷S&P · S&P600÷러셀 · 미국÷미국 밖 · KOSDAQ÷KOSPI · 다우 vs 운송 · 구리 vs 브렌트 · 10년 금리 vs TLT · 나스닥100 vs 엔/달러 · 넷스케이프 뒤 vs 챗GPT 뒤.
- 보내는 때(`run_daily.py` → `chartbook.py auto`): 07시(한국시간)부터 90분 안, **미국 새 종가가 들어온 첫 실행**에 한 번. 일·월요일 아침과 미국 휴장 다음 날은 건너뛴다. 기록은 macro.db `kv('chartbook')`.
- 평일: 글(17개 한 줄씩 + 그날 일어난 것) + **일이 생긴 차트만**(S&P500 은 늘, 3~6장). 토·일: 전부(위클리 차트북).
- '일이 생긴 것': 50·200일선 돌파(그 전 10일 중 8일 넘게 반대편이었을 때만), 골든·데드크로스, 1년 최고·최저(지난 10일 안에 없었을 때), 하루 움직임이 평소(1년 표준편차)의 2.5배 넘음, 조정·약세장 진입·끝. 지난 130거래일에 돌려 보니 하루 평균 1.7장.
- 가격은 배당 조정 없는 종가(가격 지수끼리 비교). 클라우드에는 한글 글꼴이 없어 그릴 때 `fonts-nanum` 을 한 번 깐다.

## 숏커버·펀딩숏 탭 + 모의 포트 규율 (2026-12-08) — 계획 `~/Beom's Dashboard/docs/memo-roadmap.md` S4

- `short.html`(`public/js/short.js`) ← `public/data/short.json` ← `build_short.py`(계산 `short_calc.py`, 테스트 `tests/test_short_calc.py`). `run_daily.py` 가 `build.py` 뒤에 부른다(`build.py` 가 catalog 를 새로 쓴 뒤 바스켓 계열 `s/fs_*.json` 을 더한다).
- 시장 숏커버 진행률 = (대차잔고 1년 고점 − 지금) ÷ (고점 − 고점 앞 1년의 바닥). 30% 아래 초입 · 70% 위 대부분 끝남. 옆에 지수 저점 대비 상승률과 이익 추정 1개월 변화(범스보드 growth 파일 — 클라우드에서 혼자 돌 때는 '자료 없음').
- 종목·업종 칸은 공매도 잔고가 아니라 20일 공매도 거래 비중이다(`short_daily` 에 잔고가 없다). 미국(FINRA)과 시장 대차잔고만 진짜 잔고.
- 펀딩숏 페어: `inputs/short_pairs.json` 구성대로 가격비·60일 z. 광통신·네오클라우드 바스켓은 국내 대용 초안(검수 전). 구성을 바꾸면 `public/js/pair.js` 의 기본 페어 버튼 키도 같이 고친다.
- 모의 롱온리 규율(`paper.py`): 평단 대비 −10% '틀린 매매' 표시, 신고가 유지 여부, 매도 사유 둘(`set --why 틀렸다|"더 좋은 게 나왔다"`, `tag T000N 사유`). 숫자는 `private/` 에만 있고 `short.json` 에는 규율 문장만 싣는다.

