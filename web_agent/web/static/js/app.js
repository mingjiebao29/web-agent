// Browser composition and user actions. Rendering, transport, and preferences live separately.
import {ApiError, request, encodeFile} from './api.js';
import {getPreferences, initPreferences, t} from './preferences.js';
import {showError, renderSessionList, renderSession, createPending, refreshLocalizedResponses} from './views.js';
import {markTranslation, sessionTitleKey} from './i18n.js';
import {initInterface} from './interface.js';
import {renderSkills, closeTools} from './skills.js';
import {initAccount, currentUser} from './account.js';
import {renderDraftAttachments} from './attachments.js';
import {resolveModelId} from './model-selection.js';
import {initSelectMenus} from './select-menu.js';
import {initSkillLibrary} from './skill-library.js';
import {confirmDelete} from './confirm-dialog.js';
import {controlledStream,refreshTask,initTaskControls} from './task-controls.js';
import {createSearchControls} from './search-controls.js';

const state = {session: null, sessions: [], skills: [], busy: false, meta: null};
const $ = selector => document.querySelector(selector);
let searchControls;
const LAST_SESSION = 'web-agent-last-session';
const storage = {
  get() { try { return localStorage.getItem(LAST_SESSION) || localStorage.getItem('interview-agent-last-session'); } catch (_) { return null; } },
  set(value) { try { localStorage.setItem(LAST_SESSION, value); } catch (_) {} },
};

function setBusy(value) {
  state.busy = value;
  const locked=value||state.taskRunning;
  $('#send').disabled = value&&!state.taskRunning;
  $('#question').readOnly = locked;
  $('#sessions').inert = locked;
  for (const selector of ['#new-chat', '#import-file', '#choose-import', '#tools-toggle']) $(selector).disabled = locked;
  $('#model-choice').disabled = locked;
  searchControls?.sync(state.session?.options.search_mode || 'auto', locked);
  $('#choose-document').disabled = locked;
  $('#document-file').disabled = locked;
  for (const button of document.querySelectorAll('#draft-attachments button')) button.disabled = locked;
  for (const button of document.querySelectorAll('[data-skill-id], #clear-skill, [data-regenerate], [data-suggestion], [data-edit-message], [data-message-save]')) button.disabled = locked;
  for (const input of document.querySelectorAll('.message-edit-input')) input.readOnly = locked;
}

async function action(task) {
  if (state.busy || state.taskRunning) return;
  setBusy(true);
  showError();
  try { await task(); }
  catch (error) { showError(error); }
  finally { setBusy(false); }
}

function listSessions() {
  renderSessionList(state.sessions, state.session?.id, {
    select: id => action(() => loadSession(id)),
    rename: (item, title) => action(async () => {
      await request(`/api/sessions/${item.id}`, {method: 'PATCH', body: {title}});
      if (item.id === state.session.id) await loadSession(item.id);
      else await refreshList();
    }),
    remove: item => action(async () => {
      if (!await confirmDelete()) return;
      await request(`/api/sessions/${item.id}`, {method: 'DELETE'});
      if (state.session.id === item.id) await createSession();
      else await refreshList();
    }),
  }, $('#session-search').value);
}

async function refreshList() {
  state.sessions = (await request('/api/sessions')).sessions;
  listSessions();
}

async function useSession(session) {
  const preserveScroll = state.session?.id === session.id;
  state.session = session;
  searchControls.sync(session.options.search_mode || 'auto', state.busy || state.taskRunning);
  storage.set(session.id);
  history.replaceState(null, '', `/?session=${session.id}`);
  await renderSession(session, {preserveScroll});
  await refreshTask(session.id);
  updateBackendLabel();
  updateSkills();
  updateAttachments();
  await refreshList();
}

async function loadSession(id) {
  await useSession(await request(`/api/sessions/${id}`));
}

async function createSession() {
  await useSession(await request('/api/sessions', {method: 'POST'}));
  $('#question').value = '';
}

function updateSkills() {
  const selection = state.session?.skill_mode === 'manual' ? state.session.skill_id : 'auto';
  renderSkills(state.skills.filter(s=>s.enabled!==false), selection, selectSkill, state.busy);
  updateComposerContext();
}

function updateComposerContext() {
  $('#composer-context').hidden = state.session?.skill_mode !== 'manual' && !state.session?.pending_documents?.length;
}

function updateAttachments() {
  renderDraftAttachments(state.session?.pending_documents || [], id => action(async () => {
    state.session = await request(`/api/sessions/${state.session.id}/documents/${id}`, {method: 'DELETE'});
    updateAttachments(); await refreshList();
  }), state.busy);
  updateComposerContext();
}

