import assert from 'node:assert/strict';
import test from 'node:test';
import {readFile} from 'node:fs/promises';
import {createSearchControls} from '../web_agent/web/static/js/search-controls.js';

class Control {
  constructor() {
    this.dataset={};this.attributes={};this.handlers={};this.hidden=false;this.disabled=false;this.checked=false;
    this.classes=new Set();this.classList={toggle:(name,on)=>on?this.classes.add(name):this.classes.delete(name)};
  }
  addEventListener(kind,handler){this.handlers[kind]=handler;}
  setAttribute(key,value){this.attributes[key]=value;}
  focus(){this.focused=true;}
  click(){if(!this.disabled)this.handlers.click?.();}
}

function setup(save = async()=>{}) {
  const nodes=Object.fromEntries(['group','toggle','label','close','disabled'].map(name=>[name,new Control()]));
  const calls=[];let saved='auto',language='en',controls;
  controls=createSearchControls(nodes,key=>language+':'+key,async mode=>{
    calls.push(mode);controls.sync(saved,true);
    try{await save(mode);saved=mode;}finally{controls.sync(saved,false);}
  });
  return {nodes,controls,calls,setLanguage:value=>{language=value;},settle:()=>new Promise(resolve=>setImmediate(resolve))};
}

test('automatic search is an icon-only accessible toggle',()=>{
  const {nodes}=setup();
  assert.equal(nodes.label.hidden,true);assert.equal(nodes.close.hidden,true);
  assert.equal(nodes.toggle.attributes['aria-pressed'],'false');
  assert.equal(nodes.toggle.attributes['aria-label'],'en:search.enableManual');
  assert.equal(nodes.group.classes.has('is-manual'),false);
});

test('click toggles manual chip and returns to automatic without a mode menu',async()=>{
  const {nodes,calls,settle}=setup();nodes.toggle.click();await settle();
  assert.deepEqual(calls,['on']);assert.equal(nodes.label.hidden,false);assert.equal(nodes.close.hidden,false);
  assert.equal(nodes.group.classes.has('is-manual'),true);assert.equal(nodes.toggle.attributes['aria-pressed'],'true');
  nodes.toggle.click();await settle();assert.deepEqual(calls,['on','auto']);assert.equal(nodes.label.hidden,true);
});

test('closing the chip restores automatic mode and keyboard focus',async()=>{
  const {nodes,settle,calls}=setup();nodes.toggle.click();await settle();nodes.close.click();await settle();
  assert.deepEqual(calls,['on','auto']);assert.equal(nodes.close.hidden,true);assert.equal(nodes.toggle.focused,true);
});

test('conversation setting disables search and reenabling returns to automatic',async()=>{
  const {nodes,settle,calls}=setup();nodes.disabled.checked=true;nodes.disabled.handlers.change();await settle();
  assert.equal(nodes.toggle.disabled,true);assert.equal(nodes.disabled.checked,true);assert.equal(nodes.label.hidden,true);
  nodes.toggle.click();assert.deepEqual(calls,['off']);
  nodes.disabled.checked=false;nodes.disabled.handlers.change();await settle();
  assert.deepEqual(calls,['off','auto']);assert.equal(nodes.toggle.disabled,false);assert.equal(nodes.label.hidden,true);
});

test('busy state prevents changing modes during requests and generation',()=>{
  const {nodes,controls,calls}=setup();controls.sync('on',true);
  assert.equal(nodes.toggle.disabled,true);assert.equal(nodes.close.disabled,true);assert.equal(nodes.disabled.disabled,true);
  nodes.toggle.handlers.click();nodes.close.handlers.click();nodes.disabled.handlers.change();assert.deepEqual(calls,[]);
});

test('failed persistence restores saved state instead of leaving an active chip',async()=>{
  const {nodes,settle}=setup(async()=>{throw new Error('network failed');});nodes.toggle.click();await settle();
  assert.equal(nodes.label.hidden,true);assert.equal(nodes.close.hidden,true);
  assert.equal(nodes.toggle.disabled,false);assert.equal(nodes.toggle.attributes['aria-pressed'],'false');
});

test('switching sessions restores manual, disabled and old default states',()=>{
  const {nodes,controls}=setup();controls.sync('on');assert.equal(nodes.label.hidden,false);
  controls.sync('off');assert.equal(nodes.label.hidden,true);assert.equal(nodes.disabled.checked,true);
  controls.sync();assert.equal(nodes.toggle.disabled,false);assert.equal(nodes.disabled.checked,false);
});

test('accessible action labels refresh when UI language changes',()=>{
  const {nodes,controls,setLanguage}=setup();controls.sync('on');setLanguage('zh-TW');controls.sync('on');
  assert.equal(nodes.toggle.title,'zh-TW:search.returnAuto');
  controls.sync('off');assert.equal(nodes.toggle.attributes['aria-label'],'zh-TW:search.disabledHint');
});

test('composer search and sidebar search have distinct DOM IDs',async()=>{
  const html=await readFile(new URL('../web_agent/web/static/index.html',import.meta.url),'utf8');
  const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(match=>match[1]);
  assert.equal(new Set(ids).size,ids.length,'duplicate IDs can bind the wrong search control');
  assert.ok(ids.includes('web-search-toggle'));assert.ok(ids.includes('search-toggle'));
  assert.equal(ids.includes('search-mode'),false);
});
