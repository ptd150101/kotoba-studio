import {test,expect} from '@playwright/test';
import {withLegacyOffsets,renderableTiming} from '../src/karaoke-timing';

test('partial mismatched token stays static while valid token highlights',()=>{
 const timing=[{text:'今日',start:0,end:.3,char_start:0,char_end:2,status:'aligned'},
  {text:'学交します',start:.4,end:.7,char_start:2,char_end:7,status:'partial'}];
 expect(renderableTiming('今日学校します',0,1,timing,'partial').map(t=>t.text)).toEqual(['今日']);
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
