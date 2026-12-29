import React from 'react';
const paths={
 remote:<><path d="M3 8a13 13 0 0 1 18 0M6 12a9 9 0 0 1 12 0m-9 4a4 4 0 0 1 6 0"/><circle cx="12" cy="20" r=".7"/></>,
 fullscreen:<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>,
 settings:<><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/><circle cx="12" cy="12" r="8"/></>,
 sun:<><path d="M2 19h20M5 16a7 7 0 0 1 14 0M12 2v3M3 6l3 3m15-3-3 3M1 14h3m16 0h3"/></>,
 wave:<path d="M2 10v4m4-8v12m4-16v20m4-17v14m4-10v6m4-8v12"/>,
 mic:<><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2m-7 9v3m-4 0h8"/></>,
 hud:<><circle cx="12" cy="12" r="8"/><path d="M12 1v5m0 12v5M1 12h5m12 0h5"/><circle cx="12" cy="12" r="2"/></>,
 cursor:<path d="M5 3l14 9-6 1.5L10.5 20 5 3z"/>,
 screen:<><rect x="2" y="4" width="20" height="14" rx="1"/><path d="M12 18v4m-5 0h10"/></>,
 memory:<><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/></>,
 intelligence:<><path d="M4 8l8-5 8 5v8l-8 5-8-5zM4 8l8 4 8-4M12 3v18M4 16l8-4 8 4"/>{[[4,8],[12,3],[20,8],[20,16],[12,21],[4,16]].map(([x,y])=><circle key={x+','+y} cx={x} cy={y} r="1.5" fill="currentColor"/>)}</>,
 windows:<><rect x="3" y="3" width="18" height="18" rx="1"/><path d="M12 3v18M3 12h18"/></>,
 plugin:<path d="M3 4h6a3 3 0 1 1 6 0h6v7a3 3 0 1 0 0 6v4h-7a3 3 0 1 0-6 0H3v-7a3 3 0 1 0 0-6z"/>,
 cpu:<><rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v4m6-4v4M9 19v4m6-4v4M1 9h4m-4 6h4m14-6h4m-4 6h4"/></>,
 shield:<><path d="M12 2l9 4v7c0 5-9 9-9 9s-9-4-9-9V6z"/><path d="m8 12 3 3 5-6"/></>,
 network:<><circle cx="12" cy="4" r="2"/><circle cx="4" cy="19" r="2"/><circle cx="20" cy="19" r="2"/><path d="M12 6v6m-8 5v-5h16v5"/></>,
 upload:<><path d="M7 18H5a4.4 4.4 0 0 1-1-8.7A7 7 0 0 1 18 9a4.5 4.5 0 0 1 1 9h-2M12 13v9m-4-5 4-4 4 4"/></>,
 attach:<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/>,
 send:<><path d="m3 3 19 9-19 9 4-9zM7 12h15"/></>,
 stop:<rect x="6" y="6" width="12" height="12" fill="currentColor" stroke="none"/>,
 close:<path d="m5 5 14 14M19 5 5 19"/>,
 play:<path d="m8 4 13 8-13 8z" fill="currentColor"/>,
 check:<path d="m4 12 5 5L20 6"/>,
 trash:<><path d="M3 6h18M8 6V3h8v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/></>,
};
export default function Icon({name,size=20,...props}){
 return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.55" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>{paths[name]||paths.hud}</svg>;
}
