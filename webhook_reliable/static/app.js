'use strict';
const el=id=>document.getElementById(id);
let currentId=null;
async function api(path, data){
  const response=await fetch(path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  const body=await response.json(); if(!response.ok) throw Error(body.error||'Request failed');return body;
}
function row(parent, values){const tr=document.createElement('tr'); for(const value of values){const td=document.createElement('td'); if(value instanceof Node)td.append(value);else td.textContent=value;tr.append(td);}parent.append(tr);}
const formatTime=t=>t?new Date(t*1000).toLocaleString():'—';
async function detail(id){
  const item=await api('/api/events/'+encodeURIComponent(id));currentId=id;
  el('placeholder').hidden=true;el('detail').hidden=false;
  el('status').textContent=item.state.toUpperCase();el('delivery-id').textContent=item.id;
  el('delivery-event').textContent=item.event_type+' · '+item.mode;el('next').textContent=formatTime(item.next_attempt);
  el('trace').replaceChildren();
  item.trace.forEach(attempt=>row(el('trace'),[attempt.number,formatTime(attempt.attempted_at),attempt.result]));
}
async function refresh(){
  const [metrics,events]=await Promise.all([api('/api/metrics'),api('/api/events')]);
  Object.entries(metrics).forEach(([id,value])=>el(id).textContent=value);el('events').replaceChildren();
  if(!events.length)row(el('events'),['No events yet','—','—','—','—','—']);
  for(const item of events){
    const btn=document.createElement('button');btn.className='secondary';btn.textContent='Inspect';
    btn.addEventListener('click',()=>handle(()=>detail(item.id)));
    row(el('events'),[item.id,item.event_type,item.state,item.attempts,formatTime(item.created),btn]);
  }
  if(currentId)await detail(currentId);
}
async function handle(action){try{await action();}catch(error){el('message').textContent=error.message;}}
el('demo').addEventListener('submit',event=>{event.preventDefault();handle(async()=>{
  const data=await api('/api/demo',{event_type:el('event-type').value,mode:el('mode').value});currentId=data.id;
  el('message').textContent='Event accepted and queued.';await refresh();
});});
el('process').addEventListener('click',()=>handle(async()=>{
  const {results}=await api('/api/process',{});el('message').textContent=results.length+' eligible delivery attempt(s) processed.';await refresh();
}));
el('refresh').addEventListener('click',()=>handle(refresh));handle(refresh);
