'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const Controller=require('../../review/live2d/behavior-controller.js');
const advance=(c,ms)=>{for(let t=0;t<ms;t+=10)c.update(Math.min(10,ms-t));};
const actions=['welcomeBack','curious','drowsy'];

test('new manual actions finish, queue, and release on stop',()=>{
 for(const action of actions){
  const c=new Controller({random:()=>0});c.setContext({preferences:{actions:false}});
  assert.equal(c.request(action),true);
  advance(c,300);assert.equal(c.current.action,action);
  c.request('greeting');assert.equal(c.pending,'greeting');
  advance(c,Controller.DURATIONS[action]-300);
  assert.equal(c.current.action,'greeting');
  c.request('idle');advance(c,320);
  assert.equal(c.current,null);assert.equal(c.outgoing,null);assert.equal(c.pending,null);
 }
});

test('new actions do not change the automatic action selection policy',()=>{
 const started=[],c=new Controller({random:()=>.5,onStart:(a,s)=>{if(s==='auto')started.push(a);}});
 advance(c,600000);
 assert.ok(started.length>0);
 assert.ok(started.every(a=>['look','relax','blink','stretch'].includes(a)));
});
