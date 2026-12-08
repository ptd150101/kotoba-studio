import {test, expect} from '@playwright/test';
import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';

test('dialogue model selector installs selected provider and keeps its row aligned',async({page})=>{
 let selected='';
 await page.route('**/api/providers',route=>route.fulfill({json:{worker:true,providers:[
  {id:'dialogue-separator',group:'narration',name:'DBS-TIGER DnR',state:'ready',installed:true,can_install:false},
  {id:'dbs-bsrnn',group:'narration',name:'DBS-BSRNN DnR',state:'model',installed:false,can_install:true},
  {id:'bandit-v2',group:'narration',name:'BandIt v2 Multi',state:'model',installed:false,can_install:true}]}}));
 await page.route('**/api/settings',async route=>{
  if(route.request().method()==='PUT')selected=JSON.parse(route.request().postData()||'{}').dialogue_separator;
  await route.fulfill({json:{vad:'firered',diarization:'auto',asr:'ruby',alignment:'qwen-aligner',translation:'local',dialogue_separator:selected||'dialogue-separator'}});
 });
 await page.route('**/api/installations',route=>route.fulfill({json:{jobs:[]}}));
 let installed='';
 await page.route('**/api/providers/bandit-v2/install',route=>{installed='bandit-v2';return route.fulfill({status:202,json:{id:'bandit-job',provider:'bandit-v2',state:'running',step:'model',progress:null,error:''}})});
 await page.goto('/');await page.getByRole('button',{name:'Cài đặt'}).first().click();
 const card=page.locator('section[aria-label="Dialogue separation"]');
 await card.getByRole('combobox').click();
 await page.getByRole('option',{name:'BandIt v2 Multi'}).click();
 await expect.poll(()=>selected).toBe('bandit-v2');
 await card.locator('.provider-option').filter({hasText:'BandIt v2 Multi'}).getByRole('button',{name:'Cài đặt'}).click();
 await expect.poll(()=>installed).toBe('bandit-v2');
 await expect(card.locator('.provider-option').filter({hasText:'BandIt v2 Multi'}).getByRole('progressbar')).toBeVisible();
});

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

test('Nemotron downloaded weights can install a separate runtime', async ({page}) => {
 await page.route('**/api/providers', route => route.fulfill({json:{worker:true,providers:[
  {id:'nemotron',group:'diarization',name:'Nemotron 3',state:'runtime',installed:false,can_install:true,model_downloaded:true,gated:false},
 ]}}));
 await page.route('**/api/settings', route => route.fulfill({json:{vad:'firered',diarization:'auto',asr:'ruby',alignment:'qwen-aligner',translation:'local'}}));
 await page.route('**/api/installations', route => route.fulfill({json:{jobs:[]}}));
 let installed = false;
 await page.route('**/api/providers/nemotron/install', route => {
  installed = true;
  return route.fulfill({status:202,json:{id:'nemotron-job',provider:'nemotron',state:'running',step:'runtime',progress:null,error:''}});
 });
 await page.route('**/api/installations/nemotron-job', route => route.fulfill({json:{id:'nemotron-job',provider:'nemotron',state:'running',step:'runtime',progress:null,error:''}}));
 await page.goto('/');
 await page.getByRole('button',{name:'Cài đặt'}).first().click();
 const option = page.locator('.provider-option').filter({hasText:'Nemotron 3'});
 await expect(option).toContainText('Cần cài bộ chạy Nemotron');
 await option.getByRole('button',{name:'Cài đặt'}).click();
 await expect.poll(()=>installed).toBe(true);
 await expect(option.getByRole('progressbar')).toBeVisible();
 await expect(option).toContainText('Đang cài bộ chạy Nemotron');
});

test('VieNeu installation downloads its model in Settings before narration', async ({page}) => {
 let started = false;
 await page.route('**/api/providers', route => route.fulfill({json:{worker:true,providers:[
  {id:'vieneu',group:'narration',name:'VieNeu-TTS v3 Turbo (CPU)',state:'model',installed:false,can_install:true,gated:false},
 ]}}));
 await page.route('**/api/settings', route => route.fulfill({json:{vad:'firered',diarization:'auto',asr:'ruby',alignment:'qwen-aligner',translation:'local'}}));
 await page.route('**/api/installations', route => route.fulfill({json:{jobs:[]}}));
 await page.route('**/api/providers/vieneu/install', route => {
  started = true;
  return route.fulfill({status:202,json:{id:'vie-job',provider:'vieneu',state:'running',step:'model',file:'vieneu_backbone_shared.data',progress:43,error:''}});
 });
 await page.route('**/api/installations/vie-job', route => route.fulfill({json:{id:'vie-job',provider:'vieneu',state:'running',step:'model',file:'vieneu_backbone_shared.data',progress:43,error:''}}));
 await page.goto('/');
 await page.getByRole('button',{name:'Cài đặt'}).first().click();
 const card=page.getByRole('region',{name:'VieNeu-TTS'});
 await expect(card).toContainText('Chưa tải model');
 await card.getByRole('button',{name:'Cài đặt'}).click();
 await expect.poll(()=>started).toBe(true);
 await expect(card.getByRole('progressbar')).toHaveAttribute('aria-valuenow','43');
 await expect(card).toContainText('vieneu_backbone_shared.data');
 await expect(card).toContainText('Cài đặt sẽ tải và kiểm tra model ONNX');
 mkdirSync(resolve('visual-results'),{recursive:true});
 await card.screenshot({path:resolve('visual-results/vieneu-install-progress.png')});
});
