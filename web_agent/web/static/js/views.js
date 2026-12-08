import {request} from './api.js';
import {applyPreferences, getPreferences, t} from './preferences.js';
import {typeset, createLiveRenderer} from './markdown.js';
import {markTranslation, sessionTitleKey, stepKey} from './i18n.js';
import {attachmentCard} from './attachments.js';
import {skillTitle} from './skills.js';
import {scrollFollower} from './scroll.js';
import {resolveModelId} from './model-selection.js';
import {createSearchHistory} from './search-ui.js';
const chatScroll = () => scrollFollower(document.querySelector('#chat-content'), () => getPreferences().autoScroll);

const node = (tag, className, text) => {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
};

const localizedNode = (tag, className, key, params = {}) => markTranslation(node(tag, className, t(key, params)), key, params);

export function showError(value = null) {
  const error = document.querySelector('#error');
  error.hidden = !value;
  if (value) {
    document.querySelector('.chat')?.classList.remove('is-home');
    const key = `error.${value.code || 'internalError'}`;
    markTranslation(error, t(key) === key ? 'error.internalError' : key, value.params || {});
    applyPreferences(error);
  } else { error.textContent = ''; delete error.dataset.i18n; }
}

export function renderSessionList(sessions, selected, {select, rename, remove}, filter = '') {
  document.dispatchEvent(new Event('session-list-rendering'));
  const list = document.querySelector('#sessions');
  list.replaceChildren();
  sessions.filter(item => (sessionTitleKey(item) ? t(sessionTitleKey(item)) : item.title)
    .toLocaleLowerCase().includes(filter.toLocaleLowerCase())).forEach(item => {
    const row = node('div', `session-item${item.id === selected ? ' active' : ''}`);
    const titleKey = sessionTitleKey(item);
    const title = titleKey ? t(titleKey) : item.title;
    const link = node('a', 'session-link', title);
    link.href = `/?session=${item.id}`;
    link.title = title;
    link.addEventListener('click', event => { event.preventDefault(); select(item.id); });
    const menu = node('details', 'session-menu');
    const summary = node('summary', '', '⋯');
    summary.setAttribute('aria-label', t('chatActions'));
    const actions = node('div', 'menu-panel');
    for (const [key, action] of [['rename', rename], ['delete', remove]]) {
      const button = node('button', `menu-action${key === 'delete' ? ' danger' : ''}`, t(key));
      button.type = 'button';
      button.addEventListener('click', () => {
        if (key === 'rename') { renameForm.hidden = false; titleInput.focus(); }
        else action(item);
      });
      actions.append(button);
    }
    const renameForm = node('form', 'rename-form');
    renameForm.hidden = true;
    const titleInput = node('input');
    titleInput.value = title; titleInput.maxLength = 80;
    titleInput.setAttribute('aria-label', t('title'));
    const saveButton = node('button', '', t('save'));
    saveButton.type = 'submit';
    renameForm.append(titleInput, saveButton);
    renameForm.addEventListener('submit', event => { event.preventDefault(); rename(item, titleInput.value); });
    actions.append(renameForm);
    menu.append(summary, actions);
    row.append(link, menu);
    list.append(row);
  });
}

function memoryNotice() {
  const button = localizedNode('button', 'memory-updated', 'memoryUpdated');
  button.type = 'button';
  button.addEventListener('click', () => document.dispatchEvent(new Event('open-memory')));
  return button;
}

