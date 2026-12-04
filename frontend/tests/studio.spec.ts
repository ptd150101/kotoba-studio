import {test,expect} from '@playwright/test';
import {resolve} from 'node:path';
import {mkdirSync} from 'node:fs';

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

test('sample lesson displays ruby without a review queue',async({page})=>{
 await page.goto('/');
 await page.getByRole('button',{name:'Xem bài học mẫu'}).click();
 await expect(page.getByRole('heading',{name:'Một ngày ở Tokyo'})).toBeVisible();
 await expect(page.locator('.segment ruby')).toHaveCount(7);
 await expect(page.getByRole('button',{name:'Cần xem lại'})).toHaveCount(0);
 await expect(page.locator('.segment ruby').filter({hasText:'近'})).toBeVisible();
});

test('player settings keep aligned rows and open the speed submenu',async({page})=>{
 await page.goto('/');
 await page.getByRole('button',{name:'Tạo bài học mới'}).first().click();
 await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'));
 await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click();
 await expect(page.getByRole('button',{name:'Fullscreen'})).toBeVisible();
 await page.getByRole('button',{name:'Video settings'}).click();
 await expect(page.locator('.video-menu-heading')).toHaveText('Cài đặt');
 await expect(page.locator('.video-menu-row')).toHaveCount(6);
 await expect(page.locator('.video-menu-row').first().locator('svg')).toHaveCount(2);
 const menuTop=await page.locator('.video-menu').evaluate(el=>el.getBoundingClientRect().top);
 const playerTop=await page.locator('.player-panel').evaluate(el=>el.getBoundingClientRect().top);
 expect(menuTop).toBeGreaterThanOrEqual(playerTop);
 mkdirSync(resolve('visual-results'),{recursive:true});
 await page.locator('.player-panel').screenshot({path:resolve('visual-results/player-settings.png')});
 await page.setViewportSize({width:390,height:844});
 expect(await page.locator('.video-menu').evaluate(el=>el.getBoundingClientRect().top)).toBeGreaterThanOrEqual(await page.locator('.player-panel').evaluate(el=>el.getBoundingClientRect().top));
 await page.locator('.video-menu-row').first().click({timeout:5000});
 await expect(page.locator('.menu-back')).toContainText('Tốc độ phát');
 const optionTextPositions=async()=>page.locator('.video-menu-option').evaluateAll(options=>options.map(option=>{
  const text=[...option.childNodes].find(node=>node.nodeType===Node.TEXT_NODE&&node.textContent?.trim());
  if(!text)throw Error('Option label missing');
  const range=document.createRange();range.selectNodeContents(text);
  return Math.round(range.getBoundingClientRect().left);
 }));
 const aligned=async()=>{const positions=await optionTextPositions();expect(Math.max(...positions)-Math.min(...positions)).toBeLessThanOrEqual(1)};
 await aligned();
 await page.locator('.menu-back').click();
 await page.locator('.video-menu-row').nth(1).click();
 await aligned();
 await page.getByRole('button',{name:'Song ngữ'}).click();
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.locator('.video-menu-row').nth(1).click();
 await aligned();
});

test('theater mode expands the player and puts transcript below without remounting video',async({page})=>{
 await page.setViewportSize({width:1440,height:900});
 await page.goto('/');
 await page.getByRole('button',{name:'Tạo bài học mới'}).first().click();
 await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'));
 await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click();
 await expect(page.getByRole('button',{name:'Video settings'})).toBeVisible();
 const normalWidth=(await page.locator('.player-panel').boundingBox())!.width;
 await page.locator('video').evaluate(el=>{(el as HTMLVideoElement).currentTime=1});
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.getByRole('button',{name:'Chế độ rạp'}).click();
 await expect(page.locator('.lesson-grid')).toHaveClass(/theater-layout/);
 expect((await page.locator('.player-panel').boundingBox())!.width).toBeGreaterThan(normalWidth*1.3);
 const player=(await page.locator('.player-panel').boundingBox())!;
 const transcript=(await page.locator('.transcript-panel').boundingBox())!;
 expect(transcript.y).toBeGreaterThanOrEqual(player.y+player.height);
 expect(await page.locator('video').evaluate(el=>(el as HTMLVideoElement).currentTime)).toBeCloseTo(1,0);
 mkdirSync(resolve('visual-results'),{recursive:true});
 await page.locator('.lesson-grid').screenshot({path:resolve('visual-results/theater-desktop.png')});
 await page.getByRole('button',{name:'Video settings'}).click();
 await expect(page.getByRole('button',{name:'Chế độ rạp'})).toHaveAttribute('aria-pressed','true');
 await page.getByRole('button',{name:'Chế độ rạp'}).click();
 await expect(page.locator('.lesson-grid')).not.toHaveClass(/theater-layout/);
 await page.setViewportSize({width:390,height:844});
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.getByRole('button',{name:'Chế độ rạp'}).click();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
 await page.locator('.player-panel').screenshot({path:resolve('visual-results/theater-mobile.png')});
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
 await page.getByRole('dialog').getByRole('button',{name:'Lưu câu'}).click();
 await expect(page.locator('.segment ruby')).toHaveCount(2);
 await page.getByRole('button',{name:'Xuất bài học'}).click();
 await expect(page.getByRole('link',{name:'Thẻ Anki CSV'})).toHaveAttribute('href',/export\/csv$/);
 await expect(page.getByRole('button',{name:'Cần xem lại'})).toHaveCount(0);
});

