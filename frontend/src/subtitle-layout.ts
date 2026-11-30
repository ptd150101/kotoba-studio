export type SubtitleLine={text:string;start:number;end:number};
export type SubtitlePage={lines:SubtitleLine[];start:number;end:number};
const atoms=(source:string)=>source.match(/[々〆〇ヶ一-龯]+\[[^\[\]]+\]|./gs)||[];
const plain=(atom:string)=>atom.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1');
const size=(atom:string)=>[...plain(atom)].length;
function chooseCut(parts:string[],begin:number,limit:number,remainingMin:number){
 const total=parts.slice(begin).reduce((n,p)=>n+size(p),0);
 if(total<=limit)return parts.length;
 let n=0,best=begin+1,score=-Infinity;
 for(let i=begin;i<parts.length;i++){
  n+=size(parts[i]);if(n>limit)break;
  const remaining=total-n;
  if(remaining>0&&remaining<remainingMin)continue;
  const ending=plain(parts[i]);
  const semantic=/[。！？!?]$/.test(ending)?20:/[、，,]$/.test(ending)?8:/[はがをにでとへもねよ。]$/.test(ending)?3:0;
  const value=semantic-Math.abs(n-Math.min(limit,total/2))*.4;
  if(n>=Math.min(remainingMin,limit/2)&&value>score){score=value;best=i+1}
 }
 return best;
}
export function subtitlePages(source:string,lineLimit=21):SubtitlePage[]{
 const parts=atoms(source), pages:SubtitlePage[]=[];
 const cueLimit=lineLimit*2, minTail=Math.max(5,Math.floor(lineLimit*.35));
 let cursor=0,offset=0;
 while(cursor<parts.length){
  const stop=chooseCut(parts,cursor,cueLimit,minTail);
  const piece=parts.slice(cursor,stop);
  const total=piece.reduce((n,p)=>n+size(p),0);
  const lines:SubtitleLine[]=[];
  if(total<=lineLimit){lines.push({text:piece.join(''),start:offset,end:offset+total})}
  else{
   let count=0,cut=1,best=Infinity;
   for(let i=0;i<piece.length-1;i++){
    count+=size(piece[i]);
    if(count>lineLimit||total-count>lineLimit)continue;
    const semantic=/[。！？，、!?]$/.test(plain(piece[i]))?3:0;
    const cost=Math.abs(total-2*count)-semantic;
    if(cost<best){best=cost;cut=i+1}
   }
   const first=piece.slice(0,cut).join('');
   const firstSize=piece.slice(0,cut).reduce((n,p)=>n+size(p),0);
   lines.push({text:first,start:offset,end:offset+firstSize});
   lines.push({text:piece.slice(cut).join(''),start:offset+firstSize,end:offset+total});
  }
  pages.push({lines,start:offset,end:offset+total});
  offset+=total;cursor=stop;
 }
 return pages.length?pages:[{lines:[{text:source,start:0,end:0}],start:0,end:0}];
}
export function subtitleLines(source:string,maxChars:number){return subtitlePages(source,maxChars).flatMap(page=>page.lines)}