const actionIcons = {
  copy:'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
  editMessage:'<path d="m15 5 4 4M4 20l4.5-1 12-12a2.8 2.8 0 0 0-4-4l-12 12L4 20Z"/>',
  regenerate:'<path d="M20 7v5h-5M4 17v-5h5M6.1 7a7 7 0 0 1 11.5-2L20 8M4 16l2.4 3A7 7 0 0 0 18 17"/>',
  more:'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
};
function actionIcon(key){const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');svg.innerHTML=actionIcons[key];return svg;}
function iconButton(key){const button=node('button','icon-button');button.type='button';button.title=t(key);button.setAttribute('aria-label',t(key));button.dataset.i18nTitle=key;button.dataset.i18nAria=key;button.append(actionIcon(key));return button;}
function copyAction(button,text,key='copy'){
  button.addEventListener('click',async()=>{
    try{await navigator.clipboard.writeText(text);button.title=t('copied');button.setAttribute('aria-label',t('copied'));setTimeout(()=>{button.title=t(key);button.setAttribute('aria-label',t(key));},1800);}
    catch(_){showError({code:'copyFailed'});}
  });
}
let closeMessageEditor=null;
function userActions(turn,question,{editable=false,hasFollowing=false}={}){
  const bar=node('div','user-actions');
  const copy=iconButton('copy');copy.dataset.i18nTitle='copyMessage';copy.dataset.i18nAria='copyMessage';copyAction(copy,turn.question,'copyMessage');bar.append(copy);
  if(editable){
    const edit=iconButton('editMessage');edit.dataset.editMessage='';bar.append(edit);
    edit.addEventListener('click',()=>{
      closeMessageEditor?.();
      const form=node('form','message-editor');
      const input=node('textarea','message-edit-input');input.value=turn.question;input.maxLength=12000;input.required=true;
      input.setAttribute('aria-label',t('editMessage'));input.dataset.i18nAria='editMessage';
      const controls=node('div','message-edit-actions');
      const cancel=localizedNode('button','message-edit-cancel','cancel');cancel.type='button';
      const save=localizedNode('button','message-edit-save','saveAndSend');save.type='submit';save.dataset.messageSave='';
      controls.append(cancel,save);form.append(input);
      if(hasFollowing)form.append(localizedNode('p','message-edit-hint','editMessageHint'));
      form.append(controls);question.hidden=true;bar.hidden=true;question.after(form);
      const close=()=>{form.remove();question.hidden=false;bar.hidden=false;if(closeMessageEditor===close)closeMessageEditor=null;};
      closeMessageEditor=close;
      cancel.addEventListener('click',()=>{close();edit.focus();});
      input.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();close();edit.focus();}});
      form.addEventListener('submit',event=>{
        event.preventDefault();const message=input.value.trim();if(!message||save.disabled)return;
        if(message===turn.question){close();return;}
        document.dispatchEvent(new CustomEvent('edit-message',{detail:{turn_number:turn.number,run_id:turn.run_id||'',original_question:turn.question,message}}));
      });
      input.style.height='auto';input.style.height=`${Math.min(360,Math.max(110,input.scrollHeight))}px`;
      input.addEventListener('input',()=>{input.style.height='auto';input.style.height=`${Math.min(360,Math.max(110,input.scrollHeight))}px`;save.disabled=!input.value.trim();});
      applyPreferences(form);input.focus();input.setSelectionRange(input.value.length,input.value.length);
    });
  }
  return bar;
}
function answerActions(turn, session) {
  const bar = node('div','answer-actions');
  const copy=iconButton('copy');
  copyAction(copy,turn.answer);
  bar.append(copy);
  if(turn===session.turns.at(-1)){
    const retry=iconButton('regenerate');retry.dataset.regenerate=turn.run_id||'';
    retry.addEventListener('click',()=>document.dispatchEvent(new CustomEvent('regenerate-answer',{detail:turn.run_id})));
    if(turn.run_id)bar.append(retry);
  }
  const more=node('details','answer-more');const toggle=node('summary','icon-button');toggle.setAttribute('aria-label',t('moreActions'));toggle.dataset.i18nAria='moreActions';toggle.append(actionIcon('more'));
  const panel=node('div','answer-more-panel');
  panel.append(node('p','answer-model',turn.model||''));
  if(turn.skill?.id)panel.append(node('p','answer-model',turn.skill.title || skillTitle(turn.skill.id)));
  if (/^[0-9a-f]{32}$/.test(turn.run_id||'')){
    const link=localizedNode('a','menu-action','runDetails');link.href=`/diagnostics?run=${turn.run_id}&session=${session.id}`;link.target='_blank';link.rel='noopener';link.dataset.accountOnly='true';panel.append(link);
  }
  const time=node('p','answer-time');time.dataset.timestamp=turn.created_at;time.dataset.turn=turn.number;panel.append(time);
  more.append(toggle,panel);bar.append(more);return bar;
}

