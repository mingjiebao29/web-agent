import assert from 'node:assert/strict';
import test from 'node:test';
import {safeSource, searchState, createSearchHistory} from '../web_agent/web/static/js/search-ui.js';

const source={id:'W1',title:'Actual source',url:'https://example.org/facts',snippet:'External snippet'};
const start={type:'tool_start',id:'a',name:'web_search',arguments:{query:'current facts'}};
const complete={type:'tool_complete',id:'a',name:'web_search',value:{query:'current facts',results:[source]}};

class Element {
  constructor(tag){this.tagName=tag;this.children=[];this.dataset={};this.hidden=false;this.open=false;this._text='';}
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=items;this._text='';}
  set textContent(value){this._text=String(value);this.children=[];}
  get textContent(){return this._text+this.children.map(child=>child.textContent).join('');}
  set innerHTML(value){throw new Error('external HTML must never be inserted');}
  setAttribute(name,value){this[name]=value;}
}
globalThis.document={createElement:tag=>new Element(tag)};
const t=key=>key;

test('tool events show running, completion, query and only returned sources',()=>{
  assert.equal(searchState([start]).records[0].state,'running');
  const state=searchState([start,complete]);
  assert.equal(state.records[0].state,'complete');
  assert.equal(state.records[0].query,'current facts');
  assert.deepEqual(state.sources,[source]);
  assert.equal(searchState([{type:'tool_start',name:'other',id:'b'}]).records.length,0);
});

test('failures, unavailable search, and interrupted reloads are honest',()=>{
  const failed={type:'tool_failed',id:'a',name:'web_search',error:{code:'rate_limit'}};
  assert.equal(searchState([start,failed]).records[0].error,'rate_limit');
  assert.deepEqual(searchState([start,failed]).sources,[]);
  assert.equal(searchState([start],'stopped').records[0].state,'failed');
  const parent=new Element('div'),view=createSearchHistory(parent,t);
  view.restore([{type:'tool_failed',id:'unavailable',name:'web_search',error:{code:'not_configured'}}]);
  assert.ok(view.element.textContent.includes('search.unavailable'));
});

test('unsafe or fabricated source links are never promoted to citations',()=>{
  for(const url of ['javascript:alert(1)','data:text/html,hello','https://u:p@example.org','https://example.org/<x>']){
    assert.equal(safeSource({...source,url}),false);
  }
  assert.equal(safeSource({...source,id:'W0'}),false);
  assert.deepEqual(searchState([start,{...complete,value:{results:[{...source,url:'javascript:x'}]}}]).sources,[]);
  assert.doesNotThrow(()=>searchState([null,{...complete,value:{results:'malformed'}}]));
  assert.deepEqual(searchState({not:'events'}).sources,[]);
});

test('history stays collapsible and reload restores sources without raw JSON',()=>{
  const parent=new Element('div'),view=createSearchHistory(parent,t);
  assert.equal(view.element.hidden,true);view.event(start);
  assert.equal(view.element.hidden,false);view.element.open=true;view.event(complete);
  assert.equal(view.element.open,true);
  assert.ok(view.element.textContent.includes('current facts'));
  assert.ok(view.element.textContent.includes('[W1] Actual source'));
  assert.equal(view.element.textContent.includes('"results"'),false);
  const reloaded=createSearchHistory(new Element('div'),t);
  reloaded.restore(JSON.parse(JSON.stringify([start,complete])));
  assert.deepEqual(reloaded.sources(),[source]);
  assert.equal(reloaded.element.open,false);
});

test('external markup remains plain text and empty results are explicit',()=>{
  const view=createSearchHistory(new Element('div'),t);
  view.event(start);view.event({...complete,value:{query:'q',results:[{...source,title:'<script>alert(1)</script>',snippet:'<img src=x onerror=evil()>'}]}});
  assert.ok(view.element.textContent.includes('<script>'));
  assert.equal(view.element.textContent.includes('<img'),false);
  const empty=createSearchHistory(new Element('div'),t);
  empty.restore([start,{...complete,value:{results:[]}}]);
  assert.ok(empty.element.textContent.includes('search.empty'));
});

test('replayed events keep one record and single-search labels are not duplicated',()=>{
  const view=createSearchHistory(new Element('div'),t);
  view.restore([start,complete,start,complete]);
  assert.equal(searchState([start,complete,start,complete]).records.length,1);
  assert.equal(view.element.textContent.split('search.complete').length-1,1);
  assert.equal(view.element.textContent.split('current facts').length-1,1);
});

 test('calculator events render a compact result and restore without affecting search sources',()=>{
  const parent=new Element('div'), view=createSearchHistory(parent,t);
  const events=[{type:'tool_start',id:'calc1',name:'calculator',arguments:{expression:'sqrt(81)'}},
    {type:'tool_complete',id:'calc1',name:'calculator',value:{expression:'sqrt(81)',result:9}}];
  view.event(events[0]);assert.ok(parent.textContent.includes('calculator.running'));
  view.event(events[1]);assert.ok(parent.textContent.includes('sqrt(81) = 9'));
  assert.equal(view.element.hidden,true);assert.equal(view.sources(),undefined);
  const restoredParent=new Element('div'), restored=createSearchHistory(restoredParent,t);
  restored.restore(events);assert.ok(restoredParent.textContent.includes('sqrt(81) = 9'));
  restored.restore([events[0]],'stopped');assert.ok(restoredParent.textContent.includes('calculator.failed'));
 });

test('file search uses generic events with concise state and reload support',()=>{
  const parent=new Element('div'),view=createSearchHistory(parent,t);
  const start={type:'tool_start',id:'f',name:'file_search',arguments:{query:'launch budget'}};
  const complete={type:'tool_complete',id:'f',name:'file_search',value:{results:[{label:'S2',text:'private snippet'}]}};
  view.event(start);assert.ok(parent.textContent.includes('fileSearch.running'));
  view.event(complete);assert.ok(parent.textContent.includes('fileSearch.complete'));
  assert.ok(parent.textContent.includes('launch budget'));
  assert.equal(parent.textContent.includes('private snippet'),false);
  assert.deepEqual(view.sources(),[{id:'S2',url:'#turn-1-source-S2'}]);
  const reloadedParent=new Element('div'),reloaded=createSearchHistory(reloadedParent,t);
  reloaded.restore([start,complete]);assert.ok(reloadedParent.textContent.includes('fileSearch.complete'));
  reloaded.restore([start],'stopped');assert.ok(reloadedParent.textContent.includes('fileSearch.failed'));
});

test('initial evidence and follow-up share only actual document citation targets',()=>{
 const parent=new Element('div'),view=createSearchHistory(parent,t,'turn-7');
 view.event({type:'evidence',evidence:[{label:'S1',text:'initial'}]});
 view.event({type:'tool_complete',id:'f',name:'file_search',value:{results:[{label:'S2',text:'follow-up'}],existing_labels:['S1']}});
 assert.deepEqual(view.sources(),[{id:'S1',url:'#turn-7-source-S1'},{id:'S2',url:'#turn-7-source-S2'}]);
 assert.equal(view.sources().some(x=>x.id==='S999'),false);
});
