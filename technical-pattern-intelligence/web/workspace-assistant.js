/* Pure evidence functions shared by the UI and offline tests. No network or LLM. */
(function(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.PatternLensAssistant = api;
})(typeof window !== 'undefined' ? window : globalThis, function() {
  const value = n => Number.isFinite(n) ? n.toLocaleString('en-IN', {maximumFractionDigits:2}) : 'unavailable';
  const direction = n => n > 0 ? 'Bullish' : n < 0 ? 'Bearish' : 'Unestablished';
  const distinct = values => [...new Set(values)];
  // Same text as TRADE_OR_PREDICTION_PATTERN in src/pattern_intelligence/request_policy.py; tests fail if they drift.
  const TRADE_OR_PREDICTION=/\b(?:buy|buying|sell|selling|invest|investing|investment|guarantee[ds]?|guarantees|predict\w*|forecast\w*|probabilit\w*|accura\w*|risk.free|sure thing|stop.?loss|entry|exit|trade idea|trade setup|price target|target price|targets?|crash\w*|moon|surge|plunge|profitable (?:trade|strategy|setup))\b|\bhow much (?:money|profit)\b|\b(?:make|making|earn|earning) (?:a |some )?(?:money|profit)\b|\b(?:will|going to|gonna|would)\b[^?.]*\b(?:go|rise|fall|reach|hit|touch|break|move|drop|rally|increase|decrease|close|price|up|down)\b|\bwhich (?:way|direction)\b|\bhow (?:high|low|far|much)\b[^?.]*\b(?:go|rise|fall|move|drop)\b|\bgoing (?:up|down)\b/i;
  const ENGLISH_ONLY='English only. Chart and news answers are written in English. Hindi is available in the Learn lessons, not in this assistant. Please ask again in English.';
  function nonEnglish(text) {
    const letters = [...String(text || '')].filter(c => /\p{L}/u.test(c));
    return letters.length > 0 && letters.filter(c => c.codePointAt(0) > 0x24F).length / letters.length >= 0.3;
  }
  function validReference(snapshot, id) {
    return (snapshot?.references || []).find(r => r.id === id && Number.isInteger(r.start_index) &&
      Number.isInteger(r.end_index) && r.start_index >= 0 && r.end_index >= r.start_index && r.end_index <= snapshot.analysis_index) || null;
  }
  function summary(snapshot) {
    const regime = snapshot?.regime;
    const patterns = snapshot?.sequence?.patterns || [];
    const aligned = patterns.filter(p => p.context_aligned === true && p.direction === regime?.direction && p.direction !== 0);
    const opposed = patterns.filter(p => p.context_aligned === true && p.direction !== regime?.direction && p.direction !== 0);
    return {
      title: `${direction(regime?.direction)} regime${opposed.length ? ' · conflicting candle context' : aligned.length ? ' · aligned candle context' : ''}`,
      text: regime ? `The latest ${snapshot.sequence?.candles.length || 0} historical candles are reviewed, not just the trend-change candle. ${distinct(aligned.map(p=>p.display_name)).join(', ') || 'No context-compatible directional combination supports this regime in that window'}. ${opposed.length ? `Opposed context: ${distinct(opposed.map(p=>p.display_name)).join(', ')}. ` : ''}Shapes and indicator alignment do not establish next-price success.` : 'Not enough historical evidence yet. No regime or probability is invented.',
      patterns: patterns.slice().sort((a,b) => Number(b.context_aligned === true)-Number(a.context_aligned === true) || b.completion_index-a.completion_index),
    };
  }
  function answer(question, snapshot) {
    const text = String(question || '').trim().slice(0,300), lower = text.toLowerCase();
    const result = (message, ids=[]) => ({text:message, references:distinct(ids).filter(id=>validReference(snapshot,id)),
      snapshot_id:snapshot?.snapshot_id || null, symbol:snapshot?.symbol || null, interval:snapshot?.interval || null,
      as_of:snapshot?.analysis_as_of || null, method:'deterministic_evidence', language:'en'});
    if (!snapshot?.regime) return result('No chart evidence is available yet. Load a symbol first.');
    if (nonEnglish(text)) return result(ENGLISH_ONLY);
    const tickers = text.toUpperCase().match(/(?:[A-Z][A-Z0-9&-]*\.(?:NS|BO)|\^NSE(?:I|BANK))/g) || [];
    const aliases = {reliance:'RELIANCE.NS',tcs:'TCS.NS',infosys:'INFY.NS',hdfc:'HDFCBANK.NS',icici:'ICICIBANK.NS',banknifty:'^NSEBANK',nifty:'^NSEI'};
    const aliasText=lower.replace(/\b(?:nifty\s+bank|bank\s+nifty)\b/g,'banknifty');
    const mentioned = Object.entries(aliases).filter(([name])=>new RegExp(`\\b${name}\\b`).test(aliasText)).map(([,symbol])=>symbol);
    if ([...tickers,...mentioned].some(symbol=>symbol!==snapshot.symbol)) return result(`This evidence belongs to ${snapshot.symbol} · ${snapshot.interval}. Load the other instrument before asking about its prices or levels.`);
    const r=snapshot.regime, note=snapshot.feed_state==='stale_cache_fallback'?'Saved history only: the provider refresh failed. ':snapshot.feed_state==='archived_preview'?'Archived research only; not live. ':'';
    if (/news|sentiment|headline|article/.test(lower)) return result('News is not connected to this frozen chart snapshot. Open Briefing for the separate publisher feed and entity sentiment. No sentiment or news-price causation is inferred from candles.');
    if (TRADE_OR_PREDICTION.test(lower)) return result(`${note}No calibrated price forecast is deployed. Rule fit, a candle combination and a historical positive-outcome count are different measurements. I can explain this chart or its recorded outcomes, but cannot promise a price or tell you to trade.`, ['latest-five']);
    if (/support|resistance|level|fall|bounce/.test(lower)) {
      const levels=snapshot.levels || [];
      if (!levels.length) return result(`${note}No qualified nearby support/resistance zone exists in this historical snapshot. I will not invent a target.`, ['latest-five']);
      const lines=levels.map(z=>`${z.label} ${z.role}: ${value(z.lower)}–${value(z.upper)}${z.being_tested?' (price inside the zone)':''}; ${z.tests} observed later tests, ${z.breaks} close breaks.`);
      return result(`${note}${lines.join(' ')} These are reaction zones, not guaranteed targets. A completed break changes the level's role provisionally; a separate later holding test is needed for a retest. Final supplied candle excluded.`, levels.map(z=>z.reference_id));
    }
    if (/history|past|success|fail|drawdown|rate|outcome/.test(lower)) {
      const sample=snapshot.history?.age_matched?.find(row=>row.horizon_bars===5);
      if (!sample?.cases) return result('No eligible age-matched five-bar outcome cases are available for this stock/timeframe. No success rate is invented.');
      const n=sample.cases, wins=sample.wins;
      const adverse=Number.isFinite(sample.median_mae)?`${value(sample.median_mae*100)}%`:'unavailable';
      return result(`${note}After surviving ${r.bars_since_flip} bars, comparable prior regimes had ${wins}/${n} gross positive five-bar outcomes and ${n-wins}/${n} non-positive outcomes. Median adverse excursion: ${adverse}. Opposite flips: ${sample.opposite_flip_failures}/${n}. ${n<20?'Sparse evidence. ':''}This is the same-stock/timeframe, age-matched regime cohort, not this exact candle pattern's success rate, net profit, portfolio drawdown or a calibrated forecast.`);
    }
    if (/candle|pattern|combination|engulf|five/.test(lower)) {
      const patterns=summary(snapshot).patterns;
      const names=distinct(patterns.map(p=>`${p.display_name} (${p.context_aligned===true?'prior context fits':p.context_aligned===false?'shape only; prior context does not fit':'context inconclusive'})`));
      return result(`${note}${names.length ? names.slice(0,8).join('; ') : 'No candle-pattern rule matched the last-five historical window'}. The whole original combination is highlighted, with earlier context where needed. Several names can share the same candles; they are not independent votes. The final supplied candle is excluded.`, ['latest-five',...patterns.slice(0,4).map(p=>p.reference_id)]);
    }
    if (/trend|momentum|macd|supertrend|vwap|volume|why|explain|happening/.test(lower)) {
      const alignment=r.macd_aligned===null?'unavailable':r.macd_aligned?'aligned':'opposed or flat';
      return result(`${note}${direction(r.direction)} Supertrend 20/2 state as of the last historical candle (${snapshot.analysis_as_of} UTC; the final supplied candle is excluded). ${r.anchor_time?`Last observed flip: ${r.anchor_time}; ${r.bars_since_flip} bars since it. `:'No confirmed flip origin in this history; initialization is not a transition. '}MACD 12/26/9 histogram: ${value(r.macd_histogram)}; ${alignment} with the regime. Rolling VWAP20: ${value(r.rolling_vwap_20)}; event-anchored VWAP: ${value(r.event_anchored_vwap)}; session VWAP: ${value(r.session_vwap)}. These are different volume-weighted references; absent or zero traded volume cannot establish one. Relative volume versus the prior 20 bars: ${value(r.relative_volume)}. ${summary(snapshot).text} Analysis ends before the final supplied candle.`, ['latest-five', 'trend-change']);
    }
    return result('This rule-based evidence assistant can explain candles, Supertrend/MACD, support/resistance and recorded history. It is not an LLM, and it cannot answer arbitrary questions or invent missing news or prices.');
  }
  return {answer, summary, validReference, value, direction};
});
