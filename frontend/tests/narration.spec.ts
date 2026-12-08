import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';
import {mkdirSync} from 'node:fs';

test('narration is generated on demand, toggles, and controls actor dialogue separately',async({page})=>{
 let generated=false;
 await page.route('**/api/projects/*/narration',async route=>{
  if(route.request().method()==='POST'){
   generated=true;
   await route.fulfill({status:202,contentType:'application/json',body:JSON.stringify({state:'queued'})});return;
  }
  await route.fulfill({contentType:'application/json',body:JSON.stringify(generated?
   {state:'ready',installed:true,fingerprint:'demo',intervals:[[0,1]],warnings:[],completed:1,total:1}:
   {state:'missing',installed:true})});
 });
 await page.goto('/');
 await page.getByRole('button',{name:'Tạo bài học mới'}).first().click();
 await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'));
 await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click();
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.locator('.video-menu-row').filter({hasText:'Thuyết minh'}).click();
 await expect(page.getByRole('button',{name:'Tạo thuyết minh'})).toBeVisible();
 await page.getByRole('button',{name:'Tạo thuyết minh'}).click();
 await expect(page.getByRole('button',{name:'Thuyết minh: Tắt'})).toBeVisible({timeout:8000});
 await page.getByRole('button',{name:'Thuyết minh: Tắt'}).click();
 await expect(page.getByRole('button',{name:'Thuyết minh: Bật'})).toHaveAttribute('aria-pressed','true');
 await expect(page.getByText('Giọng diễn viên')).toBeVisible();
 await page.locator('#original-level').fill('0.5');
 await expect(page.locator('.narration-controls output')).toHaveText('50%');
 mkdirSync(resolve('visual-results'),{recursive:true});
 await page.locator('.player-panel').screenshot({path:resolve('visual-results/narration-menu.png')});
 await page.getByRole('button',{name:'Thuyết minh: Bật'}).click();
 await expect(page.getByRole('button',{name:'Thuyết minh: Tắt'})).toHaveAttribute('aria-pressed','false');
});