function selectSkill(skill_id) {
  closeTools();
  return action(async () => {
    const body = skill_id === 'auto' ? {skill_mode: 'auto'} : {skill_id};
    await useSession(await request(`/api/sessions/${state.session.id}`, {method: 'PATCH', body}));
    $('#question').focus();
  });
}

function setFileName(selector, name) {
  const element = $(selector);
  if (name) { delete element.dataset.i18n; element.textContent = name; }
  else { markTranslation(element, 'noFileSelected'); element.textContent = t('noFileSelected'); }
}

function updateBackendLabel() {
  if (!state.meta) return;
  const label = $('#backend-label');
  if (state.meta.backend === 'local-preview') markTranslation(label, 'preview');
  else delete label.dataset.i18n;
  const selected = $('#model-choice').value;
  const model = selected;
  label.textContent = state.meta.backend === 'local-preview' ? t('preview') :
    ({'deepseek-flash': 'DeepSeek Flash', 'deepseek-v4-pro': 'DeepSeek Pro'}[model] || model);
}

async function addDocument(name, content_base64) {
  state.session = await request(`/api/sessions/${state.session.id}/documents`, {
    method: 'POST', body: {name, content_base64},
  });
  updateAttachments(); await refreshList(); closeTools();
}

function options() {
  return {temperature: Number($('#temperature').value), top_p: Number($('#top-p').value),
    max_tokens: Number($('#max-tokens').value), evidence_limit: Number($('#evidence-limit').value),
    model: $('#model-choice').value, thinking: state.meta.thinking, search_mode: state.session?.options.search_mode || 'auto'};
}

initPreferences();
initInterface(showError);
initSelectMenus();
initTaskControls();
searchControls = createSearchControls({group:$('#search-toggle-group'), toggle:$('#web-search-toggle'),
  label:$('#search-chip-label'), close:$('#search-chip-close'), disabled:$('#search-disabled')}, t,
  mode => action(async () => {
    state.session = await request(`/api/sessions/${state.session.id}`, {method:'PATCH', body:{search_mode:mode}});
  }));
