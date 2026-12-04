import {useEffect,useState} from 'react';

type Report={job_id:string;audio_duration_sec:number;total_measured_ms:number;rtf:number|null;stages:{stage:string;duration_ms:number;gpu_utilization_avg?:number;peak_vram_mb?:number;worker_cpu_avg?:number;worker_peak_ram_mb?:number}[]};
export function PerformanceReport({projectId,jobId,lang}:{projectId:string;jobId:string;lang:'vi'|'en'|'ja'}){
 const [report,setReport]=useState<Report|null>(null);
 useEffect(()=>{let live=true;fetch(`/api/projects/${projectId}/jobs/${jobId}/metrics`).then(r=>r.ok?r.json():null).then(data=>{if(live)setReport(data)}).catch(()=>{});return()=>{live=false}},[projectId,jobId]);
 if(!report||!report.stages.length)return null;
 const resources=report.stages.find(s=>s.stage==='resources');
 const title=lang==='vi'?'Hiệu năng xử lý':lang==='ja'?'処理パフォーマンス':'Processing performance';
 return <div className="performance-report"><strong>{title}</strong><span>{(report.total_measured_ms/1000).toFixed(1)}s · RTF {report.rtf??'—'}</span><div className="performance-stages">{report.stages.filter(s=>!['worker_total','job_total','resources'].includes(s.stage)).map(s=><span key={s.stage}>{s.stage}: {(s.duration_ms/1000).toFixed(1)}s</span>)}</div>{resources&&<div className="performance-stages">{resources.gpu_utilization_avg!==undefined&&<span>GPU: {resources.gpu_utilization_avg}%</span>}{resources.peak_vram_mb!==undefined&&<span>VRAM: {resources.peak_vram_mb} MiB</span>}{resources.worker_cpu_avg!==undefined&&<span>CPU: {resources.worker_cpu_avg}%</span>}{resources.worker_peak_ram_mb!==undefined&&<span>RAM: {resources.worker_peak_ram_mb} MiB</span>}</div>}</div>;
}