function createTurn(turn, userOptions) {
  const article = node('article', 'turn');
  article.dataset.number = turn.number;
  const label = node('p', 'turn-title');
  label.dataset.timestamp = turn.created_at;
  label.dataset.turn = turn.number;
  const question = node('div', 'bubble user-bubble', turn.question);
  question.classList.add('plain-text');
  const answer = node('div', 'bubble assistant-bubble', turn.answer);
  article.id = `turn-${turn.number}`;
  const steps = node('details', 'reasoning-process execution-process');
  steps.append(localizedNode('summary', '', 'steps'));
  const items = node('ol');
  for (const step of turn.steps || []) items.append(localizedNode('li', '', stepKey(step), step?.params || {}));
  steps.append(items);
  steps.hidden = !items.children.length;
  for (const source of turn.materials?.documents || []) {
    const info = localizedNode('p', 'material-coverage', source.cached ? 'materialCached' : 'materialCoverage',
      {name: source.name, read: source.processed, total: source.segments});
    steps.append(info);
  }
  const reasoning = node('details', 'reasoning-process model-reasoning');
  reasoning.hidden = !turn.reasoning;
  reasoning.append(localizedNode('summary', '', 'modelReasoning'));
  const thought = node('div', 'bubble reasoning-body');
  reasoning.append(thought);
  const attachments = node('div', 'message-attachments');
  attachments.append(...(turn.attachments || []).map(item => attachmentCard(item)));
  const memory = node('div', 'memory-notice');
  memory.setAttribute('role', 'status');
  if (turn.memory_updated) memory.append(memoryNotice());
  article.append(label, attachments, question, userActions(turn,question,userOptions), steps, reasoning, memory, answer);
  const search = createSearchHistory(article, t, article.id);
  article.insertBefore(search.element, answer);
  search.restore(turn.tool_events);
  if(turn.evidence)search.event({type:'evidence',evidence:turn.evidence});
  article.addEventListener('click',event=>{
    const link=event.target.closest('a');
    if(!link?.getAttribute('href')?.startsWith('#'+article.id+'-source-'))return;
    const target=article.querySelector(link.getAttribute('href'));
    if(target){event.preventDefault();target.closest('details').open=true;target.scrollIntoView({block:'center'});target.focus({preventScroll:true});}
  });
  return {article, answer, thought, reasoning, memory, search, steps: items};
}

const renderVersions = new WeakMap();
async function renderAnswer(element, source, sources) {
  const version = (renderVersions.get(element) || 0) + 1;
  renderVersions.set(element, version);
  const value = await request('/api/render-markdown', {method: 'POST', body: {text: source, ...(sources === undefined ? {} : {sources})}});
  if (renderVersions.get(element) !== version) return;
  element.innerHTML = value.html;
  typeset(element);
}

function evidencePanel(evidence, prefix) {
  const sources = node('details', 'reasoning-process');
  sources.append(localizedNode('summary', '', 'sources'));
  for (const item of evidence) {
    if (!item || typeof item !== 'object') continue;
    const block = node('blockquote');
    block.id=prefix+'-source-'+item.label;block.tabIndex=-1;
    block.append(localizedNode('strong', '', 'sourceLocation', {label: item.label, name: item.name, start: item.line_start, end: item.line_end}),
      node('p', 'plain-text', item.text));
    if (item.kind === 'summary') block.prepend(localizedNode('span', 'tag', 'summarySource'));
    sources.append(block);
  }
  return sources;
}

