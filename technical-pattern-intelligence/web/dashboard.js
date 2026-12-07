/* global LightweightCharts, PatternLensClock, PatternLensTrend */
const state = { chart: null, macdChart:null, resizeObserver: null, busy:false, payload:null, selectedKey:'', selectedTransition:false, selectedSnapshotRef:null, series:null, chartKey:null, inspectedTime:null, pinnedCandle:false };
let nextPollAt=Date.now()+60000;
let pollFailures=0;
const $ = (selector) => document.querySelector(selector);
// The invisible line retains Supertrend autoscaling; the canvas draws separate
// green/red regimes without joining the discontinuity at a direction change.
const extraOverlays = {ema50:['ema_50','#f28c28'],ema200:['ema_200','#e879f9'],supertrend:['supertrend','#00000000']};
function applyIndicatorVisibility() {
  if(!state.series)return;
  document.querySelectorAll('[data-indicator]').forEach(input=>{
    state.series[input.dataset.indicator]?.applyOptions({visible:input.checked});
  });
  const legend=[['sma10','SMA 10','#45b9dd'],['sma20','SMA 20','#f4c542'],['vwap20','Rolling VWAP · 20 bars','#a78bfa'],['ema50','EMA 50','#f28c28'],['ema200','EMA 200','#e879f9']];
  $('#chart-legend').innerHTML='<span class="dot teal"></span>Up close <span class="dot red"></span>Down close '+legend.filter(([id])=>$(`[data-indicator="${id}"]`).checked).map(([,label,color])=>`<span class="line" style="background:${color}"></span>${label}`).join(' ');
  if($('[data-indicator="supertrend"]').checked){
    $('#chart-legend').innerHTML+=' · Supertrend 20/2 '+[1,-1].map(direction=>{
      const style=PatternLensTrend.style(direction);
      return `<span class="line" style="background:${style.color}"></span><span class="${style.className}">${style.label} ${style.arrow}</span>`;
    }).join(' ');
  }
  if($('[data-indicator="levels"]').checked)$('#chart-legend').innerHTML+=' <span class="line" style="background:#38bdf8"></span>Support zone <span class="line" style="background:#f59e0b"></span>Resistance zone';
  scheduleOverlay();
}
document.querySelectorAll('[data-indicator]').forEach(input=>input.addEventListener('change',applyIndicatorVisibility));

const periodsByInterval = {
  "3m": [["1d", "1 day"], ["5d", "5 days"], ["7d", "7 days"]],
  "5m": [["1d", "1 day"], ["5d", "5 days"], ["1mo", "1 month"], ["2mo", "2 months"]],
  "15m": [["1d", "1 day"], ["5d", "5 days"], ["1mo", "1 month"], ["2mo", "2 months"]],
  "1h": [["5d", "5 days"], ["1mo", "1 month"], ["3mo", "3 months"], ["6mo", "6 months"], ["1y", "1 year"], ["2y", "2 years"]],
  "1d": [["3mo", "3 months"], ["6mo", "6 months"], ["1y", "1 year"], ["2y", "2 years"], ["5y", "5 years"], ["10y", "10 years"], ["max", "All available"]],
  "1wk": [["1y", "1 year"], ["2y", "2 years"], ["5y", "5 years"], ["10y", "10 years"], ["max", "All available"]],
  "1mo": [["2y", "2 years"], ["5y", "5 years"], ["10y", "10 years"], ["20y", "20 years"], ["max", "All available"]],
  "1y": [["10y", "10 years"], ["20y", "20 years"], ["max", "All available"]],
};

function number(value, digits = 2) {
  return Number.isFinite(value) ? value.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "—";
}

function percent(value) {
  return Number.isFinite(value) ? `${value >= 0 ? "+" : ""}${number(value)}%` : "—";
}

function sigma(value) {
  return Number.isFinite(value) ? `${value >= 0 ? "+" : ""}${number(value)}σ` : "—";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[character]));
}

function directionClass(direction) {
  return direction > 0 ? "bullish" : direction < 0 ? "bearish" : "neutral";
}

function formatDirection(direction) {
  return direction > 0 ? "Bullish bias" : direction < 0 ? "Bearish bias" : "Indecision";
}

function timeframeLabel(interval) {
  return ({ "3m": "3-minute", "5m": "5-minute", "15m": "15-minute", "1h": "hourly", "1d": "daily", "1wk": "weekly", "1mo": "monthly", "1y": "yearly" })[interval] || interval;
}

function candleLabel(time, interval) {
  return PatternLensClock.candleLabel(time,interval);
}

function inspectCandle(index, pin=false) {
  const chart=state.payload?.chart;
  if(!chart || index<0 || index>=chart.candles.length)return;
  const bar=chart.candles[index], volume=chart.volume[index], indicators=chart.inspection?.[index]||{};
  const change=(bar.close/bar.open-1)*100;
  const volumeLabel=state.payload.analysis.volume_policy?.available===false?'Unavailable':number(volume?.value,0);
  const st=PatternLensTrend.style(indicators.st_direction), asOf=PatternLensTrend.asOf(chart,index);
  state.inspectedTime=bar.time;
  if(pin)state.pinnedCandle=true;
  $('#candle-inspector').innerHTML=`<b>${candleLabel(bar.time,state.payload.analysis.interval)}${state.pinnedCandle?' · pinned':''}</b><span>O <b>${number(bar.open)}</b></span><span>H <b>${number(bar.high)}</b></span><span>L <b>${number(bar.low)}</b></span><span>C <b>${number(bar.close)}</b></span><span class="${change>=0?'up':'down'}">${percent(change)}</span><span>Vol <b>${volumeLabel}</b></span><span class="${st.className}">ST <b>${number(indicators.supertrend)}</b> ${st.arrow} ${st.label} · ${asOf.scope}</span>${asOf.finalSupplied&&asOf.historicalTime!==null?`<span class="st-asof ${asOf.historical.className}" title="The interpretation, Technical pane and chat use the last historical candle. The final supplied candle is excluded until its close is verified.">Interpretation as of ${candleLabel(asOf.historicalTime,state.payload.analysis.interval)}: ${asOf.historical.arrow} ${asOf.historical.label}${asOf.differs?' (differs from the final supplied candle)':''}</span>`:''}<span>MACD hist <b>${number(indicators.macd_histogram,4)}</b></span><span>VWAP20 <b>${number(indicators.vwap_20)}</b></span><span>RSI <b>${number(indicators.rsi_14)}</b></span>`;
  renderLevels();
  scheduleOverlay();
}

function levelSnapshot(){
  const bars=state.payload?.chart.candles;
  const snapshots=state.payload?.analysis.level_analysis?.snapshots;
  if(!bars?.length||!snapshots?.length)return null;
  const inspected=bars.findIndex(bar=>bar.time===state.inspectedTime);
  return snapshots[Math.min(inspected<0?bars.length-2:inspected,snapshots.length-1)]||null;
}

function renderLevels(){
  const snapshot=levelSnapshot(),bars=state.payload?.chart.candles;
  const key=`${state.chartKey}:${snapshot?.index}:${state.payload?.analysis.as_of}`;
  if(state.levelKey===key&&state.levelPayload===state.payload)return;
  state.levelKey=key;
  state.levelPayload=state.payload;
  $('#level-note').textContent=snapshot?`Known by ${candleLabel(bars[snapshot.index].time,state.payload.analysis.interval)} · two nearest zones per role. Hover or pin an earlier candle to inspect the levels known then. Tests are observations, not confidence. A broken zone's new role is provisional until a later retest.`:'Not enough completed-bar evidence yet. No level is invented.';
  const zones=snapshot?.zones||[];
  $('#level-list').innerHTML=zones.length?zones.map(zone=>`<article class="level-card ${zone.role}"><h4>${zone.role==='support'?'Support':'Resistance'} · ${number(zone.lower)}–${number(zone.upper)}</h4><p>${zone.origins.length} distinct origin candle${zone.origins.length===1?'':'s'} · ${zone.tests} later tests · ${zone.breaks} close breaks</p><p>${escapeHtml(zone.sources.map(source=>source==='confirmed_swing'?'Confirmed swing':source.replace(/([a-z])([A-Z])/g,'$1 $2')).join(' + '))} · ${escapeHtml(({original:'Original role',potential_role_reversal:'Potential role reversal',retested_role_reversal:'Role reversal retested'})[zone.polarity])}</p><button type="button" data-level="${zone.id}">Inspect origin</button></article>`).join(''):'<p>No qualified nearby zones in the completed history. Wider history may help; the last unverified bar cannot create a level.</p>';
  for(const button of $('#level-list').querySelectorAll('[data-level]'))button.addEventListener('click',()=>{
    const zone=zones.find(row=>row.id===button.dataset.level);
    state.selectedTransition=false;state.selectedKey='';state.selectedSnapshotRef=null;
    setChartRange(Math.max(-.5,zone.origin_index-8),zone.available_from_index+8);
    inspectCandle(zone.available_from_index,true);
  });
}

