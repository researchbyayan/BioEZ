import {test,expect} from '@playwright/test';

async function mockDesktop(page:import('@playwright/test').Page){
  // Skip the first-launch level question; the onboarding test below clears this.
  await page.addInitScript(()=>{if(!sessionStorage.getItem('fresh-launch')&&!localStorage.getItem('bioez-level'))localStorage.setItem('bioez-level','undergraduate');});
  await page.addInitScript(()=>{
    const svg='<svg xmlns="http://www.w3.org/2000/svg" width="600" height="340" viewBox="0 0 600 340"><path d="M 180 200 L 290 140 L 400 200" stroke="#243b3c" stroke-width="3" fill="none"/><text x="405" y="205" font-size="24" fill="#b42c2c">OH</text></svg>';
    let listener:(event:unknown)=>void=()=>{};
    const blocks=[{id:'b1',type:'markdown',text:'D-Glucose is a primary cellular fuel. Its formula is $\\ce{C6H12O6}$.\n\n$$\n\\ce{C6H12O6 + 6O2 -> 6CO2 + 6H2O}\n$$\n\n```python\nprint("biology")\n```'},{id:'b2',type:'molecule',molecule_id:'d-glucose',name:'D-Glucose',iupac_name:'(2R,3S,4R,5R)-2,3,4,5,6-pentahydroxyhexanal',formula:'C6H12O6',svg},{id:'b3',type:'markdown',text:'Its hydroxyl groups make it highly water-soluble.'}];
    let config={config:{provider:'openai',model:'test-model',endpoint:''},has_key:!sessionStorage.getItem('no-key'),warning:''};
    let messages:unknown[]=[];
    let turn=0;
    let title='Explain D-Glucose';let pinned=false;
    let archived=false;let activeID='12345678-1234-1234-1234-123456789abc';
    const originals=new Map<string,{id:string;title:string;pinned:boolean;archived:boolean;updated:string;messages:unknown[]}>();
    (window as unknown as {bioez:unknown}).bioez={
      request:async(command:string,payload:unknown)=>{
        if(command==='startLocal')return {ok:true};
        if(command==='getConfig')return config;
        if(command==='saveConfig'){config={...config,config:payload as typeof config.config};return {...config,ready:true};}
        if(command==='loadModels')return {models:[{id:'available-text-model',label:'Available text model',free_tier:true},{id:'paid-model',label:'Paid model',free_tier:false}]};
        if(command==='testConnection')return {ok:true};
        if(command==='deleteKey'){config.has_key=false;return config;}
        if(command==='listConversations')return [...Array.from(originals.values()).map(({messages,...chat})=>chat),...(messages.length?[{id:activeID,title,pinned,archived,updated:'2026-10-25T00:00:00Z'}]:[])];
        if(command==='updateConversation'){const data=payload as {id:string;title:string;pinned:boolean;archived?:boolean};if(originals.has(data.id)){Object.assign(originals.get(data.id)!,data);}else{title=data.title;pinned=data.pinned;archived=data.archived??archived;}return {ok:true};}
        if(command==='getConversation'){if(originals.has(payload as string)){originals.set(activeID,{id:activeID,title,pinned,archived,updated:'2026-10-25',messages:[...messages]});const target=originals.get(payload as string)!;activeID=target.id;title=target.title;pinned=target.pinned;archived=target.archived;messages=[...target.messages];originals.delete(activeID);}return {messages};}
        if(command==='searchConversations')return [...Array.from(originals.values()),{id:activeID,title,pinned,archived,updated:'2026-10-25',messages}].filter(chat=>(chat.title+JSON.stringify(chat.messages)).toLowerCase().includes(String(payload).toLowerCase())).map(({messages,...chat})=>({...chat,snippet:'D-Glucose is a primary cellular fuel. Its formula is C6H12O6.'}));
        if(command==='rewindConversation'){const data=payload as {before_message_id:string};const index=(messages as {id:string}[]).findIndex(message=>message.id===data.before_message_id);messages=messages.slice(0,index);return {id:activeID,messages};}
        if(command==='deleteConversation'){messages=[];return {ok:true};}
      },
      windowAction:async()=>true,
      saveText:async(text:string)=>{(window as unknown as {exported:string}).exported=text;return true;},
      pickImage:async()=>{const data='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';return {name:'reaction-question.png',mime:'image/png',data,dataUrl:'data:image/png;base64,'+data};},
      onEvent:(fn:(event:unknown)=>void)=>{listener=fn;return()=>{};},
      chat:async({text,images=[],response_style='balanced',command=null}:{text:string;images:unknown[];response_style?:string;command?:string|null})=>{
        (window as unknown as {lastResponseStyle:string}).lastResponseStyle=response_style;
        const userID='u'+(++turn);const assistantID='a'+turn;
        const bioAnswer=[
          {id:'m1',type:'molecule',molecule_id:'d-glucose',name:'D-Glucose',formula:'C6H12O6',svg},
          {id:'m2',type:'molecule',molecule_id:'atp',name:'ATP',formula:'C10H16N5O13P3',svg},
          {id:'seq1',type:'sequence',kind:'dna',label:'INS coding region',sequence:'ATGGCCCTGTGGATGCGCCTCCTGCCCCTGCTGGCGCTGCTGGCCCTCTGG',length:51,facts:[['Length','51 nt'],['GC content','70.6%']],source:'Local sequence analysis',references:[{title:'UniProt P01308',url:'https://www.uniprot.org/uniprotkb/P01308',provenance:'database'}]},
        ];
        const reply=text==='simulate provider failure'?[{id:'failure',type:'error',text:'Provider returned HTTP 503.'}]:text==='biology cards'?bioAnswer:(window as unknown as {testReply?:unknown[]}).testReply||blocks;
        messages=[...messages,{id:userID,role:'user',content:{text,images,command}},{id:assistantID,role:'assistant',content:reply,...(reply===blocks?{follow_ups:['How does D-Glucose enter glycolysis?']}:{})}];
        listener({type:'start',conversation_id:activeID,user_id:userID});
        listener({type:'status',message:'Checking biology…'});
        if(text==='simulate slow answer')await new Promise(resolve=>setTimeout(resolve,1800));
        for(const block of reply)listener({type:'block',block});
        listener({type:'done',message_id:assistantID,follow_ups:['How does D-Glucose enter glycolysis?']});listener({type:'finished'});
      },cancel:async()=>{},saveImage:async()=>true
    };
  });
}
test('glass canvas, aligned glyphs, drafts and chat management',async({page})=>{
  test.setTimeout(60000); // This flow includes reload, settings, rename, pin and export.
  await mockDesktop(page);await page.goto('/');
  await expect.poll(()=>page.locator('html').evaluate(el=>getComputedStyle(el).colorScheme)).toBe('dark');
  await expect.poll(()=>page.locator('html').evaluate(el=>getComputedStyle(el).backgroundColor)).toBe('rgb(16, 12, 20)');
  await expect.poll(()=>page.locator('.ambient').evaluate(el=>getComputedStyle(el).backgroundColor)).toBe('rgb(16, 12, 20)');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  for(const name of ['Chat tools','Collapse sidebar','Minimize window']){
    const button=page.getByRole('button',{name,exact:true});
    const offset=await button.evaluate(el=>{const a=el.getBoundingClientRect(),b=el.querySelector('i')!.getBoundingClientRect();return {x:Math.abs((a.left+a.right-b.left-b.right)/2),y:Math.abs((a.top+a.bottom-b.top-b.bottom)/2)};});
    expect(offset.x).toBeLessThanOrEqual(1);expect(offset.y).toBeLessThanOrEqual(1);
  }
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await page.getByRole('button',{name:'Appearance',exact:true}).click();
  await page.getByLabel('Background opacity').fill('60');
  await expect.poll(()=>page.locator('html').evaluate(el=>getComputedStyle(el).getPropertyValue('--glass-opacity').trim())).toBe('0.6');
  await expect.poll(()=>page.locator('.ambient').evaluate(el=>getComputedStyle(el).backgroundColor)).toBe('rgb(16, 12, 20)');
  await page.keyboard.press('Escape');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('Draft question');await page.reload();await expect(input).toHaveValue('Draft question');
  await input.fill('Explain D-Glucose');await input.press('Enter');
  await expect(page.getByRole('button',{name:'Copy answer',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Actions for Explain D-Glucose'}).click();
  await page.getByRole('menuitem',{name:'Rename'}).click();
  await page.getByLabel('Conversation name').fill('Metabolism revision');
  await page.getByRole('button',{name:'Save',exact:true}).click();
  await expect(page.getByRole('button',{name:'Metabolism revision',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Actions for Metabolism revision'}).click();
  await page.getByRole('menuitem',{name:'Pin',exact:true}).click();
  await expect(page.getByLabel('Pinned',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Export conversation'}).click();
  await expect.poll(()=>page.evaluate(()=>(window as unknown as {exported:string}).exported)).toContain('## BioEZ');
  await page.evaluate(()=>{Object.defineProperty(navigator,'clipboard',{value:{writeText:async(text:string)=>{(window as unknown as {copiedText:string}).copiedText=text;}},configurable:true});});
  await page.getByRole('button',{name:'Copy question'}).click();await expect.poll(()=>page.evaluate(()=>(window as unknown as {copiedText:string}).copiedText)).toBe('Explain D-Glucose');await expect(input).toHaveValue('');
  await page.screenshot({path:'test-results/chat-controls-glass.png',omitBackground:true});
});
test('pasted and dropped images are processed locally before sending',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  for(const method of ['paste','drop']){
    await page.evaluate(async(method)=>{
      const canvas=document.createElement('canvas');canvas.width=2000;canvas.height=200;
      const blob=await new Promise<Blob>(resolve=>canvas.toBlob(blob=>resolve(blob!),'image/png'));
      const transfer=new DataTransfer();transfer.items.add(new File([blob],method+'.png',{type:'image/png'}));
      document.querySelector('.composer')!.dispatchEvent(method==='paste'?new ClipboardEvent('paste',{clipboardData:transfer,bubbles:true,cancelable:true}):new DragEvent('drop',{dataTransfer:transfer,bubbles:true,cancelable:true}));
    },method);
    await expect(page.getByLabel('Attached images').locator('img')).toHaveCount(method==='paste'?1:2);
  }
  const widths=await page.getByLabel('Attached images').locator('img').evaluateAll(images=>images.map(image=>(image as HTMLImageElement).naturalWidth));
  expect(widths).toEqual([1600,1600]);
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.getByRole('button',{name:'Send question'}).click();
  await expect(page.locator('.message.user img')).toHaveCount(2);
});
test('full-text search and reversible archive manage existing chats',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('Explain D-Glucose');await input.press('Enter');
  await expect(page.getByRole('button',{name:'Copy answer',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Search all chats'}).click();
  await page.getByRole('textbox',{name:'Search messages and diagrams'}).fill('hydroxyl');
  await expect(page.getByRole('dialog',{name:'Search chats'}).getByRole('button',{name:/Explain D-Glucose/})).toBeVisible();
  await page.screenshot({path:'test-results/ux-fulltext-search.png',omitBackground:true});
  await page.getByRole('dialog',{name:'Search chats'}).getByRole('button',{name:/Explain D-Glucose/}).click();
  await page.getByRole('button',{name:'Actions for Explain D-Glucose'}).click();
  await page.getByRole('menuitem',{name:'Archive',exact:true}).click();
  await expect(page.getByRole('button',{name:'Explain D-Glucose',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Undo',exact:true}).click();
  await expect(page.getByRole('button',{name:'Explain D-Glucose',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Actions for Explain D-Glucose'}).click();await page.getByRole('menuitem',{name:'Archive',exact:true}).click();
  await page.getByRole('button',{name:'Archived Chats',exact:true}).click();
  await page.getByRole('button',{name:'Actions for Explain D-Glucose'}).click();await page.getByRole('menuitem',{name:'Restore',exact:true}).click();
  await page.getByRole('button',{name:'Back to Chats',exact:true}).click();
  await expect(page.getByRole('button',{name:'Explain D-Glucose',exact:true})).toBeVisible();
});
test('editing and retrying continue the same chat',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('Draw ethanol');await input.press('Enter');
  await expect(page.getByRole('button',{name:'Copy answer',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Edit this question'}).click();
  await expect(page.getByText(/Sending replaces it/)).toBeVisible();
  await input.fill('Draw propanol instead');await input.press('Enter');
  await expect(page.locator('.message.user .user-text')).toHaveText('Draw propanol instead');
  await expect(page.getByRole('button',{name:/· branch/})).toHaveCount(0);
  await page.getByRole('button',{name:'Retry answer',exact:true}).click();
  await expect(page.locator('.message.user .user-text')).toHaveText('Draw propanol instead');
  await expect(page.getByRole('button',{name:/· branch/})).toHaveCount(0);
});
test('drafts survive navigation and images have accessible zoom previews',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.locator('.composer-area').hover();await page.getByRole('button',{name:'Chat tools',exact:true}).click();await page.getByRole('menuitem',{name:/Add Image/}).click();
  await input.fill('Explain D-Glucose');await input.press('Enter');
  await expect(page.getByRole('button',{name:'Copy answer',exact:true})).toBeVisible();
  await input.fill('Keep this follow-up');
  await page.getByRole('button',{name:'New Conversation',exact:true}).click();
  await input.fill('New chat draft');
  await page.getByRole('button',{name:'Explain D-Glucose',exact:true}).click();
  await expect(input).toHaveValue('Keep this follow-up');
  await page.getByRole('button',{name:'Preview image 1'}).click();
  await expect(page.getByRole('dialog',{name:'Image preview'})).toBeVisible();
  await page.getByRole('slider',{name:'Image zoom'}).fill('150');
  await expect(page.getByText('150%',{exact:true})).toBeVisible();
  await page.screenshot({path:'test-results/ux-image-preview.png',omitBackground:true});
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button',{name:'New Conversation',exact:true}).click();
  await expect(input).toHaveValue('New chat draft');
  await page.getByRole('button',{name:'Settings',exact:true}).click();await page.getByRole('button',{name:'View Shortcuts'}).click();
  await expect(page.getByRole('dialog',{name:'Keyboard shortcuts'})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
});
test('generation leaves the next draft editable and failed sends keep the question',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.evaluate(()=>{const original=window.bioez.chat;window.bioez.chat=payload=>new Promise(resolve=>{(window as unknown as {finishTestChat:()=>Promise<void>}).finishTestChat=async()=>{await original(payload);resolve();};});});
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('Draw ethanol');await input.press('Enter');
  await expect(page.getByRole('button',{name:'Stop generation'})).toBeVisible();
  await expect(input).toBeEnabled();await input.fill('Next question draft');
  await page.evaluate(()=>(window as unknown as {finishTestChat:()=>Promise<void>}).finishTestChat());
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await expect(page.getByRole('button',{name:'Send question'})).toBeVisible();
  await expect(input).toHaveValue('Next question draft');
  await page.evaluate(()=>{window.bioez.chat=async()=>{throw new Error('Connection unavailable');};});
  await input.press('Enter');
  await expect(page.getByRole('alert')).toContainText('Connection unavailable');
  await expect(input).toHaveValue('Next question draft');
  await page.keyboard.press('Meta+k');
  await expect(page.getByRole('dialog',{name:'Search chats'})).toBeVisible();
});
test('answer styles reach the provider request and built-in molecule cards show clean metadata',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await expect(page.getByRole('combobox',{name:'Answer style'}).locator('option[value="tutor"]')).toHaveCount(0);
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.getByRole('combobox',{name:'Answer style'}).selectOption('concise');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('Explain D-Glucose');await input.press('Enter');
  await expect(page.getByRole('button',{name:'Copy answer',exact:true})).toBeVisible();
  expect(await page.evaluate(()=>(window as unknown as {lastResponseStyle:string}).lastResponseStyle)).toBe('concise');
  await expect(page.locator('.molecule-card')).toContainText('D-Glucose');
  await expect(page.locator('.molecule-card .molecule-formula')).toHaveText('C6H12O6');
  const save=page.getByRole('button',{name:'Save PNG'});
  await expect(save).toBeVisible();await expect(save).toHaveText('');await expect(save).toHaveAttribute('title','Save PNG');
  await page.locator('.molecule-card').screenshot({path:'test-results/molecule-card.png'});
  await expect(page.locator('.structure-popover')).toHaveCount(0);
});
for(const variant of ['default','reduced-motion','reduced-transparency']){
  test(`formatted answer and inline molecule with ${variant} appearance`,async({page})=>{
    await mockDesktop(page);await page.goto('/');
    const media=await page.context().newCDPSession(page);
    await media.send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:variant==='reduced-motion'?'reduce':'no-preference'},{name:'prefers-reduced-transparency',value:variant==='reduced-transparency'?'reduce':'no-preference'}]});
    await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
    // Static ambient lighting and CSS specular rims replace vitrio's 60fps SVG lenses.
    await expect(page.locator('.lqg-lens')).toHaveCount(0);
    await expect(page.locator('html')).toHaveAttribute('data-glass','on');
    await expect(page.locator('.glass-scene')).toHaveCount(1);
    if(variant==='reduced-transparency')await expect(page.locator('.glass-scene')).toBeHidden();
    else await expect(page.locator('.glass-scene')).toBeVisible();
    await expect(page.getByRole('heading',{name:/Biology, clearer/})).toBeVisible();
    await page.screenshot({path:`test-results/welcome-${variant}.png`,fullPage:true,omitBackground:true});
    if(variant==='default'){await page.setViewportSize({width:1040,height:740});await page.setViewportSize({width:1320,height:900});}
    await page.getByRole('textbox',{name:'Biology question'}).fill('Explain D-Glucose');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
    await page.getByRole('button',{name:'Send question'}).click();
    await expect(page.getByRole('img',{name:'D-Glucose structure'})).toBeVisible();
    await expect(page.locator('.katex-display')).toBeVisible();
    await expect(page.locator('.katex-error')).toHaveCount(0);
    await expect(page.locator('.hljs')).toBeVisible();
    await expect(page.getByText('Its hydroxyl groups make it highly water-soluble.')).toBeVisible();
    const order=await page.locator('.answer-flow').evaluate(el=>Array.from(el.children).map(x=>x.className));
    expect(order.indexOf('molecule-row')).toBeGreaterThan(0);
    await expect(page.locator('.molecule-card')).toContainText('D-Glucose');
    await expect(page.locator('.molecule-card .molecule-formula')).toHaveText('C6H12O6');
    await page.getByRole('button',{name:'Save PNG'}).click();
    await expect(page.getByRole('alert')).toHaveCount(0);
    await page.screenshot({path:`test-results/answer-${variant}.png`,fullPage:true,omitBackground:true});
  });
}
test('settings and conversation restoration/deletion',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByRole('radio',{name:/Custom/}).click();
  await page.getByLabel('API base URL').fill('http://127.0.0.1:11434/v1');
  await page.getByLabel('API key',{exact:true}).fill('local-gateway-key');
  await page.getByLabel('Model',{exact:true}).selectOption('available-text-model');
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('status')).toContainText('Connected. You’re ready to chat.');
  await page.getByRole('button',{name:'Close settings'}).click();
  await page.getByRole('textbox',{name:'Biology question'}).fill('Explain D-Glucose');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.getByRole('button',{name:'Send question'}).click();
  await expect(page.getByRole('img',{name:'D-Glucose structure'})).toBeVisible();
  await page.getByRole('button',{name:/New Conversation/}).click();
  await page.getByRole('button',{name:'Explain D-Glucose',exact:true}).click();
  await expect(page.getByRole('img',{name:'D-Glucose structure'})).toBeVisible();
  await page.getByRole('button',{name:'Actions for Explain D-Glucose'}).click();
  await page.getByRole('menuitem',{name:'Delete Explain D-Glucose'}).click();
  await page.getByRole('dialog',{name:'Delete chat?'}).getByRole('button',{name:'Delete',exact:true}).click();
  await expect(page.getByRole('heading',{name:/Biology, clearer/})).toBeVisible();
});

test('Gemini models load automatically once a key is pasted',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByRole('radio',{name:/Google Gemini/}).click();
  await page.getByLabel('API key',{exact:true}).fill('test-gemini-key');
  await page.getByLabel('Model',{exact:true}).selectOption('available-text-model');
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('status')).toContainText('Connected');
});

test('local Ollama needs no API key and lists installed models',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByRole('radio',{name:/Ollama/}).click();
  await expect(page.getByLabel('API key',{exact:true})).toHaveCount(0);
  await page.getByLabel('Model',{exact:true}).selectOption('available-text-model');
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('status')).toContainText('Connected');
});

test('Gemini free-tier filter hides paid-only models until unchecked',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByRole('radio',{name:/Google Gemini/}).click();
  await page.getByLabel('API key',{exact:true}).fill('test-gemini-key');
  await expect(page.getByLabel('Model',{exact:true}).locator('option[value="available-text-model"]')).toHaveCount(1);
  await expect(page.getByLabel('Model',{exact:true}).locator('option[value="paid-model"]')).toHaveCount(0);
  await page.getByLabel('Free-tier models only').uncheck();
  await expect(page.getByLabel('Model',{exact:true}).locator('option[value="paid-model"]')).toHaveCount(1);
  await page.getByRole('button',{name:'Type a model ID instead'}).click();
  await page.getByLabel('Model ID').fill('custom-model-id');
  await expect(page.getByLabel('Model ID')).toHaveValue('custom-model-id');
  await page.screenshot({path:'test-results/free-provider-settings.png'});
});

test('gateway preset discovers aliases without a key only on loopback',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByRole('radio',{name:/Custom/}).click();
  await page.getByLabel('Gateway preset').selectOption('litellm');
  await expect(page.getByLabel('API base URL')).toHaveValue('http://127.0.0.1:4000/v1');
  await page.getByLabel('Authentication',{exact:true}).selectOption('none');
  await expect(page.getByLabel('API key',{exact:true})).toHaveCount(0);
  await page.getByLabel('Model',{exact:true}).selectOption('available-text-model');
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('status')).toContainText('Connected');
  await page.getByLabel('API base URL').fill('https://gateway.example/v1');
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('status')).toContainText('only allowed for a gateway on this computer');
});

test('setup needs only a service and key, then starts chat',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await expect(page.getByRole('heading',{name:'Model & API'})).toBeVisible();
  await expect(page.getByRole('radio')).toHaveCount(8);
  await page.getByRole('radio',{name:/Google Gemini/}).click();
  await expect(page.getByLabel('API base URL')).toHaveCount(0);
  await page.getByLabel('API key',{exact:true}).fill('test-key-12345');
  await expect(page.getByLabel('Model',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('status')).toContainText('Connected. You’re ready to chat.');
  await page.getByRole('button',{name:'Start Chatting'}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('textbox',{name:'Biology question'}).fill('Explain D-Glucose');
  await page.getByRole('textbox',{name:'Biology question'}).press('Enter');
  await expect(page.getByRole('img',{name:'D-Glucose structure'})).toBeVisible();
});

test('setup explains temporary failure without showing connected',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.evaluate(()=>{const original=window.bioez.request;window.bioez.request=((command:string,payload:unknown)=>command==='testConnection'?Promise.reject(new Error('Error invoking remote method \'bioez:request\': Error: Provider returned HTTP 503.')):(original as Function)(command,payload)) as typeof original;});
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByLabel('API key',{exact:true}).fill('test-key-12345');
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('status')).toContainText('service is busy');
  await expect(page.getByRole('button',{name:'Start Chatting'})).toHaveCount(0);
  await expect(page.getByLabel('API key',{exact:true})).toHaveValue('test-key-12345');
  await page.screenshot({path:'test-results/simple-connection-failure.png'});
});

