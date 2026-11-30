import {test,expect} from '@playwright/test';
import {mkdirSync} from 'node:fs';

test('delete confirmation uses Astryx alert and keeps the lesson until confirmed',async ({page})=>{
 await page.route('**/api/projects',route=>route.fulfill({json:[{id:'lesson-1',name:'Hội thoại gia đình',duration:120,audio_streams:[],audio_stream:0,channel:'mix',status:'ready',created_at:'2026-11-30'}]}));
 await page.route('**/api/projects/lesson-1',route=>route.request().method()==='DELETE'?route.fulfill({status:202,json:{project_id:'lesson-1',state:'pending'}}):route.continue());
 await page.route('**/api/deletions/lesson-1',route=>route.fulfill({json:{project_id:'lesson-1',state:'done',error:''}}));
 await page.goto('/');
 await page.getByRole('button',{name:'Bài học của tôi'}).first().click();
 if(await page.locator('html').getAttribute('data-theme')!=='dark')await page.locator('button.theme-btn').click();
 await page.getByRole('button',{name:'Xóa bài học Hội thoại gia đình'}).click();
 const alert=page.getByRole('alertdialog');
 await expect(alert).toBeVisible();
 await expect(alert.getByRole('heading',{name:'Xóa bài học?'})).toBeVisible();
 await expect(alert.getByText(/Hội thoại gia đình/)).toBeVisible();
 await expect(alert.getByRole('button',{name:'Hủy'})).toBeFocused();
 mkdirSync('visual-results',{recursive:true});
 await page.screenshot({path:'visual-results/delete-dialog-dark.png'});
 await page.keyboard.press('Escape');
 await expect(alert).toBeHidden();
 await expect(page.getByText('Hội thoại gia đình')).toBeVisible();
 await page.getByRole('button',{name:'Xóa bài học Hội thoại gia đình'}).click();
 await alert.getByRole('button',{name:'Xóa bài học'}).click();
 await expect(alert).toBeHidden();
 await expect(page.getByText('Hội thoại gia đình')).toHaveCount(0);
});
