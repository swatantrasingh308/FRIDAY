import React,{useRef,useState,useEffect,useCallback} from 'react';
import Header from './components/Header.jsx';
import ControlSidebar from './components/ControlSidebar.jsx';
import BodyStage from './components/BodyStage.jsx';
import VoiceVisualizer from './components/VoiceVisualizer.jsx';
import ActivityLog from './components/ActivityLog.jsx';
import CommandInput from './components/CommandInput.jsx';
import SettingsDialog from './components/SettingsDialog.jsx';
import {SpeechEngine} from './engine/SpeechEngine.js';
import {demoCommand} from './engine/demoCommands.js';
const STORAGE_KEY='friday_ui_display_prefs_v1';
const defaults={voiceName:'',lang:'en-IN',rate:1,pitch:1,hud:true,particles:true,hologram:true,scan:true,lightIntensity:1,reduceMotion:false,avatarView:'holo'};
function loadPrefs(){
 try{const raw=localStorage.getItem(STORAGE_KEY);const parsed=raw?JSON.parse(raw):{};return {...defaults,...parsed,reduceMotion:parsed.reduceMotion??window.matchMedia('(prefers-reduced-motion: reduce)').matches};}
 catch{return {...defaults,reduceMotion:window.matchMedia('(prefers-reduced-motion: reduce)').matches};}
}
const id=()=>globalThis.crypto?.randomUUID?.()||Math.random().toString(36).slice(2);
const record=(role,text)=>({id:id(),role,text:String(text),time:new Date().toLocaleTimeString('en-GB',{hour12:false})});
const initial=()=>[record('SYS','F.R.I.D.A.Y. interface initialized.')];
/** Embed this component in your existing React UI.
 * onCommand(text,{files,signal}) -> {text, audioUrl?, visemes?}
 * onAction(action) -> handled boolean/Promise<boolean>, optional
 * onReady(api) exposes speak, playAudio, beginExternal, pushViseme, stop, log.
 */