test('chat supports Shift Enter for multiline input',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('Line one');await input.press('Shift+Enter');await input.pressSequentially('Line two');
  await expect(input).toHaveValue('Line one\nLine two');
  await expect(page.locator('.message')).toHaveCount(0);
});

test('image intake previews, removes, sends and restores an attachment',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.locator('.composer-area').hover();await page.getByRole('button',{name:'Chat tools',exact:true}).click();await page.getByRole('menuitem',{name:/Add Image/}).click();
  await expect(page.getByLabel('Attached images').locator('img')).toHaveCount(1);
  await page.getByRole('button',{name:'Remove image 1'}).click();
  await expect(page.getByLabel('Attached images')).toHaveCount(0);
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.locator('.composer-area').hover();await page.getByRole('button',{name:'Chat tools',exact:true}).click();await page.getByRole('menuitem',{name:/Add Image/}).click();
  await page.getByRole('textbox',{name:'Biology question'}).fill('Read this structure');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.getByRole('button',{name:'Send question'}).click();
  await expect(page.locator('.message.user img')).toHaveCount(1);
  await page.getByRole('button',{name:/New Conversation/}).click();
  await page.getByRole('button',{name:'Explain D-Glucose',exact:true}).click();
  await expect(page.locator('.message.user img')).toHaveCount(1);
});

