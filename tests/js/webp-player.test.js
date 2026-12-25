const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.resolve(__dirname,'../../assets/character');
const script=fs.readFileSync(path.join(root,'idle.html'),'utf8').match(/<script>([\s\S]*?)<\/script>/)[1];

function page(failure,clock){
  const drags=[];
  const pet={style:{},setPointerCapture(id){this.id=id},hasPointerCapture(id){return this.id===id},releasePointerCapture(){this.id=null}}, layers=new Set(), timers=new Map(), starts=[], events=[];
  let send, counter=0;
  const errors=[];
  const bridge={beginDrag:()=>drags.push('begin'),drag:(x,y)=>drags.push([x,y]),endDrag:()=>drags.push('end'),error:e=>errors.push(e),stateChanged:{connect(fn){send=fn}},actionStarted:a=>starts.push(a),event:e=>events.push(e)};
  vm.runInNewContext(script,{
    QWebChannel:function(_,fn){fn({objects:{pet:bridge}})},qt:{},
    ...(clock && {
      performance:clock, requestAnimationFrame:fn=>clock.frame=fn,
      ImageDecoder:class {
        tracks={ready:Promise.resolve(),selectedTrack:{frameCount:213}};
        async decode({frameIndex}){return {image:{frameIndex,close(){}}}}
        close(){clock.closed++}
      }
    }),
    document:{createElement:()=>({style:{},remove(){layers.delete(this)},
      getContext:()=>({clearRect(){},drawImage(img){clock.drawn.push(img.frameIndex)}})}),
      getElementById:()=>pet,body:{appendChild:i=>layers.add(i)}},
    Image:class {style={};remove(){layers.delete(this)} set src(v){queueMicrotask(()=>failure==='decode'?this.onerror():this.onload())}},
    URL:{createObjectURL:()=>String(++counter),revokeObjectURL(){}},
    fetch:async file=>({ok:failure!=='fetch' && (file==='library/custom_'+'a'.repeat(32) || fs.existsSync(path.join(root,file))),blob:async()=>({arrayBuffer:async()=>file})}),
    setTimeout:(fn,ms)=>{timers.set(fn,ms);return fn},clearTimeout:id=>timers.delete(id)
  });
  pet.onload();
  return {drags,errors,pet,layers,timers,starts,events,send:state=>send(JSON.stringify(state))};
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
test('interrupt plays return frames once, latest wins and hiding cancels the queue',async()=>{
  let now=0;
  const clock={now:()=>now,closed:0,drawn:[]};
  const step=async ms=>{now+=ms;clock.frame(now);await flush()};
  const p=page(null,clock);
  p.send({clip:'think'});await flush();await step(1450);
  p.send({clip:'nod'});await step(100);
  p.send({clip:'wave'});await step(230);
  assert.deepEqual(p.starts,['think']);
  assert.ok(clock.drawn.at(-1)>clock.drawn[1]);
  await step(400);
  assert.deepEqual(p.starts,['think','wave']);
  assert.equal(clock.closed,1);
  assert.equal(p.layers.size,1);
  p.send({clip:'nod'});p.send({visible:false});await step(850);
  assert.equal(p.layers.size,0);
  assert.equal(clock.closed,2);
  assert.deepEqual(p.errors,[]);
  assert.deepEqual(p.starts,['think','wave']);
});
test('idle loads once and each real clip finishes back on idle',async()=>{
  const p=page();
  assert.equal(p.pet.src,'idle-clean.webp');
  for(const clip of ['wave','nod','think']){
    p.send({clip});await flush();
    assert.equal(p.layers.size,1);
    assert.equal(p.pet.style.opacity,'0');
    assert.equal(p.starts.at(-1),clip);
    const [finish,ms]=[...p.timers][0];
    const data=fs.readFileSync(path.join(root,'actions',clip+'.webp'));
    let total=0;
    for(let i=12;i+8<=data.length;){
      const n=data.readUInt32LE(i+4);
      if(data.toString('ascii',i,i+4)==='ANMF') total+=data.readUIntLE(i+20,3);
      i+=8+n+(n&1);
    }
    assert.equal(ms,total);
    finish();
    assert.equal(p.layers.size,0);assert.equal(p.pet.style.opacity,'1');
  }
  assert.deepEqual(p.events,['ready']);
});
test('switch without flashing idle, including when the previous clip ends while loading',async()=>{
  const p=page();
  p.send({clip:'think'});await flush();
  const [old]=p.layers;
  p.send({clip:'nod'});
  assert.ok(p.layers.has(old));
  assert.equal(p.pet.style.opacity,'0');
  await flush();
  assert.equal(p.layers.size,1);
  assert.ok(!p.layers.has(old));
  const [finish]=p.timers.keys();
  p.send({clip:'wave'});finish();await flush();
  assert.deepEqual(p.starts,['think','nod','wave']);
  assert.equal(p.layers.size,1);
});
test('only newest request plays, context updates do not restart, hide cancels',async()=>{
  const p=page();
  p.send({clip:'nod'});p.send({clip:'think'});await flush();
  p.send({visible:true});p.send({clip:'unknown'});await flush();
  assert.deepEqual(p.starts,['think']);
  assert.equal(p.layers.size,0);
  p.send({clip:'wave'});await flush();p.send({visible:false});
  assert.equal(p.layers.size,0);assert.equal(p.timers.size,0);
  p.send({clip:'wave'});p.send({clip:'idle'});await flush();
  assert.deepEqual(p.starts,['think','wave']);
});
test('loading and decoding errors reach the host without starting a broken clip',async()=>{
  for(const mode of ['fetch','decode']){
    const p=page(mode);
    p.send({clip:'wave'});
    await flush();
    assert.equal(p.errors.length,1);
    assert.match(p.errors[0],/wave/);
    assert.equal(p.layers.size,0);
    assert.deepEqual(p.starts,[]);
  }
  const p=page();
  p.pet.onerror();
  assert.deepEqual(p.errors,['待机动画加载失败']);
});

function pointer(x,shiftKey=false,id=1){
  return {button:0,screenX:x,screenY:30,pointerId:id,shiftKey};
}
test('small movements click, locked gestures do not drag or click',()=>{
  const p=page();
  p.send({dragMode:'locked'});
  p.pet.onpointerdown(pointer(20));p.pet.onpointerup(pointer(23));
  p.pet.onpointerdown(pointer(20));p.pet.onpointerup(pointer(50));
  assert.equal(p.events.filter(e=>e==='click').length,1);
  assert.deepEqual(p.drags,[]);
});
test('shift drag and cancellation stop exactly once; other pointers ignored',()=>{
  const p=page();
  p.send({dragMode:'shift'});
  p.pet.onpointerdown(pointer(10));p.pet.onpointerup(pointer(40));
  p.pet.onpointerdown(pointer(10,true));p.pet.onpointermove(pointer(45));
  p.pet.onpointerup(pointer(55,false,2));
  p.pet.onpointercancel(pointer(45));
  p.pet.onlostpointercapture(pointer(45));
  assert.deepEqual(p.drags,['begin',[35,0],'end']);
  assert.ok(!p.events.includes('click'));
});
test('context menu and hide cancel unfinished clicks',()=>{
  const p=page();
  p.pet.onpointerdown(pointer(10));
  p.pet.oncontextmenu({preventDefault(){}});
  p.pet.onpointerup(pointer(10));
  p.pet.onpointerdown(pointer(10));
  p.send({visible:false});p.pet.onpointerup(pointer(10));
  assert.deepEqual(p.events,['ready','press','leave','menu','press','leave']);
});

test('modifiers and menu dismissal never leak a normal click',()=>{
  const p=page();
  function tap(button,ctrlKey=false){
    const e={...pointer(10),button,ctrlKey};
    p.pet.onpointerdown(e);p.pet.onpointerup(e);
  }
  tap(0,true);tap(1);
  p.send({menuOpen:true});
  p.pet.onpointerdown(pointer(10));
  p.send({menuOpen:false});
  p.pet.onpointerup(pointer(10));
  p.send({menuOpen:true});
  p.pet.onpointerdown({...pointer(10),button:2});
  p.send({menuOpen:false});
  p.pet.oncontextmenu({preventDefault(){}});
  assert.deepEqual(p.events.filter(k=>!['ready','leave','press'].includes(k)),
                   ['workbench','nod','dismiss','dismiss']);
});
test('ctrl wheel accumulates trackpad movement and respects drag',()=>{
  const p=page();
  const scroll=wheel=>p.send({wheel,at:100});
  p.send({menuOpen:true});scroll(120);p.send({menuOpen:false});
  scroll(-30);scroll(-50);scroll(120);
  p.pet.onpointerdown(pointer(1));scroll(120);
  assert.deepEqual(p.events.filter(k=>['grow','shrink'].includes(k)),['shrink','grow']);
});

test('hidden idle is off the render tree and returns without reloading',async()=>{
  const p=page();
  p.send({clip:'think'});await flush();
  p.send({visible:false});
  assert.equal(p.pet.style.display,'none');
  assert.equal(p.timers.size,0);
  assert.equal(p.layers.size,0);
  p.send({visible:true});
  assert.equal(p.pet.style.display,'block');
  assert.equal(p.pet.src,'idle-clean.webp');
  assert.deepEqual(p.events,['ready']);
});

test('registered custom playback, removal, and invalid identifiers',async()=>{
  const p=page(), id='custom_'+'a'.repeat(32);
  p.send({library:{[id]:1200,'../bad':200},clip:id});await flush();
  assert.equal(p.starts.at(-1),id);
  assert.equal([...p.timers.values()][0],1200);
  p.send({library:{}});
  assert.equal(p.layers.size,0);assert.equal(p.timers.size,0);
  assert.equal(p.pet.style.opacity,'1');
  p.send({clip:id});p.send({clip:'../bad'});await flush();
  assert.equal(p.starts.length,1);assert.deepEqual(p.errors,[]);
});
