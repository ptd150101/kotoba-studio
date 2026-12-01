export type SubtitleLine={text:string;start:number;end:number};
export type SubtitlePage={lines:SubtitleLine[];start:number;end:number};
const atoms=(source:string)=>source.match(/[々〆〇ヶ一-龯]+\[[^\[\]]+\]|./gs)||[];
const plain=(atom:string)=>atom.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1');
const size=(atom:string)=>[...plain(atom)].length;
function chooseCut(parts:string[],begin:number,limit:number,remainingMin:number){
 const total=parts.slice(begin).reduce((n,p)=>n+size(p),0);
 let n=0,best=begin+1,score=-Infinity;
 for(let i=begin;i<parts.length;i++){
  n+=size(parts[i]);if(n>limit)break;
  if(/[。！？!?]$/.test(plain(parts[i]))&&i<parts.length-1)return i+1;
  const remaining=total-n;
  if(/[、，,]$/.test(plain(parts[i]))&&n>=8&&remaining>=5)return i+1;
  if(remaining>0&&remaining<remainingMin)continue;
  const ending=plain(parts[i]);
  const semantic=/[、，,]$/.test(ending)?8:/[はがをにでとへもねよ]$/.test(ending)?3:0;
  const value=semantic-Math.abs(n-Math.min(limit,total/2))*.4;
  if(n>=Math.min(remainingMin,limit/2)&&value>score){score=value;best=i+1}
 }
 return total<=limit?parts.length:best;
}
export function subtitlePages(source:string,lineLimit=21):SubtitlePage[]{
 const parts=atoms(source), pages:SubtitlePage[]=[];
 const minTail=Math.max(3,Math.floor(lineLimit*.25));
 let cursor=0,offset=0;
 while(cursor<parts.length){
  const stop=chooseCut(parts,cursor,lineLimit,minTail);
  const piece=parts.slice(cursor,stop);
  const total=piece.reduce((n,p)=>n+size(p),0);
  pages.push({lines:[{text:piece.join(''),start:offset,end:offset+total}],start:offset,end:offset+total});
  offset+=total;cursor=stop;
 }
 return pages.length?pages:[{lines:[{text:source,start:0,end:0}],start:0,end:0}];
}
export function subtitleLines(source:string,maxChars:number){return subtitlePages(source,maxChars).flatMap(page=>page.lines)}

/** Split an existing translation for display; the stored 1:1 segment is unchanged. */
export function translationPages(pages:SubtitlePage[],translation:string):string[]{
 if(pages.length<=1)return [translation];
 const words=translation.trim().match(/\S+/g)||[];
 if(!words.length)return pages.map(()=>'');
 const total=pages[pages.length-1].end||1;
 let cursor=0;
 return pages.map((page,index)=>{
  if(index===pages.length-1)return words.slice(cursor).join(' ');
  const remaining=pages.length-index-1;
  const min=Math.min(words.length,cursor+1),max=Math.max(min,words.length-remaining);
  const target=Math.max(min,Math.min(max,Math.round(words.length*page.end/total)));
  const punctuation=/[。！？!?]$/.test(page.lines[0].text)?/[.!?。！？]$/:/[、，,]$/.test(page.lines[0].text)?/[,;:]$/:null;
  const stops=punctuation?Array.from({length:Math.max(0,max-min+1)},(_,i)=>min+i).filter(i=>punctuation.test(words[i-1])):[];
  const cut=stops.length?stops.reduce((best,i)=>Math.abs(i-target)<Math.abs(best-target)?i:best):target;
  const part=words.slice(cursor,cut).join(' ');cursor=cut;
  return part;
 });
}
