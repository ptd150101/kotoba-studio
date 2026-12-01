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
