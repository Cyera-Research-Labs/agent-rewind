/* Pure, local pacing calculation. Historical time is never inferred from playback. */
"use strict";
function buildReplayClock(data, options = {}) {
  const config = {
    // Paced for people watching: about 2.5 to 3 minutes for a detailed year,
    // with long reading holds and slow message flights. 2x stays available.
    targetSeconds: 165, lead: .4, tail: 6, settle: 2.4, beatGapSeconds: 4,
    minutesPerPlaybackSecond: 500, timingOnlyWeight: .1, minimumMovingSeconds: 3,
    movingSecondsPerSession: .3, maximumMinimumMovingSeconds: 14,
    fullDetailMovingSeconds: 60, messageFlightSeconds: 3, agentPulseSeconds: 1.1,
    helperBeats: true, swarmHelpers: 20,
    windowSeconds: data.end - data.start < 7200 ? 60 : 900,
    baselineWindows: 4, normalChange: .5, surgeRatio: 3, changesPerSignal: 2,
    floors: {tokens: 50000, starts: 3, sends: 3},
    adaptive: true, minSpeed: .75, maxSpeed: 2, cruiseSpeed: 1, rampSeconds: 1,
    compressRepetition: true, repeatAfterSeconds: 8, repeatSpeed: 1.6, timingOnlySpeed: 2,
    speedChangePerSecond: .5,
    holdSeconds: {harness: 5, message: 7, coverage: 5.5, helpers: 6.5}, openingSeconds: 7,
    ...options
  };
  if (!(config.minutesPerPlaybackSecond > 0) || !(config.fullDetailMovingSeconds > 0))
    throw new Error("Invalid activity budget options");
  const sessions = [...new Map(data.sessions.map(s => [s.id, s])).values()]
    .sort((a, b) => a.start - b.start || a.id.localeCompare(b.id));
  const links = data.links || [];
  // Count observed minute buckets per agent, never the gaps between observations.
  // Usage and explicit sends can change the visible story. Timing-only records
  // receive less weight; their missing usage is still unavailable, not zero.
  const observations = new Map(sessions.map(s => [s.id, new Map()]));
  const observe = (id, at, detailed) => {
    const minutes = observations.get(id);
    if (!minutes) return;
    const minute = Math.floor(at / 60);
    minutes.set(minute, minutes.get(minute) || detailed);
  };
  for (const s of sessions)
    for (const e of s.events) observe(s.id, e.at, e.kind === "usage");
  for (const link of links) {
    observe(link.from, link.at, true);
    observe(link.to, link.at, true);
  }
  let evidence = 0;
  for (const minutes of observations.values())
    for (const detailed of minutes.values()) evidence += detailed ? 1 : config.timingOnlyWeight;
  const activityBudgetSeconds = evidence / config.minutesPerPlaybackSecond;
  const detailScale = Math.max(0, Math.min(1, activityBudgetSeconds / config.fullDetailMovingSeconds));
  // Sparse histories get a shorter cut, but every band keeps time to read.
  if (options.openingSeconds === undefined) config.openingSeconds = 5 + 2 * detailScale;
  if (options.tail === undefined) config.tail = 4 + 2 * detailScale;
  if (options.holdSeconds === undefined)
    config.holdSeconds = {harness: 4 + detailScale, message: 6 + detailScale,
      coverage: 4.5 + detailScale, helpers: 5.5 + detailScale};
  // A floor that grows with the number of agents, so a few dozen sessions do
  // not flash past. It never approaches the time a detailed history gets.
  const movingFloor = Math.min(config.maximumMinimumMovingSeconds,
    config.minimumMovingSeconds + config.movingSecondsPerSession * sessions.length);
  const start = sessions.length ? Math.min(data.start, sessions[0].start) : 0;
  const end = sessions.length ? Math.max(start, data.end) : start;
  const fullFrom = Number.isFinite(data.fullUsageFrom) ? data.fullUsageFrom : null;
  const milestones = [], seen = new Set();
  for (const s of sessions) {
    if (seen.has(s.harness)) continue;
    // Open on the earliest retained agent, then stop once more for a new harness.
    milestones.push({kind: "harness", at: s.start, offset: seen.size ? .4 : 0, harness: s.harness,
      targets: [s.id], opening: !seen.size, pause: seen.size < 2});
    seen.add(s.harness);
  }
  if (data.firstMessage && Number.isFinite(data.firstMessage.at))
    milestones.push({kind: "message", at: data.firstMessage.at, offset: config.messageFlightSeconds / 2,
      targets: [data.firstMessage.from, data.firstMessage.to].filter(id => sessions.some(s => s.id === id))});
  if (fullFrom !== null && sessions.length)
    milestones.push({kind: "coverage", at: fullFrom, offset: 0, targets: []});
  // Helpers: the first time an agent starts subagents, and the first time one
  // agent starts a crowd of them. Each is one story beat, not a jump in counts.
  if (config.helperBeats) {
    const known = new Set(sessions.map(s => s.id)), families = new Map();
    for (const s of sessions) {
      if (s.role !== "subagent" || !known.has(s.parent) || s.parent === s.id) continue;
      if (!families.has(s.parent)) families.set(s.parent, []);
      families.get(s.parent).push(s);
    }
    const ordered = [...families].map(([parent, kids]) => ({parent, count: kids.length,
      at: Math.min(...kids.map(k => k.start))})).sort((a, b) => a.at - b.at || a.parent.localeCompare(b.parent));
    const firstFamily = ordered[0];
    const swarm = ordered.find(f => f.count >= config.swarmHelpers);
    for (const family of [firstFamily, swarm]) {
      if (!family || milestones.some(m => m.kind === "helpers" && m.parent === family.parent)) continue;
      // A crowd's band plays on while it is read, so the sub-agents visibly join
      // the agent that started them during the band, never after it closes.
      const swarm = family.count >= config.swarmHelpers;
      milestones.push({kind: "helpers", at: family.at, offset: .5, parent: family.parent,
        count: family.count, swarm, targets: [family.parent], ...(swarm ? {pause: false} : {})});
    }
  }
  for (const m of milestones) {
    m.duration = m.opening ? config.openingSeconds : config.holdSeconds[m.kind];
    if (m.pause === undefined) m.pause = true;
  }
  const holdSeconds = milestones.reduce((n, m) => n + (m.pause ? m.duration : 0), 0);
  const size = config.windowSeconds;
  if (!(size > 0) || !(config.targetSeconds > 0)) throw new Error("Invalid pacing options");
  const origin = Math.floor(start / size) * size;
  const count = Math.max(1, Math.floor((end - origin) / size) + 1);
  const windows = Array.from({length: count}, (_, i) => ({
    from: Math.max(start, origin + i * size), to: Math.min(end, origin + (i + 1) * size),
    tokens: 0, starts: 0, sends: 0, usageAvailable: false, observed: false,
    state: "fast", reasons: []
  }));
  const bucket = at => windows[Math.max(0, Math.min(count - 1, Math.floor((at - origin) / size)))];
  for (const s of sessions) {
    bucket(s.start).starts++;
    for (const e of s.events) {
      const w = bucket(e.at);
      w.observed = true;
      if (e.kind === "usage" && s.coverage !== "session-totals") {
        w.tokens += (e.input || 0) + (e.output || 0) + (e.cacheRead || 0) + (e.cacheWrite || 0);
        w.usageAvailable = true;
      }
    }
  }
  for (const l of links) { const w = bucket(l.at); w.sends++; w.observed = true; }
  const candidates = [];
  for (let i = 0; i < windows.length; i++) {
    const w = windows[i];
    for (const key of ["tokens", "starts", "sends"]) {
      if (key === "tokens" && (!w.usageAvailable ||
          (fullFrom !== null && w.from < fullFrom && w.to >= fullFrom))) continue;
      const previous = windows.slice(Math.max(0, i - config.baselineWindows), i).filter(p =>
        key !== "tokens" || (p.usageAvailable &&
          (fullFrom === null || (p.from >= fullFrom) === (w.from >= fullFrom)) &&
          !(fullFrom !== null && p.from < fullFrom && p.to >= fullFrom)));
      if (!previous.length) continue;
      const baseline = previous.reduce((n, p) => n + p[key], 0) / previous.length;
      const delta = w[key] - baseline;
      if (Math.abs(delta) < config.floors[key]) continue;
      if (delta > 0 && w[key] >= config.surgeRatio * baseline) {
        candidates.push({i, key, delta, state: "slow", reason: `${key} surge`});
      } else if (Math.abs(delta) >= baseline * config.normalChange) {
        candidates.push({i, key, delta, state: "normal", reason: `${key} ${delta > 0 ? "rising" : "falling"}`});
      }
    }
  }
  // A long history can contain hundreds of local surges. Give the strongest
  // distinct changes actual screen time instead of making every change a flash.
  for (const key of ["tokens", "starts", "sends"]) {
    const selected = [];
    const ranked = candidates.filter(c => c.key === key)
      .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta) || a.i - b.i);
    for (const c of ranked) {
      if (selected.some(i => Math.abs(i - c.i) <= config.baselineWindows)) continue;
      const w = windows[c.i];
      if (w.state !== "slow") w.state = c.state;
      w.reasons.push(c.reason); selected.push(c.i);
      if (selected.length >= config.changesPerSignal) break;
    }
  }
  // Keep one preceding window as context, without moving any recorded event.
  for (let i = windows.length - 1; i > 0; i--) {
    if (windows[i].state === "slow" && windows[i - 1].state === "fast" && windows[i - 1].observed) {
      windows[i - 1].state = "normal"; windows[i - 1].reasons.push("build-up");
    }
  }
  // Restore the event-based elastic clock. Coalesce observations within a second
  // so duplicated/streaming log lines cannot add extra weight at the same instant.
  const anchors = new Map([[start, 0], [end, 0]]);
  const add = (at, weight) => {
    at = Math.max(start, Math.min(end, at));
    anchors.set(at, (anchors.get(at) || 0) + weight);
  };
  const observedSeconds = new Set();
  for (const s of sessions) {
    for (const e of s.events) observedSeconds.add(Math.max(start, Math.min(end, Math.floor(e.at))));
    add(s.start, 1.6); add(s.end, .8);
  }
  for (const at of observedSeconds) add(at, .03);
  for (const l of links) add(l.at, 1.4);
  for (const m of milestones) add(m.at, 0);
  const basePoints = [...anchors].sort((a, b) => a[0] - b[0]).map(([at, weight]) => ({at, weight, p: 0}));
  let weight = 0;
  for (let i = 1; i < basePoints.length; i++) {
    const point = basePoints[i];
    point.step = .2 * Math.log1p(point.at - basePoints[i - 1].at) + Math.min(3, point.weight);
    weight += point.step;
  }
  const fixed = config.lead + config.tail + config.settle + holdSeconds;
  const available = Math.max(.1, config.targetSeconds - fixed - .01);
  // Record detail determines the allowance. A large number of sparse sessions
  // must not approach the runtime of a history with sustained recorded activity.
  const natural = Math.min(available, Math.max(movingFloor, activityBudgetSeconds));
  let basePosition = 0;
  for (let i = 1; i < basePoints.length; i++) {
    const point = basePoints[i], gap = point.at - basePoints[i - 1].at;
    let seconds = weight ? point.step / weight * natural : 0;
    if (gap > size * 4) seconds = Math.min(.75, seconds);
    basePosition += Math.max(1e-8, seconds);
    point.p = basePosition;
  }
  // Leave actual animation between reading stops. Stretch only a crowded
  // historical interval, preserving the records and all later event ordering.
  const landmarkTimes = [...new Set(milestones.map(m => Math.max(start, Math.min(end, m.at))))].sort((a,b)=>a-b);
  // The modulation only slows cruise speed; this also covers adaptive:false.
  const protectionSpeed = Math.max(1, Math.min(config.maxSpeed, Math.max(config.minSpeed, config.cruiseSpeed)));
  for (let i = 0; i < landmarkTimes.length - 1; i++) {
    const at = landmarkTimes[i], next = landmarkTimes[i + 1];
    const from = basePoints.findIndex(p => p.at === at), to = basePoints.findIndex(p => p.at === next);
    const latestOffset = Math.max(...milestones.filter(m => m.at === at).map(m => m.offset));
    const nextOffset = Math.min(...milestones.filter(m => m.at === next).map(m => m.offset));
    // A band that plays on while it is read must close, with a second to spare,
    // before the next band opens, so bands never chain back to back.
    const rolling = Math.max(0, ...milestones.filter(m => m.at === at && !m.pause).map(m => m.duration + 1));
    const needed = Math.max(latestOffset + .15, config.beatGapSeconds + latestOffset - nextOffset,
      rolling + latestOffset - nextOffset) * protectionSpeed;
    const length = basePoints[to].p - basePoints[from].p;
    if (length >= needed) continue;
    const extra = needed - length, startPosition = basePoints[from].p;
    for (let j = from + 1; j < basePoints.length; j++)
      basePoints[j].p += j <= to ? extra * (basePoints[j].p - startPosition) / length : extra;
  }
  basePosition = basePoints.at(-1).p;
  const baseline = replayTimeMap(basePoints);
  const highlights = windows.filter(w => w.state === "slow").map(w => ({
    from: w.from, to: w.to, start: baseline.forward(w.from), end: baseline.forward(w.to), reasons: w.reasons
  }));
  // Long intervals between milestones can repeat the same visual pattern.
  // Accelerate their interior, keeping room at each end and around real surges.
  const usageTimes = sessions.flatMap(s=>s.events.filter(e=>e.kind==="usage").map(e=>e.at));
  const repeatTimes = [...new Set([start, ...landmarkTimes, end])].sort((a,b)=>a-b);
  const repeated = [];
  if(config.compressRepetition)for(let i=1;i<repeatTimes.length;i++){
    const from=repeatTimes[i-1],to=repeatTimes[i],a=baseline.forward(from),b=baseline.forward(to);
    const hasUsage=usageTimes.some(at=>at>from&&at<to);
    const hasSends=links.some(l=>l.at>from&&l.at<to);
    const speed=Math.min(config.maxSpeed,hasUsage||hasSends?config.repeatSpeed:config.timingOnlySpeed);
    const fromOffset=Math.max(0,...milestones.filter(m=>m.at===from).map(m=>m.offset));
    const toOffset=Math.min(0,...milestones.filter(m=>m.at===to).map(m=>m.offset));
    if(b-a<config.repeatAfterSeconds||(b-a)/speed+toOffset-fromOffset<config.beatGapSeconds)continue;
    repeated.push({from,to,start:a+1.5,end:b-1.5,speed,
      reason:hasUsage||hasSends?"extended activity between milestones":"timing-only activity between milestones"});
  }
  const smooth = x => { x = Math.max(0, Math.min(1, x)); return x*x*(3-2*x); };
  const windowBlend = (p, from, to) => smooth((p-from+config.rampSeconds)/config.rampSeconds) *
    smooth((to+config.rampSeconds-p)/config.rampSeconds);
  function speedAt(p) {
    if (!config.adaptive) return 1;
    let speed = config.cruiseSpeed;
    for(const r of repeated){
      const blend=smooth((p-r.start)/config.rampSeconds)*smooth((r.end-p)/config.rampSeconds);
      speed=Math.max(speed,config.cruiseSpeed+(r.speed-config.cruiseSpeed)*blend);
    }
    for (const h of highlights) {
      // A little room before the onset; the actual burst flows at normal speed.
      const lead=windowBlend(p,h.start-1,h.start-1),burst=windowBlend(p,h.start,h.end);
      if(lead>0)speed=Math.min(speed,config.cruiseSpeed+(.85-config.cruiseSpeed)*lead);
      if(burst>0)speed=Math.min(speed,config.cruiseSpeed+(1-config.cruiseSpeed)*burst);
    }
    return Math.max(config.minSpeed, Math.min(config.maxSpeed, speed));
  }
  // Integrate the gently varying multiplier in baseline playback seconds.
  // No normalization afterwards: that would undo the speed bounds to hit a target.
  const steps = Math.max(1, Math.ceil(basePosition / .02));
  const speedSamples = [{at: 0, p: config.lead, speed: speedAt(0)}];
  for (let i = 1; i <= steps && basePosition; i++) {
    const at = basePosition * i / steps;
    speedSamples.push({at,speed:speedAt(at),p:0});
  }
  // Look ahead as well as back: approach protected bursts smoothly instead of
  // overshooting them, and never jump instantly into or out of fast-forward.
  for(let i=1;i<speedSamples.length;i++){
    const a=speedSamples[i-1],b=speedSamples[i];
    b.speed=Math.min(b.speed,a.speed+config.speedChangePerSecond*(b.at-a.at));
  }
  for(let i=speedSamples.length-2;i>=0;i--){
    const a=speedSamples[i],b=speedSamples[i+1];
    a.speed=Math.min(a.speed,b.speed+config.speedChangePerSecond*(b.at-a.at));
  }
  for(let i=1;i<speedSamples.length;i++){
    const a=speedSamples[i-1],b=speedSamples[i];
    b.p=a.p+(b.at-a.at)*(1/a.speed+1/b.speed)/2;
  }
  const warp = replayTimeMap(speedSamples);
  const story = at => warp.forward(baseline.forward(at));
  const wall = p => baseline.inverse(warp.inverse(p));
  const points = basePoints.map(point => ({at:point.at,p:story(point.at)}));
  const position = points.at(-1).p;
  for (const m of milestones) m.p = story(m.at) + m.offset;
  milestones.sort((a, b) => a.p - b.p);
  const recapAt = Math.max(position + config.settle, ...milestones.map(m => m.p + .1));
  const duration = Math.ceil((recapAt + config.tail) * 100) / 100;
  const estimatedPlaybackSeconds = duration + holdSeconds;
  const audit = {
    targetSeconds: config.targetSeconds, estimatedPlaybackSeconds, holdSeconds,
    activityBudgetSeconds, detailScale,
    overBudgetSeconds: Math.max(0, Math.round((estimatedPlaybackSeconds - config.targetSeconds) * 100) / 100),
    candidateChanges: candidates.length, windowSeconds: size,
    baselineMovingSeconds: basePosition, movingSeconds: position-config.lead,
    speedBounds: [config.minSpeed, config.maxSpeed],
    appliedSpeedRange: [Math.min(...speedSamples.map(s=>s.speed)),Math.max(...speedSamples.map(s=>s.speed))],
    rampSeconds: config.rampSeconds, agentPulseSeconds: config.agentPulseSeconds,
    messageFlightSeconds: config.messageFlightSeconds,
    minimumBeatGapSeconds: config.beatGapSeconds,
    compressedIntervals: repeated.map(r=>({from:r.from,to:r.to,position:story(r.from),
      seconds:story(r.to)-story(r.from),baselineSeconds:baseline.forward(r.to)-baseline.forward(r.from),
      maximumSpeed:r.speed,reason:r.reason})),
    milestones: milestones.map(m=>({kind:m.kind,harness:m.harness,at:m.at,position:m.p,duration:m.duration,pause:m.pause,
      ...(m.kind==="helpers"?{count:m.count,swarm:m.swarm}:{})})),
    transitions: highlights.map(h => ({from:h.from,to:h.to,position:story(h.from),
      seconds:story(h.to)-story(h.from),state:"burst",reasons:h.reasons}))
  };
  return {story, wall, points, windows, milestones, duration, recapAt, baseline,
    speedSamples, estimatedPlaybackSeconds, audit};
}

