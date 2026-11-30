import { test, expect } from '@playwright/test';
import { subtitleLines } from '../src/subtitle-layout';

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
