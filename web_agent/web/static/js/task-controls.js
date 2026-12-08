import {request,streamMessage} from './api.js';
import {t} from './preferences.js';
import {stepKey} from './i18n.js';
import {showError} from './views.js';
import {createSearchHistory} from './search-ui.js';
let searchHistory=null;
let task=null,sid=null,poller=null,ticker=null,streaming=false;
const $=s=>document.querySelector(s);
const running=()=>task&&['running','stopping'].includes(task.state);
function publish(){document.dispatchEvent(new CustomEvent('task-running-changed',{detail:{running:!!running(),stopping:task?.state==='stopping'}}));}
function phase(){if(!task)return '';if(task.state!=='running')return t('task.'+task.state);const key=stepKey(task.phase);return t(key)===key?t('task.running'):t(key,task.phase_params);}
function paint(){
 const panel=$('#task-panel');panel.hidden=!task;
 if(!task){publish();return;}
 const seconds=running()?Math.max(0,(Date.now()-new Date(task.started_at).getTime())/1000):task.seconds;
 $('#task-state').textContent=phase();$('#task-time').textContent=t('task.elapsed',{seconds:Math.floor(seconds||0)});
 $('#task-stop').hidden=!running();$('#task-stop').disabled=task.state==='stopping';
 const interrupted=['failed','stopped'].includes(task.state),showDraft=interrupted||running()&&!streaming;
 $('#task-recovery').hidden=!showDraft;$('#task-question').textContent=showDraft?task.question:'';
 $('#task-partial').textContent=showDraft?task.partial||'':'';
 $('#task-continue').hidden=!interrupted||!task.partial;$('#task-retry').hidden=!interrupted;
 $('#task-actions').hidden=!interrupted;$('#task-copy').hidden=!task.partial;
 $('#task-error').textContent=task.error?t('error.'+task.error,task.error_params):'';
 if(searchHistory){searchHistory.restore(!streaming&&['running','stopping','failed','stopped'].includes(task.state)?task.tool_events:[],task.state);}
 publish();
}
function accept(value){task=value;paint();}
export async function refreshTask(sessionId){
 sid=sessionId;clearInterval(poller);clearInterval(ticker);
 try{accept((await request(`/api/sessions/${sid}/task`)).task);}catch(_){accept(null);}
 ticker=setInterval(paint,1000);
 if(running())poller=setInterval(async()=>{if(streaming)return;try{
  const wasRunning=running();const sessionId=sid;const data=await request(`/api/sessions/${sessionId}/task`);if(sid!==sessionId)return;accept(data.task);
  if(wasRunning&&!running()){clearInterval(poller);document.dispatchEvent(new Event('task-settled'));}
 }catch(_){}},1000);
}
export async function controlledStream(sessionId,body,onEvent,endpoint='messages'){
 sid=sessionId;streaming=true;
 const requestId=crypto.randomUUID().replaceAll('-','');
 accept({id:requestId,state:'running',phase:'sending',started_at:new Date().toISOString(),seconds:0});
 clearInterval(ticker);ticker=setInterval(paint,1000);
 try{return await streamMessage(sessionId,{...body,request_id:requestId},event=>{
  if(event.type==='task'||event.type==='heartbeat'){if(event.task)accept(event.task);}
  if(event.type==='status'&&task){task.phase=event.code;task.phase_params=event.params||{};paint();}
  if(event.type==='done'&&event.task)accept(event.task);
  if(event.type.startsWith('tool_')&&task){(task.tool_events ||= []).push(event);}
  onEvent(event);
 },endpoint);}finally{streaming=false;await refreshTask(sessionId);}
}
async function stop(){
 if(!running()||task.state==='stopping')return;
 task.state='stopping';paint();
 try{accept((await request(`/api/sessions/${sid}/stop`,{method:'POST',body:{task_id:task.id}})).task);}catch(_){await refreshTask(sid);}
}
export function initTaskControls(){
 searchHistory=createSearchHistory($('#task-panel'),t);
 $('#task-stop').addEventListener('click',stop);document.addEventListener('task-stop',stop);
 $('#task-copy').addEventListener('click',async()=>{
  try{await navigator.clipboard.writeText(task.partial||'');const button=$('#task-copy');button.title=t('copied');button.setAttribute('aria-label',t('copied'));setTimeout(()=>{button.title=t('copy');button.setAttribute('aria-label',t('copy'));},1800);}
  catch(_){showError({code:'copyFailed'});}
 });
 for(const [id,mode] of [['task-continue','continue'],['task-retry','retry']])$('#'+id).addEventListener('click',()=>{
  document.dispatchEvent(new CustomEvent('task-recover',{detail:{task_id:task.id,mode,question:task.question,turn_number:task.turn_number}}));
 });
 document.addEventListener('preferences-changed',paint);
}