export async function renderSession(session, {preserveScroll = false} = {}) {
  closeMessageEditor?.();
  const follower = chatScroll();
  const viewport = follower.capture();
  try {
  const title = document.querySelector('#chat-title');
  const titleKey = sessionTitleKey(session);
  if (titleKey) markTranslation(title, titleKey);
  else delete title.dataset.i18n;
  title.textContent = titleKey ? t(titleKey) : session.title;
  document.querySelector('#export').href = `/api/sessions/${session.id}/export`;
  document.querySelector('#diagnostics-link').href = `/diagnostics?session=${session.id}`;
  const optionIds = {temperature: '#temperature', top_p: '#top-p', max_tokens: '#max-tokens', evidence_limit: '#evidence-limit'};
  for (const [key, selector] of Object.entries(optionIds)) document.querySelector(selector).value = session.options[key];
  const modelChoice = document.querySelector('#model-choice');
  modelChoice.value = resolveModelId(session.options.model, [...modelChoice.options].map(item => item.value));
  modelChoice.dispatchEvent(new Event('model-sync'));
  document.querySelector('.chat').classList.toggle('is-home', !session.turns.length);
  document.querySelector('.chat-actions').hidden = false;
  document.querySelectorAll('.chat-actions-panel .export-link').forEach(link => { link.hidden = !session.turns.length; });
  const messages = document.querySelector('#messages');
  messages.replaceChildren();
  await Promise.all(session.turns.map(async turn => {
    const byId = new Map((session.documents || []).map(item => [item.id, item]));
    const attachments = (turn.document_ids || []).map(id => byId.get(id)).filter(Boolean);
    const {article, answer, thought, search} = createTurn({...turn, attachments},{editable:true,hasFollowing:turn!==session.turns.at(-1)});
    article.append(answerActions(turn, session));
    for (const warning of turn.warnings || []) article.append(localizedNode('p', 'turn-warning', warning));
    if (turn.finish_reason === 'length') article.append(localizedNode('span', 'tag alert', 'truncated'));
    if (turn.evidence?.length) article.append(evidencePanel(turn.evidence,article.id));
    messages.append(article);
    if (turn.model === 'local-preview') {
      answer.dataset.previewQuestion = turn.question;
      await renderAnswer(answer, t('previewResponse', {message: turn.question}));
    } else await renderAnswer(answer, turn.answer, search.sources());
    if (turn.reasoning) await renderAnswer(thought, turn.reasoning);
  }));
  applyPreferences(messages);
  } finally { follower.restore(viewport, !preserveScroll); }
  if (!preserveScroll && /^#turn-\d+$/.test(location.hash)) document.querySelector(location.hash)?.scrollIntoView();
}

export function scrollToEnd() {
  chatScroll().start();
}

export function createPending(question, number, {preview = false, attachments = []} = {}) {
  document.querySelector('.chat').classList.remove('is-home');
  const messages = document.querySelector('#messages');
  messages.querySelector('.empty')?.remove();
  const {article, answer, thought, reasoning, memory, search, steps} = createTurn({number, question, attachments, answer: '', created_at: new Date().toISOString()});
  article.classList.add('pending');
  messages.append(article);
  chatScroll().start();
  applyPreferences(article);
  const renderer = createLiveRenderer(answer, document.querySelector('#chat-content'), () => chatScroll().follow(), () => search.sources());
  const thoughtRenderer = createLiveRenderer(thought, document.querySelector('#chat-content'), () => chatScroll().follow());
  let queue = '', timer = null;
  const fileEvidence=new Map();let fileSources=null;
  function flush() {
    const prefs = getPreferences();
    const size = prefs.streamSpeed === 'slow' ? 12 : 48;
    const delta = prefs.reduceMotion || prefs.streamSpeed === 'instant' ? queue : queue.slice(0, size);
    queue = queue.slice(delta.length);
    if (delta) renderer.push(delta);
    if (!queue) { clearInterval(timer); timer = null; }
  }
  return {
    event(event) {
      if (event.type==='evidence' || event.type.startsWith('tool_')) search.event(event);
      if(event.type==='evidence' || event.type==='tool_complete' && event.name==='file_search'){
        for(const item of (event.type==='evidence'?event.evidence:event.value?.results)||[])fileEvidence.set(item.label,item);
        const open=fileSources?.open||false;fileSources?.remove();
        fileSources=evidencePanel([...fileEvidence.values()],article.id);fileSources.open=open;
        if(fileEvidence.size)article.append(fileSources);
      }
      if (event.type === 'memory_updated') memory.replaceChildren(memoryNotice());
      if (event.type === 'reset') {
        clearInterval(timer); timer = null; queue = '';
        renderer.reset(); thoughtRenderer.reset(); reasoning.hidden = true;
      }
      if (event.type === 'reasoning') {
        reasoning.hidden = false;
        thoughtRenderer.push(event.text);
      }
      if (event.type === 'delta') {
        if (preview) return;
        queue += event.text;
        if (!timer) { timer = setInterval(flush, 24); flush(); }
      }
      if (event.type === 'status') {
        markTranslation(document.querySelector('#status'), stepKey(event.code), event.params || {});
        steps.closest('details').hidden = false;
        steps.append(localizedNode('li', '', stepKey(event.code), event.params || {}));
        applyPreferences(document.querySelector('#status'));
      }
    },
    async finish() {
      while (queue) await new Promise(resolve => setTimeout(resolve, 24));
      renderer.dispose();
      thoughtRenderer.dispose();
    },
    cancel() {
      clearInterval(timer);
      queue = '';
      renderer.dispose();
      thoughtRenderer.dispose();
      article.remove();
    },
  };
}

export async function refreshLocalizedResponses() {
  await Promise.all([...document.querySelectorAll('[data-preview-question]')].map(element =>
    renderAnswer(element, t('previewResponse', {message: element.dataset.previewQuestion}))));
}
