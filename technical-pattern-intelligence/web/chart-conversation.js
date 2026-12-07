/* Small, testable chat transport. No chart facts are accepted from the browser. */
(function(root,factory){
  const api=factory();
  if(typeof module==='object'&&module.exports)module.exports=api;
  else root.PatternLensConversation=api;
})(typeof window!=='undefined'?window:globalThis,function(){
  function matches(answer,snapshot){return !!answer&&!!snapshot&&answer.snapshot_id===snapshot.snapshot_id&&answer.symbol===snapshot.symbol&&answer.interval===snapshot.interval;}
  class Conversation{
    constructor(options){this.fetch=options.fetch||globalThis.fetch.bind(globalThis);this.change=options.onChange||(()=>{});this.messages=[];this.snapshot=null;this.topic='overview';this.busy=false;this.generation=0;this.request=null;}
    setSnapshot(snapshot){
      const nextKey=snapshot?`${snapshot.symbol}:${snapshot.interval}`:null;
      const oldKey=this.snapshot?`${this.snapshot.symbol}:${this.snapshot.interval}`:null;
      if(nextKey!==oldKey){this.clear();}
      else if(snapshot?.snapshot_id!==this.snapshot?.snapshot_id){this.cancel();}
      this.snapshot=snapshot;this.change();
    }
    cancel(){this.generation++;this.request?.abort();this.request=null;this.busy=false;}
    clear(){this.cancel();this.messages=[];this.topic='overview';this.change();}
    async ask(question){
      const text=String(question||'').trim().slice(0,600);
      if(!text||!this.snapshot||this.busy)return false;
      const scope={...this.snapshot};const generation=++this.generation;
      const previousQuestion=[...this.messages].reverse().find(turn=>turn.answer)?.question||'';
      const controller=new AbortController();this.request=controller;this.busy=true;
      const turn={question:text,answer:null,error:null};this.messages.push(turn);this.messages=this.messages.slice(-12);this.change();
      const timeout=setTimeout(()=>controller.abort(),27000);
      try{
        const response=await this.fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},signal:controller.signal,
          body:JSON.stringify({snapshot_id:scope.snapshot_id,symbol:scope.symbol,interval:scope.interval,question:text,previous_topic:this.topic,previous_question:previousQuestion})});
        const answer=await response.json();
        if(generation!==this.generation)return false;
        if(!response.ok)throw new Error(answer.detail||'The chart explanation is unavailable.');
        if(!matches(answer,this.snapshot))throw new Error('Chart evidence changed. Ask again on the current chart.');
        turn.answer=answer;this.topic=answer.topic;return true;
      }catch(error){if(generation===this.generation)turn.error=error.name==='AbortError'?'The explanation timed out. You can retry; the chart remains available.':error.message;return false;}
      finally{clearTimeout(timeout);if(generation===this.generation){this.busy=false;this.request=null;this.change();}}
    }
  }
  return {Conversation,matches};
});
