import React,{useRef,useState} from 'react';
import Panel from './Panel.jsx';
import Icon from './Icon.jsx';
export default function FileUpload({files,onAdd,onRemove,onPlay}){
 const input=useRef(null),[drag,setDrag]=useState(false);
 const add=list=>{onAdd(Array.from(list));setDrag(false);};
 return <Panel title="FILE UPLOAD" className="file-panel">
  <input type="file" multiple ref={input} className="sr-only" aria-label="Select files" onChange={e=>{add(e.target.files);e.target.value='';}}/>
  <button type="button" className={'drop-zone '+(drag?'dragging':'')} onClick={()=>input.current.click()}
    onDragOver={e=>{e.preventDefault();setDrag(true);}} onDragLeave={()=>setDrag(false)} onDrop={e=>{e.preventDefault();add(e.dataTransfer.files);}}>
   <Icon name="upload" size={36}/><strong>Drop files here or click to browse</strong><small>IMAGES · VIDEO · AUDIO · PDF · DOCS · CODE</small>
  </button>
  {files.length>0&&<div className="attached-list">{files.map((entry)=><div className="attached-file" key={entry.id}><span title={entry.file.name}>{entry.file.name}</span>{entry.file.type.startsWith('audio/')&&<button aria-label={'Play '+entry.file.name} title="Preview audio" onClick={()=>onPlay(entry.file)}><Icon name="play" size={14}/></button>}<button title="Remove file" aria-label={'Remove '+entry.file.name} onClick={()=>onRemove(entry.id)}><Icon name="close" size={14}/></button></div>)}</div>}
 </Panel>;
}
