'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const Motion=require('../../review/live2d/interaction-motion.js');

test('intentional double blink has two short complete closures and an open gap',()=>{
 const spans=[];let start=null;
 for(let ms=0;ms<=1800;ms++){
  const closure=Motion.pose('blink',ms).blink;
  assert.ok(closure>=0&&closure<=1);
  if(closure>.01&&start===null)start=ms;
  if(closure<=.01&&start!==null){spans.push([start,ms]);start=null;}
 }
 assert.equal(spans.length,2);
 for(const [start,end] of spans){
  assert.ok(end-start<285,'action blink should not be slower than accepted idle blink');
  assert.ok(Array.from({length:end-start},(_,i)=>Motion.pose('blink',start+i).blink).includes(1));
 }
 assert.ok(spans[1][0]-spans[0][1]>=150,'eyes reopen before the second blink');
});

test('expressive eye holds retain their duration but close promptly',()=>{
 for(const [action,start,closed,holdEnd,peak] of [
  ['rubEye',250,340,2060,.94],['stretch',500,590,1550,.75],['happy',250,320,570,1]
 ]){
  assert.equal(Motion.pose(action,start).blink,0);
  assert.ok(Math.abs(Motion.pose(action,closed).blink-peak)<1e-10);
  assert.ok(Math.abs(Motion.pose(action,holdEnd).blink-peak)<1e-10);
  assert.ok(closed-start<=100);
 }
});
