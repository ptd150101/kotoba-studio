import { mkdirSync } from 'node:fs';
import { test, expect } from '@playwright/test';
import {resolve} from 'node:path';
import { subtitleLines, subtitlePages, translationPages } from '../src/subtitle-layout';

test('Vietnamese follows the active Japanese page without repeating the whole sentence',()=>{
 const pages=subtitlePages('いいな。じゃあ多分今日私[わたし]はお寿司[すし]を食[た]べます。',13);
 const translated=translationPages(pages,'Hay đấy. Vậy thì có lẽ hôm nay tôi sẽ ăn sushi.');
 expect(translated[0]).toBe('Hay đấy.');
 expect(translated.join(' ')).toBe('Hay đấy. Vậy thì có lẽ hôm nay tôi sẽ ăn sushi.');
 expect(translated.every(part=>part.length<55)).toBe(true);
});

test('seeking changes Japanese and Vietnamese together in an existing lesson',async({page})=>{
 const segment={id:'s1',start:0,end:4,japanese:'いいな。じゃあ多分今日私[わたし]はお寿司[すし]を食[た]べます。',
  vietnamese:'Hay đấy. Vậy thì có lẽ hôm nay tôi sẽ ăn sushi.',speaker:'',flagged:false,timing:[],alignment_status:'unaligned'};
 const project={id:'p1',name:'Bài cũ',duration:4,audio_streams:[{index:1,channels:2,language:'jpn',title:''}],audio_stream:1,channel:'mix',status:'ready',created_at:'',segments:[segment]};
 await page.route('**/api/projects',route=>route.fulfill({json:[project]}));
 await page.route('**/api/projects/p1',route=>route.fulfill({json:project}));
 await page.route('**/api/projects/p1/jobs',route=>route.fulfill({json:[]}));
 await page.goto('/');
 await page.getByRole('button',{name:'Bài học của tôi'}).click();
 await page.locator('.library-item').filter({hasText:'Bài cũ'}).click();
 await expect(page.locator('.jp-overlay')).toContainText('いいな。');
 await expect(page.locator('.vi-overlay')).toHaveText('Hay đấy.');
 const seek=page.getByRole('slider',{name:'Seek video'});
 await seek.focus();await seek.press('End');
 for(let i=0;i<5;i++)await seek.press('ArrowLeft');
 await expect(page.locator('.jp-overlay')).not.toContainText('いいな。');
 await expect(page.locator('.vi-overlay')).not.toContainText('Hay đấy.');
 await expect(page.locator('.vi-overlay')).toContainText('sushi.');
});

test('long Ruby subtitles paginate as one short line at a time', () => {
 const source='兄[あに]は大学[だいがく]で英語[えいご]を勉強[べんきょう]していますから英語[えいご]が上手[じょうず]です。皆[みな]さんこんにちは。';
 const lines=subtitleLines(source,13);
 expect(lines.length).toBeGreaterThan(2);
 expect(lines.map(line=>line.text).join('')).toBe(source);
 for (const line of lines) {
  expect(line.text).not.toMatch(/\[[^\]]*$/);
  expect([...line.text.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1')].length).toBeLessThanOrEqual(13);
 }
 expect(subtitlePages(source,13).every(page=>page.lines.length===1)).toBe(true);
});

test('punctuation ends a page and long sentences stay on one line', () => {
 const source='兄[あに]は大学[だいがく]で英語[えいご]を勉強[べんきょう]していますから英語[えいご]が上手[じょうず]です。';
 const pages=subtitlePages(source,21);
 expect(pages.length).toBeGreaterThan(1);
 expect(pages.every(page=>page.lines.length===1)).toBe(true);
 expect(pages.map(page=>page.lines[0].text).join('')).toBe(source);
 const sentences=subtitlePages('今日[きょう]です。明日[あした]も行[い]きます。',21);
 expect(sentences.map(page=>page.lines[0].text)).toEqual(['今日[きょう]です。','明日[あした]も行[い]きます。']);
 expect(subtitlePages('今日はとてもいい天気ですね、明日も出かけましょう。',21).map(page=>page.lines[0].text))
  .toEqual(['今日はとてもいい天気ですね、','明日も出かけましょう。']);
});

test('karaoke renders Ruby tokens and a dark caption panel', async ({page}) => {
 await page.goto('/');
 await page.getByRole('button',{name:/Một ngày ở Tokyo|Tokyo day|東京/}).first().click();
 const line=page.locator('.video-stage .karaoke-token-line').first();
 await expect(line).toBeVisible();
 await expect(page.locator('.video-stage .karaoke-token-line')).toHaveCount(1);
 await expect(line.locator('.karaoke-token ruby')).toHaveCount(2);
 const panel=page.locator('.video-stage .subtitle-overlay');
 const background=await panel.evaluate(el=>getComputedStyle(el).backgroundColor);
 expect(background).toMatch(/rgba?\(10, 13, 22/);
 mkdirSync('visual-results',{recursive:true});
 await page.screenshot({path:'visual-results/subtitle-player.png'});
});

test('selected dialogue does not remain on video during silence',async({page})=>{
 await page.goto('/');
 await page.getByRole('button',{name:'Tạo bài học mới'}).first().click();
 await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'));
 await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click();
 await page.getByRole('button',{name:'Thêm câu'}).last().click();
 await page.getByRole('textbox',{name:'Tiếng Nhật (Kanji[ふりがな])'}).fill('今日[きょう]です。');
 await page.getByRole('spinbutton',{name:'Kết thúc (giây)'}).fill('0.5');
 await page.getByRole('dialog').getByRole('button',{name:'Lưu câu'}).click();
 await page.locator('.segment-content').first().click();
 await expect(page.locator('.jp-overlay')).toContainText('今日');
 await page.getByRole('slider',{name:'Seek video'}).focus();
 await page.keyboard.press('End');
 await expect(page.locator('.jp-overlay')).toBeEmpty();
});


test('new upload starts at zero after seeking in another lesson',async({page})=>{
 test.setTimeout(60000);
 await page.goto('/');
 const upload=async()=>{
  await page.getByRole('button',{name:'Tạo bài học mới'}).first().click({timeout:5000});
  await page.locator('input[type=file]').setInputFiles(resolve('tests/fixtures/clip.mp4'),{timeout:5000});
  await page.getByRole('dialog').getByRole('button',{name:'Tải video lên'}).click({timeout:5000});
  await expect(page.getByRole('slider',{name:'Seek video'})).toBeVisible({timeout:5000});
 };
 await upload();
 const seek=page.getByRole('slider',{name:'Seek video'});
 await seek.focus();
 await page.keyboard.press('End');
 await expect(seek).not.toHaveValue('0');
 await page.getByRole('button',{name:'Tổng quan'}).click({timeout:5000});
 await upload();
 await expect(page.getByRole('slider',{name:'Seek video'})).toHaveValue('0');
});
