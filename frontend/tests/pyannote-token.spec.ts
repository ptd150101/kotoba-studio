import {test, expect} from '@playwright/test';

test('pyannote token dialog verifies the token before starting download', async ({page}) => {
 await page.route('**/api/providers', async route => route.fulfill({json:{worker:true,providers:[
  {id:'pyannote',group:'diarization',name:'pyannote Community-1',state:'access',installed:false,can_install:false,gated:true},
 ]}}));
 await page.route('**/api/settings', async route => route.fulfill({json:{vad:'firered',diarization:'auto',asr:'ruby',alignment:'qwen-aligner',translation:'local'}}));
 let received = '';
 await page.route('**/api/huggingface/token', async route => {
  received = JSON.parse(route.request().postData() || '{}').token;
  await route.fulfill({json:{configured:true}});
 });
 let started = false;
 await page.route('**/api/providers/pyannote/install',async route => {
  started = true;
  await route.fulfill({status:202,json:{id:'test',provider:'pyannote',state:'running',step:'model',error:''}});
 });
 await page.goto('/');
 await page.getByRole('button',{name:'Cài đặt'}).first().click();
 await page.getByRole('button',{name:'Nhập HF token'}).click();
 const dialog=page.getByRole('dialog');
 await expect(dialog).toBeVisible();
 await dialog.getByLabel('HF token').fill('hf_test_token_12345');
 await dialog.getByRole('button',{name:'Xác nhận và tải'}).click();
 await expect(dialog).not.toBeVisible();
 expect(received).toBe('hf_test_token_12345');
 await expect.poll(()=>started).toBe(true);
 await expect(page.getByText('hf_test_token_12345')).toHaveCount(0);
});
