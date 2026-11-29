import {test, expect} from '@playwright/test';

test('settings shows installation progress under every provider and restores jobs after navigation',async ({page})=>{
 await page.route('**/api/providers',route=>route.fulfill({json:{worker:true,providers:[
  {id:'firered',group:'vad',name:'FireRed VAD',state:'model',installed:false,can_install:true,gated:false},
  {id:'pyannote',group:'diarization',name:'pyannote Community-1',state:'model',installed:false,can_install:true,gated:true},
  {id:'ruby',group:'asr',name:'Ruby-ASR 1.7B',state:'model',installed:false,can_install:true,gated:false},
 ]}}));
 await page.route('**/api/settings',route=>route.fulfill({json:{vad:'firered',diarization:'auto',asr:'ruby',alignment:'qwen-aligner',translation:'local'}}));
 await page.route('**/api/installations',route=>route.fulfill({json:{jobs:[
  {id:'f',provider:'firered',state:'running',step:'packages',progress:null,error:''},
  {id:'p',provider:'pyannote',state:'running',step:'model',progress:43,file:'model.safetensors',error:''},
  {id:'r',provider:'ruby',state:'running',step:'model',progress:72,file:'subtitle/model.safetensors',error:''},
 ]}}));
 await page.route('**/api/installations/*',route=>route.fulfill({json:{id:route.request().url().split('/').at(-1),provider:({f:'firered',p:'pyannote',r:'ruby'} as Record<string,string>)[route.request().url().split('/').at(-1)||''],state:'running',step:'model',progress:43,error:''}}));
 await page.goto('/');
 await page.getByRole('button',{name:'Cài đặt'}).first().click();
 await expect(page.getByRole('progressbar')).toHaveCount(3);
 const bars=page.getByRole('progressbar');
 await expect(bars.nth(0)).not.toHaveAttribute('aria-valuenow');
 await expect(bars.nth(1)).toHaveAttribute('aria-valuenow','43');
 await expect(bars.nth(2)).toHaveAttribute('aria-valuenow','72');
 await expect(page.getByText('model.safetensors',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Tổng quan'}).first().click();
 await page.getByRole('button',{name:'Cài đặt'}).first().click();
 await expect(page.getByRole('progressbar')).toHaveCount(3);
});