test('NVIDIA setup discovers models without asking for an endpoint',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByRole('radio',{name:/NVIDIA/}).click();
  await page.getByLabel('API key',{exact:true}).fill('test-nvidia-key');
  await expect(page.getByLabel('API base URL')).toHaveCount(0);
  await expect(page.getByLabel('Model',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Save and Connect'}).click();
  await expect(page.getByRole('button',{name:'Start Chatting'})).toBeVisible();
});

test('history search, compact navigation and recovery keep API settings accessible',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.screenshot({path:'test-results/overall-welcome.png',omitBackground:true});
  await page.getByRole('textbox',{name:'Biology question'}).fill('Explain D-Glucose');
  await page.getByRole('textbox',{name:'Biology question'}).press('Enter');
  await expect(page.getByRole('img',{name:'D-Glucose structure'})).toBeVisible();
  await page.getByRole('button',{name:'Search all chats'}).click();
  await page.getByLabel('Search messages and diagrams').fill('no matching title');
  await expect(page.getByText('No matching messages.')).toBeVisible();
  await page.getByRole('button',{name:'Close Search chats'}).click();
  await page.getByRole('button',{name:'Collapse sidebar'}).click();
  await expect(page.locator('.app-shell')).toHaveClass(/sidebar-collapsed/);
  await expect(page.getByRole('button',{name:'Model settings'})).toBeVisible();
  await page.getByRole('button',{name:'Expand sidebar'}).click();
  await page.setViewportSize({width:900,height:680});
  await expect.poll(()=>page.locator('.sidebar').evaluate(el=>el.getBoundingClientRect().width)).toBeGreaterThan(200);
  await page.locator('.conversation-scroll').evaluate(el=>{el.scrollTop=el.scrollHeight;});
  const settingsBounds=await page.getByRole('button',{name:'Model settings',exact:true}).boundingBox();
  expect(settingsBounds!.x+settingsBounds!.width).toBeLessThanOrEqual(900);
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  const sendBounds=await page.getByRole('button',{name:'Send question'}).boundingBox();
  expect(sendBounds!.x+sendBounds!.width).toBeLessThanOrEqual(900);
  await page.screenshot({path:'test-results/overall-chat-compact.png',omitBackground:true});
  await page.getByRole('textbox',{name:'Biology question'}).fill('simulate provider failure');
  await page.getByRole('textbox',{name:'Biology question'}).press('Enter');
  await expect(page.getByRole('alert')).toContainText('service is busy');
  await expect(page.locator('.message.assistant').last().getByRole('button',{name:'Copy answer'})).toHaveCount(0);
  await page.getByRole('button',{name:'Edit Question',exact:true}).click();
  await expect(page.getByRole('textbox',{name:'Biology question'})).toHaveValue('simulate provider failure');
  await page.locator('.error-actions').getByRole('button',{name:'Model settings'}).click();
  await expect(page.getByRole('heading',{name:'Model & API'})).toBeVisible();
});

