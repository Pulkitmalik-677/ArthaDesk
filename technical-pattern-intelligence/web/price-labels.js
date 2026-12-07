/* Pure wording for the two prices a stock page can show. No network, no HTML.
   The headline price is the latest DAILY bar close from the quote board. The chart's last candle is a bar of the selected
   timeframe. They come from different bars, so they can differ, and both are provider research data with the close unverified. */
(function(root){
  const unit={ '3m':'3-minute','5m':'5-minute','15m':'15-minute','1h':'1-hour','1d':'daily','1wk':'weekly','1mo':'monthly','1y':'yearly' };
  const kolkata=(iso,options)=>{const d=new Date(iso);return Number.isNaN(d.valueOf())?null:new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',...options}).format(d);};
  const dateIST=iso=>kolkata(iso,{day:'2-digit',month:'short',year:'numeric'});
  const timeIST=iso=>{const t=kolkata(iso,{day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});return t?t+' IST':null;};
  // Prices are shown to two decimals, so a gap under half a unit of the last shown digit is a tie, not a difference.
  const TIE=0.005;
  function describe({quote,chart,money}){
    const fmt=typeof money==='function'?money:n=>String(n);
    const out={headline:null,chart:null,comparison:null,differs:null};
    if(quote?.price!=null&&Number.isFinite(quote.price)&&quote.status!=='unavailable'){
      const when=quote.source_at_utc?dateIST(quote.source_at_utc):null;
      const forming=quote.feed_health?.status==='current_session_bar';
      out.headline='Headline price: latest daily bar close '+fmt(quote.price)+(when?' · daily bar dated '+when:'')+
        (forming?' · still forming during the session':'')+' · provider research data, not an exchange tick';
    }
    if(chart&&Number.isFinite(chart.close)){
      const name=unit[chart.interval]||chart.interval,longBar=['1d','1wk','1mo','1y'].includes(chart.interval);
      // A daily bar starts at midnight UTC, which reads as 05:30 IST. Longer bars are named by date, not by a clock time.
      const start=chart.source_time?(longBar?dateIST(chart.source_time):timeIST(chart.source_time)):null;
      out.chart='Chart: last '+name+' bar close '+fmt(chart.close)+(start?(longBar?' · bar dated ':' · bar starting ')+start:'')+' · close unverified';
    }
    if(out.headline&&out.chart){
      const diff=chart.close-quote.price,pct=quote.price?diff/quote.price*100:null;
      const daily=chart.interval==='1d';
      if(Math.abs(diff)<TIE)out.comparison=daily?'The chart and the headline show the same daily bar.':'The last chart bar close matches the headline price.';
      else out.comparison='The last chart bar close is '+fmt(Math.abs(diff))+(pct===null?'':' ('+(diff>0?'+':'−')+Math.abs(pct).toFixed(3)+'%)')+
        (diff>0?' above':' below')+' the headline price. They come from different bars, so a small difference is expected.';
      out.differs=Math.abs(diff)>=TIE;
    }
    return out;
  }
  // Shown while the quote board has not answered yet. A daily bar starts at midnight UTC, which reads as 05:30 IST, so a long bar is named by date.
  function chartOnlyNote(chart){
    const longBar=chart&&['1d','1wk','1mo','1y'].includes(chart.interval);
    const when=chart&&chart.source_time?(longBar?dateIST(chart.source_time):timeIST(chart.source_time)):null;
    return 'Chart close only'+(when?(longBar?' · bar dated ':' · bar starting ')+when:'')+' · not an independent live quote';
  }
  const api={describe,chartOnlyNote,unit,timeIST,dateIST};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.ArthaPriceLabels=api;
})(typeof globalThis!=='undefined'?globalThis:this);
