/* Display-only formatting: stored bar identities always remain UTC seconds. */
(function(root){
  const cache=new Map();
  const intraday=interval=>['3m','5m','15m','1h'].includes(interval);
  function date(time){
    if(typeof time==='number')return new Date(time*1000);
    if(typeof time==='string')return new Date(`${time}T00:00:00Z`);
    return new Date(Date.UTC(time.year,time.month-1,time.day));
  }
  function format(value,zone,options){
    const key=zone+JSON.stringify(options);
    if(!cache.has(key))cache.set(key,new Intl.DateTimeFormat('en-IN',{timeZone:zone,...options}));
    return cache.get(key).format(value);
  }
  function candleLabel(time,interval){
    const value=date(time);
    if(!intraday(interval))return value.toISOString().slice(0,10);
    return format(value,'Asia/Kolkata',{day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})+' IST';
  }
  function tickLabel(time,type,interval){
    const options=[{year:'numeric'},{month:'short'},{day:'2-digit'},
      {hour:'2-digit',minute:'2-digit',hour12:false},
      {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}][type]||{day:'2-digit'};
    return format(date(time),intraday(interval)?'Asia/Kolkata':'UTC',options);
  }
  const api={candleLabel,tickLabel};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.PatternLensClock=api;
})(globalThis);
