import { mkdirSync } from 'node:fs';
import { test, expect } from '@playwright/test';
import { subtitleLines, subtitlePages } from '../src/subtitle-layout';

test('long Ruby subtitles paginate into at most two short lines', () => {
 const source='兄[あに]は大学[だいがく]で英語[えいご]を勉強[べんきょう]していますから英語[えいご]が上手[じょうず]です。皆[みな]さんこんにちは。';
 const lines=subtitleLines(source,13);
 expect(lines.length).toBeGreaterThan(2);
 expect(lines.map(line=>line.text).join('')).toBe(source);
 for (const line of lines) {
  expect(line.text).not.toMatch(/\[[^\]]*$/);
  expect([...line.text.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1')].length).toBeLessThanOrEqual(13);
 }
 for (let i=0;i<lines.length;i+=2) expect(lines.slice(i,i+2).length).toBeLessThanOrEqual(2);
});

test('balances a two-line cue without a one-character tail', () => {
 const source='兄[あに]は大学[だいがく]で英語[えいご]を勉強[べんきょう]していますから英語[えいご]が上手[じょうず]です。';
 const pages=subtitlePages(source,21);
 expect(pages.length).toBe(1);
 expect(pages[0].lines).toHaveLength(2);
 const lengths=pages[0].lines.map(line=>[...line.text.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1')].length);
 expect(Math.abs(lengths[0]-lengths[1])).toBeLessThanOrEqual(8);
 expect(Math.min(...lengths)).toBeGreaterThan(5);
});

test('karaoke keeps two registered layers and a dark caption panel', async ({page}) => {
 await page.goto('/');
 await page.getByRole('button',{name:/Một ngày ở Tokyo|Tokyo day|東京/}).first().click();
 const line=page.locator('.video-stage .karaoke-wrap').first();
 await expect(line).toBeVisible();
 await expect(page.locator('.video-stage .karaoke-wrap')).toHaveCount(1);
 await expect(line.locator('.karaoke-base')).toHaveCount(1);
 await expect(line.locator('.karaoke-active')).toHaveCount(1);
 const panel=page.locator('.video-stage .subtitle-overlay');
 const background=await panel.evaluate(el=>getComputedStyle(el).backgroundColor);
 expect(background).toMatch(/rgba?\(10, 13, 22/);
 mkdirSync('visual-results',{recursive:true});
 await page.screenshot({path:'visual-results/subtitle-player.png'});
});
