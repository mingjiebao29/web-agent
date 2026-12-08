// Compact presentation of generic tool events. External text always uses textContent.
export function safeSource(item) {
  if (!item || !/^W[1-9][0-9]{0,2}$/.test(item.id || '') || typeof item.url !== 'string') return false;
  try {
    const url = new URL(item.url);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password &&
      item.url.length <= 2000 && !/[\s<>\\]/.test(item.url);
  } catch (_) { return false; }
}

export function searchState(events = [], taskState = '') {
  const calls = new Map(), sources = new Map();
  if (!Array.isArray(events)) events = [];
  for (const event of events) {
    if (!event || event.name !== 'web_search') continue;
    const previous = calls.get(event.id) || {id: event.id, query: '', state: 'running'};
    if (event.type === 'tool_start') previous.query = typeof event.arguments?.query === 'string' ? event.arguments.query.slice(0,400) : '';
    if (event.type === 'tool_complete') {
      previous.state = 'complete';
      previous.query = typeof event.value?.query === 'string' ? event.value.query.slice(0,400) : previous.query;
      previous.results = (Array.isArray(event.value?.results) ? event.value.results : []).filter(safeSource).slice(0,5);
      for (const source of previous.results) if (!sources.has(source.id)) sources.set(source.id, source);
    }
    if (event.type === 'tool_failed') { previous.state = 'failed'; previous.error = event.error?.code || 'execution_failed'; }
    calls.set(event.id, previous);
  }
  const records = [...calls.values()].map(call => call.state === 'running' && ['failed', 'stopped'].includes(taskState)
    ? {...call, state: 'failed', error: 'tool_cancelled'} : call);
  return {records, sources: [...sources.values()]};
}

export function createSearchHistory(parent, t, prefix='turn-1') {
  const details = document.createElement('details'); details.className = 'search-history'; details.hidden = true;
  const summary = document.createElement('summary'); summary.setAttribute('role', 'status');
  const list = document.createElement('div'); list.className = 'search-records'; details.append(summary, list); parent.append(details);
  const calculations = document.createElement('details'); calculations.className='search-history calculator-history'; calculations.hidden=true;
  const calculationSummary=document.createElement('summary'), calculationList=document.createElement('div');
  calculationSummary.setAttribute('role','status'); calculations.append(calculationSummary,calculationList); parent.append(calculations);
  const files=document.createElement('details');files.className='search-history file-search-history';files.hidden=true;
  const fileSummary=document.createElement('summary'),fileList=document.createElement('div');
  fileSummary.setAttribute('role','status');files.append(fileSummary,fileList);parent.append(files);
  let events = [], state = searchState();
  let documentSources=[],hasEvidence=false;
  function paintCalculations(taskState) {
    const calls=new Map();
    for(const event of events){
      if(!event || event.name!=='calculator')continue;
      const call=calls.get(event.id)||{expression:'',state:'running'};
      if(event.type==='tool_start')call.expression=typeof event.arguments?.expression==='string'?event.arguments.expression.slice(0,400):'';
      if(event.type==='tool_complete'){call.state='complete';call.result=event.value?.result;}
      if(event.type==='tool_failed')call.state='failed';
      calls.set(event.id,call);
    }
    calculations.hidden=!calls.size; calculationList.replaceChildren();
    for(const call of calls.values()){
      if(call.state==='running' && ['failed','stopped'].includes(taskState))call.state='failed';
      calculationSummary.dataset.i18n='calculator.'+call.state; calculationSummary.textContent=t(calculationSummary.dataset.i18n);
      const line=document.createElement('p');
      line.textContent=call.expression+(call.state==='complete' && typeof call.result==='number'?' = '+String(call.result):'');
      calculationList.append(line);
    }
  }
  function label(element, record) {
    element.replaceChildren();
    const status = document.createElement('span'); status.dataset.i18n='search.'+record.state;
    status.textContent=t(status.dataset.i18n); element.append(status);
    if(record.query){const query=document.createElement('span');query.textContent=' · '+record.query;element.append(query);}
  }
  function paint(taskState = '') {
    const documents=new Map();hasEvidence=false;
    for(const event of events){
      const values=event?.type==='evidence'?event.evidence:
        event?.type==='tool_complete' && event.name==='file_search'?event.value?.results:null;
      if(!Array.isArray(values))continue;
      hasEvidence=true;
      for(const item of values)if(/^S[1-9][0-9]{0,2}$/.test(item?.label||''))
        documents.set(item.label,{id:item.label,url:'#'+prefix+'-source-'+item.label});
    }
    documentSources=[...documents.values()];
    paintCalculations(taskState);
    const fileCalls=new Map();
    for(const event of events){
      if(!event || event.name!=='file_search')continue;
      const call=fileCalls.get(event.id)||{query:'',state:'running'};
      if(event.type==='tool_start')call.query=typeof event.arguments?.query==='string'?event.arguments.query.slice(0,1000):'';
      if(event.type==='tool_complete')call.state='complete';
      if(event.type==='tool_failed')call.state='failed';
      fileCalls.set(event.id,call);
    }
    files.hidden=!fileCalls.size;fileList.replaceChildren();
    for(const call of fileCalls.values()){
      if(call.state==='running' && ['failed','stopped'].includes(taskState))call.state='failed';
      fileSummary.dataset.i18n='fileSearch.'+call.state;fileSummary.textContent=t(fileSummary.dataset.i18n);
      const line=document.createElement('p');line.textContent=call.query;fileList.append(line);
    }
    state = searchState(events, taskState); details.hidden = !state.records.length;
    const last = state.records.at(-1);
    if(last)label(summary,state.records.length===1?last:{...last,query:String(state.records.length)});else summary.textContent='';
    list.replaceChildren();
    for (const record of state.records) {
      const block = document.createElement('section');
      const heading = document.createElement('p'); heading.className = 'search-query';
      if (state.records.length > 1) { heading.textContent=record.query || t('search.'+record.state); block.append(heading); }
      if (record.state === 'failed') {
        const error = document.createElement('p'); error.className = 'search-notice';
        error.dataset.i18n=['not_configured', 'unsupported_model'].includes(record.error) ? 'search.unavailable' : 'search.failure';
        error.textContent = t(error.dataset.i18n); block.append(error);
      } else if (record.state === 'complete' && !record.results?.length) {
        const empty = document.createElement('p'); empty.dataset.i18n='search.empty';empty.textContent = t('search.empty'); block.append(empty);
      }
      for (const source of record.results || []) {
        const link = document.createElement('a'); link.href = source.url; link.target = '_blank'; link.rel = 'noopener noreferrer';
        link.textContent = `[${source.id}] ${typeof source.title==='string'?source.title.slice(0,240):new URL(source.url).hostname}`;
        block.append(link);
      }
      list.append(block);
    }
  }
  return {
    event(event) { if (event.type==='evidence' || ['web_search','calculator','file_search'].includes(event.name)) { events.push(event); paint(); } },
    restore(values, taskState = '') { events = values || []; paint(taskState); },
    sources() { return hasEvidence || state.records.length ? [...state.sources,...documentSources] : undefined; },
    refresh() { paint(); },
    element: details,
  };
}
