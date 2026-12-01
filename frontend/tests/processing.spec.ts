import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';

const project={id:'p1',name:'Bài thử',duration:30,audio_streams:[{index:1,channels:2,language:'jpn',title:''}],audio_stream:1,channel:'mix',status:'ready',created_at:'',segments:[]};

test('success notice fades after upload and resets on another save',async({page})=>{
 await page.route('**/api/projects',route=>route.request().method()==='POST'?route.fulfill({json:project}):route.fulfill({json:[]}));
 await page.route('**/api/projects/p1/jobs',route=>route.fulfill({json:[]}));
 await page.route('**/api/projects/p1/audio',route=>route.fulfill({json:project}));
 await page.goto('/');
 await page.getByRole('button',{name:'Tạo bài học mới'}).first().click();
 await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'));
 await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click();
 await expect(page.getByRole('heading',{name:'Bài thử'})).toBeVisible();
 const save=page.getByRole('button',{name:'Lưu câu'}).first();
 await save.click();
 await expect(page.locator('.alert.success')).toContainText('Đã lưu');
 await expect(page.locator('.alert.success')).toHaveClass(/leaving/,{timeout:5000});
 await expect(page.locator('.alert.success')).toHaveCount(0);
 await save.click();
 await expect(page.locator('.alert.success')).toContainText('Đã lưu');
 await expect(page.locator('.alert.success')).toHaveCount(0,{timeout:5000});
});

test('audio selection error blocks AI processing',async({page})=>{
 let processCalls=0;
 await page.route('**/api/projects',r=>r.fulfill({json:[project]}));
 await page.route('**/api/projects/p1',r=>r.fulfill({json:project}));
 await page.route('**/api/projects/p1/jobs',r=>r.fulfill({json:[]}));
 await page.route('**/api/projects/p1/audio',r=>r.fulfill({status:422,json:{detail:'Invalid channel'}}));
 await page.route('**/api/projects/p1/process',r=>{processCalls++;return r.fulfill({status:202,json:{id:'unexpected'}})});
 await page.goto('/');
 await page.getByText('Bài thử').first().click();
 await page.getByRole('button',{name:'Tạo phụ đề bằng AI'}).click();
 await expect(page.getByText(/Invalid channel/).first()).toBeVisible();
 expect(processCalls).toBe(0);
});

test('processing state survives navigation and can be cancelled',async({page})=>{
 let cancelled=false;
 const running={id:'j1',state:'running',step:'asr',progress:55,completed:3,total:7,error:''};
 await page.route('**/api/projects',r=>r.fulfill({json:[project]}));
 await page.route('**/api/projects/p1',r=>r.fulfill({json:project}));
 await page.route('**/api/projects/p1/jobs',r=>r.fulfill({json:[running]}));
 await page.route('**/api/projects/p1/jobs/j1',r=>r.fulfill({json:running}));
 await page.route('**/api/projects/p1/jobs/j1/cancel',r=>{cancelled=true;return r.fulfill({json:{...running,state:'cancelling'}})});
 await page.goto('/');
 await page.getByText('Bài thử').first().click();
 await expect(page.getByRole('progressbar',{name:'Tiến độ xử lý'})).toBeVisible();
 await expect(page.getByText('Đang nhận dạng tiếng Nhật · 3/7')).toBeVisible();
 await page.getByRole('button',{name:'Hủy'}).click();
 expect(cancelled).toBe(true);
});
