import React,{useEffect,useState} from 'react';
export default function Header(){
 const [now,setNow]=useState(()=>new Date());
 useEffect(()=>{const id=setInterval(()=>setNow(new Date()),1000);return()=>clearInterval(id);},[]);
 return <header className="header">
  <div className="brand"><div className="brand-mark" aria-hidden="true">D</div><span>DIMISI TECHNOLOGIES PVT LTD</span></div>
  <div className="title-lockup"><div className="friday-title">F.R.I.D.A.Y.</div><div className="subtitle"><span/>PERSONAL AI ASSISTANT<span/></div></div>
  <div className="clock"><b>{now.toLocaleTimeString('en-GB',{hour12:false})}</b><span>{now.toLocaleDateString('en-GB',{weekday:'short',day:'2-digit',month:'short',year:'numeric'})}</span></div>
 </header>;
}
