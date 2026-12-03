// Ring colours must say what they mean. A timing-only session (MUTED) and a session
// with no model name (NEUTRAL) never share a colour with a model tint or with each other, and the
// Assets page shows the same model tints the replay draws.
const test=require("node:test");const assert=require("node:assert");const fs=require("fs");const path=require("path");
const web=f=>fs.readFileSync(path.join(__dirname,"..","web",f),"utf8");
// Resolve the replay's colour constants from their declarations (replay.js runs only in a browser).
function replayColours(){
  const src=web("replay.js"),env={};
  for(const line of src.split("\n").slice(0,40)){
    const m=line.match(/^\s*const ((?:[A-Z_]+=[^,;]+,?)+);/);if(!m)continue;
    for(const part of m[1].split(/,(?=[A-Z_]+=)/)){const [k,v]=part.split("=");
      env[k.trim()]=/^"/.test(v.trim())?JSON.parse(v.trim()):env[v.trim()];}
  }
  const tints=src.match(/const TINTS=\[([^\]]+)\]/)[1].split(",").map(t=>t.trim()).map(t=>/^"/.test(t)?JSON.parse(t):env[t]);
  return {env,tints};
}
test("the replay's MUTED and NEUTRAL rings are not model tints and differ from each other",()=>{
  const {env,tints}=replayColours();
  assert.equal(tints.length,6);assert.ok(tints.every(Boolean),tints);
  assert.equal(new Set(tints).size,tints.length,"model tints are distinct");
  assert.ok(env.MUTED&&!tints.includes(env.MUTED),`MUTED ${env.MUTED} is a model tint`);
  assert.ok(env.NEUTRAL&&!tints.includes(env.NEUTRAL),`NEUTRAL ${env.NEUTRAL} is a model tint`);
  assert.notEqual(env.MUTED,env.NEUTRAL);
});
test("the Assets page shows the replay's model tints and its muted ring",()=>{
  const {env,tints}=replayColours(),src=web("assets.js");
  const lilac=src.match(/const LILAC = "([^"]+)"/)[1];
  const assetTints=src.match(/const TINTS = \[([^\]]+)\]/)[1].split(",").map(t=>t.trim()).map(t=>t==="LILAC"?lilac:JSON.parse(t));
  const muted=src.match(/MUTED = "([^"]+)"/)[1];
  assert.deepEqual(assetTints,tints);
  assert.equal(muted,env.MUTED);assert.ok(!assetTints.includes(muted));
});
// The model bars lead with Lilac, Purples/2 and Black,
// and Salmon is gone everywhere (it was the Systems card, the persona chip and a model tint).
test("the model tints lead with Lilac, Purples/2 and Black",()=>{
  const {tints}=replayColours();
  assert.deepEqual(tints.slice(0,3),["#d28eff","#6d2d93","#160923"]);
});
test("no Salmon (or any off-brand colour) in the page, its scripts or its styles",()=>{
  const brand=new Set(["#160923","#441363","#6d2d93","#d28eff","#e8c6ff","#f6e8ff","#fbfbfb","#eeede7","#f6f5f1",
    "#d4d2c8","#787771","#56544e"]);
  for(const f of ["style.css","replay.js","assets.js","profile.js","video.js","index.html"]){
    const src=web(f).replace(/data:image\/svg\+xml[^")]*/g,"");
    assert(!/#ff978b|#f58c80|#ffc4bc/i.test(src),`${f} has no Salmon`);
    for(const hex of new Set((src.match(/#[0-9a-fA-F]{6}\b/g)||[]).map(h=>h.toLowerCase())))
      assert(brand.has(hex),`${f}: off-brand colour ${hex}`);
  }
});
