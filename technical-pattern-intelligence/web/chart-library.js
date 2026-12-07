/* Load chart tools only when needed; news must not depend on the chart library. The library is vendored (web/vendor), so a network failure cannot break the chart. */
(function(root,factory){
  const api=factory();if(typeof module==='object')module.exports=api;else root.ArthaCharts=api.create(root,root.document);
})(typeof globalThis==='undefined'?this:globalThis,function(){
  function create(host,document){
    let pending=null;
    return {ready(){
      if(host.LightweightCharts)return Promise.resolve(host.LightweightCharts);
      if(pending)return pending;
      pending=new Promise((resolve,reject)=>{
        const script=document.createElement('script');let finished=false;
        const finish=error=>{
          if(finished)return;finished=true;host.clearTimeout(timer);
          if(error){script.remove();pending=null;reject(new Error('Chart tools could not load. News remains available; retry the chart when the connection recovers.'));}
          else resolve(host.LightweightCharts);
        };
        script.src='/assets/vendor/lightweight-charts-4.2.2.standalone.production.js';
        script.async=true;script.onload=()=>finish(!host.LightweightCharts);script.onerror=()=>finish(true);
        const timer=host.setTimeout(()=>finish(true),15000);
        document.head.appendChild(script);
      });
      return pending;
    }};
  }
  return {create};
});