test('first launch asks for a biology level and sends it with questions',async({page})=>{
  await page.addInitScript(()=>{sessionStorage.setItem('fresh-launch','1');localStorage.removeItem('bioez-level');});
  await mockDesktop(page);await page.goto('/');
  await expect(page.getByRole('heading',{name:'Welcome to BioEZ'})).toBeVisible();
  await page.getByRole('radio',{name:/High school/}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.locator('.composer-tools').getByLabel('Biology level')).toHaveCount(0);
  await page.evaluate(()=>{const original=window.bioez.chat;(window as unknown as {sent:unknown[]}).sent=[];window.bioez.chat=(payload=>{(window as unknown as {sent:unknown[]}).sent.push(payload);return original(payload);}) as typeof original;});
  await page.getByRole('textbox',{name:'Biology question'}).fill('Draw ethanol');
  await page.getByRole('textbox',{name:'Biology question'}).press('Enter');
  await expect.poll(()=>page.evaluate(()=>((window as unknown as {sent:{level:string}[]}).sent[0]||{}).level)).toBe('school');
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await page.locator('.settings-pane .setting-value').first().click();
  await page.getByRole('radio',{name:/Graduate/}).click();
  await page.locator('.settings-window').press('Escape');
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await expect(page.locator('.settings-pane .setting-value').first()).toHaveText('Graduate');
  await page.screenshot({path:'test-results/level-preference.png'});
});

