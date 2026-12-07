/* Display semantics only. Candle colour does not determine Supertrend direction. */
(function(root){
  const bullish=Object.freeze({color:'#22c55e',label:'Bullish',arrow:'↑',className:'st-bullish'});
  const bearish=Object.freeze({color:'#ef5350',label:'Bearish',arrow:'↓',className:'st-bearish'});
  const unavailable=Object.freeze({color:'#94a3b8',label:'Unavailable',arrow:'',className:'st-unavailable'});
  function style(direction){
    if(!Number.isFinite(direction))return unavailable;
    return direction>0?bullish:direction<0?bearish:unavailable;
  }
  /* Which candle a Supertrend reading belongs to. The candle readout can sit on the final supplied candle (close
     unverified). The interpretation, chat and Technical pane use the last historical candle, one bar earlier, so the
     two can legitimately differ. This names the as-of candle instead of leaving that to the reader. */
  function asOf(chart,index){
    const candles=chart?.candles||[],inspection=chart?.inspection||[],last=candles.length-1;
    const here=style(inspection[index]?.st_direction);
    const finalSupplied=last>=0&&index===last;
    const historicalIndex=last>=1?last-1:-1;
    const historical=historicalIndex>=0?style(inspection[historicalIndex]?.st_direction):unavailable;
    return {
      index,finalSupplied,here,
      scope:finalSupplied?'final supplied candle · close unverified':'this candle',
      historical,historicalTime:historicalIndex>=0?candles[historicalIndex]?.time??null:null,
      historicalLine:historicalIndex>=0?inspection[historicalIndex]?.supertrend??null:null,
      differs:finalSupplied&&historical!==unavailable&&here!==unavailable&&historical!==here
    };
  }
  const api={style,asOf};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.PatternLensTrend=api;
})(globalThis);
