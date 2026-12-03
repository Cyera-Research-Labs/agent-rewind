/* Deep Field replay: deterministic positions and one shared, monotonic story clock. No network IO. */
"use strict";
(() => {
  const exportSource = window.REWIND_EXPORT ? null : "<!doctype html>\n" + document.documentElement.outerHTML;
  const data = JSON.parse(document.getElementById("rewind-data").textContent);
  const $ = id => document.getElementById(id);
  const pacing = buildReplayClock(data);
  const total = pacing.duration;
  // The timeline ends where the replay hands over to the pack, so
  // the cursor reaches the end of the bar instead of stopping short of it. The
  // card reveal after that (the tail) is not part of the calendar.
  const railEnd = pacing.recapAt > 0 ? Math.min(pacing.recapAt, total) : total;
  $("timeline").max = railEnd;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Cyera brand colours only. Shape and motion tell things apart, not hue.
  // Names kept from the dark theme; values are the light design's. BLACK is the white of
  // node discs, DEEP the Shell of panels. Salmon is gone everywhere.
  const BLACK="#fbfbfb",INK="#160923",DEEP="#f6f5f1",LILAC="#d28eff",HAZE="#56544e",WHISPER="#441363",OFFWHITE="#160923",SHELL="#160923",PURPLE="#441363",PLUM="#6d2d93",GREY="#787771";
  const CLAY="#d4d2c8",NATURAL="#eeede7";
  // Messages fly as a dashed Black line. Timing-only records get a grey ring (MUTED) and a session
  // with no model name a Haze ring (NEUTRAL); neither is a model tint.
  // The muted ring is Clay, an in-palette colour that is not a model tint.
  const PINK=OFFWHITE,MUTED=CLAY,NEUTRAL="#e8c6ff";
  // Model tints, biggest model first. Lilac, Purples/2, Black, then grey,
  // Clay and Deep Purple; never Salmon.
  const TINTS=[LILAC,PLUM,INK,GREY,PURPLE,HAZE];
  // The orbit rings are light grey.
  const ORBIT=CLAY;
  // The ground is the grid only. No star dust, stepping dot rings or pixel rain
  // on the opening, the replay or the map.
  const GROUND_DOTS=false;
  const FLIGHT=pacing.audit.messageFlightSeconds||3,PULSE=pacing.audit.agentPulseSeconds||1.1;
  // Canvas pixels per CSS pixel: up to 2 on high-density screens. The video draws its
  // 1920 x 1080 frame at 1, so a Retina Mac encodes no 4x canvases it then scales down.
  const pixelRatio=()=>window.REWIND_EXPORT?1:Math.min(devicePixelRatio||1,2);
  // The video draws a flat Offwhite ground. The 1 px dashed lab grid does not survive
  // H.264 at the export bitrate (it turns to blotches), so it stays on screen only.
  if(window.REWIND_EXPORT)document.body.classList.add("video-export");
  const canvasFont=(size,weight=400)=>`${weight} ${size}px ${getComputedStyle(document.body).fontFamily}`;
  const playIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l13-7.5z"/></svg>';
  const pauseIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z"/></svg>';
  const Logos=RewindLogos;
  const harnessLabel=name=>Logos.harnessName(name);
  // Export labels from rewind.py mapped to logo keys, and the names shown on screen.
  const ICON_KEY={"Other tools":"Other MCP tools","Other connectors":"Other MCP tools","Browser control":"Browser",
    "Git remotes":"Git","Local Git":"Git"};
  const SHOWN_NAME={"Agents":"Other agents","Other connectors":"Other Claude connectors","Other MCP tools":"Other tools","Browser":"Browser control"};
  const accessIcon=name=>Logos.accessIcon(ICON_KEY[name]||name);
  const accessName=name=>SHOWN_NAME[name]||name;
  // Places on this computer and the public web: shown, never counted as systems (as in rewind.py).
  const LOCAL_PLACES=new Set(["Shell","Files","Docker","Local Git","Agents","Web","Databases","Other tools","Other MCP tools"]);
  const integerFormat=new Intl.NumberFormat("en");
  const exact=n=>integerFormat.format(Math.round(n));
  const compactFormat=new Intl.NumberFormat("en",{notation:"compact",maximumFractionDigits:1});
  const compact=n=>compactFormat.format(Math.round(n));
  const plural=(n,one,many)=>`${exact(n)} ${Math.round(n)===1?one:many}`;
  // A persona name stays on one line. The font steps down until the
  // name fits its box, again whenever the box changes size.
  function fitOneLine(el,box){
    if(!el||!box)return;
    // Refit only when the box width really changes, a frame later, so a font change
    // that nudges an auto-width box never loops the observer.
    let lastRoom=-1,queued=false;
    const fit=()=>{
      const cs=getComputedStyle(box),room=Math.round(box.clientWidth-parseFloat(cs.paddingLeft)-parseFloat(cs.paddingRight));
      if(!(room>0)||room===lastRoom)return;
      lastRoom=room;el.style.fontSize="";
      let size=parseFloat(getComputedStyle(el).fontSize);
      while(el.offsetWidth>room&&size>14){size-=1;el.style.fontSize=`${size}px`;}
    };
    fit();
    if(typeof ResizeObserver!=="undefined")new ResizeObserver(()=>{if(queued)return;queued=true;
      requestAnimationFrame(()=>{queued=false;fit();});}).observe(box);
  }
  // Every "used by N" names its unit: the counts are agents and sub-agents.
  const usedBy=n=>`used by ${plural(n,"agent or sub-agent","agents and sub-agents")}`;
  // The calendar timeline and the map count UTC days. The range of dates the person reads
  // beside "N days of history" uses the same time zone as profile.js, so the two agree.
  const date = (t, options={month:"short",day:"numeric"}) =>
    new Date(t * 1000).toLocaleDateString("en", {...options,timeZone:"UTC"});
  const ZONE=(()=>{try{return RewindProfile.classify(data).timeZone||"UTC";}catch(e){return "UTC";}})();
  const zoneDate = (t, options={month:"short",day:"numeric"}) =>
    new Date(t * 1000).toLocaleDateString("en", {...options,timeZone:ZONE});
  const sum = e => (e.input||0)+(e.output||0)+(e.cacheRead||0)+(e.cacheWrite||0);
  const clamp = (n,a,b) => Math.min(b,Math.max(a,n));
  const smooth=n=>{const t=clamp(n,0,1);return t*t*(3-2*t);};
  function hash(s) {let h=2166136261;for(const c of s){h^=c.charCodeAt(0);h=Math.imul(h,16777619);}return h>>>0;}
  function random(seed){return()=>{seed|=0;seed=seed+0x6D2B79F5|0;let t=Math.imul(seed^seed>>>15,1|seed);t^=t+Math.imul(t^t>>>7,61|t);return((t^t>>>14)>>>0)/4294967296;};}
  const allEvents = data.sessions.flatMap(s=>s.events.map(e=>({...e,sid:s.id})))
    .sort((a,b)=>a.at-b.at||a.sid.localeCompare(b.sid));
  const displayModel=RewindProfile.modelName;
  // Regional and dated aliases of one model share a name and a bar.
  const otherModels = "Other models";
  // Each model keeps one tint everywhere: characters, bars and the summary.
  const modelTokens=new Map();
  for(const e of allEvents)if(e.kind==="usage"){const m=displayModel(e.model);modelTokens.set(m,(modelTokens.get(m)||0)+sum(e));}
  const modelTint=new Map([...modelTokens].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).map(([m],i)=>[m,TINTS[i%TINTS.length]]));
  const tintOf=model=>modelTint.get(model)||NEUTRAL;
  const story = pacing.story, wall = pacing.wall;
  const spanDays=(data.end-data.start)/86400;
  const calendarLabel=t=>date(t,spanDays>45?{month:"short",year:"numeric"}:{month:"short",day:"numeric"});
  function calendarTicks(){
    $("calendar-ticks").replaceChildren();
    if(!data.sessions.length)return;
    const rail=$("timeline").clientWidth;
    let lastRight=70;
    const tick=new Date(data.start*1000);
    tick.setUTCHours(0,0,0,0);
    const monthly=spanDays>45,step=monthly?Math.max(1,Math.ceil(spanDays/30/7)):Math.max(1,Math.ceil(spanDays/7));
    if(monthly){tick.setUTCDate(1);tick.setUTCMonth(tick.getUTCMonth()+1);}
    else tick.setUTCDate(tick.getUTCDate()+step);
    const edges=new Set([calendarLabel(data.start),calendarLabel(data.end)]);
    while(tick.getTime()/1000<data.end){
      const at=tick.getTime()/1000,percent=story(at)/railEnd*100;
      const text=calendarLabel(at);
      if(edges.has(text)){if(monthly)tick.setUTCMonth(tick.getUTCMonth()+step);else tick.setUTCDate(tick.getUTCDate()+step);continue;}
      const halfWidth=text.length*(rail<700?4:4.4),center=rail*percent/100;
      if(percent>7&&percent<93&&center-halfWidth>lastRight+14&&center+halfWidth<rail-70){
        const mark=document.createElement("div");mark.className="calendar-tick";mark.style.left=`${percent}%`;
        const label=document.createElement("span");label.textContent=text;
        mark.append(label);$("calendar-ticks").append(mark);
        lastRight=center+halfWidth;
      }
      if(monthly)tick.setUTCMonth(tick.getUTCMonth()+step);
      else tick.setUTCDate(tick.getUTCDate()+step);
    }
  }
  const sessions = data.sessions.map((s,i)=>{
    let knownModel="Unknown model";
    let pulseBorn=-Infinity,pulseEnd=-Infinity;
    // The model with the most recorded tokens tints the character, from birth.
    const own=new Map();
    for(const e of s.events)if(e.kind==="usage"){const m=displayModel(e.model);own.set(m,(own.get(m)||0)+sum(e));}
    const model=[...own].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]))[0]?.[0]||null;
    const partialRecord=["timing-only","activity-only"].includes(s.coverage);
    return {...s,index:i,born:story(s.start),gone:story(s.end),model,
      tint:partialRecord?MUTED:model?tintOf(model):NEUTRAL,
      events:s.events.map(e=>{
        if(e.model&&e.model!=="Unknown model")knownModel=e.model;
        const p=story(e.at);
        if(p>pulseEnd)pulseBorn=p;
        pulseEnd=p+PULSE;
        return {...e,p,pulseBorn,knownModel};
      })};
  });
  const byId=new Map(sessions.map(s=>[s.id,s]));
  // You start agents; agents start sub-agents. Only those that used access count as identities.
  const isSub=s=>s.role==="subagent"&&s.parent!==s.id&&byId.has(s.parent);
  const families=new Map();
  for(const s of sessions)if(isSub(s)){
    if(!families.has(s.parent))families.set(s.parent,[]);
    families.get(s.parent).push(s);
  }
  for(const kids of families.values())kids.sort((a,b)=>a.born-b.born||a.id.localeCompare(b.id));
  // Top access per identity, by how many events reached each system.
  for(const s of sessions){
    const hits=new Map();
    for(const e of s.events)for(const name of e.access||[])hits.set(name,(hits.get(name)||0)+1);
    s.access=[...hits].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).map(([name])=>name);
  }
  const SMALL_FAMILY=6;
  const clustered=parent=>(families.get(parent)?.length||0)>SMALL_FAMILY;
  const inCluster=s=>isSub(s)&&clustered(s.parent);
  // Started counts follow the recorded role, as in the export's identity summary.
  const roleSub=s=>s.role==="subagent";
  const agentPrefix=[0],helperPrefix=[0];
  for(const s of sessions){
    agentPrefix.push(agentPrefix.at(-1)+(roleSub(s)?0:1));
    helperPrefix.push(helperPrefix.at(-1)+(roleSub(s)?1:0));
  }
  const countUpTo=(list,p)=>{let lo=0,hi=list.length;while(lo<hi){const m=(lo+hi)>>1;if(list[m]<=p)lo=m+1;else hi=m;}return lo;};
  const CHANNEL_NAMES={connector:"a connector",cli:"the command line",local:"this computer",web:"the public web"};
  const CHANNEL_SHORT={connector:"Connector",cli:"Command line",local:"Local",web:"Web"};
  const links=data.links.map(l=>({...l,p:story(l.at),life:FLIGHT}));
  const events=allEvents.map(e=>({...e,p:story(e.at)}));
  const prefix=[{input:0,output:0,cache:0,total:0}];
  for(const e of events){
    const prev=prefix[prefix.length-1],cache=(e.cacheRead||0)+(e.cacheWrite||0);
    prefix.push({input:prev.input+(e.input||0)+cache,output:prev.output+(e.output||0),
      cache:prev.cache+cache,total:prev.total+sum(e)});
  }
  /* ---------- Identities: the logins agents use ----------
     An identity is a login an agent authenticates with: your user account, a
     command-line login or a connector login. A browser session is not one.
     Agents and sub-agents are the actors that use them. The scanner exports the
     list (name, kind, how many agents and sub-agents used it, in display order)
     and tags each event with the positions of the identities it used (idn), so
     the live counter joins each identity at its first use and ends exactly at the
     exported count. Rewind never sees the keys or tokens themselves. */
  const ID_KINDS={account:"The agent runs as you on this computer.",cli:"Command-line login",connector:"Connector login"};
  const ACCOUNT_LABELS=new Set(["Shell","Files","Agents","Docker","Local Git"]);
  const CLI_LABELS={"Git credentials":"Git remotes","GitHub CLI token":"GitHub","SSH keys":"Remote hosts",
    "AWS credentials":"AWS","Google Cloud credentials":"Google Cloud","Azure credentials":"Azure",
    "Kubernetes credentials":"Kubernetes","Terraform credentials":"Terraform","Snowflake credentials":"Snowflake"};
  const CLI_BY_LABEL=Object.fromEntries(Object.entries(CLI_LABELS).map(([n,l])=>[l,n]).reverse());
  // Generic line icons for the identities without a product logo.
  const USER_ICON={type:"stroke",d:"M12 3.5a4 4 0 1 0 0 8a4 4 0 1 0 0-8z M4.5 20.5c1-4 4-6.5 7.5-6.5s6.5 2.5 7.5 6.5"};
  const KEY_ICON={type:"stroke",d:"M8 3.5a4.5 4.5 0 1 0 0 9a4.5 4.5 0 1 0 0-9z M11.2 11.2L20.5 20.5 M15.5 15.5l2.5-2.5 M18 18l2-2"};
  // Older exports without idn: what one identity looks like on an event.
  function identityMatcher(entry){
    if(entry.kind==="account")return e=>(e.access||[]).some(l=>ACCOUNT_LABELS.has(l));
    if(entry.kind==="cli"){const label=CLI_LABELS[entry.name];return label?e=>e.via?.[label]==="cli":()=>false;}
    const named=/^(.+) connector$/.exec(entry.name);
    const label=named&&!entry.unnamed?named[1]:"Other connectors";
    return e=>e.via?.[label]==="connector";
  }
  function identityIcon(entry){
    if(entry.kind==="account")return USER_ICON;
    if(entry.kind==="cli")return CLI_LABELS[entry.name]?accessIcon(CLI_LABELS[entry.name]):KEY_ICON;
    const named=/^(.+) connector$/.exec(entry.name);
    return named&&Logos.accessLabels.includes(named[1])?accessIcon(named[1]):accessIcon("Other connectors");
  }
  const cleanName=v=>typeof v==="string"&&v.length&&v.length<=60&&!/[\\/]/.test(v);
  // Exports without a list: one identity per login seen in the access labels.
  function deriveIdentities(){
    const found=new Map();
    const add=(key,name,kind,sid)=>{if(!found.has(key))found.set(key,{name,kind,sids:new Set()});found.get(key).sids.add(sid);};
    for(const s of sessions)for(const e of s.events)for(const label of e.access||[]){
      const via=e.via?.[label];
      if(ACCOUNT_LABELS.has(label))add("account","Your user account","account",s.id);
      else if(via==="cli"&&CLI_BY_LABEL[label])add("cli:"+label,CLI_BY_LABEL[label],"cli",s.id);
      else if(via==="connector"&&label!=="Other connectors"&&label!=="Browser control"&&!LOCAL_PLACES.has(label))add("mcp:"+label,`${label} connector`,"connector",s.id);
    }
    return [...found.values()].map(v=>({name:v.name,kind:v.kind,agents:v.sids.size}))
      .sort((a,b)=>b.agents-a.agents||a.name.localeCompare(b.name,"en",{numeric:true}));
  }
  // Keep the export's order: idn positions follow it.
  const exportedIds=data.identities&&Array.isArray(data.identities.list)?data.identities.list.map(x=>{
    const used=Number.isFinite(x?.usedBy)?x.usedBy:x?.agents;
    if(!(x&&cleanName(x.name)&&ID_KINDS[x.kind]&&Number.isFinite(used)&&used>=0))return null;
    const entry={name:x.name,kind:x.kind,agents:Math.round(used)};
    // A connector Rewind could not name. Older exports gave these numbered names.
    if(x.kind==="connector"&&(x.named===false||/^Connector \d+$/.test(x.name)))entry.unnamed=true;
    return entry;
  }):null;
  const identityList=exportedIds?exportedIds.filter(Boolean):deriveIdentities();
  const byPosition=exportedIds?exportedIds.map(x=>x?identityList.indexOf(x):-1):[];
  const tagged=exportedIds&&allEvents.some(e=>Array.isArray(e.idn));
  // First use per agent, per identity, in replay seconds, and each agent's identities.
  {
    const firsts=identityList.map(()=>new Map()),matchers=tagged?null:identityList.map(identityMatcher);
    for(const e of events){
      if(tagged){
        for(const n of Array.isArray(e.idn)?e.idn:[]){const i=byPosition[n];if(i>=0&&!firsts[i].has(e.sid))firsts[i].set(e.sid,e.p);}
      }else if((e.access||[]).length)matchers.forEach((match,i)=>{if(!firsts[i].has(e.sid)&&match(e))firsts[i].set(e.sid,e.p);});
    }
    const lastP=events.length?events.at(-1).p:0;
    identityList.forEach((entry,i)=>{
      entry.uses=[...firsts[i].values()].sort((a,b)=>a-b);entry.sids=new Set(firsts[i].keys());entry.firstBy=firsts[i];
      entry.at=entry.uses[0]??lastP;entry.index=i;
      entry.icon=identityIcon(entry);
    });
  }
  const identityTimes=identityList.map(x=>x.at).sort((a,b)=>a-b);
  const identityTotal=exportedIds&&Number.isFinite(data.identities.count)?Math.max(identityList.length,Math.round(data.identities.count)):identityList.length;
  // How many agents and sub-agents had used an identity by a moment, never above the export's count.
  const identityAgentsAt=(entry,p)=>Math.min(entry.agents,countUpTo(entry.uses,p));
  /* Connectors Rewind cannot name are never listed one by one: they share one row
     with the number of logins and how many agents and sub-agents used any of them.
     Each one is still its own identity in the total. */
  const unnamedIds=identityList.filter(x=>x.unnamed);
  const UNNAMED_NOTE="Connectors you added in Claude. Rewind cannot read their names.";
  // The group row is always plural, so its title never changes mid-story; one item in a
  // hover card stays singular.
  const unnamedTitle=n=>n===1?"Other Claude connector":"Other Claude connectors";
  const unnamedUses=(()=>{const first=new Map();
    for(const x of unnamedIds)for(const [sid,p] of x.firstBy)if(!first.has(sid)||p<first.get(sid))first.set(sid,p);
    return [...first.values()].sort((a,b)=>a-b);})();
  const unnamedExport=data.identities&&data.identities.unnamedConnectors;
  const unnamedUsedBy=Number.isFinite(unnamedExport?.usedBy)?Math.round(unnamedExport.usedBy)
    :Math.max(unnamedUses.length,...unnamedIds.map(x=>x.agents),0);
  // The rows shown at a moment (Infinity: the final list), most used first.
  function identityRows(p){
    const final=p===Infinity;
    const rows=identityList.filter(x=>!x.unnamed&&x.at<=p).map(x=>({entry:x,agents:final?x.agents:Math.max(1,identityAgentsAt(x,p))}));
    const seen=unnamedIds.filter(x=>x.at<=p);
    if(seen.length){
      const agents=final?unnamedUsedBy:Math.max(1,Math.min(unnamedUsedBy,countUpTo(unnamedUses,p)));
      rows.push({entry:{name:unnamedTitle(2),kind:"connector",group:true,logins:seen.length,
        icon:accessIcon("Other connectors"),index:Math.min(...seen.map(x=>x.index))},agents});
    }
    return rows.sort((a,b)=>b.agents-a.agents||a.entry.index-b.entry.index);
  }
  // The identities one agent used, in words, with unnamed connectors as one item.
  function identityWords(sid){
    const used=identityList.filter(x=>x.sids.has(sid)),other=used.filter(x=>x.unnamed).length;
    const words=used.filter(x=>!x.unnamed).map(x=>x.name);
    if(other)words.push(other===1?unnamedTitle(1):`${unnamedTitle(other)} (${exact(other)})`);
    return {count:used.length,words};
  }
  /* ---------- Systems: the access story ----------
     Identities and systems were one dataset shown twice. The screens
     now tell one story: the systems outside this computer your agents reached, and
     how they got in (a connector, the command line). Only named systems count, as
     in rewind.py; places on this computer and the web are shown, never counted.
     The live counter and the access ring join each system at its first use and end
     exactly at the exported numbers. */
  const systemSummary=data.identities&&data.identities.systems&&typeof data.identities.systems==="object"?data.identities.systems:null;
  const countedSystem=name=>{const v=systemSummary&&systemSummary[name];return typeof v?.counted==="boolean"?v.counted:!LOCAL_PLACES.has(name);};
  const systemReach=new Map();  // name -> {firsts: sid -> p, at, firstAt}
  for(const e of events)for(const name of e.access||[]){
    if(!countedSystem(name))continue;
    let entry=systemReach.get(name);
    if(!entry){entry={firsts:new Map(),at:e.p,firstAt:e.at};systemReach.set(name,entry);}
    if(!entry.firsts.has(e.sid))entry.firsts.set(e.sid,e.p);
  }
  const finalSystemAgents=name=>{
    const v=systemSummary&&systemSummary[name],n=Number(v&&(v.agents??v.identities));
    return Number.isFinite(n)&&n>0?Math.round(n):(systemReach.get(name)?.firsts.size||0);
  };
  const lastEventP=events.length?events.at(-1).p:0;
  // Every counted system, most used first: the ring, the counter and the lists share this order.
  const systemOrder=[...new Set([...(systemSummary?Object.keys(systemSummary).filter(countedSystem):[]),...systemReach.keys()])]
    .filter(name=>finalSystemAgents(name)>0)
    .map(name=>{const r=systemReach.get(name);return {name,agents:finalSystemAgents(name),
      uses:r?[...r.firsts.values()].sort((a,b)=>a-b):[],at:r?r.at:lastEventP,firstAt:r?r.firstAt:data.end};})
    .sort((a,b)=>b.agents-a.agents||a.name.localeCompare(b.name));
  const systemTotal=Number.isFinite(data.identities?.systemCount)?Math.round(data.identities.systemCount):systemOrder.length;
  // One time per counted system; a system the export counts but no event names joins at the end.
  const systemTimes=systemOrder.map(x=>x.at).sort((a,b)=>a-b);
  while(systemTimes.length<systemTotal)systemTimes.push(lastEventP);
  // Agents and sub-agents that had used a system by a moment, never above the export's count.
  const systemAgentsAt=(sys,p)=>p>=lastEventP?sys.agents:Math.min(sys.agents,Math.max(1,countUpTo(sys.uses,p)));
  // "Acted as you": the agents and sub-agents that used your user account on this computer.
  const accountEntry=identityList.find(x=>x.kind==="account")||null;
  const asYouAt=p=>accountEntry?(p===Infinity||p>=lastEventP?accountEntry.agents:identityAgentsAt(accountEntry,p)):0;
  // The count includes sub-agents, and it sits beside "Agents started", so it says so.
  const asYouLine=n=>`${exact(n)} ${Math.round(n)===1?"agent or sub-agent":"agents and sub-agents"} acted as you on this computer.`;

  let position=0,playing=false,started=false,speed=1,lastFrame=0,lastUI=-1,visible=[];
  let storyOpen=false,storyResume=false;  // the story cards between the replay and the card page
  let mapOpen=false;  // The access map, between the replay and the pack
  // Video only: the part playing after the replay, on the video clock (null on screen).
  // {kind: "map" | "pack" | "share" | "card", t: seconds into it, length}
  let videoPart=null;
  let animT=0;  // frame clock for counter motion; it stops with manual pause
  let wallT=0;  // frame clock that never pauses: the card's motion on the summary page
  let ringT=0;  // the dot rings' clock: moves on the landing and while playing, stops with manual pause
  const canvas=$("universe"),ctx=canvas.getContext("2d");
  let width=900,height=650,timelineWidth=0,lastCursor=-1,dpr=1;
  const counters={tokens:0,agents:0,helpers:0,systems:0};
  // Stop mid-flight, so the highlight catches the message between the two agents.
  const firstAt=pacing.milestones.find(m=>m.kind==="message")?.p??null;
  const firstUsage=events.find(e=>e.kind==="usage"&&byId.has(e.sid))||null;
  const coverageFrom=typeof data.fullUsageFrom==="number"&&sessions.length?data.fullUsageFrom:null;
  // Story bands. The first agent gets a cinematic landing; the rest share one top lane.
  const beats=[];
  const arrivals=new Map(),legendEntries=[];
  for(const milestone of pacing.milestones){
    const beat={...milestone,done:false};
    if(beat.kind==="harness"){
      arrivals.set(beat.harness,story(beat.at));
      const name=harnessLabel(beat.harness),logo=Logos.svg(Logos.harnessIcon(beat.harness),"title-logo");
      Object.assign(beat,{name,
        title:beat.opening?`<span>It Starts with</span> <em>${name}</em>`:`<span class="named">${logo}${name}</span> <em>Shows Up</em>`,
        body:beat.opening?"The earliest agent in this replay. Each kind of agent gets its own ring around you.":"A new kind of agent. It gets its own ring around you."});
    }else if(beat.kind==="message")Object.assign(beat,{name:"Agents talked",
      title:"Your Agents <em>Talked</em>",
      body:"One agent asked to send a message to another. This is called A2A, agent to agent."});
    else if(beat.kind==="helpers"){
      const many=beat.count!==1;
      Object.assign(beat,{name:"Sub-agents",glow:"helpers-counter",
        // The title never runs ahead of the counter it spotlights. The
        // band opens at the first sub-agent; the total for this agent is in the body.
        title:many?"Your Agent Starts <em>Sub-agents</em>":"Your Agent Starts a <em>Sub-agent</em>",
        body:many?(beat.swarm?`It starts ${exact(beat.count)} in all. Watch them join the agent that started them.`
          :`It starts ${exact(beat.count)} in all, each to do part of the work.`)
          :"A sub-agent is an agent started by another agent to do part of the work."});
    }
    else if(beat.kind==="coverage")Object.assign(beat,{glow:"models",name:"Fuller counts",
      title:"The Numbers Get <em>Clearer</em>",
      body:"From here, most sessions have AI token counts and model names."});
    beats.push(beat);
  }
  beats.sort((a,b)=>a.p-b.p);
  beats.forEach((beat,i)=>{beat.index=i;beat.chip=`${date(beat.at,{month:"long",day:"numeric"})}, milestone ${i+1} of ${beats.length}`;});
  // The date reads like a calendar page. The day is a large
  // serif number; the opening adds month and year, later bands add one bar per milestone.
  function fillDate(el,beat){
    const day=element("b","date-day",date(beat.at,{day:"numeric"}));
    const words=element("span","date-words");
    words.append(element("span","",date(beat.at,{month:"long"})));
    if(beat.opening)words.append(element("span","",date(beat.at,{year:"numeric"})));
    el.replaceChildren(day,words);
    if(!beat.opening){
      const pips=element("span","date-pips");
      beats.forEach((b,i)=>pips.append(element("i",i<=beat.index?"on":"")));
      el.append(pips);
    }
    el.setAttribute("aria-label",beat.opening?date(beat.at,{month:"long",day:"numeric",year:"numeric"}):beat.chip);
  }
  const openingBeat=beats.find(b=>b.opening);
  // Play skips the bare stretch before the opening band, so the run is that much shorter.
  const playSeconds=Math.max(0,pacing.estimatedPlaybackSeconds-(openingBeat?openingBeat.p:0));
  // Ticks sit on the timeline from the start; the name appears once passed.
  for(const beat of beats){
    const node=element("span","beat-mark");
    node.style.left=`${clamp(beat.p/railEnd,0,1)*100}%`;
    node.append(element("b","",beat.name),element("i"));
    beat.node=node;
    $("beat-marks").append(node);
  }
  let labelsPassed=-1;
  function layoutBeatLabels(force=false){
    const passed=beats.filter(beat=>position>=beat.p);
    if(!force&&labelsPassed===passed.length)return;
    labelsPassed=passed.length;
    const rail=$("beat-marks").clientWidth||1;
    const taken=[];
    for(const beat of beats)beat.node.classList.add("no-label");
    // Recent story beats claim space first; every tick stays even without its name.
    const order=[...passed.filter(b=>b.kind!=="harness").reverse(),...passed.filter(b=>b.kind==="harness").reverse()];
    for(const beat of order){
      const x=clamp(beat.p/railEnd,0,1)*rail,half=beat.node.firstChild.offsetWidth/2;
      beat.labelX=x;beat.labelHalf=half;
      const crowded=x-half<0||x+half>rail||taken.some(([lo,hi])=>x-half<hi+12&&x+half>lo-12);
      beat.node.classList.toggle("no-label",crowded);
      if(!crowded)taken.push([x-half,x+half]);
    }
  }
  const hold={active:false,pause:false,elapsed:0,duration:4.5,beat:null,hovered:false,skip:null};
  let landingSpot=null,youSpot=null;

  /* ---------- Layout: one labelled ring per kind of agent, around You ---------- */
  const harnessOrder=[...new Set(sessions.filter(s=>!isSub(s)).map(s=>s.harness))]
    .sort((a,b)=>(arrivals.get(a)??Infinity)-(arrivals.get(b)??Infinity)||a.localeCompare(b));
  const harnessCount=new Map(harnessOrder.map(h=>[h,sessions.filter(s=>!isSub(s)&&s.harness===h).length]));
  const fixedLocations=new Map();
  // r: badge radius of an agent, sub: of a sub-agent; agent/helper: half the room
  // each needs; dot: one star in a crowd of sub-agents.
  let rings=[],stage=null,layoutViewport="",compactScene=false,sizes={r:19,sub:12,agent:22,helper:14,dot:3,mini:4};
  const visibleEnd=s=>partialSession(s)?(s.events.at(-1)?.p??s.born)+PULSE:Math.max(s.gone+.7,s.born+PULSE);
  function ellipsePoints(ring,count){
    // Equal arc-length points, so neighbours on a wide ellipse sit evenly apart.
    const samples=[],n=720;let length=0,prev=null;
    for(let i=0;i<=n;i++){
      const a=-Math.PI/2+i/n*Math.PI*2,p={x:ring.cx+Math.cos(a)*ring.rx,y:ring.cy+Math.sin(a)*ring.ry,a};
      if(prev)length+=Math.hypot(p.x-prev.x,p.y-prev.y);
      p.len=length;samples.push(p);prev=p;
    }
    const points=[];let j=0;
    for(let k=0;k<count;k++){
      const target=k/count*length;
      while(j<samples.length-1&&samples[j].len<target)j++;
      points.push({x:samples[j].x,y:samples[j].y,a:samples[j].a});
    }
    return {points,length};
  }
  const angleGap=(a,b)=>{const d=Math.abs(((a-b)%(Math.PI*2)+Math.PI*3)%(Math.PI*2)-Math.PI);return d;};
  // Crowds of sub-agents: a small cloud of pixel stars on tight rings around
  // their parent, one star per sub-agent up to a cap, then counted in a pill.
  function crowdSlots(home,out,count){
    const cap=width<=720?40:84,slots=[],step=sizes.mini*2;
    let radius=sizes.r+8,ringIndex=0;
    const want=Math.min(count,cap);
    while(slots.length<want){
      const room=Math.max(8,Math.floor(Math.PI*2*radius/step)),n=Math.min(room,want-slots.length);
      const rnd=random(hash(`${ringIndex}|${count}`));
      for(let i=0;i<n;i++){
        // A little deterministic scatter, so the ring reads as stars, not beads.
        const a=out+Math.PI/2+(i+(ringIndex%2)*.5)/n*Math.PI*2+(rnd()-.5)*.08,d=radius+(rnd()-.5)*3;
        slots.push({x:Math.round(home.x+Math.cos(a)*d),y:Math.round(home.y+Math.sin(a)*d),twinkle:rnd()});
      }
      radius+=sizes.mini*2;ringIndex++;
    }
    return {dots:slots,outer:radius-sizes.mini};
  }
  function familyGeometry(parent,home){
    const kids=families.get(parent.id)||[];
    if(!kids.length)return {footprint:sizes.agent};
    const out=Math.atan2(home.y-youSpot.y,(home.x-youSpot.x)/Math.max(.5,stage.aspect));
    if(kids.length<=SMALL_FAMILY){
      const reach=sizes.r+sizes.sub+(width<=720?10:16),right=stage.sceneRight??width;
      // Fan out away from You; near an edge, turn the fan back onto the screen.
      const fan=base=>kids.map((kid,j)=>{const a=base+(j-(kids.length-1)/2)*.8;
        return {x:Math.round(home.x+Math.cos(a)*reach),y:Math.round(home.y+Math.sin(a)*reach)};});
      const fits=spots=>spots.every(p=>p.x-sizes.sub>=16&&p.x+sizes.sub<=right&&p.y-sizes.sub>=stage.top-12&&p.y+sizes.sub<=stage.bottom+12);
      let spots=fan(out);
      for(const turn of [Math.PI/2,-Math.PI/2,Math.PI]){if(fits(spots))break;spots=fan(out+turn);}
      if(!fits(spots))spots=fan(out);
      kids.forEach((kid,j)=>fixedLocations.set(kid.id,spots[j]));
      return {footprint:reach+sizes.helper+2};
    }
    const {dots,outer}=crowdSlots(home,out,kids.length),shown=dots.length;
    kids.forEach((kid,i)=>fixedLocations.set(kid.id,dots[i%shown]));
    clusterGeometry.set(parent.id,{dots,outer,out,shown});
    return {footprint:outer+4};
  }
  const clusterGeometry=new Map();
  function layoutAgents(){
    const viewport=`${width}x${height}`;
    if(layoutViewport===viewport)return;
    // Landscape phones (500 px tall or less) use the side panel layout, as on desktop.
    const mobile=width<=720&&height>500,aside=document.querySelector("aside");
    const panel=aside.getBoundingClientRect();
    // Logo badges: agents, smaller sub-agents, and star clouds for crowds.
    sizes=mobile?{r:14,sub:9,agent:16,helper:11,dot:3,mini:3.5}:{r:19,sub:12,agent:22,helper:14,dot:3,mini:4};
    // The story lane: measure every band once, so the scene starts below the tallest.
    const probe=$("milestone").cloneNode(true);
    probe.removeAttribute("id");probe.classList.remove("hidden","cinematic");
    Object.assign(probe.style,{visibility:"hidden",pointerEvents:"none"});probe.setAttribute("aria-hidden","true");
    probe.querySelectorAll("[id]").forEach(el=>el.removeAttribute("id"));
    // The art canvas is sized by its id in CSS; keep that size on the copy, or a
    // default 300px canvas squeezes the text and the lane comes out far too tall.
    const art=getComputedStyle($("milestone-art"));
    Object.assign(probe.querySelector("canvas").style,{width:art.width,height:art.height,display:art.display});
    const card=probe.querySelector(".milestone-card");
    card.style.removeProperty("transform");card.style.removeProperty("opacity");
    document.body.append(probe);
    let laneBottom=mobile?76:96,bandLeft=0,bandRight=width;
    for(const beat of beats){
      if(beat.opening)continue;
      fillDate(probe.querySelector(".eyebrow"),beat);
      probe.querySelector("h2").innerHTML=beat.title;
      probe.querySelector("p").textContent=beat.body+(beat.kind==="message"?" About A2A":"");
      const box=card.getBoundingClientRect();
      laneBottom=Math.max(laneBottom,box.bottom);bandLeft=box.left;bandRight=box.right;
    }
    if(beats.every(b=>b.opening)){const box=card.getBoundingClientRect();laneBottom=Math.max(laneBottom,box.top);}
    probe.remove();
    const left=mobile?16:48,right=mobile?width-16:Math.max(240,panel.left-40);
    // Below the legend when it shows; short screens hide it and gain that room.
    const legendShown=getComputedStyle(document.querySelector(".scene-bottom")).display!=="none";
    // Landscape phones (500 px tall or less) have no room for a band
    // lane, so the band overlays the top of the scene and the stage runs from the
    // header to just above the date pill.
    const flat=!mobile&&height<=500;
    if(flat)laneBottom=Math.min(laneBottom,(parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--header"))||88)+8);
    const pill=$("timeline-label").getBoundingClientRect().top||height-156;
    const top=laneBottom+(mobile?22:flat?8:30),bottom=mobile?Math.max(top+80,panel.top-18):flat?Math.max(top+110,pill-16):Math.max(top+200,height-(legendShown?212:168));
    // Short scenes use the smaller badges, as on phones.
    compactScene=mobile||bottom-top<300;
    if(compactScene)sizes={r:14,sub:9,agent:16,helper:11,dot:3,mini:3.5};
    const cx=(left+right)/2,cy=(top+bottom)/2;
    // The rings always fit inside the stage, however flat that makes them.
    const FULL_RX=Math.max(80,(right-left)/2-sizes.agent-6),FULL_RY=Math.max(14,(bottom-top)/2-sizes.agent-6);
    // The systems are on the access map after the replay, so the agent
    // orbits fill the stage again.
    const RX=FULL_RX,RY=FULL_RY;
    stage={left,right,top,bottom,cx,cy,RX,RY,aspect:RX/RY,bandLeft,bandRight};
    youSpot={x:cx,y:cy};
    // Rings: fewest agents inside, most outside. Extra kinds share the inner ring.
    const minGap=mobile?28:36,maxRings=Math.max(1,Math.min(5,Math.floor(RY*.64/minGap)+1));
    const ascending=[...harnessOrder].sort((a,b)=>harnessCount.get(a)-harnessCount.get(b)||
      (arrivals.get(a)??0)-(arrivals.get(b)??0));
    const R=Math.min(maxRings,ascending.length)||1;
    const groups=Array.from({length:R},()=>[]);
    const shared=ascending.length-R+1;
    ascending.forEach((h,i)=>groups[Math.max(0,i-shared+1)].push(h));
    rings=groups.map((group,k)=>{
      // The inner ring always leaves room around You, at least at its sides.
      const inner=clamp((sizes.r+(mobile?40:50)+sizes.agent+6)/RX,.38,.7),f=R===1?.82:inner+(1-inner)*k/(R-1);
      const ring={k,cx,cy,rx:RX*f,ry:RY*f,harnesses:group,segments:[]};
      const spacing=sizes.agent*2+(mobile?8:12);
      const {points,length}=ellipsePoints(ring,1);
      const count=Math.max(6,Math.floor(length/spacing));
      ring.slots=ellipsePoints(ring,count).points;
      // Segments split a shared ring by agent count; a lone kind owns the circle.
      const weights=group.map(h=>Math.max(1,harnessCount.get(h))),all=weights.reduce((a,b)=>a+b,0);
      let start=-Math.PI/2;
      group.forEach((h,i)=>{
        const span=Math.PI*2*weights[i]/all;
        ring.segments.push({harness:h,from:start,to:start+span});start+=span;
      });
      void points;
      return ring;
    });
    // Ring labels: logo and name on each ring, upper-left first, moved along the
    // ring until they clear You, the other labels and the counters panel.
    const sceneRight=mobile?width-16:panel.left-12;
    stage.sceneRight=sceneRight;
    const labelBoxes=[{x:cx-34,y:cy-30,w:68,h:76}];
    const overlaps=(a,b)=>a.x<b.x+b.w+6&&a.x+a.w+6>b.x&&a.y<b.y+b.h+4&&a.y+a.h+4>b.y;
    ctx.font=canvasFont(15,500);
    // A very flat stage (short landscape) has no room for a name pill beside its agents:
    // the pill would sit on them. The real logos and the hover card name each agent there.
    const roomForLabels=RY>=2*sizes.agent+34;
    for(const ring of [...rings].reverse()){
      if(!roomForLabels){ring.labels=ring.segments.map(()=>null);continue;}
      ring.labels=ring.segments.map(seg=>{
        const text=harnessLabel(seg.harness),w=Math.ceil(ctx.measureText(text).width)+42,h=28;
        const base=ring.segments.length===1?Math.PI+.42:(seg.from+seg.to)/2;
        // Least overlap wins; a free spot ends the search.
        const area=(a,b)=>Math.max(0,Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x)+6)*Math.max(0,Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y)+4);
        let best=null,bestCost=Infinity;
        for(const step of [0,-.3,.3,-.6,.6,-.9,.9,-1.2,1.2,Math.PI,Math.PI-.5,Math.PI+.5]){
          const a=base+step,x=ring.cx+Math.cos(a)*ring.rx,y=ring.cy+Math.sin(a)*ring.ry;
          const box={harness:seg.harness,text,x:clamp(x-w/2,16,sceneRight-w),y:y-h/2,w,h,a};
          const cost=labelBoxes.reduce((t,o)=>t+(overlaps(box,o)?area(box,o):0),0)+(box.y<stage.top-10?1e4:0);
          if(cost<bestCost){best=box;bestCost=cost;}
          if(!cost)break;
        }
        labelBoxes.push(best);
        return best;
      });
    }
    // Slots under a label are dropped, unless that would leave a ring too few.
    const allLabels=labelBoxes.slice(1).filter(b=>b.text);
    for(const ring of rings){
      const need=ring.harnesses.reduce((t,h)=>t+Math.min(4,harnessCount.get(h)||0),0);
      const free=ring.slots.filter(p=>allLabels.every(l=>
        p.x+sizes.agent+4<l.x||p.x-sizes.agent-4>l.x+l.w||p.y+sizes.agent+4<l.y||p.y-sizes.agent-4>l.y+l.h));
      if(free.length>=Math.max(need,ring.segments.length*2))ring.slots=free;
    }
    fixedLocations.clear();clusterGeometry.clear();
    const placed=[];
    const beatTargets=new Set(beats.filter(b=>b.kind==="harness").flatMap(b=>b.targets||[]));
    const seenPerHarness=new Map();
    const youRoom=sizes.r+(mobile?40:50);
    for(const s of sessions){
      if(isSub(s))continue;
      const ring=rings.find(r=>r.harnesses.includes(s.harness))||rings.at(-1);
      const seg=ring.segments.find(x=>x.harness===s.harness)||ring.segments[0];
      const index=seenPerHarness.get(s.harness)||0;seenPerHarness.set(s.harness,index+1);
      const mid=(seg.from+seg.to)/2,span=seg.to-seg.from;
      // The agent a band introduces sits at the top of its ring, right under the band.
      const preferred=beatTargets.has(s.id)?(span>=Math.PI*1.99?-Math.PI/2:mid)
        :seg.from+span*((index*.618034+.11)%1);
      const kids=families.get(s.id)||[];
      const from=s.born-.3,to=Math.max(visibleEnd(s),...kids.map(visibleEnd))+.6;
      const inSegment=p=>span>=Math.PI*1.99||angleGap(p.a,mid)<=span/2+.01;
      // An agent a band names takes the highest free slot of its segment, closest to the band.
      const candidates=ring.slots.filter(inSegment).sort(beatTargets.has(s.id)?(p,q)=>p.y-q.y||angleGap(p.a,preferred)-angleGap(q.a,preferred)
        :(p,q)=>angleGap(p.a,preferred)-angleGap(q.a,preferred));
      let best=null,bestScore=-Infinity;
      // Room for the agent plus its helpers, so families never overlap.
      const fp=kids.length?(kids.length<=SMALL_FAMILY?sizes.r+sizes.sub*2+18:
        crowdSlots({x:0,y:0},0,kids.length).outer+4):sizes.agent;
      for(const p of candidates.length?candidates:ring.slots){
        // On a very flat stage nothing clears You; then keeping agents apart matters more.
        const youScore=Math.hypot(p.x-youSpot.x,p.y-youSpot.y)-fp-youRoom;
        let score=youScore<0?youScore*.3:youScore;
        for(const q of placed){
          if(q.to<from||q.from>to)continue;
          score=Math.min(score,Math.hypot(p.x-q.x,p.y-q.y)-fp-q.fp-4);
        }
        if(score>bestScore){best=p;bestScore=score;}
        if(score>=0)break;
      }
      best=best||{x:ring.cx,y:ring.cy-ring.ry};
      const home={x:Math.round(best.x),y:Math.round(best.y)};
      fixedLocations.set(s.id,home);
      const {footprint}=familyGeometry(s,home);
      placed.push({x:home.x,y:home.y,fp:footprint,from,to});
    }
    ringLayerKey="";
    layoutViewport=viewport;
  }
  function seenIndex(){
    let lo=0,hi=sessions.length;
    while(lo<hi){const mid=(lo+hi)>>1;if(sessions[mid].born<=position)lo=mid+1;else hi=mid;}
    return lo;
  }
  // Running totals per model, advanced with the cursor and rebuilt on rewind.
  const modelTotals=new Map();
  const modelRows=new Map();
  let modelCursor=0;
  function modelUsage(){
    const c=cursor();
    if(c<modelCursor){modelTotals.clear();modelCursor=0;}
    for(;modelCursor<c;modelCursor++){
      const e=events[modelCursor];
      if(e.kind==="usage"){const m=displayModel(e.model);modelTotals.set(m,(modelTotals.get(m)||0)+sum(e));}
    }
    return [...modelTotals].filter(([,v])=>v>0).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));
  }
  // Each bar carries its model's tint, the same tint as that model's characters.
  function drawModelBars(){
    const limit=width<=720?3:5;
    const all=modelUsage(),rows=all.slice(0,limit),list=$("model-bars");
    const rest=all.slice(limit).reduce((a,[,v])=>a+v,0);
    if(rest)rows.push([otherModels,rest]);
    const top=rows.length?rows[0][1]:1;
    const keep=new Set(rows.map(([model])=>model));
    for(const [model,state] of modelRows)if(!keep.has(model)){
      state.row.remove();modelRows.delete(model);
    }
    for(const [index,[model,value]] of rows.entries()){
      let state=modelRows.get(model);
      if(!state){
        const row=element("div","model-row"),track=element("div","model-track");
        const fill=element("div",`model-fill${model===otherModels?" other":""}`),label=element("span","model-value");
        if(model!==otherModels)fill.style.background=tintOf(model);
        row.append(element("span","model-name",model),track,label);track.append(fill);
        state={row,fill,label,width:0,target:0};modelRows.set(model,state);
      }
      state.target=Math.max(2,value/top*100);
      state.label.textContent=compact(value);
      if(list.children[index]!==state.row)list.insertBefore(state.row,list.children[index]||null);
    }
    $("models").classList.toggle("hidden",!rows.length&&!partial);
  }
  // Distinct agents per system so far, advanced like the model totals.
  const accessSeen=new Map(),accessRows=new Map();
  let accessCursor=0,accessOpen=false;
  // Each system also keeps which agents reached it through which channel.
  function accessUsage(){
    const c=cursor();
    if(c<accessCursor){accessSeen.clear();accessCursor=0;}
    for(;accessCursor<c;accessCursor++){
      const e=events[accessCursor];
      for(const name of e.access||[]){
        if(!accessSeen.has(name))accessSeen.set(name,{ids:new Set(),via:new Map()});
        const entry=accessSeen.get(name),channel=e.via?.[name];
        entry.ids.add(e.sid);
        if(CHANNEL_NAMES[channel]){
          if(!entry.via.has(channel))entry.via.set(channel,new Set());
          entry.via.get(channel).add(e.sid);
        }
      }
    }
    // Named systems first, then places on this computer and the web.
    return [...accessSeen].map(([name,{ids,via}])=>[name,ids.size,
      [...via].map(([channel,set])=>[channel,set.size]).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]))])
      .sort((a,b)=>LOCAL_PLACES.has(a[0])-LOCAL_PLACES.has(b[0])||b[1]-a[1]||a[0].localeCompare(b[0]));
  }
  // How many access rows fit in the counters panel without clipping one mid-row.
  // Measured again only when the viewport or the parts above the list change, so the
  // replay and the video never force a layout on every frame.
  // One row and its gap; the panel's CSS sets it (--access-row) for each screen size.
  let ACCESS_ROW=42;
  let roomKey="",roomValue=0;
  function accessRoom(){
    const key=`${innerWidth}x${innerHeight}|${accessOpen}|${$("models").className}|${$("model-bars").childElementCount}|${$("helpers-counter").className}`;
    if(key===roomKey)return roomValue;
    const aside=document.querySelector("aside"),bars=$("access-bars");
    const box=aside.getBoundingClientRect(),style=getComputedStyle(aside);
    ACCESS_ROW=parseFloat(style.getPropertyValue("--access-row"))||42;
    const limit=box.top+(parseFloat(style.maxHeight)||box.height)-(parseFloat(style.paddingBottom)||0);
    const top=bars.getBoundingClientRect().top;
    if(!top)return 0;
    roomKey=key;roomValue=Math.max(0,limit-top);
    return roomValue;
  }
  // What agents accessed: one row per system with its logo, how it was
  // reached and how many agents and sub-agents. Rows that do not fit fold
  // into a "+N more" row that opens a scrolling list inside the panel.
  function drawAccessBars(){
    const all=accessUsage(),list=$("access-bars"),more=$("access-more");
    $("access").classList.toggle("empty",!all.length);
    if(!all.length){more.hidden=true;drawAccessPop(null);return;}
    const mobile=width<=720;
    // Open, the panel grows down to just above the timeline.
    document.querySelector("aside").classList.toggle("access-open",accessOpen&&!mobile);
    const room=mobile?0:accessRoom();
    const fit=mobile?1:Math.max(1,Math.floor((room+6)/ACCESS_ROW));
    // Phones show the top two as logo and count (the name sits in the aria label and the full list).
    const folded=mobile?all.length>2:all.length>fit;
    if(!folded&&accessOpen){accessOpen=false;document.querySelector("aside").classList.remove("access-open");}
    // See All opens the full list in the panel, scrolling in whatever
    // room there is. Only phones, with no room for it, open it as its own panel.
    const asPop=mobile;
    const inline=accessOpen&&!asPop;
    const rows=mobile?all.slice(0,2):inline?all:folded?all.slice(0,Math.max(1,fit-1)):all;
    const keep=new Set(rows.map(([name])=>name));
    // In the open list a quiet caption sets the local places apart from the
    // named systems. It leaves the list while rows are placed, so their order holds.
    if(localCaption.parentNode===list)localCaption.remove();
    for(const [name,state] of accessRows)if(!keep.has(name)){state.row.remove();accessRows.delete(name);}
    for(const [index,[name,value,via]] of rows.entries()){
      let state=accessRows.get(name);
      if(!state){
        const row=element("div","access-pill"),label=element("span","access-count"),channel=element("span","access-channel");
        row.innerHTML=Logos.svg(accessIcon(name),"access-logo");
        row.append(element("span","access-name",accessName(name)),channel,label);
        state={row,label,channel};accessRows.set(name,state);
      }
      state.label.textContent=exact(value);
      const ways=via.map(([channel])=>CHANNEL_SHORT[channel]);
      state.channel.textContent=ways.join(", ");
      state.row.setAttribute("aria-label",`${accessName(name)}: ${usedBy(value)}`+
        (via.length?`, through ${via.map(([channel])=>CHANNEL_NAMES[channel]).join(" and ")}`:""));
      if(list.children[index]!==state.row)list.insertBefore(state.row,list.children[index]||null);
    }
    const firstLocal=rows.findIndex(([name])=>LOCAL_PLACES.has(name));
    if(inline&&firstLocal>0)list.insertBefore(localCaption,accessRows.get(rows[firstLocal][0]).row);
    more.hidden=!folded;
    if(folded){
      const hidden=all.length-rows.length;
      // Phones have room for a short "+N" next to the first row.
      const shownAll=accessOpen;
      // No second "+N" beside the ring's; the link opens the whole list.
      more.textContent=shownAll?(mobile?"Hide":"See Fewer"):"See All";
      more.setAttribute("aria-label",shownAll?"See Fewer":`See all ${exact(all.length)} systems and places`);
      more.setAttribute("aria-expanded",String(accessOpen));
      more.setAttribute("aria-controls",asPop?"access-pop":"access-bars");
    }
    list.classList.toggle("open",inline);
    list.style.maxHeight=inline?`${Math.max(ACCESS_ROW,Math.floor(room-44))}px`:"";
    drawAccessPop(accessOpen&&asPop?all:null);
  }
  const LOCAL_CAPTION="This computer, the web and other agents";
  const localCaption=element("p","list-caption access-local-caption");localCaption.append(element("span","",LOCAL_CAPTION));
  let accessPopKey="";
  function drawAccessPop(all){
    const pop=$("access-pop");
    if(!all){if(!pop.hidden){pop.hidden=true;accessPopKey="";}return;}
    const asYou=asYouAt(position);
    $("access-pop-you").textContent=asYou?asYouLine(asYou):"";
    $("access-pop-you").hidden=!asYou;
    $("access-pop-empty").hidden=!!all.length;
    const key=all.map(([name,value,via])=>`${name}:${value}:${via.map(v=>v[0]).join("+")}`).join("|");
    if(key!==accessPopKey){
      accessPopKey=key;
      const firstLocal=all.findIndex(([name])=>LOCAL_PLACES.has(name));
      $("access-pop-list").replaceChildren(...all.flatMap(([name,value,via],i)=>{
        const row=element("div","access-pill");row.innerHTML=Logos.svg(accessIcon(name),"access-logo");
        row.append(element("span","access-name",accessName(name)),element("span","access-channel",via.map(([c])=>CHANNEL_SHORT[c]).join(", ")),
          element("span","access-count",exact(value)));
        row.setAttribute("aria-label",`${accessName(name)}: ${usedBy(value)}`);
        if(i===firstLocal&&i>0){const cap=element("p","list-caption access-local-caption");cap.append(element("span","",LOCAL_CAPTION));return [cap,row];}
        return [row];
      }));
    }
    const wasHidden=pop.hidden;pop.hidden=false;placePop(pop);
    if(wasHidden)pop.scrollTop=0;
    pop.classList.toggle("scrolls",pop.scrollHeight>pop.clientHeight+2);
  }
  // The full access list opens as its own panel to the left of the counters panel;
  // on phones it sits above the counter strip.
  function placePop(pop){
    if(pop.hidden)return;
    const panel=document.querySelector("aside").getBoundingClientRect();
    if(innerWidth<=720){
      Object.assign(pop.style,{left:"16px",right:"16px",width:"auto",top:"auto",bottom:`${Math.round(innerHeight-panel.top+8)}px`,
        maxHeight:`${Math.max(160,Math.round(panel.top-(parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--header"))||76)-16))}px`});
    }else{
      // The panel stops 16px above the legend row (or the timeline when the legend is hidden).
      const legend=document.querySelector(".scene-bottom"),time=document.querySelector(".time-field");
      const legendTop=legend&&legend.offsetParent&&legend.getBoundingClientRect().height?legend.getBoundingClientRect().top:Infinity;
      const floor=Math.min(innerHeight-170,legendTop-16,(time?time.getBoundingClientRect().top:innerHeight)-40);
      const w=Math.min(380,Math.round(panel.left-28));
      Object.assign(pop.style,{left:`${Math.round(panel.left-w-12)}px`,right:"auto",width:`${w}px`,bottom:"auto",
        top:`${Math.round(panel.top)}px`,maxHeight:`${Math.max(160,Math.round(floor-panel.top))}px`});
    }
  }
  /* ---------- Counters: kinetic tabular digits ---------- */
  const digitState=new Map();
  function setDigits(el,text,animate){
    let state=digitState.get(el);
    if(!state){state={text:null,spans:[],changed:[]};digitState.set(el,state);}
    if(state.text===text)return;
    if(state.spans.length!==text.length){
      state.spans=[...text].map(ch=>element("span",/\d/.test(ch)?"digit":"digit sep",ch));
      state.changed=state.spans.map(()=>-1);
      el.replaceChildren(...state.spans);
    }else{
      [...text].forEach((ch,i)=>{
        const span=state.spans[i];
        if(span.textContent===ch)return;
        span.textContent=ch;
        if(animate&&animT-state.changed[i]>.12)state.changed[i]=animT;
      });
    }
    if(!animate)state.changed.fill(-1);
    state.text=text;
  }
  function rollDigits(){
    for(const state of digitState.values())state.spans.forEach((span,i)=>{
      const k=(animT-state.changed[i])/.12;
      if(k>=0&&k<1){span.style.transform=`translateY(${(-(1-k)*.3).toFixed(3)}em)`;span.style.opacity=(.35+.65*k).toFixed(3);}
      else if(span.style.transform){span.style.transform="";span.style.opacity="";}
    });
  }
  let blinkAt=-10,shownSystems=0;
  function drawCounters(dt,snap=false){
    const seen=seenIndex();
    const targets={tokens:prefix[cursor()].total,agents:agentPrefix[seen],helpers:helperPrefix[seen],
      systems:Math.min(systemTotal,countUpTo(systemTimes,position))};
    // Counters climb at a readable pace and never leap; a pause shows exact values.
    // Frozen and exact while paused or holding a milestone.
    const still=snap||reduced||!playing||(hold.active&&hold.pause);
    const ease=tau=>still?1:1-Math.exp(-dt/tau);
    const taus={tokens:.6,agents:.7,helpers:.9,systems:.8};
    for(const key in targets){
      counters[key]+=(targets[key]-counters[key])*ease(taus[key]);
      if(Math.abs(targets[key]-counters[key])<.5)counters[key]=targets[key];
    }
    const total=Math.round(counters.systems);
    setDigits($("tokens"),exact(counters.tokens),false);
    setDigits($("systems"),exact(total),!still);
    setDigits($("sessions"),exact(counters.agents),!still);
    setDigits($("helpers"),exact(counters.helpers),!still);
    // Labels are written only when they change: rewriting a text node every frame
    // repaints it, which can shift its anti-aliasing while the replay is paused.
    const label=(id,text)=>{const el=$(id);if(el.textContent!==text)el.textContent=text;};
    label("systems-label",total===1?"system":"systems");
    if(total>shownSystems&&!still)blinkAt=animT;
    shownSystems=total;
    // A new system makes the Lime pill blink once.
    const blink=still?1:(animT-blinkAt)/.6;
    $("systems-counter").style.setProperty("--blink",blink>=0&&blink<1?(1-blink).toFixed(3):"0");
    label("agents-label",Math.round(counters.agents)===1?"Agent started":"Agents started");
    label("helpers-label",Math.round(counters.helpers)===1?"Sub-agent started":"Sub-agents started");
    $("helpers-counter").classList.toggle("empty",!helperPrefix[sessions.length]);
    rollDigits();
    const barBlend=still?1:1-Math.exp(-dt/.25);
    for(const state of modelRows.values()){
      state.width+=(state.target-state.width)*barBlend;
      state.fill.style.width=`${state.width}%`;
    }
  }
  /* ---------- Story bands ---------- */
  function showMilestone(beat){
    hold.active=true;hold.pause=beat.pause!==false;hold.elapsed=0;hold.duration=beat.duration;hold.beat=beat;hold.skip=null;beat.done=true;
    // A crowd's band plays on and stays up until the last of its sub-agents has joined.
    if(beat.swarm&&!hold.pause){const kids=families.get(beat.parent)||[];
      if(kids.length)hold.duration=clamp(kids.at(-1).born-beat.p+1,beat.duration,beat.duration+8);}
    $("milestone").classList.remove("hidden");
    $("milestone").classList.toggle("cinematic",!!beat.opening);
    $("milestone").dataset.kind=beat.kind;
    $("milestone-card").style.removeProperty("opacity");
    $("milestone-card").style.removeProperty("transform");
    $("milestone-body").style.removeProperty("transform");
    fillDate($("milestone-date"),beat);
    $("milestone-title").innerHTML=beat.title;
    $("milestone-context").textContent=beat.body;
    if(beat.kind==="message"){
      // A short way to read more, the same documentation link as in About.
      const link=$("agent-communication-link").cloneNode(true);
      link.removeAttribute("id");link.textContent="About A2A";
      $("milestone-context").append(" ",link);
    }
    document.body.classList.add("band-open");
    for(const el of document.querySelectorAll(".spotlit"))el.classList.remove("spotlit");
    if(beat.glow&&$(beat.glow))$(beat.glow).classList.add("spotlit");
    drawMilestoneArt();
    updateUI();
  }
  function closeMilestone(){
    hold.active=false;hold.pause=false;hold.beat=null;hold.hovered=false;hold.skip=null;
    $("milestone").classList.add("hidden");$("milestone-card").classList.remove("held");
    $("milestone").classList.remove("cinematic");
    $("milestone-card").style.removeProperty("opacity");
    $("milestone-card").style.removeProperty("transform");
    $("milestone-body").style.removeProperty("transform");
    document.body.classList.remove("band-open");
    for(const el of document.querySelectorAll(".spotlit"))el.classList.remove("spotlit");
    updateUI();
  }
  function hoverMilestone(on){
    // The opening band plays through: hovering it never holds the replay. A skipped
    // band is on its way out, so it never holds either.
    if(on&&hold.beat&&(hold.beat.opening||hold.skip!==null))on=false;
    hold.hovered=on;
    // "Held while you hover" sits left of Skip; it hides when it would meet the date.
    if(on){const card=$("milestone-card").getBoundingClientRect(),day=$("milestone-date").getBoundingClientRect();
      $("milestone-card").classList.toggle("tight",card.right-day.right<248);}
    $("milestone-card").classList.toggle("held",on&&hold.active);
    updateUI();
  }
  // Small illustration beside the text: the arriving agent, two agents passing
  // a message, a parent gathering helpers, or a page with its older lines gone.
  function drawMilestoneArt(){
    const beat=hold.beat;if(!beat)return;
    const readable=reduced||!playing||hold.hovered;
    if(beat.opening){
      const enter=readable?1:smooth(hold.elapsed/.85);
      const leave=Math.max(readable?0:smooth((hold.elapsed-(hold.duration-1.1))/.7),skipLeave());
      $("milestone-card").style.opacity=enter*(1-leave);
      $("milestone-body").style.transform=`translateY(${(1-enter)*18-leave*10}px)`;
      return;
    }
    const enter=readable?1:smooth(hold.elapsed/.3);
    const leave=Math.max(readable?0:smooth((hold.elapsed-hold.duration+.4)/.4),skipLeave());
    $("milestone-card").style.opacity=enter*(1-leave);
    $("milestone-card").style.transform=`translateY(${Math.round(-8*(1-enter))}px)`;
    const c=$("milestone-art"),w=c.clientWidth||96,h=c.clientHeight||72;
    const scale=pixelRatio();
    if(c.width!==Math.round(w*scale)){c.width=Math.round(w*scale);c.height=Math.round(h*scale);}
    const g=c.getContext("2d");
    g.setTransform(scale,0,0,scale,0,0);g.clearRect(0,0,w,h);g.imageSmoothingEnabled=false;
    const t=reduced?1.2:hold.elapsed;
    // The art fills its Shell tile, centred, with room around it. Every
    // size below follows the tile's short side (m), so phones and desktop read the same.
    const m=Math.min(w,h),cx=w/2,cy=h/2;
    if(beat.kind==="harness"){
      // The arriving tool's logo badge with a small looping spark burst.
      const s=byId.get(beat.targets[0]),r=Math.round(m*.24),burst=reduced?.5:(t%1.6)/1.6,dot=Math.max(2,Math.round(m/40));
      for(let i=0;i<12;i++){
        const a=i*Math.PI/6,reach=r+6+burst*(m*.42-r-6);
        g.globalAlpha=(1-burst)*.8;g.fillStyle=i%3?LILAC:SHELL;
        g.fillRect(Math.round(cx+Math.cos(a)*reach)-dot/2,Math.round(cy+Math.sin(a)*reach)-dot/2,dot,dot);
      }
      g.globalAlpha=1;
      const hop=reduced?0:Math.round(Math.max(0,Math.sin(t*Math.PI/.8))*m*.03);
      drawBadge(g,beat.harness,cx,cy-hop,r,s?.tint||LILAC,1,scale,2);
      return;
    }
    if(beat.kind==="message"){
      // Two agents and a dashed message travelling between them.
      const [a,b]=beat.targets.map(id=>byId.get(id)),r=Math.round(m*.13);
      const from={x:w*.24,y:cy+m*.16},to={x:w*.76,y:cy+m*.16},lift=m*.26;
      drawBadge(g,a?.harness||"claude",from.x,from.y,r,a?.tint||LILAC,1,scale);
      drawBadge(g,b?.harness||"claude",to.x,to.y,r,b?.tint||LILAC,1,scale);
      const top={x:cx,y:from.y-r-lift*2},f=(t%FLIGHT)/FLIGHT;
      g.strokeStyle=PINK;g.lineWidth=1.5;g.setLineDash([4,4]);
      g.beginPath();g.moveTo(from.x,from.y-r);g.quadraticCurveTo(top.x,top.y,to.x,to.y-r);g.stroke();g.setLineDash([]);
      packet(g,{x:from.x,y:from.y-r},top,{x:to.x,y:to.y-r},f,Math.max(4,Math.round(m/24)));
      return;
    }
    if(beat.kind==="helpers"){
      // The parent badge, with its sub-agents gathering around it as stars.
      const parent=byId.get(beat.parent),kids=families.get(beat.parent)||[];
      const n=Math.min(kids.length,beat.swarm?36:12),shown=reduced?n:Math.min(n,Math.floor(t/.08)+1),dot=Math.max(3,Math.round(m/30));
      for(let i=0;i<shown;i++){
        const ringNo=n>18?i%2:0,a=-Math.PI/2+i/n*Math.PI*2*(n>18?2:1),k=reduced?1:smooth((t-i*.08)/.4);
        const rad=(m*.3+ringNo*m*.08)*k,x=cx+Math.cos(a)*rad,y=cy+Math.sin(a)*rad;
        g.fillStyle=kids[i]?.tint||LILAC;g.fillRect(Math.round(x-dot/2),Math.round(y-dot/2),dot,dot);
      }
      drawBadge(g,parent?.harness||"claude",cx,cy,Math.round(m*.15),parent?.tint||LILAC,1,scale);
      return;
    }
    // A page of records: the early lines were cleaned up, the later ones survive. No inner
    // box: the tile is the page.
    const pad=Math.round(m*.16),pageW=w-pad*2,rows=7,top=pad,bottom=h-pad,lineH=Math.max(2.5,m/40);
    for(let i=0;i<rows;i++){
      const y=top+i*((bottom-top-lineH)/(rows-1)),kept=i>=rows-3;
      const len=pageW*(i%3===2?.6:.92);
      g.fillStyle=kept?OFFWHITE:LILAC;g.globalAlpha=kept?1:.45;
      if(kept)g.fillRect(pad,y,len,lineH);
      else for(let x=0;x<len;x+=lineH*2.4)g.fillRect(pad+x,y,lineH*1.2,lineH);
    }
    g.globalAlpha=1;
  }
  /* ---------- Badges: the universe's agents ---------- */
  // A round Black badge with the product's real logo in Offwhite. The ring
  // carries the recorded model's tint. Painted once per size and tint, then stamped.
  const badgeCache=new Map();
  function badgeImage(harness,r,tint,scale,ring=2){
    const key=`${harness}|${r}|${tint}|${scale}|${ring}`;
    if(badgeCache.has(key))return badgeCache.get(key);
    const size=Math.ceil((r+2)*2),c=document.createElement("canvas");
    c.width=Math.ceil(size*scale);c.height=Math.ceil(size*scale);
    const g=c.getContext("2d");g.scale(scale,scale);
    g.beginPath();g.arc(size/2,size/2,r,0,Math.PI*2);g.fillStyle=BLACK;g.fill();
    g.lineWidth=ring;g.strokeStyle=tint;g.beginPath();g.arc(size/2,size/2,r-ring/2,0,Math.PI*2);g.stroke();
    Logos.draw(g,Logos.harnessIcon(harness),size/2,size/2,Math.round(r*1.08),OFFWHITE);
    const entry={canvas:c,size};
    badgeCache.set(key,entry);
    return entry;
  }
  function drawBadge(g,harness,x,y,r,tint,alpha=1,scale=dpr,ring){
    const b=badgeImage(harness,r,tint,scale,ring??(r<13?1.5:2));
    g.save();g.globalAlpha*=alpha;
    g.drawImage(b.canvas,x-b.size/2,y-b.size/2,b.size,b.size);
    g.restore();
  }
  // Badge radius at its drawn size, for spacing and hit tests.
  const reach=s=>isSub(s)?(inCluster(s)?sizes.dot:sizes.sub):sizes.r;
  // A message: a white dot with a short fading trail along a quadratic path.
  function packet(g,a,c,b,f,size=5){
    const at=t=>({x:(1-t)*(1-t)*a.x+2*(1-t)*t*c.x+t*t*b.x,y:(1-t)*(1-t)*a.y+2*(1-t)*t*c.y+t*t*b.y});
    g.save();g.fillStyle=PINK;
    for(let i=6;i>=1;i--){
      const p=at(clamp(f-i*.025,0,1));g.globalAlpha=(1-i/7)*.7;
      g.fillRect(Math.round(p.x)-1.5,Math.round(p.y)-1.5,3,3);
    }
    const p=at(clamp(f,0,1));g.globalAlpha=1;
    g.beginPath();g.arc(p.x,p.y,size/2+.5,0,Math.PI*2);g.fill();
    g.restore();
  }
  function resize(){
    timelineWidth=$("timeline").clientWidth;lastCursor=-1;
    layoutBeatLabels(true);
    const rect=canvas.getBoundingClientRect();dpr=pixelRatio();
    width=rect.width;height=rect.height;canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    const digits=exact(prefix[prefix.length-1].total).length;
    $("tokens").style.fontSize=`${Math.min(width<=720?22:innerHeight<=700?28:innerHeight<980?34:40,Math.floor(($("tokens").parentElement.clientWidth||300)/(digits*.6)))}px`;
    layoutAgents();calendarTicks();draw();updateUI();drawCounters(0,true);drawPresentation();
  }
  function location(s){
    return fixedLocations.get(s.id);
  }
  function lastEvent(s,p=position){
    let lo=0,hi=s.events.length;
    while(lo<hi){const m=(lo+hi)>>1;if(s.events[m].p<=p)lo=m+1;else hi=m;}
    return lo?s.events[lo-1]:null;
  }
  const partialSession=s=>["timing-only","activity-only"].includes(s.coverage);
  function showing(s){
    if(position<s.born||position>s.gone+PULSE)return false;
    const event=lastEvent(s);
    return partialSession(s)?event&&position-event.p<PULSE:position<=Math.max(s.gone+.7,s.born+PULSE);
  }
  function agentOpacity(s){
    const event=lastEvent(s),partial=partialSession(s);
    const born=partial?event?.pulseBorn??s.born:s.born;
    const end=partial?(event?.p??s.born)+PULSE:Math.max(s.gone+.7,s.born+PULSE);
    const landed=born===s.born&&openingBeat?.done&&openingBeat.targets.includes(s.id);
    return Math.min(landed?1:clamp((position-born)/.25,0,1),clamp((end-position)/.5,0,1));
  }
  // Harness arrival signatures over half a second. Agents stay still after they land.
  function arrival(s,loc){
    const age=position-s.born,t=reduced?1:clamp(age/.5,0,1);
    let x=loc.x,y=loc.y,alpha=1,ticks=null,pulse=0;
    if(t<1){
      if(s.harness==="claude"){const k=1-smooth(t);x-=26*k;y-=18*k*k;}
      else if(s.harness==="codex"){y-=Math.ceil((1-t)*3)*8;}
      else if(s.harness==="pi"){ticks=Math.min(3,Math.floor(t*3)+1);}
      else alpha=Math.max(.25,Math.floor(t*4)/4);
    }else if(s.harness==="claude"&&!reduced&&age<.7)pulse=age<.6?4:8;
    return {x,y,alpha,ticks,pulse};
  }
  // Orbits: one faint dashed ellipse per kind of agent, labelled with its logo
  // and name once that kind has arrived. Cached; redrawn only when one arrives.
  let ringLayer=null,ringLayerKey="";
  function drawRings(alpha){
    const arrived=rings.map(r=>r.segments.map(seg=>(arrivals.get(seg.harness)??Infinity)<=position+.001?1:0).join("")).join("|");
    const key=`${width}x${height}|${arrived}`;
    if(key!==ringLayerKey){
      ringLayerKey=key;
      ringLayer=ringLayer||document.createElement("canvas");
      ringLayer.width=canvas.width;ringLayer.height=canvas.height;
      const g=ringLayer.getContext("2d");g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,width,height);
      // Star dust in the Cyera dot motif: the still dots and the small rings.
      const field=dustField();
      for(const d of field.still){g.globalAlpha=d.alpha;g.fillStyle=d.color;g.beginPath();g.arc(d.x,d.y,d.r,0,Math.PI*2);g.fill();}
      g.globalAlpha=1;
      // Faint guide orbits before anyone arrives, so the map reads as a map.
      // solid hairlines, so they never look like the dotted access lines.
      g.strokeStyle=HAZE;g.lineWidth=1;g.setLineDash([]);g.globalAlpha=.10;
      for(const ring of rings){g.beginPath();g.ellipse(ring.cx,ring.cy,ring.rx,ring.ry,0,0,Math.PI*2);g.stroke();}
      g.globalAlpha=1;
      for(const ring of rings)ring.segments.forEach((seg,i)=>{
        if((arrivals.get(seg.harness)??Infinity)>position+.001)return;
        g.strokeStyle=ORBIT;g.lineWidth=1;g.setLineDash([]);
        g.beginPath();
        if(ring.segments.length>1)g.ellipse(ring.cx,ring.cy,ring.rx,ring.ry,0,seg.from+.05,seg.to-.05);
        else g.ellipse(ring.cx,ring.cy,ring.rx,ring.ry,0,0,Math.PI*2);
        g.stroke();g.setLineDash([]);
        const label=ring.labels[i];
        if(!label)return;
        g.fillStyle=BLACK;g.strokeStyle=CLAY;g.lineWidth=1;
        roundRect(g,label.x,label.y,label.w,label.h,label.h/2);g.fill();g.stroke();
        Logos.draw(g,Logos.harnessIcon(seg.harness),label.x+16,label.y+label.h/2,15,OFFWHITE);
        g.fillStyle=INK;g.font=canvasFont(15,400);g.textBaseline="middle";g.textAlign="left";
        g.fillText(label.text,label.x+30,label.y+label.h/2+1);
      });
    }
    // A hidden or not yet laid out stage has a 0-size canvas, which drawImage rejects.
    if(!ringLayer.width||!ringLayer.height)return;
    ctx.save();ctx.globalAlpha=alpha;ctx.setTransform(1,0,0,1,0,0);ctx.drawImage(ringLayer,0,0);ctx.restore();
  }
  // Star dust, Cyera style: sparse round dots in three sizes (Lilac, Haze, Deep
  // Purple) on the flat Black ground, plus exactly three small rings of eight
  // dots that echo the Cyera symbol, set clear of the orbits, the bands and the
  // panels. Same seed for a given layout, so nothing jumps. About one dot in
  // eight twinkles gently on the replay frame clock.
  const DUST_SIZES=[.7,1.1,1.7],DUST_COLORS=[LILAC,HAZE,DEEP];
  // "Step around": each dot eases out along its ray and back over 1.4 s (a sine
  // ease, zero speed at both ends); the next dot clockwise starts as it returns.
  const RING_DOTS=8,RING_STEP=1.4,RING_SPACING=1.12,RING_CYCLE=RING_DOTS*RING_SPACING;
  let dust=null,dustKey="";
  function dustField(){
    const outer=rings.at(-1);
    const key=`${Math.round(width)}x${Math.round(height)}|${stage?Math.round(stage.top):0}|${outer?Math.round(outer.rx):0}`;
    if(dust&&dustKey===key)return dust;
    dustKey=key;dust={still:[],twinkle:[],rings:[]};
    if(!GROUND_DOTS)return dust;
    const rnd=random(hash(`dust:${Math.round(width)}x${Math.round(height)}`)),count=Math.round(width*height/9000);
    const add=(x,y,r,color,alpha,twinkles)=>(twinkles&&!reduced?dust.twinkle:dust.still)
      .push({x,y,r,color,alpha,phase:rnd()*Math.PI*2,speed:.6+rnd()*.7});
    for(let i=0;i<count;i++){
      const size=rnd(),r=DUST_SIZES[size<.62?0:size<.92?1:2],color=DUST_COLORS[Math.floor(rnd()*3)];
      const alpha=color===DEEP?.9:r>1.5?.42:.16+rnd()*.16;
      add(rnd()*width,rnd()*height,r,color,alpha,rnd()<.13);
    }
    dust.rings=ringSpots(width<=720?8:11).map((p,i)=>({...p,color:i%2?HAZE:LILAC,alpha:.42,
      turn:-Math.PI/2+rnd()*Math.PI*2,offset:i*RING_CYCLE/3}));
    return dust;
  }
  // Three spots for the dot rings: outside the outer orbit, the story band, the
  // counters, the ring labels, the legend and the timeline. Spread apart by
  // picking the free spot farthest from the others; looser rules only if needed.
  function ringSpots(R){
    const reach=R*1.7+4,box=el=>el?el.getBoundingClientRect():null;
    const aside=box(document.querySelector("aside")),timeline=box(document.querySelector(".time-field"));
    const legendEl=document.querySelector(".scene-bottom"),legend=getComputedStyle(legendEl).display!=="none"?box(legendEl):null;
    const header=parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--header"))||90;
    const outer=rings.at(-1),lane=stage?{x:stage.bandLeft,y:0,w:stage.bandRight-stage.bandLeft,h:stage.top-6}:null;
    const bottom=Math.min(timeline?timeline.top-64:height-120,legend&&legend.height?legend.top-8:Infinity,width<=720&&aside?aside.top-8:Infinity);
    const labels=rings.flatMap(r=>(r.labels||[]).filter(Boolean));
    // On the landing, also clear of its words, steps and Play.
    const intro=$("intro").classList.contains("hidden")?[]:[...document.querySelectorAll("#intro h2,.intro-process .step,.step-help,.intro-actions > *")]
      .map(el=>el.getBoundingClientRect()).filter(r=>r.width&&r.height).map(r=>({x:r.left,y:r.top,w:r.width,h:r.height}));
    const near=(x,y,b,m)=>b&&x>b.x-m&&x<b.x+(b.w??b.width)+m&&y>b.y-m&&y<b.y+(b.h??b.height)+m;
    // The counters panel grows as the replay runs; keep rings clear of its full height.
    const asideMax=parseFloat(getComputedStyle(document.querySelector("aside")).maxHeight);
    const asideBox=aside&&{x:aside.left,y:aside.top,w:aside.width,h:width>720&&Number.isFinite(asideMax)?Math.max(aside.height,asideMax):aside.height};
    // Phones have no room beside the bands, so a band may briefly cover a ring there.
    const lanes=width>720;
    const rules=[{orbit:28,lane:lanes},{orbit:12,lane:lanes},{orbit:4,lane:false},{orbit:-1e9,lane:false}];
    const step=Math.max(10,Math.round(Math.min(width,height)/60));
    for(const rule of rules){
      const free=[];
      for(let y=header+reach;y<=bottom-reach;y+=step)for(let x=28+reach;x<=width-28-reach;x+=step){
        if(near(x,y,asideBox,reach+12))continue;
        if(rule.lane&&near(x,y,lane,reach+8))continue;
        if(labels.some(l=>near(x,y,l,reach+6)))continue;
        if(intro.some(l=>near(x,y,l,reach+8)))continue;
        if(outer){const m=reach+rule.orbit;if(((x-outer.cx)/(outer.rx+m))**2+((y-outer.cy)/(outer.ry+m))**2<1)continue;}
        free.push({x,y});
      }
      if(free.length<3)continue;
      // The first spot is the one farthest from the middle of the map; each next
      // one is the farthest from the spots already taken.
      const mid=outer?{x:outer.cx,y:outer.cy}:{x:width/2,y:height/2};
      const picked=[free.reduce((a,b)=>Math.hypot(b.x-mid.x,(b.y-mid.y)*1.6)>Math.hypot(a.x-mid.x,(a.y-mid.y)*1.6)?b:a)];
      while(picked.length<3){
        let best=null,bestD=-1;
        for(const p of free){const d=Math.min(...picked.map(q=>Math.hypot(p.x-q.x,p.y-q.y)));if(d>bestD){best=p;bestD=d;}}
        if(!best||bestD<reach*2.5)break;
        picked.push(best);
      }
      if(picked.length===3)return picked.map(p=>({x:p.x,y:p.y,R}));
    }
    // Never fewer than three: fall back to the corners of the scene.
    return [{x:16+reach,y:header+reach},{x:width-16-reach,y:header+reach},{x:16+reach,y:Math.max(header+reach*3,bottom-reach)}].map(p=>({...p,R}));
  }
  // One dot eases out along its ray and back, and the next dot clockwise starts
  // as it returns, so the motion flows around the ring. The same code draws the
  // landing, the replay and the share card, on the frame clock, so the video shows
  // it too. With reduced motion, or with no time given (a saved card), the ring
  // rests as the Cyera symbol, one dot set apart.
  function drawDotRing(g,ring,alpha,t){
    const dot=Math.max(1.4,ring.R*.22),still=reduced||t==null;
    g.save();g.fillStyle=ring.color;
    for(let k=0;k<RING_DOTS;k++){
      let out=0;
      if(still)out=k===1?.36:0;
      else{
        const local=(((t+ring.offset-k*RING_SPACING)%RING_CYCLE)+RING_CYCLE)%RING_CYCLE;
        if(local<RING_STEP)out=.62*(1-Math.cos(2*Math.PI*local/RING_STEP))/2;
      }
      const a=ring.turn+k*Math.PI*2/RING_DOTS,d=ring.R*(1+out);
      g.globalAlpha=Math.min(1,alpha*ring.alpha*(1+out));
      g.beginPath();g.arc(ring.x+Math.cos(a)*d,ring.y+Math.sin(a)*d,dot,0,Math.PI*2);g.fill();
    }
    g.restore();
  }
  function drawDust(alpha){
    const field=dustField();
    for(const ring of field.rings)drawDotRing(ctx,ring,alpha,ringT);
    if(!field.twinkle.length)return;
    ctx.save();
    for(const d of field.twinkle){
      const k=.5+.5*Math.sin(ringT*d.speed+d.phase);
      ctx.globalAlpha=alpha*d.alpha*(.35+.9*k);ctx.fillStyle=d.color;
      ctx.beginPath();ctx.arc(d.x,d.y,d.r*(.85+.3*k),0,Math.PI*2);ctx.fill();
    }
    ctx.restore();
  }
  function roundRect(g,x,y,w,h,r){g.beginPath();g.moveTo(x+r,y);g.arcTo(x+w,y,x+w,y+h,r);g.arcTo(x+w,y+h,x,y+h,r);g.arcTo(x,y+h,x,y,r);g.arcTo(x,y,x+w,y,r);g.closePath();}
  function draw(){
    ctx.clearRect(0,0,width,height);
    if(!stage){visible=[];return;}
    // Before Play: the opening is the grid only, so no guide
    // orbits are drawn behind the headline.
    if(!started){visible=[];return;}
    const reveal=hold.beat?.opening?Math.max(smooth((hold.elapsed-(hold.duration-1.1))/1.1),skipLeave()):1;
    // Ring labels and star dust step back as the card page appears.
    const backdrop=reveal*(1-smooth((position-pacing.recapAt)/.5));
    drawRings(backdrop);
    drawDust(backdrop);
    // Who is on screen: agents you started, small families of sub-agents, and
    // crowds of sub-agents as star clouds around their parent.
    const flying=links.filter(l=>position>=l.p&&position<l.p+l.life);
    const actors=new Map();
    for(const s of sessions)if(!inCluster(s)&&showing(s))actors.set(s.id,s);
    for(const l of flying)for(const id of [l.from,l.to]){const s=byId.get(id);if(s&&!inCluster(s))actors.set(id,s);}
    const crowds=[];
    for(const [parent,kids] of families){
      if(!clustered(parent))continue;
      const born=countBorn(kids);
      if(!born)continue;
      const alive=[];for(let i=0;i<born;i++)if(showing(kids[i]))alive.push(i);
      const p=byId.get(parent);
      if(alive.length||actors.has(parent)){crowds.push({parent:p,kids,born,alive});actors.set(parent,p);}
    }
    for(const s of [...actors.values()])if(isSub(s)&&!actors.has(s.parent))actors.set(s.parent,byId.get(s.parent));
    visible=[...actors.values()];
    const fade=s=>Math.max(showing(s)?agentOpacity(s):0,(families.get(s.id)||[]).some(showing)||flying.some(l=>l.from===s.id||l.to===s.id)?.75:0);
    drawTethers(visible,fade,reveal);
    drawYou(reveal);
    for(const crowd of crowds)drawCrowd(crowd,reveal);
    ctx.globalAlpha=1;
    // Agent to agent: a dashed white curve with a white dot travelling along it.
    for(const l of flying){
      const a=location(byId.get(l.from)),b=location(byId.get(l.to));if(!a||!b)continue;
      const f=(position-l.p)/l.life,c={x:(a.x+b.x)/2,y:Math.min(a.y,b.y)-Math.min(70,Math.hypot(b.x-a.x,b.y-a.y)*.25)};
      ctx.save();ctx.globalAlpha=reveal*.9;ctx.strokeStyle=PINK;ctx.lineWidth=2;ctx.setLineDash([6,5]);
      ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.quadraticCurveTo(c.x,c.y,b.x,b.y);ctx.stroke();ctx.restore();
      ctx.globalAlpha=reveal;packet(ctx,a,c,b,Math.min(1,f/.9),7);
      if(f>.88){const k=(f-.88)/.12;ctx.save();ctx.globalAlpha=reveal*(1-k);ctx.strokeStyle=PINK;ctx.lineWidth=2;
        ctx.beginPath();ctx.arc(b.x,b.y,sizes.agent+4+k*16,0,Math.PI*2);ctx.stroke();ctx.restore();}
      ctx.globalAlpha=1;
    }
    for(const s of visible){
      if(hold.beat?.opening&&hold.beat.targets.includes(s.id))continue;
      drawAgent(s,fade(s)*reveal);
    }
    drawCrowdPills();
    crowdPills=[];
    spotlight();
  }
  function countBorn(kids){
    let lo=0,hi=kids.length;
    while(lo<hi){const m=(lo+hi)>>1;if(kids[m].born<=position)lo=m+1;else hi=m;}
    return lo;
  }
  // Hover or keyboard focus: the character hops and throws a few sparks.
  const hover={id:null,since:0};
  const hoverClock=()=>performance.now()/1000;
  // Paused mid-replay: the agents hop one at a time in a random order, starting at
  // once, an invitation to hover them. A new order each pause.
  const idle={since:null,order:new Map()};
  const HOP_SLOT=.45,HOP_LENGTH=.38;
  function idleHop(s){
    if(playing||!started||reduced||window.REWIND_EXPORT||storyOpen||mapOpen||position>=pacing.recapAt||hover.id!==null){idle.since=null;return 0;}
    if(idle.since===null){
      idle.since=wallT;idle.order=new Map();
      const ids=visible.map(v=>v.id);
      for(let i=ids.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[ids[i],ids[j]]=[ids[j],ids[i]];}
      ids.forEach((id,i)=>idle.order.set(id,i));
    }
    if(!idle.order.has(s.id))idle.order.set(s.id,idle.order.size);
    const period=Math.max(1,idle.order.size)*HOP_SLOT+.5;
    const t=((wallT-idle.since)%period)-idle.order.get(s.id)*HOP_SLOT;
    return t>=0&&t<HOP_LENGTH?Math.round(Math.sin(t/HOP_LENGTH*Math.PI)*5):0;
  }
  function hoverMotion(s){
    if(hover.id!==s.id||reduced)return {hop:idleHop(s),spark:-1};
    const t=(hoverClock()-hover.since)%1.6;
    return {hop:t<.45?Math.round(Math.sin(t/.45*Math.PI)*6):0,spark:t<.7?t/.7:-1};
  }
  function drawSparks(x,y,r,k,color){
    if(k<0||k>=1)return;
    ctx.save();
    for(let i=0;i<10;i++){
      const a=i*Math.PI/5+.3,d=r+4+k*16;
      ctx.globalAlpha=(1-k)*.9;ctx.fillStyle=i%3?color:SHELL;
      ctx.fillRect(Math.round(x+Math.cos(a)*d)-1,Math.round(y+Math.sin(a)*d*.8)-1,2,2);
    }
    ctx.restore();
  }
  function drawAgent(s,alpha){
    if(alpha<=0)return;
    const loc=location(s);if(!loc)return;
    const sub=isSub(s),r=reach(s);
    const working=(lastEvent(s,position+.6)?.p??-100)>=position-.6&&showing(s);
    const {hop,spark}=hoverMotion(s);
    let x=loc.x,y=loc.y,motion={alpha:1,ticks:null,pulse:0};
    if(sub){
      // A helper splits off its parent and leaves a short trail of squares.
      const parent=location(byId.get(s.parent)),t=reduced?1:clamp((position-s.born)/.5,0,1);
      x=parent.x+(loc.x-parent.x)*smooth(t);y=parent.y+(loc.y-parent.y)*smooth(t);
      if(t<1){ctx.save();ctx.fillStyle=s.tint;for(let i=1;i<=6;i++){const k=smooth(clamp(t-i*.06,0,1));
        ctx.globalAlpha=alpha*(1-i/7);ctx.fillRect(Math.round(parent.x+(loc.x-parent.x)*k)-1,Math.round(parent.y+(loc.y-parent.y)*k)-1,3,3);}ctx.restore();}
    }else{motion=arrival(s,loc);x=motion.x;y=motion.y;}
    y-=hop;
    const age=position-(partialSession(s)?lastEvent(s)?.p??s.born:s.born);
    ctx.save();ctx.globalAlpha=alpha;
    // Ground ring as it lands, as in the original replay.
    if(age>=0&&age<1.4&&!reduced){ctx.strokeStyle=s.tint;ctx.lineWidth=1;ctx.globalAlpha=alpha*(1-age/1.4);
      ctx.beginPath();ctx.ellipse(loc.x,loc.y+r*.75,r*.9+age*16,4+age*6,0,0,Math.PI*2);ctx.stroke();ctx.globalAlpha=alpha;}
    ctx.restore();
    drawBadge(ctx,s.harness,x,y,r,s.tint,alpha*motion.alpha);
    ctx.save();ctx.globalAlpha=alpha;
    // Working: two small pixel sparks off the badge's upper right.
    if(working){ctx.fillStyle=s.tint;const k=r*.72;ctx.fillRect(Math.round(x+k+3),Math.round(y-k-3),3,3);ctx.fillRect(Math.round(x+k+8),Math.round(y-k-8),2,2);}
    if(motion.pulse){ctx.strokeStyle=HAZE;ctx.lineWidth=2;ctx.beginPath();ctx.arc(x,y,r+motion.pulse/2+2,0,Math.PI*2);ctx.stroke();}
    if(motion.ticks){ctx.fillStyle=OFFWHITE;for(let i=0;i<3;i++){const a=-Math.PI/2+i*Math.PI*2/3+motion.ticks*Math.PI*2/9;
      ctx.fillRect(Math.round(x+Math.cos(a)*(r+5))-2,Math.round(y+Math.sin(a)*(r+5))-2,4,4);}}
    ctx.restore();
    if(spark>=0)drawSparks(x,y,r,spark,s.tint);
  }
  // A crowd of sub-agents: a cloud of pixel stars on tight rings around their
  // parent, bright while working, dim once done, with a running count beside it.
  function drawCrowd({parent,kids,born,alive},reveal){
    const geo=clusterGeometry.get(parent.id),home=location(parent);if(!geo||!home)return;
    const lit=new Set(alive.map(i=>i%geo.shown));
    ctx.save();
    for(let i=0;i<Math.min(born,geo.shown);i++){
      const p=geo.dots[i],kid=kids[i],age=position-kid.born;
      if(age<.6&&!reduced){  // the newest stars fly out from the parent with a short trail
        ctx.fillStyle=kid.tint;
        for(let j=0;j<4;j++){const q=smooth(clamp(age/.6-j*.08,0,1));ctx.globalAlpha=reveal*(1-j/4);
          ctx.fillRect(Math.round(home.x+(p.x-home.x)*q)-1,Math.round(home.y+(p.y-home.y)*q)-1,j?2:3,j?2:3);}
        continue;
      }
      const on=lit.has(i);
      ctx.globalAlpha=reveal*(on?1:.38);ctx.fillStyle=on?kid.tint:HAZE;
      const d=on?3:2,x=p.x-(d>>1),y=p.y-(d>>1);ctx.fillRect(x,y,d,d);
      // Working stars twinkle now and then: a small plus, timed by the replay clock.
      if(on&&!reduced&&((position*.9+p.twinkle*7)%3.2)<.35){
        ctx.globalAlpha=reveal*.85;ctx.fillRect(p.x-1,p.y-4,2,2);ctx.fillRect(p.x-1,p.y+3,2,2);
        ctx.fillRect(p.x-4,p.y-1,2,2);ctx.fillRect(p.x+3,p.y-1,2,2);
      }
    }
    ctx.restore();
    // The count pill sits on the far side of the crowd from You.
    // Never ahead of the eased Sub-agents started counter, so the pill is never larger than the total.
    const count=Math.max(0,Math.min(born,Math.round(counters.helpers)));
    if(!count)return;
    const text=`+${exact(count)} ${count===1?"sub-agent":"sub-agents"}`;
    ctx.save();ctx.font=canvasFont(14,600);
    const w=Math.ceil(ctx.measureText(text).width)+20,h=26;
    // Clear of the cloud and of any highlight ring around the parent: away from
    // You first, then to either side, then below, whichever fits on screen.
    const gap=Math.max(geo.outer,sizes.r+18)+8,right=stage.sceneRight??width-4;
    ctx.restore();
    // Also clear of every other badge on screen and of earlier pills.
    const others=visible.filter(o=>o!==parent&&!inCluster(o)).map(o=>{const l=location(o),r=reach(o)+3;return l&&{x:l.x-r,y:l.y-r,w:2*r,h:2*r};}).filter(Boolean);
    const hit=b=>[...others,...crowdPills].some(o=>b.x<o.x+o.w&&b.x+b.w>o.x&&b.y<o.y+o.h&&b.y+b.h>o.y);
    let x=0,y=0,first=null;
    for(const a of [geo.out,0,Math.PI,Math.PI/2,-Math.PI/2,geo.out+.6,geo.out-.6]){
      const dx=Math.cos(a),dy=Math.sin(a);
      x=home.x+dx*(gap+w/2*Math.abs(dx))-w/2;y=home.y+dy*(gap+h/2*Math.abs(dy)+4)-h/2;
      if(x<4||x+w>right||y<stage.top-8||y+h>stage.bottom+12)continue;
      first=first||{x,y};
      if(!hit({x,y,w,h})){first={x,y};break;}
    }
    if(first)({x,y}=first);
    x=clamp(x,4,right-w);y=clamp(y,stage.top-8,stage.bottom+12);
    crowdPills.push({x,y,w,h,text,reveal});
  }
  // Count pills go on top of the badges, so a number is never hidden.
  function drawCrowdPills(){
    ctx.save();ctx.font=canvasFont(14,600);ctx.lineWidth=1;ctx.textAlign="center";ctx.textBaseline="middle";
    for(const {x,y,w,h,text,reveal} of crowdPills){
      ctx.globalAlpha=reveal;ctx.fillStyle=DEEP;ctx.strokeStyle=LILAC;
      roundRect(ctx,x,y,w,h,h/2);ctx.fill();ctx.stroke();
      ctx.fillStyle=OFFWHITE;ctx.fillText(text,x+w/2,y+h/2+1);
    }
    ctx.restore();
  }
  let crowdPills=[];
  // Lines: a solid Lilac line from You to each agent you started, a solid Haze
  // tether from a parent to each helper, and a dot that travels the line when
  // a new identity starts. Crowds share one ring instead of a line each.
  function drawTethers(actors,fade,reveal){
    if(!youSpot)return;
    ctx.save();
    let faint=0;
    for(const s of actors){
      if(isSub(s)&&inCluster(s))continue;
      const a=location(s),from=isSub(s)?location(byId.get(s.parent)):youSpot;if(!a||!from)continue;
      const age=position-s.born,grow=reduced?1:clamp(age/.25,0,1),alpha=fade(s)*reveal;
      const fresh=age<2.5,sub=isSub(s);
      if(!fresh&&!sub&&++faint>48)continue;
      ctx.globalAlpha=alpha*(sub?.55:fresh?.5:.3);ctx.strokeStyle=sub?HAZE:LILAC;ctx.lineWidth=sub?1:fresh?2:1.5;
      ctx.beginPath();ctx.moveTo(from.x,from.y);ctx.lineTo(from.x+(a.x-from.x)*grow,from.y+(a.y-from.y)*grow);ctx.stroke();
      if(age>=0&&age<.8&&!reduced){
        const k=smooth(age/.8);ctx.globalAlpha=reveal;ctx.fillStyle=OFFWHITE;
        ctx.fillRect(Math.round(from.x+(a.x-from.x)*k)-2,Math.round(from.y+(a.y-from.y)*k)-2,4,4);
      }
    }
    ctx.restore();
  }
  // You: the official Cyera symbol (the ring of dots) in Offwhite, inside a
  // Black disc with a Haze ring. The symbol is the logo's own path data, read
  // from the header logo and cropped to its 32.26 x 32.40 symbol box; never redrawn.
  const SYMBOL_BOX={w:32.2632,h:32.3976};
  let symbolPaths=null;
  function cyeraSymbol(){
    if(symbolPaths)return symbolPaths;
    symbolPaths=typeof Path2D==="undefined"?[]:
      [...document.querySelectorAll(".brand svg g path")].map(p=>new Path2D(p.getAttribute("d")));
    return symbolPaths;
  }
  const youRadius=()=>compactScene?20:26;
  function drawYou(reveal){
    if(!youSpot||position>=pacing.recapAt)return;
    // Short landscape: a band's solid card sits over the top of the stage and You; its
    // label is left out while the band is up, so it never peeks half cut under the card.
    const underBand=hold.active&&width>720&&height<=500&&!$("milestone").classList.contains("cinematic");
    paintYou(ctx,youSpot.x,youSpot.y,youRadius(),reveal,false,16,!underBand);
  }
  // The You node; the access map draws the same one, its label below or beside.
  function paintYou(g,x,y,r,reveal,beside=false,size16=16,label=true){
    g.save();g.globalAlpha=reveal;
    g.fillStyle=BLACK;g.beginPath();g.arc(x,y,r,0,Math.PI*2);g.fill();
    g.strokeStyle=INK;g.lineWidth=1.5;g.beginPath();g.arc(x,y,r-.75,0,Math.PI*2);g.stroke();
    const size=r*1.15,k=size/SYMBOL_BOX.w;
    g.save();g.translate(x-size/2,y-SYMBOL_BOX.h*k/2);g.scale(k,k);g.fillStyle=OFFWHITE;
    for(const p of cyeraSymbol())g.fill(p);
    g.restore();
    g.font=canvasFont(size16,600);g.fillStyle=OFFWHITE;
    if(!label){}
    else if(beside){g.textAlign="left";g.textBaseline="middle";g.fillText("You",x+r+8,y+1);}
    else{g.textAlign="center";g.textBaseline="top";g.fillText("You",x,y+r+8);}
    g.restore();
  }
  // While a band is up, point at whatever it is talking about.
  function spotlight(){
    if(hold.beat?.opening){drawLanding(byId.get(hold.beat.targets[0]));return;}
    for(const id of (hold.active&&hold.beat?.targets)||[]){
      const s=byId.get(id);
      if(s&&!visible.includes(s))drawAgent(s,.9);
      ring(s);
    }
  }
  function ring(s){
    if(!s)return;
    const loc=location(s);if(!loc)return;
    const pulse=reduced?.5:(hold.elapsed%1.6)/1.6,r=reach(s)+10;
    ctx.save();ctx.translate(loc.x,loc.y);
    ctx.strokeStyle=LILAC;ctx.lineWidth=2;
    for(const phase of [pulse,(pulse+.5)%1]){
      ctx.globalAlpha=(1-phase)*.7;
      ctx.beginPath();ctx.arc(0,0,r+phase*30,0,Math.PI*2);ctx.stroke();
    }
    ctx.globalAlpha=1;ctx.strokeStyle=OFFWHITE;ctx.lineWidth=2;
    const e=r+4;
    for(const [dx,dy] of [[-1,-1],[1,-1],[-1,1],[1,1]]){  // pixel corner brackets
      ctx.beginPath();
      ctx.moveTo(dx*e,dy*e-dy*8);ctx.lineTo(dx*e,dy*e);ctx.lineTo(dx*e-dx*8,dy*e);
      ctx.stroke();
    }
    ctx.restore();
  }
  function drawLanding(s){
    // The hero is the actual first agent as its logo badge, travelling back to
    // its own ring, with the landing glow, ground rings and spark burst.
    // Reading time drives every movement, so hover and manual pause freeze it.
    const t=hold.elapsed,home=location(s),mobile=width<=720;
    const box=$("milestone-card").getBoundingClientRect();
    const floor=mobile?document.querySelector("aside").getBoundingClientRect().top-24:height-200;
    const space=Math.max(48,floor-box.bottom);
    const unit=Math.min(mobile?7:11,space/22);
    const enter=reduced?1:smooth(t/1.2),leave=Math.max(reduced?0:smooth((t-(hold.duration-1.1))/1.1),skipLeave());
    const x=box.left+box.width/2,y=box.bottom+space*.5;
    const control={x:(x+home.x)/2-Math.min(65,Math.abs(home.y-y)*.35),y:y};
    const u=1-leave;
    const loc={x:u*u*x+2*u*leave*control.x+leave*leave*home.x,
      y:u*u*y+2*u*leave*control.y+leave*leave*home.y-(1-enter)*Math.min(90,space*.3)};
    landingSpot=loc;
    const size=unit+(Math.max(2,sizes.r/7)-unit)*leave;
    ctx.save();ctx.translate(loc.x,loc.y);ctx.globalAlpha=enter;
    const radius=Math.max(70,size*15),glow=ctx.createRadialGradient(0,0,0,0,0,radius);
    glow.addColorStop(0,"rgba(210,142,255,.21)");glow.addColorStop(1,"rgba(210,142,255,0)");
    ctx.fillStyle=glow;ctx.fillRect(-radius,-radius,radius*2,radius*2);
    const burst=reduced?.45:clamp((t-.55)/2.4,0,1);
    ctx.strokeStyle=LILAC;ctx.lineWidth=1;
    for(const lag of [0,.22]){
      const p=clamp(burst-lag,0,1);
      ctx.globalAlpha=enter*(1-leave)*(1-p)*.5;
      ctx.beginPath();ctx.ellipse(0,size*6,size*(4+p*14),size*(1+p*3),0,0,Math.PI*2);ctx.stroke();
    }
    for(let i=0;i<16;i++){
      const angle=i*Math.PI*2/16,spread=size*(7+burst*9);
      ctx.globalAlpha=enter*(1-burst)*(1-leave)*.65;
      ctx.fillStyle=i%3?LILAC:SHELL;
      ctx.fillRect(Math.cos(angle)*spread,Math.sin(angle)*spread*.5,2,2);
    }
    // The real logo badge lands large, then settles to its size in the ring.
    const big=Math.max(sizes.r*2.4,Math.min(64,size*6)),r=big+(sizes.r-big)*leave;
    const b=badgeImage(s.harness,Math.round(big),s.tint,dpr,3);
    ctx.globalAlpha=enter;
    ctx.drawImage(b.canvas,-b.size/2*r/big,-b.size/2*r/big,b.size*r/big,b.size*r/big);
    ctx.restore();
  }
  function cursor(){
    let lo=0,hi=events.length;
    while(lo<hi){const m=(lo+hi)>>1;if(events[m].p<=position)lo=m+1;else hi=m;}
    return lo;
  }
  function element(tag,cls,text){const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el;}
  let datePillText=null,datePillHalf=0;
  function updateTimelineCursor(){
    if(position===lastCursor)return;
    lastCursor=position;
    $("timeline").value=position;
    const progress=Math.min(1,position/railEnd),rail=timelineWidth;
    $("timeline").parentElement.style.setProperty("--progress",`${progress*100}%`);
    const thumb=7+(rail-14)*progress;
    $("timeline-label").style.left=`${clamp(thumb,55,rail-55)}px`;
    $("timeline-label").style.setProperty("--cursor-offset",`${thumb-clamp(thumb,55,rail-55)}px`);
    // A milestone name right under the date pill steps aside until the pill moves on.
    const dateText=$("scene-date").textContent;
    if(dateText!==datePillText){datePillText=dateText;datePillHalf=$("timeline-label").offsetWidth/2;}
    const cx=clamp(thumb,55,rail-55);
    for(const beat of beats)if(beat.labelHalf!==undefined)
      beat.node.classList.toggle("under-date",Math.abs(beat.labelX-cx)<datePillHalf+beat.labelHalf+6);
  }
  // Play/Pause changes its icon only when the state changes. It used to be
  // rebuilt on every update, about ten times a second while playing, which swapped the
  // icon out from under a press: a click or tap that began on it was lost, so Pause
  // "sometimes" did nothing. The icon also ignores the pointer (style.css).
  let shownPlaying=null;
  function updateUI(){
    for(const beat of beats)beat.node.classList.toggle("passed",position>=beat.p);
    layoutBeatLabels();
    for(const {born,entry} of legendEntries)entry.classList.toggle("pending",position<born);
    updateTimelineCursor();
    if(shownPlaying!==playing){shownPlaying=playing;
      $("play").innerHTML=playing?pauseIcon:playIcon;$("play").setAttribute("aria-label",playing?"Pause replay":"Play replay");}
    $("scene-date").textContent=sessions.length?calendarLabel(wall(position)):"No history";
    $("timeline").setAttribute("aria-valuetext",sessions.length?date(wall(position),{month:"long",day:"numeric",year:"numeric"}):"No history");
    const complete=position>=pacing.recapAt&&!hold.active;
    // The replay ends straight on the card page; its persona tile flips as it appears.
    if(complete&&$("recap").classList.contains("hidden")){$("recap").scrollTop=0;cardKey="";}
    $("recap").classList.toggle("hidden",!complete);
    document.body.classList.toggle("is-complete",complete);
    document.body.classList.toggle("is-finale",complete);
    // The video opens the share pop-up for its own part only, then closes it.
    if(window.REWIND_EXPORT)$("share-dialog").toggleAttribute("open",complete&&videoPart?.kind==="share");
    drawModelBars();
    drawAccessBars();
    if(complete&&accessOpen){accessOpen=false;drawAccessPop(null);}
    syncHits();
  }
  function drawPresentation(){
    if(position<pacing.recapAt){if(!$("endcard").classList.contains("hidden"))drawEndCard(-1);return;}
    setCardReveal(position-pacing.recapAt);
  }
  function start(){
    if(!sessions.length)return;
    started=true;playing=true;
    if(position>=pacing.recapAt)position=0;
    if(position===0){
      beats.forEach(b=>{b.done=false;});hold.elapsed=0;closeMilestone();
      // Play goes straight to the opening band. It starts a moment into
      // the replay, and the bare map must not show before it, in the page or the video.
      if(openingBeat){position=openingBeat.p;showMilestone(openingBeat);}
    }
    document.body.classList.remove("not-started");
    $("intro").classList.add("hidden");$("recap").classList.add("hidden");
    draw();updateUI();drawCounters(0,true);
  }
  function seek(value){if(mapOpen){storyResume=false;closeMap();}if(storyOpen){storyResume=false;closeStory();}position=clamp(value,0,total);started=true;beats.forEach(b=>{b.done=position>=b.p;});closeMilestone();document.body.classList.remove("not-started");$("intro").classList.add("hidden");draw();updateUI();drawCounters(0,true);drawPresentation();}
  $("start").onclick=start;$("again").onclick=()=>{position=0;start();};
  // Background music: one choice for the replay and the story. A remembered "on"
  // starts with the first click on Start, since browsers block sound before one.
  const musicButtons=[$("music"),$("story-music")];
  const showMusic=on=>musicButtons.forEach(b=>b.setAttribute("aria-pressed",String(on)));
  RewindMusic.onChange(showMusic);
  musicButtons.forEach(b=>b.onclick=()=>RewindMusic.toggle());
  $("start").addEventListener("click",()=>{if(RewindMusic.wanted&&!RewindMusic.on)RewindMusic.set(true);});
  $("play").onclick=()=>{if(!started||position>=total)start();else{playing=!playing;updateUI();drawCounters(0,true);}};
  if(exportSource && sessions.length)installRewindVideo(exportSource);
  $("restart").onclick=()=>{position=0;start();};
  $("access-more").onclick=e=>{e.stopPropagation();accessOpen=!accessOpen;drawAccessBars();if(accessOpen){$("access-bars").scrollTop=0;$("access-pop").scrollTop=0;}};
  $("access-pop").onclick=e=>e.stopPropagation();
  // Escape and a click outside close whichever list is open; focus goes back to what opened it.
  // Only the phone panel closes this way; the inline list stays until Show Fewer.
  const closeAccessPop=()=>{if(accessOpen&&!$("access-pop").hidden){accessOpen=false;drawAccessBars();return true;}return false;};
  document.addEventListener("click",()=>{closeAccessPop();});
  addEventListener("resize",()=>{drawAccessBars();});
  document.addEventListener("keydown",e=>{
    if(e.key!=="Escape")return;
    const was=closeAccessPop();
    if(was){e.preventDefault();$("access-more").focus();}
  });
  $("milestone-card").onpointerenter=()=>hoverMilestone(true);
  $("milestone-card").onpointerleave=()=>hoverMilestone(false);
  $("milestone-card").onfocusin=()=>hoverMilestone(true);
  $("milestone-card").onfocusout=()=>hoverMilestone(false);
  /* ---------- Skip a band ----------
     Every band, the opening one included, has a small Skip. It ends that band at once:
     the same close (a short fade, none under reduced motion), the beat stays done, and
     the replay plays on from where it is. It never pauses the replay and never jumps it
     forward. Escape skips too, but only when no dialog, list or overlay is open. Focus
     goes to Play after a keyboard skip from inside the band; a mouse click moves none.
     Never in a video (video.js hides the button). */
  const SKIP_FADE=.25;
  function skipLeave(){return hold.skip===null?0:reduced?1:smooth(hold.skip/SKIP_FADE);}
  function skipMilestone(keyboard){
    if(!hold.active||hold.skip!==null)return false;
    const focused=$("milestone-card").contains(document.activeElement)?document.activeElement:null;
    hold.skip=0;hold.pause=false;hoverMilestone(false);
    if(focused){if(keyboard)$("play").focus();else focused.blur();}
    if(reduced)closeMilestone();
    return true;
  }
  // Wall-clock fade, so a skip finishes even while the replay is paused.
  function stepSkip(dt){if(hold.active&&hold.skip!==null){hold.skip+=dt;if(hold.skip>=SKIP_FADE)closeMilestone();}}
  $("milestone-skip").onclick=e=>skipMilestone(e.detail===0||e.currentTarget.matches(":focus-visible"));
  // Capture phase, before any other Escape handler closes what it owns.
  document.addEventListener("keydown",e=>{
    if(e.key!=="Escape"||e.defaultPrevented||!hold.active||window.REWIND_EXPORT)return;
    if(document.querySelector("dialog[open],[aria-expanded='true']")||
      document.body.matches(".map-open,.story-open,.is-finale"))return;
    if(skipMilestone(true))e.preventDefault();
  },true);
  // The end of the bar is the card page with its reveal finished.
  $("timeline").oninput=e=>{const v=Number(e.target.value);seek(v>=railEnd-.02?total:v);};
  // Calm by default; 2x for anyone in a hurry.
  $("speed").onclick=()=>{speed=({1:1.5,1.5:2,2:.5,.5:1})[speed];$("speed").textContent=`Speed ${speed}×`;};
  const openAbout=()=>{closeSteps();$("about").showModal();};
  $("about-button").onclick=openAbout;
  $("how-it-works").onclick=openAbout;
  $("close-about").onclick=()=>$("about").close();
  const openAssets=()=>{closeSteps();if(window.RewindAssets)window.RewindAssets.open();};
  $("assets-button").onclick=openAssets;
  $("about-assets").onclick=()=>{$("about").close();openAssets();};
  // What Levels And Badges Mean opens Assets right on the Levels and Badges sections.
  $("level-more").onclick=()=>{closeSteps();if(window.RewindAssets)window.RewindAssets.open("levels");};
  $("level-more").hidden=!window.RewindAssets;
  // Intro steps: click (or Enter) opens a short explanation; Escape or a click elsewhere closes it.
  const stepButtons=[...document.querySelectorAll(".intro-process .step")];
  function closeSteps(except){
    for(const b of stepButtons)if(b!==except&&b.getAttribute("aria-expanded")==="true"){
      b.setAttribute("aria-expanded","false");$(b.getAttribute("aria-controls")).hidden=true;
    }
  }
  for(const b of stepButtons)b.onclick=e=>{
    e.stopPropagation();
    const open=b.getAttribute("aria-expanded")!=="true";
    closeSteps(b);b.setAttribute("aria-expanded",String(open));$(b.getAttribute("aria-controls")).hidden=!open;
  };
  // A click elsewhere, or on the open note itself (it may sit over the other steps), closes it.
  document.addEventListener("click",e=>{if(!e.target.closest(".intro-process")||e.target.closest(".step-pop"))closeSteps();});
  document.addEventListener("keydown",e=>{
    if(e.key!=="Escape")return;
    const open=stepButtons.find(b=>b.getAttribute("aria-expanded")==="true");
    if(open){closeSteps();open.focus();}
  });
  $("start").addEventListener("click",()=>closeSteps());
  // The dark step cards answer the pointer like the pack cards. A soft Lilac
  // glow follows it, and the card tilts a little toward it while the sheen drifts the other
  // way. Only custom properties used by transforms change, so nothing repaints. Reduced
  // motion keeps the glow, centred, with no tilt; keyboard focus shows the same centred glow.
  const stepTilt=!reduced&&matchMedia("(hover: hover)").matches;
  const stepProps=["--gx","--gy","--rx","--ry","--sx"];
  for(const b of stepButtons){
    b.addEventListener("pointermove",e=>{
      if(e.pointerType==="touch"||!stepTilt)return;
      const r=b.getBoundingClientRect(),x=clamp((e.clientX-r.left)/r.width,0,1),y=clamp((e.clientY-r.top)/r.height,0,1);
      b.style.setProperty("--gx",`${((x-.5)*r.width).toFixed(1)}px`);b.style.setProperty("--gy",`${((y-.5)*r.height).toFixed(1)}px`);
      b.style.setProperty("--ry",`${((x-.5)*10).toFixed(2)}deg`);b.style.setProperty("--rx",`${((.5-y)*8).toFixed(2)}deg`);
      b.style.setProperty("--sx",`${((.5-x)*32).toFixed(1)}px`);
    });
    b.addEventListener("pointerleave",()=>{for(const p of stepProps)b.style.removeProperty(p);});
  }
  // Hover motion starts only once the pointer really moves, so a resting cursor
  // never sets the intro moving on load. Keyboard focus works from the start.
  document.addEventListener("pointermove",()=>document.body.classList.add("hover-ok"),{once:true});
  if(!window.REWIND_EXPORT)document.addEventListener("visibilitychange",()=>{lastFrame=0;});
  /* Space plays and pauses the replay wherever focus sits in it: Play, Speed, Restart,
     the timeline, an agent, the logo, a header button. It used to bail on
     any focused button or link, so Space changed the speed, restarted, opened About or
     did nothing. It toggles once and never also presses the focused control (its keyup
     is swallowed too); holding it down toggles once. Not in a dialog, the map, the pack
     or the card page, not while typing, and not on a band's Skip, where Space skips.
     Before Play My Rewind, the landing's buttons keep their own Space. */
  const typing=el=>el.isContentEditable||["TEXTAREA","SELECT"].includes(el.tagName)||(el.tagName==="INPUT"&&el.type!=="range");
  let spaceTaken=false;
  document.addEventListener("keydown",e=>{
    if(e.defaultPrevented||e.metaKey||e.ctrlKey||e.altKey)return;
    if(mapOpen||storyOpen||document.querySelector("dialog[open]")||document.body.classList.contains("is-finale"))return;
    const el=document.activeElement||document.body;
    const control=el!==document.body&&(typing(el)||["INPUT","BUTTON","SUMMARY","A"].includes(el.tagName));
    if(e.code==="Space"){
      if(typing(el)||el===$("milestone-skip")||(!started&&control))return;
      e.preventDefault();spaceTaken=true;
      if(!e.repeat)$("play").click();
      return;
    }
    if(control)return;
    if(e.code==="ArrowRight"){e.preventDefault();seek(position+3);}
    if(e.code==="ArrowLeft"){e.preventDefault();seek(position-3);}
  });
  document.addEventListener("keyup",e=>{if(e.code==="Space"&&spaceTaken){spaceTaken=false;e.preventDefault();}});
  /* ---------- Hover and focus: a small card about one identity ---------- */
  const hitLayer=$("agent-hits"),tip=$("agent-tip"),hitButtons=new Map();
  const describe=s=>`${harnessLabel(s.harness)} ${isSub(s)?"sub-agent":"agent"}, ${s.model||"model not recorded"}`;
  function syncHits(){
    const live=started&&position<pacing.recapAt&&!hold.beat?.opening?visible.filter(s=>!inCluster(s)&&location(s)):[];
    const keep=new Set(live.map(s=>s.id));
    for(const [id,b] of hitButtons)if(!keep.has(id)){if(hover.id===id)hideTip();b.remove();hitButtons.delete(id);}
    for(const s of live){
      let b=hitButtons.get(s.id);
      if(!b){
        b=element("button","agent-hit");b.type="button";b.setAttribute("aria-label",describe(s));
        b.onpointerenter=b.onfocus=()=>showTip(s);
        b.onpointerleave=b.onblur=()=>hideTip(s);
        hitLayer.append(b);hitButtons.set(s.id,b);
      }
      const loc=location(s),r=Math.round(Math.max(reach(s)+6,isSub(s)?12:20));
      b.style.cssText=`left:${loc.x-r}px;top:${loc.y-r}px;width:${2*r}px;height:${2*r}px`;
    }
  }
  function showTip(s){
    hover.id=s.id;hover.since=hoverClock();
    const kids=families.get(s.id)?.length||0,parent=isSub(s)?byId.get(s.parent):null;
    const head=element("div","tip-head");
    head.innerHTML=Logos.svg(Logos.harnessIcon(s.harness),"tip-logo");
    head.append(element("strong","",`${harnessLabel(s.harness)} ${isSub(s)?"sub-agent":"agent"}`));
    const rows=element("dl","tip-rows"),yearRows=element("dl","tip-rows");
    let into=rows;
    const row=(key,value,cls="")=>{const dd=element("dd",cls);if(typeof value==="string")dd.textContent=value;else dd.append(value);into.append(element("dt",cls,key),dd);};
    const swatch=element("span","tip-model");swatch.style.setProperty("--tint",s.tint);swatch.append(s.model||"Not recorded");
    row("Model",swatch);
    row("First seen",date(s.start,{month:"short",day:"numeric",year:"numeric"}));
    if(parent)row("Started by",`${harnessLabel(parent.harness)} agent`);
    else row("Sub-agents",kids?exact(kids):"None");
    // Access, logins and ways in cover the whole history, not the replay's current date,
    // so they sit under their own "This year" label.
    into=yearRows;
    if(s.access.length){
      const list=element("span","tip-access");
      // Named systems first, then places on this computer and the web.
      const top=[...s.access.filter(n=>!LOCAL_PLACES.has(n)),...s.access.filter(n=>LOCAL_PLACES.has(n))];
      for(const name of top.slice(0,3)){
        const pill=element("span","tip-pill");pill.innerHTML=Logos.svg(accessIcon(name),"access-logo");
        pill.append(accessName(name));list.append(pill);
      }
      row("Top access",list);
      // The logins it used. Rewind never sees the keys or tokens.
      const {count:usedCount,words:used}=identityWords(s.id);
      // Logins and Through are the details a short landscape screen leaves out ("tip-more").
      if(usedCount)row(usedCount===1?"Login":"Logins",used.slice(0,3).join(", ")+(used.length>3?` +${used.length-3}`:""),"tip-more");
      const ways=new Set();for(const e of s.events)for(const v of Object.values(e.via||{}))if(CHANNEL_SHORT[v])ways.add(v);
      if(ways.size)row("Through",Object.keys(CHANNEL_SHORT).filter(k=>ways.has(k)).map(k=>CHANNEL_SHORT[k]).join(", "),"tip-more");
    }else row("Access","None recorded");
    tip.replaceChildren(head,rows,element("p","tip-scope","This year"),yearRows);tip.hidden=false;
    // Beside the character, on whichever side has room, never under the counters.
    const loc=location(s),r=reach(s)+12,box=tip.getBoundingClientRect();
    const limit=width<=720?width-12:Math.min(width-12,document.querySelector("aside").getBoundingClientRect().left-12);
    let x=loc.x+r;if(x+box.width>limit)x=loc.x-r-box.width;
    x=clamp(x,12,Math.max(12,limit-box.width));
    const y=clamp(loc.y-box.height/2,stage?.top??80,Math.max(80,height-box.height-140));
    tip.style.left=`${Math.round(x)}px`;tip.style.top=`${Math.round(y)}px`;
  }
  function hideTip(s){if(!s||hover.id===s.id){hover.id=null;tip.hidden=true;}}
  // A local replay is the norm, so only the demo case is worth labelling.
  // No header "Example history" pill; the demo label stays in the opening
  // footer, About and the card page subtitle.
  document.querySelector(".header-right").hidden=true;
  $("source-label").textContent="Example history";
  // Landing headline. Always "year", as in older versions, even for a
  // week of history; the line under it gives the exact dates.
  const span="year";
  // A range across a new year shows the year on both dates ("Dec 3, 2025 to Nov 9, 2026").
  const startYear=sessions.length&&zoneDate(data.start,{year:"numeric"})!==zoneDate(data.end,{year:"numeric"});
  // One day of history reads "Nov 10, 2026" ("on Nov 10, 2026"), never "Nov 10 to Nov 10".
  const fullDay=t=>zoneDate(t,{month:"short",day:"numeric",year:"numeric"});
  const oneDay=sessions.length>0&&fullDay(data.start)===fullDay(data.end);
  const rangeText=!sessions.length?"":oneDay?fullDay(data.end)
    :`${zoneDate(data.start,startYear?{month:"short",day:"numeric",year:"numeric"}:{month:"short",day:"numeric"})} to ${fullDay(data.end)}`;
  const rangePhrase=oneDay?`on ${rangeText}`:`from ${rangeText}`;
  $("intro-span").textContent=`Your ${span}`;
  // One quiet line under Play, the dates and the real, calmer
  // length of this replay ("Jun 14 to Nov 9, 2026 · About 1 minute").
  const minutes=Math.max(1,Math.round((playSeconds||total)/60));
  // Each part keeps together; the dots are their own spans, so a phone can put the
  // dates on line 1 and the rest on line 2 without a dot starting a line.
  if(sessions.length)$("intro-range").replaceChildren(...[rangeText,`About ${minutes===1?"1 minute":`${minutes} minutes`}`,
    ...(data.demo?["Example history"]:[])].flatMap((part,i)=>{
      const sep=element("span","meta-sep"," \u00b7 ");sep.setAttribute("aria-hidden","true");
      return [...(i?[sep]:[]),element("span","meta-part",part)];}));
  else $("intro-range").textContent="No sessions found in this date range.";
  // The drawn steps carry the real Claude logo and the official Cyera symbol as
  // static SVG in index.html, so the first paint already shows them.
  $("assets-button").hidden=!window.RewindAssets;
  $("range-start").textContent=sessions.length?calendarLabel(data.start):"";
  $("range-end").textContent=sessions.length?calendarLabel(data.end):"";
  // This marks >90% coverage in each observed 7-day block from this point onward.
  // Missing details can remain on either side; their cause is unknown.
  const fullFrom=typeof data.fullUsageFrom==="number"?data.fullUsageFrom:null;
  const coverage=data.usageCoverage||{status:"partial"};
  const partial=coverage.status==="partial"||coverage.status==="unavailable";
  const fullFromDate=fullFrom!==null?date(fullFrom,{month:"long",day:"numeric",year:"numeric"}):"";
  const coverageNote=coverage.status==="empty"?"No history is available for this replay."
    :coverage.status==="unavailable"?"AI token usage is unavailable in this history. The zero counter does not mean zero usage."
    :fullFrom!==null?`From ${fullFromDate}, more than 90% of sessions in every 7-day stretch shown have AI token counts and model names. Totals can still be incomplete, especially earlier. Some of the later rise may reflect better records. We cannot tell why older details are missing.`
    :partial?"Some agents are missing AI token counts or model names. The totals are incomplete; unavailable usage does not mean zero usage."
    :"Every agent shown has AI token counts and model names. Older activity may still be missing from this history.";
  $("coverage-note").textContent=coverageNote;
  $("models-note").textContent=coverage.status==="unavailable"?"AI token usage unavailable":"";
  $("models").classList.toggle("note-only",coverage.status==="unavailable");
  if(partial&&sessions.length){
    const mark=$("coverage-mark");
    mark.classList.remove("hidden");
    mark.style.width=fullFrom!==null?`${clamp(story(fullFrom)/railEnd*100,0,100)}%`:"100%";
    $("coverage-mark-label").textContent=fullFrom!==null?"Earlier counts are partial":"Some history is missing";
  }
  calendarTicks();
  // The legend fills in as each kind of agent arrives: the same logo badge as
  // in the scene (Haze ring, since the ring tint there marks the model) and its name.
  for(const [name,born] of arrivals){
    const entry=element("span","harness-entry pending"),portrait=element("canvas","harness-portrait");
    portrait.width=96;portrait.height=96;portrait.setAttribute("aria-hidden","true");
    drawBadge(portrait.getContext("2d"),name,48,48,44,HAZE,1,1,5);
    entry.append(portrait,element("span","",harnessLabel(name)));
    legendEntries.push({born,entry});
    $("harness-key").append(entry);
  }
  const lineKey=(cls,text)=>{const item=element("span",`line-key ${cls}`);item.append(element("i"),element("span","",text));return item;};
  $("line-key").append(lineKey("line-you","Started by you"));
  if(helperPrefix[sessions.length])$("line-key").append(lineKey("line-helper","Sub-agent"));
  if(links.length)$("line-key").append(lineKey("line-message","Agent-to-agent send"));
  /* ---------- The end: card page (its persona tile flips in), storage, tidy-up, video end card ---------- */
  // Built once from the same recorded totals, model aliases and logos as the scene.
  // The repository address and invite text come from the export (one constant in rewind.py).
  const invite=data.invite&&typeof data.invite==="object"?data.invite:{};
  const REPO_URL=typeof invite.url==="string"&&/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+$/.test(invite.url)?invite.url
    :"";
  const REPO=REPO_URL.replace(/^https:\/\//,"");
  const PROMPT=REPO_URL&&typeof invite.prompt==="string"&&invite.prompt.length<400&&invite.prompt.includes(REPO_URL)?invite.prompt
    :REPO_URL?`Run ${REPO_URL} locally and show me a rewind of my coding-agent history. Read RUN.md before running.`:"";
  // Links and invites appear only when the export marks the repository public.
  const REPO_PUBLIC=invite.public===true&&!!REPO_URL;
  const profile=RewindProfile.classify(data);
  const persona=RewindProfile.persona(data);
  const personaRule=(RewindProfile.personas.find(p=>p.id===persona.id)||{}).rule||"";
  // A photo per persona replaces the pixel-art emblem everywhere (pack,
  // card page, share card, video). rewind.py embeds assets/personas/<name>.webp as data;
  // without it the photo tile stays plain Black. One still image, so no frame loop.
  const PHOTOS=(()=>{try{const v=JSON.parse($("persona-photos").textContent);return v&&typeof v==="object"?v:{};}catch{return {};}})();
  const photoSrc=typeof PHOTOS[persona.photo]==="string"&&PHOTOS[persona.photo].startsWith("data:image/")?PHOTOS[persona.photo]:"";
  const emblemLoop=1,emblemStill=0;
  let photoImage=null;
  function photoReady(){
    if(photoImage||!photoSrc)return Promise.resolve(photoImage);
    const image=new Image();image.src=photoSrc;
    return image.decode().then(()=>(photoImage=image)).catch(()=>null);
  }
  // Puts the photo in an <img> (hidden from screen readers; the name says who it is).
  const showPhoto=img=>{if(!img)return;img.alt="";img.setAttribute("aria-hidden","true");img.decoding="async";
    if(photoSrc)img.src=photoSrc;else img.removeAttribute("src");img.classList.toggle("no-photo",!photoSrc);};
  const helperTotal=helperPrefix[sessions.length];
  const agentsStarted=sessions.length-helperTotal;
  const finalTokens=prefix[prefix.length-1].total;
  // What agents accessed, with the channel each place was reached through. Only
  // systems outside this computer count as systems; the rest are places on this computer and the web.
  const systems=(()=>{
    const summary=data.identities&&data.identities.systems;
    if(summary&&typeof summary==="object")
      return Object.entries(summary).map(([name,v])=>({name,count:Number(v&&(v.agents??v.identities))||0,via:(v&&v.via)||{},
        counted:typeof v?.counted==="boolean"?v.counted:!LOCAL_PLACES.has(name)}));
    const map=new Map();
    for(const s of sessions){
      const seen=new Set();
      for(const e of s.events)for(const name of e.access||[]){
        if(!map.has(name))map.set(name,{name,count:0,via:{},counted:!LOCAL_PLACES.has(name)});
        const row=map.get(name),via=(e.via||{})[name];
        if(!seen.has(name)){seen.add(name);row.count++;}
        if(via)row.via[via]=(row.via[via]||0)+1;
      }
    }
    return [...map.values()];
  })().filter(r=>r.count>0);
  // One order everywhere, the map's own: agents and sub-agents first, then
  // the number of days the system was reached, then the name. UTC days, as on the map.
  {
    const days=new Map();
    for(const e of allEvents)for(const name of e.access||[]){
      if(!days.has(name))days.set(name,new Set());
      days.get(name).add(Math.floor(e.at/86400));
    }
    const dayCount=name=>days.get(name)?.size||0;
    systems.sort((a,b)=>b.count-a.count||dayCount(b.name)-dayCount(a.name)||a.name.localeCompare(b.name));
  }
  const namedSystems=systems.filter(r=>r.counted),localPlaces=systems.filter(r=>!r.counted);
  const systemCount=Number.isFinite(data.identities?.systemCount)?Math.round(data.identities.systemCount):namedSystems.length;
  const channelText=via=>Object.keys(CHANNEL_SHORT).filter(k=>(via[k]||0)>0)
    .sort((a,b)=>(via[b]||0)-(via[a]||0)).map(k=>CHANNEL_SHORT[k]).join(", ");
  const finalModels=new Map();
  for(const e of events)if(e.kind==="usage"){const name=displayModel(e.model);finalModels.set(name,(finalModels.get(name)||0)+sum(e));}
  const rankedModels=[...finalModels].filter(([,v])=>v>0).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));

  // Kept in step with profile.js.
  const LEVEL_LINES={uncharted:"Uncharted is the first level.",stargazer:"Stargazer starts at 14 days of history",
    orbiter:"Orbiter starts at 8 active days in the last 30",voyager:"Voyager starts at 20 active days and 40 active hours in the last 30"};
  const BADGE_LINES={missionControl:"Mission Control starts at 5 messages between agents, on 2 days",scout:"Scout starts at 6 models, each on 3 or more days",
    nightWatch:"Night Watch starts at 60% of active hours from 10 pm to 6 am, on 3 nights. Needs your time zone.",
    comet:"Comet starts at 20 agents and sub-agents started within one hour"};
  // Level and earned badges: rows on the personality story card. The
  // ladder and the badge rules live in About and Assets.
  $("rank-title").textContent=profile.rank.title;
  $("level-count").textContent=profile.rank.title;
  $("level-note").textContent=profile.badges.length?`${plural(profile.badges.length,"badge","badges")} earned.`:"No badges yet.";
  $("level-toggle").setAttribute("aria-label",`Level, ${profile.rank.title}`);
  // Each level and badge shows its picture, the fact that earned it and
  // where it starts, like the reasons above. The full ladder stays in About and Assets.
  $("rank-subtitle").textContent=profile.rank.subtitle;
  $("rank-rule").textContent=LEVEL_LINES[profile.rank.id]||"";
  RewindProfile.paint($("rank-portrait"),profile.rank.id);
  const badgeCaption=element("p","badges-caption",profile.badges.length===1?"Badge earned":`${plural(profile.badges.length,"badge","badges")} earned`);
  $("profile-badges").replaceChildren(badgeCaption,...profile.badges.map(b=>{
    const row=element("div","level-row badge-row"),art=document.createElement("canvas");
    art.className="rank-portrait";art.setAttribute("aria-hidden","true");RewindProfile.paint(art,b.id);
    const text=element("div","level-text"),head=element("p","level-head");
    head.append(element("span","level-label","Badge")," ",element("strong","",b.title));
    text.append(head,element("p","level-fact",b.subtitle),element("p","level-rule",BADGE_LINES[b.id]||""));
    row.append(art,text);return row;}));
  if(profile.badges.length){const names=element("p","level-head badge-names");
    names.append(element("span","level-label",profile.badges.length===1?"Badge":"Badges")," ",element("strong","",profile.badges.map(b=>b.title).join(", ")));
    $("profile-badges").append(names);}
  $("profile-badges").hidden=!profile.badges.length;
  for(const level of RewindProfile.levels){
    const item=element("li");item.append(element("strong","",`${level.title}: `),level.rule);
    $("about-ladder").append(item);
  }
  $("profile-note").textContent=profile.explanation;
  for(const rule of RewindProfile.rules){
    const item=element("li");item.append(element("strong","",`${rule.title}: `),rule.text);
    $("profile-rules").append(item);
  }
  $("profile-earned").textContent=profile.earned.length
    ?`All earned badges: ${profile.earned.map(b=>`${b.title} (${b.subtitle})`).join("; ")}.`
    :"No specialty badges earned in this replay.";
  // The seven rules in order, then The Galaxy, the fallback when none fits.
  for(const p of [...RewindProfile.personas,RewindProfile.original]){
    const item=element("li");item.append(element("strong","",`${p.name}: `),p.rule);
    $("persona-rules").append(item);
  }

  // Personality: the hero tile of the share card, and story card 3. The page itself
  // no longer repeats it.
  $("endcard-name").textContent=persona.name;
  $("share-card").setAttribute("aria-label",`Your share card. My agent personality: ${persona.name}. ${persona.tagline} ${compact(finalTokens)} AI tokens, ${exact(agentsStarted)} agents started, ${exact(helperTotal)} sub-agents started.`);
  showPhoto($("endcard-photo"));

  // Title and one summary line. The card already carries the counts, so the line
  // gives what it does not: the dates.
  $("recap-summary").textContent=sessions.length
    ?`Your coding agents ${rangePhrase}.`
    :"No sessions were found in this date range.";
  $("finale-title").innerHTML=`Your ${span}, <em>rewound</em>`;
  // The card page leads with your hero, beside the title.
  $("finale-persona-name").textContent=persona.name;
  $("finale-persona-name").classList.toggle("long",persona.name.length>14);
  fitOneLine($("finale-persona-name"),$("finale-persona").querySelector("figcaption")||$("finale-persona"));
  $("finale-tagline").textContent=persona.tagline;
  $("finale-persona").setAttribute("aria-label",`Your agent personality: ${persona.name}. ${persona.tagline}`);
  showPhoto($("finale-photo"));
  // The details are tabs. One panel shows at a time; arrow keys,
  // Home and End move between tabs, as in any tab list.
  const tabs=[...$("finale-tabs").querySelectorAll('[role="tab"]')];
  // A panel with more below fades at its bottom edge.
  for(const panel of document.querySelectorAll(".finale-panel")){
    const fade=()=>panel.classList.toggle("fades",panel.scrollTop+panel.clientHeight<panel.scrollHeight-2);
    panel.addEventListener("scroll",fade,{passive:true});
    if(typeof ResizeObserver!=="undefined"){const ro=new ResizeObserver(fade);ro.observe(panel);for(const c of panel.children)ro.observe(c);}
  }
  const shownTabs=()=>tabs.filter(t=>!t.hidden);
  function selectTab(tab,focus){
    for(const t of tabs){const on=t===tab;t.setAttribute("aria-selected",String(on));t.tabIndex=on?0:-1;$(t.getAttribute("aria-controls")).hidden=!on;}
    if(focus)tab.focus();
    // On phones the tab row scrolls: the chosen tab comes fully into view.
    if(tab.parentElement.scrollWidth>tab.parentElement.clientWidth)tab.scrollIntoView({block:"nearest",inline:"nearest",behavior:reduced?"auto":"smooth"});
  }
  // A side rail on wide screens, a scrolling row on phones.
  const railQuery=matchMedia("(min-width:721px)");
  const setRail=()=>$("finale-tabs").setAttribute("aria-orientation",railQuery.matches?"vertical":"horizontal");
  setRail();railQuery.addEventListener("change",setRail);
  for(const t of tabs){
    // Phones stack the panel under the tabs: a tap brings it into view above the action bar.
    t.onclick=()=>{selectTab(t);if(!railQuery.matches)$(t.getAttribute("aria-controls")).scrollIntoView({block:"nearest",behavior:reduced?"auto":"smooth"});};
    t.onkeydown=e=>{const list=shownTabs(),i=list.indexOf(t);
      const next=list[(i+1)%list.length],prev=list[(i-1+list.length)%list.length];
      const to={ArrowRight:next,ArrowDown:next,ArrowLeft:prev,ArrowUp:prev,Home:list[0],End:list[list.length-1]}[e.key];
      if(to){e.preventDefault();selectTab(to,true);}};
  }
  // A tab with nothing to show leaves the list; the first one left is selected.
  const hideTab=(tab,hide)=>{tab.hidden=hide;if(hide&&tab.getAttribute("aria-selected")==="true"&&shownTabs().length)selectTab(shownTabs()[0]);};
  // A bar row: logo and name (with how it was reached), bar, number.
  const barRow=(name,logo,detail,value,share,color,label)=>{
    const el=element("div","recap-row"),title=element("span","recap-row-name");
    if(logo)title.innerHTML=logo;
    title.append(element("span","",name));
    if(detail)title.append(element("small","",detail));
    const bar=element("span","bar"),fill=element("i");fill.style.width=`${Math.max(2,share*100)}%`;
    if(color)el.style.setProperty("--row-color",color);
    bar.append(fill);el.append(title,bar,element("strong","",value));
    if(label)el.setAttribute("aria-label",label);
    return el;
  };
  // How a system was reached; places on this computer and the web need no such line.
  const accessRow=(s,largest)=>barRow(accessName(s.name),Logos.svg(accessIcon(s.name),"access-logo"),s.counted?channelText(s.via):"",exact(s.count),
    s.count/largest,s.counted?HAZE:"rgba(86,84,78,.5)",`${accessName(s.name)}: ${usedBy(s.count)}${channelText(s.via)?`, through ${channelText(s.via)}`:""}`);
  // What your agents accessed: one systems number, then the systems (8 bars, then
  // "+N more"), then the places on this computer and the web, which never count.
  $("recap-systems-count").textContent=exact(systemCount);
  $("recap-systems-line").textContent="Systems outside this computer.";
  // The Access tab opens with how many agents acted as you on this computer.
  {const n=asYouAt(Infinity);$("recap-you").textContent=n?asYouLine(n):"";$("recap-you").hidden=!n;}
  const largestNamed=Math.max(1,...namedSystems.map(r=>r.count)),largestLocal=Math.max(1,...localPlaces.map(r=>r.count));
  // The list is already folded behind the Access pill, so opening it shows every system.
  namedSystems.forEach(s=>$("recap-access-bars").append(accessRow(s,largestNamed)));
  localPlaces.forEach(s=>$("recap-local-bars").append(accessRow(s,largestLocal)));
  $("recap-local-group").classList.toggle("hidden",!localPlaces.length);
  hideTab($("recap-access-title"),!systems.length);
  const recapModels=rankedModels.slice(0,4);
  const remainingTokens=rankedModels.slice(4).reduce((a,[,v])=>a+v,0);
  if(remainingTokens)recapModels.push([otherModels,remainingTokens]);
  const largestModel=Math.max(1,...recapModels.map(([,v])=>v));
  // The total on top, one bar split by model, then each model with its share.
  const modelSum=recapModels.reduce((a,[,v])=>a+v,0);
  const shareText=v=>{const pct=v/Math.max(1,modelSum)*100;return pct<1?"Under 1%":`${Math.round(pct)}%`;};
  $("recap-token-total").textContent=finalTokens>0?compact(finalTokens):compact(modelSum);
  $("recap-token-split").replaceChildren(...recapModels.map(([name,value])=>{
    const part=element("i");part.style.flexGrow=String(value);part.style.background=name===otherModels?HAZE:tintOf(name);return part;}));
  for(const [name,value] of recapModels){
    const color=name===otherModels?HAZE:tintOf(name);
    const row=barRow(name,`<i class="token-dot" style="background:${color}"></i>`,`${shareText(value)} of AI tokens`,compact(value),value/largestModel,color,
      `${name}: ${plural(value,"AI token","AI tokens")}, ${shareText(value)}`);
    $("recap-model-bars").append(row);
  }
  hideTab($("recap-models-toggle"),!recapModels.length&&!partial);
  // The tile leads with the AI token total, so its number never reads as "3 tokens".
  $("recap-models-count").textContent=finalTokens>0?compact(finalTokens):"";
  $("recap-models-count").hidden=!(finalTokens>0);
  $("recap-models-title").textContent="AI tokens";
  $("recap-models-note").textContent=rankedModels.length?`Across ${plural(rankedModels.length,"model","models")}.`:"AI tokens, not access tokens.";
  $("recap-models-toggle").setAttribute("aria-label",finalTokens>0
    ?`${plural(finalTokens,"AI token","AI tokens")}${rankedModels.length?`, across ${plural(rankedModels.length,"model","models")}`:""}`:"AI tokens by model");
  $("recap-coverage").textContent=$("models-note").textContent;
  // Storage: an iPhone-storage style bar of the history each tool keeps here.
  // Sizes come from the scanner (stat only); each row says what was counted.
  // Brand colours only, biggest first; the logo on each row names the tool.
  const STORAGE_TOOLS=new Set(["claude","codex","cursor","gemini","copilot","opencode","pi"]);
  // Salmon stays off the storage bar (it marks the persona chip, the Systems card and one model).
  // Lilac, Purples/2, Black first, as the model bars.
  const STORAGE_TINTS=[LILAC,PLUM,INK,PURPLE,"#e8c6ff",GREY,CLAY];
  const bytesText=n=>{
    const units=[["GB",1e9],["MB",1e6],["KB",1e3]];
    for(const [unit,size] of units)if(n>=size)return `${new Intl.NumberFormat("en",{maximumFractionDigits:n>=size*100?0:1}).format(n/size)} ${unit}`;
    return plural(n,"byte","bytes");
  };
  const storage=(Array.isArray(data.storage)?data.storage:[])
    .filter(r=>r&&STORAGE_TOOLS.has(r.harness)&&Number.isFinite(r.bytes)&&r.bytes>0)
    .sort((a,b)=>b.bytes-a.bytes);
  storage.forEach((r,i)=>{r.color=STORAGE_TINTS[i%STORAGE_TINTS.length];});
  const storageLabel=r=>typeof r.label==="string"&&cleanName(r.label)?r.label:`${harnessLabel(r.harness)} history`;
  // No sizes found: the pill still holds the tidy prompt, so the line says only that.
  if(!storage.length)$("storage-line").textContent="A prompt to tidy your agent history.";
  if(storage.length){
    const stored=storage.reduce((a,r)=>a+r.bytes,0);
    $("storage-view").hidden=false;
    $("storage-total").hidden=false;
    $("storage-total").textContent=bytesText(stored);
    $("storage-toggle").setAttribute("aria-label",`Storage, ${bytesText(stored)}`);
    $("storage-bar").setAttribute("aria-label",storage.map(r=>`${storageLabel(r)} ${bytesText(r.bytes)}`).join(", "));
    for(const r of storage){
      const seg=element("i");seg.style.background=r.color;
      seg.style.flexGrow=String(r.bytes);seg.style.minWidth="6px";
      $("storage-bar").append(seg);
      const item=element("li","storage-item"),head=element("span","storage-name");
      head.innerHTML=Logos.svg(Logos.harnessIcon(r.harness),"access-logo");
      const key=element("b","storage-key");key.style.background=r.color;
      head.prepend(key);head.append(element("span","",storageLabel(r)));
      item.append(head,element("strong","",bytesText(r.bytes)));
      if(Number.isFinite(r.oldest))item.append(element("span","storage-where",`Oldest record ${date(r.oldest,{month:"short",day:"numeric",year:"numeric"})}`));
      $("storage-list").append(item);
    }
    if(data.demo)$("storage-note").textContent+=" Example sizes.";
    $("storage-cleanup").hidden=!storage.some(r=>r.harness==="claude");
  }
  // Tidy up: a prompt to copy into your own agent. Rewind itself never deletes anything.
  const TIDY_PROMPT=`Help me safely tidy up the local data my AI coding agents keep on this computer. Start read-only and change nothing yet. Never touch settings, memory, login or credential files.
1. Find the history my coding agents keep (for example ~/.claude/projects, ~/.codex/sessions, ~/.gemini). For each tool, show its size, how many sessions it holds, and the oldest and newest dates. Do not open or print any conversation.
2. For Claude Code, tell me my cleanupPeriodDays setting (the default is 30). If my Claude Code version offers claude purge for a project, suggest that instead of moving files.
3. Cursor and OpenCode keep their history inside an app database (for Cursor, User/globalStorage/state.vscdb in its app data folder). For these, only report the size and tell me how to delete chats in the app itself. Never edit the database.
4. For tools that keep one file per session, find only old sessions. Ask me what counts as "old" first, and suggest 90 days. Never include anything recent or tied to a project I am still working on.
5. Show me a review list first: each item, its last-used date, its size, and why it looks safe to remove. Start with this warning: "These items go to the Trash. Once you empty it, they are gone and will not appear in future rewinds."
6. Ask me to confirm item by item, and to type "yes" for the whole list. If I am unsure about any item, keep it. Then move only the approved items to the Trash, never delete them permanently, and tell me what moved and how much space it frees.
7. Separately, list the connectors and MCP servers configured, names only. Do not open conversations. Tell me where to review or revoke each one. Do not revoke anything yourself.`;
  $("tidy-text").textContent=TIDY_PROMPT;
  async function copyText(text){
    try{await navigator.clipboard.writeText(text);return true;}catch{/* fall back below */}
    const area=element("textarea");area.value=text;area.setAttribute("readonly","");area.style.cssText="position:fixed;left:-9999px";
    document.body.append(area);area.select();
    let done=false;try{done=document.execCommand("copy");}catch{done=false;}
    area.remove();return done;
  }
  $("copy-tidy").onclick=async()=>{
    const done=await copyText(TIDY_PROMPT);
    $("tidy-status").textContent=done?"Copied. Paste it into your coding agent.":"Copy did not work here. Open See The Prompt and copy it from there.";
    if(!done)$("tidy-text").parentElement.open=true;
  };
  window.rewindTidyPrompt=()=>TIDY_PROMPT;

  /* Share card: drawn locally on a canvas, saved as PNG. Never a path, prompt or project name. */
  const SANS='Haffer,"Helvetica Neue",Helvetica,Arial,sans-serif',SERIF=SANS;  // The design has no serif; headlines are Haffer semibold.
  let cardFormat="portrait",logoImage=null,cardKey="";
  // Share My Card opens the card in a pop-up over the card page, and
  // the persona tile flips in again as it opens (cardIntro caps the reveal clock).
  let cardIntro=null;
  const shareDialog=$("share-dialog");
  let cardIntroTimer=0;
  $("open-share").onclick=()=>{
    cardIntro=reduced?null:performance.now();cardKey="";shareDialog.showModal();
    // The flip always lands on the finished card, even if the browser skips frames.
    clearTimeout(cardIntroTimer);
    if(cardIntro!==null)cardIntroTimer=setTimeout(()=>{cardIntro=null;cardKey="";renderShareCard();},(T.count[1]-T.flip[0]+.3)*1000);
  };
  $("close-share").onclick=()=>shareDialog.close();
  // A click on the dim backdrop closes it too.
  shareDialog.addEventListener("click",e=>{if(e.target===shareDialog)shareDialog.close();});
  shareDialog.addEventListener("close",()=>{cardIntro=null;clearTimeout(cardIntroTimer);if(!window.REWIND_EXPORT)$("open-share").focus({preventScroll:true});});
  const fontsReady=()=>Promise.all([document.fonts.load(`500 40px ${SANS}`),document.fonts.load(`600 40px ${SERIF}`)]).catch(()=>{});
  function logoReady(){
    if(logoImage)return Promise.resolve(logoImage);
    const source=document.querySelector(".brand svg");
    if(!source)return Promise.resolve(null);
    // The share card is Black, so its logo is Offwhite (the official logo, never recoloured otherwise).
    const copy=source.cloneNode(true);copy.setAttribute("color","#fbfbfb");copy.setAttribute("width","540");copy.setAttribute("height","132");
    const image=new Image();
    image.src="data:image/svg+xml;charset=utf-8,"+encodeURIComponent(new XMLSerializer().serializeToString(copy).replace(/currentColor/g,"#fbfbfb"));
    return image.decode().then(()=>(logoImage=image)).catch(()=>null);
  }
  function fitFont(g,text,weight,family,size,max){
    let s=size;g.font=`${weight} ${s}px ${family}`;
    while(s>14&&g.measureText(text).width>max){s-=2;g.font=`${weight} ${s}px ${family}`;}
    return s;
  }
  function wrap(g,text,max){
    const lines=[];let line="";
    for(const word of String(text).split(/\s+/)){
      const next=line?`${line} ${word}`:word;
      if(line&&g.measureText(next).width>max){lines.push(line);line=word;}else line=next;
    }
    if(line)lines.push(line);
    return lines;
  }
  // The finished face of the persona tile: what a saved card always shows
  // (final numbers, the still emblem, the dot ring at rest).
  const FACE={step:8,name:1,tagline:1,frame:emblemStill,count:1,ring:null};
  // The share card is clean and concise for social. A Black card with the
  // logo, the persona photo as a tall band, then a Black panel with rounded top corners over
  // the photo: the Lilac name, the tagline, three dark stat tiles with borders, a dashed
  // Lilac line and the privacy line. No edition pill, proof line, level, systems or chips.
  // The header carries the product name beside the logo.
  // The 9:16 story keeps every word inside y 250 to 1670.
  function drawShareCard(canvas,format,reveal=FACE){
    const story=format==="story",W=1080,H=story?1920:1350,P=63;
    if(canvas.width!==W)canvas.width=W;
    if(canvas.height!==H)canvas.height=H;
    // "tall", never "story", which is the story overlay's own class.
    canvas.classList.toggle("tall",story);
    const g=canvas.getContext("2d");
    const CARD=INK,LIGHT="#fbfbfb",SOFT_LIGHT=CLAY,EDGE="rgba(251,251,251,.22)",TILE="rgba(251,251,251,.05)";
    g.fillStyle=CARD;g.fillRect(0,0,W,H);
    g.globalAlpha=1;g.textBaseline="alphabetic";g.textAlign="left";
    // Header: the logo, a thin Stone divider and the product name in plain
    // Offwhite, as in the site header. No pill and no year.
    const headTop=story?250:56,logoW=196,logoH=48;
    if(logoImage)g.drawImage(logoImage,P,headTop,logoW,logoH);
    const divX=P+logoW+32,productSize=story?34:30;
    g.fillStyle=GREY;g.fillRect(divX,headTop+logoH/2-20,2,40);
    g.font=`400 ${productSize}px ${SANS}`;g.fillStyle=LIGHT;g.fillText("Agent Rewind",divX+34,headTop+logoH/2+productSize*.35);
    const photoTop=headTop+logoH+44;
    // The blocks under the photo, measured first so the photo takes the room that is left.
    const textW=W-2*P;
    // The 9:16 story is read on a phone, so its type is larger.
    let nameSize=story?120:105;g.font=`500 ${nameSize}px ${SANS}`;
    while(nameSize>56&&g.measureText(persona.name).width>textW){nameSize-=2;g.font=`500 ${nameSize}px ${SANS}`;}
    // The tagline: one line where it fits (post 34 down to 28 px, story 44 down to 38), else two.
    const tagMax=story?44:34,tagMin=story?38:28;
    let tagSize=tagMax;g.font=`400 ${tagSize}px ${SANS}`;
    while(tagSize>tagMin&&g.measureText(persona.tagline).width>textW){tagSize-=1;g.font=`400 ${tagSize}px ${SANS}`;}
    const tagLead=Math.round(tagSize*1.32),tagLines=wrap(g,persona.tagline,textW).slice(0,2);
    const th=story?176:132,valueSize=story?84:64,labelSize=story?34:26,footSize=story?34:30;
    const gaps={name:40,tag:20,tiles:44,line:44};
    // The footer: the privacy line, then the repository (once it is public). They share a
    // line where both fit, else the repository takes its own line under it.
    const footLeft="Runs on my computer. Nothing is uploaded.",footRight=REPO_PUBLIC?`Run yours: ${REPO}`:"";
    g.font=`400 ${footSize}px ${SANS}`;
    const footTwo=!!footRight&&g.measureText(footLeft).width+g.measureText(footRight).width+40>textW;
    const footLead=Math.round(footSize*1.35);
    const belowH=gaps.name+nameSize*1.02+gaps.tag+tagLines.length*tagLead+gaps.tiles+th+gaps.line+2+footSize+30+(footTwo?footLead:0);
    const bottom=story?1670:H-34;
    // The photo band takes the room that is left (at least 240 px).
    const photoH=Math.round(Math.max(240,bottom-photoTop-belowH));
    const panelTop=photoTop+photoH;
    // The photo, cover-fitted, running under the panel's rounded corners. As the card first
    // appears, the photo band flips in eight stepped frames, as the earlier hero tile did.
    const face=reveal.step>=4,scaleX=face?(reveal.step-4)/4:1-reveal.step/4,cx=W/2;
    g.save();
    g.translate(cx,0);g.scale(Math.max(.02,scaleX),1);g.translate(-cx,0);
    const bandH=photoH+60;
    g.save();g.beginPath();g.rect(0,photoTop,W,bandH);g.clip();
    if(face&&photoImage){
      const iw=photoImage.naturalWidth||photoImage.width,ih=photoImage.naturalHeight||photoImage.height;
      // Cover fit: crop the source to the band's shape, so only the band is drawn.
      const scale=Math.max(W/iw,bandH/ih),sw=W/scale,sh=bandH/scale;
      g.imageSmoothingEnabled=true;g.imageSmoothingQuality="high";
      g.drawImage(photoImage,(iw-sw)/2,(ih-sh)/2,sw,sh,0,photoTop,W,bandH);
    }else{
      // The back (and a card without its photo): quiet Deep Purple with one line.
      g.fillStyle="#441363";g.fillRect(0,photoTop,W,bandH);
      if(!face){g.font=`400 30px ${SANS}`;g.fillStyle=SOFT_LIGHT;g.textAlign="center";
        g.fillText("My agent personality",cx,photoTop+photoH/2+10);g.textAlign="left";}
    }
    g.restore();g.restore();
    // The panel over the photo, rounded on top.
    g.fillStyle=CARD;g.beginPath();g.moveTo(0,H);g.lineTo(0,panelTop+49);g.arcTo(0,panelTop,49,panelTop,49);
    g.lineTo(W-49,panelTop);g.arcTo(W,panelTop,W,panelTop+49,49);g.lineTo(W,H);g.closePath();g.fill();
    let y=panelTop+gaps.name;
    // The name in Lilac wipes in from the left.
    g.font=`500 ${nameSize}px ${SANS}`;
    g.save();g.beginPath();g.rect(P-4,y-4,(textW+8)*reveal.name,nameSize*1.25+8);g.clip();
    g.fillStyle=LILAC;g.fillText(persona.name,P,y+nameSize*.8);g.restore();
    y+=nameSize*1.02+gaps.tag;
    g.font=`400 ${tagSize}px ${SANS}`;g.fillStyle=LIGHT;
    g.globalAlpha=reveal.tagline;for(const line of tagLines){g.fillText(line,P,y+tagSize*.8);y+=tagLead;}
    g.globalAlpha=1;y+=gaps.tiles;
    // Three stats in dark tiles with borders; they count up as the card first appears.
    const k=reveal.count??1,up=n=>Math.round(n*k);
    const stats=[[compact(up(finalTokens)),"AI tokens"],[exact(up(agentsStarted)),"Agents started"],[exact(up(helperTotal)),"Sub-agents started"]];
    const gap=21,tw=(W-2*P-gap*2)/3;
    stats.forEach(([value,label],i)=>{
      const x=P+i*(tw+gap);
      g.fillStyle=TILE;roundRect(g,x,y,tw,th,14);g.fill();g.strokeStyle=EDGE;g.lineWidth=2;roundRect(g,x+1,y+1,tw-2,th-2,13);g.stroke();
      fitFont(g,value,500,SANS,valueSize,tw-44);g.fillStyle=LILAC;g.fillText(value,x+22,y+th*.5);
      fitFont(g,label,400,SANS,labelSize,tw-38);g.fillStyle=LIGHT;g.fillText(label,x+22,y+th*.8);
    });
    y+=th+gaps.line;
    // A dashed Lilac line, then privacy (and the repo once it is public).
    g.strokeStyle=LILAC;g.lineWidth=2;g.setLineDash([10,10]);g.beginPath();g.moveTo(P,y+1);g.lineTo(W-P,y+1);g.stroke();g.setLineDash([]);
    g.font=`400 ${footSize}px ${SANS}`;
    // The repo line appears only once the repository opens for everyone (REPO_PUBLIC).
    // The footer is Clay, so it reads on Black.
    g.fillStyle=CLAY;g.fillText(footLeft,P,y+footSize+18);
    if(footRight&&footTwo){g.fillStyle=LILAC;fitFont(g,footRight,400,SANS,footSize,textW);g.fillText(footRight,P,y+footSize+18+footLead);}
    else if(footRight){g.textAlign="right";g.fillStyle=LILAC;g.fillText(footRight,W-P,y+footSize+18);g.textAlign="left";}
  }
  async function renderShareCard(){
    await Promise.all([fontsReady(),logoReady(),photoReady()]);
    drawShareCard($("share-card"),cardFormat);cardKey=`${cardFormat}|face`;
  }
  // Fonts and the logo load once up front, so the card can be drawn on any frame.
  Promise.all([fontsReady(),logoReady(),photoReady()]).then(()=>{cardKey="";});
  const setFormat=format=>{
    cardFormat=format;
    $("share-dialog").dataset.format=format;
    $("format-portrait").setAttribute("aria-pressed",String(format==="portrait"));
    $("format-story").setAttribute("aria-pressed",String(format==="story"));
    // A new shape shows the finished card at once; the opening reveal does not replay.
    cardIntro=null;clearTimeout(cardIntroTimer);
    cardKey="";renderShareCard();
  };
  $("format-portrait").onclick=()=>setFormat("portrait");
  $("format-story").onclick=()=>setFormat("story");
  const say=text=>{$("video-status").textContent=text;};
  // Saving draws the still face first, so the PNG never catches a moving frame.
  function saveCard(){
    drawShareCard($("share-card"),cardFormat);cardKey=`${cardFormat}|face`;
    return new Promise(resolve=>$("share-card").toBlob(blob=>{
      if(!blob){resolve(false);return;}
      const url=URL.createObjectURL(blob),link=document.createElement("a");
      link.href=url;link.download=cardFormat==="story"?"my-rewind-story.png":"my-rewind-card.png";
      document.body.append(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),4000);
      resolve(true);
    },"image/png"));
  }
  $("save-card").onclick=async()=>{
    await Promise.all([fontsReady(),logoReady(),photoReady()]);
    say(await saveCard()?"Card saved. It was made on this computer.":"The card could not be saved. Please try again.");
  };
  // Posts: short, counts only, never a path, prompt or project name.
  let postMode="card";
  const firstSentence=`I ran Agent Rewind on my coding agents: ${plural(agentsStarted,"agent","agents")}, `
    +`${plural(helperTotal,"sub-agent","sub-agents")}, ${compact(finalTokens)} AI tokens.`;
  // The link goes in only once the repository opens for everyone; until then the
  // post would send outsiders to a page they cannot open. The page cannot attach
  // the card itself, so the post never claims "attached".
  const postText=()=>`${firstSentence} Runs on my computer. Nothing is uploaded.`+(REPO_PUBLIC?` Make yours: ${REPO_URL}`:"");
  // X counts any link as 23 characters; the post is the first sentence and the link, under 280.
  const X_LIMIT=280,X_LINK=23;
  const xText=()=>{
    let first=firstSentence;
    if(first.length+1+X_LINK>X_LIMIT)first=first.slice(0,X_LIMIT-X_LINK-2).replace(/\s+\S*$/,"")+".";
    return REPO_PUBLIC?`${first} ${REPO_URL}`:first;
  };
  const xLength=()=>REPO_PUBLIC?xText().length-REPO_URL.length+X_LINK:xText().length;
  window.rewindPosts=()=>({linkedin:postText(postMode),x:xText(),xLength:xLength(),invite:PROMPT,mode:postMode,linked:REPO_PUBLIC});
  // The paste keys for this computer: Command V on a Mac, Ctrl V elsewhere.
  const MAC=/Mac|iPhone|iPad|iPod/.test(navigator.userAgentData?.platform||navigator.platform||navigator.userAgent);
  const PASTE_KEYS=MAC?"\u2318V":"Ctrl+V";
  // How sharing works: steps 2 and 3 say what the share buttons do in the chosen mode.
  const SHARE_STEPS={
    card:["Share On LinkedIn or Share On X copies your card and opens a new post with your words in it.",`Click in the post, press ${PASTE_KEYS} to add the card, check it, then post.`],
    video:["Share On LinkedIn or Share On X opens a new tab and copies your post.","Attach your video there, check it, then post."],
    text:["Share On LinkedIn or Share On X opens a new tab and copies your post.","If the box in that tab is empty, paste your post."]};
  // The one closed line matches what will be posted.
  const SHARE_CHECK={card:"Check the card before you post. It shows counts only.",
    video:"Check your video before you post. It ends on your card.",
    text:"Check your post before you send it. It has counts only."};
  // The one line under the share buttons says the whole job: paste once, then post.
  function showPasteLine(){
    const line=$("share-paste");
    if(postMode!=="card"){line.hidden=true;return;}
    line.hidden=false;
    if(phoneShare()){line.textContent="Opens your share menu with the card attached. Pick LinkedIn or X.";return;}
    const keys=element("kbd","",PASTE_KEYS);
    line.replaceChildren("Opens the post with your words. Press ",keys," there to add your card.");
  }
  [$("share-step-2").textContent,$("share-step-3").textContent]=SHARE_STEPS.card;
  for(const button of document.querySelectorAll("#post-with [data-post]"))button.onclick=()=>{
    postMode=button.dataset.post;showPasteLine();
    for(const b of document.querySelectorAll("#post-with [data-post]"))b.setAttribute("aria-checked",String(b===button));
    [$("share-step-2").textContent,$("share-step-3").textContent]=SHARE_STEPS[postMode];
    $("share-check").textContent=SHARE_CHECK[postMode];
  };
  // Offer "Video" only once a video was saved.
  document.addEventListener("rewind-video-saved",()=>{document.querySelector('#post-with [data-post="video"]').hidden=false;});
  /* Sharing the card is one paste. A link can fill in the post text but
     cannot attach a file, so Share On LinkedIn and Share On X put the card image on
     this computer's clipboard and open the post with the text in it; the person
     presses Command V (Ctrl V) and posts. On a phone the system share menu takes the
     card itself, so the LinkedIn or X app opens with it attached. Nothing leaves this
     computer until the person posts: the clipboard and the share menu are local, and
     the new tab gets only the counts-only post text it always got. */
  let cardBlob=null,cardBlobKey="";
  const blobOf=canvas=>new Promise(resolve=>canvas.toBlob(resolve,"image/png"));
  // The still card is drawn ahead, off screen, so a click can copy or share it at once.
  function prepareCardBlob(){
    const key=cardFormat;if(cardBlob&&cardBlobKey===key)return Promise.resolve(cardBlob);
    return Promise.all([fontsReady(),logoReady(),photoReady()]).then(()=>{
      const off=document.createElement("canvas");drawShareCard(off,cardFormat);
      return blobOf(off);}).then(b=>{if(cardFormat===key){cardBlob=b;cardBlobKey=key;}return b;});
  }
  $("open-share").addEventListener("click",()=>{prepareCardBlob();});
  for(const id of ["format-portrait","format-story"])$(id).addEventListener("click",()=>{cardBlob=null;prepareCardBlob();});
  // A phone (touch first) with a share menu that takes images uses it.
  const phoneShare=()=>matchMedia("(pointer: coarse)").matches&&!matchMedia("(hover: hover)").matches&&typeof navigator.share==="function";
  async function copyCard(){
    if(!navigator.clipboard?.write||typeof ClipboardItem!=="function")return false;
    try{
      // The image can be handed over as a promise, so the copy starts inside the click.
      await navigator.clipboard.write([new ClipboardItem({"image/png":cardBlob||prepareCardBlob()})]);
      return true;
    }catch{return false;}
  }
  async function shareCard(url,site){
    const text=url.includes("linkedin")?postText("card"):xText();
    if(phoneShare()){
      const blob=cardBlob||await prepareCardBlob();
      const file=new File([blob],cardFormat==="story"?"my-rewind-story.png":"my-rewind-card.png",{type:"image/png"});
      if(navigator.canShare?.({files:[file]})){
        try{await navigator.share({files:[file],text});say(`Pick ${site} to post your card.`);return;}
        catch(e){if(e?.name==="AbortError"){say("");return;}}
      }
    }
    const copying=copyCard();
    const tab=window.open(url,"_blank","noopener,noreferrer");
    if(await copying){
      say(`Your card is copied. In the ${site} tab, click in the post and press ${PASTE_KEYS}. Check it, then post.`);
      return;
    }
    // No image clipboard here (an older browser): save the card and copy the text, as before.
    const [done,ok]=await Promise.all([copyText(text),Promise.all([fontsReady(),logoReady(),photoReady()]).then(saveCard)]);
    const line=ok?`Your card is saved and your post is copied. In the ${site} tab, attach the card, then post.`
      :"The card could not be saved. We copied your post.";
    say(done?line:`${line} Copy did not work here. Your post: ${text}`);
    if(!tab)say("Your browser blocked the new tab. Allow pop-ups for this page, then try again.");
  }
  // Video and Text only: open the tab first, inside the click, then copy the post.
  function share(url,helper){
    window.open(url,"_blank","noopener,noreferrer");
    const text=url.includes("linkedin")?postText(postMode):xText();
    copyText(text).then(done=>say(done?helper:`${helper} Copy did not work here. Your post: ${text}`));
  }
  $("share-linkedin").onclick=()=>{
    const url=`https://www.linkedin.com/feed/?shareActive=true&text=${encodeURIComponent(postText(postMode))}`;
    if(postMode==="card")shareCard(url,"LinkedIn");
    else share(url,postMode==="video"?"We copied your post. If the post box is empty, paste it, then attach your video."
      :"We copied your post. If the post box is empty, paste it.");
  };
  showPasteLine();
  $("share-x").onclick=()=>{
    const url=`https://x.com/intent/tweet?text=${encodeURIComponent(xText())}`;
    if(postMode==="card")shareCard(url,"X");
    else share(url,postMode==="video"?"Attach your video to the post.":"Your post is ready in the new tab.");
  };

  /* Card reveal timing, in replay seconds after the recap starts. The page
     appears, then the persona tile of the share card flips over and its numbers
     count up. After that, the emblem loops and the corner dot ring steps around
     on the frame clock; reduced motion keeps the still face. The video
     goes from the pack straight to the finished card page under the share pop-up and
     has no end card. */
  const EXPORT=!!window.REWIND_EXPORT,tailLength=Math.max(0,total-pacing.recapAt);
  const endLength=3;
  const T={fade:[0,.6],flip:[.9,1.7],name:[1.8,2.2],tagline:[1.9,2.4],count:[1.7,3],end:Infinity};
  function openFinale(){
    if(!sessions.length&&!window.location.hash)return;
    playing=false;position=total;
    $("recap").scrollTop=0;updateUI();drawPresentation();renderShareCard();
    // Focus lands on the title inside the scroller, so arrow keys still scroll the page.
    requestAnimationFrame(()=>{if(!storyOpen)$("finale-title").focus({preventScroll:true});});
  }
  function setCardReveal(r){
    if(cardIntro!==null&&!EXPORT)r=Math.min(r,T.flip[0]+(performance.now()-cardIntro)/1000);
    const seg=([a,b])=>clamp((r-a)/(b-a),0,1);
    document.querySelector(".recap-content").style.opacity=reduced?1:smooth(seg(T.fade)).toFixed(3);
    let state=FACE;
    if(!reduced){
      // The emblem plays its frames at about three a second once the face is up; the
      // ring steps around on the frame clock (sampled 20 times a second).
      const since=r-T.flip[1];
      state={step:Math.floor(seg(T.flip)*8),name:smooth(seg(T.name)),tagline:smooth(seg(T.tagline)),
        count:smooth(seg(T.count)),
        frame:since>=0?(emblemStill+Math.floor(since/.32))%emblemLoop:emblemStill,ring:Math.floor(wallT*20)/20};
    }
    // Once the reveal is over on a stopped card page, the card is the one still face:
    // the same image the pop-up's flip lands on and Save My Card saves.
    if(!EXPORT&&!playing&&position>=total&&r>=T.count[1])state=FACE;
    // The video's card page and share pop-up show the finished face; in the pop-up the
    // emblem steps through its frames every 0.32 s on the video clock.
    if(EXPORT&&position>=total)state=videoPart?.kind==="share"&&!reduced?{...FACE,frame:(emblemStill+Math.floor(videoPart.t/.32))%emblemLoop}:FACE;
    const key=`${cardFormat}|${state.step}|${state.name.toFixed(2)}|${state.tagline.toFixed(2)}|${state.count.toFixed(3)}|${state.frame}`;  // the ring is no longer drawn, so it never forces a redraw
    const settled=reduced;
    if(key!==cardKey&&!(settled&&cardKey===`${cardFormat}|face`)){
      cardKey=key;drawShareCard($("share-card"),cardFormat,state);
    }
    drawEndCard((r-T.end)*3/endLength);
  }
  // The closing card (opacity and scale only). The video no longer shows it;
  // it stays hidden while T.end is Infinity.
  const endLogo=$("endcard-logo");
  {
    const source=document.querySelector(".brand svg");
    if(source){
      const copy=source.cloneNode(true);copy.removeAttribute("width");copy.removeAttribute("height");
      copy.querySelectorAll("[clip-path]").forEach(n=>n.removeAttribute("clip-path"));copy.querySelector("defs")?.remove();
      copy.setAttribute("aria-hidden","true");endLogo.append(copy);
    }
  }
  const endWord=[...endLogo.querySelectorAll("svg > path")],endSymbol=[...endLogo.querySelectorAll("svg g path")];
  for(const p of [...endWord,...endSymbol]){p.style.transformBox="fill-box";p.style.transformOrigin="center";}
  const endPrompt=REPO_PUBLIC?`Make yours: ask your coding agent to run ${REPO}`:"";
  function drawEndCard(t){
    const card=$("endcard");
    if(!(t>=0)){if(!card.classList.contains("hidden"))card.classList.add("hidden");return;}
    card.classList.remove("hidden");
    const seg=(a,b)=>clamp((t-a)/(b-a),0,1),show=(el,k,scale)=>{el.style.opacity=k.toFixed(3);if(scale)el.style.transform=`scale(${(scale+(1-scale)*k).toFixed(3)})`;};
    card.style.backgroundColor=`rgba(238,237,231,${smooth(seg(0,.5)).toFixed(3)})`;
    show($("endcard-photo"),smooth(seg(.1,.5)),.9);
    // The ring of the symbol, then its separate dot, then the wordmark letter by letter.
    endSymbol.forEach((p,i)=>show(p,smooth(seg(1+i*.3,1.4+i*.3)),.6));
    endWord.forEach((p,i)=>show(p,smooth(seg(1.5+i*.08,1.8+i*.08))));
    show($("endcard-label"),smooth(seg(1.8,2.1)));show($("endcard-name"),smooth(seg(1.8,2.2)),.9);
    $("endcard-prompt").textContent=endPrompt.slice(0,Math.round(seg(2.1,2.7)*endPrompt.length));
    show($("endcard-privacy"),smooth(seg(2.6,2.9)));
  }
  window.rewindEndCard=drawEndCard;

  /* ---------- The story: your agent pack ----------
     When the replay plays into its end, it stops at the start of the card page and
     your pack opens on top: a sealed pack for your year with up to two cards. One
     click (or Space) opens it and the cards flip by themselves, one after another.
     The personality is the persona card: a holo shine follows the pointer. Then See My
     Card plays the card page in; Escape or Skip goes straight there. In a video it opens
     by itself after the map, on the video clock (packVideoFrame), painted as its own layer. */
  const storyEl=$("story"),shellEl=document.querySelector(".shell"),stageEl=$("story-stage");
  // Three cards again: your crew (agents, sub-agents, AI tokens), the
  // persona as the persona card in the middle, then the systems your agents reached.
  const cardIds=["crew","persona",...(systemCount>0?["access"]:[])];
  const reasons=RewindProfile.reasons(data);
  let storyIndex=0,storyFrames=null,packTimers=[],packState="sealed";
  {
    const source=document.querySelector(".brand svg");
    if(source)for(const id of ["story-brand","pack-mark"]){const copy=source.cloneNode(true);copy.removeAttribute("id");$(id).append(copy);}
  }
  // "Your year in agents" over "Rewind Pack", always "year".
  $("pack-year").textContent=`Your ${span} in agents`;
  $("pack-count").textContent=`${plural(cardIds.length,"card","cards")} inside`;
  $("pack-heading").textContent=`Your ${span} in agents. Rewind Pack, ${plural(cardIds.length,"card","cards")} inside`;
  // One card: a patterned back with its name, and the face that flips into view.
  // Once the pack is open, a click turns a card over to its info side:
  // what the card counts, or why you are your hero. Plain lines from the export and profile.js.
  // The identities and systems backs list every one; the hero's
  // back says why, as tiles.
  // Each side of an open card says how to reach the other: a click, or a tap without a mouse.
  const turnVerb=matchMedia("(hover: hover)").matches?"Click":"Tap";
  function packInfo(title,body,kicker){
    const box=element("div","pcard-info");box.setAttribute("aria-hidden","true");
    if(kicker)box.append(element("span","pcard-info-kicker",kicker));
    box.append(element("strong","pcard-info-title",title),...body);
    box.append(element("span","pcard-info-back",`${turnVerb} to turn back`));
    return box;
  }
  // A list row on a card back: logo, name (and how it was reached), how many used it.
  function packListRow(icon,name,detail,count){
    const li=element("li","pcard-list-row"),disc=element("span","pcard-icon");disc.innerHTML=Logos.svg(icon,"access-logo");
    const words=element("span","pcard-list-name");words.append(element("span","",name));if(detail)words.append(element("small","",detail));
    li.append(disc,words,element("b","",exact(count)));
    li.setAttribute("aria-label",`${name}${detail?`, ${detail}`:""}, ${usedBy(count)}`);
    return li;
  }
  const packList=(head,rows)=>{
    const cap=element("p","pcard-list-head");cap.append(element("span","",head),element("span","","Agents and sub-agents"));
    const ul=element("ul","pcard-list");ul.append(...rows);scrollInCard(ul);return [cap,ul];
  };
  // The 3D flip stops the browser scrolling inside a card, so wheel and touch scroll the list by hand.
  function scrollInCard(ul){
    let startY=null,startTop=0,dragged=false;
    ul.addEventListener("wheel",e=>{
      if(ul.scrollHeight<=ul.clientHeight)return;
      e.preventDefault();ul.scrollTop+=e.deltaMode===1?e.deltaY*16:e.deltaY;
    },{passive:false});
    ul.addEventListener("touchstart",e=>{startY=e.touches[0].clientY;startTop=ul.scrollTop;dragged=false;},{passive:true});
    ul.addEventListener("touchmove",e=>{
      if(startY===null||ul.scrollHeight<=ul.clientHeight)return;
      const moved=startY-e.touches[0].clientY;
      if(Math.abs(moved)>6)dragged=true;
      if(dragged){e.preventDefault();ul.scrollTop=startTop+moved;}
    },{passive:false});
    ul.addEventListener("touchend",()=>{startY=null;});
    // A list with more below fades at the bottom, so it reads as scrollable.
    const fade=()=>ul.classList.toggle("fades",ul.scrollTop+ul.clientHeight<ul.scrollHeight-2);
    ul.addEventListener("scroll",fade,{passive:true});
    if(typeof ResizeObserver!=="undefined")new ResizeObserver(fade).observe(ul);
    // A drag to scroll should not also turn the card back.
    ul.addEventListener("click",e=>{if(dragged){dragged=false;e.stopPropagation();}},true);
  }
  function packCard(id,i,back,face,label,info){
    const li=element("li",`pcard pcard-${id}`);li.dataset.card=id;li.style.setProperty("--i",i);
    li.setAttribute("aria-hidden","true");li.dataset.label=label;
    const inner=element("div","pcard-in"),b=element("div","pcard-back"),f=element("div","pcard-face");
    b.append(element("span","pcard-back-word",back));if(info)b.append(info);f.append(...face);
    if(info){const hint=element("span","pcard-turn",`${turnVerb} to turn over`);hint.setAttribute("aria-hidden","true");f.append(hint);}
    inner.append(b,f);li.append(inner);return li;
  }
  const faceTop=(kicker,n,line)=>[element("span","pcard-kicker",kicker),element("strong","pcard-number",exact(n)),element("span","pcard-line",line)];
  const cards=[];
  {
    // Your crew: agents and sub-agents started and the AI tokens they used, from the
    // same totals as the replay's counters.
    const agentsN=agentPrefix.at(-1),subsN=helperPrefix.at(-1),models=rankedModels.length;
    const logos=element("ul","pcard-logos");
    for(const h of harnessOrder.slice(0,4)){
      const li=element("li","pcard-logo");li.innerHTML=Logos.svg(Logos.harnessIcon(h),"access-logo");
      li.title=harnessLabel(h);li.append(element("span","sr-only",harnessLabel(h)));logos.append(li);
    }
    // Three lines in the counters' own words, each with its number.
    const stats=element("ul","pcard-stats");
    // The narrowest phones show the short word; the card's label keeps the full sentence.
    for(const [k,short,v] of [[agentsN===1?"Agent started":"Agents started",agentsN===1?"Agent":"Agents",exact(agentsN)],
      [subsN===1?"Sub-agent started":"Sub-agents started",subsN===1?"Sub-agent":"Sub-agents",exact(subsN)],["AI tokens","AI tokens",finalTokens>0?compact(finalTokens):"Not recorded"]]){
      const li=element("li","pcard-stat"),label=element("span","pcard-stat-label");
      label.append(element("span","full",k),element("span","short",short));
      li.append(label,element("b","",v));stats.append(li);
    }
    const face=[element("span","pcard-kicker","Crew"),stats,logos];
    const fact=(k,v)=>{const li=element("li","pcard-list-row pcard-fact");li.append(element("span","pcard-list-name",k),element("b","",v));return li;};
    const facts=element("ul","pcard-list pcard-facts");
    facts.append(fact(agentsN===1?"Agent started":"Agents started",exact(agentsN)),fact(subsN===1?"Sub-agent started":"Sub-agents started",exact(subsN)),
      fact("AI tokens",finalTokens>0?exact(finalTokens):"Not recorded"));
    const body=[facts];
    if(rankedModels.length){
      const cap=element("p","pcard-list-head");cap.append(element("span","","By model"),element("span","","AI tokens"));
      const ul=element("ul","pcard-list");
      for(const [name,value] of rankedModels.slice(0,4)){
        const li=element("li","pcard-list-row"),disc=element("span","pcard-icon");disc.innerHTML=`<i class="token-dot" style="background:${tintOf(name)}"></i>`;
        li.append(disc,element("span","pcard-list-name",name),element("b","",compact(value)));
        li.setAttribute("aria-label",`${name}: ${plural(value,"AI token","AI tokens")}`);ul.append(li);
      }
      scrollInCard(ul);body.push(cap,ul);
    }
    cards.push(packCard("crew",cards.length,"Crew",face,
      `${plural(agentsN,"agent","agents")} started, ${plural(subsN,"sub-agent","sub-agents")} started`+
      (finalTokens>0?` and ${plural(finalTokens,"AI token","AI tokens")} across ${plural(models,"model","models")}.`:"."),
      packInfo("Your Crew",body)));
  }
  {
    // The photo on top, then a Black panel with the "Your card" pill,
    // the Lilac name, a dashed line, the tagline and the proof. No "Now showing" or genre.
    const photo=element("img","pcard-photo");photo.id="story-photo";showPhoto(photo);
    const name=element("span","persona-name",persona.name);name.id="story-persona-name";
    name.classList.toggle("long",persona.name.length>14);
    const panel=element("div","pcard-panel");
    panel.append(element("span","pcard-rare","Your card"),name,element("span","pcard-rule"),element("span","pcard-line",persona.tagline));
    if(persona.proof)panel.append(element("span","pcard-proof",persona.proof));
    const face=[photo,panel];
    cards.push(packCard("persona",cards.length,"You",face,
      `Your card. ${persona.name}. ${persona.tagline}${persona.proof?` ${persona.proof}.`:""}`,
      (()=>{
        const why=element("ul","pcard-why");
        for(const r of reasons.slice(0,2)){
          const li=element("li","pcard-why-item");li.append(element("span","pcard-why-fact",r.fact));
          if(r.rule)li.append(element("span","pcard-why-rule",r.rule));why.append(li);
        }
        const body=[element("p","pcard-info-lead",persona.tagline)];
        if(reasons.length)body.push(why);
        // Each reason carries its own threshold, so the full rule shows only when there are none.
        if(personaRule&&!reasons.length){const rule=element("p","pcard-info-rule");rule.append(element("span","","The rule"),personaRule);body.push(rule);}
        return packInfo(persona.name,body,"Why you are");
      })()));
    cards[cards.length-1].classList.add("holo");
  }
  if(cardIds.includes("access")){
    const logos=element("ul","pcard-logos");
    for(const s of namedSystems.slice(0,4)){
      const li=element("li","pcard-logo");li.innerHTML=Logos.svg(accessIcon(s.name),"access-logo");
      li.title=accessName(s.name);li.append(element("span","sr-only",accessName(s.name)));logos.append(li);
    }
    // The back lists every system with how agents got in, and how many acted as you.
    const asYou=asYouAt(Infinity),youLine=asYou?[element("p","pcard-you",asYouLine(asYou))]:[];
    cards.push(packCard("access",cards.length,"Access",[...faceTop(systemCount===1?"System":"Systems",systemCount,"What your agents reached outside this computer."),logos],
      `${plural(systemCount,"system","systems")} your agents reached outside this computer.`,
      packInfo(systemCount===1?"Your System":"Your Systems",[...youLine,...packList("Outside this computer",namedSystems.map(sys=>
        packListRow(accessIcon(sys.name),accessName(sys.name),channelText(sys.via),sys.count)))])));
  }
  $("pack-cards").replaceChildren(...cards);
  $("pack-cards").dataset.n=String(cards.length);
  fitOneLine($("story-persona-name"),$("story-persona-name").parentElement);
  // The sealed pack leans toward the pointer; once the
  // cards are up, each one tilts toward it and its shine follows. Transform only.
  const tiltOn=!reduced&&matchMedia("(hover: hover)").matches;
  const lean=(el,e,deg)=>{const r=el.getBoundingClientRect(),x=clamp((e.clientX-r.left)/r.width,0,1),y=clamp((e.clientY-r.top)/r.height,0,1);
    el.style.setProperty("--hx",`${(x*100).toFixed(1)}%`);el.style.setProperty("--hy",`${(y*100).toFixed(1)}%`);
    el.style.setProperty("--tilt-y",`${((x-.5)*deg).toFixed(2)}deg`);el.style.setProperty("--tilt-x",`${((.5-y)*deg*.75).toFixed(2)}deg`);};
  const unlean=el=>{el.style.removeProperty("--tilt-x");el.style.removeProperty("--tilt-y");
    el.style.removeProperty("--lean-x");el.style.removeProperty("--lean-y");el.classList.remove("leaning");};
  // An open card leans on its own wrapper, so the lean answers fast while the flip keeps its pace.
  const leanCard=(c,e,deg)=>{lean(c,e,deg);
    c.style.setProperty("--lean-x",c.style.getPropertyValue("--tilt-x"));c.style.setProperty("--lean-y",c.style.getPropertyValue("--tilt-y"));
    c.style.removeProperty("--tilt-x");c.style.removeProperty("--tilt-y");c.classList.add("leaning");};
  stageEl.addEventListener("pointermove",e=>{
    if(!tiltOn)return;
    if(packState==="sealed"){lean($("pack"),e,10);return;}
    for(const c of cards){if(!c.classList.contains("flipped"))continue;
      const r=c.getBoundingClientRect(),over=e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom;
      if(over)leanCard(c,e,20);else unlean(c);}
  });
  stageEl.addEventListener("pointerleave",()=>{unlean($("pack"));cards.forEach(unlean);});
  // Once the pack is open, a click on a card turns it over and back, like a real one.
  for(const c of cards)c.addEventListener("click",e=>{
    if(packState!=="open")return;
    e.stopPropagation();
    const info=c.querySelector(".pcard-info");
    if(!c.classList.contains("turned")){
      clearTimeout(c._infoTimer);c.classList.add("info","turned");
      info?.removeAttribute("aria-hidden");$("story-live").textContent=info?info.innerText.replace(/\s*Click to turn back$/,""):"";
    }else{
      c.classList.remove("turned");info?.setAttribute("aria-hidden","true");
      c._infoTimer=setTimeout(()=>{if(!c.classList.contains("turned"))c.classList.remove("info");},650);
    }
  });
  // A card's number counts up as it turns face up.
  let countFrames=[];
  function countIn(el){
    const n=Number(el.dataset.n);if(reduced||!(n>1)){el.textContent=exact(n);return;}
    const from=performance.now()+250,ms=800;
    const tick=now=>{const k=clamp((now-from)/ms,0,1),eased=1-Math.pow(1-k,3);
      el.textContent=exact(Math.round(n*eased));if(k<1)countFrames.push(requestAnimationFrame(tick));};
    el.textContent="0";countFrames.push(requestAnimationFrame(tick));
  }
  for(const el of $("pack-cards").querySelectorAll(".pcard-number"))el.dataset.n=String(Number(el.textContent.replace(/[^0-9]/g,""))||0);
  function stopStoryMotion(){
    packTimers.forEach(clearTimeout);packTimers=[];
    countFrames.forEach(cancelAnimationFrame);countFrames=[];
    if(storyFrames){clearInterval(storyFrames);storyFrames=null;}
  }
  function setPackState(state){
    packState=state;stageEl.dataset.state=state;storyEl.dataset.card=state;
    const next=$("story-next");
    // The last step is Share My Card; closing the pack opens it.
    next.firstChild.textContent=state==="sealed"?"Open My Pack":state==="opening"?"Show All Cards":"Share My Card";
    // The shine follows a mouse, so the hint only shows where there is one and motion is on.
    const shine=!reduced&&matchMedia("(hover: hover)").matches;
    $("story-hint").textContent=state==="sealed"?"Click anywhere or press Space to open."
      :state==="opening"?"Opening your pack.":shine?"Click a card to learn more. Move over it to see it shine.":"Tap a card to learn more.";
  }
  function flipCard(i){
    const card=cards[i];if(!card||card.classList.contains("flipped"))return;
    card.classList.add("flipped");card.removeAttribute("aria-hidden");
    const num=card.querySelector(".pcard-number");if(num)countIn(num);
    card.setAttribute("aria-label",card.dataset.label);
    storyIndex=i;
    $("story-live").textContent=`Card ${i+1} of ${cards.length}. ${card.dataset.label}`;
    if(i===cards.length-1)finishPack();
  }
  function finishPack(){
    packTimers.forEach(clearTimeout);packTimers=[];
    cards.forEach((c,i)=>{if(!c.classList.contains("flipped"))flipCard(i);});
    if(packState==="open")return;
    setPackState("open");
    // Open cards are buttons: Tab to one, Enter or Space turns it over.
    for(const c of cards){c.tabIndex=0;c.setAttribute("role","button");}
    requestAnimationFrame(()=>{if(storyOpen)$("story-next").focus({preventScroll:true});});
  }
  // Opening: the strip tears off, the pack drops away, the cards deal out face down,
  // then flip one after another. Reduced motion shows them all at once.
  function openPack(){
    if(packState!=="sealed")return;
    setPackState("opening");
    if(reduced){finishPack();return;}
    const at=(ms,fn)=>packTimers.push(setTimeout(fn,ms));
    at(700,()=>{stageEl.dataset.state="dealt";});
    cards.forEach((c,i)=>at(1500+i*900,()=>flipCard(i)));
  }
  function resetPack(){
    stopStoryMotion();storyIndex=0;
    cards.forEach(c=>{c.removeAttribute("tabindex");c.removeAttribute("role");c.classList.remove("flipped","turned","info");c.querySelector(".pcard-info")?.setAttribute("aria-hidden","true");c.setAttribute("aria-hidden","true");c.removeAttribute("aria-label");unlean(c);});
    for(const el of $("pack-cards").querySelectorAll(".pcard-number"))el.textContent=exact(Number(el.dataset.n));
    setPackState("sealed");
  }
  /* The pack in the video (export only). On screen the pack moves by CSS transitions and
     timers; the export stylesheet turns those off, so here every card's state, transform
     and number is set from the video clock (t, seconds since the pack appeared), with the
     same timings and curves as the stylesheet: sealed, the strip tears off and the pack
     shakes, the cards deal out, then flip one after another (pop, count-up, holo flash and
     sweep), then the emblem loops. backface-visibility does not survive the frame capture,
     so the hidden side of each card is set transparent. */
  const bezierEase=(x1,y1,x2,y2)=>{
    const f=(a,b,s)=>3*a*(1-s)*(1-s)*s+3*b*(1-s)*s*s+s*s*s;
    return x=>{x=clamp(x,0,1);let lo=0,hi=1,s=x;for(let i=0;i<32;i++){s=(lo+hi)/2;if(f(x1,x2,s)<x)lo=s;else hi=s;}return f(y1,y2,s);};
  };
  const EASE=bezierEase(.25,.1,.25,1),EASE_OUT=bezierEase(0,0,.58,1),EASE_IN_OUT=bezierEase(.42,0,.58,1);
  const STRIP_EASE=bezierEase(.3,0,.3,1),DROP_EASE=bezierEase(.5,0,.75,0),DEAL_EASE=bezierEase(.2,.9,.3,1.15),FLIP_EASE=bezierEase(.3,.7,.3,1);
  // A keyframe track: [[offset,value]...], the easing applied between keyframes as CSS does.
  const keyed=(p,keys,ease)=>{for(let i=1;i<keys.length;i++){const [a,va]=keys[i-1],[b,vb]=keys[i];
    if(p<=b)return va+(vb-va)*ease((p-a)/(b-a));}return keys.at(-1)[1];};
  // Seconds from the pack's first frame: sealed until open, the deal 0.7 s later, a card
  // flip every 0.9 s from 1.5 s after the open (openPack's timers), then a held still.
  const PACK_VIDEO={open:1,deal:.7,flip:1.5,gap:.9,hold:2};
  const packFlipAt=i=>PACK_VIDEO.open+PACK_VIDEO.flip+i*PACK_VIDEO.gap;
  const holoIndex=cards.findIndex(c=>c.classList.contains("holo"));
  // Every motion is over (pop .8 s, count-up .25 + .8 s, holo sweep .5 + 1.6 s), then the hold.
  const packVideoSeconds=()=>Math.max(packFlipAt(cards.length-1)+1.05,holoIndex<0?0:packFlipAt(holoIndex)+2.1)+PACK_VIDEO.hold;
  function packVideoFrame(t){
    const seg=(a,d)=>clamp((t-a)/d,0,1),tOpen=PACK_VIDEO.open,tDeal=tOpen+PACK_VIDEO.deal,tLast=packFlipAt(cards.length-1);
    storyEl.style.opacity=EASE(seg(0,.24)).toFixed(3);
    const state=t<tOpen?"sealed":t<tLast?"opening":"open";
    if(packState!==state)setPackState(state);
    stageEl.dataset.state=t<tOpen?"sealed":t<tDeal?"opening":t<tLast?"dealt":"open";
    const pack=$("pack"),strip=pack.querySelector(".pack-strip");
    // Sealed, the pack floats (3.2 s loop, 10 px); opening, it shakes for .4 s.
    const fl=(t%3.2)/3.2;
    pack.style.translate=t<tOpen?`0 ${(-10*keyed(fl,[[0,0],[.5,1],[1,0]],EASE_IN_OUT)).toFixed(2)}px`:"0 0";
    const sh=(t-tOpen)/.4;
    pack.style.rotate=sh>0&&sh<1?`${keyed(sh,[[0,0],[.25,-2],[.5,2],[.75,-1],[1,0]],EASE_IN_OUT).toFixed(3)}deg`:"0deg";
    const s=STRIP_EASE(seg(tOpen,.45));
    strip.style.transform=`translate(${(30*s).toFixed(2)}%,${(-160*s).toFixed(2)}%) rotate(${(-14*s).toFixed(2)}deg)`;
    strip.style.opacity=(1-EASE(seg(tOpen,.45))).toFixed(3);
    const drop=DROP_EASE(seg(tDeal+.25,.6));
    pack.style.transform=`translate(-50%,${(-50+90*drop).toFixed(2)}%) scale(${(1-.15*drop).toFixed(4)})`;
    pack.style.opacity=(1-EASE(seg(tDeal+.4,.45))).toFixed(3);
    cards.forEach((c,i)=>{
      const d=tDeal+i*.12,k=DEAL_EASE(seg(d,.6)),f=packFlipAt(i),turn=180*FLIP_EASE(seg(f,.6)),up=turn>=90;
      c.style.opacity=EASE(seg(d,.45)).toFixed(3);
      c.style.transform=`translateX(calc(var(--from-x,0px) * ${(1-k).toFixed(4)})) translateY(${(48*(1-k)).toFixed(2)}px) scale(${(.6+.4*k).toFixed(4)})`;
      const pop=(t-f)/.8;c.style.scale=pop>0&&pop<1?keyed(pop,[[0,1],[.4,1.06],[1,1]],FLIP_EASE).toFixed(4):"1";
      const flipped=t>=f;
      if(flipped!==c.classList.contains("flipped")){c.classList.toggle("flipped",flipped);c.toggleAttribute("aria-hidden",!flipped);}
      c.querySelector(".pcard-in").style.transform=`rotateY(${turn.toFixed(2)}deg)`;
      c.querySelector(".pcard-back").style.opacity=up?"0":"1";c.querySelector(".pcard-face").style.opacity=up?"1":"0";
      // Its number counts up from 0.25 s into the flip, over 0.8 s (countIn).
      const num=c.querySelector(".pcard-number");
      if(num){const n=Number(num.dataset.n),q=seg(f+.25,.8);num.textContent=exact(!flipped||!(n>1)?n:Math.round(n*(1-Math.pow(1-q,3))));}
      if(i===holoIndex){
        const fx=(t-f-.35)/.9;c.style.setProperty("--flash",fx>0&&fx<1?keyed(fx,[[0,0],[.3,1],[1,0]],EASE_OUT).toFixed(3):"0");
        const sw=(t-f-.5)/1.6;
        if(sw>0&&sw<1){const v=`${(100*EASE(sw)).toFixed(1)}%`;c.style.setProperty("--hx",v);c.style.setProperty("--hy",v);}
        else{c.style.removeProperty("--hx");c.style.removeProperty("--hy");}
      }
    });
  }
  function clearPackVideo(){
    for(const el of [storyEl,$("pack"),$("pack").querySelector(".pack-strip"),...cards,...cards.flatMap(c=>[...c.querySelectorAll(".pcard-in,.pcard-back,.pcard-face")])])
      for(const p of ["opacity","transform","translate","rotate","scale","--flash","--hx","--hy"])el.style.removeProperty(p);
  }
  let storyOpener=null;  // where focus goes back to when the story closes on the card page
  function openStory(fromVideo=false){
    // In a video the pack opens only after the map, as the film's third part.
    if(EXPORT&&!fromVideo)return;
    if(hold.active)closeMilestone();
    const from=document.activeElement;
    storyOpener=from&&from!==document.body&&!storyEl.contains(from)?from:null;
    storyOpen=true;
    storyEl.hidden=false;shellEl.inert=true;document.body.classList.add("story-open");
    resetPack();
    $("story-live").textContent=$("pack-heading").textContent;
    requestAnimationFrame(()=>{if(storyOpen)$("pack-heading").focus({preventScroll:true});});
  }
  // toShare: the pack's own final button, Share My Card. It always opens the share pop-up,
  // also from #story or #map. Escape and Skip from a hash just close it.
  function closeStory(toShare=false){
    if(!storyOpen)return;
    stopStoryMotion();if(EXPORT)clearPackVideo();
    storyOpen=false;storyEl.hidden=true;shellEl.inert=false;document.body.classList.remove("story-open");
    // From the replay, the card page now plays in; from #story it is already there.
    const back=!storyResume&&storyOpener&&storyOpener.isConnected?storyOpener:$("finale-title");
    storyOpener=null;
    // A played run goes straight to Share My Card, over the card page
    // already in its finished state (no reveal behind it). Once per play; never from a
    // hash (#recap, #story, #map) and never in a video.
    if(storyResume){
      storyResume=false;playing=false;position=total;updateUI();drawPresentation();
      if(!EXPORT&&!shareDialog.open&&!$("open-share").hidden){$("open-share").click();return;}
    }else if(toShare&&!EXPORT&&!shareDialog.open&&!$("open-share").hidden){$("open-share").click();return;}
    requestAnimationFrame(()=>back.focus({preventScroll:true}));
  }
  const storyNext=()=>{if(packState==="sealed")openPack();else if(packState==="opening")finishPack();else closeStory(true);};
  $("story-next").onclick=e=>{e.stopPropagation();storyNext();};
  $("story-skip").onclick=e=>{e.stopPropagation();closeStory();};
  // Click or tap anywhere opens the pack; once open, only See My Card moves on, so a
  // click on the persona card never skips past it.
  storyEl.addEventListener("click",e=>{
    if(e.target.closest("button,a,summary,input"))return;
    if(packState!=="open")storyNext();
  });
  document.addEventListener("keydown",e=>{
    if(!storyOpen||$("about").open||$("assets").open)return;
    const control=["BUTTON","A","SUMMARY","INPUT"].includes(document.activeElement?.tagName);
    const card=document.activeElement?.closest?.(".pcard");
    if(card&&packState==="open"&&(e.key==="Enter"||e.code==="Space")){e.preventDefault();card.click();return;}
    if(e.key==="Escape"){e.preventDefault();closeStory();}
    else if(e.key==="ArrowRight"||(e.code==="Space"&&!control)){e.preventDefault();storyNext();}
  });
  /* ---------- The access map ----------
     After the replay and before the pack: a short stem from You to one split point,
     then one line per system your agents reached outside this computer. The lines
     funnel out together and fall down the calendar with a Whisper head; at each
     system's first reach its line hooks out to the system's node. On each side the
     earliest line sits outermost, so no line crosses another. Nodes are the replay's
     own access nodes (Black disc, Lilac ring, logo, count under it) with a ring-label
     pill; the ground is the replay's star dust and stepping dot rings, with dust
     slowly raining. Places on this computer and the public web never count, so they
     are not on the map. Up to 12 systems (8 on phones), the rest as one "+N more"
     node. Each node opens a card next to it: how agents reached it, how many, first
     and last reach, the days it was reached, and its three busiest agents. Reduced
     motion shows the finished map and still dust. In a video it grows after the replay
     on the video clock, painted as its own layer, and holds finished for 1.5 s.
     Every number comes from the export: agents per system from its system summary,
     ways and times from the events. */
  const mapEl=$("map"),mapCanvas=$("map-canvas"),mapG=mapCanvas.getContext("2d");
  const MAP_CHANNELS=["connector","cli","local","web"];
  const MAP_TRUNKS={connector:"Connector",cli:"Command line",local:"This computer",web:"Web"};
  const MAP_INTRO=.8,MAP_OUTRO=1.2,MAP_LIGHT=.35,MAP_GROW=.45;
  const summaryRow=new Map(systems.map(r=>[r.name,r]));
  const agentLabel=s=>cleanName(s.label)?s.label:`${harnessLabel(s.harness)} ${isSub(s)?"sub-agent":"agent"}`;
  const dayText=t=>date(t,{month:"short",day:"numeric",year:"numeric"});
  const dayStart=t=>t-((t%86400)+86400)%86400;
  // "Connector and command line": the ways, most agents first.
  const wayText=via=>{
    const names=MAP_CHANNELS.filter(c=>(via[c]||0)>0).sort((a,b)=>(via[b]||0)-(via[a]||0)||MAP_CHANNELS.indexOf(a)-MAP_CHANNELS.indexOf(b))
      .map((c,i)=>i?MAP_TRUNKS[c].toLowerCase():MAP_TRUNKS[c]);
    return names.length<2?names.join(""):`${names.slice(0,-1).join(", ")} and ${names.at(-1)}`;
  };
  // One entry per counted system: first and last reach, the days it was reached (UTC,
  // like every date here), reaches per agent and the agents behind each way.
  const mapPlaces=(()=>{
    const by=new Map();
    for(const e of allEvents)for(const name of e.access||[]){
      if(!countedSystem(name))continue;
      let x=by.get(name);
      const ch=MAP_TRUNKS[e.via?.[name]]?e.via[name]:null;
      if(!x){x={name,firstAt:e.at,lastAt:e.at,days:new Set(),reach:new Map(),ways:new Map()};by.set(name,x);}
      x.lastAt=e.at;x.days.add(dayStart(e.at));  // allEvents is in time order
      x.reach.set(e.sid,(x.reach.get(e.sid)||0)+1);
      if(ch){if(!x.ways.has(ch))x.ways.set(ch,new Set());x.ways.get(ch).add(e.sid);}
    }
    // A system the export counts that no event names still shows, without dates.
    for(const r of systems)if(r.counted&&!by.has(r.name))by.set(r.name,{name:r.name,firstAt:null,lastAt:null,days:new Set(),reach:new Map(),ways:new Map()});
    return [...by.values()].map(x=>{
      const row=summaryRow.get(x.name);
      const agents=row?row.count:x.reach.size;
      const via=row&&Object.values(row.via||{}).some(v=>v>0)?row.via:Object.fromEntries([...x.ways].map(([c,set])=>[c,set.size]));
      const busiest=[...x.reach].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).slice(0,3)
        .map(([sid])=>byId.get(sid)).filter(Boolean);
      return {...x,agents,via,busiest,dayList:[...x.days].sort((a,b)=>a-b)};
    // The most used first, by the count on each node, then days reached, then name.
    }).filter(x=>x.agents>0).sort((a,b)=>b.agents-a.agents||b.dayList.length-a.dayList.length||a.name.localeCompare(b.name));
  })();
  // The calendar runs from the first midnight (or the 1st of the month) to the end.
  const mapMonthly=spanDays>45;
  const mapT0=(()=>{const d=new Date(data.start*1000);d.setUTCHours(0,0,0,0);if(mapMonthly)d.setUTCDate(1);return d.getTime()/1000;})();
  const mapT1=Math.max(data.end,mapT0+1);
  const mapFrac=t=>t===null?1:clamp((t-mapT0)/(mapT1-mapT0),0,1);
  let mapL=null,mapT=0,mapWall=0,mapFrom="replay",mapDone=false,mapSel=null,mapLit=null,mapOpener=null;
  const mapMode=()=>innerHeight<=500&&innerWidth>innerHeight?"short":innerWidth<=720?"phone":"desktop";
  const MAP_SIZES={desktop:{chandelier:true,r:22,youR:24,youGap:8,youLabel:20,youFont:16,stem:20,wLo:1.75,wHi:6,name:17,sub:15,edge:48,cap:12,minCol:92,maxCol:200,ringR:11,card:320},
    phone:{chandelier:false,r:15,hookR:12,youR:18,youGap:6,youLabel:18,youFont:14,stem:12,fan:28,drop:24,rowHalf:22,pitchMin:50,pitchMax:64,bias:.4,inner:3,laneGap:7,minBundle:10,
      wLo:1.25,wHi:4,name:14,sub:12,labelGap:8,edge:16,cap:8,ringR:8,card:0,run:12},
    // Short landscape: a compact Chandelier with phone sizes, a shallow arc
    // and more slots, so a 844 x 390 screen shows the whole map, not one system and "+8".
    short:{chandelier:true,r:13,youR:14,youGap:4,youLabel:14,youFont:13,stem:8,wLo:1.25,wHi:4,name:13,sub:12,edge:16,cap:12,
      minCol:72,maxCol:160,ringR:8,card:300,drop0:44,dropMin:30,depthK:.45,depthMin:.06,sideRoom:96}};
  function fitText(g,text,max){
    if(g.measureText(text).width<=max)return text;
    let t=text;while(t.length>1&&g.measureText(t+"…").width>max)t=t.slice(0,-1);
    return t.trimEnd()+"…";
  }
  // A map name wraps to at most two lines and is never cut. A name that needs
  // three lines at the slot width is split into two balanced lines instead; only a line far
  // wider than its slot (1.6 x) is still shortened, so it can never run over a neighbour.
  function twoLines(g,text,max){
    let lines=wrap(g,text,max);
    if(lines.length>2){
      const words=String(text).split(/\s+/);let best=null;
      for(let i=1;i<words.length;i++){const l=[words.slice(0,i).join(" "),words.slice(i).join(" ")],w=Math.max(...l.map(x=>g.measureText(x).width));
        if(!best||w<best.w)best={l,w};}
      lines=best.l;
    }
    return lines.map(l=>fitText(g,l,max*1.6));
  }
  function bezier(a,b,c,d,k){const m=1-k;return m*m*m*a+3*m*m*k*b+3*m*k*k*c+k*k*k*d;}
  // The sizes for a mode; big desktop screens scale up a little (up to 1.2 x at 1728 x 1080).
  function mapSizes(mode,W,H){
    const k=mode==="desktop"?clamp(Math.min(W/1440,H/900),1,1.2):1,B=MAP_SIZES[mode];
    return {k,P:k===1?B:{...B,r:B.r*k,youR:B.youR*k,name:Math.round(B.name*k),sub:Math.round(B.sub*k),wHi:B.wHi*k,maxCol:B.maxCol*k,spanCap:1240*k}};
  }
  // Chandelier slots: even spacing across min(W - 192, 1240), never narrower than P.minCol.
  const chandelierSpan=(W,P)=>Math.min(W-(P.sideRoom||192),P.spanCap||1240);
  function chandelierSlots(count,W,P){
    const spanMax=chandelierSpan(W,P);
    let slots=Math.min(count,P.cap);
    while(slots>2&&spanMax/(slots-1)<P.minCol)slots--;
    if(count>slots&&count-slots+1<2)slots--;
    return slots;
  }
  // Growth: every line reaches its node in rank order, one beat per pair (Chandelier) or
  // per rank (one column). The map is whole MAP_LIGHT + .8 s after the last line lands.
  function mapRevealAt(rank,n,chandelier){
    const beat=chandelier?clamp(6/(Math.ceil(n/2)+1),.6,1):clamp(6/Math.max(1,n),.6,1);
    return MAP_INTRO+((chandelier?Math.ceil(rank/2):rank)+1)*beat;
  }
  const mapGrowthEnd=(n,chandelier)=>Math.max(MAP_INTRO,...Array.from({length:n},(_,rank)=>mapRevealAt(rank,n,chandelier)))+MAP_LIGHT+.8;
  const meets=(a,b,pad=0)=>a.x<b.x+b.w+pad&&b.x<a.x+a.w+pad&&a.y<b.y+b.h+pad&&b.y<a.y+a.h+pad;
  const union=(...bs)=>{const x=Math.min(...bs.map(b=>b.x)),y=Math.min(...bs.map(b=>b.y));
    return {x,y,w:Math.max(...bs.map(b=>b.x+b.w))-x,h:Math.max(...bs.map(b=>b.y+b.h))-y};};
  function layoutMap(){
    if(!mapOpen)return;
    const W=innerWidth,H=innerHeight,dpr=pixelRatio(),mode=mapMode(),g=mapG;
    // Big screens scale the map up a little (up to 1.2 x at 1728 x 1080 and above).
    const {k,P}=mapSizes(mode,W,H);
    mapCanvas.width=Math.round(W*dpr);mapCanvas.height=Math.round(H*dpr);
    const top=mapEl.querySelector(".map-top").getBoundingClientRect(),nav=mapEl.querySelector(".map-nav").getBoundingClientRect();
    const pad=mode==="desktop"?24:12,fieldTop=top.bottom+pad,fieldBot=nav.top-pad,fieldH=fieldBot-fieldTop;
    const youBlock=2*P.youR+P.youGap+P.youLabel;
    const named=mapPlaces;
    // The most used system first; ties by days reached, then name (mapPlaces order).
    const build=slots=>{
      const shownN=named.length<=slots?named.length:Math.max(0,slots-1);
      const placed=named.slice(0,shownN),hidden=named.slice(shownN);
      const max=Math.max(1,...placed.map(p=>p.agents));
      const tOf=c=>max<=1?1:Math.sqrt(Math.max(0,c-1)/(max-1));
      const items=placed.map((p,i)=>({key:p.name,kind:"system",place:p,rank:i,c:p.agents,t:tOf(p.agents)}));
      if(hidden.length)items.push({key:"+",kind:"more",hidden,rank:shownN,c:0,t:0});
      for(const it of items){
        it.w=it.kind==="more"?1:P.wLo+(P.wHi-P.wLo)*it.t;it.alpha=it.kind==="more"?.5:.55+.45*it.t;
        it.full=it.kind==="more"?`+${exact(hidden.length)} more`:accessName(it.place.name);
        it.num=it.kind==="more"?"":exact(it.c);
        // The number counts agents and sub-agents. "agents & sub-agents"
        // does not fit a slot at 1280 with a full map, so the label says "used it" and the
        // hint names the unit.
        it.rest=it.kind==="more"?"systems":" used it";
      }
      return {items,shownN,hidden};
    };
    let items,shownN,hidden,L;
    const you={x:W/2,y:0,r:P.youR,beside:false};
    g.font=canvasFont(P.youFont,600);const youW=g.measureText("You").width;
    if(P.chandelier){
      /* The "Chandelier" layout: nodes hang on an arc under You. Rank 1 sits in
         the middle and lowest; the next ones alternate right and left, rising toward the
         edges. Even spacing across min(W - 192, 1240); a name wraps to two lines inside
         its own slot, so labels never meet. */
      const spanMax=chandelierSpan(W,P);
      ({items,shownN,hidden}=build(chandelierSlots(named.length,W,P)));
      // Few systems get wider slots, so three still fill the stage.
      const n=items.length,maxCol=n<=5?Math.max(P.maxCol,300):P.maxCol,colW=n>1?clamp(spanMax/(n-1),P.minCol,maxCol):maxCol,span=colW*(n-1),cx=W/2;
      // Slots outward from the middle: 0 the middle (left of centre for an even count),
      // then right, left, right...
      const order=[];
      if(n%2){const c=(n-1)/2;order.push(c);for(let k=1;order.length<n;k++){order.push(c+k);if(order.length<n)order.push(c-k);}}
      else{const l=n/2-1,r=n/2;order.push(l,r);for(let k=1;order.length<n;k++){order.push(r+k);if(order.length<n)order.push(l-k);}}
      items.forEach((it,i)=>{it.slot=order[i];});
      const mid=(n-1)/2;
      // Labels: up to two lines at slot width - 16, then the count line.
      const nameSize=colW<112?Math.min(16,P.name):P.name,labMax=Math.max(60,colW-16);
      for(const it of items){
        g.font=canvasFont(nameSize,500);
        it.lines=twoLines(g,it.full,labMax);
        it.nameW=Math.ceil(Math.max(...it.lines.map(l=>g.measureText(l).width)));
        g.font=canvasFont(P.sub,600);it.numW=it.num?g.measureText(it.num).width:0;
        g.font=canvasFont(P.sub,400);it.restW=g.measureText(it.rest).width;
        it.lw=Math.max(it.nameW,Math.ceil(it.numW+it.restW));it.nameSize=nameSize;
      }
      const labelH=Math.max(...items.map(it=>it.lines.length))*(nameSize+4)+P.sub+12;
      // The arc: deep in the middle, edges well below the split; the whole composition
      // centred in the field with a 0.42 optical lift.
      // The arc is shallower with fewer systems: .22 of the field up to 4, .30 for 5 or 6, .38 above.
      let depth=n>2?(n<=4?.22:n<=6?.30:.38)*fieldH*(P.depthK||1):0,drop=P.drop0||188;
      const need=()=>youBlock+P.stem+drop+depth+P.r+10+labelH;
      if(need()>fieldH)drop=Math.max(P.dropMin||110,drop-(need()-fieldH));
      if(need()>fieldH)depth=Math.max((P.depthMin??.2)*fieldH,depth-(need()-fieldH));
      const Hc=need(),ctop=fieldTop+Math.max(0,(fieldH-Hc)*.42);
      you.x=cx;you.y=ctop+P.youR;
      const stemTop=you.y+P.youR+P.youGap+P.youLabel+2,splitY=ctop+youBlock+P.stem,shallow=splitY+drop;
      for(const it of items){
        const u=n>1?(it.slot-mid)/Math.max(.5,mid):0;
        it.x=cx-span/2+it.slot*colW;it.y=shallow+depth*(1-u*u);it.side=it.x<cx-1?-1:it.x>cx+1?1:0;
        const r=P.r;it.box={x:it.x-r,y:it.y-r,w:2*r,h:2*r};
        it.labelBox={x:it.x-it.lw/2,y:it.y+r+8,w:it.lw,h:it.lines.length*(nameSize+4)+P.sub+8};
        const hb=union(it.box,it.labelBox);it.hitBox={x:hb.x-4,y:hb.y-4,w:hb.w+8,h:hb.h+8};
        // One cubic from the split to the node's top: it leaves almost straight down and
        // arrives straight down, with no kink.
        const k=it.y-r-splitY,pts=[];
        // 80 samples, so even a shallow drop (short landscape) ends on a vertical segment.
        for(let q=0;q<=80;q++){const s=q/80;pts.push({x:bezier(cx,cx,it.x,it.x,s),y:bezier(splitY,splitY+k*.45,it.y-r-k*.55,it.y-r,s)});}
        it.pts=pts;
      }
      // A name cut to fit its slot may widen when it then stays clear of every
      // neighbour's node and label (they hang at different heights on the arc).
      for(const it of items){
        g.font=canvasFont(nameSize,500);
        if(it.lines.join(" ")===it.full&&it.lines.length===1)continue;
        const wide=Math.min(Math.round(colW*1.8)-16,220);
        const lines=twoLines(g,it.full,wide);
        const nameW=Math.ceil(Math.max(...lines.map(l=>g.measureText(l).width))),lw=Math.max(nameW,Math.ceil(it.numW+it.restW));
        const box={x:it.x-lw/2,y:it.y+P.r+8,w:lw,h:lines.length*(nameSize+4)+P.sub+8};
        const clear=items.every(o=>o===it||(!meets(box,o.labelBox,6)&&!meets(box,o.box,6)));
        const better=lines.join(" ").length>it.lines.join(" ").length||lines.length<it.lines.length;
        if(clear&&better){it.lines=lines;it.nameW=nameW;it.lw=lw;it.labelBox=box;const hb=union(it.box,box);it.hitBox={x:hb.x-4,y:hb.y-4,w:hb.w+8,h:hb.h+8};}
      }
      L={layout:"chandelier",cx,colW,span,stemTop,splitY,shallow,depth,drop};
    }else{
      /* Phones and short landscape: SPEC-A's one column. Ranks top-down, all on the
         right; the top line runs outermost, then hooks out to its node. */
      let stem=P.stem,drop=P.drop;
      const geom=n=>{const head=youBlock+stem+P.fan+drop,tail=P.rowHalf;
        const pitch=n>1?clamp((fieldH-head-tail)/(n-1),P.pitchMin,P.pitchMax):0;return {head,tail,pitch,Hc:head+(n-1)*pitch+tail};};
      let slots=Math.min(named.length,P.cap),G=geom(slots);
      if(G.Hc>fieldH){stem=Math.min(stem,8);drop=P.hookR+8;G=geom(slots);}
      if(G.Hc>fieldH){slots=Math.max(1,Math.min(slots,Math.floor((fieldH-G.head-G.tail)/P.pitchMin)+1));G=geom(slots);}
      if(named.length>slots&&named.length-slots+1<2)slots=Math.max(1,slots-1);
      ({items,shownN,hidden}=build(slots));G=geom(items.length);
      const n=items.length,ctop=fieldTop+Math.max(0,(fieldH-G.Hc)*P.bias),cx=P.edge+P.youR+8;
      you.x=cx;you.y=ctop+P.youR;
      const stemTop=you.y+P.youR+P.youGap+P.youLabel+2,splitY=ctop+youBlock+stem;
      const gap=Math.max(P.laneGap,P.wHi+4),inner=P.wHi/2+P.inner,g2=n>1?Math.max(gap,(P.minBundle-inner)/(n-1)):0;
      items.forEach((it,k)=>{it.off=n===1?Math.max(inner,P.minBundle*.6):inner+g2*(n-1-k);});
      const maxOff=Math.max(0,...items.map(it=>it.off)),colOff=maxOff+P.hookR+P.run+P.r;
      for(const it of items){
        const r=P.r;it.slot=it.rank;it.side=1;it.y=splitY+P.fan+drop+it.rank*G.pitch;it.x=cx+colOff;it.box={x:it.x-r,y:it.y-r,w:2*r,h:2*r};
        const tx=it.x+r+P.labelGap,room=W-P.edge-tx;
        g.font=canvasFont(P.name,500);it.lines=[fitText(g,it.full,room)];it.nameW=Math.ceil(g.measureText(it.lines[0]).width);
        g.font=canvasFont(P.sub,600);it.numW=it.num?g.measureText(it.num).width:0;g.font=canvasFont(P.sub,400);it.restW=g.measureText(it.rest).width;
        it.lw=Math.max(it.nameW,Math.ceil(it.numW+it.restW));it.nameSize=P.name;it.tx=tx;
        it.labelBox={x:tx,y:it.y-2-P.name*.8,w:it.lw,h:P.name*.8+P.sub+8};
        const hb=union(it.box,it.labelBox);it.hitBox={x:hb.x-4,y:hb.y-4,w:hb.w+8,h:hb.h+8};
        const lx=cx+it.off,pts=[];
        for(let q=0;q<=16;q++){const s=q/16;pts.push({x:bezier(cx,cx,lx,lx,s),y:bezier(splitY,splitY+.55*P.fan,splitY+.45*P.fan,splitY+P.fan,s)});}
        pts.push({x:lx,y:it.y-P.hookR});
        const c0={x:lx+P.hookR,y:it.y-P.hookR};
        for(let q=1;q<=10;q++){const a=Math.PI+(Math.PI/2-Math.PI)*q/10;pts.push({x:c0.x+Math.cos(a)*P.hookR,y:c0.y+Math.sin(a)*P.hookR});}
        pts.push({x:it.x-r,y:it.y});it.pts=pts;it.lane=lx;
      }
      L={layout:"column",cx,stemTop,splitY,pitch:G.pitch};
    }
    you.box={x:you.x-Math.max(P.youR,youW/2),y:you.y-P.youR,w:2*Math.max(P.youR,youW/2),h:youBlock};
    for(const it of items){let len=0;it.lens=[0];for(let k=1;k<it.pts.length;k++){len+=Math.hypot(it.pts[k].x-it.pts[k-1].x,it.pts[k].y-it.pts[k-1].y);it.lens.push(len);}it.len=len;}
    // Growth: You fades in (0 to 0.4 s), the stem draws (0.1 to 0.8 s), then every line
    // grows at its own steady speed and reaches its node in rank order, one beat per
    // pair: rank 1 first, then outward. Nothing stops on the way.
    for(const it of items){it.revealAt=mapRevealAt(it.rank,items.length,P.chandelier);it.lightAt=it.revealAt;}
    const travel=Math.max(MAP_INTRO,...items.map(it=>it.revealAt));
    // The ground: the replay's star dust, quiet pixel rain, its stepping dot rings in free space.
    const comp=union(you.box,...items.map(it=>it.hitBox),...items.map(it=>({x:Math.min(...it.pts.map(p=>p.x)),y:L.stemTop,w:Math.max(...it.pts.map(p=>p.x))-Math.min(...it.pts.map(p=>p.x)),h:1})));
    const rnd=random(hash(`map-rain:${Math.round(W)}x${Math.round(H)}`)),rain=[];
    for(let i=0;i*56<W;i++){
      const on=rnd()<.42,x=Math.round(i*56+28+(rnd()-.5)*56*.6),len=3+Math.floor(rnd()*4),phase=rnd()*H,speed=14+rnd()*16,a=.07+rnd()*.07;
      if(on&&GROUND_DOTS)rain.push({x,len,phase,speed,a});
    }
    const avoid=items.map(it=>({x:it.hitBox.x-8,y:it.hitBox.y-8,w:it.hitBox.w+16,h:it.hitBox.h+16}));
    // Dot rings stay well away from nodes (80 px), or they read as loading spinners.
    const blocks=[{x:comp.x-24,y:comp.y-24,w:comp.w+48,h:comp.h+48},{x:0,y:0,w:W,h:top.bottom+8},{x:0,y:nav.top-8,w:W,h:H},
      ...items.map(it=>({x:it.hitBox.x-80,y:it.hitBox.y-80,w:it.hitBox.w+160,h:it.hitBox.h+160}))];
    const R=P.ringR,ringBox=p=>({x:p.x-R*1.8,y:p.y-R*1.8,w:R*3.6,h:R*3.6}),ringsAt=[];
    for(let i=0;i<(GROUND_DOTS?3:0);i++){
      let best=null;
      for(let y=top.bottom+R*2+8;y<nav.top-R*2-8;y+=12)for(let x=R*2+8;x<W-R*2-8;x+=12){
        const p={x,y},b=ringBox(p);
        if(blocks.some(k=>meets(b,k,8)))continue;
        const d=Math.min(...ringsAt.map(q=>Math.hypot(q.x-x,q.y-y)),9999);
        if(!best||d>best.d)best={...p,d};
      }
      if(!best)break;
      ringsAt.push({x:best.x,y:best.y,R,color:i%2?HAZE:LILAC,alpha:.42,turn:-Math.PI/2+rnd()*Math.PI*2,offset:i*RING_CYCLE/3});
      blocks.push(ringBox(best));
    }
    const prnd=random(hash("map-pulse"));
    for(const it of items){it.period=7-4*it.t;it.phase=prnd()*it.period;}
    mapL={W,H,dpr,mode,P,scale:k,...L,you,fieldTop,fieldBot,stations:items,lines:items,rain,avoid,rings:ringsAt,cap:P.cap,shown:shownN,hidden:hidden.length,
      travel,end:travel+MAP_LIGHT+.8,fall:travel-MAP_INTRO};
    syncMapHits(true);
    if(mapSel){placeMapCard();syncMapCardFade();}
  }
  const mapEnd=()=>mapL?mapL.end:MAP_INTRO+MAP_OUTRO;
  function stroke(g,pts){if(pts.length<2)return;g.beginPath();g.moveTo(pts[0].x,pts[0].y);for(const p of pts.slice(1))g.lineTo(p.x,p.y);g.stroke();}
  const easeOut=q=>1-Math.pow(1-clamp(q,0,1),3);
  // How much of the stem and of each line is drawn: steady, never stopping on the way.
  const stemShare=T=>reduced?1:clamp((T-.1)/(MAP_INTRO-.1),0,1);
  const lineShare=(it,T)=>reduced?1:clamp((T-MAP_INTRO)/Math.max(1e-6,it.revealAt-MAP_INTRO),0,1);
  // A stretch of a line by length.
  function stretch(it,a,b){
    const pts=it.pts,out=[];
    for(let i=1;i<pts.length;i++){
      const l0=it.lens[i-1],l1=it.lens[i];if(l1<a)continue;if(l0>b)break;
      const at=l=>{const q=(l-l0)/Math.max(1e-9,l1-l0);return {x:pts[i-1].x+(pts[i].x-pts[i-1].x)*q,y:pts[i-1].y+(pts[i].y-pts[i-1].y)*q};};
      if(!out.length)out.push(at(Math.max(a,l0)));
      out.push(at(Math.min(b,l1)));
    }
    return out;
  }
  const stationOn=st=>reduced||mapT>=st.lightAt;
  function litSet(){return mapLit?new Set(mapPlaces.filter(p=>p.reach.has(mapLit)).map(p=>p.name)):null;}
  let mapHover=null,mapFocus=null,mapPulses=0,mapDoneWall=0,mapCardSpots=null;
  // Map type and line: names Regular, numbers Regular, every line 1 px Clay.
  const MAP_LINE=1,MAP_NAME_W=400,MAP_NUM_W=400;
  // Branch lines use a mid grey that is not a brand hex; Stone at 63% on Natural
  // renders it (164,163,157). The Lilac segments that travel along them are 3 px with round caps.
  const MAP_LINE_ALPHA=.63,MAP_PULSE=3;
  function drawMap(){
    const L=mapL;if(!L)return;
    const g=mapG,P=L.P,T=reduced?L.end:mapT,w=reduced?0:mapWall;
    g.setTransform(L.dpr,0,0,L.dpr,0,0);
    // A clear canvas over the map's Natural grid ground (the CSS background).
    g.clearRect(0,0,L.W,L.H);
    // The replay's star dust and its twinkle.
    const field=dustField();
    for(const d of field.still){g.globalAlpha=d.alpha;g.fillStyle=d.color;g.beginPath();g.arc(d.x,d.y,d.r,0,Math.PI*2);g.fill();}
    for(const d of field.twinkle){const k=.5+.5*Math.sin(w*d.speed+d.phase);g.globalAlpha=d.alpha*(.35+.9*k);g.fillStyle=d.color;g.beginPath();g.arc(d.x,d.y,d.r*(.85+.3*k),0,Math.PI*2);g.fill();}
    // Quiet pixel rain: 2 x 2 px bits, pixel-snapped, never inside a label.
    for(const d of L.rain){
      const span=L.H+d.len*8+20,head=((d.phase+w*d.speed)%span)-d.len*8;
      for(let j=0;j<d.len;j++){
        const y=Math.round(head-j*8);if(y<-4||y>L.H+4)continue;
        if(L.avoid.some(b=>d.x>=b.x&&d.x<=b.x+b.w&&y>=b.y&&y<=b.y+b.h))continue;
        g.globalAlpha=j===0?Math.min(1,d.a*1.8):d.a*(1-j/d.len);g.fillStyle=j===0?WHISPER:HAZE;g.fillRect(d.x-1,y-1,2,2);
      }
    }
    for(const ring of L.rings)drawDotRing(g,ring,1,reduced?null:w);
    // In focus: an agent's systems, or the system whose card is open.
    const lit=litSet(),focusSet=lit||(mapSel?new Set([mapSel]):null);
    const onOf=it=>!focusSet||focusSet.has(it.key);
    g.lineCap="round";g.lineJoin="round";
    // The stem, as heavy as the heaviest line.
    const sk=stemShare(T);
    // One 1 px weight of Stone at 63%; Lilac only where it travels or is in focus.
    if(sk>0){g.strokeStyle=focusSet?LILAC:GREY;g.globalAlpha=focusSet?1:MAP_LINE_ALPHA;g.lineWidth=focusSet?2:MAP_LINE;stroke(g,[{x:L.cx,y:L.stemTop},{x:L.cx,y:L.stemTop+(L.splitY-L.stemTop)*sk}]);}
    if(!reduced&&sk>0&&sk<1){g.fillStyle=LILAC;g.beginPath();g.arc(L.cx,L.stemTop+(L.splitY-L.stemTop)*sk,2.5,0,Math.PI*2);g.fill();}
    // Lines, thinnest first so heavy ones sit on top.
    const heads=[];mapPulses=0;
    for(const it of [...L.lines].sort((a,b)=>a.w-b.w||b.rank-a.rank)){
      const k=lineShare(it,T);if(k<=0)continue;
      const pts=stretch(it,0,it.len*k);if(pts.length<2)continue;
      const on=onOf(it),hov=mapHover===it.key&&!focusSet;
      // Lines rest at Stone 63%; a hovered line is full Stone at 2 px;
      // Lilac stays for the line in focus, and lines out of focus dim to a third.
      g.strokeStyle=focusSet&&on?LILAC:GREY;
      g.globalAlpha=(focusSet&&on)||hov?1:MAP_LINE_ALPHA*(focusSet?.35:1);g.lineWidth=(focusSet&&on)||hov?2:MAP_LINE;
      if(it.kind==="more")g.setLineDash([3,5]);
      stroke(g,pts);g.setLineDash([]);
      if(!reduced&&k<1)heads.push({pts,w:it.w});
      // The idle pulse, once the map is whole.
      if(mapDone&&!reduced&&it.kind!=="more"&&(!focusSet||on)){
        const local=((mapWall-mapDoneWall+it.phase)%it.period+it.period)%it.period,dur=1.6;
        if(local<dur){const s0=local/dur*(it.len+40)-40,seg=stretch(it,Math.max(0,s0),Math.min(it.len,s0+40));
          if(seg.length>1){g.strokeStyle=LILAC;g.globalAlpha=1;g.lineWidth=MAP_PULSE;stroke(g,seg);mapPulses++;}}
      }
    }
    // The growing tip of each line: a short Lilac segment ending in a dot.
    for(const {pts} of heads){
      const b=pts.at(-1);let a=b,acc=0;for(let i=pts.length-2;i>=0&&acc<40;i--){acc+=Math.hypot(pts[i+1].x-pts[i].x,pts[i+1].y-pts[i].y);a=pts[i];}
      const grad=g.createLinearGradient(a.x,a.y,b.x,b.y);grad.addColorStop(0,"rgba(210,142,255,0)");grad.addColorStop(1,LILAC);
      g.strokeStyle=grad;g.globalAlpha=1;g.lineWidth=MAP_PULSE;stroke(g,[a,b]);
      g.fillStyle=LILAC;g.beginPath();g.arc(b.x,b.y,2.5,0,Math.PI*2);g.fill();
    }
    // Nodes and labels: the replay's access node; rank 1 with a Whisper ring and a glow.
    for(const it of L.stations){
      if(!stationOn(it))continue;
      const age=T-it.lightAt,k=reduced?1:smooth(age/MAP_LIGHT),r=P.r,on=onOf(it),sel=mapSel===it.key,hov=mapHover===it.key;
      const fade=on?1:.3;
      if(!reduced)for(const d of it.rank===0?[0,.2]:[0]){const a2=age-d;if(a2>0&&a2<.9){const q=smooth(a2/.9);g.globalAlpha=(1-q)*.8*fade;g.strokeStyle=LILAC;g.lineWidth=1.5;g.beginPath();g.arc(it.x,it.y,r+2+q*14,0,Math.PI*2);g.stroke();}}
      const sc=.85+.15*k;
      g.save();g.translate(it.x,it.y);g.scale(sc,sc);g.globalAlpha=k*fade;
      g.fillStyle=BLACK;g.beginPath();g.arc(0,0,r,0,Math.PI*2);g.fill();
      const ringW=sel?2:1;
      g.strokeStyle=sel||hov||it.rank===0?INK:CLAY;g.lineWidth=ringW;g.beginPath();g.arc(0,0,r-ringW/2,0,Math.PI*2);g.stroke();
      if(it.kind==="more"){g.strokeStyle=INK;g.lineWidth=1.75;g.beginPath();g.moveTo(-r*.4,0);g.lineTo(r*.4,0);g.moveTo(0,-r*.4);g.lineTo(0,r*.4);g.stroke();}
      else Logos.draw(g,accessIcon(it.place.name),0,0,Math.round(r*1.05),OFFWHITE);
      g.restore();
      if(mapFocus===it.key){g.globalAlpha=1;g.strokeStyle=LILAC;g.lineWidth=2;g.beginPath();g.arc(it.x,it.y,r+6,0,Math.PI*2);g.stroke();}
      // The label fades in (sliding 6 px); its number counts up.
      const la=reduced?1:smooth(age/.3),slide=(1-la)*6;
      g.globalAlpha=la*fade;g.fillStyle=INK;g.font=canvasFont(it.nameSize,MAP_NAME_W);
      const shownNum=it.num?exact(reduced?it.c:Math.round(it.c*easeOut(age/.5))):"";
      g.font=canvasFont(P.sub,MAP_NUM_W);const nw=shownNum?g.measureText(shownNum).width:0;g.font=canvasFont(P.sub,400);const rw=g.measureText(it.rest).width;
      if(L.layout==="chandelier"){
        g.textAlign="center";g.textBaseline="top";g.font=canvasFont(it.nameSize,MAP_NAME_W);g.fillStyle=INK;
        const y0=it.y+r+10+slide;
        it.lines.forEach((line,i)=>g.fillText(line,it.x,y0+i*(it.nameSize+4)));
        const cy=y0+it.lines.length*(it.nameSize+4)+2,sx=it.x-(nw+rw)/2;g.textAlign="left";
        if(shownNum){g.font=canvasFont(P.sub,MAP_NUM_W);g.fillStyle=INK;g.fillText(shownNum,sx,cy);}
        g.font=canvasFont(P.sub,400);g.fillStyle=HAZE;g.fillText(it.rest,sx+nw,cy);
      }else{
        g.textAlign="left";g.textBaseline="alphabetic";g.font=canvasFont(it.nameSize,MAP_NAME_W);g.fillStyle=INK;
        g.fillText(it.lines[0],it.tx+slide,it.y-2);
        if(shownNum){g.font=canvasFont(P.sub,MAP_NUM_W);g.fillStyle=INK;g.fillText(shownNum,it.tx+slide,it.y+P.sub+4);}
        g.font=canvasFont(P.sub,400);g.fillStyle=HAZE;g.fillText(it.rest,it.tx+slide+nw,it.y+P.sub+4);
      }
    }
    g.globalAlpha=1;
    const Y=L.you;paintYou(g,Y.x,Y.y,Y.r,reduced?1:smooth(T/.4),false,P.youFont);
    g.globalAlpha=1;
  }
  /* Focusable buttons over every station once it is lit. */
  const mapHits=new Map();
  function syncMapHits(force=false){
    const L=mapL,layer=$("map-hits");if(!L)return;
    const live=mapOpen?L.stations.filter(st=>stationOn(st)):[];
    const keep=new Set(live.map(st=>st.key));
    for(const [key,b] of mapHits)if(!keep.has(key)){if(mapSel===key)closeMapCard();b.remove();mapHits.delete(key);}
    for(const st of live){
      let b=mapHits.get(st.key);
      if(!b){
        b=element("button","map-hit");b.type="button";b.setAttribute("aria-controls","map-card");b.setAttribute("aria-expanded","false");
        b.onclick=e=>{e.stopPropagation();if(mapSel===st.key)closeMapCard(true);else showMapCard(st.key,e.detail===0);};
        // Hover lifts the line and the ring; keyboard focus adds a ring on the canvas.
        b.onpointerenter=()=>{mapHover=st.key;drawMap();};b.onpointerleave=()=>{if(mapHover===st.key){mapHover=null;drawMap();}};
        b.onfocus=()=>{mapFocus=b.matches(":focus-visible")?st.key:null;drawMap();};b.onblur=()=>{if(mapFocus===st.key){mapFocus=null;drawMap();}};
        layer.append(b);mapHits.set(st.key,b);force=true;
        b.setAttribute("aria-label",st.kind==="more"?plural(st.hidden.length,"more system","more systems")
          :`${accessName(st.place.name)}: ${usedBy(st.place.agents)}`);
      }
      if(force){const u=st.hitBox;b.style.cssText=`left:${Math.round(u.x)}px;top:${Math.round(u.y)}px;width:${Math.round(u.w)}px;height:${Math.round(u.h)}px`;}
    }
    // Tab order follows rank: the most used first.
    if(force)L.stations.forEach(st=>{const b=mapHits.get(st.key);if(b)layer.append(b);});
  }
  /* The details card, next to its station: the ways agents reached the system, how
     many, first and last reach, the days it was reached, and its busiest agents. */
  function showMapCard(key,focus){
    const L=mapL,st=L&&L.stations.find(x=>x.key===key);if(!st)return;
    mapSel=key;mapLit=null;
    const rows=$("map-card-rows"),list=$("map-card-agents"),days=$("map-days");
    rows.replaceChildren();list.replaceChildren();days.replaceChildren();
    const row=(k,v)=>rows.append(element("dt","",k),element("dd","",v));
    $("map-card").classList.remove("is-compact");
    if(st.kind==="more"){
      $("map-card-logo").innerHTML="";
      $("map-card-name").textContent=plural(st.hidden.length,"more system","more systems");
      $("map-when").hidden=true;
      $("map-card-agents-label").textContent="Also reached";
      for(const p of st.hidden){
        const li=element("li","map-card-more");li.innerHTML=Logos.svg(accessIcon(p.name),"access-logo");
        li.append(element("span","",accessName(p.name)),element("strong","",exact(p.agents)));
        li.setAttribute("aria-label",`${accessName(p.name)}: ${usedBy(p.agents)}`);list.append(li);
      }
    }else{
      const p=st.place;
      $("map-card-logo").innerHTML=Logos.svg(accessIcon(p.name),"tip-logo");
      $("map-card-name").textContent=accessName(p.name);
      row("Reached through",wayText(p.via)||"Not recorded");
      row("Agents and sub-agents",exact(p.agents));
      row("First reached",p.firstAt===null?"Not recorded":dayText(p.firstAt));
      row("Last reached",p.lastAt===null?"Not recorded":dayText(p.lastAt));
      // When it was reached: a mark for each day, across the map's dates.
      $("map-when").hidden=!p.dayList.length;
      for(const d of p.dayList){const mark=element("i");mark.style.left=`${(mapFrac(d)*100).toFixed(2)}%`;mark.style.width=`max(2px, calc(${(86400/(mapT1-mapT0)*100).toFixed(2)}% - 2px))`;days.append(mark);}
      days.setAttribute("aria-label",`Reached on ${plural(p.dayList.length,"day","days")}, ${rangeText}`);
      $("map-days-note").textContent=`Reached on ${plural(p.dayList.length,"day","days")}`;
      $("map-days-from").textContent=date(mapT0,{month:"short",day:"numeric"});$("map-days-to").textContent=date(data.end,{month:"short",day:"numeric"});
      $("map-card-agents-label").textContent="Most active here";
      for(const s of p.busiest){
        const b=element("button","map-agent");b.type="button";b.dataset.sid=s.id;
        b.setAttribute("aria-pressed","false");
        const name=element("span","map-agent-name");name.innerHTML=Logos.svg(Logos.harnessIcon(s.harness),"map-agent-logo");
        name.append(element("span","",agentLabel(s)));
        b.append(name,element("small","",isSub(s)?"sub-agent":"agent"));
        b.onclick=e=>{e.stopPropagation();mapLit=mapLit===s.id?null:s.id;
          for(const x of list.querySelectorAll(".map-agent"))x.setAttribute("aria-pressed",String(mapLit===x.dataset.sid));
          $("map-card").classList.toggle("is-compact",!!mapLit&&mapL?.mode==="phone");
          $("map-live").textContent=mapLit?`Showing the systems ${agentLabel(s)} reached.`:"Showing every system.";drawMap();placeMapCard();syncMapCardFade();};
        const li=element("li");li.append(b);list.append(li);
      }
    }
    $("map-card-agents-label").hidden=!list.childElementCount;list.hidden=!list.childElementCount;
    $("map-card").hidden=false;
    for(const [k,b] of mapHits)b.setAttribute("aria-expanded",String(k===key));
    placeMapCard();syncMapCardFade();drawMap();
    if(focus)$("map-card-name").focus({preventScroll:true});
  }
  // Right next to its station, on the side away from the line, with a notch at the
  // station; never over the station, always inside the screen.
  // A card with more below than it shows fades at its bottom edge, so it reads as scrollable.
  function syncMapCardFade(){const c=$("map-card");c.classList.toggle("more-below",c.scrollHeight-c.scrollTop-c.clientHeight>4);}
  $("map-card").addEventListener("scroll",syncMapCardFade,{passive:true});
  function placeMapCard(){
    const L=mapL,st=L&&L.stations.find(x=>x.key===mapSel),card=$("map-card");if(!st||card.hidden)return;
    const top=mapEl.querySelector(".map-top").getBoundingClientRect().bottom+8,bottom=mapEl.querySelector(".map-nav").getBoundingClientRect().top-8;
    const r=L.P.r,gap=14;
    card.classList.remove("notch-left","notch-right","notch-up","notch-down");
    card.classList.toggle("is-compact",!!mapLit&&L.mode==="phone");
    Object.assign(card.style,{right:"auto",bottom:"auto",maxHeight:`${Math.round(bottom-top)}px`});
    // Chandelier: beside the node, clear of the node and its label,
    // on the side with more free room (the outer side for edge nodes; for the middle,
    // the side covering fewer labels), level with it and clamped to the field. Never
    // over the selected node, its label or its line; the notch points at the node.
    if(L.layout==="chandelier"){
      const half=Math.max(r,st.lw/2)+16,lit=litSet();
      const inside=(box,pts)=>pts.filter(p=>p.x>=box.x-4&&p.x<=box.x+box.w+4&&p.y>=box.y-4&&p.y<=box.y+box.h+4).length;
      const clean=box=>!(meets(box,st.box,4)||meets(box,st.labelBox,4)||inside(box,st.pts));
      const heightAt=w=>{card.style.width=`${w}px`;card.style.top="0px";return Math.min(card.getBoundingClientRect().height,bottom-top);};
      // Never cover a system the chosen agent lights up.
      const litCost=box=>lit?10*L.stations.filter(o=>o!==st&&o.kind==="system"&&lit.has(o.key)&&(meets(box,o.hitBox)||inside(box,o.pts))).length:0;
      const place=(c,notch)=>{
        card.style.width=`${c.w}px`;card.style.left=`${Math.round(c.x)}px`;card.style.top=`${Math.round(c.y)}px`;card.classList.add(notch);
        card.style.maxHeight=`${Math.round(c.h)}px`;
        const ny=clamp(st.y,c.y+18,c.y+c.h-18);
        if(notch==="notch-up")Object.assign($("map-notch").style,{left:`${Math.round(st.x-8)}px`,top:`${Math.round(c.y-8)}px`});
        else Object.assign($("map-notch").style,{left:`${Math.round(c.edge-8)}px`,top:`${Math.round(ny-8)}px`});
        // A card that could not sit level with its node shows no notch; the lit line links them.
        $("map-notch").hidden=notch!=="notch-up"&&(st.y<c.y+12||st.y>c.y+c.h-12);
        syncMapCardFade();
      };
      // First choice: beside the node, in a stretch of the field where no other node or
      // label sits and the whole card fits, so it hides no system and blocks no click, and
      // shows everything, its agent list included, with no scrolling. The notch points at
      // the node when the card is level with it.
      // Never over the chosen node, its label or its line. Where no such spot is left (an
      // outer node whose line runs under every free stretch), the placement below decides.
      const others=L.stations.filter(o=>o!==st),free=[];
      for(const s of [-1,1]){
        const edge=st.x+s*half,room=s<0?edge-8:L.W-8-edge,w=Math.min(L.P.card,room);
        if(w<260)continue;
        const h=heightAt(w),x=s<0?edge-w:edge;
        for(let y0=top;y0<=bottom-220;y0+=8){
          let lim=y0+h;if(lim>bottom)break;
          for(const o of others)for(const b of [o.hitBox,o.labelBox]){
            if(!b||!(b.x<x+w+6&&x<b.x+b.w+6&&b.y+b.h+6>y0))continue;
            lim=b.y-6<=y0?-1:Math.min(lim,b.y-6);
          }
          const hh=lim-y0;if(hh<h)continue;
          const box={x,y:y0,w,h:hh};
          // 8 px clear of its own line, so rounding the card to whole pixels never touches it.
          if(!clean(box)||litCost(box)||st.pts.some(q=>q.x>=x-8&&q.x<=x+w+8&&q.y>=y0-8&&q.y<=y0+hh+8))continue;
          const off=st.y<y0+18?y0+18-st.y:st.y>y0+hh-18?st.y-(y0+hh-18):0;
          free.push({s,x,y:y0,w,h:hh,edge,lit:0,score:off/40+(Math.sign(st.x-L.cx)===s||Math.abs(st.x-L.cx)<1&&s>0?0:.3)});
        }
      }
      if(free.length){
        const c=free.sort((p,q)=>p.score-q.score)[0];
        mapCardSpots={spots:free.length,clear:free.length,whole:true,leastLit:0,chosenLit:0};place(c,c.s<0?"notch-right":"notch-left");return;
      }
      // No clear spot holds the whole card: dock it beside its node as before. It may sit over
      // dimmed neighbours, never over its own node, label or line. A card that fits the field
      // is shown whole; only when no whole card clears its own line is one cut to scroll.
      const besideSpots=whole=>{
        const out=[];
        for(const s of [-1,1]){
          // Beside the node; the card narrows (to 260 px at least) before giving up a side.
          const edge=st.x+s*half,room=s<0?edge-8:L.W-8-edge,w=Math.min(L.P.card,room);
          if(w<260)continue;
          const h=heightAt(w),x=s<0?edge-w:edge;
          // Level with the node, or hanging under its line where the line crosses the card.
          const under=Math.max(top,...st.pts.filter(p=>p.x>=x-4&&p.x<=x+w+4).map(p=>p.y))+12;
          // First choice, top-aligned just under You.
          const nearYou=clamp(L.you.box.y+L.you.box.h+14,top,Math.max(top,bottom-h));
          for(const y0 of [nearYou,clamp(st.y-h/2,top,Math.max(top,bottom-h)),under]){
            // A card short of room scrolls (200 px tall at least) rather than leave the screen.
            const hh=Math.min(h,bottom-y0);
            if(hh<200||(whole&&h<=bottom-top&&hh<h)||y0>st.y-18||y0+hh<st.y+18)continue;
            const box={x,y:y0,w,h:hh};
            if(!clean(box))continue;
            const covered=L.stations.filter(o=>o!==st&&meets(box,o.hitBox)).length;
            const centre=Math.abs(st.x-L.cx)<1;
            out.push({s,x,y:y0,w,h:hh,edge,lit:litCost(box)/10,score:covered+litCost(box)+(centre?(s>0?0:.1):Math.sign(st.x-L.cx)===s?0:.5)+(hh<h?.25:0)-(y0===nearYou?.3:0)});
          }
        }
        return out;
      };
      // Under the label, where no line runs, the notch pointing up at the node.
      const underLabel=whole=>{
        const w=Math.min(L.P.card,L.W-32),h=heightAt(w),y=st.labelBox.y+st.labelBox.h+14,x=clamp(st.x-w/2,8,L.W-8-w);
        return bottom-y>=(whole&&h<=bottom-top?h:200)?{x,y,w,h:Math.min(h,bottom-y)}:null;
      };
      for(const whole of [true,false]){
        const cands=besideSpots(whole);
        mapCardSpots={spots:cands.length,clear:0,whole,leastLit:cands.length?Math.min(...cands.map(c=>c.lit)):null,chosenLit:null};
        if(cands.length){const c=cands.sort((p,q)=>p.score-q.score)[0];mapCardSpots.chosenLit=c.lit;place(c,c.s<0?"notch-right":"notch-left");return;}
        const u=underLabel(whole);
        if(u){place(u,"notch-up");return;}
      }
      // Last resort: the side that covers least of its own line, never the node or label.
      {
        const opts=[];
        for(const s of [-1,1]){
          const edge=st.x+s*half,w=Math.min(L.P.card,s<0?edge-8:L.W-8-edge);if(w<200)continue;
          const h=heightAt(w),x=s<0?edge-w:edge;
          const y=clamp(st.y-h/2,top,Math.max(top,bottom-h)),box={x,y,w,h};
          if(meets(box,st.box,4)||meets(box,st.labelBox,4))continue;
          opts.push({s,x,y,w,h,edge,cost:inside(box,st.pts)});
        }
        const c=opts.sort((p,q)=>p.cost-q.cost)[0];
        if(c){place(c,c.s<0?"notch-right":"notch-left");return;}
      }
    }
    // One column (short landscape): to the right of the label, level with the node.
    if(L.layout==="column"&&L.P.card){
      const edge=st.labelBox.x+st.labelBox.w+16,w=Math.min(L.P.card,L.W-8-edge);
      if(w>=260){
        card.style.width=`${w}px`;card.style.top="0px";
        const h=Math.min(card.getBoundingClientRect().height,bottom-top),y=clamp(st.y-h/2,top,Math.max(top,bottom-h));
        card.style.left=`${Math.round(edge)}px`;card.style.top=`${Math.round(y)}px`;card.classList.add("notch-left");
        Object.assign($("map-notch").style,{left:`${Math.round(edge-8)}px`,top:`${Math.round(clamp(st.y,y+18,y+h-18)-8)}px`});$("map-notch").hidden=false;
        return;
      }
    }
    const sideW=L.layout==="column"?0:L.P.card?Math.min(L.P.card,L.W-32):0;
    const fitsLeft=sideW&&st.x-r-gap-sideW>=8,fitsRight=sideW&&st.x+r+gap+sideW<=L.W-8;
    const wantLeft=st.side==="left";
    if((wantLeft&&fitsLeft)||(!wantLeft&&fitsRight)||fitsLeft||fitsRight){
      const left=wantLeft?(fitsLeft):(!fitsRight);
      card.style.width=`${sideW}px`;card.style.top="0px";
      const h=Math.min(card.getBoundingClientRect().height,bottom-top);
      const y=clamp(st.y-Math.min(56,h/2),top,Math.max(top,bottom-h));
      card.style.left=`${Math.round(left?st.x-r-gap-sideW:st.x+r+gap)}px`;card.style.top=`${Math.round(y)}px`;
      card.classList.add(left?"notch-right":"notch-left");
      const ny=clamp(st.y,y+18,y+h-18),nx=left?st.x-r-gap:st.x+r+gap;
      Object.assign($("map-notch").style,{left:`${Math.round(nx-8)}px`,top:`${Math.round(ny-8)}px`});$("map-notch").hidden=false;
      return;
    }
    // Phones: never over the chosen node, its label or its line. The line
    // runs down its lane left of the node and hooks in from above, so the card goes
    // below the node when there is room; else above it but right of the lane, ending
    // over the hook; else a compact card under the node, at the bottom edge.
    const w=L.W-32;card.style.width=`${w}px`;card.style.left="16px";card.style.top="0px";
    const h=card.getBoundingClientRect().height;
    const under=Math.max(st.y+r,st.labelBox.y+st.labelBox.h)+gap,below=bottom-under;
    const notch=(x,y)=>{Object.assign($("map-notch").style,{left:`${Math.round(x-8)}px`,top:`${Math.round(y-8)}px`});$("map-notch").hidden=false;};
    if(below>=Math.min(h,240)){
      const hh=Math.min(h,below);card.style.maxHeight=`${Math.round(hh)}px`;card.style.top=`${Math.round(under)}px`;
      card.classList.add("notch-up");notch(clamp(st.x,34,16+w-18),under);return;
    }
    if(Number.isFinite(st.lane)){
      const x0=Math.ceil(st.lane+L.P.wHi/2+12),w2=L.W-8-x0,y1=Math.min(st.y-L.P.hookR,st.labelBox.y)-gap;
      if(w2>=240){
        card.style.width=`${w2}px`;card.style.left=`${x0}px`;
        const h2=card.getBoundingClientRect().height,hh=Math.min(h2,y1-top);
        if(hh>=200){
          card.style.maxHeight=`${Math.round(hh)}px`;card.style.top=`${Math.round(y1-hh)}px`;
          card.classList.add("notch-down");notch(clamp(st.x,x0+18,x0+w2-18),y1);return;
        }
      }
      card.style.width=`${w}px`;card.style.left="16px";
    }
    card.classList.add("is-compact","notch-up");
    const hc=card.getBoundingClientRect().height,room=Math.max(80,below),hh=Math.min(hc,room);
    card.style.maxHeight=`${Math.round(hh)}px`;card.style.top=`${Math.round(Math.max(under,bottom-hh))}px`;
    notch(clamp(st.x,34,16+w-18),Math.max(under,bottom-hh));
  }
  function closeMapCard(focusBack=false){
    const key=mapSel;mapSel=null;mapLit=null;$("map-card").hidden=true;$("map-notch").hidden=true;$("map-card").classList.remove("is-compact");
    for(const b of mapHits.values())b.setAttribute("aria-expanded","false");
    if(focusBack&&key&&mapHits.get(key))mapHits.get(key).focus({preventScroll:true});
    if(mapOpen)drawMap();
  }
  function mapChrome(){
    const fromCard=mapFrom==="card";
    $("map-skip").textContent=fromCard?"Back To My Card":"Skip To My Pack";
    $("map-next").firstChild.textContent=fromCard?"Back To My Card":"Continue";
    $("map-skip").hidden=mapDone;
    // Reduced motion shows the finished map at once, so there is nothing to watch again.
    $("map-again").hidden=!mapDone||reduced;$("map-next").hidden=!mapDone;
    const touch=!matchMedia("(hover: hover)").matches;
    $("map-hint").textContent=mapDone?`Each number counts agents and sub-agents. ${touch?"Tap":"Click"} a system to see how and when.`:"";
    $("map-hint").hidden=!mapDone;
    const title=$("map-title");
    // The count is the map's own: every system on it, "+N more" included.
    title.textContent=mapDone?`Your agents reached ${plural(mapPlaces.length,"system","systems")}`:"Your access map";
  }
  function openMap(from){
    // In a video the map opens only after the replay, as the film's second part.
    if(!mapPlaces.length||(EXPORT&&from!=="video"))return;
    if(hold.active)closeMilestone();
    mapFrom=from;
    const f=document.activeElement;mapOpener=from==="card"&&f&&f!==document.body?f:null;
    mapOpen=true;mapEl.hidden=false;shellEl.inert=true;document.body.classList.add("map-open");
    mapSel=null;mapLit=null;$("map-card").hidden=true;$("map-notch").hidden=true;
    for(const b of mapHits.values())b.remove();mapHits.clear();
    mapT=0;mapDone=reduced;mapChrome();layoutMap();if(reduced)mapT=mapEnd();drawMap();
    $("map-live").textContent=`Your access map. ${plural(systemCount,"system","systems")} outside this computer, ${rangePhrase}.`;
    requestAnimationFrame(()=>{if(mapOpen)$("map-title").focus({preventScroll:true});});
  }
  function closeMap(){
    if(!mapOpen)return;
    if(mapEl.contains(document.activeElement))document.activeElement.blur();
    mapOpen=false;mapEl.hidden=true;shellEl.inert=false;document.body.classList.remove("map-open");
    mapSel=null;mapLit=null;$("map-card").hidden=true;$("map-notch").hidden=true;
    for(const b of mapHits.values())b.remove();mapHits.clear();
  }
  // Continue: on to the pack, or back to the card page when the map was opened there.
  function mapContinue(){
    const from=mapFrom,back=mapOpener;mapOpener=null;closeMap();
    if(from==="card")requestAnimationFrame(()=>(back&&back.isConnected?back:$("open-map")).focus({preventScroll:true}));
    else openStory();
  }
  function mapFrame(dt){
    if(!reduced){
      mapWall+=dt;
      if(!mapDone){mapT=Math.min(mapEnd(),mapT+dt);if(mapT>=mapEnd()){mapDone=true;mapDoneWall=mapWall;mapChrome();layoutMap();$("map-live").textContent="The map is complete.";}}
    }
    syncMapHits();drawMap();
  }
  {
    const source=document.querySelector(".brand svg");
    if(source){const copy=source.cloneNode(true);copy.removeAttribute("id");$("map-brand").append(copy);}
  }
  $("map-skip").onclick=e=>{e.stopPropagation();mapContinue();};
  $("map-next").onclick=e=>{e.stopPropagation();mapContinue();};
  $("map-again").onclick=e=>{e.stopPropagation();closeMapCard();for(const b of mapHits.values())b.remove();mapHits.clear();
    mapT=0;mapDone=false;mapChrome();layoutMap();$("map-title").focus({preventScroll:true});};
  $("map-card-close").onclick=e=>{e.stopPropagation();closeMapCard(true);};
  $("map-card").onclick=e=>e.stopPropagation();
  mapEl.addEventListener("click",e=>{if(mapSel&&!e.target.closest("button,.map-card"))closeMapCard();});
  // The map is a modal dialog: Tab and Shift+Tab cycle inside it.
  mapEl.addEventListener("keydown",e=>{
    if(e.key!=="Tab"||!mapOpen)return;
    const items=[...mapEl.querySelectorAll('button,[href],[tabindex]:not([tabindex="-1"])')]
      .filter(el=>!el.disabled&&el.getClientRects().length&&!el.closest("[hidden]"));
    if(!items.length)return;
    const first=items[0],last=items[items.length-1],at=document.activeElement;
    if(e.shiftKey&&(at===first||!mapEl.contains(at)||at===$("map-title"))){e.preventDefault();last.focus();}
    else if(!e.shiftKey&&(at===last||!mapEl.contains(at))){e.preventDefault();first.focus();}
  });
  $("open-map").onclick=()=>openMap("card");
  $("open-map").hidden=!mapPlaces.length||EXPORT;
  addEventListener("resize",()=>{if(mapOpen){layoutMap();drawMap();}});
  document.addEventListener("keydown",e=>{
    if(!mapOpen||$("about").open||$("assets").open||!$("access-pop").hidden)return;
    if(e.key==="Escape"){e.preventDefault();if(mapSel)closeMapCard(true);else mapContinue();}
  });
  window.rewindMap=()=>{
    const L=mapL,lit=litSet(),T=reduced&&L?L.end:mapT;
    return {open:mapOpen,from:mapFrom,t:mapT,duration:mapEnd(),intro:MAP_INTRO,light:MAP_LIGHT,fall:L?.fall??0,travel:L?.travel??null,finished:mapDone,
      mode:L?.mode??null,layout:L?.layout??null,cap:L?.cap??null,start:data.start,end:data.end,axisStart:mapT0,axisEnd:mapT1,
      cx:L?.cx??null,colW:L?.colW??null,span:L?.span??null,splitY:L?.splitY??null,stemTop:L?.stemTop??null,fieldTop:L?.fieldTop,fieldBot:L?.fieldBot,
      you:L?.you?.box??null,youX:L?.you?.x??null,title:$("map-title").textContent,hint:$("map-hint").hidden?"":$("map-hint").textContent,
      places:mapPlaces.length,pulses:mapPulses,wHi:L?.P.wHi,wLo:L?.P.wLo,scale:L?.scale??1,depth:L?.depth??null,fieldH:L?L.fieldBot-L.fieldTop:null,
      progress:L?stemShare(T)+L.lines.reduce((a,it)=>a+lineShare(it,T),0):0,
      rings:L?L.rings.map(r=>({x:r.x,y:r.y,R:r.R,color:r.color})):[],
      stations:L?L.stations.map(st=>({key:st.key,kind:st.kind,name:st.kind==="more"?null:st.place.name,rank:st.rank,slot:st.slot,side:st.side,lines:st.lines,full:st.full,
        x:st.x,y:st.y,r:L.P.r,box:st.box,labelBox:st.labelBox,hitBox:st.hitBox,w:st.w,alpha:st.alpha,t:st.t,count:st.num,rest:st.rest,
        agents:st.kind==="more"?null:st.place.agents,firstAt:st.kind==="more"?null:st.place.firstAt,lastAt:st.kind==="more"?null:st.place.lastAt,
        days:st.kind==="more"?null:st.place.dayList,revealAt:st.revealAt,lightAt:st.lightAt,shown:stationOn(st),hidden:st.kind==="more"?st.hidden.map(p=>p.name):null,
        pts:st.pts.filter((_,i)=>i%2===0||i>=st.pts.length-2).map(p=>({x:p.x,y:p.y}))})):[],
      card:mapSel?{key:mapSel,name:$("map-card-name").textContent,compact:$("map-card").classList.contains("is-compact"),
        box:(()=>{const r=$("map-card").getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height};})(),
        notch:["notch-left","notch-right","notch-up","notch-down"].find(c=>$("map-card").classList.contains(c))||null,
        notchShown:!$("map-notch").hidden,scrolls:$("map-card").scrollHeight>$("map-card").clientHeight+1,
        rows:[...$("map-card-rows").querySelectorAll("dt")].map(d=>[d.textContent,d.nextElementSibling.textContent]),
        daysNote:$("map-when").hidden?null:$("map-days-note").textContent,dayMarks:$("map-days").childElementCount,
        agents:[...$("map-card-agents").querySelectorAll(".map-agent-name > span")].map(s=>s.textContent),spots:mapCardSpots}:null,
      hover:mapHover,focus:mapFocus,lit:mapLit?agentLabel(byId.get(mapLit)):null,litNames:lit?[...lit]:null};
  };
  window.rewindStory=()=>({open:storyOpen,state:packState,index:storyIndex,cards:[...cardIds],card:cardIds[storyIndex],
    flipped:cards.filter(c=>c.classList.contains("flipped")).length,reasons:reasons.map(r=>({...r}))});
  $("data-note").textContent=data.demo?"This is an example story with invented agents and activity. No local history was scanned."
    :"A look back at your coding agents, using the history on this device. Each round logo is an agent you started. Sub-agents gather around the agent that started them. Agent names are anonymous, and message text stays out of the replay.";
  const issueList=element("ul");
  for(const [issue,count]of Object.entries(data.issues))issueList.append(element("li","",`${issue}: ${count}`));
  $("coverage").append(issueList);
  if(!sessions.length){
    $("start").disabled=true;$("start").textContent="No sessions to replay";$("play").disabled=true;$("restart").disabled=true;
    $("intro-range").textContent="No sessions found in this date range. Try a wider date range or choose another history folder.";
  }
  new ResizeObserver(resize).observe(canvas);
  const aboutDialog=$("about"),assetsDialog=$("assets");
  /* The video's parts after the replay: when the replay reaches the card
     page, the film shows the access map growing as on screen and holds it finished for
     1.5 s, then the pack opening by itself and held 2 s with every card face up, then the
     card page and the end card as before. Each part runs on the video clock only. No
     counted systems: no map. No sessions: no pack (and no video). */
  /* Then the film ends like a played run: the share pop-up opens over the
     finished card page and shows the card for 2 s, its close (X) is pressed, and the card
     page holds for 3 s. There is no end card. */
  const MAP_VIDEO_HOLD=1.5;
  const SHARE_VIDEO={fade:.2,show:2,press:.25},CARD_VIDEO_HOLD=3;
  const shareVideoSeconds=SHARE_VIDEO.fade+SHARE_VIDEO.show+SHARE_VIDEO.press;
  function startVideoPart(kind){
    videoPart=null;
    if(kind==="map"){openMap("video");if(mapOpen){videoPart={kind,t:0,length:mapEnd()+MAP_VIDEO_HOLD};return;}kind="pack";}
    if(kind==="pack"&&sessions.length){openStory(true);videoPart={kind:"pack",t:0,length:packVideoSeconds()};return;}
    if(kind==="share"){
      // The card page is already finished under the pop-up (a played run).
      position=total;$("recap").scrollTop=0;updateUI();drawCounters(0,true);
      videoPart={kind,t:0,length:shareVideoSeconds};document.body.classList.add("video-share");
      shareDialog.setAttribute("open","");shareVideoFrame(0);return;
    }
    if(kind==="card")videoPart={kind,t:0,length:CARD_VIDEO_HOLD};
  }
  // The pop-up fades in, the card shows, then its close (X) is pressed.
  function shareVideoFrame(t){
    shareDialog.style.opacity=EASE(clamp(t/SHARE_VIDEO.fade,0,1)).toFixed(3);
    $("close-share").classList.toggle("is-pressed",t>=SHARE_VIDEO.fade+SHARE_VIDEO.show);
  }
  function stepVideoPart(dt){
    videoPart.t+=dt;
    if(videoPart.t<videoPart.length-1e-6)return;
    const kind=videoPart.kind;
    if(kind==="map"){closeMap();startVideoPart("pack");}
    else if(kind==="pack"){closeStory();startVideoPart("share");}
    else if(kind==="share"){
      shareDialog.removeAttribute("open");shareDialog.style.removeProperty("opacity");
      $("close-share").classList.remove("is-pressed");document.body.classList.remove("video-share");
      startVideoPart("card");
    }
    else videoPart=null;
  }
  // The planned length of each part in the 1920 x 1080 video, for the progress and the checks.
  window.rewindVideoParts=()=>{
    const {P}=mapSizes("desktop",1920,1080);
    const map=mapPlaces.length?mapGrowthEnd(Math.min(mapPlaces.length,chandelierSlots(mapPlaces.length,1920,P)),true)+MAP_VIDEO_HOLD:0;
    // The replay plays up to the card page; its tail (the card page's own reveal) is not in the video.
    return {replay:Math.max(0,playSeconds-tailLength),map,pack:sessions.length?packVideoSeconds():0,
      share:sessions.length?shareVideoSeconds:0,card:sessions.length?CARD_VIDEO_HOLD:0,
      mapHold:MAP_VIDEO_HOLD,packHold:PACK_VIDEO.hold,shareShow:SHARE_VIDEO.show,cards:cards.length};
  };
  function frame(now){
    const elapsed=lastFrame?(now-lastFrame)/1000:0,dt=Math.min(.1,elapsed);
    if(window.REWIND_EXPORT||!document.hidden){wallT+=dt;if(!started||playing)ringT+=dt;}
    if(lastFrame&&videoPart)stepVideoPart(dt);
    if(lastFrame&&playing&&(window.REWIND_EXPORT||!document.hidden)){
      animT+=dt;
      if(hold.active){if(!hold.hovered)hold.elapsed+=elapsed;if(hold.elapsed>=hold.duration)closeMilestone();}
      // Hovering or focusing the band's reading card holds its reading timer. Hovering an
      // agent or a logo never pauses the replay: its tip shows and the story plays on
      //. Never in an export.
      const hovering=!window.REWIND_EXPORT&&hold.hovered;
      if((!hold.active||!hold.pause)&&!hovering&&!storyOpen&&!mapOpen){
        const next=Math.min(total,position+elapsed*speed);
        const beat=beats.find(b=>!b.done&&next>=b.p);
        if(beat){position=Math.max(position,beat.p);showMilestone(beat);}
        // Playing into the end opens the access map, then the pack, at the
        // start of the summary. A video shows both by themselves, on its own clock.
        else if(sessions.length&&position<pacing.recapAt&&next>=pacing.recapAt){
          // The counters land on the export's totals before the map or pack covers them (QA).
          position=pacing.recapAt;updateUI();drawCounters(0,true);
          if(EXPORT)startVideoPart("map");
          else{storyResume=true;if(mapPlaces.length)openMap("replay");else openStory();}
        }
        else position=next;
        if(position>=total)playing=false;
      }
    }
    lastFrame=now;
    stepSkip(dt);
    // While a modal pop-up (share, About, Assets) covers the page, the replay and map
    // canvases behind it are not redrawn, so the pop-up stays fast (copying the card is
    // instant). They pick up again on the next frame after it closes. Never in a video.
    const covered=!window.REWIND_EXPORT&&(shareDialog.open||aboutDialog.open||assetsDialog.open);
    if(!covered){draw();if(mapOpen)mapFrame(dt);}
    if(storyOpen&&videoPart?.kind==="pack")packVideoFrame(videoPart.t);
    if(videoPart?.kind==="share")shareVideoFrame(videoPart.t);
    drawCounters(dt);
    updateTimelineCursor();
    if(hold.active)drawMilestoneArt();
    if(hold.active)$("reading-progress").style.transform=`scaleX(${clamp(hold.elapsed/hold.duration,0,1)})`;
    if(Math.abs(position-lastUI)>.1||(position===total&&lastUI!==total)){updateUI();lastUI=position;}
    drawPresentation();
    if(!window.REWIND_EXPORT)requestAnimationFrame(frame);
  }
  // Read-only snapshot for local QA; user interactions drive playback.
  const clock=pacing.points;
  const qaClock=clock.filter((_,i)=>i%Math.max(1,Math.ceil(clock.length/256))===0||i===clock.length-1);
  window.rewindAgentTrace=id=>{const s=byId.get(id);return s?{opacity:agentOpacity(s),born:s.born,location:location(s),
    events:s.events.map(e=>({p:e.p,pulseBorn:e.pulseBorn}))}:null;};
  window.rewindSnapshot=()=>({position,playing,fullUsageFrom:fullFrom,usageCoverage:coverage,models:modelUsage(),sessions:sessions.length,visible:visible.length,
    tokens:prefix[cursor()].total,totalTokens:prefix[prefix.length-1].total,
    agents:agentPrefix[seenIndex()],helpers:helperPrefix[seenIndex()],
    identities:countUpTo(identityTimes,position),totalIdentities:identityTotal,
    systems:Math.min(systemTotal,countUpTo(systemTimes,position)),totalSystems:systemTotal,displayedSystems:Math.round(counters.systems),
    asYou:asYouAt(position),finalAsYou:asYouAt(Infinity),
    identityList:identityList.map(x=>({name:x.name,kind:x.kind,agents:x.agents,shownAgents:identityAgentsAt(x,position),unnamed:!!x.unnamed})),
    identityRows:identityRows(position).map(r=>({name:r.entry.name,kind:r.entry.kind,group:!!r.entry.group,logins:r.entry.logins||1,agents:r.agents})),
    finalIdentityRows:identityRows(Infinity).map(r=>({name:r.entry.name,kind:r.entry.kind,group:!!r.entry.group,logins:r.entry.logins||1,agents:r.agents})),
    clock:qaClock.map(p=>({at:p.at,p:p.p})),clockAnchors:clock.length,links:links.length,
    flyingLinks:links.filter(l=>position>=l.p&&position<l.p+l.life).length,
    spotlight:hold.beat?.opening?landingSpot:hold.active&&hold.beat?.targets?.length?location(byId.get(hold.beat.targets[0])):null,
    displayedTokens:counters.tokens,displayedAgents:counters.agents+counters.helpers,
    displayedHelpers:counters.helpers,firstMessageAt:firstAt,firstUsageEventAt:firstUsage?.p??null,
    coverageAt:coverageFrom===null?null:story(coverageFrom),
    rings:rings.map(r=>({harnesses:r.harnesses,rx:r.rx,ry:r.ry,labels:(r.labels||[]).filter(Boolean).map(l=>({x:l.x,y:l.y,w:l.w,h:l.h,harness:l.harness}))})),stage,
    milestoneActive:hold.active,milestoneKind:hold.beat?.kind??null,milestoneDone:beats.every(b=>b.done),
    dotRings:dustField().rings.map(r=>({x:r.x,y:r.y,R:r.R})),animT,ringT});
  window.rewindIdentityWords=sid=>identityWords(sid);
  window.rewindPacing=()=>pacing.audit;
  window.rewindProfile=()=>profile;
  window.rewindPlayback=()=>({position,playing,duration:total,recapAt:pacing.recapAt,
    estimatedPlaybackSeconds:playSeconds,finished:position>=total&&!hold.active&&!videoPart,
    milestoneActive:hold.active,milestoneDuration:hold.duration,
    milestoneElapsed:hold.elapsed,milestoneHeld:hold.hovered,story:storyOpen,map:mapOpen,
    part:videoPart?.kind??null,partT:videoPart?.t??null,partLength:videoPart?.length??null});
  resize();
  // The first layout runs before the embedded fonts finish loading, so the story lane is
  // measured in a fallback face (with bold Haffer headlines it came out 24 px too tall on a
  // 320 px phone). Lay out once more when the fonts are in, as a window resize would.
  document.fonts?.ready.then(()=>{layoutViewport="";resize();});
  if(window.REWIND_EXPORT)window.rewindRenderFrame=frame;
  // #recap goes straight to the card page (tests and the video tooling use it);
  // #story opens the story cards over it.
  if(window.location.hash==="#recap"){seek(total);openFinale();}
  else if(window.location.hash==="#story"){seek(total);openFinale();openStory();}
  else if(window.location.hash==="#map"){seek(total);openFinale();if(mapPlaces.length)openMap("hash");else openStory();}
  // Lift the loading veil once the fonts are in and the first frame is drawn.
  const veil=$("veil");
  // The fade runs on animation frames (not a CSS transition), so it follows the
  // page's own clock and is always finished before anything is compared or recorded.
  const ready=()=>{
    document.body.classList.add("ready");
    // Opened from #story while the page loads: the heading takes focus once it is ready.
    if(storyOpen)$("pack-heading").focus({preventScroll:true});
    if(mapOpen){layoutMap();$("map-title").focus({preventScroll:true});}
    window.rewindReadyAt=performance.now();
    if(!veil)return;
    if(reduced||window.REWIND_EXPORT){veil.hidden=true;return;}
    // The ring and line leave in the first 100 ms, so they never sit over the landing
    // headline while the black lifts.
    const from=performance.now(),inner=veil.querySelector(".veil-inner");
    const start=inner?Number(getComputedStyle(inner).opacity)||0:0;
    if(inner){inner.style.animation="none";inner.style.opacity=String(start);}
    const fade=now=>{const t=now-from,k=clamp(t/250,0,1);veil.style.opacity=String(1-k);
      if(inner)inner.style.opacity=String(start*(1-clamp(t/100,0,1)));
      if(k<1)requestAnimationFrame(fade);else veil.hidden=true;};
    requestAnimationFrame(fade);
  };
  if(window.REWIND_EXPORT)ready();
  else{
    requestAnimationFrame(frame);
    const fonts=document.fonts?.ready||Promise.resolve();
    Promise.race([fonts,new Promise(r=>setTimeout(r,2500))]).then(()=>requestAnimationFrame(()=>requestAnimationFrame(ready)));
  }
})();
