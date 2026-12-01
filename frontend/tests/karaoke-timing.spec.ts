import {test,expect} from '@playwright/test';
import {withLegacyOffsets,renderableTiming} from '../src/karaoke-timing';

test('legacy timing maps repeated text while retaining Ruby',()=>{
 const result=withLegacyOffsets('今日[きょう]は今日[きょう]。',[
  {text:'今日',start:0,end:.4},{text:'は',start:.4,end:.6},
  {text:'今日',start:.6,end:1},{text:'未知',start:1,end:1.2}]);
 expect(result.map(t=>t.char_start)).toEqual([0,2,3,undefined]);
 expect(result[3].status).toBe('unaligned');
});

test('failed and stale cues stay static; legacy offsets need valid content and bounds',()=>{
 const token={text:'今日',start:0,end:.4,char_start:0,char_end:2,status:'aligned'};
 for(const status of ['failed','stale','unaligned'])expect(renderableTiming('今日[きょう]。',0,1,status,[token])).toEqual([]);
 expect(renderableTiming('今日[きょう]。',0,1,'legacy',[{text:'今日',start:0,end:.4}])).toHaveLength(1);
 expect(renderableTiming('今日[きょう]。',0,1,'legacy',[{text:'学校',start:0,end:.4}])).toEqual([]);
 expect(renderableTiming('今日[きょう]。',0,1,'aligned',[{...token,end:Infinity}])).toEqual([]);
});
