import {test,expect,type Page} from '@playwright/test';

// The Model & API screen with facts as the engine sends them for NVIDIA's own list.
async function openModels(page:Page,described=true){
  await page.addInitScript(described=>{
    localStorage.setItem('bioez-level','undergraduate');
    const chosen={provider:'compatible',endpoint:'https://integrate.api.nvidia.com/v1',auth_mode:'api_key',model:'nvidia/nemotron-3.5-super-vl-120b-a12b'};
    const models=[{id:chosen.model,images:true,reasoning:true,tools:true,context:1048576},{id:'text/only',images:false,reasoning:false,tools:true,context:131072},{id:'not/described'}]
      .map(({id,...facts})=>({id,label:id,...(described?facts:{})}));
    const config={config:chosen,has_key:true,ready:true,warning:'',saved_keys:{nvidia:true},vision_config:chosen,vision_has_key:true,vision_saved_keys:{nvidia:true}};
    (window as unknown as {bioez:unknown}).bioez={
      request:async(command:string)=>command==='getConfig'?config:command==='loadModels'?{models}:[],
      onEvent:()=>()=>{},windowAction:async()=>true,cancel:async()=>{},saveText:async()=>true,saveImage:async()=>true,chat:async()=>{}
    };
  },described);
  await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await expect(page.getByLabel('Model',{exact:true})).toBeVisible();
}
const facts=(page:Page)=>page.getByTestId('model-facts');

test('the chosen model says what it can do',async({page})=>{
  await openModels(page);
  await expect(facts(page)).toHaveText('Reads images · Thinks before answering · Uses tools · 1M context');
  await page.getByLabel('Model',{exact:true}).selectOption('text/only');
  await expect(facts(page)).toHaveText('Text only · Uses tools · 131K context');
  await expect(page.getByRole('alert')).toHaveCount(0);
  await page.getByLabel('Model',{exact:true}).selectOption('not/described');
  await expect(facts(page)).toHaveCount(0);
});
test('a text-only image reader is caught before it is saved',async({page})=>{
  await openModels(page);
  await page.getByRole('tab',{name:/Image Reader/}).click();
  await page.getByLabel('Model',{exact:true}).selectOption('text/only');
  await expect(page.getByRole('alert')).toContainText('cannot read images');
  await expect(page.getByRole('alert')).toBeInViewport({ratio:.95});
  await page.getByLabel('Model',{exact:true}).selectOption('nvidia/nemotron-3.5-super-vl-120b-a12b');
  await expect(page.getByRole('alert')).toHaveCount(0);
});
test('without the catalogue the screen is as it was',async({page})=>{
  await openModels(page,false);
  await expect(facts(page)).toHaveCount(0);
  await expect(page.getByLabel('Model',{exact:true}).locator('option')).toHaveCount(4);
});
