import {useEffect,useRef,useState} from 'react';

type Status={state:string;step?:string;completed?:number;total?:number;error?:string;installed:boolean;fingerprint?:string;intervals?:[number,number][];warnings?:string[]};
const initial:Status={state:'missing',installed:false};

export function useNarration(projectId:string,revision:string,video:React.RefObject<HTMLVideoElement|null>,volume:number,muted:boolean){
 const audio=useRef<HTMLAudioElement|null>(null);
 const background=useRef<HTMLAudioElement|null>(null);
 const dialogue=useRef<HTMLAudioElement|null>(null);
 const [status,setStatus]=useState<Status>(initial);
 const [enabled,setEnabled]=useState(false);
 const [originalLevel,setOriginalLevel]=useState(.3);
 const [error,setError]=useState('');
 useEffect(()=>{setEnabled(false);setStatus(initial)},[revision]);
 useEffect(()=>{
  let live=true;
  const refresh=async()=>{
   try{const response=await fetch(`/api/projects/${projectId}/narration`);if(!response.ok)throw Error('Narration status unavailable');const data=await response.json();if(live)setStatus(old=>JSON.stringify(old)===JSON.stringify(data)?old:data)}catch(e){if(live)setError((e as Error).message)}
  };
  void refresh();const timer=setInterval(()=>{void refresh()},['running','queued','cancelling'].includes(status.state)?1200:5000);
  return()=>{live=false;clearInterval(timer)};
 },[projectId,revision,status.state]);
 useEffect(()=>{
  if(!audio.current)audio.current=new Audio();
  if(!background.current)background.current=new Audio();
  if(!dialogue.current)dialogue.current=new Audio();
  const tracks=[audio.current,background.current,dialogue.current];
  tracks.forEach(track=>track.pause());setEnabled(false);
  return()=>{tracks.forEach(track=>{track.pause();track.removeAttribute('src');track.load()})};
 },[projectId]);
 useEffect(()=>{
  const el=video.current,voice=audio.current,bed=background.current,speech=dialogue.current;
  if(!el||!voice||!bed||!speech)return;
  const tracks=[voice,bed,speech];
  if(status.state==='ready'&&status.fingerprint){
   const sources=[`/api/projects/${projectId}/narration/audio?v=${status.fingerprint}`,
    `/api/projects/${projectId}/narration/stems/background?v=${status.fingerprint}`,
    `/api/projects/${projectId}/narration/stems/dialogue?v=${status.fingerprint}`];
   tracks.forEach((track,index)=>{if(!track.src.endsWith(sources[index])){track.src=sources[index];track.load()}});
  }else{tracks.forEach(track=>track.pause());setEnabled(false)}
  const sync=()=>{
   tracks.forEach(track=>{track.playbackRate=el.playbackRate});
   const stemsReady=status.state==='ready'&&tracks.every(track=>track.readyState>=2);
   el.muted=muted||(enabled&&stemsReady);
   el.volume=volume;
   voice.volume=muted?0:volume;
   const voiced=enabled&&status.intervals?.some(([start,end])=>el.currentTime>=start&&el.currentTime<end);
   bed.volume=muted?0:volume;
   speech.volume=muted?0:volume*(voiced?originalLevel:1);
   if(!enabled||!stemsReady||el.paused||el.seeking||el.readyState<2){
    tracks.forEach(track=>track.pause());return;
   }
   tracks.forEach(track=>{
    if(Math.abs(track.currentTime-el.currentTime)>.12)track.currentTime=Math.min(el.currentTime,track.duration||el.currentTime);
    if(track.paused)void track.play().catch(()=>{setError('Cannot play narration audio');setEnabled(false)});
   });
  };
  for(const event of ['play','pause','seeking','seeked','ratechange','waiting','playing'])el.addEventListener(event,sync);
  tracks.forEach(track=>track.addEventListener('canplay',sync));
  const timer=setInterval(sync,100);sync();
  return()=>{clearInterval(timer);for(const event of ['play','pause','seeking','seeked','ratechange','waiting','playing'])el.removeEventListener(event,sync);tracks.forEach(track=>track.removeEventListener('canplay',sync));el.muted=muted};
 },[projectId,video,status,enabled,volume,muted,originalLevel]);
 const generate=async()=>{
  setError('');
  try{const response=await fetch(`/api/projects/${projectId}/narration`,{method:'POST'});
   if(!response.ok)throw Error((await response.json()).detail||'Narration generation failed');
   setStatus({...initial,state:'queued',installed:true});
  }catch(e){setError((e as Error).message)}
 };
 const cancel=async()=>{
  try{const response=await fetch(`/api/projects/${projectId}/narration/cancel`,{method:'POST'});
   if(!response.ok)throw Error((await response.json()).detail||'Could not cancel narration');
   setStatus(old=>({...old,state:'cancelling'}));
  }catch(e){setError((e as Error).message)}
 };
 return {status,enabled,setEnabled,originalLevel,setOriginalLevel,error,generate,cancel};
}