// Monotone cubic maps preserve exact anchors and ease the rate between them.
function replayTimeMap(points) {
  const slopes = points.slice(1).map((p,i)=>(p.p-points[i].p)/(p.at-points[i].at));
  const tangents = points.map((_,i)=> {
    if (!i) return slopes[0] || 0;
    if (i === points.length-1) return slopes[i-1] || 0;
    const a=slopes[i-1],b=slopes[i]; return 2*a*b/(a+b);
  });
  const interval = (value,key) => {
    let lo=0,hi=points.length-1;
    while(hi-lo>1){const mid=(lo+hi)>>1;if(points[mid][key]<=value)lo=mid;else hi=mid;}
    return lo;
  };
  function curve(i,t) {
    const a=points[i],b=points[i+1],h=b.at-a.at;
    return (2*t*t*t-3*t*t+1)*a.p+(t*t*t-2*t*t+t)*h*tangents[i]+
      (-2*t*t*t+3*t*t)*b.p+(t*t*t-t*t)*h*tangents[i+1];
  }
  return {
    forward(value) {
      if(value<=points[0].at||points.length===1)return points[0].p;
      if(value>=points.at(-1).at)return points.at(-1).p;
      const i=interval(value,"at");return curve(i,(value-points[i].at)/(points[i+1].at-points[i].at));
    },
    inverse(value) {
      if(value<=points[0].p||points.length===1)return points[0].at;
      if(value>=points.at(-1).p)return points.at(-1).at;
      const i=interval(value,"p");let lo=0,hi=1;
      for(let n=0;n<40;n++){const mid=(lo+hi)/2;if(curve(i,mid)<value)lo=mid;else hi=mid;}
      return points[i].at+(lo+hi)/2*(points[i+1].at-points[i].at);
    }
  };
}
if (typeof module !== "undefined" && module.exports) module.exports = {buildReplayClock};
