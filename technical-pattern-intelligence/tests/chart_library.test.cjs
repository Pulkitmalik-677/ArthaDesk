const assert=require('node:assert/strict');
const {create}=require('../web/chart-library.js');
(async()=>{
  let append=0,script;
  const host={setTimeout,clearTimeout};
  const doc={createElement(){return {remove(){}};},head:{appendChild(value){append++;script=value;}}};
  const loader=create(host,doc);
  assert.equal(append,0,'news/initialization must not contact chart CDN');
  const first=loader.ready(),second=loader.ready();
  assert.equal(first,second);assert.equal(append,1);
  assert.match(script.src,/^\/assets\/vendor\/lightweight-charts-4\.2\.2\.standalone\.production\.js$/,'the chart library is served from this app, not from a CDN');
  host.LightweightCharts={version:'fixture'};script.onload();
  assert.equal(await first,host.LightweightCharts);await loader.ready();assert.equal(append,1);
  delete host.LightweightCharts;
  const retryLoader=create(host,doc);const failed=retryLoader.ready();script.onerror();
  await assert.rejects(failed,/News remains available/);
  const retry=retryLoader.ready();host.LightweightCharts={version:'fixture'};script.onload();await retry;
  console.log('Chart-library checks passed: lazy loading, shared requests, explicit failure and retry without blocking news.');
})().catch(error=>{console.error(error);process.exitCode=1;});
