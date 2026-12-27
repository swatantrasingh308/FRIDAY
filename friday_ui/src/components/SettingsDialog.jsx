import React,{useEffect,useRef,useState} from 'react';
import Icon from './Icon.jsx';
export default function SettingsDialog({kind,settings,setSettings,onClose,onTest,connected,entries}){
 const ref=useRef(null);
 const [voices,setVoices]=useState([]);
 useEffect(()=>{
  const ss=window.speechSynthesis;if(!ss)return;
  const update=()=>setVoices(ss.getVoices());update();ss.addEventListener('voiceschanged',update);return()=>ss.removeEventListener('voiceschanged',update);
 },[]);
 useEffect(()=>{const dialog=ref.current;if(!dialog)return;if(kind&&!dialog.open)dialog.showModal();if(!kind&&dialog.open)dialog.close();},[kind]);
 const update=(key,v)=>setSettings(prev=>({...prev,[key]:v}));
 return <dialog ref={ref} className="settings-dialog" onCancel={e=>{e.preventDefault();onClose();}}>
  <header><h2>{kind==='settings'?'ASSISTANT SETTINGS':kind==='memory'?'SESSION MEMORY':(kind==='wake'?'WAKE WORD':(kind||'').toUpperCase())}</h2><button aria-label="Close" onClick={onClose}><Icon name="close"/></button></header>
  {kind==='settings'?<div className="settings-body">
   <label>Speech voice<select value={settings.voiceName} onChange={e=>update('voiceName',e.target.value)}><option value="">System default</option>{voices.map(v=><option key={v.voiceURI} value={v.name}>{v.name} ({v.lang})</option>)}</select></label>
   <label>Language<select value={settings.lang} onChange={e=>update('lang',e.target.value)}><option value="en-IN">English (India)</option><option value="en-US">English (US)</option><option value="hi-IN">Hindi (India)</option></select></label>
   <label>Speech rate <span>{settings.rate.toFixed(2)}</span><input type="range" min=".7" max="1.3" step=".05" value={settings.rate} onChange={e=>update('rate',+e.target.value)}/></label>
   <label>Voice pitch <span>{settings.pitch.toFixed(2)}</span><input type="range" min=".75" max="1.25" step=".05" value={settings.pitch} onChange={e=>update('pitch',+e.target.value)}/></label>
   <label>Hologram light intensity <span>{Math.round((settings.lightIntensity??1)*100)}%</span><input type="range" min=".2" max="1.5" step=".05" value={settings.lightIntensity??1} onChange={e=>update('lightIntensity',+e.target.value)}/></label>
   {[['hud','Rotating HUD arcs'],['particles','Internal rising particles'],['hologram','Internal holographic motion'],['scan','Scanning light'],['reduceMotion','Reduce decorative motion']].map(([key,label])=><label key={key} className="setting-toggle"><span>{label}</span><input type="checkbox" checked={Boolean(settings[key])} onChange={e=>update(key,e.target.checked)}/></label>)}
   <button className="primary-button" onClick={onTest}><Icon name="play" size={16}/> TEST VOICE & LIP SYNC</button>
  </div>:kind==='memory'?<div className="settings-body"><p>Activity is retained only in this session unless your host application persists it.</p><p>{entries.length} entries in this session.</p></div>:<div className="settings-body"><b>{connected?'Host command adapter is supplied.':'Host integration required.'}</b><p>This panel is an integration entry point. Native remote control, wake-word detection, screen capture, OS actions, intelligence and plugins should be connected to your existing assistant through the onAction or onCommand callbacks. No operating-system access is granted by this UI.</p></div>}
 </dialog>;
}
