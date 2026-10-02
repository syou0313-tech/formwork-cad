const puppeteer = require('/home/syou/node_modules/puppeteer');
const assert = require('node:assert/strict');

const pid = '00000000-0000-4000-a000-000000009901';
const f1 = '00000000-0000-4000-a000-000000009902';
const f2 = '00000000-0000-4000-a000-000000009903';
const member = (id, name, floor) => ({id, name, floor_id:floor, type:'GIR',
  width:0.3, height:0.5, depth:4, pos_x:0, pos_y:0, pos_z:1.5,
  geometry:'POLYGON((-0.15 -2,0.15 -2,0.15 2,-0.15 2,-0.15 -2))',
  formwork_area:5.2, formwork_area_sfcgal:5.5, formwork_type:'NORMAL', location_type:'ABOVE_GROUND'});
const members = [member('00000000-0000-4000-a000-000000009904','B1',f1),
  member('00000000-0000-4000-a000-000000009905','B2',f2)];
const project = {id:pid, name:'底受け・合成データ検証', quantity_basis:'design', settings:{},
  floors:[{id:f1,name:'1F',elevation:0,story_height:3.5,members:[members[0]],grids:[]},
    {id:f2,name:'2F',elevation:3.5,story_height:3.5,members:[members[1]],grids:[]}]};
const row = (m,i) => ({member_id:m.id,member_name:m.name,member_type:m.type,floor_id:m.floor_id,floor_name:i?'2F':'1F',
  bottom_formwork:{version:1,source:'geometry_b',basis:'physical_before_safety_factor',gross_area_m2:1.2,
    contact_deduction_m2:0,opening_deduction_m2:0,excluded_area_m2:0,net_area_m2:i?null:1.2,
    status:i?'unavailable':'complete',reason_codes:i?['BOTTOM_BREAKDOWN_MISSING']:[],calculation_run:''}});
const summary = {known_area_m2:1.2,total_area_m2:null,unavailable_count:1,member_count:2};
const bottom = {project_id:pid,rows:members.map(row),summary,stale_warning:null,
  by_floor:[{...summary,floor_id:f1,floor_name:'1F',total_area_m2:1.2,unavailable_count:0,member_count:1},
    {...summary,floor_id:f2,floor_name:'2F',known_area_m2:0,member_count:1}]};

(async () => {
  const browser = await puppeteer.launch({executablePath:'/home/syou/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell',headless:true,args:['--no-sandbox','--disable-setuid-sandbox']});
  try {
    const page = await browser.newPage();
    await page.setViewport({width:1440,height:1000});
    await page.setCookie({name:'access_token',value:'synthetic-browser-fixture',url:'http://localhost:3800'});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.setRequestInterception(true);
    page.on('request',request=>{
      const url=new URL(request.url());
      if (!url.pathname.startsWith('/api/')) return request.continue();
      if (!['GET','OPTIONS'].includes(request.method())) {
        errors.push('Unexpected mutation '+request.method()+' '+url.pathname);
        return request.abort();
      }
      let data={};
      if(url.pathname==='/api/auth/me') data={id:'synthetic-user',full_name:'表示検証',email:'synthetic@example.invalid',role:'owner',organization_id:'synthetic-org'};
      else if(url.pathname.endsWith('/quantities/bottom-formwork')) data=bottom;
      else if(url.pathname===`/api/projects/${pid}`) data=project;
      else if(url.pathname.endsWith('/members')) data={members:members.filter(m=>url.pathname.includes(m.floor_id)),total:1};
      else if(url.pathname.endsWith('/grids')) data={grids:[]};
      else if(url.pathname.endsWith('/readiness')) data={items:[],summary:{errors:0,warnings:0,can_calculate:true},next_action:null};
      else if(url.pathname.endsWith('/tasks/active')) data={tasks:[],total:0};
      else if(url.pathname.endsWith('/drawings')) data={drawings:[],total:0};
      else if(url.pathname.endsWith('/calculation')) data={total_formwork_area:11,total_concrete_volume:1.2,by_floor:{},by_type:{},details:[]};
      else if(url.pathname.includes('operation-log')) data={logs:[],total:0};
      return request.respond({status:200,contentType:'application/json',headers:{'Access-Control-Allow-Origin':'http://localhost:3800','Access-Control-Allow-Credentials':'true'},body:JSON.stringify(data)});
    });
    await page.goto(`http://localhost:3800/projects/${pid}`,{waitUntil:'networkidle0',timeout:45000});
    await page.waitForFunction(()=>!Array.from(document.querySelectorAll('div')).some(el=>el.classList.contains('z-[100]') && el.classList.contains('fixed')));
    await page.waitForSelector('button[role="tab"]');
    await page.evaluate(()=>Array.from(document.querySelectorAll('button[role="tab"]')).find(el=>el.textContent.trim()==='底受け').click());
    await page.waitForFunction(()=>document.body.textContent.includes('案件全体の既知分小計'));
    await page.evaluate(()=>Array.from(document.querySelectorAll('button')).find(el=>el.textContent.includes('表を広げる')).click());
    const panel=await page.$('[aria-label="底受け面積"]');
    assert(panel);
    assert((await panel.evaluate(el=>el.textContent)).includes('1.20'));
    assert((await panel.evaluate(el=>el.textContent)).includes('未確定 1件'));
    await page.screenshot({path:'/tmp/formwork-bottom-formwork.png',fullPage:true});
    await page.select('select[aria-label="底受けの階で絞込"]',f1);
    await page.waitForFunction(()=>document.body.textContent.includes('絞込合計'));
    assert.equal(await panel.$$eval('tbody tr',els=>els.length),1);
    await page.select('select[aria-label="底受けの階で絞込"]','');
    await panel.$$eval('tbody button',els=>els.find(el=>el.textContent==='B2').click());
    await page.waitForFunction(()=>Array.from(document.querySelectorAll('tbody tr')).some(el=>el.classList.contains('bg-blue-950')));
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({passed:true,checks:['tab','partial-total','floor-filter','member-selection','no-page-errors','no-API-mutations'],screenshot:'/tmp/formwork-bottom-formwork.png'}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e.message);process.exit(1);});
