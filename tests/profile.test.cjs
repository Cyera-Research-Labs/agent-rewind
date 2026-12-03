const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const Profile=require("../web/profile.js");
const {classify,modelName}=Profile;
const DAY=86400,START=Date.UTC(2026,7,1)/1000;
function session(id,day,hours=[12],model="Claude Sonnet",extra={}){
  const events=hours.map(hour=>({at:START+day*DAY+hour*3600,kind:"usage",model,input:10}));
  return {id,harness:"claude",start:events[0].at,end:events.at(-1).at,events,...extra};
}
const data=(sessions,extra={})=>({sessions,links:[],...extra});
const allBadges=profile=>profile.earned.map(b=>b.id);

test("ranks count observed days and hours, not tokens or session lifetime",()=>{
  const sparse=[session("a",0),session("b",29)];
  sparse[0].end=START+29*DAY;
  sparse[0].events[0].input=1000000000;
  const profile=classify(data(sparse));
  assert.equal(profile.rank.id,"stargazer");
  assert.equal(profile.metrics.activeDays,2);
  assert.equal(profile.metrics.activeHours,2);
  const regular=Array.from({length:8},(_,i)=>session(`r${i}`,i*4));
  assert.equal(classify(data(regular)).rank.id,"orbiter");
  const voyager=Array.from({length:20},(_,i)=>session(`v${i}`,i,[12,13]));
  assert.equal(classify(data(voyager)).rank.id,"voyager");
  voyager[0].events.pop();
  assert.equal(classify(data(voyager)).rank.id,"orbiter");
});
test("short or empty history is Uncharted, regardless of event density",()=>{
  assert.equal(classify(data([])).rank.id,"uncharted");
  assert.equal(classify(data([])).rank.title,"Uncharted");
  assert.equal(classify(data(Array.from({length:100},(_,i)=>session(`s${i}`,i%7)))).rank.id,"uncharted");
  assert.equal(classify(data([session("a",0),session("b",13)])).rank.id,"stargazer");
});
test("recent window ends at the last record and excludes older activity",()=>{
  const sessions=Array.from({length:20},(_,i)=>session(`s${i}`,i,[12,13]));
  sessions.push(session("last",100));
  const p=classify(data(sessions));
  assert.equal(p.rank.id,"stargazer");
  assert.equal(p.metrics.activeDays,1);
  assert.equal(p.rank.subtitle,"Active on 1 of the last 30 days");
});
test("Scout merges aliases and ignores unknown names and timing metadata",()=>{
  const names=["us.anthropic.claude-sonnet-4-20250514-v1:0","claude-sonnet-4",
    "eu.anthropic.claude-sonnet-4-20250514-v1:0","Unknown model"];
  const sessions=names.map((name,i)=>session(`${i}`,i,[12],name));
  const timing=session("timing",15,[12],"another");
  timing.events[0].kind="activity";sessions.push(timing);
  assert.equal(classify(data(sessions)).metrics.models,1);
  assert(!allBadges(classify(data(sessions))).includes("scout"));
  for(let model=0;model<5;model++)
    for(let day=17;day<20;day++)sessions.push(session(`extra${model}-${day}`,day,[12],`model-${model}`));
  assert(allBadges(classify(data(sessions))).includes("scout"));
  assert.equal(modelName("eu.anthropic.claude-sonnet-4-20250514-v1:0"),"Claude Sonnet 4");
});
test("model labels read as product names across recorded id shapes",()=>{
  const cases={
    "claude-opus-4-8":"Claude Opus 4.8",                       // version digits, not loose words
    "claude-3-5-haiku-20241022":"Claude 3.5 Haiku",
    "claude-fable-5-1":"Claude Fable 5.1",
    "gpt-5-codex":"GPT 5 Codex",
    "anthropic.claude-haiku-4-5-20251001-v1:0":"Claude Haiku 4.5",
    "au.anthropic.claude-opus-4-8":"Claude Opus 4.8",          // any routing prefix
    "anthropic.claude-opus-4-6-v1":"Claude Opus 4.6",          // bare Bedrock revision
    "claude-opus-4-5@20251101":"Claude Opus 4.5",              // Vertex pinned alias
    "claude-sonnet-4-6@eu":"Claude Sonnet 4.6",
    "claude-3-7-sonnet-latest":"Claude 3.7 Sonnet",            // moving alias
    "us.openai.gpt-5.6-sol us-west-2":"GPT 5.6 Sol",
    "@cf/openai/gpt-oss-120b":"GPT Oss 120b",                  // vendor path
    "anthropic/claude-opus-4.6:thinking:max":"Claude Opus 4.6 Thinking Max",
    "hf:moonshotai/Kimi-K3":"Kimi K3",                         // recorded casing survives
    "Pro/deepseek-ai/DeepSeek-V3":"DeepSeek V3",               // -V3 is a version, not a revision
    "us.deepseek.r1-v1:0":"Deepseek R1",                       // family kept, revision dropped
    "claude-4.5-opus-high-thinking":"Claude 4.5 Opus High Thinking",
    "composer-1":"Composer 1",
    "o3":"O3"
  };
  for(const [id,label] of Object.entries(cases))assert.equal(modelName(id),label,id);
  // Regional, pinned and moving aliases of one model share one bar.
  for(const id of ["claude-opus-4-8","au.anthropic.claude-opus-4-8","claude-opus-4-8@eu",
    "aws-bedrock/claude-opus-4-8","global.anthropic.claude-opus-4-8"])
    assert.equal(modelName(id),"Claude Opus 4.8",id);
  for(const blank of [null,undefined,"","   "])assert.equal(modelName(blank),"Unknown model");
});
test("Scout needs six models used on three distinct days each",()=>{
  const sessions=Array.from({length:6},(_,i)=>session(`model${i}`,0,[12,13,14],`model-${i}`));
  assert(!allBadges(classify(data(sessions))).includes("scout"));
  for(let model=0;model<6;model++)
    for(let day=1;day<3;day++)sessions.push(session(`model${model}-${day}`,day,[12],`model-${model}`));
  const last=sessions.pop();
  assert(!allBadges(classify(data(sessions))).includes("scout"));
  sessions.push(last);
  assert.equal(classify(data(sessions)).metrics.exploredModels,6);
  assert(allBadges(classify(data(sessions))).includes("scout"));
});
test("Mission Control requires multiple days and excludes unresolved, duplicate and self sends",()=>{
  const sessions=[session("a",0),session("b",15)];
  const links=Array.from({length:5},(_,i)=>({from:"a",to:"b",at:START+i*3600}));
  assert(!allBadges(classify(data(sessions,{links}))).includes("missionControl"));
  links[4].at+=DAY;
  links.push({...links[0]}, {from:"a",to:"unknown",at:START}, {from:"a",to:"a",at:START});
  const p=classify(data(sessions,{links}));
  assert.equal(p.metrics.sends,5);
  assert(allBadges(p).includes("missionControl"));
});
test("Night Watch requires an explicit time zone and counts hours, not raw events",()=>{
  const sessions=Array.from({length:3},(_,i)=>session(`s${i}`,i,[19,20,21,22]));
  assert(!allBadges(classify(data(sessions))).includes("nightWatch"));
  assert(!allBadges(classify(data(sessions,{timeZone:"not/a-zone"}))).includes("nightWatch"));
  assert(allBadges(classify(data(sessions,{timeZone:"Asia/Jerusalem"}))).includes("nightWatch"));
  assert(!allBadges(classify(data(sessions,{timeZone:"America/Los_Angeles"}))).includes("nightWatch"));
  for(let i=0;i<20;i++)sessions.push(session(`day${i}`,i,[10,11]));
  for(let i=0;i<100;i++)sessions[0].events.push({...sessions[0].events[0]});
  assert(!allBadges(classify(data(sessions,{timeZone:"Asia/Jerusalem"}))).includes("nightWatch"));
});
test("Night Watch does not turn one overnight stretch into three nights",()=>{
  const hours=[22,23,24,25,26,27,28,29];
  const sessions=[session("one-night",0,hours),session("day",15,[12,13])];
  assert(!allBadges(classify(data(sessions,{timeZone:"UTC"}))).includes("nightWatch"));
});
test("Comet needs twenty distinct starts within a rolling hour",()=>{
  const sessions=Array.from({length:20},(_,i)=>session(`burst${i}`,0,[10+50/60+i/60]));
  assert(!allBadges(classify(data(sessions.slice(0,19)))).includes("comet"));
  assert(allBadges(classify(data(sessions))).includes("comet"),"a clock-hour boundary must not split a burst");
  const first=sessions[0].events[0].at;
  sessions[19].events[0].at=first+3601;
  assert(!allBadges(classify(data(sessions))).includes("comet"));
  sessions[19].events[0].at=first+3600;
  assert(allBadges(classify(data(sessions))).includes("comet"));
  const duplicated=[...sessions.slice(0,19),...Array(40).fill(sessions[0])];
  assert(!allBadges(classify(data(duplicated))).includes("comet"),"copies cannot earn the badge");
  assert(!allBadges(classify(data([session("one",0,Array.from({length:30},(_,i)=>10+i/60))]))).includes("comet"));
});
test("priority is stable, all earned badges survive and inputs remain unchanged",()=>{
  const sessions=Array.from({length:30},(_,i)=>session(`s${i}`,i,[22,23,24,25],`model-${i%6}`));
  sessions.push(...Array.from({length:20},(_,i)=>session(`burst${i}`,0,[22+i/60],"model-0")));
  const links=Array.from({length:5},(_,i)=>({from:"s0",to:"s1",at:START+i*DAY}));
  const input=data(sessions,{links,timeZone:"UTC"}),before=JSON.stringify(input),p=classify(input);
  assert.deepEqual(p.badges.map(b=>b.id),["missionControl","scout","nightWatch","comet"]);
  assert.deepEqual(allBadges(p),["missionControl","scout","nightWatch","comet"]);
  assert.equal(JSON.stringify(input),before);
  assert.deepEqual(classify(input),p);
  const duplicate=classify({...input,sessions:[...sessions,sessions[0]]});
  assert.deepEqual(duplicate,p);
});