function drawLevels(ctx){
  if(!$('[data-indicator="levels"]').checked)return;
  const snapshot=levelSnapshot(),bars=state.payload.chart.candles,range=state.chart.timeScale().getVisibleLogicalRange();
  if(!snapshot||!range)return;
  ctx.save();ctx.beginPath();ctx.rect(0,0,$('#chart').clientWidth-90,$('#chart').clientHeight-28);ctx.clip();
  for(const zone of snapshot.zones){
    // Never paint a converted support/resistance role before its observed break.
    const start=Math.max(zone.role_since_index,0,Math.ceil(range.from));
    const end=Math.min(snapshot.index+1,bars.length-1,Math.floor(range.to));
    if(start>end)continue;
    const x1=state.chart.timeScale().timeToCoordinate(bars[start].time),x2=state.chart.timeScale().timeToCoordinate(bars[end].time);
    const top=state.series.candles.priceToCoordinate(zone.upper),bottom=state.series.candles.priceToCoordinate(zone.lower),mid=state.series.candles.priceToCoordinate(zone.price);
    if([x1,x2,top,bottom,mid].some(value=>value==null))continue;
    const color=zone.role==='support'?'#38bdf8':'#f59e0b';
    ctx.fillStyle=color+'16';ctx.fillRect(x1,top,Math.max(2,x2-x1),bottom-top);
    ctx.strokeStyle=color;ctx.lineWidth=1;ctx.setLineDash([5,4]);ctx.beginPath();ctx.moveTo(x1,mid);ctx.lineTo(x2,mid);ctx.stroke();
  }
  ctx.restore();
}

function setChartRange(from,to,follow=false){
  if(!state.chart)return;
  state.chart.timeScale().setVisibleLogicalRange({from,to});
  if(!follow)$('#follow-latest').checked=false;
  updateViewRange();
  scheduleOverlay();
}

// Whitespace keeps indicator warm-up bars on the same logical time axis.
function alignIndicator(candles, points){
  const byTime=new Map((points||[]).map(point=>[point.time,point]));
  return candles.map(candle=>byTime.get(candle.time)||{time:candle.time});
}

function updateViewRange(){
  const bars=state.payload?.chart.candles;
  const range=state.chart?.timeScale().getVisibleLogicalRange();
  if(!bars?.length||!range)return;
  const first=Math.max(0,Math.ceil(range.from));
  const last=Math.min(bars.length-1,Math.floor(range.to));
  const count=Math.max(0,last-first+1);
  if(!count){$('#view-range').textContent='No candles in view';return;}
  $('#view-range').textContent=`Viewing ${count} candle${count===1?'':'s'} · ${candleLabel(bars[first]?.time,state.payload.analysis.interval)} to ${candleLabel(bars[last]?.time,state.payload.analysis.interval)}`;
}

function populatePeriods(keepCurrent = true) {
  const bitcoin=$('#symbol').value.trim().toUpperCase()==='BTC-USD';
  for(const option of $('#interval').options)option.disabled=bitcoin&&!['3m','5m','15m','1h','1d'].includes(option.value);
  if($('#interval').selectedOptions[0]?.disabled)$('#interval').value='3m';
  const interval = $("#interval").value;
  const period = $("#period");
  const selected = keepCurrent ? period.value : "";
  const choices=ArthaLiveMonitor.historyChoices(bitcoin?'BTC-USD':'INDIA',interval,periodsByInterval[interval]);
  period.innerHTML = choices.map(([value, label]) => `<option value="${value}">${label}</option>`).join("");
  const canKeep = choices.some(([value]) => value === selected);
  period.value = canKeep ? selected : (interval === "1d"&&!bitcoin ? "2y" : choices[0][0]);
}

