import {test,expect} from '@playwright/test';
import {mkdirSync} from 'node:fs';

test('language popup is anchored below the same trigger in every locale', async ({page}) => {
 mkdirSync('visual-results', {recursive:true});
 await page.goto('/');
 for(const size of [{name:'desktop',width:1366,height:850},{name:'mobile',width:390,height:844}]){
  await page.setViewportSize({width:size.width,height:size.height});
  for(const theme of ['light','dark']){
   if(await page.locator('html').getAttribute('data-theme')!==theme)
    await page.getByRole('button',{name:/Giao diện|Appearance|表示/}).click();
   const placements:number[]=[];
   for(const [code,label] of [['vi','Tiếng Việt'],['en','English'],['ja','日本語']] as const){
    const trigger=page.getByRole('combobox',{name:/Ngôn ngữ|Language|言語/});
    await trigger.click();
    const anchor=await trigger.boundingBox();
    const menu=await page.getByRole('listbox').boundingBox();
    expect(anchor).not.toBeNull();
    expect(menu).not.toBeNull();
    placements.push(Math.round(menu!.y-anchor!.y-anchor!.height));
    await page.screenshot({path:`visual-results/${size.name}-${theme}-${code}.png`});
    await page.getByRole('option',{name:label}).click();
   }
   expect(Math.max(...placements)-Math.min(...placements)).toBeLessThanOrEqual(2);
   expect(Math.min(...placements)).toBeGreaterThanOrEqual(-2);
  }
 }
});
