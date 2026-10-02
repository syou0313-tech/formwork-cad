// 合成データのみ。すべてのAPIを応答/遮断し、実DBへの書込みを防ぐ。
const puppeteer = require('/home/syou/node_modules/puppeteer');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.BASE_URL || 'http://localhost:3800';
const pid = '00000000-0000-4000-a000-000000009911';
const fid = '00000000-0000-4000-a000-000000009912';
const rectId = '00000000-0000-4000-a000-000000009913';
const polyId = '00000000-0000-4000-a000-000000009914';
const common = {floor_id:fid,type:'WAL',width:2,depth:2,height:3,pos_z:1.5,
  formwork_area:12,formwork_area_sfcgal:12,formwork_type:'NORMAL',location_type:'ABOVE_GROUND'};
const members = [{...common,id:rectId,name:'矩形検証',pos_x:-3,pos_y:0,geometry:null,
  openings:[{width:0.6,height:0.8,offset_x:0,offset_z:0}]},
  {...common,id:polyId,name:'ポリゴン検証',pos_x:3,pos_y:0,
    geometry:'POLYGON((2 -1,4 -1,4 1,2 1,2 -1))',
    openings:[{width:0.6,height:0.6,shape:'circle',diameter:0.6,offset_x:0,offset_z:0}]}];
const project = {id:pid,name:'CAD移行・合成検証',quantity_basis:'design',settings:{},
  floors:[{id:fid,name:'1F',elevation:0,story_height:3.5,members,grids:[]}]};