test('first launch without a key goes from the level picker to API setup',async({page})=>{
  await page.addInitScript(()=>{sessionStorage.setItem('fresh-launch','1');sessionStorage.setItem('no-key','1');localStorage.removeItem('bioez-level');});
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('radio',{name:/High school/}).click();
  // The home screen comes first; the services open only when asked for.
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.getByRole('button',{name:'Connect a Service'}).click();
  await expect(page.getByRole('heading',{name:'Model & API'})).toBeVisible();
});

test('glass effects switch on and off from Settings',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const media=await page.context().newCDPSession(page);
  await media.send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-transparency',value:'reduce'}]});
  await expect(page.locator('.lqg-lens')).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('data-glass','on');
  await expect(page.locator('.glass-scene')).toHaveCount(1);
  await expect(page.locator('.glass-scene')).toBeHidden();
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await page.getByRole('button',{name:'Appearance',exact:true}).click();
  const toggle=page.getByRole('switch',{name:'Glass effects'});
  await expect(toggle).toHaveAttribute('aria-checked','true');
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-checked','false');
  await expect(page.locator('html')).toHaveAttribute('data-glass','off');
  await expect(page.locator('.glass-scene')).toHaveCount(0);
  await toggle.click();
  await expect(page.locator('html')).toHaveAttribute('data-glass','on');
  await expect(page.locator('.glass-scene')).toHaveCount(1);
});

test('the likeliest follow-up is suggested in the composer and Tab accepts it',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('combobox',{name:'Answer style'}).selectOption('balanced');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('Explain D-Glucose');
  await input.press('Enter');
  // The answer's own follow-up is suggested when it was written for the current answer style.
  await expect(input).toHaveAttribute('placeholder',/How does D-Glucose enter glycolysis\?/);
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.getByRole('combobox',{name:'Answer style'}).selectOption('concise');
  await expect(input).toHaveAttribute('placeholder',/What is the main role of D-Glucose\?/);
  // Explain keeps the model's own follow-up.
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.getByRole('combobox',{name:'Answer style'}).selectOption('balanced');
  await expect(input).toHaveAttribute('placeholder',/How does D-Glucose enter glycolysis\?/);
  await input.press('Tab');
  await expect(input).toHaveValue('How does D-Glucose enter glycolysis?');
  await input.press('Enter');
  await expect(page.locator('.message.user').last()).toContainText('How does D-Glucose enter glycolysis?');
});


