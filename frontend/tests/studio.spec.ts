import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';

test('locales and themes stay readable without horizontal overflow',async({page})=>{
 await page.goto('/');
 for(const size of [{width:1366,height:850},{width:390,height:844},{width:320,height:640}]){
  await page.setViewportSize(size);
  const triggerWidths:number[]=[];
  for(const lang of ['en','ja','vi']){
   await page.getByRole('combobox',{name:/Ngôn ngữ|Language|言語/}).click();
   await page.getByRole('option',{name:({en:'English',ja:'日本語',vi:'Tiếng Việt'} as Record<string,string>)[lang]}).click();
   await expect(page.getByRole('heading',{level:1})).toBeVisible();
   triggerWidths.push(await page.getByRole('combobox',{name:/Ngôn ngữ|Language|言語/}).evaluate(el=>el.getBoundingClientRect().width));
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);
   expect(overflow,`${size.width}px locale ${lang}`).toBe(false);
  }
  expect(new Set(triggerWidths).size).toBe(1);
 }
 await page.getByRole('button',{name:'Giao diện'}).click();
 await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
 await page.reload();
 await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
 await expect(page.getByRole('combobox',{name:'Ngôn ngữ'})).toContainText('Tiếng Việt');
 await page.getByRole('combobox',{name:'Ngôn ngữ'}).click();
 await expect(page.getByRole('listbox')).toBeVisible();
 await page.keyboard.press('Escape');
 await expect(page.getByRole('listbox')).toBeHidden();
});

test('sample lesson displays separate ruby and review state',async({page})=>{
 await page.goto('/');
 await page.getByRole('button',{name:'Xem bài học mẫu'}).click();
 await expect(page.getByRole('heading',{name:'Một ngày ở Tokyo'})).toBeVisible();
 await expect(page.locator('.segment ruby')).toHaveCount(7);
 await expect(page.locator('.review-pill')).toHaveCount(1);
 await page.getByRole('button',{name:'Cần xem lại'}).click();
 await expect(page.getByText('近', {exact:true})).toBeVisible();
});

test('upload video, select audio, edit transcript and export',async({page})=>{
 await page.goto('/');
 await page.getByRole('button',{name:'Tạo bài học mới'}).first().click();
 await expect(page.getByRole('dialog')).toBeVisible();
 await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'));
 await page.getByRole('textbox',{name:'Tên bài học'}).fill('Bài kiểm thử');
 await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click();
 await expect(page.getByRole('heading',{name:'Bài kiểm thử'})).toBeVisible();
 await expect(page.getByText('Chưa có câu thoại nào')).toBeVisible();
 await page.getByRole('combobox',{name:'Kiểu phụ đề'}).click();
 await page.getByRole('option',{name:'Sát lời nói'}).click();
 await expect(page.getByRole('combobox',{name:'Kiểu phụ đề'})).toContainText('Sát lời nói');
 await page.getByRole('button',{name:'Thêm câu'}).last().click();
 await page.getByRole('textbox',{name:'Tiếng Nhật (Kanji[ふりがな])'}).fill('今日[きょう]はいい天気[てんき]です。');
 await page.getByRole('textbox',{name:'Tiếng Việt'}).fill('Hôm nay trời đẹp.');
 await page.getByRole('checkbox',{name:'Cần xem lại'}).check();
 await page.getByRole('button',{name:'Lưu câu'}).click();
 await expect(page.locator('.segment ruby')).toHaveCount(2);
 await expect(page.locator('.review-pill')).toHaveCount(1);
 await page.getByRole('button',{name:'Xuất bài học'}).click();
 await expect(page.getByRole('link',{name:'Thẻ Anki CSV'})).toHaveAttribute('href',/export\/csv$/);
 await page.getByRole('button',{name:'Cần xem lại'}).click();
 await expect(page.getByRole('heading',{name:'Các câu cần xem lại'})).toBeVisible();
});

test('translated copy keeps the home sections in place',async({page})=>{
 await page.goto('/');
 for(const size of [{width:1366,height:850},{width:390,height:844},{width:320,height:640}]){
  await page.setViewportSize(size);
  const rects=[];
  for(const [locale,name] of [['vi','Tiếng Việt'],['en','English'],['ja','日本語']]){
   await page.getByRole('combobox',{name:/Ngôn ngữ|Language|言語/}).click();
   await page.getByRole('option',{name}).click();
   rects.push(await page.locator('.recent-section').evaluate(el=>Math.round(el.getBoundingClientRect().top)));
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`${size.width}px ${locale}`).toBe(true);
  }
  expect(Math.max(...rects)-Math.min(...rects),`${size.width}px layout shifted`).toBeLessThanOrEqual(2);
 }
});

test('language menu stays below the trigger for every selected language',async({page})=>{
 await page.goto('/');
 for(const viewport of [{width:1366,height:850},{width:390,height:844}]){
  await page.setViewportSize(viewport);
  for(const theme of ['light','dark']){
   const currentTheme=await page.locator('html').getAttribute('data-theme');
   if(currentTheme!==theme)await page.getByRole('button',{name:/Giao diện|Appearance|表示/}).click();
   const offsets:number[]=[];
   for(const name of ['Tiếng Việt','English','日本語']){
    const trigger=page.getByRole('combobox',{name:/Ngôn ngữ|Language|言語/});
    await trigger.click();
    const anchor=await trigger.boundingBox();
    const menu=await page.getByRole('listbox').boundingBox();
    expect(anchor).not.toBeNull();
    expect(menu).not.toBeNull();
    offsets.push(Math.round(menu!.y-anchor!.y-anchor!.height));
    await page.getByRole('option',{name}).click();
   }
   expect(Math.max(...offsets)-Math.min(...offsets)).toBeLessThanOrEqual(2);
   expect(Math.min(...offsets)).toBeGreaterThanOrEqual(-2);
  }
 }
});

test('provider choices persist and player controls work',async({page})=>{
 await page.goto('/');
 await page.getByRole('button',{name:'Cài đặt',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Cài đặt xử lý'})).toBeVisible();
 await expect(page.getByRole('heading',{name:'Phát hiện lời nói'})).toBeVisible();
 await page.getByRole('combobox',{name:'Phát hiện lời nói'}).click();
 await page.getByRole('option',{name:'Silero VAD'}).click();
 await page.getByRole('combobox',{name:'Dịch sang tiếng Việt'}).click();
 await page.getByRole('option',{name:'Không dịch'}).click();
 await page.reload();
 await page.getByRole('button',{name:'Cài đặt',exact:true}).click();
 await expect(page.getByRole('combobox',{name:'Phát hiện lời nói'})).toContainText('Silero VAD');
 await expect(page.getByRole('combobox',{name:'Dịch sang tiếng Việt'})).toContainText('Không dịch');
 await page.getByRole('button',{name:'Tổng quan'}).click();
 await page.getByRole('button',{name:'Tạo bài học mới'}).first().click();
 await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'));
 await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click();
 await expect(page.getByRole('button',{name:'Fullscreen'})).toBeVisible();
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.getByRole('button',{name:/Tốc độ phát/}).click();
 await page.getByRole('button',{name:'1.5×'}).click();
 expect(await page.locator('video').evaluate(el=>(el as HTMLVideoElement).playbackRate)).toBe(1.5);
 await page.getByRole('button',{name:'Fullscreen'}).click();
 await expect(page.getByRole('button',{name:'Exit fullscreen'})).toBeVisible();
 await page.getByRole('button',{name:'Exit fullscreen'}).click();
 await expect(page.getByRole('button',{name:'Fullscreen'})).toBeVisible();
});