const near=(actual,expected,tolerance=0.03)=>assert(Math.abs(actual-expected)<tolerance,`${actual} != ${expected}`);
(async()=>{
  const browser=await puppeteer.launch({executablePath:process.env.CHROME_PATH || '/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell',headless:true,args:['--no-sandbox','--disable-setuid-sandbox']});
  const checks=[]; const errors=[]; const writes=[];
  try {
    const page=await browser.newPage();await page.setViewport({width:1440,height:1000});
    await page.setCookie({name:'access_token',value:'synthetic-canvas-fixture',url:base});
    page.on('pageerror',e=>errors.push(e.message));
    await page.setRequestInterception(true);
    page.on('request',async request=>{
      const url=new URL(request.url());
      if(!url.pathname.startsWith('/api/')) return request.continue();
      let data={};const method=request.method();
      if(!['GET','OPTIONS'].includes(method)) {
        const body=JSON.parse(request.postData()||'{}');
        if(method==='PUT' && url.pathname.startsWith('/api/members/')) {
          const m=members.find(m=>url.pathname.endsWith(m.id));
          if(!m){errors.push('Unexpected member update');return request.abort();}
          writes.push({method,path:url.pathname,body});Object.assign(m,body);data=m;
        } else if(method==='POST' && url.pathname===`/api/floors/${fid}/members`) {
          data={...common,...body,id:'00000000-0000-4000-a000-000000009915',geometry:null};
          writes.push({method,path:url.pathname,body});members.push(data);
        } else {errors.push('Blocked mutation '+method+' '+url.pathname);return request.abort();}
      } else if(url.pathname==='/api/auth/me')data={id:'synthetic-user',full_name:'移行検証',email:'synthetic@example.invalid',role:'owner',organization_id:'synthetic-org'};
      else if(url.pathname===`/api/projects/${pid}`)data=project;
      else if(url.pathname.endsWith('/members'))data={members,total:members.length};
      else if(url.pathname.endsWith('/grids'))data={grids:[]};
      else if(url.pathname.endsWith('/readiness'))data={items:[],summary:{errors:0,warnings:0,can_calculate:true},next_action:null};
      else if(url.pathname.endsWith('/tasks/active'))data={tasks:[],total:0};
      else if(url.pathname.endsWith('/drawings'))data={drawings:[],total:0};
      else if(url.pathname.endsWith('/calculation'))data={total_formwork_area:24,total_concrete_volume:1,by_floor:{},by_type:{},details:[]};
      else if(url.pathname.includes('operation-log'))data={logs:[],total:0};
      return request.respond({status:200,contentType:'application/json',body:JSON.stringify(data)});
    });
    await page.goto(`${base}/projects/${pid}`,{waitUntil:'networkidle0',timeout:45000});
    await page.waitForSelector('canvas.upper-canvas');
    // テスト内だけでReactのrefを参照。製品に検証用API/グローバルを追加しない。
    await page.waitForFunction(()=>{
      const el=document.querySelector('canvas.lower-canvas');if(!el)return false;
      let fiber=el[Object.keys(el).find(k=>k.startsWith('__reactFiber$'))];
      for(;fiber;fiber=fiber.return){for(let hook=fiber.memoizedState;hook;hook=hook.next){const c=hook.memoizedState?.current;if(c && typeof c.getObjects==='function' && c.getObjects().some(o=>o.memberId)){Object.defineProperty(window,'__smokeCanvas',{configurable:true,get:()=>hook.memoizedState.current});return true;}}}return false;
    });
    await page.waitForFunction(()=>!Array.from(document.querySelectorAll('div')).some(el=>el.classList.contains('z-[100]') && el.classList.contains('fixed')));
    await page.click('button[aria-label="画面にフィット"]');
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
    const snapshot=()=>page.evaluate(()=>{
      const c=window.__smokeCanvas;const box=c.upperCanvasEl.getBoundingClientRect();
      return {zoom:c.getZoom(),vpt:[...c.viewportTransform],box:{x:box.x,y:box.y,width:box.width,height:box.height},
        active:c.getActiveObjects().map(o=>o.memberId),objects:c.getObjects().filter(o=>!o.isGridLine).map(o=>{
          const p=o.getCenterPoint();const v=c.viewportTransform;const matrix=o.calcTransformMatrix();
          return {id:o.memberId,type:o.type,left:o.left,top:o.top,width:o.width,height:o.height,originX:o.originX,originY:o.originY,
            center:{x:p.x,y:p.y},screen:{x:box.x+p.x*v[0]+v[4],y:box.y+p.y*v[3]+v[5]},stroke:o.stroke,
            vertices:o.points?.map(q=>({x:(q.x-o.pathOffset.x)*matrix[0]+(q.y-o.pathOffset.y)*matrix[2]+matrix[4],y:(q.x-o.pathOffset.x)*matrix[1]+(q.y-o.pathOffset.y)*matrix[3]+matrix[5]}))};
        })};
    });
    let s=await snapshot();const initial=s;
    const r=s.objects.find(o=>o.id===rectId);const p=s.objects.find(o=>o.id===polyId);
    assert(r && p);assert.equal(r.originX,'left');assert.equal(p.originY,'top');
    near(r.left,300,0.001);near(r.top,450,0.001);
    p.vertices.forEach((v,i)=>{const xy=[[2,-1],[4,-1],[4,1],[2,1],[2,-1]][i];near(v.x,xy[0]*50+500,2);near(v.y,-xy[1]*50+500,2);});
    checks.push('rect-polygon-world-coordinates');
    const openings=s.objects.filter(o=>!o.id && o.stroke==='#ef4444');assert.equal(openings.length,2);
    assert(openings.some(o=>o.type==='circle'));assert(openings.some(o=>o.type==='rect'));
    near(openings.find(o=>o.type==='rect').left,335,0.001);near(openings.find(o=>o.type==='circle').left,635,0.001);
    // 実描画に赤い開口画素があることも確認。
    assert(await page.evaluate(()=>{const c=window.__smokeCanvas;const a=c.contextContainer.getImageData(0,0,c.lowerCanvasEl.width,c.lowerCanvasEl.height).data;let count=0;for(let i=0;i<a.length;i+=4)if(a[i]>150 && a[i]>a[i+1]*1.5 && a[i]>a[i+2]*1.5)count++;return count>20;}));
    checks.push('rect-circle-opening-position-and-pixels');
    await page.mouse.click(r.screen.x,r.screen.y);
    await page.waitForSelector('[aria-label="矩形検証 のプロパティ"]');
    checks.push('mouse-selection');
    // ポリゴンを実際にドラッグし、保存する全頂点が同じ距離だけ動くことを確認。
    s=await snapshot();let target=s.objects.find(o=>o.id===polyId);
    await page.mouse.click(target.screen.x,target.screen.y);
    await page.waitForSelector('[aria-label="ポリゴン検証 のプロパティ"]');
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
    s=await snapshot();target=s.objects.find(o=>o.id===polyId);const before=target.vertices;const z=s.zoom;
    await page.mouse.move(target.screen.x,target.screen.y);await page.mouse.down();await page.mouse.move(target.screen.x+50,target.screen.y+30,{steps:8});await page.mouse.up();
    await page.waitForFunction(()=>document.body.textContent.includes('位置を保存しました'));
    const put=writes.find(w=>w.method==='PUT');assert(put);assert(put.body.geometry.startsWith('POLYGON'));
    const moved=put.body.geometry.match(/POLYGON\(\((.*)\)\)/)[1].split(',').map(p=>p.trim().split(' ').map(Number));
    moved.forEach((v,i)=>{near(v[0],(before[i].x-500)/50+50/z/50);near(v[1],-(before[i].y-500)/50-30/z/50);});
    assert.equal(writes.filter(w=>w.method==='PUT').length,1);checks.push('polygon-drag-single-save-and-world-delta');
    s=await snapshot();const cursor={x:s.box.x+s.box.width/2,y:s.box.y+s.box.height/2};
    await page.mouse.move(cursor.x,cursor.y);await page.mouse.wheel({deltaY:-100});
    await page.waitForFunction(old=>window.__smokeCanvas.getZoom()>old,{},s.zoom);
    let zoomed=await snapshot();near(zoomed.zoom,s.zoom*1.1,0.0001);checks.push('wheel-zoom');
    await page.mouse.move(cursor.x,cursor.y);await page.mouse.down({button:'middle'});await page.mouse.move(cursor.x+40,cursor.y+20,{steps:5});await page.mouse.up({button:'middle'});
    let panned=await snapshot();near(panned.vpt[4]-zoomed.vpt[4],process.env.BASELINE==='1'?0:40,0.001);near(panned.vpt[5]-zoomed.vpt[5],process.env.BASELINE==='1'?0:20,0.001);checks.push(process.env.BASELINE==='1'?'baseline-middle-button-disabled':'middle-button-pan');
    await page.keyboard.down('Alt');await page.mouse.move(cursor.x,cursor.y);await page.mouse.down();await page.mouse.move(cursor.x+30,cursor.y+15,{steps:5});await page.mouse.up();await page.keyboard.up('Alt');
    const altPanned=await snapshot();near(altPanned.vpt[4]-panned.vpt[4],30,0.001);near(altPanned.vpt[5]-panned.vpt[5],15,0.001);checks.push('alt-drag-pan');
    const count=writes.length;await page.mouse.click(cursor.x,cursor.y,{button:'right'});assert.equal(writes.length,count);checks.push('right-button-no-mutation');
    await page.evaluate(()=>{const d=document.querySelector('details');d.open=true;});
    await page.click('button[title="キャンバス上のドラッグで部材を作成"]');
    await page.select('select[title="作図する部材の種類"]','COL');
    s=await snapshot();const start={x:s.box.x+80,y:s.box.y+150};const end={x:start.x+60,y:start.y+80};
    await page.mouse.move(start.x,start.y);await page.mouse.down();await page.mouse.move(end.x,end.y,{steps:8});await page.mouse.up();
    await page.waitForFunction(()=>document.body.textContent.includes('を作成しました'));
    const post=writes.find(w=>w.method==='POST');assert(post);assert.equal(post.body.type,'COL');
    near(post.body.width,60/s.zoom/50,0.011);near(post.body.depth,80/s.zoom/50,0.011);
    near(post.body.pos_x,((start.x+end.x)/2-s.box.x-s.vpt[4])/s.zoom/50-10,0.011);
    near(post.body.pos_y,-(((start.y+end.y)/2-s.box.y-s.vpt[5])/s.zoom-500)/50,0.011);
    assert.equal(writes.filter(w=>w.method==='POST').length,1);checks.push('draw-create-size-center-and-single-save');
    assert.deepEqual(errors,[]);checks.push('no-page-errors-all-API-mocked');
    if(process.env.BASELINE_JSON) {
      const baseline=JSON.parse(fs.readFileSync(process.env.BASELINE_JSON)).initial;
      assert.equal(initial.objects.length,baseline.objects.length);
      initial.objects.forEach((object,i)=>{
        const previous=baseline.objects[i];assert.equal(object.type,previous.type);
        for(const key of ['left','top','width','height'])near(object[key],previous[key],0.0001);
        near(object.center.x,previous.center.x,0.0001);near(object.center.y,previous.center.y,0.0001);
        object.vertices?.forEach((point,j)=>{near(point.x,previous.vertices[j].x,0.0001);near(point.y,previous.vertices[j].y,0.0001);});
      });
      checks.push('initial-geometry-identical-to-fabric6');
    }
    const result={passed:true,synthetic:true,checks,initial,final:await snapshot(),writes,errors};
    if(process.env.OUTPUT_JSON)fs.writeFileSync(process.env.OUTPUT_JSON,JSON.stringify(result,null,2)+'\n');
    if(process.env.SCREENSHOT)await page.screenshot({path:process.env.SCREENSHOT,fullPage:true});
    console.log(JSON.stringify({passed:true,checks,mutationRequests:writes.length}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e.stack);process.exit(1);});