// ---------------------------------------------------------------------------
// Level copy: Uncharted stays, with the original names, order, thresholds and ladder lines.
test("the level ladder is Uncharted to Voyager, with the original rules",()=>{
  assert.deepEqual(Profile.levels.map(l=>l.title),["Uncharted","Stargazer","Orbiter","Voyager"]);
  assert.deepEqual(Profile.levels.map(l=>l.id),["uncharted","stargazer","orbiter","voyager"]);
  assert.deepEqual(Profile.levels.map(l=>l.rule),
    ["under 14 days of history.","14+ days of history, under 8 active days.","8+ active days in the last 30 days.",
      "20+ active days and 40+ active hours in the last 30 days."]);
  assert.equal(classify(data([session("a",0),session("b",1)])).rank.subtitle,"2 days of history. Stargazer starts at 14 days.");
  assert.equal(classify(data([session("a",0)])).rank.subtitle,"1 day of history. Stargazer starts at 14 days.");
  // Days of history run from the first to the latest record, active or not.
  assert.equal(classify(data([session("a",0),session("b",6)])).rank.subtitle,"7 days of history. Stargazer starts at 14 days.");
  assert.equal(classify(data([])).rank.subtitle,"No activity yet");
  assert(classify(data([])).explanation.includes("Uncharted"));
  assert(!/first light/i.test(fs.readFileSync(require.resolve("../web/profile.js"),"utf8")));
});
test("profile.js uses only brand colors",()=>{
  const source=fs.readFileSync(require.resolve("../web/profile.js"),"utf8");
  const brand=new Set(["#441363","#160923","#6d2d93","#d28eff","#e8c6ff","#f6e8ff","#fbfbfb",
    "#eeede7","#f6f5f1","#d4d2c8","#787771","#56544e"]);
  const found=[...new Set((source.match(/#[0-9a-fA-F]{6}\b/g)||[]).map(h=>h.toLowerCase()))];
  assert(found.length>=6);
  for(const hex of found)assert(brand.has(hex),`off-brand color ${hex}`);
  assert(!found.includes("#bfffa2"),"Lime is reserved for the screen, never an emblem");
  assert(!/\b(pink|green|coral|mint)\b/i.test(source));
});

// ---------------------------------------------------------------------------
// Personas.
const ev=(day,hour,extra={})=>({at:START+day*DAY+hour*3600,kind:"usage",model:"Claude Sonnet",input:10,...extra});
// Neutral sessions: alternating harnesses, 8 active days, one model, no tools,
// so no persona rule fires unless a test adds the trait on purpose.
function build(n,o={}){
  return Array.from({length:n},(_,i)=>{
    const day=o.dayOf?o.dayOf(i):i%(o.days||8);
    const events=o.events?o.events(i,day):[ev(day,12)];
    return {id:`${o.prefix||"s"}${i}`,harness:o.harness?o.harness(i):(i%2?"codex":"claude"),
      role:o.role?o.role(i):"agent",start:events[0].at,end:events.at(-1).at,events};
  });
}
const sub=()=>"subagent";
const pid=(sessions,extra)=>Profile.persona(data(sessions,extra)).id;
const SYSTEMS=["GitHub","Slack","Snowflake","Notion","Jira"];
// n sessions of perSession events each. Every event gets the access label list labelOf(eventNumber).
const tooled=(labelOf,n=10,perSession=10)=>build(n,{events:(i,day)=>
  Array.from({length:perSession},(_,k)=>ev(day,10+k%8,{access:labelOf(i*perSession+k)}))});
const nightly=(n=6,days=n)=>build(n,{days,events:(i,day)=>[22,23,24,25].map(h=>ev(day,h))});

test("persona ids, names and priority order are fixed",()=>{
  // The design's eight personas. The Red Giant takes the Mothership rule,
  // The Moon the Co-Pilot's; The Pilot, The Station and The Cadet are gone; The Galaxy is
  // the fallback. The design drops the genre, so there is none.
  assert.deepEqual(Profile.personaIds,["conductor","switchboard","prism","night-owl","supernova","pulsar","loyalist"]);
  assert.deepEqual(Profile.personas.map(p=>p.id),Profile.personaIds);
  assert.deepEqual(Profile.personas.map(p=>p.name),["The Red Giant","The Satellite","The Constellation","The Eclipse",
    "The Supernova","The Orbiter","The Moon"]);
  assert.deepEqual(Profile.personas.map(p=>p.short),["Red Giant","Satellite","Constellation","Eclipse","Supernova","Orbiter","Moon"]);
  assert.equal(Profile.original.name,"The Galaxy");assert.equal(Profile.original.short,"Galaxy");assert.equal(Profile.original.id,"original");
  for(const p of [...Profile.personas,Profile.original]){
    assert(p.tagline&&p.rule&&!("description" in p)&&!("genre" in p),p.id);
    assert(p.tagline.length<=50,`${p.id} tagline stays short`);
  }
  assert.equal(Profile.original.rule,"None of the other seven rules fit.");
});
test("every persona is reachable with a synthetic export",()=>{
  const cases={
    conductor:data([...build(10),...build(20,{prefix:"u",role:sub})]),
    switchboard:data(tooled(n=>[SYSTEMS[n%5]])),
    prism:data(build(8,{events:(i,day)=>[ev(day,12,{model:`model-${i%4}`,input:100})]})),
    "night-owl":data(nightly(),{timeZone:"UTC"}),
    supernova:data([...build(8,{dayOf:()=>0,prefix:"a"}),...build(12,{dayOf:i=>1+i,prefix:"b"})]),
    pulsar:data(build(15,{dayOf:i=>i*2})),
    loyalist:data(build(20,{harness:()=>"claude"})),
    original:data(build(12))
  };
  assert.deepEqual(Object.keys(cases),[...Profile.personaIds,"original"]);
  for(const [id,input] of Object.entries(cases)){
    const p=Profile.persona(input);
    assert.equal(p.id,id,`${id} fixture landed on ${p.id}`);
    assert.deepEqual(Object.keys(p).sort(),["id","name","photo","proof","short","tagline"]);
    assert.equal(p.photo,Profile.photos[id]);
    assert.equal(p.name,[...Profile.personas,Profile.original].find(x=>x.id===id).name);
    for(const key of ["name","tagline","proof"])assert.equal(typeof p[key],"string");
    assert(p.proof.length>0&&p.proof.length<=60&&!p.proof.includes("\n"),`${id} proof: ${p.proof}`);
  }
});
test("proof lines state this person's own numbers",()=>{
  const proof=input=>Profile.persona(input).proof;
  assert.equal(proof(data([...build(10),...build(20,{prefix:"u",role:sub})])),"20 sub-agents across 8 days");
  assert.equal(proof(data(tooled(n=>[SYSTEMS[n%5]]))),"5 systems reached in 100 actions");
  assert.equal(proof(data(build(15,{dayOf:i=>i*2}))),"Active on 15 of 29 days");
  assert.equal(proof(data(build(20,{harness:()=>"claude"}))),"100% of agents and sub-agents ran on Claude");
  assert.equal(proof(data(nightly(),{timeZone:"UTC"})),"100% of active hours from 10 pm to 6 am");
  assert.equal(proof(data([...build(8,{dayOf:()=>0,prefix:"a"}),...build(12,{dayOf:i=>1+i,prefix:"b"})])),
    "40% of your agents started on one day");
  assert.equal(proof(data(build(8,{events:(i,day)=>[ev(day,12,{model:`m${i%4}`,input:[70,10,10,10][i%4]})]}))),
    "4 models, the largest has 70% of AI tokens");
  assert.equal(proof(data(build(2))),"2 agents over 2 active days");
  assert.equal(proof(data(build(1))),"1 agent over 1 active day");
  assert.equal(proof(data([])),"No activity recorded yet");
});
test("The Galaxy is the one fallback, for short and long histories alike",()=>{
  const short=Profile.persona(data(build(3,{days:2})));
  const long=Profile.persona(data(build(12)));
  for(const p of [short,long]){
    assert.equal(p.id,"original");assert.equal(p.name,"The Galaxy");assert.equal(p.photo,"galaxy");
    assert.equal(p.tagline,"No single habit stands out.");
  }
  // --demo-persona original forces it for design QA.
  const forced=Profile.persona({demoPersona:"original"});
  assert.equal(forced.name,"The Galaxy");assert.equal(forced.id,"original");assert.equal(forced.photo,"galaxy");
});
test("a short history gets the next rule that fits, otherwise The Galaxy (no Cadet gate)",()=>{
  // The Cadet's gate is gone. Each rule keeps its own minimums.
  assert.equal(pid(tooled(()=>["Shell"],4,25)),"original");              // 4 agents, all shell: no rule
  assert.equal(pid(tooled(n=>[SYSTEMS[n%5]],2,50)),"switchboard");        // 2 agents over 2 days, 5 systems
  assert.equal(pid(build(2,{events:(i,day)=>[0,1,2,3].map(k=>ev(day,12,{model:`m${k}`,input:100}))})),"prism");
  const subs=[...build(4,{prefix:"a"}),...build(30,{prefix:"u",role:sub})];
  assert.equal(pid(subs),"conductor");
  assert.equal(pid(subs.slice(0,3)),"original");
  assert.equal(pid([]),"original");
});
test("persona rules are tested in a fixed priority order",()=>{
  // One export that earns eight rules at once: 30 nights of work, 20 sessions piled on day 5,
  // 40 subagents, 5 named systems reached in 180 actions, 4 evenly used models, one harness.
  // Peel off the winning trait each round and check the next rule takes over.
  const sessions=[];
  const add=(id,role,day)=>sessions.push({id,harness:"claude",role,day,events:[]});
  for(let d=0;d<30;d++)add(`day${d}`,"agent",d);
  for(let k=0;k<20;k++)add(`burst${k}`,"agent",5);
  for(let k=0;k<40;k++)add(`sub${k}`,"subagent",5);
  let n=0;
  for(const s of sessions){
    s.events=[22,23,24,25].map(h=>{
      n++;
      return ev(s.day,h,{model:`model-${n%4}`,input:100,access:n%2===0?[SYSTEMS[(n/2)%5]]:["Shell"]});
    });
    s.start=s.events[0].at;s.end=s.events.at(-1).at;
  }
  const d=data(sessions,{timeZone:"UTC"});
  const events=fn=>sessions.forEach(s=>s.events.forEach(fn));
  assert.equal(Profile.persona(d).id,"conductor");
  assert.deepEqual(Profile.alsoEarned(d).map(a=>a.id),["switchboard","prism"]);
  const peel=[
    ["switchboard",()=>sessions.forEach(s=>{s.role="agent";})],                              // no more subagents
    ["prism",()=>events(e=>{e.access=["Shell"];})],                                          // no named systems
    ["night-owl",()=>events(e=>{e.model="one-model";})],                                     // one model
    ["supernova",()=>{delete d.timeZone;}],                                                  // no time zone
    ["pulsar",()=>sessions.filter(s=>!s.id.startsWith("day")).forEach((s,i)=>{               // spread the burst
      s.events.forEach(e=>{e.at+=((i%30)-5)*DAY;});})],
    ["loyalist",()=>sessions[0].events.forEach(e=>{e.at+=300*DAY;})],                        // gaps in the history
    ["original",()=>sessions.forEach((s,i)=>{if(i%2)s.harness="codex";})]                    // two harnesses: no rule
  ];
  const order=["conductor"];
  for(const [expected,change] of peel){
    change();
    order.push(Profile.persona(d).id);
    assert.equal(order.at(-1),expected,`expected ${expected}, got ${order}`);
  }
  assert.deepEqual(order,[...Profile.personaIds,"original"]);
});
test("persona does not depend on input order",()=>{
  const input=data([...build(10),...build(20,{prefix:"u",role:sub})]);
  const shuffled={...input,sessions:[...input.sessions].reverse()};
  assert.deepEqual(Profile.persona(shuffled),Profile.persona(input));
  assert.deepEqual(Profile.alsoEarned(shuffled),Profile.alsoEarned(input));
  // Shell and file shares are no longer rules, so this history is The Galaxy either way.
  const tools=tooled(n=>n%10<5?["Shell"]:["Files"]);
  assert.equal(pid(tools),"original");assert.equal(pid([...tools].reverse()),"original");
});
test("The Red Giant (conductor) needs 20 subagents and a 40% share of all agents",()=>{
  const mix=(subs,agents)=>[...build(agents,{prefix:"a",days:10}),...build(subs,{prefix:"u",days:10,role:sub})];
  assert.equal(pid(mix(20,30)),"conductor");                // exactly 40%
  assert.notEqual(pid(mix(20,31)),"conductor");            // 39.2%
  assert.notEqual(pid(mix(19,10)),"conductor");            // 19 subagents, 66%
  assert.equal(pid(mix(21,10)),"conductor");
});
test("Switchboard counts named systems only, and needs 100 labelled events",()=>{
  assert.equal(pid(tooled(n=>[SYSTEMS[n%5]])),"switchboard");
  assert.notEqual(pid(tooled(n=>[SYSTEMS[n%4]])),"switchboard");                         // 4 systems
  assert.notEqual(pid(tooled(n=>[SYSTEMS[n%5]],9,11)),"switchboard");                    // 99 events
  assert.equal(pid(tooled(n=>[SYSTEMS[n%5]],10,10)),"switchboard");                      // 100 events
  // Shell, Files, Web, Agents and Other MCP tools are not named systems.
  const plain=["Shell","Files","Web","Agents","Other MCP tools"];
  assert.notEqual(pid(tooled(n=>[plain[n%5]])),"switchboard");
  assert.equal(pid(tooled(n=>["Shell",SYSTEMS[n%5]])),"switchboard");                    // several labels per event
  // Events without an access label do not count toward the 100.
  assert.equal(pid(tooled(n=>n%2?[SYSTEMS[n%5]]:[],10,20)),"switchboard");               // 100 labelled of 200
  assert.notEqual(pid(tooled(n=>n%2?[SYSTEMS[n%5]]:[],10,18)),"switchboard");            // 90 labelled of 180
  // Only actions that reach a counted system count toward the 100: five system events
  // and many Shell, Files, Web and Agents events are not enough.
  assert.notEqual(pid(tooled(n=>n<5?[SYSTEMS[n]]:[plain[n%4]],10,20)),"switchboard");     // 5 system actions
  assert.notEqual(pid(tooled(n=>n%2?[SYSTEMS[n%5]]:["Shell"],10,18)),"switchboard");      // 90 system actions
  assert.equal(pid(tooled(n=>n%2?[SYSTEMS[n%5]]:["Shell"],10,20)),"switchboard");         // 100 system actions
});
test("The Satellite's proof and Because lines count only actions that reach a system",()=>{
  const d=data(tooled(n=>n%2?[SYSTEMS[n%5]]:["Shell","Files"],10,24));                  // 120 of 240 events
  const persona=Profile.persona(d);
  assert.equal(persona.id,"switchboard");
  assert.equal(persona.proof,"5 systems reached in 120 actions");
  const lines=Profile.reasons(d).map(line=>line.fact);
  assert.ok(lines.includes("120 tool actions reached them"),lines);
});
test("The Constellation (prism) needs 4 models and no model above 70% of recorded tokens",()=>{
  // Eight sessions cycle through the models, so each model appears equally often.
  const shares=tokens=>build(8,{events:(i,day)=>[ev(day,12,{model:`m${i%tokens.length}`,input:tokens[i%tokens.length]})]});
  assert.equal(pid(shares([25,25,25,25])),"prism");
  assert.equal(pid(shares([70,10,10,10])),"prism");         // exactly 70%
  assert.notEqual(pid(shares([71,10,10,9])),"prism");       // 71%
  assert.notEqual(pid(shares([40,40,20])),"prism");         // 3 models
  assert.notEqual(pid(shares([0,0,0,0])),"prism");          // no recorded tokens
  // Regional and dated aliases of one model are one model.
  const aliases=["claude-opus-4-8","au.anthropic.claude-opus-4-8","claude-opus-4-8@eu","global.anthropic.claude-opus-4-8"];
  assert.notEqual(pid(build(8,{events:(i,day)=>[ev(day,12,{model:aliases[i%4]})]})),"prism");
  assert.notEqual(pid(build(8,{events:(i,day)=>[ev(day,12,{model:"Unknown model"})]})),"prism");
  // The generic tokens field counts when the four detailed counts are absent.
  const generic=build(8,{events:(i,day)=>[{at:START+day*DAY+12*3600,kind:"usage",model:`m${i%4}`,tokens:50}]});
  assert.equal(pid(generic),"prism");
  // Only usage events carry models.
  const timing=build(8,{events:(i,day)=>[{at:START+day*DAY+12*3600,kind:"activity",model:`m${i%4}`,tokens:50}]});
  assert.notEqual(pid(timing),"prism");
});
test("Night Owl is the Night Watch test and needs a known time zone",()=>{
  const nights=nightly();
  assert.equal(pid(nights,{timeZone:"UTC"}),"night-owl");
  assert.notEqual(pid(nights),"night-owl");
  assert.notEqual(pid(nights,{timeZone:"not/a-zone"}),"night-owl");
  assert.notEqual(pid(nights,{timeZone:"America/Los_Angeles"}),"night-owl");
  // Same answer as the badge for the same export.
  for(const timeZone of ["UTC","Asia/Jerusalem","America/Los_Angeles",undefined,"nope"]){
    const badge=classify(data(nights,{timeZone})).earned.some(b=>b.id==="nightWatch");
    assert.equal(pid(nights,{timeZone})==="night-owl",badge,String(timeZone));
  }
  // 60% boundary: 6 sessions with 2 night hours each, plus daytime hours on top.
  const withDay=extra=>build(6,{days:6,events:(i,day)=>[ev(day,22),ev(day,23),
    ...Array.from({length:extra[i]||0},(_,k)=>ev(day,12+k))]});
  assert.equal(pid(withDay([2,2,2,2]),{timeZone:"UTC"}),"night-owl");        // 12 of 20 hours, exactly 60%
  assert.notEqual(pid(withDay([2,2,2,2,1]),{timeZone:"UTC"}),"night-owl");   // 12 of 21 hours
  // 10 active hours is enough, 9 is not.
  assert.equal(pid(build(5,{days:5,events:(i,day)=>[ev(day,22),ev(day,23)]}),{timeZone:"UTC"}),"night-owl");
  assert.notEqual(pid(build(5,{days:5,events:(i,day)=>i<4?[ev(day,22),ev(day,23)]:[ev(day,22)]}),{timeZone:"UTC"}),"night-owl");
  // 3 nights is enough, 2 is not.
  assert.equal(pid(nightly(5,3),{timeZone:"UTC"}),"night-owl");
  assert.notEqual(pid(nightly(5,2),{timeZone:"UTC"}),"night-owl");
});
// A real spike. 20 or more agents, 5 or more active days, and the
// busiest day holds 40% or more of them (a share, so the rule reads like its proof line).
test("The Supernova (supernova) needs 20 agents, a 40% busiest day and 5 active days",()=>{
  const burst=(n,peak)=>build(n,{dayOf:i=>i<peak?0:i-peak+1});
  assert.equal(pid(burst(20,8)),"supernova");               // exactly 40%, 13 active days
  assert.notEqual(pid(burst(20,7)),"supernova");            // 35%
  assert.notEqual(pid(burst(20,5)),"supernova");            // 25% passed the old rule, not this one
  assert.notEqual(pid(burst(19,19)),"supernova");           // only 19 agents
  assert.equal(pid(build(20,{dayOf:i=>i<12?0:Math.min(4,i-11)})),"supernova");   // 60% on one day, 5 active days
  assert.notEqual(pid(build(20,{dayOf:i=>i<12?0:Math.min(3,i-11)})),"supernova"); // 60% on one day, 4 active days
  // Subagents are not counted as agent sessions.
  const withSubs=[...burst(19,8),...build(30,{prefix:"u",role:sub,dayOf:i=>i%10})];
  assert.notEqual(pid(withSubs),"supernova");
});
test("the retired Pilot and Station rules no longer pick anyone",()=>{
  const share=(shell,files)=>tooled(n=>n<shell?["Shell"]:n<shell+files?["Files"]:["Web"]);
  for(const tools of [share(50,0),share(100,0),share(39,50),share(0,100),tooled(()=>["Shell","Files"])])
    assert.equal(pid(tools),"original");
  assert(!Profile.personaIds.some(id=>["pilot","sculptor","pathfinder"].includes(id)));
  for(const id of ["pilot","sculptor","pathfinder"])assert.equal(Profile.persona({...data(build(2)),demoPersona:id}).id,"original",id);
});
test("The Orbiter (pulsar) needs a 28 day span and half of it active",()=>{
  assert.equal(pid(build(15,{dayOf:i=>i*2})),"pulsar");     // 15 of 29 days
  assert.equal(pid(build(14,{dayOf:i=>i===13?27:i*2})),"pulsar");     // 14 of 28 days, exactly 50%
  assert.notEqual(pid(build(14,{dayOf:i=>i===13?28:i*2})),"pulsar");  // 14 of 29 days
  assert.notEqual(pid(build(27,{dayOf:i=>i})),"pulsar");    // 27 day span
  assert.equal(pid(build(28,{dayOf:i=>i})),"pulsar");
});
test("The Moon (loyalist) needs 20 agents and 90% on one harness",()=>{
  const split=(n,other)=>build(n,{harness:i=>i<other?"codex":"claude"});
  assert.equal(pid(split(20,2)),"loyalist");                // 90%
  assert.notEqual(pid(split(20,3)),"loyalist");             // 85%
  assert.equal(pid(split(100,10)),"loyalist");              // 90 of 100
  assert.notEqual(pid(split(100,11)),"loyalist");           // 89 of 100
  assert.notEqual(pid(build(19,{harness:()=>"claude"})),"loyalist");
  assert.equal(pid(build(20,{harness:()=>"codex"})),"loyalist");
  assert.equal(Profile.persona(data(build(20,{harness:()=>"opencode"}))).proof,"100% of agents and sub-agents ran on OpenCode");
  assert.equal(Profile.persona(data(build(20,{harness:()=>"pi"}))).proof,"100% of agents and sub-agents ran on Pi");
});
test("demoPersona forces a persona for demo builds only",()=>{
  const real=data(build(2));
  for(const id of Profile.personaIds){
    const p=Profile.persona({...real,demoPersona:id});
    assert.equal(p.id,id);
    assert.equal(p.name,Profile.personas.find(x=>x.id===id).name);
    assert(p.proof&&p.proof.length<=60,`${id} demo proof: ${p.proof}`);
    assert(!/NaN|undefined|Infinity/.test(Object.values(p).join(" ")),id);
    assert.deepEqual(Profile.persona({demoPersona:id}),p,"the demo result does not depend on the data");
  }
  for(const bad of ["Conductor","","nightowl","night_owl","unknown","pilot",null,undefined,7,{},["conductor"]])
    assert.equal(Profile.persona({...real,demoPersona:bad}).id,"original",String(bad));
  assert.equal(Profile.persona({...real,demoPersona:"original"}).name,"The Galaxy");
  const strong=data([...build(10),...build(20,{prefix:"u",role:sub})]);
  assert.equal(Profile.persona(strong).id,"conductor");
  assert.equal(Profile.persona({...strong,demoPersona:"prism"}).id,"prism");
});
test("persona is deterministic, pure and ignores duplicate copies",()=>{
  const input=data([...build(10),...build(20,{prefix:"u",role:sub})],{timeZone:"UTC"});
  const before=JSON.stringify(input),first=Profile.persona(input);
  for(let i=0;i<5;i++)assert.deepEqual(Profile.persona(input),first);
  assert.equal(JSON.stringify(input),before);
  assert.deepEqual(Profile.persona(JSON.parse(before)),first);
  assert.deepEqual(Profile.persona({...input,sessions:[...input.sessions,...input.sessions]}),first);
  assert.notEqual(Profile.persona(input),Profile.persona(input),"each call returns a fresh object");
  assert.deepEqual(Profile.alsoEarned(input),Profile.alsoEarned(JSON.parse(before)));
});
test("junk exports fall back to The Galaxy without throwing",()=>{
  const junk=[undefined,null,{},[],"text",42,{sessions:null},{sessions:"x"},{sessions:[null,undefined,{}]},
    {sessions:[{id:"a",events:null}]},{sessions:[{id:"a",events:[null,{at:NaN},{at:"x"},{at:Infinity}]}]},
    {sessions:[{id:"a",events:[{at:START,access:"Shell"},{at:START,access:[1,null,{}]}]}]},
    data(build(8),{timeZone:"definitely not a zone"}),data(build(8),{timeZone:42}),data([]),
    {sessions:Array.from({length:10},(_,i)=>({id:`n${i}`,events:[{at:Number.NaN}]}))}];
  for(const input of junk){
    const p=Profile.persona(input);
    assert.equal(typeof p.proof,"string");
    assert(!/NaN|undefined|null/.test(Object.values(p).join(" ")),JSON.stringify(input));
    assert.doesNotThrow(()=>classify(input));
    assert.doesNotThrow(()=>Profile.alsoEarned(input));
  }
  for(const input of junk.filter(x=>!x||!x.sessions||!x.sessions.length||x.sessions.length<5||x===junk[12]||x===junk[13]))
    assert.equal(Profile.persona(input).id,"original");
});
test("also-earned lists at most two other passed rules, never the headline",()=>{
  assert.deepEqual(Profile.alsoEarned(data(build(2))),[]);
  assert.deepEqual(Profile.alsoEarned(data(tooled(()=>["Shell"],20,10))),[]);   // no rule at all
  const many=data(build(20,{harness:()=>"claude",events:(i,day)=>Array.from({length:10},(_,k)=>
    ev(day,10+k%8,{access:["Shell"],model:`m${k%4}`,input:100}))}));
  const p=Profile.persona(many),also=Profile.alsoEarned(many);
  assert.equal(p.id,"prism");
  assert.deepEqual(also.map(a=>a.id),["loyalist"]);
  assert.deepEqual(also.map(a=>a.name),["The Moon"]);
  const three=data(build(20,{harness:()=>"claude",dayOf:i=>i,events:(i,day)=>Array.from({length:10},(_,k)=>
    ev(day,10+k%8,{access:[SYSTEMS[k%5],"Shell"],model:`m${k%4}`,input:100}))}));
  assert.equal(Profile.persona(three).id,"switchboard");
  assert.equal(Profile.alsoEarned(three).length,2);
});
test("persona copy never claims a percentile or compares with other people",()=>{
  const forbidden=/percentile|top\s*\d|\btop\b.*%|better than|faster than|than most|other (users|people|developers)|most people|of (users|people|developers)|rank(ed)? \d|#\d/i;
  const texts=[];
  const add=value=>{if(typeof value==="string")texts.push(value);else if(value&&typeof value==="object")Object.values(value).forEach(add);};
  add(Profile.personas);add(Profile.levels);add(Profile.rules);add(Profile.emblems);
  for(const id of Profile.personaIds)add(Profile.persona({demoPersona:id}));
  add(Profile.persona(data(build(12))));add(Profile.persona(data(build(2))));
  const exp=classify(data(build(12)));add(exp.explanation);add(exp.rank);
  assert(texts.length>60);
  for(const text of texts){
    assert(!forbidden.test(text),`comparison wording: ${text}`);
    assert(!/[–—]/.test(text),`no em or en dashes: ${text}`);
  }
});

// ---------------------------------------------------------------------------
// Emblems: the retired "Space" pixel set, still checked for brand colours.
const BRAND=new Set(["#160923","#441363","#6d2d93","#d28eff","#e8c6ff","#f6e8ff","#fbfbfb"]);
const EMBLEM_IDS=[...Profile.personaIds,"original"];
test("every persona has one photo, distinct, shipped as a WebP in assets/personas",()=>{
  // Photos replace the pixel-art emblems everywhere.
  assert.deepEqual(Object.keys(Profile.photos),[...Profile.personaIds,"original"]);
  assert.deepEqual(Profile.photos,{conductor:"red-giant",switchboard:"satellite",prism:"constellation","night-owl":"eclipse",
    supernova:"supernova",pulsar:"orbiter",loyalist:"moon",original:"galaxy"});
  assert.equal(new Set(Object.values(Profile.photos)).size,8,"photo names are distinct");
  const path=require("node:path");
  for(const name of Object.values(Profile.photos)){
    const bytes=fs.readFileSync(path.join(__dirname,"..","assets","personas",`${name}.webp`));
    assert.equal(bytes.subarray(0,4).toString()+bytes.subarray(8,12).toString(),"RIFFWEBP",name);
  }
});
test("emblem pixels are a 24 by 24 grid in brand colors, never Lime, never an Aubergine ground",()=>{
  for(const id of EMBLEM_IDS){
    const seen=new Set();
    for(let f=0;f<Profile.emblemFrames[id];f++){
      const grid=Profile.emblemPixels(id,f);
      assert.equal(grid.length,24);
      seen.add(JSON.stringify(grid));
      let aubergine=0;
      for(const row of grid){
        assert.equal(row.length,24);
        for(const cell of row){assert(BRAND.has(cell),`${id} frame ${f} uses ${cell}`);if(cell==="#6d2d93")aubergine++;}
      }
      assert(aubergine<24*24*.15,`${id} frame ${f}: Aubergine is detail only`);
      assert.deepEqual(Profile.emblemPixels(id,f),grid,"same frame, same pixels");
    }
    assert.equal(seen.size,Profile.emblemFrames[id],`${id}: every frame is different`);
    assert.deepEqual(Profile.emblemPixels(id),Profile.emblemPixels(id,Profile.emblemStill[id]),"still frame by default");
    assert.deepEqual(Profile.emblemPixels(id,Profile.emblemFrames[id]),Profile.emblemPixels(id,0),"frames loop");
    assert.deepEqual(Profile.emblemPixels(id,-1),Profile.emblemPixels(id,Profile.emblemFrames[id]-1));
  }
  const clear=Profile.emblemPixels("prism",3,{background:"none"});
  assert(clear.some(row=>row.some(cell=>cell===null)),"background none leaves transparent pixels");
  assert.deepEqual(Profile.emblemPixels("nonsense",0),Profile.emblemPixels("original",0));
});
test("every emblem sits on the Deep Purple planet disc with a Black ground and corner stars",()=>{
  const DEEP="#441363",BLACK="#160923";
  for(const id of EMBLEM_IDS)for(let f=0;f<4;f++){
    const g=Profile.emblemPixels(id,f);
    // The disc (r 10.5 around the centre) shows wherever the object leaves it bare;
    // outside the disc and its dithered rim, the ground is Black apart from the far stars.
    let deep=0,outside=0,outsideBlack=0;
    for(let y=0;y<24;y++)for(let x=0;x<24;x++){
      const d=Math.hypot(x+.5-12,y+.5-12);
      if(g[y][x]===DEEP)deep++;
      if(d>12.2){outside++;if(g[y][x]===BLACK)outsideBlack++;}
    }
    assert(deep>=24,`${id} frame ${f}: the planet disc shows (${deep} px)`);
    assert(outsideBlack/outside>.5,`${id} frame ${f}: the ground stays Black`);
    // The still is never an empty first frame: the object covers a real share of the tile.
    const lit=g.flat().filter(c=>c!==BLACK&&c!==DEEP).length;
    assert(lit>=40,`${id} frame ${f}: the object reads (${lit} px)`);
  }
});
test("no screen shows the retired pixel-art emblems",()=>{
  // The emblem code stays in profile.js but nothing paints it.
  for(const file of ["replay.js","assets.js","video.js"]){
    const src=fs.readFileSync(require.resolve(`../web/${file}`),"utf8");
    assert(!/paintEmblem\(|emblemPixels\(/.test(src),`${file} paints no pixel emblem`);
  }
  const html=fs.readFileSync(require.resolve("../web/index.html"),"utf8");
  assert(!/<canvas[^>]*emblem/.test(html),"no emblem canvas in the page");
  for(const id of ["finale-photo","endcard-photo"])assert(new RegExp(`<img[^>]*id="${id}"`).test(html),id);
});
test("emblem art ignores options other than background",()=>{
  // The earlier loyalist art wore the harness silhouette; the space Co-Pilot is always the robot.
  for(const harness of ["claude","codex","pi","unknown"])
    assert.deepEqual(Profile.emblemPixels("loyalist",1,{harness}),Profile.emblemPixels("loyalist",1));
});
test("paintEmblem draws whole pixels onto a canvas and reports the loop length",()=>{
  function mock(){
    const calls=[],ctx={fillStyle:"",imageSmoothingEnabled:true,clearRect(){},
      fillRect(x,y,w,h){calls.push({x,y,w,h,color:this.fillStyle});}};
    return {canvas:{width:0,height:0,getContext:()=>ctx},ctx,calls};
  }
  const a=mock();
  assert.equal(Profile.paintEmblem(a.canvas,"conductor",0),4);
  assert.equal(a.canvas.width,384);assert.equal(a.canvas.height,384);
  assert.equal(a.ctx.imageSmoothingEnabled,false);
  assert.equal(a.calls.length,24*24);
  for(const call of a.calls){assert(BRAND.has(call.color));assert.equal(call.w,16);assert.equal(call.h,16);}
  // The sizes the app uses are whole multiples of the grid: every cell is the same size.
  for(const size of [72,168,192,264,288]){
    const m=mock();Profile.paintEmblem(m.canvas,"original",undefined,{size});
    assert.equal(m.canvas.width,size);
    for(const call of m.calls){assert.equal(call.w,size/24,`${size}`);assert.equal(call.h,size/24,`${size}`);}
  }
  const b=mock();
  assert.equal(Profile.paintEmblem(b.canvas,"loyalist",undefined,{size:192}),4);
  assert.equal(b.canvas.width,192);assert.equal(b.calls[0].w,8);
  const c=mock();
  Profile.paintEmblem(c.canvas,"prism",3,{background:"none"});
  assert(c.calls.length<24*24&&c.calls.length>20);
  assert.equal(Profile.paintEmblem(mock().canvas,"nonsense",0),4);
});
test("photos are cover-fitted, never stretched, and the share card draws the photo",()=>{
  const css=fs.readFileSync(require.resolve("../web/style.css"),"utf8");
  assert(/\.persona-photo\{[^}]*object-fit:cover/.test(css),"page photos cover their box");
  assert(/\.pcard-photo\{[^}]*object-fit:cover/.test(css),"the rare card photo covers its band");
  const replay=fs.readFileSync(require.resolve("../web/replay.js"),"utf8");
  assert(/const scale=Math\.max\(W\/iw,bandH\/ih\)/.test(replay),"the share card cover-fits the photo");
  assert(/fontsReady\(\),logoReady\(\),photoReady\(\)/.test(replay),"the card waits for the photo before drawing");
});
test("rank and badge portraits still paint, including Uncharted",()=>{
  for(const id of ["uncharted","stargazer","orbiter","voyager","scout","missionControl","comet","nightWatch","anything"]){
    const calls=[],ctx=new Proxy({},{get:(t,k)=>k in t?t[k]:()=>{calls.push(k);},set:(t,k,v)=>{t[k]=v;return true;}});
    const canvas={width:0,height:0,getContext:()=>ctx};
    Profile.paint(canvas,id);
    assert.equal(canvas.width,384,id);
    assert(calls.length>3,id);
  }
});

// ---------------------------------------------------------------------------
// Taglines say only what the rule proves,
// rule text and code agree on "agents and sub-agents", and one systems number.
test("persona taglines are the reviewed copy",()=>{
  assert.deepEqual(Object.fromEntries(Profile.personas.map(p=>[p.id,p.tagline])),{
    conductor:"Your agents start agents of their own.",
    switchboard:"Your agents reach into many systems.",
    prism:"Your agents use many models, not just one.",
    "night-owl":"Your agents work mostly at night.",
    supernova:"One day held a big share of your agents.",
    pulsar:"You showed up on half or more of your days.",
    loyalist:"You stick with one coding agent."});
  // The Red Giant and The Moon keep the Mothership and Co-Pilot taglines.
  assert.equal(Profile.original.tagline,"No single habit stands out.");
  // Rules that count every session say so.
  for(const id of ["conductor","loyalist"])
    assert(/agents and sub-agents/.test(Profile.personas.find(p=>p.id===id).rule),id);
  assert.equal(Profile.personas.find(p=>p.id==="switchboard").rule,
    "5 or more systems outside this computer, and 100 or more tool actions that reach one. Shell, files, Docker, local git, databases, the public web and other agents do not count. Connectors Rewind cannot name count as one.");
  assert.equal(Profile.personas.find(p=>p.id==="supernova").rule,
    "20 or more agents started, the busiest day has 40% or more of them, and 5 or more active days.");
});
test("only named systems count toward Switchboard, and the export's systems number wins",()=>{
  const local=["Shell","Files","Docker","Local Git","Agents","Web","Databases","Other tools"];
  // 8 places on this computer and the web, never systems.
  assert.notEqual(pid(tooled(n=>[local[n%8]])),"switchboard");
  // Unnamed connectors are one named system ("Other connectors"), as in rewind.py.
  const five=["GitHub","Slack","Notion","Jira","Other connectors"];
  assert.equal(pid(tooled(n=>[five[n%5]])),"switchboard");
  assert.equal(Profile.persona(data(tooled(n=>[five[n%5]]))).proof,"5 systems reached in 100 actions");
  // The export's systemCount is the one number every screen shows.
  const exported=data(tooled(n=>[five[n%5]]),{identities:{systemCount:4}});
  assert.notEqual(Profile.persona(exported).id,"switchboard");
});
test("badge and level copy uses sends and days of history",()=>{
  const missionControl=Profile.rules.find(r=>r.id==="missionControl");
  // Messages between agents; a send is seen, not its arrival.
  assert(/messages between agents/.test(missionControl.text)&&!/request/.test(missionControl.text));
  assert(/not that it arrived/.test(missionControl.text));
  assert(/agents and sub-agents/.test(Profile.rules.find(r=>r.id==="comet").text));
});
test("the page template keeps banned words off screen",()=>{
  // What a person can see or hear: text between tags, plus aria-labels and titles.
  const source=fs.readFileSync(require.resolve("../web/index.html"),"utf8").replace(/<!--[\s\S]*?-->/g,"")
    .replace(/<style[\s\S]*?<\/style>|<script[\s\S]*?<\/script>|<svg[\s\S]*?<\/svg>/g," ");
  const html=source.replace(/<[^>]+>/g," ")+" "+[...source.matchAll(/(?:aria-label|title)="([^"]*)"/g)].map(m=>m[1]).join(" ");
  for(const word of ["helpers","child identit","First Light","MCP","keys to get in","never read",
    "Sends nothing to Cyera","No AI model sees","Copy the prompt","Runs locally","right-click"])
    assert(!html.toLowerCase().includes(word.toLowerCase()),`index.html says ${word}`);
  assert(html.includes("Runs on your computer. Nothing is uploaded."));
  assert(html.includes("What we never keep or show"));
  assert(html.includes("Rewind does not send your history to any AI model."));
  const assets=fs.readFileSync(require.resolve("../web/assets.js"),"utf8");
  for(const word of ["Each MCP connector","keys to get in","Dashed ring"])assert(!assets.includes(word),word);
});

// ---------------------------------------------------------------------------
// The "Because" lines on the personality story card.
// Plain, friendly wording. The rule chip is short ("Needs 20 or more").
test("reasons state the inputs of the rule that picked the persona, with its threshold",()=>{
  const cases={
    conductor:[data([...build(10),...build(20,{prefix:"u",role:sub})]),
      [["20 sub-agents started","Needs 20 or more"],["67% of all agents and sub-agents started were sub-agents","Needs 40% or more"]]],
    switchboard:[data(tooled(n=>[SYSTEMS[n%5]])),
      [["Your agents reached 5 systems outside this computer","Needs 5 or more"],["100 tool actions reached them","Needs 100 or more"]]],
    prism:[data(build(8,{events:(i,day)=>[ev(day,12,{model:`m${i%4}`,input:[70,10,10,10][i%4]})]})),
      [["Your agents used 4 models","Needs 4 or more"],["Your top model had 70% of AI tokens","Must stay at 70% or less"]]],
    "night-owl":[data(nightly(),{timeZone:"UTC"}),
      [["100% of your active hours fell between 10 pm and 6 am","Needs 60% or more"],["Active on 6 nights","Needs 3 or more"],
       ["24 active hours in all","Needs 10 or more"]]],
    supernova:[data([...build(8,{dayOf:()=>0,prefix:"a"}),...build(12,{dayOf:i=>1+i,prefix:"b"})]),
      [["20 agents started","Needs 20 or more"],["40% of them started on your busiest day","Needs 40% or more"],
       ["Active on 13 days","Needs 5 or more"]]],
    pulsar:[data(build(15,{dayOf:i=>i*2})),
      [["29 days of history","Needs 28 or more"],["You were active on 15 of them","Needs half or more"]]],
    loyalist:[data(build(20,{harness:()=>"claude"})),
      [["20 agents and sub-agents started","Needs 20 or more"],["100% of them ran on Claude","Needs 90% or more"]]]
  };
  for(const [id,[input,expected]] of Object.entries(cases)){
    assert.equal(Profile.persona(input).id,id,`${id} fixture`);
    assert.deepEqual(Profile.reasons(input).map(r=>[r.fact,r.rule]),expected,id);
  }
});
test("The Galaxy's reasons give the counts and say that no rule fit",()=>{
  const short=Profile.reasons(data(build(3,{days:2})));
  assert.deepEqual(short.map(r=>[r.fact,r.rule]),[["3 agents started over 2 active days",""],["None of the other seven rules fit",""]]);
  const long=Profile.reasons(data(build(12)));
  assert.equal(long[0].fact,"12 agents started over 8 active days");
  assert.equal(long[1].fact,"None of the other seven rules fit");
  assert.deepEqual(long.map(r=>r.rule),["",""]);
  assert.deepEqual(Profile.reasons(data([])),[{fact:"No activity recorded yet",rule:""}]);
});
test("one session reads plainly, and a nameless coding agent is never 'Unknown'",()=>{
  assert.deepEqual(Profile.reasons(data(build(1,{days:1}))).map(r=>r.fact),["1 agent started over 1 active day","None of the other seven rules fit"]);
  // Unnamed coding agents can be several, so they never make The Moon.
  const loyal=data(build(20,{harness:()=>undefined}));
  assert.notEqual(Profile.persona(loyal).id,"loyalist");
  const lines=Profile.reasons(loyal).map(r=>r.fact).join(" ");
  assert(!/Unknown/.test(lines+Profile.persona(loyal).proof),lines);
  // All-rounder: one rule line, then the fact alone.
  const rounder=Profile.reasons(data(build(12)));
  assert.equal(rounder[1].rule,"");
});
test("a share that must stay under a threshold never rounds onto it",()=>{
  // The Constellation's top model must stay at 70% or less: 70.4% fails, exactly 70% passes.
  const models=(top)=>data(build(8,{events:(i,day)=>[ev(day,12,{model:`m${i%4}`,input:i%4?(1000-top)/3:top})]}));
  assert.equal(pid(models(700).sessions),"prism");
  assert.notEqual(pid(models(704).sessions),"prism");
});
test("reasons are short, plain and match the persona for every forced demo",()=>{
  for(const id of [...Profile.personaIds,"original"]){
    const input={demoPersona:id},lines=Profile.reasons(input);
    assert(lines.length>=1&&lines.length<=3,id);
    for(const {fact,rule} of lines){
      assert(typeof fact==="string"&&fact.length>0&&fact.length<=60,`${id}: ${fact}`);
      assert(typeof rule==="string"&&rule.length<=40,`${id}: ${rule}`);
      // Short chips, never the persona's name.
      if(id!=="original")assert(rule.length<=26&&!new RegExp(Profile.personas.map(p=>p.short).join("|")).test(rule),`${id}: ${rule}`);
      assert(!/[–—]/.test(fact+rule),`${id}: no em or en dashes`);
      assert(!/percentile|than most|other (users|people|developers)/i.test(fact+rule),`${id}: no comparisons`);
      assert(!/^Rule:/.test(rule),`${id}: a friendly rule line, not "Rule:"`);
    }
  }
  // persona() is unchanged by the reasons.
  assert.deepEqual(Object.keys(Profile.persona({demoPersona:"conductor"})).sort(),["id","name","photo","proof","short","tagline"]);
});

// The Assets page has one short rule line for each persona, no more, no less.
test("the Assets persona lines cover exactly the personas and The Galaxy",()=>{
  const src=fs.readFileSync(require.resolve("../web/assets.js"),"utf8");
  const block=src.match(/const personaLines = \{([\s\S]*?)\};/)[1];
  const keys=[...block.matchAll(/(?:^|[,{\s])"?([a-z-]+)"?\s*:/g)].map(m=>m[1]);
  assert.deepEqual([...keys].sort(),[...Profile.personaIds,"original"].sort());
});
