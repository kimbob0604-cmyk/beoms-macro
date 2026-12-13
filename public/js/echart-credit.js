// 비중 탭 '미국 신용 스프레드' 차트의 Apache ECharts 시범. 이 차트 하나만 쓰고 나머지는 mchart.js 그대로다.
// 두 축을 겹치지 않는다: 위 칸(하이일드, BBB)과 아래 칸(CCC)이 각각 %p 축 하나를 갖고 날짜만 함께 쓴다.
// 값은 weight.json 의 credit.series 를 그대로 쓴다(바꾸거나 채우지 않는다). ECharts 를 못 받으면 mchart.js 로 그린다.
const CreditChart = (() => {
  const SERIES = [['hy_oas', '하이일드', 'c1', 0], ['bbb_oas', 'BBB', 'c2', 0], ['ccc_oas', 'CCC', 'c6', 1]];

  function data(C, zoom) {
    let dates = [...new Set(SERIES.flatMap(([k]) => C.series[k].d))].sort();
    if (zoom > 0 && dates.length) {                       // ?zoom=180 → 최근 180일만 (알림 캡처가 쓴다, mchart.js 와 같은 규칙)
      const cut = new Date(Date.parse(dates[dates.length - 1]) - zoom * 864e5).toISOString().slice(0, 10);
      dates = dates.filter(d => d >= cut);
    }
    const series = SERIES.map(([k, name, color, grid]) => {
      const o = C.series[k], m = new Map(o.d.map((d, i) => [d, o.v[i]]));
      const v = dates.map(d => m.get(d) ?? null);
      let j = o.v.length - 1; while (j >= 0 && o.v[j] == null) j--;
      return { key: k, name, color, grid, v, missing: v.filter(x => x == null).length, asof: j < 0 ? null : o.d[j], last: j < 0 ? null : o.v[j] };
    });
    return { dates, series };
  }

  // 날짜 축 눈금: 달이 바뀌는 자리에서만, 폭에 맞춰 3~7개
  function labelAt(dates, width) {
    const starts = dates.map((d, i) => i && d.slice(0, 7) !== dates[i - 1].slice(0, 7) ? i : -1).filter(i => i >= 0);
    const want = Math.max(3, Math.min(7, Math.floor(width / 90)));
    const step = Math.max(1, Math.ceil(starts.length / want));
    return new Set(starts.filter((_, i) => i % step === 0));
  }

  function option(D, width, col) {
    const show = labelAt(D.dates, width);
    const grid = (top, height) => ({ left: 36, right: 12, top, height });
    const x = (gridIndex, labels) => ({
      type: 'category', gridIndex, data: D.dates, boundaryGap: false, axisTick: { show: false }, axisLine: { lineStyle: { color: col.line } },
      axisLabel: { show: labels, color: col.muted, fontSize: 11, interval: i => show.has(i), formatter: d => d.slice(2, 7).replace('-', '.'), hideOverlap: true },
    });
    const y = gridIndex => ({ type: 'value', gridIndex, scale: true, splitNumber: 3, axisLabel: { color: col.muted, fontSize: 11 }, splitLine: { lineStyle: { color: col.line } } });
    const title = (top, text) => ({ left: 0, top, text, textStyle: { color: col.sub, fontSize: 12, fontWeight: 600 } });
    return {
      animation: false,
      title: [title(0, '하이일드, BBB (%p)'), title(172, 'CCC (%p)')],
      grid: [grid(24, 128), grid(196, 80)],
      xAxis: [x(0, false), x(1, true)],
      yAxis: [y(0), y(1)],
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      tooltip: {
        trigger: 'axis', confine: true, backgroundColor: col.card, borderColor: col.line, textStyle: { color: col.text, fontSize: 12 },
        formatter: ps => {
          const i = ps[0].dataIndex;
          return `<b>${D.dates[i]}</b><br>` + D.series.map(s => `<i style="display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:4px;background:${col[s.color]}"></i>${s.name} <b>${s.v[i] == null ? '자료 없음' : s.v[i].toFixed(2) + '%p'}</b>`).join('<br>');
        },
      },
      series: D.series.map(s => ({ name: s.name, type: 'line', xAxisIndex: s.grid, yAxisIndex: s.grid, data: s.v, connectNulls: false, showSymbol: false, lineStyle: { width: 1.6, color: col[s.color] }, itemStyle: { color: col[s.color] } })),
    };
  }

  function note(D) {
    const dates = [...new Set(D.series.map(s => s.asof))];
    const asof = dates.length === 1 ? dates[0] : D.series.map(s => `${s.name} ${s.asof ?? '자료 없음'}`).join(', ');
    const miss = D.series.reduce((a, s) => a + s.missing, 0);
    return `단위 %p(회사채 옵션조정스프레드). 출처 FRED(ICE BofA). 기준일 ${asof}. 결측 ${miss}건: 값이 없는 날은 채우거나 잇지 않고 끊는다. 휴장일은 축에서 뺀다. 두 칸은 세로축이 따로이고 범위는 값에 맞춰 정해진다(칸끼리 선 높이를 비교하지 않는다). 차트: Apache ECharts(Apache License 2.0).`;
  }

  function colors() {
    const cs = getComputedStyle(document.documentElement);
    return Object.fromEntries(['c1', 'c2', 'c6', 'muted', 'line', 'text', 'sub', 'card'].map(k => [k, cs.getPropertyValue('--' + k).trim()]));
  }

  function draw(el, C) {
    if (typeof echarts === 'undefined') {                 // CDN 을 못 받은 때: 같은 값을 mchart.js 로
      MChart.line(el, { series: SERIES.map(([k, name]) => ({ name, d: C.series[k].d, v: C.series[k].v, ...(k === 'ccc_oas' ? { axis: 'r', color: 'var(--c6)' } : {}) })), dec: 2, decR: 1, height: 220 });
      return;
    }
    const zoom = +new URLSearchParams(location.search).get('zoom');
    const D = data(C, zoom);
    el.__spec = { series: D.series.map(s => ({ name: s.name, d: C.series[s.key].d, v: C.series[s.key].v })) };   // 알림 캡처(snap.py)가 원 계열을 읽는다
    el.innerHTML = `<h3 class="ech-title">미국 회사채 신용 스프레드 추이</h3>
      <div class="ech-legend">${D.series.map(s => `<span><i style="background:var(--${s.color})"></i>${s.name} <b>${s.last == null ? '–' : s.last.toFixed(2)}</b>%p</span>`).join('')}</div>
      <div class="ech-box" role="img" aria-label="하이일드, BBB, CCC 신용 스프레드 선 차트"></div><p class="note">${note(D)}</p>`;
    const box = el.querySelector('.ech-box');
    const chart = echarts.init(box, null, { renderer: 'svg' });
    const paint = () => chart.setOption(option(D, box.clientWidth, colors()), true);
    paint();
    new ResizeObserver(() => { chart.resize(); paint(); }).observe(box);
    new MutationObserver(paint).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', paint);
  }

  return { draw, data, option, note, labelAt };
})();
if (typeof module !== 'undefined') module.exports = CreditChart;
