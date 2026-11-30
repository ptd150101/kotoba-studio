export function subtitleLines(source:string, maxChars:number){
 const atoms=source.match(/[々〆〇ヶ一-龯]+\[[^\[\]]+\]|./gs)||[];
 const lines:{text:string;start:number;end:number}[]=[];
 let line='';let length=0;let offset=0;
 for(const atom of atoms){
  const clean=atom.replace(/([々〆〇ヶ一-龯]+)\[[^\[\]]+\]/g,'$1');
  const size=[...clean].length;
  if(line&&length+size>maxChars){lines.push({text:line,start:offset-length,end:offset});line='';length=0}
  line+=atom;length+=size;offset+=size;
  if(/[。！？!?]$/.test(clean)&&length>=maxChars/2){lines.push({text:line,start:offset-length,end:offset});line='';length=0}
 }
 if(line)lines.push({text:line,start:offset-length,end:offset});
 return lines.length?lines:[{text:source,start:0,end:0}];
}
