import {test} from 'node:test';import assert from 'node:assert/strict';import {visemeForChar,normalizeTrack,sampleTrack,clamp,smooth} from '../src/engine/visemes.js';
import {fitArt,CROP} from '../src/engine/artGeometry.js';import {demoCommand} from '../src/engine/demoCommands.js';
test('viseme categories handle Latin and Hindi',()=>{assert.equal(visemeForChar('m'),'MBP');assert.equal(visemeForChar('o'),'O');assert.equal(visemeForChar('आ'),'A');assert.equal(visemeForChar(' '),'REST');});
test('viseme track sorted, invalid dropped, timed sample',()=>{let t=normalizeTrack([{time:2,viseme:'A'},{time:0.5,viseme:'MBP'},{time:-1,viseme:'U'},{time:1,viseme:'NO'}]);assert.equal(t.length,2);assert.equal(sampleTrack(t,.2),'REST');assert.equal(sampleTrack(t,1),'MBP');assert.equal(sampleTrack(t,3),'A');});
test('smoothing avoids overshoot',()=>{assert.equal(clamp(2),1);assert.ok(smooth(0,1,.016)>0&&smooth(0,1,.016)<1);});
test('art coordinates contain without stretching',()=>{const r=fitArt(CROP.width,CROP.height);assert.equal(r.scale,1);assert.equal(r.x,0);assert.equal(r.y,0);const s=fitArt(500,1000);assert.ok(s.y>0&&s.w===500);});
test('demo does not pretend backend connected',async()=>{assert.match((await demoCommand('system status')).text,/not connected/);assert.equal((await demoCommand('repeat Good morning')).text,'Good morning');});
