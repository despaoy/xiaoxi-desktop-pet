'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const Motion=require('../../review/live2d/interaction-motion.js');
const Controller=require('../../review/live2d/behavior-controller.js');

test('gesture amplitude does not change grip or occlusion transition timing',()=>{
 for(const action of ['rubEye','happy'])for(let t=0;t<Controller.DURATIONS[action];t+=1000/60){
  const pose=Motion.pose(action,t),normal=Motion.rigPose(pose,1);
  for(const amplitude of [.5,1.5]){
   const scaled=Motion.rigPose(pose,amplitude);
   for(const key of ['handLGrip','handRGrip','armLBehindHead'])
    assert.equal(scaled[key],normal[key],`${action}:${t}:${key}`);
  }
 }
});

test('maximum gesture amplitude never drives arms beyond authored paths',()=>{
 for(const [action,duration] of Object.entries(Controller.DURATIONS))
  for(let t=0;t<duration;t+=1000/60){
   const pose=Motion.pose(action,t);
   for(const amplitude of [0,.5,1,1.5]){
    const scaled=Motion.rigPose(pose,amplitude);
    for(const key of ['shoulderR','elbowR','wristR','shoulderL','elbowL','wristL']){
     assert.ok(Math.abs(scaled[key])<=Math.abs(pose[key])+1e-12);
     assert.ok(Math.abs(scaled[key])<=1);
    }
   }
  }
});
