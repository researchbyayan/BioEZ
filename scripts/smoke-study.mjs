// Runs the Study features in the real desktop app: throwaway profile, local fake model, no network or real key.
import {_electron as electron,expect} from '@playwright/test';
import {mkdtemp,rm,mkdir,readFile,writeFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import os from 'node:os';
import path from 'node:path';
import {root} from './python-path.mjs';
import {electronBinary} from './electron-target.mjs';
process.env.BIOEZ_TEST_SKIP_PUBLIK='1';
const only=process.argv[2]; // optional part: guide, practice, diagram, model or signin
const runs=part=>!only||only===part;
const shots=path.join(root,'test-results');await mkdir(shots,{recursive:true});
const profile=await mkdtemp(path.join(os.tmpdir(),'BioEZ study profile '));
const fence='```';
let leak=true;
const plan={topic:'Photosynthesis',title:'Photosynthesis',steps:[
  {title:'Pigment',question:'Which pigment absorbs light?',hints:['It is green.','It sits in the thylakoid.'],answer:'Chlorophyll'},
  {title:'Gas',question:'Which gas is released?',hints:['Animals breathe it.','It comes from water.'],answer:'Oxygen'}]};
const cards={topic:'Photosynthesis',cards:[{front:'What pigment absorbs light?',back:'Chlorophyll',hint:'Green'},{front:'Where is the Calvin cycle?',back:'Stroma',hint:'Fluid'},{front:'What gas is released?',back:'Oxygen',hint:'Breathed in'}]};
const quiz={topic:'Photosynthesis',title:'Photosynthesis check',questions:[
  {kind:'mcq',prompt:'Which gas is released?',options:['Oxygen','Nitrogen','Methane','Helium'],correct_index:0,explanation:'Water is split.'},
  {kind:'mcq',prompt:'Where are the light reactions?',options:['Stroma','Thylakoid','Nucleus','Vacuole'],correct_index:1,explanation:'In the thylakoid.'},
  {kind:'short_answer',prompt:'Why does the plant need water?',model_answer:'It supplies electrons.',rubric:['Water is split','Electrons are supplied'],explanation:'Photolysis.'}]};
const grade={correct:true,score:1,feedback:'Good answer.',matched_criteria:['Water is split'],missed_criteria:[],rubric_breakdown:[]};
function reply(body){
  if(body.includes('Guide Me, a biology study planner'))return JSON.stringify(plan);
  if(body.includes('Guide Me, a patient Socratic')){
    const right=body.includes('RIGHTREPLY');
    return `${fence}tutor-control\n${JSON.stringify({class:right?'right':'wrong',action:right?'advance':'reveal',step:1,total_steps:2,state:'active'})}\n${fence}\n${right?'Well done.':leak?'The answer is chlorophyll.':'Not quite.'}`;
  }
  if(body.includes('spaced-repetition flashcards'))return JSON.stringify(cards);
  if(body.includes('formative practice quizzes'))return JSON.stringify(quiz);
  if(body.includes('Rubric Grader'))return JSON.stringify(grade);
  return JSON.stringify({blocks:[{type:'markdown',text:'Connected.'}]});
}
const server=createServer((request,response)=>{let body='';request.on('data',chunk=>body+=chunk);request.on('end',()=>{
  if(request.url==='/v1/models'){response.writeHead(200,{'Content-Type':'application/json'});response.end(JSON.stringify({data:[{id:'smoke-model'}]}));return;}
  response.writeHead(200,{'Content-Type':'text/event-stream'});
  response.end('data: '+JSON.stringify({choices:[{delta:{content:reply(body)}}]})+'\n\ndata: [DONE]\n\n');
});});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
let app,page;const errors=[];
// A native message box can hold up a normal quit, so end our own copy if it has not closed in time.
async function stop(){const own=app?.process();if(!own)return;const timer=setTimeout(()=>own.kill('SIGKILL'),5000);await app.close().catch(()=>{});clearTimeout(timer);app=null;}
async function start(extra={}){
  app=await electron.launch({executablePath:electronBinary,args:['--use-mock-keychain',path.join(root,'electron','main.cjs')],env:{...process.env,BIOEZ_PROFILE:profile,BIOEZ_SESSION_ONLY:'1',...extra},timeout:60000});
  page=await app.firstWindow();page.setDefaultTimeout(8000);page.on('pageerror',e=>errors.push(e.message));
}
try{
  await start();
  const shot=name=>page.screenshot({path:path.join(shots,`study-${name}.png`)});
  const ask=(command,payload)=>page.evaluate(([c,p])=>window.bioez.request(c,p),[command,payload]);
  const welcome=page.getByRole('dialog',{name:'Welcome to BioEZ'});
  if(await welcome.waitFor({timeout:15000}).then(()=>true,()=>false))await welcome.getByRole('radio',{name:/University/}).click();
  const custom=page.getByRole('radio',{name:/Custom/});
  await page.getByRole('button',{name:/Model settings/}).click();
  await custom.click();
  await page.getByLabel('API base URL').fill(`http://127.0.0.1:${server.address().port}/v1`);
  await page.getByLabel('API key',{exact:true}).fill('smoke-test-key');
  await page.getByLabel('Model',{exact:true}).selectOption('smoke-model',{timeout:30000});
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await page.getByRole('button',{name:'Start Chatting'}).click({timeout:30000});

  const failed=[];
  const part=async(name,run)=>{if(!runs(name))return;try{await run();console.log('ok',name);}catch(error){failed.push(name);await shot('failed-'+name);console.error('FAILED',name,String(error.message).split('\n').slice(0,4).join(' '));}};
  // Guide me: the fake model tries to give the answer away on every wrong try.
  await page.getByRole('button',{name:'Study',exact:true}).click();
  const study=page.getByRole('dialog',{name:'Study'});
  await part('guide',async()=>{
  await study.getByRole('tab',{name:'Guide me'}).click();
  await study.getByRole('textbox').fill('How does photosynthesis work?');
  await study.getByRole('button',{name:'Start',exact:true}).click();
  await expect(study.getByText('Step 1 of 2').first()).toBeVisible();
  const say=async text=>{await study.getByRole('textbox').fill(text);await study.getByRole('textbox').press('Enter');};
  for(const n of [1,2]){
    await say('guess '+n);await expect(study.getByText('guess '+n)).toBeVisible();
    await expect(study.locator('.tutor-turn.is-tutor')).toHaveCount(n+1);
    await expect(study.locator('.tutor-transcript')).not.toContainText(/chlorophyll/i);
  }
  console.log('DOTS',await study.locator('.tutor-dot').evaluateAll(d=>d.map(e=>e.className+' '+getComputedStyle(e).backgroundColor)));
  const hidden=await ask('tutorList');
  if(/chlorophyll|oxygen/i.test(JSON.stringify(hidden)))throw new Error('An unrevealed answer reached the window.');
  await shot('guide');
  await say('guess 3');await expect(study.locator('.tutor-transcript')).toContainText(/chlorophyll/i);
  await study.getByRole('button',{name:'Next Step'}).click();
  await expect(study.getByText('Step 2 of 2').first()).toBeVisible();
  await study.getByRole('button',{name:'Go back'}).click();
  await expect(study.getByText('Step 1 of 2').first()).toBeVisible();
  await study.getByRole('button',{name:'Next Step'}).click();
  await say('RIGHTREPLY');
  await expect(study.getByText('Session complete · 50%')).toBeVisible();
  });

  await part('practice',async()=>{
  // Flashcards.
  await study.getByRole('tab',{name:'Practice'}).click();
  await study.getByRole('button',{name:/^Create/}).first().click();
  await shot('generate');
  await study.locator('#study-topic-input').fill('Photosynthesis');
  await study.locator('form').first().locator('button[type=submit]').click();
  await study.getByRole('button',{name:'Show Answer'}).click({timeout:15000});
  await shot('card');
  await study.getByRole('group',{name:'Rate recall'}).getByRole('button',{name:/Good/}).click();
  await expect.poll(async()=>(await ask('listFlashcards',{})).due_count).toBe(2);

  // Quiz: one right, one wrong, one short answer graded by the model.
  await study.getByRole('tab',{name:'Quizzes'}).click();
  await study.getByRole('button',{name:/^Create/}).first().click();
  await study.locator('#study-topic-input').fill('Photosynthesis');
  await study.locator('form').first().locator('button[type=submit]').click();
  const choices=study.getByRole('radiogroup',{name:'Answer choices'});
  await choices.waitFor({timeout:15000}).catch(async()=>{await study.locator('.study-quiz-card button').last().click();});
  await choices.getByText('Oxygen').click();await shot('quiz');
  console.log('QUIZ BUTTONS',await study.getByRole('button').allInnerTexts());
  const next=async()=>study.getByRole('button',{name:/^(Next|Finish|See|Complete)/}).last().click();
  await next();await choices.getByText('Stroma').click();await next();
  await study.getByRole('textbox').fill('Water is split and gives electrons');
  await study.getByRole('button',{name:/Check|Grade|Submit/}).click();
  await expect(study.getByText('Good answer.')).toBeVisible();
  await next();
  await expect.poll(async()=>(await ask('getMastery',{})).recent.filter(r=>r.source==='quiz').length).toBe(1);
  await shot('quiz-done');await study.getByRole('tab',{name:'Flashcards'}).click();await page.waitForTimeout(300);await shot('flashcards');await study.getByRole('tab',{name:'Quizzes'}).click();await page.waitForTimeout(300);await study.getByRole('button',{name:'All Quizzes'}).click();await page.waitForTimeout(300);await shot('quizzes');
  await study.getByRole('tab',{name:'Progress'}).click();await expect(study.getByText('Photosynthesis').first()).toBeVisible();await shot('progress');
  console.log('MASTERY',JSON.stringify(await ask('getMastery',{})).slice(0,1500));
  });

  await part('diagram',async()=>{
  // Click the structure, on a drawing: find each part's own pixels and click them.
  await study.getByRole('tab',{name:'Practice'}).click();await study.getByRole('tab',{name:'Diagram Quiz'}).click();
  await shot('diagrams');
  await study.getByRole('tab',{name:/Plants/}).click();
  await study.locator('.dq-grid button, .dq-card, .dq-diagram-card').first().click();
  await expect(study.locator('.explorer-svg svg')).toBeVisible({timeout:15000});
  await page.waitForTimeout(600);await shot('diagram-quiz');
  const fits=await study.locator('.explorer-stage').evaluate(e=>e.getBoundingClientRect().bottom<=e.closest('.study-window-body').getBoundingClientRect().bottom+1);
  if(!fits)throw new Error('The quiz diagram is cut off.');
  const prompt=await study.locator('.dq-prompt-text').innerText();
  const visible=await study.locator('.explorer-svg svg .labels').evaluateAll(gs=>gs.filter(g=>getComputedStyle(g).display!=='none'&&getComputedStyle(g).visibility!=='hidden'&&getComputedStyle(g).opacity!=='0').length);
  if(visible)throw new Error('Labels are visible during a diagram quiz.');
  const wanted=prompt.replace(/^.*click (on )?(the )?/is,'').replace(/[.\n].*$/s,'').trim().toLowerCase();
  const spot=await study.locator('.explorer-svg svg').evaluate((svg,wanted)=>{
    const want=[...svg.querySelectorAll('g.part')].find(g=>(g.dataset.label||'').toLowerCase()===wanted);
    if(!want)return null;const r=svg.getBoundingClientRect();
    for(let y=r.top+3;y<r.bottom;y+=5)for(let x=r.left+3;x<r.right;x+=5)if(document.elementsFromPoint(x,y).some(e=>e.closest('g.part')===want))return {x,y};
    return null;
  },wanted);
  console.log('PROMPT',JSON.stringify(prompt),'→',wanted,spot);
  if(!spot)throw new Error('The asked part cannot be clicked.');
  await page.mouse.click(spot.x,spot.y);await expect(study.getByText(/Correct/).first()).toBeVisible();await shot('diagram-correct');
  });

  await part('model',async()=>{
  // On a 3D model: clicks across the middle must register, and two misses must highlight the answer.
  await study.getByRole('tab',{name:'Progress'}).click();
  await study.getByRole('tab',{name:'Practice'}).click();await study.getByRole('tab',{name:'Diagram Quiz'}).click();
  await study.getByRole('searchbox').or(study.getByLabel('Search quizzable diagrams')).first().fill('skeleton');
  await study.locator('.dq-grid button, .dq-card, .dq-diagram-card').first().click();
  const canvas=study.locator('canvas.model-canvas.shown');await canvas.waitFor({timeout:30000});
  await page.waitForTimeout(1200);await shot('model-quiz');
  const box=await canvas.boundingBox(),before=await study.innerText();
  for(const y of [.5,.4,.6,.3,.7]){await page.mouse.click(box.x+box.width*.5,box.y+box.height*y);await page.waitForTimeout(250);}
  if(await study.innerText()===before)throw new Error('Clicking the 3D model did nothing.');
  await shot('model-clicked');
  });
  await part('expand',async()=>{
  // The whole body swaps in every bone and muscle, lays them out flat, names them, and goes back together.
  await page.getByRole('button',{name:'Close',exact:false}).first().click().catch(()=>{});await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Diagram Library'}).click();await page.locator('.library-card').first().click();
  const slider=page.getByLabel('Expand the model');await slider.waitFor({timeout:30000});
  await slider.fill('1');await expect(page.locator('.parts-count')).toHaveText('381/381 shown',{timeout:40000});await page.waitForTimeout(8000);await shot('expanded');
  const box=await page.locator('canvas.model-canvas.shown').last().boundingBox();
  await page.mouse.move(box.x+box.width*.2,box.y+box.height*.3);await expect(page.locator('.piece-tip')).toHaveText('Skin');
  await page.getByRole('button',{name:'Muscles',exact:true}).click();await expect(page.locator('.parts-count')).toHaveText('212/381 shown');
  await page.getByRole('button',{name:'Put Together'}).click();await expect(slider).toHaveValue('0');await page.waitForTimeout(1500);await shot('together');
  await page.keyboard.press('Escape');await page.keyboard.press('Escape');
  });
  await part('signin',async()=>{
  // The login page, then the services each kind of account sees in Model & API.
  await page.getByRole('button',{name:'Close',exact:false}).first().click().catch(()=>{});await page.keyboard.press('Escape');
  const services=async()=>{const cards=page.locator('.service-card').first();if(!await cards.isVisible())await page.getByRole('button',{name:/Model settings/}).click();await cards.waitFor();const list=await page.locator('.service-card').evaluateAll(c=>c.map(e=>e.dataset.service));await shot('services-'+list.length);await page.getByRole('button',{name:'Close settings'}).click();return list.join();};
  if(await services()!=='openrouter,gemini,github,nvidia,openai,anthropic,ollama,compatible')throw new Error('Wrong services without Publik.');
  await stop();await writeFile(path.join(profile,'account.json'),'{"method":"publik"}');
  const version=(await readFile(path.join(root,'frontend/src/legal.ts'),'utf8')).match(/LEGAL_VERSION *= *'([^']+)'/)[1];
  await writeFile(path.join(profile,'profile.json'),JSON.stringify({name:'Test',birth_year:1990,country:'US',level:'undergraduate',consent_version:version,consent_at:new Date().toISOString(),updates_opt_in:false}));
  await start({BIOEZ_TEST_SIGN_IN:'1',BIOEZ_TEST_SKIP_PUBLIK:'1'});
  await page.getByRole('button',{name:/Model settings/}).waitFor({timeout:20000});await page.waitForTimeout(1500);
  const only=await services();if(only!=='publik')throw new Error('A Publik account sees: '+only);
  await stop();await rm(path.join(profile,'account.json'));
  await start({BIOEZ_TEST_SIGN_IN:'1',BIOEZ_TEST_SKIP_PUBLIK:'1'});
  const login=page.getByRole('dialog',{name:'Sign In to BioEZ'});await login.waitFor({timeout:20000});
  await expect(login.getByRole('img',{name:'LabEZ'})).toBeVisible();await expect(login.getByText('Coming soon')).toHaveCount(0);await page.waitForTimeout(800);await shot('signin');
  });
  await part('accounts',async()=>{
  // Two Google accounts restored from saved sessions: each sees only its own chats, folders and profile.
  const as=async(subject,name)=>{
    const identity={subject,token:'test',email:name+'@example.com',name,expires:Date.now()+3600000};
    const bytes=await app.evaluate(({safeStorage},text)=>[...safeStorage.encryptString(text)],JSON.stringify(identity));
    await stop();
    await writeFile(path.join(profile,'session.bin'),Buffer.from(bytes));await writeFile(path.join(profile,'account.json'),'{"method":"google"}');
    await start({BIOEZ_TEST_SKIP_PUBLIK:'',BIOEZ_CLOUD_HISTORY_URL:''});
    await page.getByRole('button',{name:/Model settings/}).waitFor({timeout:20000});await page.waitForTimeout(800);
    return page.evaluate(async()=>({cards:(await window.bioez.request('listFlashcards')).cards.map(c=>c.front),profile:(await window.bioez.getProfile())?.name??null,folders:Object.keys(localStorage).filter(k=>k.startsWith('bioez-folders:')).length,key:(await window.bioez.account()).account_key}));
  };
  const add=front=>page.evaluate(f=>window.bioez.request('createFlashcard',{topic:'Cells',front:f,back:'b'}),front);
  const version=(await readFile(path.join(root,'frontend/src/legal.ts'),'utf8')).match(/LEGAL_VERSION *= *'([^']+)'/)[1];
  await add('earlier card');
  await writeFile(path.join(profile,'profile.json'),JSON.stringify({name:'Ana',birth_year:1990,country:'US',level:'undergraduate',consent_version:version,consent_at:new Date().toISOString(),updates_opt_in:false}));
  const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
  const a=await as(A,'ana');await add('card A');
  const b=await as(B,'ben');await shot('account-b');
  const again=await as(A,'ana');
  console.log('ACCOUNTS',JSON.stringify({a,b,again}));
  if(!a.cards.includes('earlier card')||a.profile!=='Ana')throw new Error('The first account did not keep the earlier data.');
  if(b.cards.length||b.profile!==null||b.key===a.key)throw new Error('The second account can see the first one.');
  if(!again.cards.includes('card A')||again.profile!=='Ana')throw new Error('The first account lost its data.');
  });
  if(failed.length)throw new Error('Failed: '+failed.join(', '));
  if(errors.length)throw new Error('Page errors: '+errors.join(' | '));
  console.log('STUDY OK');
}catch(error){
  try{await (await app.firstWindow()).screenshot({path:path.join(shots,'study-failed.png')});}catch{}
  console.error(error);process.exitCode=1;
}finally{await stop();server.close();await rm(profile,{recursive:true,force:true});}