test('translated copy keeps the home sections in place',async({page})=>{
 await page.goto('/');
 for(const size of [{width:1366,height:850},{width:390,height:844},{width:320,height:640}]){
  await page.setViewportSize(size);
  const rects=[];const diagnostics=[];
  for(const [locale,name] of [['vi','Tiếng Việt'],['en','English'],['ja','日本語']]){
   await page.getByRole('combobox',{name:/Ngôn ngữ|Language|言語/}).click();
   await page.getByRole('option',{name}).click();
   rects.push(await page.locator('.recent-section').evaluate(el=>Math.round(el.getBoundingClientRect().top)));
   diagnostics.push({locale,heights:await page.locator('.hero,.hero-copy,.flow-section .section-heading,.step-card').evaluateAll(els=>els.map(el=>({className:el.className,height:Math.round(el.getBoundingClientRect().height)})))});
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),`${size.width}px ${locale}`).toBe(true);
  }
  expect(Math.max(...rects)-Math.min(...rects),`${size.width}px layout shifted: ${JSON.stringify(diagnostics)}`).toBeLessThanOrEqual(2);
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
 await page.getByRole('button',{name:/Tốc độ phát/}).click({timeout:5000});
 const speedMenu=page.locator('.video-menu');
 const menuBox=await speedMenu.boundingBox();
 await page.locator('#playback-speed').fill('1.35');
 await expect(page.locator('#playback-speed-value')).toHaveText('1.35×');
 expect(await page.locator('video').evaluate(el=>(el as HTMLVideoElement).playbackRate)).toBe(1.35);
 await page.locator('#playback-speed').press('ArrowRight');
 await expect(page.locator('#playback-speed-value')).toHaveText('1.4×');
 expect(await page.locator('video').evaluate(el=>(el as HTMLVideoElement).playbackRate)).toBe(1.4);
 expect(await speedMenu.boundingBox()).toEqual(menuBox);
 mkdirSync(resolve('visual-results'),{recursive:true});
 await speedMenu.screenshot({path:resolve('visual-results/player-speed-slider.png')});
 await page.getByRole('button',{name:'1.5×'}).click();
 expect(await page.locator('video').evaluate(el=>(el as HTMLVideoElement).playbackRate)).toBe(1.5);
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.getByRole('button',{name:/Cỡ phụ đề/}).click();
 await page.locator('#subtitle-size').fill('140');
 await expect(page.locator('#subtitle-size-value')).toHaveText('140%');
 await expect(page.locator('.player-shell')).toHaveCSS('--subtitle-scale','1.4');
 expect(await page.evaluate(()=>localStorage.getItem('kotoba-subtitle-size'))).toBe('140');
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.getByRole('button',{name:/Cỡ phụ đề/}).click();
 await expect(page.locator('#subtitle-size')).toHaveValue('140');
 await page.getByRole('button',{name:'Video settings'}).click();
 await page.getByRole('button',{name:'Fullscreen'}).click();
 await expect(page.getByRole('button',{name:'Exit fullscreen'})).toBeVisible();
 await page.getByRole('button',{name:'Exit fullscreen'}).click();
 await expect(page.getByRole('button',{name:'Fullscreen'})).toBeVisible();
});

test('home reports a failed lesson load and retries without a false empty state',async({page})=>{
 let requests=0;
 await page.route('**/api/projects',route=>{
  requests++;
  return route.fulfill({status:requests===1?503:200,contentType:'application/json',body:requests===1?'{"detail":"Offline"}':'[]'});
 });
 await page.goto('/');
 await expect(page.getByRole('alert')).toContainText('Không tải được dữ liệu');
 await page.getByRole('button',{name:'Thử lại'}).click();
 await expect(page.getByRole('alert')).toHaveCount(0);
 await expect(page.getByRole('heading',{name:'Bài học gần đây'})).toBeVisible();
 await expect(page.locator('.hero-example ruby')).toHaveCount(2);
 await expect(page.locator('.flow-section')).toHaveCount(0);
 await page.getByRole('button',{name:'Kotoba Studio — Home'}).focus();
 await page.keyboard.press('Enter');
 await expect(page.getByRole('heading',{name:'Học tiếng Nhật ngay trên video của bạn.'})).toBeVisible();
});


test('home keeps lesson actions readable on mobile, desktop and dark mode',async({page})=>{
 mkdirSync('visual-results',{recursive:true});
 for(const width of [375,1280])for(const theme of ['light','dark'] as const){
  await page.setViewportSize({width,height:850});
  await page.goto('/');
  if(await page.locator('html').getAttribute('data-theme')!==theme)await page.getByRole('button',{name:'Giao diện'}).click();
  await expect(page.getByRole('button',{name:'Tạo bài học mới'}).first()).toBeVisible();
  await expect(page.getByRole('heading',{name:'Bài học gần đây'})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
  await page.screenshot({path:`visual-results/unslop-home-${width}-${theme}.png`,fullPage:true});
 }
 // A 640 CSS-pixel viewport represents a 1280px display at 200% browser zoom.
 await page.setViewportSize({width:640,height:425});
 await expect(page.getByRole('button',{name:'Tạo bài học mới'}).first()).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
});
