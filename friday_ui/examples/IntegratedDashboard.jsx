import React,{useCallback,useRef,useMemo} from 'react';
// Adjust these paths when copying into your existing project.
import FridayDashboard from '../src/FridayDashboard.jsx';
import {createHttpCommand} from '../src/engine/httpCommand.js';
import '../src/styles/friday.css';

export default function IntegratedDashboard(){
 const api=useRef(null);
 const onReady=useCallback(controller=>{api.current=controller;},[]);
 // Replace only after your existing local service is configured.
 const onCommand=useMemo(()=>createHttpCommand('http://127.0.0.1:8000/api/command'),[]);
 // Return true ONLY when the existing host really handled an action.
 const onAction=useCallback(async(action)=>{return false;},[]);
 return <FridayDashboard onReady={onReady} onCommand={onCommand} onAction={onAction}/>;
}