test('follow-up suggestions stay out of replies by default',async({page})=>{
 await mockDesktop(page);await page.goto('/');
 await page.getByRole('textbox',{name:'Biology question'}).fill('Draw ethanol');
 await page.getByRole('textbox',{name:'Biology question'}).press('Enter');
 await expect(page.getByRole('button',{name:'Copy answer'})).toBeVisible();
 await expect(page.getByRole('group',{name:'Suggested follow-up questions'})).toHaveCount(0);
});


test('generation keeps answer status free of decorative icons',async({page})=>{
 await mockDesktop(page);await page.goto('/');
 await page.getByRole('textbox',{name:'Biology question'}).fill('simulate slow answer');
 await page.getByRole('textbox',{name:'Biology question'}).press('Enter');
 const status=page.locator('.answer-status');await expect(status).toBeVisible();
 await expect(page.locator('.atom-loader,.answer-skeleton,.generating-text')).toHaveCount(0);
 await expect(page.locator('.message-avatar')).toHaveCount(0);
 await expect.poll(()=>status.evaluate(el=>getComputedStyle(el,'::before').content)).toBe('none');
 await page.emulateMedia({reducedMotion:'reduce'});
 await expect.poll(()=>status.evaluate(el=>getComputedStyle(el,'::before').animationName)).toBe('none');
 await expect(page.getByRole('button',{name:'Stop generation'})).toBeVisible();
});

test('built-in molecule cards and biology cards fit the window without SMILES explorer controls',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByPlaceholder(/Ask anything/).fill('biology cards');await page.keyboard.press('Enter');
  await expect(page.locator('.molecule-card')).toHaveCount(2);
  await expect(page.locator('.bio-card')).toHaveCount(1);
  await expect(page.getByRole('button',{name:'Structure',exact:true})).toHaveCount(0);
  for(const width of [760,1100,1320,1920,900]){
    await page.setViewportSize({width,height:900});
    const overflow=await page.evaluate(()=>{const scroller=document.querySelector('.conversation-scroll')!;const edge=scroller.getBoundingClientRect().right;
      return {scroll:scroller.scrollWidth-scroller.clientWidth,cards:[...document.querySelectorAll('.molecule-card,.bio-card')].map(card=>card.getBoundingClientRect().right-edge)};});
    expect(overflow.scroll,`horizontal scroll at ${width}px`).toBeLessThanOrEqual(1);
    for(const right of overflow.cards)expect(right,`card past the edge at ${width}px`).toBeLessThanOrEqual(1);
  }
});

test('stored legacy answer style coerces to balanced and answer level lives in settings',async({page})=>{
  await page.addInitScript(()=>{localStorage.setItem('bioez-answer-style','mechanism');});
  await mockDesktop(page);await page.goto('/');
  await expect(page.locator('.composer-tools').getByLabel('Biology level')).toHaveCount(0);
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await expect(page.getByLabel('Answer style')).toHaveValue('balanced');
  await expect(page.getByLabel('Answer style').locator('option[value="mechanism"]')).toHaveCount(0);
  await page.getByRole('textbox',{name:'Biology question'}).fill('Explain osmosis');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await page.getByRole('button',{name:'Send question',exact:true}).click();
  await expect.poll(()=>page.evaluate(()=>(window as unknown as {lastResponseStyle:string}).lastResponseStyle)).toBe('balanced');
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await page.locator('.settings-pane .setting-value').first().click();
  await page.getByRole('radio',{name:/Graduate/}).click();
  await page.reload();
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
  await expect(page.getByLabel('Answer style')).toHaveValue('balanced');
  await expect(page.getByLabel('Answer style').locator('option[value="mechanism"]')).toHaveCount(0);
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await expect(page.locator('.settings-pane .setting-value').first()).toHaveText('Graduate');
  await page.screenshot({path:'test-results/balanced-level-settings.png'});
});
test('slash menu offers /versus',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const input=page.locator('#question');
  await input.fill('/');
  await expect(page.locator('.slash-command')).toHaveCount(4);
  await page.locator('.slash-menu').screenshot({path:'test-results/slash-menu.png'});
  await input.fill('/ve');
  await page.getByRole('button',{name:/\/versus/}).click();
  await expect(input).toHaveValue('');
  await expect(page.locator('.composer .slash-chip')).toHaveText('Versus');
  await page.locator('.composer').screenshot({path:'test-results/slash-chip.png'});
  await input.press('Backspace');
  await expect(page.locator('.composer .slash-chip')).toHaveCount(0);
});
test('settings window has sections and opens model settings',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  const pane=page.locator('.settings-pane');
  expect(await pane.evaluate(el=>getComputedStyle(el).overflowY)).toBe('auto');
  await expect(page.getByRole('switch',{name:'Follow Up'})).toBeVisible();
  await page.waitForTimeout(300);await page.locator('.settings-window').screenshot({path:'test-results/settings-general.png'});
  await page.getByRole('button',{name:'Appearance',exact:true}).click();await page.waitForTimeout(300);await page.locator('.settings-window').screenshot({path:'test-results/settings-appearance.png'});
  await expect(page.getByRole('button',{name:'Diagrams',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'About',exact:true}).click();
  await expect(page.locator('.settings-about')).toContainText(/Version \d+\.\d+\.\d+/);
  await page.waitForTimeout(300);await page.locator('.settings-window').screenshot({path:'test-results/settings-about.png'});
  await page.getByRole('button',{name:'Model & API',exact:true}).click();
  await expect(page.locator('dialog.settings[open], .settings[open]').first()).toBeVisible();
});
test('a pasted key selects its service',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await expect(page.getByRole('button',{name:/Sign in with OpenRouter/})).toHaveCount(0);
  await page.getByLabel('API key',{exact:true}).fill('nvapi-test-key-1234567890-1234567890');
  await page.getByRole('button',{name:'Switch to NVIDIA'}).click();
  await expect(page.getByRole('radio',{name:/NVIDIA/})).toHaveAttribute('aria-checked','true');
  await expect(page.getByLabel('API key',{exact:true})).toHaveValue('nvapi-test-key-1234567890-1234567890');
  await expect(page.getByLabel('Model',{exact:true})).toContainText('Automatic');
  await page.locator('.api-settings').screenshot({path:'test-results/model-settings.png'});
});

