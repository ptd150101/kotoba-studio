import {useEffect,useRef,useState} from 'react';

type Status={state:string;step?:string;completed?:number;total?:number;error?:string;installed:boolean;fingerprint?:string;intervals?:[number,number][];warnings?:string[]};
const initial:Status={state:'missing',installed:false};

export function useNarration(projectId:string,revision:string,video:React.RefObject<HTMLVideoElement|null>,volume:number,muted:boolean){
 const audio=useRef<HTMLAudioElement|null>(null);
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
  const el=audio.current;
  el.pause();setEnabled(false);
  return()=>{el.pause();el.removeAttribute('src');el.load()};
 },[projectId]);
 useEffect(()=>{
  const el=video.current,voice=audio.current;if(!el||!voice)return;
  if(status.state==='ready'&&status.fingerprint){
   const src=`/api/projects/${projectId}/narration/audio?v=${status.fingerprint}`;
   if(!voice.src.endsWith(src)){voice.src=src;voice.load()}
  }else{voice.pause();setEnabled(false)}
  const sync=()=>{
   voice.playbackRate=el.playbackRate;
   voice.volume=muted?0:volume;
   const voiced=enabled&&status.intervals?.some(([start,end])=>el.currentTime>=start&&el.currentTime<end);
   const level=muted?0:volume*(voiced?originalLevel:1);
   if(Math.abs(el.volume-level)>.01)el.volume=level;
   if(!enabled||status.state!=='ready'||el.paused||el.seeking||el.readyState<2||voice.readyState<1){voice.pause();return}
   if(Math.abs(voice.currentTime-el.currentTime)>.12)voice.currentTime=Math.min(el.currentTime,voice.duration||el.currentTime);
   if(voice.paused)void voice.play().catch(()=>setError('Cannot play narration audio'));
  };
  for(const event of ['play','pause','seeking','seeked','ratechange','waiting','playing'])el.addEventListener(event,sync);
  voice.addEventListener('loadedmetadata',sync);
  const timer=setInterval(sync,100);sync();
  return()=>{clearInterval(timer);for(const event of ['play','pause','seeking','seeked','ratechange','waiting','playing'])el.removeEventListener(event,sync);voice.removeEventListener('loadedmetadata',sync)};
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