document.addEventListener('task-running-changed',event=>{
  state.taskRunning=event.detail.running;setBusy(state.busy);
  $('#send').classList.toggle('is-stop',!!state.taskRunning);
  $('#send').setAttribute('aria-label',t(state.taskRunning?'task.stop':'send'));
  $('#send').dataset.i18nAria=state.taskRunning?'task.stop':'send';
});
document.addEventListener('task-settled',()=>{if(!state.busy&&state.session)action(()=>loadSession(state.session.id));});
document.addEventListener('task-recover',event=>action(async()=>{
 const number=event.detail.turn_number||state.session.turns.length+1;
 for(const article of document.querySelectorAll('#messages>.turn'))if(Number(article.dataset.number)>=number)article.remove();
 const target=state.session.turns[number-1],documents=new Map((state.session.documents||[]).map(item=>[item.id,item]));
 const pending=createPending(event.detail.question,number,{preview:state.meta.backend==='local-preview',attachments:(target?.document_ids||[]).map(id=>documents.get(id)).filter(Boolean)});
 try{await controlledStream(state.session.id,event.detail,pending.event,'recover');await pending.finish();}
 catch(error){pending.cancel();throw error;}
 finally{await loadSession(state.session.id);$('#status').textContent='';delete $('#status').dataset.i18n;}
}));
initSkillLibrary({select:selectSkill, refresh:async()=>{
  state.skills=(await request('/api/skills')).skills;
  if(state.session)await loadSession(state.session.id);
}, busy:()=>state.busy, current:()=>state.session?.skill_mode==='manual'?state.session.skill_id:null});
$('#model-choice').addEventListener('change', () => {
  const model = $('#model-choice').value;
  updateBackendLabel();
  action(async () => {
    try {
      state.session = await request(`/api/sessions/${state.session.id}`, {method:'PATCH',body:{model}});
      await refreshList();
    } catch (error) {
      $('#model-choice').value = resolveModelId(state.session?.options.model, [...$('#model-choice').options].map(item=>item.value));
      $('#model-choice').dispatchEvent(new Event('model-sync'));
      updateBackendLabel();
      throw error;
    }
  });
});
$('#choose-import').addEventListener('click', () => $('#import-file').click());
$('#choose-document').addEventListener('click', () => { closeTools(); $('#document-file').click(); });
$('#clear-skill').addEventListener('click', () => selectSkill('auto'));
$('#session-search').addEventListener('input', listSessions);
$('#new-chat').addEventListener('click', () => action(async () => {
  if (state.session && !state.session.turns.length && !state.session.document_ids.length && !state.session.pending_document_ids?.length && !state.session.skill_id && state.session.skill_mode !== 'manual') return;
  await createSession();
}));
$('#import-file').addEventListener('change', event => action(async () => {
  const file = event.target.files[0];
  if (!file) return;
  setFileName('#import-file-name', file.name);
  try {
    if (file.size > 32 * 1024 * 1024) throw new ApiError('requestTooLarge');
    let bundle;
    try { bundle = JSON.parse(await file.text()); }
    catch (_) { throw new ApiError('invalidJSON'); }
    const imported = await request('/api/sessions/import', {method: 'POST', body: bundle});
    $('#session-search').value = '';
    await useSession(imported);
    $('#question').value = '';
    $('#question').style.height = 'auto';
    $('#settings-close').click();
    if ($('#app').classList.contains('sidebar-collapsed')) $('#sidebar-show').click();
    $('#sessions .session-item.active')?.scrollIntoView({block: 'nearest'});
  } catch (error) {
    $('#settings-close').click();
    throw error;
  } finally {
    event.target.value = '';
    setFileName('#import-file-name');
  }
}));
const uploadNotice=document.createElement('div');uploadNotice.className='upload-notice';uploadNotice.hidden=true;uploadNotice.setAttribute('role','status');$('.composer-wrap').prepend(uploadNotice);
let failedUploads=[];
function uploadFiles(files){return action(async()=>{
  if(!files.length)return;
  uploadNotice.hidden=false;failedUploads=[];
  for(let index=0;index<files.length;index++){
    const file=files[index];uploadNotice.textContent=t('uploadProgress',{number:index+1,total:files.length,name:file.name});
    try{
      if(file.size>20*1024*1024)throw new ApiError('invalidDocumentSize');
      await addDocument(file.name,await encodeFile(file));
    }catch(error){
      failedUploads=files.slice(index);uploadNotice.textContent=t('uploadFailed',{name:file.name});
      const retry=document.createElement('button');retry.type='button';retry.textContent=t('task.retry');retry.addEventListener('click',()=>uploadFiles(failedUploads));uploadNotice.append(retry);throw error;
    }
  }
  uploadNotice.hidden=true;$('#question').focus();
});}
$('#document-file').addEventListener('change',event=>{const files=[...event.target.files];event.target.value='';uploadFiles(files);});
$('#question').addEventListener('paste',event=>{
 const images=[...(event.clipboardData?.files||[])].filter(file=>file.type.startsWith('image/'));
 if(!images.length)return;event.preventDefault();
 if(state.busy||state.taskRunning)return;
 uploadFiles(images.map(file=>/\.(png|jpe?g|webp)$/i.test(file.name)?file:new File([file],`image-${Date.now()}.${file.type==='image/jpeg'?'jpg':file.type==='image/webp'?'webp':'png'}`,{type:file.type})));
});
let dragDepth=0;
$('#composer').addEventListener('dragenter',event=>{if(!event.dataTransfer?.types.includes('Files'))return;event.preventDefault();dragDepth++;$('#composer').classList.add('is-dragging');});
$('#composer').addEventListener('dragover',event=>{if(event.dataTransfer?.types.includes('Files'))event.preventDefault();});
$('#composer').addEventListener('dragleave',()=>{if(--dragDepth<=0){dragDepth=0;$('#composer').classList.remove('is-dragging');}});
$('#composer').addEventListener('drop',event=>{event.preventDefault();dragDepth=0;$('#composer').classList.remove('is-dragging');if(!state.busy&&!state.taskRunning)uploadFiles([...event.dataTransfer.files]);});
$('#question').addEventListener('keydown', event => {
  if(state.taskRunning)return;
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
  const enter = getPreferences().sendMode === 'enter';
  if ((enter && !event.ctrlKey && !event.metaKey) || (!enter && (event.ctrlKey || event.metaKey))) {
    event.preventDefault();
    $('#composer').requestSubmit();
  }
});
$('#question').addEventListener('input', () => {
  $('#question').style.height = 'auto';
  $('#question').style.height = `${Math.min($('#question').scrollHeight, 180)}px`;
});
document.querySelectorAll('[data-suggestion]').forEach(button=>button.addEventListener('click',()=>{
  $('#question').value=t(button.dataset.suggestion+'Prompt');
  $('#question').dispatchEvent(new Event('input'));$('#question').focus();
}));
document.addEventListener('regenerate-answer',event=>action(async()=>{
  const last=state.session?.turns.at(-1);if(!last||last.run_id!==event.detail)return;
  const old=document.querySelector(`#turn-${last.number}`);old?.remove();
  const documents=new Map((state.session.documents||[]).map(item=>[item.id,item]));
  const pending=createPending(last.question,last.number,{preview:state.meta.backend==='local-preview',attachments:(last.document_ids||[]).map(id=>documents.get(id)).filter(Boolean)});
  try{await controlledStream(state.session.id,{options:options(),run_id:last.run_id},pending.event,'regenerate');await pending.finish();}
  catch(error){pending.cancel();throw error;}
  finally{await loadSession(state.session.id);$('#status').textContent='';delete $('#status').dataset.i18n;}
}));
document.addEventListener('edit-message',event=>action(async()=>{
  const edit=event.detail,turn=state.session?.turns[edit.turn_number-1];
  if(!turn||turn.question!==edit.original_question||(turn.run_id||'')!==edit.run_id)return;
  for(const article of document.querySelectorAll('#messages>.turn'))if(Number(article.dataset.number)>=edit.turn_number)article.remove();
  const documents=new Map((state.session.documents||[]).map(item=>[item.id,item]));
  const pending=createPending(edit.message,edit.turn_number,{preview:state.meta.backend==='local-preview',attachments:(turn.document_ids||[]).map(id=>documents.get(id)).filter(Boolean)});
  try{await controlledStream(state.session.id,{...edit,options:options()},pending.event,'edit');await pending.finish();}
  catch(error){pending.cancel();throw error;}
  finally{await loadSession(state.session.id);$('#status').textContent='';delete $('#status').dataset.i18n;}
}));
$('#composer').addEventListener('submit', event => {
  event.preventDefault();
  if(state.taskRunning){document.dispatchEvent(new Event('task-stop'));return;}
  action(async () => {
    if (!state.session) return;
    const attached = state.session.pending_documents || [];
    const message = $('#question').value.trim() || (attached.length ? t('fileOnlyMessage') : '');
    if (!message) throw new ApiError('invalidMessage');
    const draft = $('#question').value;
    $('#question').value = '';
    $('#question').style.height = 'auto';
    renderDraftAttachments([], () => {});
    $('#composer-context').hidden = state.session.skill_mode !== 'manual';
    markTranslation($('#status'), 'sending');
    $('#status').textContent = t('sending');
    closeTools();
    const pending = createPending(message, state.session.turns.length + 1,
      {preview: state.meta.backend === 'local-preview', attachments: attached});
    const requestOptions = options();
    const turnIndex = state.session.turns.length;
    let completed = false;
    try {
      await controlledStream(state.session.id, {message, options: requestOptions, document_ids: attached.map(item => item.id)}, pending.event);
      completed = true;
      await pending.finish();
      await loadSession(state.session.id);
    } catch (error) {
      pending.cancel();
      if (!completed) {
        $('#question').value = draft;
        $('#question').style.height = `${Math.min($('#question').scrollHeight, 180)}px`;
      }
      // A browser can miss the final event after the server has saved the turn.
      await loadSession(state.session.id);
      const saved = state.session.turns[turnIndex];
      if (!completed && saved?.question === message &&
          JSON.stringify(saved.document_ids || []) === JSON.stringify(attached.map(item => item.id))) {
        $('#question').value = '';
        $('#question').style.height = 'auto';
      }
      $('#model-choice').value = requestOptions.model;
      $('#model-choice').dispatchEvent(new Event('model-sync'));
      updateBackendLabel();
      throw error;
    } finally { $('#status').textContent = ''; delete $('#status').dataset.i18n; }
  });
});
document.addEventListener('preferences-changed', async () => {
  searchControls.sync(state.session?.options.search_mode || 'auto', state.busy || state.taskRunning);

  listSessions();
  updateBackendLabel();
  updateSkills();
  updateAttachments();
  try { await refreshLocalizedResponses(); }
  catch (error) { showError(error); }
});

await action(async () => {
  state.meta = await request('/api/meta');
  $('#search-config-hint').hidden = !!state.meta.web_search?.configured;
  state.skills = (await request('/api/skills')).skills;

  const selector = $('#model-choice');
  for (const model of state.meta.models || []) {
    const option = document.createElement('option');
    option.value = model.id;
    option.textContent = {'deepseek-flash': 'DeepSeek Flash', 'deepseek-v4-pro': 'DeepSeek Pro'}[model.id] || model.label;
    selector.append(option);
  }
  updateBackendLabel();
  await initAccount();
  const previous = currentUser() ? (new URL(location.href).searchParams.get('session') || storage.get()) : null;
  if (previous) {
    try { await loadSession(previous); return; }
    catch (error) {
      if (error.status !== 404 && error.code !== 'invalidSessionId') throw error;
    }
  }
  await createSession();
});