test('About credits are offline and update checks distinguish success and failure',async({page})=>{
 await mockDesktop(page);await page.goto('/');
 await page.evaluate(()=>{
  window.bioez.appInfo=async()=>({version:'1.2.3',platform:'darwin',arch:'x64',nativeArch:'arm64',build:'abcdef1234567890',dirty:false,source:'https://github.com/researchbyayan/BioEZ'});
  window.bioez.credits=async()=>({entries:[{id:'bioez',name:'BioEZ',url:'https://github.com/researchbyayan/BioEZ',group:'software',license:'MIT',note:'Original application',licenseAvailable:true},{id:'uniprot',name:'UniProt',url:'https://www.uniprot.org',group:'data',license:'CC BY 4.0',note:'Protein sequence and function data',licenseAvailable:true},{id:'3dmol',name:'3Dmol.js',url:'https://3dmol.org',group:'software',license:'BSD-3-Clause',note:'3D protein viewer',licenseAvailable:false}]});
  window.bioez.license=async()=> 'MIT License\nPermission is hereby granted';
  window.bioez.openCreditSource=async()=>true;
  window.bioez.checkUpdates=async()=>({status:'available',version:'1.3.0',url:'https://github.com/researchbyayan/BioEZ/releases/download/v1.3.0/BioEZ-1.3.0-mac-arm64.dmg',size:100});
  window.bioez.openLink=async url=>{(window as unknown as {opened:string}).opened=url;return true;};
 });
 await page.getByRole('button',{name:'Settings',exact:true}).click();await page.getByRole('button',{name:'About',exact:true}).click();
 await expect(page.locator('.settings-about')).toContainText('Version 1.2.3');
 await page.getByText('Credits and Licenses (3)').click();await page.getByLabel('Search credits').fill('BioEZ');
 await page.locator('.credit-entry summary').filter({hasText:'BioEZ'}).click();await page.getByRole('button',{name:'Read license'}).click();await expect(page.locator('.license-reader pre')).toContainText('Permission is hereby granted');
 await page.getByRole('button',{name:'Check for Updates'}).click();await expect(page.getByRole('status')).toContainText('1.3.0');await page.getByRole('button',{name:'Download installer'}).click();
 await expect.poll(()=>page.evaluate(()=>(window as unknown as {opened:string}).opened)).toContain('mac-arm64.dmg');
 await page.evaluate(()=>{window.bioez.checkUpdates=async()=>{throw new Error('offline');};});await page.getByRole('button',{name:'Check for Updates'}).click();await expect(page.getByRole('alert')).toContainText('Could not check for updates');await expect(page.getByRole('button',{name:'Download installer'})).toHaveCount(0);
 const navigation=page.getByRole('button',{name:'General',exact:true});await expect(navigation).toBeInViewport();
});

test('malformed live follow-ups never show answer JSON in the composer',async({page})=>{
 await mockDesktop(page);await page.goto('/');
 await page.evaluate(()=>{const request=window.bioez.request;window.bioez.request=((command:string,payload:unknown)=>command==='suggestQuestion'?Promise.resolve({question:'{"blocks":[{"type":"reaction","caption":"Grignard"}]}'}):request(command as any,payload as any)) as typeof request;});
 const input=page.getByRole('textbox',{name:'Biology question'});await input.fill('Draw ethanol');await input.press('Enter');
  await page.locator('.composer-area').hover(); // Reveal proximity-driven controls before interacting with them.
 await expect(page.getByRole('button',{name:'Send question',exact:true})).toBeVisible();
 await expect.poll(()=>input.getAttribute('placeholder')).not.toContain('"blocks"');
 await expect.poll(()=>input.getAttribute('placeholder')).not.toContain('{');
 await page.getByRole('button',{name:'Settings',exact:true}).click();await page.getByRole('button',{name:'About',exact:true}).click();
 await expect(page.locator('.about-developer')).toContainText('Mohammed Ayan Mahmood');
 await expect(page.locator('.about-developer').getByRole('button',{name:'Copy app information'})).toHaveCount(0);
 await expect(page.getByLabel('Application information')).toContainText('Check for Updates');
});

test('slash commands apply when typed first or clicked, and preserve mid-sentence text',async({page})=>{
 await mockDesktop(page);await page.goto('/');
 await page.evaluate(()=>{const chat=window.bioez.chat;window.bioez.chat=async payload=>{(window as unknown as {sentCommand:unknown}).sentCommand=payload;return chat(payload);};});
 const input=page.getByRole('textbox',{name:'Biology question'});
 await input.fill('/versus mitosis vs meiosis');await expect(page.locator('.composer .slash-chip')).toHaveCount(0);
 await input.press('Enter');await expect.poll(()=>page.evaluate(()=>(window as unknown as {sentCommand:{command:unknown}}).sentCommand?.command)).toBe('versus');
 // A command typed in full at the start counts the same as one picked from the menu.
 await expect(page.locator('.message.user .slash-chip')).toHaveCount(1);
 await input.fill('Compare /ve mitosis vs meiosis');
 await input.evaluate(el=>{(el as HTMLTextAreaElement).setSelectionRange(11,11);document.dispatchEvent(new Event('selectionchange'));});
 await expect(page.getByRole('button',{name:/\/versus/})).toBeVisible();await expect(page.locator('.composer .slash-chip')).toHaveCount(0);
 await page.getByRole('button',{name:/\/versus/}).click();
 await expect(page.locator('.composer .slash-chip')).toHaveText('Versus');await expect(input).toHaveValue('Compare mitosis vs meiosis');
 await input.press('Enter');await expect.poll(()=>page.evaluate(()=>(window as unknown as {sentCommand:{command:string}}).sentCommand?.command)).toBe('versus');
 await page.getByRole('button',{name:'New Conversation',exact:true}).click();
 await input.fill('Explain /');await expect(page.locator('.slash-command')).toHaveCount(4);await input.press('Tab');await expect(page.locator('.composer .slash-chip')).toHaveCount(0);
 await input.focus();await input.press('Escape');await expect(page.locator('.slash-command')).toHaveCount(0);
});

