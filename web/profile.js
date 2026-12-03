/* Evidence-based level, badges, personas and pixel emblems. Pure functions, no network IO. */
"use strict";
const RewindProfile = (() => {
  const daySeconds = 86400;
  const titles = {uncharted:"Uncharted",stargazer:"Stargazer",orbiter:"Orbiter",voyager:"Voyager",
    scout:"Scout",missionControl:"Mission Control",comet:"Comet",nightWatch:"Night Watch"};
  const rules = [
    {id:"missionControl",title:titles.missionControl,
      text:"At least 5 messages between agents across 2 days, where the history names both agents. Rewind sees the message sent, not that it arrived."},
    {id:"scout",title:titles.scout,
      text:"At least 6 different models, each with usage recorded on at least 3 separate days. Regional and dated aliases count as the same model."},
    {id:"nightWatch",title:titles.nightWatch,
      text:"At least 60% of active hours fall between 10 pm and 6 am, with at least 10 active hours and 3 nights. Requires a known time zone."},
    {id:"comet",title:titles.comet,
      text:"At least 20 agents and sub-agents started within one hour."}
  ];
  // Records carry gateway ids, not product names. Strip routing, keep the model.
  function modelName(name) {
    let base = String(name == null ? "" : name).trim();
    if (!base) return "Unknown model";
    base = base.slice(base.lastIndexOf("/") + 1);                   // vendor path: @cf/openai/gpt-oss-20b
    while (/^[a-z][a-z_]*\./i.test(base) && base.slice(base.indexOf(".") + 1).includes("-")) {
      const rest = base.slice(base.indexOf(".") + 1);               // us.anthropic., global.openai., au.
      // deepseek.r1 and deepseek.v3 are families plus a version, not routing prefixes.
      if (/^[a-z]?\d/i.test(rest)) { base = base.replace(".", "-"); break; }
      base = rest;
    }
    base = base.replace(/@[\w.-]+$/, "")                            // Vertex @20251101, @eu, @default
      .replace(/\s+[a-z]{2}-[a-z]+-\d+$/i, "")                      // trailing " us-west-2" region
      .replace(/-\d{8}(?:-v\d.*)?$/, "")                            // dated alias, with or without -v1:0
      .replace(/-v\d+:\d+$/i, "").replace(/(\d)-v\d+$/i, "$1")      // Bedrock revision, not DeepSeek-V3
      .replace(/-latest$/i, "")                                     // moving alias of the same model
      .replace(/:/g, "-");                                          // OpenRouter tags: ...:thinking:8192
    base = base.replace(/^claude-/i, "Claude\u0000").replace(/^gpt-/i, "GPT\u0000");
    const cut = base.indexOf("\u0000");
    const family = cut < 0 ? "" : base.slice(0, cut) + " ";
    // Trailing number groups are one version: opus-4-8 reads Opus 4.8, not opus 4 8.
    const words = base.slice(cut + 1).split("-").reduce((out, part) => {
      const last = out[out.length - 1];
      if (last && /^\d+$/.test(part) && /^\d+(?:\.\d+)*$/.test(last)) out[out.length - 1] = last + "." + part;
      else out.push(part.replace(/^[a-z]/, c => c.toUpperCase()));
      return out;
    }, []);
    const label = (family + words.join(" ")).trim();
    return label || String(name).trim() || "Unknown model";
  }
  // One shared read of the export, used by the level, the badges and the persona.
  // Only observed events count. Sessions are deduplicated by id and kept only
  // when at least one event has a finite timestamp.
  function observe(data) {
    data=data&&typeof data==="object"?data:{};
    let timeZone=null,formatter;
    if(typeof data.timeZone==="string"){
      try {
        formatter=new Intl.DateTimeFormat("en",{timeZone:data.timeZone,year:"numeric",
          month:"2-digit",day:"2-digit",hour:"2-digit",hourCycle:"h23"});
        timeZone=formatter.resolvedOptions().timeZone;
      } catch { /* An unknown time zone never awards Night Watch. */ }
    }
    const calendarCache=new Map();
    function calendar(at) {
      if(!formatter){
        const stamp=new Date(at*1000);
        return {day:Math.floor(at/daySeconds),hour:stamp.getUTCHours()};
      }
      const key=Math.floor(at/60);
      if(!calendarCache.has(key)){
        const parts=Object.fromEntries(formatter.formatToParts(new Date(at*1000)).map(p=>[p.type,p.value]));
        calendarCache.set(key,{day:Date.UTC(+parts.year,+parts.month-1,+parts.day)/86400000,hour:+parts.hour});
      }
      return calendarCache.get(key);
    }
    const days=new Set(),hours=new Map(),models=new Map(),starts=[],ids=new Set(),kept=[];
    const sessions=Array.isArray(data.sessions)?data.sessions:[];
    for(const session of sessions){
      if(!session||ids.has(session.id))continue;
      let first=Infinity;
      for(const event of Array.isArray(session.events)?session.events:[]){
        if(!event||!Number.isFinite(event.at))continue;
        const {day,hour}=calendar(event.at);
        if(!Number.isFinite(day)||!Number.isFinite(hour))continue;
        days.add(day);hours.set(`${day}:${hour}`,{day,hour});first=Math.min(first,event.at);
        if(event.kind==="usage"&&event.model&&modelName(event.model).toLowerCase()!=="unknown model"){
          const model=modelName(event.model).toLowerCase();
          if(!models.has(model))models.set(model,new Set());
          models.get(model).add(day);
        }
      }
      if(Number.isFinite(first)){ids.add(session.id);starts.push(first);kept.push({session,first,firstDay:calendar(first).day});}
    }
    return {data,timeZone,calendar,days,hours,models,starts,ids,kept};
  }
  // 2 am and 11 pm on the previous date belong to the same night.
  function nightStats({hours}) {
    const nightHours=[...hours.values()].filter(({hour})=>hour>=22||hour<6);
    const nights=new Set(nightHours.map(({day,hour})=>day-(hour<6?1:0)));
    return {nights:nights.size,nightShare:hours.size?nightHours.length/hours.size:0};
  }
  const nightOwlTest=(o,n)=>!!o.timeZone&&o.hours.size>=10&&n.nights>=3&&n.nightShare>=.6;
  function classify(data) {
    const o=observe(data);
    data=o.data;
    const {timeZone,calendar,days,hours,models,starts,ids}=o;
    const orderedDays=[...days].sort((a,b)=>a-b),last=orderedDays.at(-1);
    const span=days.size?last-orderedDays[0]+1:0,windowDays=Math.min(30,span);
    const recentDays=orderedDays.filter(day=>day>last-30).length;
    const recentHours=[...hours.values()].filter(({day})=>day>last-30).length;
    // Uncharted stays: original names, order and thresholds.
    const rankId=windowDays<14?"uncharted":recentDays>=20&&recentHours>=40?"voyager"
      :recentDays>=8?"orbiter":"stargazer";
    const rank={id:rankId,title:titles[rankId],subtitle:rankId==="uncharted"
      ?days.size?`${span} ${span===1?"day":"days"} of history. Stargazer starts at 14 days.`:"No activity yet"
      :`Active on ${recentDays} of the last ${windowDays} days`};
    const sendKeys=new Set(),sendDays=new Set();
    for(const link of Array.isArray(data.links)?data.links:[]){
      if(!ids.has(link.from)||!ids.has(link.to)||link.from===link.to||!Number.isFinite(link.at))continue;
      const key=JSON.stringify([link.at,link.from,link.to]);
      sendKeys.add(key);sendDays.add(calendar(link.at).day);
    }
    const {nights,nightShare}=nightStats(o);
    const exploredModels=[...models.values()].filter(modelDays=>modelDays.size>=3).length;
    // Any rolling hour can qualify, including a burst across a clock-hour
    // boundary. Distinct session identities have already been deduplicated.
    starts.sort((a,b)=>a-b);
    let peakHourSessions=0,left=0;
    for(let right=0;right<starts.length;right++){
      while(starts[right]-starts[left]>3600)left++;
      peakHourSessions=Math.max(peakHourSessions,right-left+1);
    }
    const eligible={
      missionControl:sendKeys.size>=5&&sendDays.size>=2,
      scout:exploredModels>=6,
      nightWatch:nightOwlTest(o,{nights,nightShare}),
      comet:peakHourSessions>=20
    };
    const subtitles={
      missionControl:`${sendKeys.size.toLocaleString("en")} ${sendKeys.size===1?"message":"messages"} sent between agents`,
      scout:`${exploredModels} models used on 3 or more days each`,
      nightWatch:`${Math.round(nightShare*100)}% of active hours from 10 pm to 6 am`,
      comet:`${peakHourSessions.toLocaleString("en")} agents and sub-agents started within one hour`
    };
    const earned=rules.filter(({id})=>eligible[id]).map(({id,title})=>({id,title,subtitle:subtitles[id]}));
    return {rank,badges:earned,earned,timeZone,
      metrics:{windowDays,activeDays:recentDays,activeHours:recentHours,models:models.size,
        exploredModels,sends:sendKeys.size,nightShare,peakHourSessions},
      explanation:"Your level looks at up to 30 days, ending at your latest record. Uncharted is the first level. "
        +"An active day is a day with at least one recorded event. Badges use the whole replay. "
        +(timeZone?`Dates and hours use ${timeZone}.`:
          "Dates use UTC. Night Watch is unavailable because this replay has no time zone.")};
  }
  // Fixed activity levels shown as a ladder in the finale, lowest first.
  const levels = [
    {id:"uncharted",title:titles.uncharted,rule:"under 14 days of history."},
    {id:"stargazer",title:titles.stargazer,rule:"14+ days of history, under 8 active days."},
    {id:"orbiter",title:titles.orbiter,rule:"8+ active days in the last 30 days."},
    {id:"voyager",title:titles.voyager,rule:"20+ active days and 40+ active hours in the last 30 days."}
  ];
  // Still emblems in Cyera's line language: solid and dashed strokes with dot
  // markers. Each rank and badge keeps one distinct, recognizable figure.
  function paint(canvas,id) {
    canvas.width=384;canvas.height=384;
    const g=canvas.getContext("2d");g.scale(4,4);g.lineCap="round";g.lineJoin="round";
    const c={lilac:"#d28eff",haze:"#160923",white:"#160923"};
    const stroke=(color,width=1.5,dash=[])=>{g.strokeStyle=c[color];g.lineWidth=width;g.setLineDash(dash);};
    const circle=(x,y,r,color,fill=false,width=1.5,dash=[])=>{
      g.beginPath();g.arc(x,y,r,0,Math.PI*2);
      if(fill){g.fillStyle=c[color];g.fill();}else{stroke(color,width,dash);g.stroke();}
    };
    const path=(points,color,width=1.5,dash=[])=>{
      stroke(color,width,dash);g.beginPath();
      points.forEach(([x,y],i)=>i?g.lineTo(x,y):g.moveTo(x,y));g.stroke();
    };
    const star=(x,y,r,color)=>{
      g.beginPath();
      for(let i=0;i<8;i++){const d=i%2?r*.35:r,a=(i*45-90)*Math.PI/180;g.lineTo(x+Math.cos(a)*d,y+Math.sin(a)*d);}
      g.closePath();g.fillStyle=c[color];g.fill();
    };
    if(id==="stargazer"){
      circle(48,48,40,"haze",false,1,[2,4]);
      path([[24,74],[60,34]],"lilac",1.5,[3,4]);
      circle(24,74,5,"lilac",true);star(66,28,11,"white");
    }else if(id==="orbiter"){
      circle(48,48,14,"lilac",true);
      g.save();g.translate(48,48);g.rotate(-.35);
      stroke("haze",1.5);g.beginPath();g.ellipse(0,0,40,15,0,0,Math.PI*2);g.stroke();
      g.restore();circle(84,36,4.5,"white",true);
    }else if(id==="voyager"){
      circle(48,48,40,"haze",false,1,[2,4]);circle(48,48,8,"lilac",true);
      path([[48,48],[62,40],[74,26],[82,12]],"white",1.5,[4,4]);
      path([[74,12],[82,12],[82,20]],"white",1.5);
    }else if(id==="scout"){
      for(const r of [14,27,40])circle(48,48,r,"haze",false,1,[2,4]);
      path([[48,48],[78,22]],"lilac",2);circle(48,48,4,"lilac",true);
      circle(66,30,4,"white",true);circle(28,64,3,"haze",true);
    }else if(id==="missionControl"){
      path([[26,60],[48,46],[70,60]],"haze",1.5,[3,4]);
      circle(26,62,10,"lilac",true);circle(70,62,10,"haze",true);
      g.beginPath();g.moveTo(48,36);g.bezierCurveTo(30,24,38,10,48,20);g.bezierCurveTo(58,10,66,24,48,36);
      g.fillStyle=c.white;g.fill();
    }else if(id==="comet"){
      for(const [dx,dy,w] of [[0,0,3],[6,-6,1.5],[-6,6,1.5]])path([[64+dx,32+dy],[14+dx,82+dy]],"haze",w,dx?[3,5]:[]);
      circle(68,28,14,"white",true);circle(68,28,22,"lilac",false,1,[2,4]);
    }else if(id==="nightWatch"){
      circle(46,50,32,"lilac",true);g.globalCompositeOperation="destination-out";circle(62,38,28,"lilac",true);g.globalCompositeOperation="source-over";
      circle(78,70,2.5,"white",true);circle(70,18,2,"white",true);circle(86,46,1.5,"haze",true);
    }else{
      circle(48,48,38,"haze",false,1.5,[3,5]);circle(48,48,5,"lilac",true);
      path([[48,4],[48,18]],"haze");path([[48,78],[48,92]],"haze");
      path([[4,48],[18,48]],"haze");path([[78,48],[92,48]],"haze");
    }
  }
  // ---------------------------------------------------------------------------
  // Personas. One per replay, chosen by fixed rules in a fixed priority order.
  // Same data in, same persona out. No scores, no randomness, no comparisons
  // with other people. Only exported fields are read: sessions[].harness, role,
  // parent, start, end, coverage, events[].at, kind, model, tokens, access,
  // links and timeZone.
  // The design's eight personas. The Pilot, The Station and The Cadet
  // rules are gone: those people get the next rule that fits, otherwise The Galaxy.
  const personaIds = ["conductor","switchboard","prism","night-owl","supernova","pulsar","loyalist"];
  // Taglines say only what the rule proves. No comparisons with other people. Archetypes
  // only: no actor, film or character names, no catchphrases. "short" names the rule lines.
  // Unnamed coding agents never make The Moon.
  // The Red Giant takes the Mothership rule and tagline, The Moon the
  // Co-Pilot's. The design drops the poster kicker and genre, so there is no genre.
  const personas = [
    {id:"conductor",name:"The Red Giant",short:"Red Giant",tagline:"Your agents start agents of their own.",
      rule:"20 or more sub-agents, and sub-agents are 40% or more of all agents and sub-agents."},
    {id:"switchboard",name:"The Satellite",short:"Satellite",tagline:"Your agents reach into many systems.",
      rule:"5 or more systems outside this computer, and 100 or more tool actions that reach one. Shell, files, Docker, local git, databases, the public web and other agents do not count. Connectors Rewind cannot name count as one."},
    {id:"prism",name:"The Constellation",short:"Constellation",tagline:"Your agents use many models, not just one.",
      rule:"4 or more models, and the largest has 70% or less of recorded AI tokens."},
    {id:"night-owl",name:"The Eclipse",short:"Eclipse",tagline:"Your agents work mostly at night.",
      rule:"Same as the Night Watch badge. A known time zone, 10 or more active hours, 3 or more nights, and 60% or more of active hours between 10 pm and 6 am."},
    {id:"supernova",name:"The Supernova",short:"Supernova",tagline:"One day held a big share of your agents.",
      rule:"20 or more agents started, the busiest day has 40% or more of them, and 5 or more active days."},
    {id:"pulsar",name:"The Orbiter",short:"Orbiter",tagline:"You showed up on half or more of your days.",
      rule:"History spans 28 or more days, and you were active on half or more of them."},
    {id:"loyalist",name:"The Moon",short:"Moon",tagline:"You stick with one coding agent.",
      rule:"20 or more agents and sub-agents, and one coding agent runs 90% or more of them."}
  ];
  // No rule fits (any amount of history): The Galaxy, the fallback.
  const allRounder = {name:"The Galaxy",short:"Galaxy",tagline:"No single habit stands out.",
    rule:"None of the other seven rules fit."};
  // One photo per persona (assets/personas/<name>.webp, embedded by rewind.py).
  const photos = {conductor:"red-giant",switchboard:"satellite",prism:"constellation","night-owl":"eclipse",
    supernova:"supernova",pulsar:"orbiter",loyalist:"moon",original:"galaxy"};
  // Never counted as systems: places on this computer, the public web and local
  // tools (the same list as rewind.py). Only systems outside this computer count.
  const plainAccess = new Set(["Shell","Files","Docker","Local Git","Agents","Web","Databases","Other tools","Other MCP tools"]);
  const harnessNames = {claude:"Claude",codex:"Codex",pi:"Pi",opencode:"OpenCode",gemini:"Gemini",
    copilot:"Copilot",cursor:"Cursor"};
  const harnessLabel = name => harnessNames[name]||(String(name).charAt(0).toUpperCase()+String(name).slice(1));
  const count = (n,one,many) => `${Math.round(n).toLocaleString("en")} ${n===1?one:many}`;
  const pct = share => `${Math.round(share*100)}%`;
  function eventTokens(event) {
    let sum=0,seen=false;
    for(const key of ["input","output","cacheRead","cacheWrite"]){
      if(Number.isFinite(event[key])&&event[key]>=0){sum+=event[key];seen=true;}
    }
    if(!seen&&Number.isFinite(event.tokens)&&event.tokens>=0){sum=event.tokens;seen=true;}
    return seen?sum:0;
  }
  // Every number a persona rule or proof line uses, in one pass.
  function personaMetrics(o) {
    const m={agents:o.kept.length,subagents:0,agentSessions:0,activeDays:o.days.size,span:0,
      systemActions:0,systems:0,models:0,topModelShare:1,tokens:0,
      peakDay:0,topHarness:"",topHarnessCount:0,nights:0,nightShare:0,activeHours:o.hours.size,timeZone:o.timeZone};
    const systems=new Set(),modelTokens=new Map(),perDay=new Map(),harnesses=new Map();
    for(const {session,firstDay} of o.kept){
      const harness=session.harness?String(session.harness):"unknown";
      harnesses.set(harness,(harnesses.get(harness)||0)+1);
      if(session.role==="subagent")m.subagents++;
      else{m.agentSessions++;perDay.set(firstDay,(perDay.get(firstDay)||0)+1);}
      for(const event of Array.isArray(session.events)?session.events:[]){
        if(!event||!Number.isFinite(event.at))continue;
        if(Array.isArray(event.access)){
          const labels=event.access.filter(label=>typeof label==="string"&&label);
          // An action counts only when it reaches a counted system, as the rule says.
          const reached=labels.filter(label=>!plainAccess.has(label));
          if(reached.length){
            m.systemActions++;
            for(const label of reached)systems.add(label);
          }
        }
        if(event.kind==="usage"&&event.model){
          const model=modelName(event.model).toLowerCase();
          if(model==="unknown model")continue;
          const tokens=eventTokens(event);
          modelTokens.set(model,(modelTokens.get(model)||0)+tokens);m.tokens+=tokens;
        }
      }
    }
    const ordered=[...o.days].sort((a,b)=>a-b);
    m.span=ordered.length?ordered[ordered.length-1]-ordered[0]+1:0;
    // One systems number everywhere: the export's count when it has one.
    const exported=o.data.identities&&Number.isFinite(o.data.identities.systemCount)?o.data.identities.systemCount:null;
    m.systems=exported===null?systems.size:exported;
    m.models=modelTokens.size;
    m.topModelTokens=Math.max(0,...modelTokens.values());
    m.topModelShare=m.tokens?m.topModelTokens/m.tokens:1;
    m.peakDay=Math.max(0,...perDay.values());
    for(const [name,n] of [...harnesses].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])))
      if(n>m.topHarnessCount){m.topHarness=name;m.topHarnessCount=n;}
    Object.assign(m,nightStats(o));
    m.nightOwl=nightOwlTest(o,m);
    return m;
  }
  // Rule tests use whole-number cross multiplication so a share exactly on a
  // threshold (40%, 50%, 70%...) never depends on floating point.
  const tests = {
    conductor:m=>m.subagents>=20&&m.subagents*100>=m.agents*40,
    switchboard:m=>m.systems>=5&&m.systemActions>=100,
    prism:m=>m.models>=4&&m.tokens>0&&m.topModelTokens*100<=m.tokens*70,
    "night-owl":m=>m.nightOwl,
    // A real spike, not a quiet spread. 5 or more active days and
    // the busiest day holds 40% or more of the agents started (the share, not a multiple
    // of the average day, so the rule reads the same as its proof line).
    supernova:m=>m.agentSessions>=20&&m.peakDay*100>=m.agentSessions*40&&m.activeDays>=5,
    pulsar:m=>m.span>=28&&m.activeDays*100>=m.span*50,
    loyalist:m=>m.agents>=20&&m.topHarness!=="unknown"&&m.topHarnessCount*100>=m.agents*90
  };
  // One short fact that backs the persona. Always about this person's own data.
  const proofs = {
    conductor:m=>`${count(m.subagents,"sub-agent","sub-agents")} across ${count(m.activeDays,"day","days")}`,
    switchboard:m=>`${count(m.systems,"system","systems")} reached in ${count(m.systemActions,"action","actions")}`,
    prism:m=>`${count(m.models,"model","models")}, the largest has ${pct(m.topModelShare)} of AI tokens`,
    "night-owl":m=>`${pct(m.nightShare)} of active hours from 10 pm to 6 am`,
    supernova:m=>`${pct(m.peakDay/(m.agentSessions||1))} of your agents started on one day`,
    pulsar:m=>`Active on ${m.activeDays} of ${m.span} days`,
    loyalist:m=>`${pct(m.topHarnessCount/(m.agents||1))} of agents and sub-agents ran on ${m.topHarness==="unknown"?"an unnamed coding agent":harnessLabel(m.topHarness)}`,
    // The Galaxy: agents started and sub-agents are named apart, as in the recap counters.
    original:m=>m.agents?`${count(m.agentSessions,"agent","agents")}${m.subagents?` and ${count(m.subagents,"sub-agent","sub-agents")}`:""}`
      +` over ${count(m.activeDays,"active day","active days")}`
      :"No activity recorded yet"
  };
  // Example numbers for demo and QA builds only (data.demoPersona).
  const demoMetrics = {agents:120,subagents:98,agentSessions:22,activeDays:9,span:11,systemActions:340,
    systems:6,models:5,topModelShare:.54,tokens:100,topModelTokens:54,
    peakDay:9,topHarness:"claude",topHarnessCount:114,nights:5,nightShare:.63,activeHours:48};
  // Per persona, so each forced example also meets its own rule.
  const demoSpan = {pulsar:{activeDays:21,span:38}};
  function build(id,m) {
    const trait=id==="original"?allRounder:personas.find(p=>p.id===id);
    // photo names the persona photo (the retired pixel emblem is never shown, so it is not returned).
    return {id,photo:photos[id],name:trait.name,short:trait.short,tagline:trait.tagline,proof:proofs[id](m)};
  }
  // "Because" lines for the story: the very numbers the persona's rule tested, in
  // plain words, each with a quiet line naming the threshold it met ("Needs 20 or
  // more"). Same rounding as the proof line; a share that must stay under a
  // threshold never rounds up onto it.
  const share=(a,b)=>a/(b||1),exactCount=n=>Math.round(n).toLocaleString("en");
  // The rule chips on the card back are short. The fact says
  // what was measured, the chip only the threshold it met.
  const because = {
    conductor:m=>[
      {fact:`${count(m.subagents,"sub-agent","sub-agents")} started`,rule:"Needs 20 or more"},
      {fact:`${pct(share(m.subagents,m.agents))} of all agents and sub-agents started were sub-agents`,rule:"Needs 40% or more"}],
    switchboard:m=>[
      {fact:`Your agents reached ${count(m.systems,"system","systems")} outside this computer`,rule:"Needs 5 or more"},
      {fact:`${count(m.systemActions,"tool action","tool actions")} reached them`,rule:"Needs 100 or more"}],
    prism:m=>[
      {fact:`Your agents used ${count(m.models,"model","models")}`,rule:"Needs 4 or more"},
      {fact:`Your top model had ${pct(m.topModelShare)} of AI tokens`,rule:"Must stay at 70% or less"}],
    "night-owl":m=>[
      {fact:`${pct(m.nightShare)} of your active hours fell between 10 pm and 6 am`,rule:"Needs 60% or more"},
      {fact:`Active on ${count(m.nights,"night","nights")}`,rule:"Needs 3 or more"},
      {fact:`${count(m.activeHours,"active hour","active hours")} in all`,rule:"Needs 10 or more"}],
    supernova:m=>[
      {fact:`${count(m.agentSessions,"agent","agents")} started`,rule:"Needs 20 or more"},
      {fact:`${pct(share(m.peakDay,m.agentSessions))} of them started on your busiest day`,rule:"Needs 40% or more"},
      {fact:`Active on ${count(m.activeDays,"day","days")}`,rule:"Needs 5 or more"}],
    pulsar:m=>[
      {fact:`${count(m.span,"day","days")} of history`,rule:"Needs 28 or more"},
      {fact:`You were active on ${exactCount(m.activeDays)} of them`,rule:"Needs half or more"}],
    loyalist:m=>[
      {fact:`${count(m.agents,"agent and sub-agent","agents and sub-agents")} started`,rule:"Needs 20 or more"},
      {fact:`${pct(share(m.topHarnessCount,m.agents))} of them ran on ${m.topHarness==="unknown"?"an unnamed coding agent":harnessLabel(m.topHarness)}`,rule:"Needs 90% or more"}]
  };
  function becauseLines(id,m) {
    if(id!=="original")return because[id](m);
    if(!m.agents)return [{fact:"No activity recorded yet",rule:""}];
    const started=`${count(m.agentSessions,"agent","agents")}${m.subagents?` and ${count(m.subagents,"sub-agent","sub-agents")}`:""} started`;
    return [{fact:`${started} over ${count(m.activeDays,"active day","active days")}`,rule:""},
      {fact:"None of the other seven rules fit",rule:""}];
  }
  // Which persona, from which numbers. Same choice as persona().
  function pick(data) {
    const demo=data&&typeof data==="object"?data.demoPersona:undefined;
    if(typeof demo==="string"&&personaIds.includes(demo))
      return {id:demo,m:{...demoMetrics,...demoSpan[demo]}};
    // "original" forces The Galaxy (no rule fits) for design QA.
    if(demo==="original")return {id:"original",m:{...demoMetrics}};
    const {m,passed}=evaluate(data);
    return {id:passed.length?passed[0]:"original",m};
  }
  // Which persona rules pass, in priority order. There is no short-history gate; each
  // rule carries its own minimums, and nothing that passes is The Galaxy.
  function evaluate(data) {
    const o=observe(data),m=personaMetrics(o);
    const passed=personaIds.filter(id=>tests[id](m));
    return {m,passed};
  }
  function persona(data) {
    const {id,m}=pick(data);
    return build(id,m);
  }
  // The reasons behind persona(data): 1 to 3 {fact, rule} lines from its rule's inputs.
  function reasons(data) {
    const {id,m}=pick(data);
    return becauseLines(id,m);
  }
  // Up to two more rules the person also passes, never the headline persona.
  function alsoEarned(data) {
    const headline=persona(data).id;
    return evaluate(data).passed.filter(id=>id!==headline).slice(0,2)
      .map(id=>({id,name:personas.find(p=>p.id===id).name}));
  }
  // ---------------------------------------------------------------------------
  // Persona emblems, "Space". 24 by 24 pixel
  // art in Cyera colors only, never Lime. Each persona is one space object with a
  // pose on a flat Deep Purple planet disc, in the level badges' line-and-dot
  // language: dashed trails, dot markers and four-point sparkles. Every loop has
  // 4 frames. emblemPixels is pure and returns the pixel grid; paintEmblem scales
  // it onto a canvas by a whole number with no smoothing (sharp at 72, 168, 288).
  const emblems = {conductor:"mothership-probes",switchboard:"satellite-links",prism:"constellation-stars",
    "night-owl":"solar-eclipse",supernova:"supernova",pulsar:"moon-laps",loyalist:"astronaut-robot",original:"spiral-galaxy"};
  const emblemFrames = {conductor:4,switchboard:4,prism:4,"night-owl":4,supernova:4,pulsar:4,loyalist:4,original:4};
  // The frame that reads best as a still, for the share card: the peak frame, never clipped.
  const emblemStill = {conductor:2,switchboard:3,prism:3,"night-owl":2,supernova:2,pulsar:3,loyalist:2,original:0};
  const colors = {black:"#160923",deep:"#441363",aubergine:"#6d2d93",lilac:"#d28eff",haze:"#e8c6ff",
    whisper:"#f6e8ff",white:"#fbfbfb"};
  const GRID = 24;
  // One letter per palette color, for the drawing calls and the hand-drawn rows.
  const C = {K:colors.black,D:colors.deep,A:colors.aubergine,L:colors.lilac,H:colors.haze,
    W:colors.whisper,O:colors.white};
  const blank = () => Array.from({length:GRID},()=>Array(GRID).fill(null));
  // Drawing kit over one grid.
  function kit(g){
    const P = {
      put(x,y,c){x=Math.round(x);y=Math.round(y);if(x>=0&&x<GRID&&y>=0&&y<GRID)g[y][x]=c;},
      get(x,y){return x>=0&&x<GRID&&y>=0&&y<GRID?g[y][x]:undefined;},
      rect(x,y,w,h,c){for(let j=0;j<h;j++)for(let i=0;i<w;i++)P.put(x+i,y+j,c);},
      line(x0,y0,x1,y1,c,step=1){const s=Math.max(Math.abs(x1-x0),Math.abs(y1-y0),1);
        for(let i=0;i<=s;i+=step)P.put(x0+(x1-x0)*i/s,y0+(y1-y0)*i/s,c);},
      thick(x0,y0,x1,y1,c){P.line(x0,y0,x1,y1,c);const dx=x1-x0,dy=y1-y0;
        if(Math.abs(dx)>Math.abs(dy))P.line(x0,y0+1,x1,y1+1,c);else P.line(x0+1,y0,x1+1,y1,c);},
      disc(cx,cy,r,c){for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++)if(Math.hypot(x+.5-cx,y+.5-cy)<=r)g[y][x]=c;},
      ell(cx,cy,rx,ry,c){for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++){const a=(x+.5-cx)/rx,b=(y+.5-cy)/ry;if(a*a+b*b<=1)g[y][x]=c;}},
      ring(cx,cy,r,c,half=.6){for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++)
        if(Math.abs(Math.hypot(x+.5-cx,y+.5-cy)-r)<=half)g[y][x]=c;},
      art(x,y,rows){rows.forEach((r,j)=>{for(let i=0;i<r.length;i++)if(C[r[i]])P.put(x+i,y+j,C[r[i]]);});},
      spiral(cx,cy,r0,turns,c,a0=0,thick=0){const T=turns*Math.PI*2;for(let t=0;t<=T;t+=.03){const r=r0*(1-t/T*.88),a=a0-t;
        P.put(cx+Math.cos(a)*r,cy+Math.sin(a)*r,c);if(thick)P.put(cx+Math.cos(a)*(r-thick),cy+Math.sin(a)*(r-thick),c);}},
      // A four-point star, the badges' dot marker. big adds Haze tips.
      sparkle(x,y,big){P.put(x,y,C.O);for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1]])P.put(x+dx,y+dy,big?C.O:C.W);
        if(big)for(const [dx,dy] of [[2,0],[-2,0],[0,2],[0,-2]])P.put(x+dx,y+dy,C.H);},
      // Draw fn on its own layer, then lay it down with a 1px Black rim, so every
      // object separates from the disc behind it. This is what makes the 72px read.
      obj(fn,rim=true){const layer=blank();fn(kit(layer));
        if(rim)for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++)if(layer[y][x])
          for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1]]){const nx=x+dx,ny=y+dy;
            if(nx>=0&&nx<GRID&&ny>=0&&ny<GRID&&!layer[ny][nx])g[ny][nx]=C.K;}
        for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++)if(layer[y][x])g[y][x]=layer[y][x];}
    };
    return P;
  }
  // The planet disc behind every emblem, with a dithered rim like the replay's lens,
  // and a few far stars in Aubergine; two of them twinkle Lilac per frame.
  function backdrop(P,f){
    const cx=12,cy=12,r=10.5;
    P.disc(cx,cy,r,C.D);
    for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++)if((x+y)%2===0&&Math.abs(Math.hypot(x+.5-cx,y+.5-cy)-(r+1))<=.5&&!P.get(x,y))P.put(x,y,C.D);
    [[1,1],[22,2],[1,21],[22,22],[0,11],[23,13]].forEach(([x,y],i)=>{if(!P.get(x,y))P.put(x,y,i===f%6||i===(f+3)%6?C.L:C.A);});
  }
  const draw = {
    // The Mothership: a mothership sends out three small copies of itself on dashed trails; the copies bob in turn.
    conductor(P,f){
      backdrop(P,f);
      const slots=[[13,10],[17,4],[20,13]],bob=[[0,1,0],[1,0,0],[0,0,1],[0,0,0]][f];
      slots.forEach(([x,y],i)=>{const Y=y+bob[i];P.line(9,12,x,Y+1,C.H,2);
        P.obj(Q=>{Q.put(x,Y-1,C.O);Q.rect(x-1,Y,3,1,C.W);Q.rect(x-2,Y+1,5,1,C.L);Q.put(x-1,Y+2,C.A);Q.put(x+1,Y+2,C.A);});});
      P.obj(Q=>{
        Q.ell(7.5,13.6,3.4,2.6,C.H);Q.rect(6,12,2,1,C.O);
        Q.ell(7.5,16,7.2,2.3,C.L);Q.rect(1,16,14,1,C.A);Q.rect(3,18,9,1,C.A);
        for(let i=0;i<5;i++)Q.put(2+i*3,16,(i+f)%5===0?C.O:C.W);
      });
      P.obj(Q=>{Q.rect(5,19,1,2,C.H);Q.rect(10,19,1,2,C.H);Q.rect(4,21,3,1,C.L);Q.rect(9,21,3,1,C.L);});
    },
    // The Satellite: a satellite with solar panels and a dish, cabled to five system boxes; one more plugs in per frame.
    switchboard(P,f){
      backdrop(P,f);
      const ends=[[2,3],[20,2],[21,13],[18,21],[3,20]],on=f+2;
      ends.forEach(([x,y],i)=>{if(i<on)P.line(12,12,x+1,y+1,i===on-1?C.O:C.L);});
      ends.forEach(([x,y],i)=>P.obj(Q=>{Q.rect(x-1,y-1,4,4,i<on?C.W:C.A);Q.rect(x,y,2,2,i<on?C.L:C.D);}));
      P.obj(Q=>{
        for(const x0 of [3,15]){Q.rect(x0,10,6,4,C.A);for(let x=x0+1;x<x0+6;x+=2)Q.rect(x,10,1,4,C.L);}
        Q.rect(9,9,6,6,C.W);Q.rect(10,10,4,4,C.H);Q.put(11,11,C.O);
        for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++){const dx=x+.5-10,dy=y+.5-6.5;if(Math.hypot(dx,dy)<=3&&dx+dy>=-.2)Q.put(x,y,dx+dy<1.2?C.H:C.L);}
        Q.put(8,5,C.O);
      });
    },
    // The Constellation: several different stars light up one by one and join up;
    // many stars, many models. All six are lit on the last frame.
    prism(P,f){
      backdrop(P,f);
      const stars=[[4,16],[8,8],[13,12],[18,5],[20,14],[14,19]];
      const links=[[0,1],[1,2],[2,3],[3,4],[2,5]],lit=3+f;
      links.forEach(([a,b])=>{const on=a<lit&&b<lit;P.line(...stars[a],...stars[b],on?C.H:C.A,on?1:2);});
      const shapes=[
        (Q,x,y,on)=>{Q.disc(x+.5,y+.5,1.7,on?C.W:C.A);if(on)Q.put(x,y,C.O);},
        (Q,x,y,on)=>{if(on)Q.sparkle(x,y,true);else Q.rect(x,y,1,1,C.A);},
        (Q,x,y,on)=>{for(const [dx,dy] of [[0,-1],[-1,0],[0,0],[1,0],[0,1]])Q.put(x+dx,y+dy,on?C.H:C.A);if(on)Q.put(x,y,C.O);},
        (Q,x,y,on)=>{if(on)Q.sparkle(x,y,false);else Q.put(x,y,C.A);},
        (Q,x,y,on)=>{Q.rect(x-1,y-1,3,3,on?C.L:C.A);Q.put(x,y,on?C.O:C.D);},
        (Q,x,y,on)=>{Q.disc(x+.5,y+.5,1.3,on?C.O:C.A);}];
      stars.forEach(([x,y],i)=>{const on=i<lit;P.obj(Q=>shapes[i](Q,x,y,on),on);});
    },
    // The Eclipse: a dark disc covers the sun and the corona pulses around it; at the
    // peak a bright bead shines on the rim.
    "night-owl"(P,f){
      backdrop(P,f);
      const s=[.8,.9,1,.9][f];
      for(let k=0;k<16;k++){const a=k*Math.PI/8,l=(k%2?8.6:10)*s+(k%4===0?.6:0);
        P.line(12+Math.cos(a)*7.2,12+Math.sin(a)*7.2,12+Math.cos(a)*l,12+Math.sin(a)*l,k%2?C.L:C.H);}
      P.disc(12,12,7.4,C.H);P.ring(12,12,7,C.O,.45);
      P.disc(12,12,6,C.K);
      P.ring(12,12,6.6,f===2?C.O:C.W,.4);
      if(f===2){P.sparkle(18,6,true);P.put(17,7,C.O);}
    },
    // The Supernova: one supernova; eight thick rays swell to their peak.
    supernova(P,f){
      backdrop(P,f);
      const s=[.55,.75,1,.9][f];
      for(let k=0;k<8;k++){const a=k*Math.PI/4+Math.PI/8,l=(k%2?7:10.5)*s+1.5;
        P.obj(Q=>Q.thick(12+Math.cos(a)*3,12+Math.sin(a)*3,12+Math.cos(a)*l,12+Math.sin(a)*l,k%2?C.L:C.H),false);
        if(k%2===0&&f>=2)P.sparkle(Math.round(12+Math.cos(a)*(l+1.2)),Math.round(12+Math.sin(a)*(l+1.2)),false);}
      P.disc(12,12,3.4+s,C.W);P.disc(12,12,2+s,C.O);P.ring(12,12,3.4+s,C.L,.5);
    },
    // The Pilot: a spacecraft porthole with a ">_" terminal inside; the cursor blinks and a line types in.
    pulsar(P,f){
      backdrop(P,f);
      const tilt=-.3,pt=(t,r=1)=>{const x=Math.cos(t)*10.2*r,y=Math.sin(t)*5.6*r;
        return [12+x*Math.cos(tilt)-y*Math.sin(tilt),12+x*Math.sin(tilt)+y*Math.cos(tilt)];};
      const ticks=[...Array(8)].map((_,k)=>k*Math.PI/4+Math.PI/8),tm=Math.PI*.75+f*Math.PI/2;
      // a tick is lit once the moon has passed it on this lap (the lap starts just behind the moon's first spot)
      const lit=k=>{const d=((ticks[k]-Math.PI*.6)%(Math.PI*2)+Math.PI*2)%(Math.PI*2);return d<=tm-Math.PI*.6;};
      const orbit=back=>{for(let t=0;t<Math.PI*2;t+=.015){if((Math.sin(t)<0)!==back)continue;
        if(back&&Math.floor(t*12/Math.PI)%2)continue;const [x,y]=pt(t);P.put(x,y,back?C.L:C.H);}};
      const tick=k=>{const [x,y]=pt(ticks[k]);P.obj(Q=>Q.rect(Math.round(x-.5),Math.round(y-.5),2,2,lit(k)?C.O:C.A));};
      orbit(true);ticks.forEach((t,k)=>{if(Math.sin(t)<0)tick(k);});
      if(Math.sin(tm)<0){const [mx,my]=pt(tm);P.obj(Q=>{Q.disc(mx,my,2.5,C.W);Q.disc(mx-.6,my-.6,1.1,C.O);});}
      P.obj(Q=>{Q.disc(12,12,4.3,C.L);Q.disc(11,11,2.6,C.H);Q.put(10,10,C.O);Q.rect(8,13,8,1,C.A);});
      orbit(false);ticks.forEach((t,k)=>{if(Math.sin(t)>=0)tick(k);});
      if(Math.sin(tm)>=0){const [mx,my]=pt(tm);P.obj(Q=>{Q.disc(mx,my,2.5,C.W);Q.disc(mx-.6,my-.6,1.1,C.O);});}
    },
    // The Co-Pilot: you, an astronaut, and your one agent, a small hovering robot, close in and bump fists on a little moon.
    loyalist(P,f){
      backdrop(P,f);
      const gap=[2,1,0,0][f];
      const left=["..WWWW....",".WWWWWW...",".WWWDDD...",".WWWDDO...",".WWWWWW...","..WWWW....",".AWWWWLLOO","AAWWWW..OO","AAWWWW....",".WWWWW....",".WW..WW...",".WW..WW...",".LL..LL..."];
      const right=["......L...","....WWWWWW","....WDDODW","....WDDDDW","OOLLWWWWWW","OO..WWWWWW","....WAWWAW","....L....L"];
      P.obj(Q=>{Q.ell(12,21.5,10,2.2,C.A);Q.rect(4,20,16,1,C.L);});
      P.obj(Q=>{Q.art(2-gap,7,left);Q.art(12+gap,9+(f%2),right);});
      if(f>=2)for(const [x,y] of [[9,4],[12,3],[15,4]])P.put(x,y,f===2?C.O:C.H);
    },
    // The Cadet: a small rocket's first lift-off from a pad; the smoke rolls out.
    original(P,f){
      backdrop(P,f);
      const a0=f*Math.PI/8;
      P.obj(Q=>{for(const k of [0,Math.PI]){Q.spiral(12,12,10,.62,C.L,a0+k,1);Q.spiral(12,12,10,.62,C.H,a0+k+.18);}});
      P.obj(Q=>{Q.disc(12,12,3.2,C.W);Q.disc(12,12,1.8,C.O);});
      for(const k of [0,Math.PI]){const a=a0+k;P.sparkle(Math.round(12+Math.cos(a)*10),Math.round(12+Math.sin(a)*10),f%2===0);}
    }
  };
  // The pixel grid of one frame. Leave frame undefined for the still frame. With
  // background "none" the Black ground stays transparent (null).
  function emblemPixels(id,frame,opts) {
    opts=opts||{};
    if(!draw[id])id="original";
    const total=emblemFrames[id],f=Number.isFinite(frame)?((Math.floor(frame)%total)+total)%total:emblemStill[id];
    const g=blank();
    draw[id](kit(g),f);
    if(opts.background==="none")return g;
    for(const row of g)for(let x=0;x<GRID;x++)if(row[x]===null)row[x]=C.K;
    return g;
  }
  // Paint one emblem frame. Leave frame undefined for the still frame. size should
  // be a multiple of 24 so every pixel stays whole. Returns the number of frames in
  // the loop so the caller can step through them.
  function paintEmblem(canvas,id,frame,opts) {
    opts=opts||{};
    const size=opts.size||384,grid=emblemPixels(id,frame,opts),cell=size/GRID;
    canvas.width=size;canvas.height=size;
    const g=canvas.getContext("2d");
    g.imageSmoothingEnabled=false;g.clearRect(0,0,size,size);
    for(let y=0;y<GRID;y++)for(let x=0;x<GRID;x++){
      if(!grid[y][x])continue;
      g.fillStyle=grid[y][x];
      const x0=Math.round(x*cell),y0=Math.round(y*cell);
      g.fillRect(x0,y0,Math.round((x+1)*cell)-x0,Math.round((y+1)*cell)-y0);
    }
    return emblemFrames[draw[id]?id:"original"];
  }
  return {classify,levels,modelName,paint,rules,titles,
    persona,reasons,alsoEarned,personas,personaIds,photos,original:{id:"original",...allRounder},
    emblems,emblemFrames,emblemStill,emblemPixels,paintEmblem,colors};
})();
if(typeof module!=="undefined"&&module.exports)module.exports=RewindProfile;
