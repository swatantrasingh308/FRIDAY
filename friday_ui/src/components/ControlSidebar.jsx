import React from 'react';
import Icon from './Icon.jsx';
import Panel from './Panel.jsx';
export default function ControlSidebar({onAction,settings,mic,online,connected}){
 const controls=[
  ['remote','REMOTE CONTROL','remote'],['fullscreen','FULLSCREEN','fullscreen'],['settings','ASSISTANT SETTINGS','settings'],
  ['brief',connected?'STARTUP GREETING':'MORNING BRIEF','sun'],['wake','WAKE WORD','wave'],['voice','VOICE CONTROL','mic'],['hud','HUD MODE','hud'],
  ['screen','SCREEN VIEW','screen'],['memory','MEMORY','memory'],['intelligence','INTELLIGENCE','intelligence'],
  ['windows','WINDOWS SKILLS','windows'],['plugins','PLUGINS','plugin']
 ];
 return <aside className="left-column">
  <Panel className="control-panel">
   <nav aria-label="Assistant controls">
    {controls.map(([key,label,icon])=><button key={key} title={label} onClick={()=>onAction(key)} className={'control-button '+(key==='remote'?'cyan ':key==='brief'?'gold ':'')+((key==='hud'&&settings.hud)||(key==='voice'&&mic)?'active':'')}><Icon name={icon} size={19}/><span>{label}</span>{key==='hud'&&<span className="tiny-state">{settings.hud?'ON':'OFF'}</span>}{key==='voice'&&mic&&<span className="tiny-state">ON</span>}</button>)}
   </nav>
  </Panel>
  <Panel className="system-panel">
   {[['cpu','AI CORE',connected?'LINKED':'UI READY'],['shield','SECURITY','LOCAL UI'],['network','NETWORK',online?'ONLINE':'OFFLINE']].map(([ico,label,val])=><button type="button" className="system-line system-line-btn" key={label} onClick={()=>onAction('analytics')} title="Open live system, audio, memory & IoT telemetry"><Icon name={ico} size={20}/><span>{label}</span><b className={val==='OFFLINE'?'bad':''}>{val}</b></button>)}
  </Panel>
 </aside>;
}
