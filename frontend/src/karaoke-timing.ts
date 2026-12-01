export type KaraokeTiming={start:number;end:number;text:string;char_start?:number;char_end?:number;status?:string};

const plainText=(japanese:string)=>japanese.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1');
const normalized=(text:string)=>text.normalize('NFKC').replace(/[。、！？!?，, .\n「」『』（）()【】〈〉《》・：；…—〜～\s]/g,'');

/** Only validated token spans can drive web karaoke, including migrated lessons. */
export function renderableTiming(japanese:string,start:number,end:number,status:string|undefined,timing:KaraokeTiming[]):KaraokeTiming[]{
 if(status==='failed'||status==='stale'||status==='unaligned')return [];
 const tokens=status==='legacy'||status===undefined?withLegacyOffsets(japanese,timing):timing;
 const plain=plainText(japanese);
 let lastStart=start,lastChar=0;
 return tokens.filter(token=>{
  if(!Number.isFinite(token.start)||!Number.isFinite(token.end)||token.start<start-.1||token.end>end+.1||token.end<=token.start||token.start<lastStart-.01)return false;
  lastStart=token.start;
  if(token.status!=='aligned'&&token.status!=='partial')return false;
  const a=token.char_start,b=token.char_end;
  if(!Number.isInteger(a)||!Number.isInteger(b)||a!<lastChar||b!<=a!||b!>plain.length)return false;
  const expected=normalized(plain.slice(a,b));
  if(!expected||expected!==normalized(token.text))return false;
  lastChar=b!;
  return true;
 });
}

/** Restore character offsets from pre-migration lesson JSON without changing stored data. */
export function withLegacyOffsets(japanese:string,timing:KaraokeTiming[]):KaraokeTiming[]{
 const plain=plainText(japanese);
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