function renderChart(payload) {
  const container = $("#chart");
  container.querySelector("#market-data-error")?.remove();
  // Detection labels live in the selector/matrix, never on every candle.
  const markers=[];
  const anchor=payload.analysis.momentum_analysis?.current?.anchor_event;
  if(anchor && payload.chart.candles[anchor.index])markers.push({time:payload.chart.candles[anchor.index].time,position:anchor.direction>0?'belowBar':'aboveBar',color:PatternLensTrend.style(anchor.direction).color,shape:anchor.direction>0?'arrowUp':'arrowDown',text:'Trend change'});
  const key = `${payload.analysis.symbol}:${payload.analysis.interval}:${$('#period').value}`;
  const same = state.chart && state.chartKey === key;
  const range = same ? state.chart.timeScale().getVisibleLogicalRange() : null;
  let rangeShift=0;
  if(same && range && state.payload?.chart.candles.length){
    const previous=state.payload.chart.candles;
    const anchor=Math.max(0,Math.min(previous.length-1,Math.floor(range.from)));
    const nextIndex=payload.chart.candles.findIndex(row=>row.time===previous[anchor].time);
    if(nextIndex>=0)rangeShift=nextIndex-anchor;
  }
  if (same) {
    state.series.candles.setData(payload.chart.candles);
    state.series.volume.setData(payload.chart.volume);
    state.series.sma10.setData(payload.chart.sma_10);
    state.series.sma20.setData(payload.chart.sma_20);
    state.series.vwap20.setData(payload.chart.vwap_20);
    state.series.macd.setData(alignIndicator(payload.chart.candles,payload.chart.macd));
    state.series.macdSignal.setData(alignIndicator(payload.chart.candles,payload.chart.macd_signal));
    state.series.macdHist.setData(alignIndicator(payload.chart.candles,payload.chart.macd_histogram));
    for(const [name,[field]] of Object.entries(extraOverlays))state.series[name].setData(payload.chart[field]||[]);
    applyIndicatorVisibility();
    state.series.candles.setMarkers(markers);
    if (range) {
      const previousCount=state.payload.chart.candles.length;
      const nextCount=payload.chart.candles.length;
      if($('#follow-latest').checked && range.to>=previousCount-4) {
        const width=range.to-range.from;
        state.chart.timeScale().setVisibleLogicalRange({from:nextCount+2-width,to:nextCount+2});
      } else state.chart.timeScale().setVisibleLogicalRange({from:range.from+rangeShift,to:range.to+rangeShift});
    }
    updatePatternSelection(payload);
    const selected=payload.chart.candles.findIndex(row=>row.time===state.inspectedTime);
    inspectCandle(selected>=0?selected:payload.chart.candles.length-1);
    updateViewRange();
    return;
  }
  if (state.resizeObserver) state.resizeObserver.disconnect();
  if (state.chart) state.chart.remove();
  if (state.macdChart) state.macdChart.remove();
  state.selectedTransition=false;
  const intraday = ["3m", "5m", "15m", "1h"].includes(payload.analysis.interval);
  const chart = LightweightCharts.createChart(container, {
    width: container.clientWidth,
    height: container.clientHeight,
    layout: { background: { color: "#0e151f" }, textColor: "#aebdce" },
    grid: { vertLines: { color: "#1c2837" }, horzLines: { color: "#1c2837" } },
    rightPriceScale: { borderColor: "#2b3b50", minimumWidth: 90, scaleMargins: {top:.07,bottom:.25} },
    localization: {locale:'en-IN',timeFormatter:time=>candleLabel(time,payload.analysis.interval)},
    timeScale: { borderColor: "#2b3b50", timeVisible: intraday, secondsVisible: false, tickMarkFormatter:(time,type)=>PatternLensClock.tickLabel(time,type,payload.analysis.interval) },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
  });
  const candles = chart.addCandlestickSeries({ upColor: "#26a69a", downColor: "#ef5350", borderVisible: false, wickUpColor: "#26a69a", wickDownColor: "#ef5350" });
  candles.setData(payload.chart.candles);
  const volume = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "" });
  volume.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
  volume.setData(payload.chart.volume);
  const sma10 = chart.addLineSeries({ color: "#45b9dd", lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
  const sma20 = chart.addLineSeries({ color: "#f4c542", lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
  const vwap20 = chart.addLineSeries({ color: "#a78bfa", lineWidth: 1, lineStyle: LightweightCharts.LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false });
  sma10.setData(payload.chart.sma_10);
  sma20.setData(payload.chart.sma_20);
  vwap20.setData(payload.chart.vwap_20);
  if (markers.length) candles.setMarkers(markers);
  chart.timeScale().setVisibleLogicalRange({from:Math.max(-1,payload.chart.candles.length-32),to:payload.chart.candles.length+2});
  const macdContainer=$('#macd-chart');
  const macdChart=LightweightCharts.createChart(macdContainer,{
    width:macdContainer.clientWidth,height:160,
    layout:{background:{color:'#0e151f'},textColor:'#aebdce'},
    grid:{vertLines:{color:'#1c2837'},horzLines:{color:'#1c2837'}},
    rightPriceScale:{borderColor:'#2b3b50',minimumWidth:90},
    localization:{locale:'en-IN',timeFormatter:time=>candleLabel(time,payload.analysis.interval)},
    timeScale:{borderColor:'#2b3b50',timeVisible:intraday,secondsVisible:false,tickMarkFormatter:(time,type)=>PatternLensClock.tickLabel(time,type,payload.analysis.interval)},
    handleScroll:false,handleScale:false,
  });
  const macdHist=macdChart.addHistogramSeries({priceLineVisible:false,lastValueVisible:false});
  const macd=macdChart.addLineSeries({color:'#45b9dd',lineWidth:2,priceLineVisible:false,lastValueVisible:false});
  const macdSignal=macdChart.addLineSeries({color:'#f4c542',lineWidth:2,priceLineVisible:false,lastValueVisible:false});
  macdHist.setData(alignIndicator(payload.chart.candles,payload.chart.macd_histogram));
  macd.setData(alignIndicator(payload.chart.candles,payload.chart.macd));
  macdSignal.setData(alignIndicator(payload.chart.candles,payload.chart.macd_signal));
  const initialRange=chart.timeScale().getVisibleLogicalRange();
  if(initialRange)macdChart.timeScale().setVisibleLogicalRange(initialRange);
  macdContainer.hidden=!$('#show-macd').checked;
  state.resizeObserver = new ResizeObserver(() => { if(!container.clientWidth)return; chart.applyOptions({ width: container.clientWidth, height:container.clientHeight }); macdChart.applyOptions({width:macdContainer.clientWidth,height:macdContainer.clientHeight||110}); requestAnimationFrame(drawOverlay); });
  state.resizeObserver.observe(container);
  state.chart = chart;
  state.macdChart=macdChart;
  state.chartKey = key;
  state.series = {candles,volume,sma10,sma20,vwap20,macd,macdSignal,macdHist};
  for(const [name,[field,color]] of Object.entries(extraOverlays)){
    const series=chart.addLineSeries({color,lineWidth:2,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:name!=='supertrend'});
    series.setData(payload.chart[field]||[]);state.series[name]=series;
  }
  applyIndicatorVisibility();
  container.querySelector('#pattern-overlay')?.remove();
  const overlay = document.createElement('canvas');
  overlay.id='pattern-overlay';
  container.appendChild(overlay);
  chart.timeScale().subscribeVisibleLogicalRangeChange(range=>{scheduleOverlay();updateViewRange();if(range)macdChart.timeScale().setVisibleLogicalRange(range);});
  chart.subscribeCrosshairMove(param => {
    drawOverlay();
    if(param.time && !state.pinnedCandle){
      const index=state.payload?.chart.candles.findIndex(row=>row.time===param.time);
      if(index>=0)inspectCandle(index);
    }
  });
  chart.subscribeClick(param => {
    if (!param.time || !state.payload) return;
    const index=state.payload.chart.candles.findIndex(row=>row.time===param.time);
    inspectCandle(index,true);
    if(window.PatternLensPatterns?.pickAt(index))return;
    const match = state.payload.analysis.detected_signals.filter(e => e.chart_time === param.time).sort((a,b)=>b.candidate_score-a.candidate_score)[0];
    state.selectedSnapshotRef=null;
    state.selectedTransition=false;
    state.selectedKey=match?signalKey(match):'';
    updatePatternSelection(state.payload);
  });
  container.onpointermove = () => requestAnimationFrame(drawOverlay);
  container.onwheel = () => requestAnimationFrame(drawOverlay);
  updatePatternSelection(payload);
  state.pinnedCandle=false;
  inspectCandle(payload.chart.candles.length-1);
  updateViewRange();
}

function signalKey(event) { return event.formation_id || `${event.chart_time}:${event.canonical_pattern || event.pattern}`; }
function signalTitle(event) { return event.display_name || event.canonical_pattern || event.pattern; }
function signalStateLabel(event){return ({forming:'Close unverified',confirmed:'Candle shape',developing:'Developing',breakout_confirmed:'Breakout confirmed',invalidated:'Invalidated',expired:'Expired'})[event.signal_state]||event.signal_state;}
function shapeExplanation(signal){return signal.source==='ta_lib'?`The candle shape matches the ${signalTitle(signal)} rule. Review its surrounding trend, volume and confirmation.`:signal.rule_explanation.shape;}

// The chart recalculates its price scale on its next paint. Projecting prices
// during a range-change callback uses the previous scale and floats anchors.
function scheduleOverlay() { requestAnimationFrame(()=>requestAnimationFrame(drawOverlay)); }

function updatePatternSelection(payload) {
  state.payload=payload;
  const signals=payload.analysis.detected_signals;
  if (state.selectedKey && !signals.some(e=>signalKey(e)===state.selectedKey)) state.selectedKey='';
  const recent=signals.slice(-120).reverse();
  const selected=signals.find(e=>signalKey(e)===state.selectedKey);
  if(selected && !recent.includes(selected))recent.unshift(selected);
  $('#pattern-select').innerHTML='<option value="">No highlight</option>'+recent.map(e=>`<option value="${escapeHtml(signalKey(e))}">${escapeHtml(e.date)} UTC · ${escapeHtml(signalTitle(e))} · ${escapeHtml(signalStateLabel(e))}</option>`).join('');
  $('#pattern-select').value=state.selectedKey;
  scheduleOverlay();
}

function workspaceCoordinates(ctx){
  const bars=state.payload?.chart.candles, width=$('#chart').clientWidth-90, height=$('#chart').clientHeight-28;
  if(!bars?.length||width<1||height<1)return null;
  ctx.save();ctx.beginPath();ctx.rect(0,0,width,height);ctx.clip();
  return {bars,width,height,x:i=>bars[i]?state.chart.timeScale().timeToCoordinate(bars[i].time):null,
    y:price=>Number.isFinite(price)?state.series.candles.priceToCoordinate(price):null};
}

function drawWorkspaceContext(ctx){
  const snapshot=state.payload?.analysis.workspace_snapshot;
  const ref=PatternLensAssistant.validReference(snapshot,'latest-five');
  if(!ref||!$('#highlight-five')?.checked)return;
  const coords=workspaceCoordinates(ctx);if(!coords)return;
  const {bars,x,height}=coords;
  ctx.fillStyle='#64b5ff0d';
  for(let i=ref.start_index;i<=ref.end_index;i++){
    const px=x(i),neighbor=x(i>0?i-1:i+1);
    if(px===null)continue;
    const half=Math.max(2,Math.abs((neighbor??px+12)-px)*.5);
    ctx.fillRect(px-half,0,half*2,height);
  }
  ctx.restore();
}

function drawWorkspaceReference(ctx,ref,snapshot){
  const coords=workspaceCoordinates(ctx);if(!coords)return;
  const {bars,x,y,width,height}=coords;
  if(ref.kind==='level'){
    const zone=snapshot.levels.find(z=>z.id===ref.level_id);
    const top=zone?y(zone.upper):null,bottom=zone?y(zone.lower):null;
    if(zone&&top!==null&&bottom!==null){
      const from=Math.max(zone.role_since_index,Math.ceil(state.chart.timeScale().getVisibleLogicalRange()?.from??0));
      const left=x(from),right=x(snapshot.analysis_index);
      if(left!==null&&right!==null){
        const colour=zone.role==='support'?'#38bdf8':'#f59e0b';
        ctx.fillStyle=colour+'22';ctx.fillRect(left,top,Math.max(2,right-left),bottom-top);
        ctx.strokeStyle=colour;ctx.lineWidth=2;ctx.strokeRect(left,top,Math.max(2,right-left),bottom-top);
        ctx.font='12px system-ui';ctx.fillStyle='#d9e8f7';
        ctx.fillText(`${zone.label} ${number(zone.lower)}–${number(zone.upper)}`,Math.max(4,Math.min(width-170,left+5)),Math.max(15,Math.min(height-4,top-6)));
      }
    }
  }else{
    ctx.strokeStyle=ref.kind==='pattern'?'#f4c542':'#64b5ff';ctx.lineWidth=2;
    for(let i=ref.start_index;i<=ref.end_index;i++){
      const px=x(i),top=y(bars[i]?.high),bottom=y(bars[i]?.low),neighbor=x(i>0?i-1:i+1);
      if(px===null||top===null||bottom===null)continue;
      const half=Math.max(3,Math.min(25,Math.abs((neighbor??px+12)-px)*.44));
      ctx.strokeRect(px-half,top-4,half*2,bottom-top+8);
    }
  }
  ctx.restore();
}

function drawOverlay() {
  const canvas=$('#pattern-overlay');
  if (!canvas || !state.payload || !state.chart) return;
  const container=$('#chart');
  const ratio=window.devicePixelRatio || 1;
  canvas.width=container.clientWidth*ratio; canvas.height=container.clientHeight*ratio;
  canvas.style.width=`${container.clientWidth}px`;canvas.style.height=`${container.clientHeight}px`;
  const ctx=canvas.getContext('2d');ctx.scale(ratio,ratio);
  drawLevels(ctx);
  drawWorkspaceContext(ctx);
  window.PatternLensPatterns?.draw(ctx);
  if($('[data-indicator="supertrend"]').checked){
    const bars=state.payload.chart.candles, values=state.payload.chart.inspection||[];
    const range=state.chart.timeScale().getVisibleLogicalRange();
    let previous=null;
    ctx.lineWidth=2;
    for(let i=Math.max(0,Math.floor(range?.from??0)-1);i<=Math.min(bars.length-1,Math.ceil(range?.to??bars.length)+1);i++){
      const value=values[i];
      if(!Number.isFinite(value?.supertrend)||!Number.isFinite(value.st_direction)||value.st_direction===0){previous=null;continue;}
      const x=state.chart.timeScale().timeToCoordinate(bars[i].time),y=state.series.candles.priceToCoordinate(value.supertrend);
      if(x==null||y==null){previous=null;continue;}
      ctx.strokeStyle=PatternLensTrend.style(value.st_direction).color;
      if(previous&&previous.direction===value.st_direction){ctx.beginPath();ctx.moveTo(previous.x,previous.y);ctx.lineTo(x,y);ctx.stroke();}
      previous={x,y,direction:value.st_direction};
    }
  }
  if(state.selectedSnapshotRef){
    const snapshot=state.payload.analysis.workspace_snapshot;
    const reference=snapshot?.snapshot_id===state.selectedSnapshotRef.snapshot_id?PatternLensAssistant.validReference(snapshot,state.selectedSnapshotRef.id):null;
    if(reference){
      drawWorkspaceReference(ctx,reference,snapshot);
      $('#selected-evidence').textContent=`${reference.label} · ${snapshot.symbol} · ${snapshot.interval} · evidence as of ${snapshot.analysis_as_of} UTC. Original bars; final supplied candle excluded.`;
      return;
    }
    state.selectedSnapshotRef=null;
  }
  if(state.selectedTransition){
    const event=state.payload.analysis.momentum_analysis?.current?.anchor_event;
    if(!event){state.selectedTransition=false;return;}
    const bars=state.payload.chart.candles;
    ctx.strokeStyle='#64b5ff';ctx.fillStyle='#64b5ff22';ctx.lineWidth=2;
    for(let i=Math.max(0,event.index-4);i<=event.index;i++){
      const bar=bars[i],px=state.chart.timeScale().timeToCoordinate(bar.time);
      const top=state.series.candles.priceToCoordinate(bar.high),bottom=state.series.candles.priceToCoordinate(bar.low);
      const next=state.chart.timeScale().timeToCoordinate(bars[i+1]?.time||bar.time);
      if(px==null||top==null||bottom==null)continue;
      const half=Math.max(3,Math.abs((next??px+12)-px)*.42);
      ctx.fillRect(px-half,top-5,half*2,bottom-top+10);ctx.strokeRect(px-half,top-5,half*2,bottom-top+10);
    }
    $('#selected-evidence').textContent=`${event.direction>0?'Bullish':'Bearish'} Supertrend change · ${candleLabel(bars[event.index].time,state.payload.analysis.interval)} · five candles ending at the confirmed flip. Review the candle sequence with MACD, volume and VWAP.`;
    return;
  }
  const signal=state.payload.analysis.detected_signals.find(e=>signalKey(e)===state.selectedKey);
  $('#selected-evidence').textContent=signal ? `${signalTitle(signal)} · ${signal.signal_state==='forming' ? 'last candle — completion unverified' : signalStateLabel(signal)} · ${signal.geometry ? 'Frozen geometry; subsequent state shown' : signal.evidence_span?.note || 'Detection candle'}` : 'Choose a detection or click a candle to inspect it in place.';
  if (!signal) return;
  ctx.save();ctx.beginPath();ctx.rect(0,0,container.clientWidth-90,container.clientHeight-28);ctx.clip();
  const data=state.payload.chart.candles;
  const x=i=>data[i] ? state.chart.timeScale().timeToCoordinate(data[i].time) : null;
  const y=p=>state.series.candles.priceToCoordinate(p);
  ctx.strokeStyle='#f4c542';ctx.fillStyle='#f4c54222';ctx.lineWidth=2;
  if (!signal.geometry) {
    const span=signal.evidence_span || {start_index:signal.bar_index,end_index:signal.bar_index};
    const colour=signal.expected_direction>0?'#55c9a7':signal.expected_direction<0?'#ef726b':'#d9b768';
    ctx.strokeStyle=colour;ctx.fillStyle=colour+'13';
    const first=x(span.start_index),last=x(span.end_index),height=container.clientHeight-28;
    if(first!=null&&last!=null){
      const neighbor=x(span.start_index>0?span.start_index-1:span.start_index+1);
      const half=Math.max(3,Math.abs((neighbor??first+12)-first)*.48);
      ctx.fillRect(first-half,0,last-first+2*half,height);
    }
    for(let i=span.start_index;i<=span.end_index;i++) {
      const px=x(i), top=y(data[i]?.high), bottom=y(data[i]?.low);
      if(px==null || top==null || bottom==null) continue;
      const neighbor=x(i>0?i-1:i+1);
      const half=Math.max(3,Math.min(20,neighbor==null?6:Math.abs(px-neighbor)*.42));
      ctx.strokeRect(px-half,top-5,half*2,bottom-top+10);
      if(span.end_index-span.start_index<10){ctx.fillStyle=colour;ctx.font='bold 10px system-ui';ctx.textAlign='center';ctx.fillText(String(i-span.start_index+1),px,Math.min(height-8,bottom+20));ctx.textAlign='start';}
    }
  } else {
    const geom=signal.geometry;
    const end=signal.transitions?.length ? Math.max(signal.first_seen_index,signal.transitions[signal.transitions.length-1].bar_index) : signal.bar_index;
    for (const line of geom.lines) {
      ctx.strokeStyle=line.role==='invalidation'?'#ff9855':'#64b5ff';
      ctx.setLineDash(signal.signal_state==='developing'?[6,4]:[]);
      ctx.beginPath();let begun=false;
      for(let i=geom.start_index;i<=Math.min(data.length-1,end+5);i++) {
        const px=x(i),py=y(line.slope_per_bar*i+line.intercept);
        if(px==null || py==null) continue;
        if(!begun){ctx.moveTo(px,py);begun=true;} else ctx.lineTo(px,py);
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);ctx.fillStyle='#d99dff';
    for(const anchor of geom.anchors){const px=x(anchor.bar_index),py=y(anchor.price);if(px!=null&&py!=null){ctx.beginPath();ctx.arc(px,py,5,0,Math.PI*2);ctx.fill();}}
  }
  ctx.restore();
}

function cacheMessage(cache) {
  const label = { first_fetch: "New bars saved", refreshed: "Bars refreshed", cache_hit: "Saved bars reused", stale_cache_fallback: "Saved bars shown — provider refresh failed", archived_preview: "Offline archive — not a live feed" }[cache.status] || cache.status;
  const age = cache.age_seconds === null || cache.age_seconds === undefined ? "" : ` · cache saved ${cache.age_seconds < 60 ? "just now" : `${Math.round(cache.age_seconds / 60)} min ago`}`;
  const note = cache.note ? ` · ${cache.note.slice(0, 180)}` : "";
  return `${cache.provider || "Market data"} · ${label}${age}${note}`;
}

function renderSummary(payload) {
  const { analysis, market_context: context } = payload;
  const displayAsOf=candleLabel(payload.chart.candles.at(-1).time,analysis.interval);
  $("#last-close").textContent = number(analysis.latest_close, 2);
  $("#as-of").textContent = `As of ${displayAsOf} · ${analysis.provider}`;
  $("#trend").textContent = percent(context.trend_10_pct);
  $("#rsi").textContent = number(context.rsi_14);
  $("#volume-score").textContent = sigma(context.volume_zscore);
  $("#vwap").textContent = number(context.vwap_20);
  $("#vwap-note").textContent = `${percent(context.vwap_20_distance_pct)} from the 20-bar rolling VWAP`;
  $("#obv-trend").textContent = percent(context.obv_trend_10_pct);
  const higher = payload.timeframe_context;
  $("#higher-trend-label").textContent = higher ? `${timeframeLabel(higher.interval)} trend` : "Higher-timeframe trend";
  $("#weekly-trend").textContent = higher ? percent(higher.trend_10_pct) : "Unavailable";
  $("#weekly-note").textContent = higher ? `${timeframeLabel(higher.interval)} RSI ${number(higher.rsi_14)}` : "No higher timeframe for yearly candles";
  $("#range").textContent = `${number(context.support_20)} / ${number(context.resistance_20)}`;
  $("#chart-title").textContent = `${analysis.symbol} · ${timeframeLabel(analysis.interval)} candles · ${displayAsOf}`;
  const health=analysis.feed_health;
  const warning=ArthaLiveMonitor.sourceProblem(health);
  const sourceAge=health?.interval_seconds && Number.isFinite(health.source_bar_age_seconds)?` · bar started ${Math.max(0,Math.round(health.source_bar_age_seconds/60))} min ago`:'';
  const fullFeed=`${cacheMessage(analysis.market_cache)} · latest source bar ${displayAsOf}${sourceAge} · completion unverified${warning?` · ${health.note}`:''}`;
  $('#feed-status').title=fullFeed;
  $('#feed-status').textContent=analysis.market_cache.status==='archived_preview'?`OFFLINE ARCHIVE · ${analysis.symbol} · source ${displayAsOf} · not live`:`${analysis.provider} · ${analysis.market_cache.status==='stale_cache_fallback'?'Refresh failed — saved history':analysis.market_cache.status==='cache_hit'?'Cached bars':'Bars refreshed'} · source ${displayAsOf}${sourceAge} · close unverified${warning?` · ${health.note}`:''}`;
  let feedDetails=$('#feed-details');if(!feedDetails){feedDetails=document.createElement('p');feedDetails.id='feed-details';$('.chart-notes').append(feedDetails);}feedDetails.textContent=fullFeed;
  $('#feed-status').classList.toggle('feed-warning',warning);
  let assurance=$('#data-assurance');
  if(!assurance){assurance=document.createElement('p');assurance.id='data-assurance';assurance.setAttribute('role','status');$('.chart-notes').append(assurance);}
  const audit=analysis.data_assurance, changes=analysis.source_changes;
  assurance.textContent=audit?`${audit.market_scope==='bitcoin_test_only'?'BITCOIN TEST · Coinbase venue only · not NSE validation. ':''}${audit.status==='review_required'?'Data needs review':'Basic data checks passed'} · ${audit.bars} source bars${audit.missing_slots===null?' · session coverage unverified':` · ${audit.missing_slots} missing UTC slots`} · ${changes?.historical_revisions||0} historical revisions · forecast not deployed.`:'';
  $("#chart-note").textContent = `${analysis.candidate_summary.bars_scanned} bars analysed · ${analysis.candidate_summary.detected_candidate_count} recogniser matches. Similar labels can share the same bars. Intraday cursor times are IST; stored event times are UTC. Latest bar close status is unverified.`;
}

function renderLiveFormations(payload) {
  const live = payload.analysis.live_formations;
  if(payload.analysis.market_cache.status==='stale_cache_fallback' || ArthaLiveMonitor.sourceProblem(payload.analysis.feed_health)){
    $('#live-count').textContent='Saved history only';
    $('#live-formations').innerHTML='<p class="empty">Current source freshness is not established. These candles remain available for historical inspection; live formation claims are withheld. Check the provider/source warning above.</p>';
    return;
  }
  $("#live-count").textContent = live.length ? `${live.length} matches on supplied bar` : "No match on supplied bar";
  if (!live.length) {
    $("#live-formations").innerHTML = "<p class=\"empty\">No pattern rule matched the latest supplied bar. Feed freshness and bar completion are unverified.</p>";
    return;
  }
  $("#live-formations").innerHTML = live.map((signal) => {
    const title = signalTitle(signal);
    const direction = formatDirection(signal.expected_direction);
    return `<article class="live-formation ${directionClass(signal.expected_direction)}"><h3>${escapeHtml(title)}</h3><p><b>${escapeHtml(direction)}</b> · ${escapeHtml(shapeExplanation(signal))}</p><div class="live-meta">Supplied bar: ${escapeHtml(signal.date)} UTC · close status unverified · rule fit ${number(signal.candidate_score * 100)}/100; not a probability</div></article>`;
  }).join("");
}

function probabilityMarkup(signal) {
  if (!signal.model_applicable) return "<span>Calibrated forecast</span><b>Unavailable</b>";
  const label = signal.ml_outcome_readiness === "research_baseline" ? "ML outcome score" : "Exploratory ML score";
  if (signal.ml_success_probability === null || signal.ml_success_probability === undefined) return `<span>${label}</span><b>Not available</b>`;
  return `<span>${label}</span><b>${number(signal.ml_success_probability * 100)}%</b>`;
}

function visionMarkup(vision) {
  if (!vision) return "<div class=\"detail\"><b>Visual image check:</b> Awaiting the visual-verifier artifact.</div>";
  if (vision.status === "visual_match") return `<div class="detail"><b>Legacy image label agrees:</b> ${escapeHtml(vision.visual_label)} · real-chart recognition unvalidated</div>`;
  if (vision.status === "visual_disagrees") return `<div class="detail"><b>Legacy image label disagrees:</b> ${escapeHtml(vision.visual_label)} versus ${escapeHtml(vision.expected_label)} · real-chart recognition unvalidated</div>`;
  if (vision.status === "visual_inconclusive") return `<div class="detail"><b>Legacy image check inconclusive:</b> ${escapeHtml(vision.visual_label)} · weak synthetic-image score, not real-chart confidence</div>`;
  return `<div class="detail"><b>Visual image check:</b> ${escapeHtml(vision.note || vision.status)}</div>`;
}

function signalMarkup(signal) {
  const evidence = signal.historical_evidence;
  const historical = evidence ? `${evidence.sample_size} same-stock cases · ${number((evidence.success_rate || 0) * 100)}% hit rate` : "See the ten-bar matrix for available same-symbol outcomes";
  const verifier = signal.ml_verifier ? `${signal.ml_verifier.ml_pattern} · ${number(signal.ml_verifier.ml_confidence * 100)}%` : "Independent labelled comparison unavailable";
  const xai = signal.xai?.factors?.length ? `<div class="xai"><div class="xai-title">LOCAL MODEL SENSITIVITY</div>${signal.xai.factors.map((factor) => `<div class="factor"><span>${escapeHtml(factor.label)}</span><span class="${factor.probability_impact >= 0 ? "positive" : "negative"}">${factor.probability_impact >= 0 ? "+" : ""}${number(factor.probability_impact * 100)} pp</span></div>`).join("")}</div>` : "";
  const detectorXai = signal.ml_verifier?.local_sensitivity?.length ? `<div class="xai"><div class="xai-title">DETECTOR SENSITIVITY</div>${signal.ml_verifier.local_sensitivity.map((factor) => `<div class="factor"><span>${escapeHtml(factor.label)}</span><span class="${factor.probability_impact >= 0 ? "positive" : "negative"}">${factor.probability_impact >= 0 ? "+" : ""}${number(factor.probability_impact * 100)} pp</span></div>`).join("")}</div>` : "";
  const title = signalTitle(signal);
  const states = {forming: "Last candle completion unverified", developing: "Developing structure", breakout_confirmed: "Breakout confirmed on a completed close", invalidated: "Invalidated", expired: "Expired without confirmation", confirmed: "Historical candle shape"};
  const stateLabel = states[signal.signal_state] || signal.signal_state;
  return `<article class="signal">
    <header><div><h3>${escapeHtml(title)}</h3><div class="date">${escapeHtml(signal.date)} UTC · ${escapeHtml(signal.family==='ta_lib_candlestick'?'Candlestick':signal.family.replaceAll("_", " "))}</div></div><span class="badge ${directionClass(signal.expected_direction)}">${formatDirection(signal.expected_direction)}</span></header>
    <p>${escapeHtml(shapeExplanation(signal))}</p>
    <div class="metric-row"><div class="metric"><span>Heuristic shape / context (0–100)</span><b>${number(signal.shape_score * 100)} / ${number(signal.context_score * 100)}</b></div><div class="metric">${probabilityMarkup(signal)}</div></div>
    <div class="detail"><b>Heuristic fit:</b> ${number(signal.candidate_score * 100)}/100 · not a validated setup</div>
    <div class="detail"><b>Pattern role:</b> ${escapeHtml(signal.role || "reversal")}</div>
    <div class="detail"><b>Context:</b> ${escapeHtml(signal.context_note || "Full trend, level and volume context is available.")}</div>
    ${candleReviewMarkup(signal.candle_review)}
    ${visionMarkup(signal.vision_confirmation)}
    <div class="detail"><b>State:</b> ${escapeHtml(stateLabel)}</div>
    ${signal.formation_id ? `<div class="detail"><b>Formation:</b> ${escapeHtml(signal.formation_id)} · ${signal.observation_count} observations grouped · ${signal.geometry.anchors.length} price anchors</div><div class="detail">${signal.transitions.map(t => `${escapeHtml(t.state)}: ${escapeHtml(t.time)}`).join(" → ")}</div>` : ""}
    <div class="detail"><b>Historical:</b> ${escapeHtml(historical)}</div>
    <div class="detail"><b>Reviewed chart comparison:</b> ${escapeHtml(verifier)}${signal.ml_rule_agreement === false ? " · disagreement" : ""}</div>
    <div class="detail"><b>Recognition method:</b> ${escapeHtml(({ta_lib:"TA-Lib candle rule",transparent_rule:"Price and candle rule",price_structure:"Price structure rule"})[signal.source] || signal.source.replaceAll("_", " "))}</div>
    <div class="detail"><b>Research status:</b> Independent recognition accuracy and calibrated forecast remain unvalidated.</div>
    ${xai}${detectorXai}
  </article>`;
}

function candleReviewMarkup(review){
  if(!review)return '';
  const fit=review.context_compatible===true?'Prior-trend context fits':review.context_compatible===false?'Shape only — prior trend does not fit':'Directional context inconclusive';
  const follow={not_directional:'Neutral shape; no directional confirmation',awaiting_close:'Awaiting a completed close',not_observed:'No follow-through within the reviewed window',close_confirmation:'Next-close confirmation observed',range_follow_through:'Later close cleared the pattern range',invalidated_on_close:'Later close invalidated the pattern range'};
  return `<div class="detail"><b>Candle context:</b> ${escapeHtml(fit)} · ${escapeHtml(review.prior_trend.state)} before the pattern · ${escapeHtml(review.location.replaceAll('_',' '))}</div><div class="detail"><b>Close review:</b> ${escapeHtml(follow[review.follow_through]||review.follow_through)}${review.confirmation_required?' · next-close confirmation required by this definition':''}</div><div class="detail"><b>Review boundary:</b> ${number(review.invalidation_price)} · pattern extreme, not a stop order or price target</div>`;
}

function renderSignals(payload) {
  const { analysis } = payload;
  const signals = analysis.detected_signals.slice(-30).reverse();
  const summary = analysis.candidate_summary;
  $("#signal-count").textContent = `Latest ${signals.length} of ${analysis.detected_signals.length} matches · ${summary.bars_scanned} bars`;
  const empty = "No recogniser matched this history. Recognition accuracy still requires independent chart review.";
  $("#signals").innerHTML = signals.length ? signals.map(signalMarkup).join("") : `<p class="empty">${empty}</p>`;
}

function renderLibrary(patterns) {
  const taLibCount = patterns.filter((pattern) => pattern.source === "ta_lib").length;
  const transparentCount = patterns.length - taLibCount;
  const named = new Map();
  for (const pattern of patterns) {
    const name = pattern.display_name || pattern.name;
    if (!named.has(name)) named.set(name, {name, direction:pattern.expected_direction, sources:new Set()});
    named.get(name).sources.add(pattern.source === 'ta_lib' ? 'TA-Lib candle rule' : 'Chart rule');
  }
  $("#library-title").textContent = `${named.size} named patterns and structures · ${patterns.length} underlying rules`;
  $("#pattern-library").innerHTML = [...named.values()].map((pattern) => `<span class="pattern-chip ${directionClass(pattern.direction)}" title="${escapeHtml([...pattern.sources].join(' + '))}">${escapeHtml(pattern.name)}</span>`).join("");
}

function applyChartPayload(payload){
  renderChart(payload);renderSummary(payload);renderLevels();renderLiveFormations(payload);
  renderSignals(payload);renderWindowMatrix(payload.analysis.window_analysis);renderLibrary(payload.available_patterns);
  renderBriefing(payload);renderSetup(payload);window.PatternLensWorkspace.render(payload.analysis.workspace_snapshot);
  window.PatternLensPatterns?.render(payload);
  window.dispatchEvent(new CustomEvent('arthadesk:chart',{detail:payload}));
  pollFailures=payload.analysis.market_cache.status==='stale_cache_fallback'?Math.min(pollFailures+1,3):0;
}

function selectedSocketScope(){return {symbol:$('#symbol').value.trim().toUpperCase(),period:$('#period').value,interval:$('#interval').value,seconds:Number($('#poll-seconds').value)};}
function loadedSocketScope(){const scope=selectedSocketScope();return !!state.payload&&state.chartKey===`${scope.symbol}:${scope.interval}:${scope.period}`;}
function chartViewActive(){return !['#knowledge'].includes(location.hash);}
const chartSocket=new PatternLensSocket.ChartSocket({
  baseUrl:`${location.protocol==='https:'?'wss:':'ws:'}//${location.host}`,
  onPayload:(payload)=>{if(!state.busy&&loadedSocketScope())applyChartPayload(payload);},
  onError:()=>{
    window.PatternLensWorkspace.failed();
    $('#feed-status').textContent=`Socket data refresh failed. Previous chart remains historical · ${state.payload?.analysis.symbol || ''} · ${state.payload?.analysis.as_of || ''} UTC.`;
  },
  onDisconnect:()=>{window.PatternLensWorkspace.failed();nextPollAt=Date.now();},
  onStatus:text=>{const label=$('#connection-status');if(label)label.textContent=text.replace('Socket connected','Updates connected').replace('Socket connecting','Connecting updates').replace('Socket','Updates').replace('REST candle updates','provider candle checks');},
});
const connectionStatus=$('#connection-status');connectionStatus.textContent='Waiting for chart connection';
function syncSocket(){
  if(chartViewActive()&&!state.busy&&!document.hidden&&$('#auto-refresh').checked&&$('#socket-updates').checked&&loadedSocketScope())chartSocket.start(selectedSocketScope());
  else chartSocket.stop();
}
$('#scan-form').addEventListener('input',()=>chartSocket.stop());
$('#scan-form').addEventListener('change',()=>chartSocket.stop());
function resumeChart(){
  if(chartViewActive()&&!document.hidden&&!state.busy&&!loadedSocketScope())runAnalysis();
  else syncSocket();
}
document.addEventListener('visibilitychange',resumeChart);
window.addEventListener('pagehide',()=>chartSocket.stop());
$('#socket-updates').addEventListener('change',()=>{chartSocket.resetRetry();syncSocket();});

async function runAnalysis(isAuto=false) {
  if(state.busy) return;
  if(!isAuto)chartSocket.resetRetry();
  chartSocket.stop();
  const button = $("#run-button");
  const symbol = $("#symbol").value.trim().toUpperCase();
  const period = $("#period").value;
  const interval = $("#interval").value;
  if (!symbol) return;
  state.busy=true;
  if(state.payload&&state.chartKey!==`${symbol}:${interval}:${period}`){
    $('#chart-title').textContent=`${state.payload.analysis.symbol} · previous chart while ${symbol} loads`;
    $('#feed-status').textContent=`Loading ${symbol} · ${interval}. The previous chart remains historical until this request completes.`;
  }
  window.dispatchEvent(new CustomEvent('arthadesk:scope',{detail:{symbol,period,interval}}));
  window.PatternLensWorkspace.availability();
  window.PatternLensPatterns?.syncEnabled();
  const controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),90000);
  button.disabled = true;
  button.textContent = "Loading data…";
  $("#signals").innerHTML = "<p class=\"empty\">Loading price bars and reviewing recent pattern evidence…</p>";
  try {
    await ArthaCharts.ready();
    const query = new URLSearchParams({ period, interval });
    const response = await fetch(`/api/chart/${encodeURIComponent(symbol)}?${query.toString()}`,{signal:controller.signal});
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Chart analysis could not be completed.");
    if ($('#symbol').value.trim().toUpperCase()!==symbol || $('#interval').value!==interval || $('#period').value!==period) return;
    applyChartPayload(payload);
  } catch (error) {
    window.PatternLensWorkspace.failed();
    pollFailures=Math.min(pollFailures+1,3);
    $("#signals").innerHTML = `<p class="error">${escapeHtml(error.message)} Check the ticker, timeframe history limit and network connection, then try again.</p>`;
    $("#chart-title").textContent = "Chart analysis unavailable";
    $("#feed-status").textContent = `Update failed for ${symbol} · ${error.message}`;
    if (state.payload) {
      const prior = state.payload.analysis;
      $('#chart-title').textContent=`${prior.symbol} · ${prior.interval} · previous chart (update failed)`;
      $("#feed-status").textContent += ` Previous chart remains visible · ${prior.symbol}, ${prior.interval}, ${prior.as_of} UTC.`;
    } else {
      let emptyState = $("#market-data-error");
      if (!emptyState) {
        emptyState = document.createElement("p");
        emptyState.id = "market-data-error";
        emptyState.className = "error";
        $("#chart").appendChild(emptyState);
      }
      emptyState.textContent = `No chart data available for ${symbol}. ${error.message}`;
    }
    $('#briefing-title').textContent='Update unavailable';
    $('#briefing-title').className='st-unavailable';
    $('#briefing-copy').textContent='Any previous chart remains historical. Check its symbol and timestamp before using it.';
    $('#briefing-facts').textContent='No fresh analysis available.';
    $('#transition-sequence').textContent='No fresh five-candle review available.';
    $('#setup-copy').textContent='No new setup evidence. Any previous chart is historical.';
    $('#setup-facts').textContent='Unavailable';
  } finally {
    clearTimeout(timeout);
    nextPollAt=Date.now()+Number($('#poll-seconds').value)*1000*(2**pollFailures);
    state.busy=false;
    window.PatternLensWorkspace.availability();
    window.PatternLensPatterns?.syncEnabled();
    button.disabled = false;
    button.textContent = "Analyse symbol";
    syncSocket();
    if(chartViewActive()&&($('#symbol').value.trim().toUpperCase()!==symbol||$('#interval').value!==interval||$('#period').value!==period))queueMicrotask(()=>runAnalysis());
  }
}

$("#interval").addEventListener("change", () => { populatePeriods(false); });
$('#symbol').addEventListener('input',()=>populatePeriods());
$("#scan-form").addEventListener("submit", (event) => { event.preventDefault(); runAnalysis(); });
document.querySelectorAll(".example").forEach((button) => button.addEventListener("click", () => {
  $("#symbol").value = button.dataset.symbol;
  if(button.dataset.symbol==='BTC-USD'){
    $('#interval').value='3m'; populatePeriods(); $('#period').value='1d';
    $('#auto-refresh').checked=true;$('#socket-updates').checked=true;$('#poll-seconds').value='30';
  }
  runAnalysis();
}));
populatePeriods(false);
fetch('/api/patterns').then(response=>{
  if(!response.ok)throw new Error('Pattern catalog unavailable');
  return response.json();
}).then(data=>renderLibrary(data.patterns)).catch(()=>{
  $('#library-title').textContent='Pattern catalog unavailable';
});
if(chartViewActive())runAnalysis();
window.addEventListener('hashchange',resumeChart);
$('#pattern-select').addEventListener('change',event=>{state.selectedKey=event.target.value;state.selectedTransition=false;state.selectedSnapshotRef=null;drawOverlay();});
$('#show-pattern').addEventListener('click',()=>{
  const event=state.payload?.analysis.detected_signals.find(e=>signalKey(e)===state.selectedKey);
  if(!event) return;
  state.selectedSnapshotRef=null;
  state.selectedTransition=false;
  const start=event.geometry?.start_index ?? event.evidence_span?.start_index ?? event.bar_index;
  const end=Math.max(event.bar_index,event.transitions?.at(-1)?.bar_index || 0,event.evidence_span?.end_index || 0);
  const context=Math.max(5,Math.min(14,Math.ceil((end-start+1)/2)));
  setChartRange(start-context,end+context);
  inspectCandle(event.bar_index,true);
});
$('#show-transition').addEventListener('click',()=>{
  const event=state.payload?.analysis.momentum_analysis?.current?.anchor_event;
  if(!event){$('#selected-evidence').textContent='No confirmed trend change in this history.';return;}
  state.selectedKey='';state.selectedTransition=true;state.selectedSnapshotRef=null;
  $('#pattern-select').value='';
  setChartRange(Math.max(-.5,event.index-9.5),event.index+6.5);
  inspectCandle(event.index,true);
});
$('#show-history').addEventListener('click',()=>{state.chart?.timeScale().fitContent();$('#follow-latest').checked=false;});
setInterval(()=>{
  const enabled=$('#auto-refresh').checked;
  $('#poll-status').textContent=state.busy?'Fetching & analysing…':!enabled?'Auto-refresh paused':document.hidden?'Paused · hidden tab':chartSocket.active?`Chart delivery every ${$('#poll-seconds').value}s · upstream cache applies`:`Next HTTP request in ${Math.max(0,Math.ceil((nextPollAt-Date.now())/1000))}s${pollFailures?' · retry backoff':''}`;
  if(chartViewActive()&&enabled&&!document.hidden&&!state.busy&&!chartSocket.active&&Date.now()>=nextPollAt)runAnalysis(true);
},1000);
$('#poll-seconds').addEventListener('change',()=>{nextPollAt=Date.now()+Number($('#poll-seconds').value)*1000;syncSocket();});
$('#auto-refresh').addEventListener('change',()=>{nextPollAt=Date.now()+Number($('#poll-seconds').value)*1000;syncSocket();});

function renderBriefing(payload){
  const m=payload.analysis.momentum_analysis;const current=m?.current;const context=m?.technical_context;
  $('#briefing-title').className=PatternLensTrend.style(current?.direction).className;
  if(!current){$('#briefing-title').textContent='No confirmed transition';$('#briefing-copy').textContent='The loaded history does not establish a confirmed Supertrend origin.';$('#briefing-facts').textContent='More history may be needed.';$('#transition-sequence').textContent='No five-candle transition available.';return;}
  $('#briefing-title').textContent=`${current.direction>0?'Bullish':'Bearish'} regime · ${current.bars_since_transition} bars since flip`;
  $('#briefing-copy').textContent=`Supertrend 20/2 changed on ${current.anchor_event.time} UTC. Completed-bar context as of ${current.as_of} UTC. ${payload.analysis.market_cache.status==='stale_cache_fallback'?'Saved data: the provider refresh failed.':'Provider freshness remains unverified.'}`;
  const facts=[['MACD alignment',current.macd_aligned===null?'Unavailable':current.macd_aligned?'Aligned':'Not aligned'],['Event VWAP',number(current.event_anchored_vwap)],['Prior range',context?.close_beyond_prior_range||'Unavailable'],['Relative volume',context?.relative_volume_prior_20==null?'Unavailable':number(context.relative_volume_prior_20)+'×']];
  $('#briefing-facts').innerHTML=facts.map(([label,value])=>`<div><small>${escapeHtml(label)}</small><strong>${escapeHtml(value)}</strong></div>`).join('');
  const sequence=current.anchor_event.sequence_evidence;
  if(sequence){
    const summary=sequence.summary;
    const names=relationship=>[...new Set(sequence.patterns.filter(p=>p.relationship_to_flip===relationship).map(p=>p.display_name))].join(', ')||'none';
    const rangeBreak=summary.flip_close_below_previous_four_lows?'below the previous four lows':summary.flip_close_above_previous_four_highs?'above the previous four highs':'inside the previous four-bar range';
    const contextual=[...new Set(sequence.patterns.filter(p=>p.context_aligned===true&&p.relationship_to_flip==='directionally_aligned').map(p=>p.display_name))].join(', ')||'none';
    $('#transition-sequence').textContent=`Five candles at the change: ${percent(summary.close_to_close_return*100)} close-to-close; ${summary.lower_close_steps} lower and ${summary.higher_close_steps} higher close steps. Flip closed ${rangeBreak}. Directionally aligned shapes: ${names('directionally_aligned')}. Of these, prior-trend context fits: ${contextual}. Opposed shapes: ${names('directionally_opposed')}. Shared shapes are not independent votes or proof of sustainability. Later confirmation is not used to explain the original flip.`;
  }else $('#transition-sequence').textContent='Five-candle shape review unavailable for this snapshot.';
}

function renderSetup(payload){
  const momentum=payload.analysis.momentum_analysis;
  const current=momentum?.current;
  const sample=momentum?.age_matched_outcomes?.find(row=>row.horizon_bars===5);
  if(!current || !sample){$('#setup-copy').textContent='No completed Supertrend transition is available for an age-matched review.';$('#setup-facts').textContent='Insufficient history';return;}
  const age=current.bars_since_transition;
  $('#setup-copy').textContent=`Earlier ${current.direction>0?'bullish':'bearish'} trends in this same symbol and timeframe were sampled after surviving ${age} completed candle${age===1?'':'s'}. Comparison also keeps event-time MACD alignment the same. Outcomes run from the next open to the fifth close; they are gross observations, not forecast probabilities.${sample.cases<20?' Too few prior cases for a stable estimate.':''}`;
  const facts=[['Comparable cases',String(sample.cases)],['Five-bar positive outcome',sample.cases>=20?`${sample.wins}/${sample.cases} · ${number(sample.success_rate*100)}%`:sample.cases?`${sample.wins}/${sample.cases} · too few`:'No cases'],['Median adverse move',sample.cases?`${number(sample.median_mae*100)}%`:'—'],['Opposite Supertrend flips',sample.cases?`${sample.opposite_flip_failures}/${sample.cases}`:'—']];
  $('#setup-facts').innerHTML=facts.map(([label,value])=>`<div><small>${escapeHtml(label)}</small><strong>${escapeHtml(value)}</strong></div>`).join('');
}

function renderWindowMatrix(matrix) {
  if(!matrix){$('#window-matrix').textContent='Restart the backend to enable window analysis.';return;}
  $('#window-definition').textContent=matrix.definition;
  $('#window-warning').textContent=matrix.warning;
  const dates=matrix.dates.map((d,i)=>`<th title="${escapeHtml(d)} UTC">C${i+1}</th>`).join('');
  $('#window-matrix').innerHTML=`<table class="confidence-table"><thead><tr><th>Pattern</th><th>Fit /100</th>${dates}<th>Historical wins/cases</th><th>Observed success</th><th>95% interval</th><th>Non-positive outcomes</th><th>Median adverse move</th><th>Prior context</th><th>Same-context wins/cases</th><th>Evidence</th></tr></thead><tbody>${matrix.rows.map((row,i)=>`<tr data-row="${i}" tabindex="0"><td>${escapeHtml(row.display_name || row.pattern)}${row.latest_match_provisional?' *':''}</td><td>${number(row.fit_score)}</td>${row.hits.map(hit=>`<td class="${hit?'hit':''}">${hit?'●':'—'}</td>`).join('')}<td>${row.wins}/${row.sample_size}</td><td>${row.observed_success_rate==null?'N/A':number(row.observed_success_rate*100)+'%'}</td><td>${row.wilson_95?row.wilson_95.map(n=>number(n*100)).join('–')+'%':'N/A'}</td><td>${row.non_positive_outcomes}</td><td>${row.median_adverse_excursion==null?'N/A':number(row.median_adverse_excursion*100)+'%'}</td><td>${escapeHtml(row.prior_context)} · ${escapeHtml(row.location.replaceAll('_',' '))}</td><td title="${row.same_context?.wilson_95?'95% interval: '+row.same_context.wilson_95.map(n=>number(n*100)).join('–')+'%':'Insufficient context evidence'}">${row.same_context?row.same_context.wins+'/'+row.same_context.cases+(row.same_context.cases<20?' · too few':''):'N/A'}</td><td>${escapeHtml(row.evidence_status)}</td></tr>`).join('')}</tbody></table><p>* Includes a match on the last supplied candle; completion unverified. Left-to-right: oldest to newest. ${matrix.rows.length?'Top row is the highest heuristic fit, not necessarily a reliable trade.':'No matches in this window.'}</p>`;
  for(const tr of $('#window-matrix').querySelectorAll('tr[data-row]')) {
    const select=()=>{const row=matrix.rows[Number(tr.dataset.row)];const event=state.payload.analysis.detected_signals.find(e=>e.chart_time===row.best_event_time&&(e.canonical_pattern||e.pattern)===row.pattern);if(event){state.selectedKey=signalKey(event);updatePatternSelection(state.payload);$('#show-pattern').click();}};
    tr.addEventListener('click',select);tr.addEventListener('keydown',e=>{if(e.key==='Enter')select();});
  }
}
$('#last-ten').addEventListener('click',()=>{const n=state.payload?.chart.candles.length;if(n)setChartRange(Math.max(-.5,n-10.5),n+1,true);});
$('#last-fifty').addEventListener('click',()=>{const n=state.payload?.chart.candles.length;if(n)setChartRange(Math.max(-.5,n-50.5),n+2,true);});
function stepCandle(delta){const bars=state.payload?.chart.candles;if(!bars?.length)return;const current=bars.findIndex(row=>row.time===state.inspectedTime);const index=Math.max(0,Math.min(bars.length-1,(current<0?bars.length-1:current)+delta));inspectCandle(index,true);const r=state.chart.timeScale().getVisibleLogicalRange();if(r && (index<r.from+2||index>r.to-2)){const width=r.to-r.from;setChartRange(index-width/2,index+width/2);}}
$('#previous-candle').addEventListener('click',()=>stepCandle(-1));
$('#next-candle').addEventListener('click',()=>stepCandle(1));
function zoom(factor){const r=state.chart?.timeScale().getVisibleLogicalRange();if(!r)return;const span=Math.max(3,(r.to-r.from)*factor);const center=(r.to+r.from)/2;setChartRange(center-span/2,center+span/2);}
$('#zoom-in').addEventListener('click',()=>zoom(.65));
$('#zoom-out').addEventListener('click',()=>zoom(1.5));
$('#follow-latest').addEventListener('change',event=>{if(event.target.checked){state.pinnedCandle=false;$('#last-fifty').click();}});
$('#show-macd').addEventListener('change',event=>{const pane=$('#macd-chart');pane.hidden=!event.target.checked;if(event.target.checked){state.macdChart?.applyOptions({width:pane.clientWidth});const range=state.chart?.timeScale().getVisibleLogicalRange();if(range)state.macdChart?.timeScale().setVisibleLogicalRange(range);}});
