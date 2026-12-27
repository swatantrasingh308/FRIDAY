/** Optional adapter. Connect your own authenticated local AI service.
 * Does not send anything until the user submits a command.
 * The endpoint may accept JSON or multipart form-data.
 */
export function createHttpCommand(endpoint,{headers={},fetchImpl=fetch}={}){
 if(!endpoint)throw new Error('A command endpoint is required.');
 return async(command,{files=[],signal}={})=>{
  let body,requestHeaders={...headers};
  if(files.length){
   body=new FormData();body.append('command',command);
   for(const file of files)body.append('files',file,file.name);
  }else{
   body=JSON.stringify({command});
   requestHeaders['Content-Type']='application/json';
  }
  const response=await fetchImpl(endpoint,{method:'POST',headers:requestHeaders,body,signal});
  if(!response.ok)throw new Error('Assistant backend returned HTTP '+response.status);
  const data=await response.json();
  if(typeof data.text!=='string'&&!data.audioUrl)throw new Error('Backend reply must include text or audioUrl.');
  if(data.audioUrl)data.audioUrl=new URL(data.audioUrl,new URL(endpoint,location.href)).href;
  return data;
 };
}