export default function FridayDashboard({onCommand,onAction,onReady,onFeedback,onStop,onFileAttach,onFileRemove,knowledgeDocs=[],onForgetDoc,hostMicMode,briefing={active:false,count:0},mouseControl=true,onBriefingToggle,onBriefingRead,pendingConfirm=null,onConfirm}){
 const [entries,setEntries]=useState(initial),[files,setFiles]=useState([]),[mode,setMode]=useState('idle');
 const [settings,setSettings]=useState(loadPrefs);
 const [dialog,setDialog]=useState(null),[mic,setMic]=useState(false),[micMode,setMicMode]=useState('active'),[busy,setBusy]=useState(false),[online,setOnline]=useState(navigator.onLine);
 const engine=useRef(null),recognizer=useRef(null),abort=useRef(null),latest=useRef({}),root=useRef(null);
 const effMicMode=hostMicMode||micMode;
 const log=useCallback((role,text)=>setEntries(prev=>[...prev.slice(-199),record(role,text)]),[]);
 const status=busy?'Processing command…':mode!=='idle'?'Speaking response…':effMicMode==='muted'?'Mic OFF (hard muted)':effMicMode==='standby'?'Voice muted (mic ON) — say "friday wake up"':mic?'Listening for your voice…':onCommand?'System ready. Awaiting command…':'Demo ready. Awaiting command…';
 latest.current={settings,files,onCommand,log};
 const stopMic=useCallback(()=>{try{recognizer.current?.abort();}catch{}recognizer.current=null;setMic(false);},[]);
 const stop=useCallback(()=>{abort.current?.abort();abort.current=null;setBusy(false);engine.current?.stop();stopMic();onStop?.();},[stopMic,onStop]);
 useEffect(()=>{try{localStorage.setItem(STORAGE_KEY,JSON.stringify(settings));}catch{}},[settings]);
 useEffect(()=>{
  const instance=new SpeechEngine(setMode,msg=>log('SYS',msg));
  engine.current=instance;
  // This API also accepts a custom backend's timed viseme events.
  const api={speak:(text,opts={})=>instance.speak(text,{...latest.current.settings,...opts}),playAudio:(...args)=>instance.playAudio(...args),beginExternal:()=>instance.beginExternal(),pushViseme:(...args)=>instance.pushViseme(...args),pushShape:(...args)=>instance.pushShape?.(...args),enqueueVisemeBatch:(msg)=>instance.enqueueVisemeBatch?.(msg),updateClockProbe:(s,t0,t1)=>instance.updateClockProbe?.(s,t0,t1),updateClockOneWay:(s,now)=>instance.updateClockOneWay?.(s,now),clearVisemes:()=>instance.clearVisemes?.(),setInputLevel:(lvl)=>instance.setInputLevel?.(lvl),stop:()=>instance.stop(),log,frame:instance.frame};
  onReady?.(api);
  function reply(e){const detail=e.detail||{};if(detail.text)log('F.R.I.D.A.Y.',detail.text);if(detail.audioUrl)instance.playAudio(detail.audioUrl,detail.visemes);else if(detail.text)api.speak(detail.text);}
  function hostLog(e){const d=e.detail||{};if(d.text)log(d.role||'SYS',d.text);}
  function hostState(e){
   const st=String(e.detail?.state||'').toLowerCase();
   setMic(['listening','active','wake','sleeping','standby'].includes(st));
   if(st==='muted')setMicMode('muted');
   else if(st==='sleeping'||st==='standby')setMicMode('standby');
   else if(['listening','active','wake','speaking'].includes(st))setMicMode('active');
   setBusy(st==='thinking'||st==='processing');
   const externalDone=instance.frame.mode==='external' && ['listening','thinking','processing'].includes(st);
   if(externalDone || ['idle','sleeping','muted','standby'].includes(st))instance.stop();
  }
  function hostLevel(e){instance.setInputLevel?.(e.detail?.level??0);}
  function hostFileStatus(e){
   const d=e.detail||{};
   if(!d.name&&!d.path)return;
   setFiles(prev=>prev.map(item=>(item.serverPath&&d.path&&item.serverPath===d.path)||(item.file?.name===d.name&&item.status==='uploading')?{...item,status:d.status||item.status,serverPath:d.path||item.serverPath,chunks:d.chunks??item.chunks,chars:d.chars??item.chars,docId:d.doc_id||item.docId,summary:d.summary||item.summary,error:d.error||item.error}:item));
  }
  function viseme(e){const d=e.detail||{};if(d.end)instance.stop();else instance.pushViseme(d.viseme,d.energy,d.durationMs);}
  window.addEventListener('friday:reply',reply);window.addEventListener('friday:log',hostLog);window.addEventListener('friday:state',hostState);window.addEventListener('friday:audioLevel',hostLevel);window.addEventListener('friday:fileStatus',hostFileStatus);window.addEventListener('friday:viseme',viseme);
  return()=>{window.removeEventListener('friday:reply',reply);window.removeEventListener('friday:log',hostLog);window.removeEventListener('friday:state',hostState);window.removeEventListener('friday:audioLevel',hostLevel);window.removeEventListener('friday:fileStatus',hostFileStatus);window.removeEventListener('friday:viseme',viseme);instance.dispose();engine.current=null;};
 },[log,onReady]);
 useEffect(()=>{const update=()=>setOnline(navigator.onLine);window.addEventListener('online',update);window.addEventListener('offline',update);return()=>{window.removeEventListener('online',update);window.removeEventListener('offline',update);};},[]);
 useEffect(()=>{
  function key(e){
   if(e.key==='Escape'){if(pendingConfirm&&onConfirm){onConfirm(false);return;}stop();}
   else if(e.key==='F4'){e.preventDefault();if(onAction)Promise.resolve(onAction('voice')).catch(()=>{});else document.querySelector('.mic-button')?.click();}
   else if(e.key==='F11'){e.preventDefault();try{if(document.fullscreenElement)document.exitFullscreen();else root.current?.requestFullscreen?.();}catch{}}
  }
  window.addEventListener('keydown',key);
  return()=>window.removeEventListener('keydown',key);
 },[stop,onAction,pendingConfirm,onConfirm]);
 useEffect(()=>()=>{abort.current?.abort();try{recognizer.current?.abort();}catch{}},[]);
 const say=useCallback((text)=>{log('F.R.I.D.A.Y.',text);engine.current?.speak(text,latest.current.settings);},[log]);
 const submit=useCallback(async(text)=>{
  if(!text?.trim())return;
  // Separate local UI reset from host cancellation: idle Submit must NOT send Stop
  // (which previously discarded the next reply's first 48,000 bytes on the backend).
  abort.current?.abort();abort.current=null;engine.current?.stop();stopMic();
  log('YOU',text);const controller=new AbortController();abort.current=controller;setBusy(true);
  const state=latest.current;
  try{
   const handler=state.onCommand||demoCommand;
   const result=await handler(text,{files:state.files.map(x=>x.file),uploadedPaths:state.files.map(x=>x.serverPath).filter(Boolean),signal:controller.signal});
   if(controller.signal.aborted)return;
   if(typeof result==='string'){say(result);}
   else if(result){
    if(result.text)log('F.R.I.D.A.Y.',result.text);
    if(result.audioUrl||result.audioBlob)await engine.current?.playAudio(result.audioUrl||result.audioBlob,result.visemes||[]);
    else if(result.text)engine.current?.speak(result.text,state.settings);
   }
  }catch(e){if(!controller.signal.aborted)log('SYS','Command failed: '+e.message);}
  finally{if(abort.current===controller){abort.current=null;setBusy(false);}}
 },[log,say,stopMic]);
 const toggleMic=useCallback((opts={})=>{
  // When connected to the native host, Python owns the microphone (sounddevice).
  // Regular click cycles ACTIVE ⇄ STANDBY (wake-only); Shift+Click toggles hard MIC OFF.
  if(onAction){
   const key=opts?.hardMute?'mic_off':'voice';
   Promise.resolve(onAction(key)).catch(e=>log('SYS','Mic toggle failed: '+e.message));
   return;
  }
  if(recognizer.current){stopMic();return;}
  const R=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!R){log('SYS','Speech recognition is not supported in this browser. Use command input or connect your native microphone service.');return;}
  engine.current?.stop();
  const r=new R();r.lang=latest.current.settings.lang;r.interimResults=false;r.continuous=false;
  r.onstart=()=>setMic(true);
  r.onresult=e=>{const transcript=e.results[0][0].transcript;recognizer.current=null;setMic(false);submit(transcript);};
  r.onerror=e=>{log('SYS','Microphone: '+e.error);setMic(false);recognizer.current=null;};
  r.onend=()=>{if(recognizer.current===r)recognizer.current=null;setMic(false);};
  recognizer.current=r;try{r.start();}catch(e){recognizer.current=null;setMic(false);log('SYS',e.message);}
 },[onAction,stopMic,submit,log]);
 const action=async(key)=>{
  if(key==='hud'){setSettings(s=>({...s,hud:!s.hud}));return;}
  if(key==='analytics'){setDialog('analytics');return;}
  if(onAction){try{if(await onAction(key))return;}catch(e){log('SYS',e.message);}}
  if(key==='fullscreen'){try{if(document.fullscreenElement)await document.exitFullscreen();else await root.current.requestFullscreen();}catch(e){log('SYS','Fullscreen unavailable: '+e.message);}return;}
  if(key==='settings'||key==='memory'){setDialog(key);return;}
  if(key==='voice'){toggleMic();return;}
  if(key==='brief'){say('It is '+new Date().toLocaleDateString('en-IN',{weekday:'long',month:'long',day:'numeric'})+'. The local interface is ready.'+(onCommand?'':' Connect your calendar to receive a real briefing.'));return;}
  setDialog(key);
 };
 const addFiles=list=>{
  const added=list.map(file=>({id:id(),file,status:onFileAttach?'uploading':'local',serverPath:'',chunks:0,chars:0,summary:'',error:''}));
  setFiles(prev=>[...prev,...added]);
  if(onFileAttach){
   added.forEach(entry=>{
    Promise.resolve(onFileAttach(entry.file))
     .then(res=>{
      setFiles(prev=>prev.map(x=>x.id===entry.id?{...x,status:res?.status||'attached',serverPath:res?.path||'',chunks:res?.chunks||0,chars:res?.chars||0,docId:res?.doc_id||'',summary:res?.summary||'',error:res?.error||''}:x));
     })
     .catch(err=>{
      setFiles(prev=>prev.map(x=>x.id===entry.id?{...x,status:'error',error:err?.message||'Upload failed'}:x));
      log('SYS',`Upload failed for '${entry.file.name}': ${err?.message||err}`);
     });
   });
  }else{
   log('SYS',list.length+' file(s) attached locally. Connect F.R.I.D.A.Y. backend to read & learn.');
  }
 };
 const removeFile=fid=>{
  const target=files.find(f=>f.id===fid);
  setFiles(list=>list.filter(f=>f.id!==fid));
  if(target?.serverPath&&onFileRemove)onFileRemove(target.serverPath);
 };
 const feedback=type=>{onFeedback?.(type,entries.at(-1));if(type==='save'){const blob=new Blob([entries.map(e=>'['+e.time+'] '+e.role+': '+e.text).join('\n')],{type:'text/plain'});const u=URL.createObjectURL(blob);const a=document.createElement('a');a.href=u;a.download='friday-session.txt';a.click();setTimeout(()=>URL.revokeObjectURL(u),2000);}else log('SYS','Feedback marked: '+type);};
 return <main ref={root} className="friday-app">
  <Header/>
  <div className="dashboard">
   <ControlSidebar onAction={action} settings={settings} mic={mic} online={online} connected={Boolean(onCommand)} mouseControl={mouseControl}/>
   <section className="center-stage" aria-label="F.R.I.D.A.Y. avatar">
    <BodyStage engine={engine} mic={mic} busy={busy} settings={settings} setSettings={setSettings}/>
    <VoiceVisualizer engine={engine} mode={mode} mic={mic} busy={busy} reduceMotion={settings.reduceMotion}/>
   </section>
   <aside className="right-column">
    <ActivityLog entries={entries} onClear={()=>setEntries([])} onFeedback={feedback}/>
    <CommandInput onSubmit={submit} onStop={stop} onMic={toggleMic} mic={mic} micMode={effMicMode} status={status} busy={busy} files={files} onAddFiles={addFiles} onRemoveFile={removeFile} onPlayFile={file=>engine.current?.playAudio(file)} knowledgeDocs={knowledgeDocs} onForgetDoc={onForgetDoc} briefing={briefing} onBriefingToggle={onBriefingToggle} onBriefingRead={onBriefingRead}/>
   </aside>
  </div>
  <footer className="footer"><span>[ESC] Stop · [F11] Fullscreen</span><span>{onCommand?'HOST INTEGRATED':'LOCAL UI DEMO'} · DIMISI TECHNOLOGIES PVT LTD</span></footer>
  <SettingsDialog kind={dialog} onClose={()=>setDialog(null)} settings={settings} setSettings={setSettings} entries={entries} connected={Boolean(onCommand)} onTest={()=>{setDialog(null);say('Hello, boss. My holographic systems are online. Facial synchronization and projection diagnostics are functioning normally.');}}/>
  {pendingConfirm&&(
   <div className="confirm-backdrop" role="presentation">
    <div className="confirm-modal" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
     <div className="confirm-head">⚠ CONFIRM ACTION</div>
     <h3 id="confirm-title" className="confirm-title">{pendingConfirm.title}</h3>
     {pendingConfirm.detail&&<p className="confirm-detail">{pendingConfirm.detail}</p>}
     <div className="confirm-actions">
      <button type="button" className="confirm-btn confirm-yes" onClick={()=>onConfirm?.(true)}>▸ CONFIRM</button>
      <button type="button" className="confirm-btn confirm-no" autoFocus onClick={()=>onConfirm?.(false)}>CANCEL</button>
     </div>
    </div>
   </div>
  )}
 </main>;
}
