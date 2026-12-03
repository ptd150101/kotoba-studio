export type KaraokeTiming={start:number;end:number;text:string;char_start?:number;char_end?:number;status?:string};

/** Restore character offsets from pre-migration lesson JSON without changing stored data. */
export function withLegacyOffsets(japanese:string,timing:KaraokeTiming[]):KaraokeTiming[]{
 const plain=japanese.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1');
 let cursor=0;
 return timing.map(token=>{
  if(token.char_start!==undefined&&token.char_end!==undefined){cursor=Math.max(cursor,token.char_end);return token}
  if(token.status==='unaligned')return token;
  const at=plain.indexOf(token.text,cursor);
  if(at<0)return {...token,status:'unaligned'};
  cursor=at+token.text.length;
  return {...token,char_start:at,char_end:cursor,status:'aligned'};
 });
}

export function renderableTiming(japanese:string,start:number,end:number,timing:KaraokeTiming[],status?:string):KaraokeTiming[]{
 if(status==='failed'||status==='stale'||status==='unaligned')return [];
 const plain=japanese.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1');
 const mapped=withLegacyOffsets(japanese,timing);
 let previous=start-.1,cursor=0;
 for(const token of mapped){
  if(!Number.isFinite(token.start)||!Number.isFinite(token.end)||token.start<start-.1||token.end>end+.1||token.end<=token.start||token.start<previous-.01)return [];
  previous=token.start;
  if(token.status==='unaligned')continue;
  if(!Number.isInteger(token.char_start)||!Number.isInteger(token.char_end)||token.char_start!<cursor||token.char_end!<=token.char_start!||token.char_end!>plain.length)return [];
  if(token.status==='aligned'&&plain.slice(token.char_start,token.char_end).normalize('NFKC').replace(/[\p{P}\s]/gu,'')!==token.text.normalize('NFKC').replace(/[\p{P}\s]/gu,''))return [];
  cursor=token.char_end!;
 }
 return mapped.filter(t=>(t.status==='aligned'||t.status==='partial')&&
  plain.slice(t.char_start!,t.char_end!).normalize('NFKC').replace(/[\p{P}\s]/gu,'')===t.text.normalize('NFKC').replace(/[\p{P}\s]/gu,''));
}

/** Display-only grouping: untimed particles and punctuation follow the preceding word. */
export function displayTimingForRange(timing:KaraokeTiming[],start:number,end:number,blocked:KaraokeTiming[]=[]):KaraokeTiming[]{
 const overlapping=timing.filter(t=>t.char_start!==undefined&&t.char_end!==undefined&&t.char_start<end&&t.char_end>start);
 if(overlapping.length)return overlapping;
 // An invalid alignment occupies text; it must not inherit a neighbor's timing.
 if(blocked.some(t=>t.char_start!==undefined&&t.char_end!==undefined&&t.char_start<end&&t.char_end>start))return [];
 const preceding=[...timing].reverse().find(t=>t.char_end!==undefined&&t.char_end<=start);
 return preceding?[preceding]:timing.filter(t=>t.char_start!==undefined&&t.char_start>=end).slice(0,1);
}
