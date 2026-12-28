import {test,expect} from '@playwright/test';

test('only a service that can answer is called active, and a sign-in key is shown even when no model answered',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('bioez-level','undergraduate');
    let config:Record<string,unknown>={config:{provider:'gemini',model:'gemini-3.5-flash-lite',endpoint:''},has_key:false,ready:false,warning:'',saved_keys:{}};
    (window as unknown as {bioez:unknown}).bioez={
      request:async(command:string)=>command==='getConfig'?config:command==='loadModels'?{models:[{id:'z-ai/glm-5.3:free',label:'z-ai/glm-5.3:free'}]}:[],
      signInOpenRouter:async()=>{config={...config,saved_keys:{openrouter:true}};throw new Error('Your key is saved, but none of the models this key lists answered just now.');},
      onEvent:()=>()=>{},windowAction:async()=>true,cancel:async()=>{},saveText:async()=>true,saveImage:async()=>true,chat:async()=>{}
    };
  });
  await page.goto('/');
  await page.getByRole('button',{name:/Model settings/}).click();
  await expect(page.locator('[data-service="gemini"]')).toBeVisible();
  await expect(page.locator('.service-badge')).toHaveText(['Suggested']);
  await page.getByRole('radio',{name:/OpenRouter/}).click();
  await page.getByRole('button',{name:'Sign in with OpenRouter'}).click();
  await expect(page.locator('[data-service="openrouter"] .service-badge')).toHaveText('Key saved');
  await expect(page.getByRole('status').filter({hasText:'Your key is saved'})).toBeVisible();
  await expect(page.getByLabel('Model',{exact:true}).locator('option[value="z-ai/glm-5.3:free"]')).toHaveCount(1);
});
