import {test,expect} from '@playwright/test';
import {withLegacyOffsets,renderableTiming,displayTimingForRange} from '../src/karaoke-timing';

test('untimed particle and punctuation follow a word without inventing timing',()=>{
 const tokens=[{text:'寿司',start:1,end:1.5,char_start:0,char_end:2,status:'aligned'},
  {text:'食べます',start:1.8,end:2.4,char_start:3,char_end:7,status:'aligned'}];
 expect(displayTimingForRange(tokens,2,3)).toEqual([tokens[0]]); // を
 expect(displayTimingForRange(tokens,7,8)).toEqual([tokens[1]]); // 。
 expect(displayTimingForRange(tokens,3,4)).toEqual([tokens[1]]);
 expect(displayTimingForRange(tokens,0,1)).toEqual([tokens[0]]); // 「
 expect(displayTimingForRange([],2,3)).toEqual([]);
});

test('player colors an untimed を and final punctuation with nearby words',async({page})=>{
 const segment={id:'s1',start:0,end:2,japanese:'寿司[すし]を食[た]べます。',vietnamese:'Ăn sushi.',speaker:'',
  alignment_status:'partial',timing:[{text:'寿司',start:.1,end:.5,char_start:0,char_end:2,status:'aligned'},
   {text:'食べます',start:.8,end:1.4,char_start:3,char_end:7,status:'aligned'}]};
 const project={id:'p1',name:'Karaoke',duration:2,audio_streams:[{index:1,channels:2,language:'jpn',title:''}],audio_stream:1,channel:'mix',status:'ready',created_at:'',segments:[segment]};
 await page.route('**/api/projects',route=>route.fulfill({json:[project]}));
 await page.route('**/api/projects/p1',route=>route.fulfill({json:project}));
 await page.route('**/api/projects/p1/jobs',route=>route.fulfill({json:[]}));
 await page.goto('/');
 await page.getByRole('button',{name:'Bài học của tôi'}).click();
 await page.locator('.library-item').filter({hasText:'Karaoke'}).click();
 await expect(page.getByRole('slider',{name:'Seek video'})).toBeVisible();
 const particle=page.locator('.jp-overlay .karaoke-token').filter({hasText:'を'});
 const punctuation=page.locator('.jp-overlay .karaoke-token').filter({hasText:'。'});
 const seek=page.locator('input.player-progress');
 await seek.focus();
 await seek.press('Home');
 for(let i=0;i<3;i++)await seek.press('ArrowRight');
 await expect(particle).toHaveClass(/active/);
 await seek.press('End');
 for(let i=0;i<4;i++)await seek.press('ArrowLeft');
 await expect(particle).toHaveClass(/completed/);
 await expect(punctuation).toHaveClass(/completed/);
});

test('partial mismatched token stays static while valid token highlights',()=>{
 const timing=[{text:'今日',start:0,end:.3,char_start:0,char_end:2,status:'aligned'},
  {text:'学交します',start:.4,end:.7,char_start:2,char_end:7,status:'partial'}];
 expect(renderableTiming('今日学校します',0,1,timing,'partial').map(t=>t.text)).toEqual(['今日']);
 const valid=renderableTiming('今日学校します',0,1,timing,'partial');
 expect(displayTimingForRange(valid,2,4,timing.filter(t=>!valid.includes(t)))).toEqual([]);
});

test('legacy timing maps repeated text while retaining Ruby',()=>{
 const result=withLegacyOffsets('今日[きょう]は今日[きょう]。',[
  {text:'今日',start:0,end:.4},{text:'は',start:.4,end:.6},
  {text:'今日',start:.6,end:1},{text:'未知',start:1,end:1.2}]);
 expect(result.map(t=>t.char_start)).toEqual([0,2,3,undefined]);
 expect(result[3].status).toBe('unaligned');
});

test('failed, stale and invalid timing never render',()=>{
 const tokens=[{text:'今日',start:0,end:.5,char_start:0,char_end:2,status:'aligned'}];
 expect(renderableTiming('今日',0,1,tokens,'failed')).toEqual([]);
 expect(renderableTiming('今日',0,1,tokens,'stale')).toEqual([]);
 expect(renderableTiming('今日',0,1,tokens,'aligned')).toEqual(tokens);
 expect(renderableTiming('今日',0,1,[{...tokens[0],end:Infinity}],'aligned')).toEqual([]);
});
