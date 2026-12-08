/** Smoke checks through the official Chrome DevTools MCP CLI. */
import {execFileSync} from 'node:child_process';
import {mkdirSync} from 'node:fs';

const cli='chrome-devtools';
function tool(name,...args){
 const result=execFileSync(cli,[name,...args],{encoding:'utf8',timeout:90000});
 if(/Error calling tool|Error:/.test(result))throw Error(`${name}: ${result}`);
 return result;
}
function probe(source){
 const output=tool('evaluate_script',`() => 'KOTOBA_PROBE:' + JSON.stringify((${source})())`,'--pageId','1');
 const match=output.match(/KOTOBA_PROBE:(\{[^\n]*?\})(?:"|\n|$)/);
 if(!match)throw Error(`Cannot parse DevTools result: ${output}`);
 return JSON.parse(match[1].replace(/\\"/g,'"'));
}
function inspect(label){
 const state=probe(`() => ({ready:!!document.querySelector('.topbar'),overflow:document.documentElement.scrollWidth > innerWidth + 1,width:innerWidth,heading:document.querySelector('h1')?.textContent,consoleError:document.querySelector('#vite-error-overlay')?.textContent || ''})`);
 console.log(label,JSON.stringify(state));
 if(!state.ready||state.overflow||state.consoleError)throw Error(`Layout failure: ${label}`);
}
function snapshot(){return tool('take_snapshot','1')}
function clickNamed(kind,name){
 const line=snapshot().split('\n').find(line=>line.includes(kind)&&line.includes(name)&&/uid=/.test(line));
 if(!line)throw Error(`Could not find ${kind} ${name} in DevTools snapshot`);
 const uid=line.match(/uid=([^ ]+)/)?.[1];
 if(!uid)throw Error(`Missing uid: ${line}`);
 tool('click','1',uid);
}

const url=process.env.KOTOBA_TEST_URL||'http://127.0.0.1:5173/';
tool('navigate_page','1','--url',url);
inspect('desktop Vietnamese');
const home=probe(`() => ({example:document.querySelectorAll('.hero-example ruby').length,steps:document.querySelectorAll('.step-card').length})`);
if(home.example!==2||home.steps)throw Error('Home must show a subtitle example without filler steps');
for(const [label,option,trigger] of [['English','English','Ngôn ngữ'],['Japanese','日本語','Language'],['Vietnamese','Tiếng Việt','言語']]){
 clickNamed('combobox',trigger);
 clickNamed('option',option);
 inspect(`desktop ${label}`);
}
clickNamed('button','Cài đặt');
const settings=probe(`() => ({heading:document.querySelector('h1')?.textContent,ffmpeg:document.body.innerText.includes('FFmpeg'),narration:document.body.innerText.includes('VieNeu-TTS v3 Turbo')})`);
console.log('settings',JSON.stringify(settings));
if(!settings.ffmpeg||!settings.narration)throw Error('Machine readiness or narration provider missing in Settings');
clickNamed('button','Tổng quan');
clickNamed('button','Xem bài học mẫu');
const lesson=probe(`() => ({ruby:document.querySelectorAll('ruby').length,player:!!document.querySelector('.video-stage')})`);
console.log('sample lesson',JSON.stringify(lesson));
if(!lesson.ruby||!lesson.player)throw Error('Sample lesson missing ruby or player');
clickNamed('button','Tổng quan');
tool('resize_page','1','390','844');
inspect('mobile Vietnamese');
clickNamed('combobox','Ngôn ngữ');
clickNamed('option','日本語');
inspect('mobile Japanese');
mkdirSync('frontend/visual-results',{recursive:true});
console.log(tool('take_screenshot','1','--filePath','frontend/visual-results/chrome-devtools-mobile.png').slice(0,200));
const unnamed=probe(`() => ({count:[...document.querySelectorAll('input,textarea,select')].filter(el=>!el.id&&!el.name).length})`);
if(unnamed.count)throw Error(`${unnamed.count} form fields lack id/name`);
const consoleLog=tool('list_console_messages','1');
const exceptions=consoleLog.split('\n').filter(line=>/\[error\]/.test(line)&&!/Failed to load resource/.test(line));
if(exceptions.length)throw Error(`Browser JavaScript errors: ${exceptions.join('\n')}`);
console.log(consoleLog);
console.log('Chrome DevTools MCP smoke checks passed');
