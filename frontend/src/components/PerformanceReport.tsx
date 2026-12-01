import {useEffect,useState} from 'react';
import {Button} from '@astryxdesign/core/Button';

type Report={job_id:string;audio_duration_sec:number;total_measured_ms:number;rtf:number|null;stages:{stage:string;duration_ms:number}[]};
export function PerformanceReport({projectId,jobId,lang}:{projectId:string;jobId:string;lang:'vi'|'en'|'ja'}){
 const [report,setReport]=useState<Report|null>(null);
 useEffect(()=>{let live=true;fetch(`/api/projects/${projectId}/jobs/${jobId}/metrics`).then(r=>r.ok?r.json():null).then(data=>{if(live)setReport(data)}).catch(()=>{});return()=>{live=false}},[projectId,jobId]);
 if(!report||!report.stages.length)return null;
 const title=lang==='vi'?'Hiệu năng xử lý':lang==='ja'?'処理パフォーマンス':'Processing performance';
 const download=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download=`kotoba-performance-${jobId}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
 return <div className="performance-report"><strong>{title}</strong><span>{(report.total_measured_ms/1000).toFixed(1)}s · RTF {report.rtf??'—'}</span><div className="performance-stages">{report.stages.filter(s=>s.stage!=='worker_total').map(s=><span key={s.stage}>{s.stage}: {(s.duration_ms/1000).toFixed(1)}s</span>)}</div><Button label={lang==='vi'?'Tải báo cáo JSON':lang==='ja'?'JSONを保存':'Download JSON report'} variant="secondary" size="sm" onClick={download}/></div>;
}