test('answer references popup lists lookup sources and handles no sources',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const input=page.getByRole('textbox',{name:'Biology question'});
  await input.fill('biology cards');await input.press('Enter');
  await page.getByRole('button',{name:'References (1)',exact:true}).click();
  const popup=page.getByRole('dialog',{name:'References',exact:true});
  await expect(popup.getByText('Reference source')).toBeVisible();
  await expect(popup.getByRole('button',{name:'UniProt P01308'})).toBeVisible();
  await expect(popup.getByRole('button',{name:'Copy all references'})).toBeVisible();
  await page.context().grantPermissions(['clipboard-read','clipboard-write']);
  await popup.getByRole('button',{name:'Copy all references'}).click();
  await expect(popup.getByRole('button',{name:'Copied'})).toBeVisible();
  expect(await page.evaluate(()=>navigator.clipboard.readText())).toContain('https://www.uniprot.org/uniprotkb/P01308');
  await popup.getByRole('button',{name:'Close References'}).click();
  await input.fill('Explain D-Glucose');await input.press('Enter');
  await page.getByRole('button',{name:'References',exact:true}).last().click();
  await expect(page.getByText('No external references were attached to this answer.',{exact:false})).toBeVisible();
});
test('messy scripts and LaTeX from a model are typeset, and biology names stay plain',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const text=['## Kinetics of Ca2+ transport','The Na+/K+-ATPase moves 3 Na+ out and 2 K+ in; **V_max** is 1.5 × 10^-3 mol L^-1 s^-1 and K_m = 5 \\(\\mu\\)M at 37 °C.','\\[v = \\frac{V_{\\max}[S]}{K_m + [S]}\\]','Respiration: $\\ce{C6H12O6 + 6 O2 -> 6 CO2 + 6 H2O}$, with \\Delta G = -2870 kJ/mol, HCO3-, PO43- and NAD+.','Names: H3K27me3, NOS2, H5N1, Th1 cells, CD4+ T cells. A kit costs $50 and refills cost $60.','| Ion | Outside | Exponent |\n|---|---|---|\n| K+ | 5 mM | 10^{-3} |\n| Cl- | 110 mM | R^2 = 0.98 |','- H<sub>2</sub>O and CO2\n- t_1/2 = 20 min, k_cat = 10^3 s^{-1}'].join('\n\n');
  await page.evaluate(value=>{(window as unknown as {testReply:unknown[]}).testReply=[{id:'m1',type:'markdown',text:value}];},text);
  await page.getByRole('textbox',{name:'Biology question'}).fill('Explain transport');await page.keyboard.press('Enter');
  const answer=page.locator('.markdown').last();
  await expect(answer).toContainText('Names:');
  await expect(answer.locator('.katex-error')).toHaveCount(0);
  const seen=await answer.evaluate(node=>{const copy=node.cloneNode(true) as HTMLElement;copy.querySelectorAll('.katex').forEach(k=>k.replaceWith('•'));return copy.textContent||'';});
  expect(seen).not.toMatch(/[\\^_]|<su[bp]>/);expect(seen).toContain('H3K27me3, NOS2, H5N1, Th1 cells, CD4+ T cells');expect(seen).toContain('costs $50 and refills cost $60');
  await answer.screenshot({path:'test-results/scripts-latex.png'});
});

for(const how of ['pasted','typed'])test(`Save and Connect works while a ${how} key is being checked for models`,async({page})=>{
  await mockDesktop(page);await page.goto('/');
  // A slow model list: the button must keep working while it loads.
  await page.evaluate(()=>{const bridge=(window as unknown as {bioez:{request:(command:string,payload:unknown)=>Promise<unknown>}}).bioez;const original=bridge.request;bridge.request=async(command,payload)=>{if(command==='loadModels')await new Promise(resolve=>setTimeout(resolve,300));return original(command,payload);};});
  await page.getByRole('button',{name:/Model settings/}).click();
  await page.getByRole('radio',{name:/Custom/}).click();
  await page.getByLabel('API base URL').fill('http://127.0.0.1:9/v1');
  const key=page.getByLabel('API key',{exact:true});const save=page.getByRole('button',{name:'Save and Connect'});
  if(how==='pasted'){await key.fill('smoke-test-key');await expect(page.getByLabel('Model',{exact:true})).toBeVisible();}
  else await key.pressSequentially('smoke-test-key',{delay:5});
  // The press lasts long enough for the check that follows a new key to start.
  await save.hover();await page.mouse.down();await page.waitForTimeout(how==='pasted'?500:100);await page.mouse.up();
  await expect(page.getByText('Connected. You’re ready to chat.')).toBeVisible({timeout:4000});
});

test('the home screen holds still behind an open window, so its blur is not redrawn, and moves again after',async({page})=>{
  await mockDesktop(page);await page.goto('/');
  const moving=()=>page.evaluate(()=>document.getAnimations().filter(a=>a.playState==='running'&&(a.effect as KeyframeEffect).getTiming().iterations===Infinity).length);
  const picture=page.locator('.home-picture>picture').first(),still=page.locator('.home-still').first(),word=page.locator('.hero-word-inner');
  await expect.poll(moving).toBeGreaterThan(0);
  await expect(picture).toBeVisible();await expect(still).toBeHidden();
  await page.getByRole('button',{name:/Model settings/}).click();
  await expect(page.getByRole('heading',{name:'Model & API'})).toBeVisible();
  await expect.poll(moving).toBe(0);
  await expect(picture).toBeHidden();await expect(still).toBeVisible();
  await page.waitForTimeout(300);
  const held=await word.textContent();await page.waitForTimeout(2500);expect(await word.textContent()).toBe(held);
  await page.keyboard.press('Escape');
  await expect.poll(moving).toBeGreaterThan(0);
  await expect(picture).toBeVisible();
  await expect.poll(()=>word.textContent()).not.toBe(held);
});

test('double-tapping or double-clicking the empty message box uses the suggested question, as Tab does',async({browser})=>{
 const context=await browser.newContext({viewport:{width:390,height:760},hasTouch:true,isMobile:true});const page=await context.newPage();
 await mockDesktop(page);await page.goto('/');
 const input=page.getByRole('textbox',{name:'Biology question'});await input.fill('Draw glucose');await input.press('Enter');
 await expect.poll(()=>input.getAttribute('placeholder')).toContain('How does D-Glucose enter glycolysis?');
 const tapTwice=async()=>{const box=(await input.boundingBox())!;for(let i=0;i<2;i++)await page.touchscreen.tap(box.x+40,box.y+box.height/2);};
 await tapTwice();await expect(input).toHaveValue('How does D-Glucose enter glycolysis?');
 await input.fill('my own words');await tapTwice();await expect(input).toHaveValue('my own words');
 await input.fill('');await input.dblclick();await expect(input).toHaveValue('How does D-Glucose enter glycolysis?');
 await context.close();
});
