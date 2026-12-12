'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const Motion=require('../../review/live2d/interaction-motion.js');
test('hand cels remain opaque and do not flicker around a held blend value',()=>{
 let state=0;
 const values=[0,.3,.59,.61,.58,.52,.49,.41,.39,.45,.55,.59,0];
 const result=values.map(v=>state=Motion.handShape(v,state));
 assert.deepEqual(result,[0,0,0,1,1,1,1,1,0,0,0,0,0]);
});
test('interrupted grip returns to the open hand without a translucent frame',()=>{
 for(const peak of [.3,.7,1]){
  let state=0;
  for(const v of [0,peak,peak/2,0]){
   state=Motion.handShape(v,state);assert.ok(state===0||state===1);
  }
  assert.equal(state,0);
 }
});
