// Pixel landmarks calibrated against the supplied 1586 x 992 original artwork.
// Times in seconds. Supported keys are deliberately independent of TTS provider.
export const VISEMES = Object.freeze({
  REST: { open: 0, width: 0, round: 0 },
  MBP: { open: 0.02, width: -0.05, round: 0 },
  A: { open: .92, width: .13, round: .05 },
  E: { open: .39, width: .21, round: 0 },
  I: { open: .30, width: .30, round: 0 },
  O: { open: .7, width: -.18, round: .8 },
  U: { open: .40, width: -.26, round: 1 },
  FV: { open: .19, width: .08, round: 0 },
  L: { open: .32, width: .02, round: .1 },
  S: { open: .15, width: .14, round: 0 },
  TH: { open: .25, width: .06, round: 0 },
  CH: { open: .45, width: -.12, round: .52 },
  R: { open: .34, width: -.12, round: .4 },
  D: { open: .27, width: .08, round: 0 },
});
export const clamp = (n,min=0,max=1) => Math.max(min,Math.min(max,n));
export const smooth = (a,b,dt,speed=15) => a+(b-a)*(1-Math.exp(-Math.max(0,dt)*speed));
export function visemeForChar(char='') {
  const c=char.toLowerCase();
  if (/[म्बपबम]/u.test(c)||/[bmp]/.test(c)) return 'MBP';
  if (/[aअआा]/u.test(c)) return 'A';
  if (/[eएऐेै]/u.test(c)) return 'E';
  if (/[iyइईिी]/u.test(c)) return 'I';
  if (/[oऑओऔोौ]/u.test(c)) return 'O';
  if (/[uwउऊुू]/u.test(c)) return 'U';
  if (/[fvफ़वफ]/u.test(c)) return 'FV';
  if (/[lल]/u.test(c)) return 'L';
  if (/[szसशष]/u.test(c)) return 'S';
  if (/[rर]/u.test(c)) return 'R';
  if (/[jcgचज]/u.test(c)) return 'CH';
  if (/\s|[.,!?;:।]/u.test(c)||!c) return 'REST';
  return 'D';
}
export function normalizeTrack(track=[]) {
  return track.filter(v=>Number.isFinite(v.time)&&v.time>=0&&Object.hasOwn(VISEMES,v.viseme))
    .map(v=>({time:v.time,viseme:v.viseme})).sort((a,b)=>a.time-b.time);
}
export function sampleTrack(track,t) {
  let lo=0,hi=track.length-1,at=-1;
  while(lo<=hi){const m=(lo+hi)>>1;if(track[m].time<=t){at=m;lo=m+1;}else hi=m-1;}
  return at<0?'REST':track[at].viseme;
}
