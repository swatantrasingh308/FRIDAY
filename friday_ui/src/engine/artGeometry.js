export const SOURCE={width:1586,height:992};
export const CROP={x:280,y:72,width:898,height:775};
export const LANDMARKS={mouth:[775,505],eyes:[[700,352],[847,352]],ring:[757,390],face:[770,390]};
export function fitArt(width,height){
 const scale=Math.min(width/CROP.width,height/CROP.height);
 return {scale,x:(width-CROP.width*scale)/2,y:(height-CROP.height*scale)/2,w:CROP.width*scale,h:CROP.height*scale};
}
