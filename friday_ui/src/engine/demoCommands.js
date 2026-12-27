export async function demoCommand(command,{files=[]}={}){
 const q=command.toLowerCase();
 if(/^(repeat|say)\s/i.test(command))return {text:command.replace(/^(repeat|say)\s+/i,'')};
 if(/status|system/.test(q))return {text:'The interface is online, boss. Holographic projection and voice controls are ready. Your AI backend is not connected.'};
 if(/time/.test(q))return {text:'The current local time is '+new Date().toLocaleTimeString('en-IN',{hour:'numeric',minute:'2-digit'})+'.'};
 if(/file/.test(q))return {text:files.length?files.length+' file'+(files.length===1?' is':'s are')+' attached locally. Connect your assistant to analyse their contents.':'There are no attached files.'};
 if(/hi|hello|test|demo/.test(q))return {text:'Hello, boss. F.R.I.D.A.Y. is online. Holographic projection, voice synchronization, and visual effects are active.'};
 return {text:'I received your command. This is a local interface demonstration. Connect your existing F.R.I.D.A.Y. command engine to enable intelligent responses.'};
}
