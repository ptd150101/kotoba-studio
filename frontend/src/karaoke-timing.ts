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
