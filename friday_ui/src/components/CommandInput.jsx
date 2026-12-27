import React,{useState} from 'react';
import Panel from './Panel.jsx';
import Icon from './Icon.jsx';
export default function CommandInput({onSubmit,onStop,onMic,mic,status,busy}){
 const [text,setText]=useState('');
 return <Panel title="COMMAND INPUT" className="command-panel">
  <div className="command-status" role="status">{status}</div>
  <form className="command-form" onSubmit={e=>{e.preventDefault();const val=text.trim();if(val&&!busy){onSubmit(val);setText('');}}}>
   <input value={text} onChange={e=>setText(e.target.value)} placeholder="Type a command or question…" aria-label="Command"/>
   <button type="submit" disabled={busy||!text.trim()} aria-label="Send command" title="Send command"><Icon name="send" size={21}/></button>
  </form>
  <div className="command-actions"><button className="stop-button" onClick={onStop}><Icon name="stop" size={18}/> STOP [ESC]</button><button className={'mic-button '+(mic?'mic-on':'')} onClick={onMic}><Icon name="mic" size={20}/>{mic?'MIC ACTIVE':'ENABLE MIC'}</button></div>
 </Panel>;
}
