const {test} = require("node:test");
const assert = require("node:assert/strict");
const {buildReplayClock: build} = require("../web/clock.js");
const usage = (at, input) => ({at, kind: "usage", model: "example", input, output: 0});
const activity = at => ({at, kind: "activity"});
const session = (id, events, extra = {}) => ({
  id, harness: "claude", start: events[0].at, end: events.at(-1).at, events, coverage: "transcript", ...extra
});
const history = (sessions, links = [], extra = {}) => ({
  sessions, links, start: Math.min(...sessions.map(s => s.start), 0),
  end: Math.max(...sessions.map(s => s.end), 0), ...extra
});
const close = (a, b, epsilon = 1e-7) => assert.ok(Math.abs(a - b) < epsilon, `${a} != ${b}`);

test("sparse year stays short and empty passages are bounded", () => {
  const data = history([session("a", [activity(0), activity(31536000)], {coverage: "timing-only"})]);
  const c = build(data);
  assert.ok(c.estimatedPlaybackSeconds < 16);
  assert.ok(c.story(data.end) - c.story(data.start) < 1);
  assert.equal(c.windows.some(w => w.state === "slow"), false);
  close(c.wall(c.story(15000000)), 15000000, .001);
});

test("a plateau catches up with its baseline after a bounded surge", () => {
  const events = Array.from({length: 13}, (_, i) => usage(i * 60 + 1, i < 4 ? 1000 : 1000000));
  const c = build(history([session("a", events)]));
  assert.equal(c.windows[3].state, "normal");
  assert.equal(c.windows[4].state, "slow");
  assert.equal(c.windows[10].state, "fast");
  assert.ok(c.audit.appliedSpeedRange[0] >= .75);
  assert.ok(c.audit.appliedSpeedRange[1] <= 2);
});

test("A2A surge gets context and space, while a lone send is not a surge", () => {
  const sessions = [session("a", Array.from({length: 11}, (_, i) => activity(i * 60))),
    session("b", [activity(0), activity(600)])];
  const one = [{at: 240, from: "a", to: "b"}];
  const burst = Array.from({length: 18}, (_, i) => ({at: 240 + i, from: "a", to: "b"}));
  const quiet = build(history(sessions, one)), c = build(history(sessions, burst));
  assert.notEqual(quiet.windows[4].state, "slow");
  assert.equal(c.windows[4].state, "slow");
  assert.equal(c.windows[3].state, "normal");
  assert.ok(c.story(270) - c.story(240) > quiet.story(270) - quiet.story(240));
  assert.ok(c.audit.transitions.some(r => r.reasons.includes("sends surge")));
});

test("splitting usage or adding verbose lines does not buy playback time", () => {
  const original = [usage(0, 100), usage(61, 100), usage(122, 1000000), usage(300, 100)];
  const verbose = original.flatMap(e => [
    {...e, input: e.input / 2}, {...e, at: e.at + .01, input: e.input / 2},
    ...Array.from({length: 40}, () => activity(e.at))
  ]);
  // Keep the same retained boundary and native session identity.
  verbose.push(activity(300));
  const a = history([session("a", original)]), b = history([session("a", verbose)]);
  b.end = 300; b.sessions[0].end = 300;
  assert.deepEqual(build(a).points, build(b).points);
});

test("session-total checkpoints do not trigger token bursts or a pause of their own", () => {
  const c = build(history([session("a", [usage(0, 1), usage(60, 100000000), activity(120)],
    {coverage: "session-totals"})]));
  assert.equal(c.windows.some(w => w.usageAvailable), false);
  assert.equal(c.windows.some(w => w.reasons.includes("tokens surge")), false);
  assert.equal(c.milestones.some(m => m.kind === "usage"), false);
});

test("restored coverage and unknown token intervals do not provide zero baselines", () => {
  const c = build(history([session("a", [
    usage(1, 100), usage(61, 100), usage(121, 100000000), usage(181, 100000000), activity(300)
  ])], [], {fullUsageFrom: 120}));
  assert.equal(c.windows[2].state, "fast");
  const unknown = build(history([session("a", [activity(0), usage(300, 100000000), activity(360)])]));
  assert.equal(unknown.windows[5].state, "fast");
});

test("clock is deterministic, invertible and smoothly monotone", () => {
  const data = history([session("a", [usage(0, 1), usage(61, 1), usage(121, 1000000), activity(1000)])]);
  const c = build(data), again = build(data);
  assert.deepEqual(c.points, again.points);
  let previous = -Infinity;
  for (let at = 0; at <= data.end; at += .5) {
    const p = c.story(at);
    assert.ok(p > previous); previous = p;
    close(c.wall(p), at, 1e-5);
  }
  for (const point of c.points.slice(1, -1)) {
    const h = .001;
    const left = (c.story(point.at) - c.story(point.at - h)) / h;
    const right = (c.story(point.at + h) - c.story(point.at)) / h;
    close(left, right, 1e-4);
  }
});

test("budget includes every milestone and never pads a short history", () => {
  const sessions = ["claude", "codex", "pi"].map((harness, i) =>
    session(harness, [usage(i * 60, 100), usage(600, 1000000)], {harness}));
  const data = history(sessions, [], {firstMessage: {at: 600, from: "claude", to: "pi"}, fullUsageFrom: 120});
  const c = build(data);
  assert.equal(c.milestones.length, 5);
  assert.deepEqual(c.milestones.filter(m => m.pause).map(m => m.kind), ["harness", "harness", "coverage", "message"]);
  assert.equal(c.milestones[0].opening, true);
  assert.ok(c.milestones[0].duration >= 3.5 && c.milestones[0].duration <= 6);
  assert.equal(c.milestones.find(m => m.harness === "pi").pause, false);
  assert.ok(c.milestones.every(m => m.p < c.recapAt));
  close(c.estimatedPlaybackSeconds,
    c.duration + c.milestones.reduce((n, m) => n + (m.pause ? m.duration : 0), 0));
  assert.ok(c.estimatedPlaybackSeconds <= 90.01);
  const crowded = build(data, {targetSeconds: 10});
  assert.ok(crowded.audit.overBudgetSeconds > 0);
  assert.equal(crowded.milestones.length, 5);
});

test("empty and single timestamp histories have finite duration and exact endpoints", () => {
  for (const data of [history([]), history([session("a", [usage(100, 100)])], [], {start: 100})]) {
    const c = build(data);
    assert.ok(Number.isFinite(c.duration) && c.duration > 0);
    assert.equal(c.wall(c.duration), data.end);
    assert.ok(c.milestones.every(m => m.p < c.recapAt));
  }
});

test("raw model aliases do not alter the clock", () => {
  const data = history([session("a", [usage(0, 10), usage(61, 1000000), usage(200, 100)])]);
  const aliases = structuredClone(data);
  aliases.sessions[0].events.forEach((e, i) => e.model = `${i ? "eu" : "us"}.same-model`);
  assert.deepEqual(build(data).points, build(aliases).points);
});

test("compression keeps milestones in historical order, including mid-flight offsets", () => {
  const data = history([
    session("a", [activity(0), usage(500, 100), activity(1000)]),
    session("b", [activity(510), activity(1000)], {harness: "codex"}),
    session("c", [activity(530), activity(1000)], {harness: "pi"})
  ], [], {fullUsageFrom: 520, firstMessage: {at: 525, from: "a", to: "b"}});
  const c = build(data);
  assert.deepEqual(c.milestones.map(m => m.at), [0, 510, 520, 525, 530]);
  const message = c.milestones.find(m => m.kind === "message");
  // The message stops mid-flight, halfway along its three-second path.
  close(message.p - c.story(message.at), c.audit.messageFlightSeconds / 2);
  assert.ok(c.story(530) > message.p);
});

test("a long history uses bounded modulation instead of hundreds of isolated scenes", () => {
  const events = Array.from({length: 401}, (_, i) => usage(i * 60, i % 5 ? 100 : 1000000 + i * 5000));
  const c = build(history([session("a", events)]), {windowSeconds: 60});
  assert.ok(c.audit.candidateChanges > 50);
  assert.ok(c.audit.transitions.length <= 2);
  for (const sample of c.speedSamples) assert.ok(sample.speed >= .75 && sample.speed <= 2);
});

test("modulation eases over a second and stays bounded relative to the baseline", () => {
  const data = history([session("a", Array.from({length: 30}, (_, i) =>
    usage(i * 60, i >= 12 && i < 20 ? 1000000 : 1000)))]);
  const c = build(data), plain = build(data, {adaptive: false});
  for (let i = 1; i < c.speedSamples.length; i++) {
    const a=c.speedSamples[i-1],b=c.speedSamples[i];
    assert.ok(Math.abs(b.speed-a.speed)/(b.at-a.at) <= .5+1e-8);
  }
  for (let at = 1; at < data.end; at += 2) {
    const baseDelta=plain.story(at+.1)-plain.story(at);
    const delta=c.story(at+.1)-c.story(at);
    assert.ok(baseDelta/delta >= .75-1e-6 && baseDelta/delta <= 2+1e-6);
  }
  assert.equal(c.audit.agentPulseSeconds, 1.1);
  assert.equal(c.audit.messageFlightSeconds, 3);
});

test("crowded milestone pauses leave three seconds of animation between them", () => {
  const data=history([
    session("a",[activity(0),usage(100,100),activity(1000)]),
    session("b",[activity(101),activity(1000)],{harness:"codex"}),
    session("c",[activity(104),activity(1000)],{harness:"pi"})
  ],[],{fullUsageFrom:102,firstMessage:{at:103,from:"a",to:"b"}});
  const c=build(data);
  for(let i=1;i<c.milestones.length;i++){
    const before=c.milestones[i-1],after=c.milestones[i];
    if(after.at>before.at)assert.ok(after.p-before.p>=3-1e-7,`${before.kind} to ${after.kind}: ${after.p-before.p}`);
  }
  assert.deepEqual(c.milestones.map(m=>m.at),[0,101,102,103,104]);
  assert.equal(c.milestones.length,5);
});

test("long timing-only intervals shorten without specific dates or harness names", () => {
  const sessions=Array.from({length:24},(_,i)=>session(`a${i}`,
    [activity(i*60),activity(i*60+30)],{coverage:"timing-only"}));
  sessions.push(session("counted",[usage(1800,100),usage(1900,100)]));
  // Keep this fixture's playback long enough to exercise repetition compression.
  const options={minutesPerPlaybackSecond:.25};
  const data=history(sessions),c=build(data,options),plain=build(data,{...options,compressRepetition:false});
  assert.ok(c.story(1800)-c.story(0)<.85*(plain.story(1800)-plain.story(0)));
  assert.ok(c.audit.compressedIntervals.length>0);
  for(let i=1;i<c.milestones.length;i++)
    if(c.milestones[i].at>c.milestones[i-1].at)assert.ok(c.milestones[i].p-c.milestones[i-1].p>=3-1e-7);
  assert.equal(c.audit.agentPulseSeconds,plain.audit.agentPulseSeconds);
  assert.equal(c.audit.messageFlightSeconds,plain.audit.messageFlightSeconds);
});

test("repetition compression protects real bursts in a busy history", () => {
  const sessions=[session("a",Array.from({length:161},(_,i)=>usage(i*60,100000))),
    session("b",[activity(0),activity(9600)])];
  const links=Array.from({length:25},(_,i)=>({at:6000+i,from:"a",to:"b"}));
  const options={minutesPerPlaybackSecond:.25};
  const data=history(sessions,links),c=build(data,options),plain=build(data,{...options,compressRepetition:false});
  assert.ok(c.estimatedPlaybackSeconds<plain.estimatedPlaybackSeconds);
  const burst=c.audit.transitions.find(t=>t.reasons.includes("sends surge"));
  assert.ok(burst);
  const at=(burst.from+burst.to)/2;
  assert.ok(c.story(at+.1)-c.story(at)>=plain.story(at+.1)-plain.story(at)-1e-7);
  for(let i=1;i<c.speedSamples.length;i++){
    const a=c.speedSamples[i-1],b=c.speedSamples[i];
    assert.ok(Math.abs(b.speed-a.speed)/(b.at-a.at)<=.5+1e-8);
    assert.ok(b.speed>=.75&&b.speed<=2);
  }
});

test("equal session counts get different runtimes when record detail differs", () => {
  const make = turns => history(Array.from({length: 400}, (_, i) => session(`a${i}`,
    Array.from({length: turns}, (_, j) => usage(i * 86400 + j * 60, 10000)),
    {harness: i < 200 ? "claude" : "codex"})));
  const sparse = build(make(2)), rich = build(make(80));
  assert.ok(sparse.estimatedPlaybackSeconds < 35);
  assert.ok(rich.estimatedPlaybackSeconds > sparse.estimatedPlaybackSeconds * 2);
  assert.ok(sparse.audit.activityBudgetSeconds < rich.audit.activityBudgetSeconds / 20);
  assert.equal(rich.milestones[0].duration, 7);
  assert.ok(sparse.milestones[0].duration < 5.5);
  assert.equal(sparse.audit.agentPulseSeconds, rich.audit.agentPulseSeconds);
  assert.equal(sparse.audit.messageFlightSeconds, rich.audit.messageFlightSeconds);
  assert.deepEqual(sparse.audit.speedBounds, rich.audit.speedBounds);
  for (const c of [sparse, rich])
    for (let i = 1; i < c.milestones.length; i++)
      assert.ok(c.milestones[i].p - c.milestones[i - 1].p >= 3 - 1e-7);
});

test("timing-only records stay compact and token magnitude does not buy time", () => {
  const events = Array.from({length: 120}, (_, i) => usage(i * 60, 100));
  const data = history([session("a", events)]);
  const counted = build(data);
  const timing = build(history([session("a", events.map(e => activity(e.at)))]));
  assert.ok(timing.audit.activityBudgetSeconds < counted.audit.activityBudgetSeconds);
  const large = structuredClone(data);
  large.sessions[0].events.forEach(e => e.input *= 1000000);
  assert.equal(build(large).audit.activityBudgetSeconds, counted.audit.activityBudgetSeconds);
  const duplicate = structuredClone(data);
  duplicate.sessions.push(duplicate.sessions[0]);
  assert.deepEqual(build(duplicate).points, counted.points);
});

test("a detailed year plays slowly enough to follow, within the human-paced budget", () => {
  const data = history(Array.from({length: 300}, (_, i) => session(`a${i}`,
    Array.from({length: 400}, (_, j) => usage(i * 86400 + j * 60, 10000)),
    {harness: i % 3 ? "claude" : "codex"})));
  const c = build(data);
  assert.ok(c.estimatedPlaybackSeconds > 100, String(c.estimatedPlaybackSeconds));
  assert.ok(c.estimatedPlaybackSeconds <= 165.01, String(c.estimatedPlaybackSeconds));
  assert.equal(c.audit.targetSeconds, 165);
  assert.ok(c.milestones.every(m => !m.pause || m.duration >= 4));
});

test("a few dozen agents get a calm floor of moving time, a single agent stays short", () => {
  const few = history(Array.from({length: 38}, (_, i) =>
    session(`a${i}`, [usage(i * 3600, 100), usage(i * 3600 + 600, 100)])));
  const one = history([session("a", [usage(0, 100), usage(600, 100)])]);
  assert.ok(build(few).audit.movingSeconds >= 9, String(build(few).audit.movingSeconds));
  assert.ok(build(one).audit.movingSeconds < 5);
  assert.ok(build(one).estimatedPlaybackSeconds < 20);
});

test("helpers get one beat when they first appear and one when an agent starts a crowd", () => {
  const parent = session("p", [usage(0, 100), usage(5000, 100)]);
  const small = session("q", [usage(10, 100), usage(9000, 100)]);
  const kids = [
    session("q1", [activity(100), activity(200)], {role: "subagent", parent: "q"}),
    ...Array.from({length: 30}, (_, i) =>
      session(`p${i}`, [activity(1000 + i * 10), activity(1100 + i * 10)], {role: "subagent", parent: "p"})),
    session("orphan", [activity(50), activity(60)], {role: "subagent", parent: "missing"})
  ];
  const c = build(history([parent, small, ...kids]));
  const helpers = c.milestones.filter(m => m.kind === "helpers");
  assert.deepEqual(helpers.map(m => [m.parent, m.count, m.swarm, m.at]), [["q", 1, false, 100], ["p", 30, true, 1000]]);
  assert.ok(helpers.every(m => m.duration >= 5.5));
  // The first sub-agent stops the replay to explain it; the crowd's band plays on,
  // so all 30 sub-agents join the agent that started them while it is up.
  assert.equal(helpers[0].pause, true);
  assert.equal(helpers[1].pause, false);
  // They are still joining when the band opens (the replay keeps it up until the cloud is full).
  assert.ok(c.story(1290) > helpers[1].p);
  for (let i = 1; i < c.milestones.length; i++)
    if (c.milestones[i].at > c.milestones[i - 1].at)
      assert.ok(c.milestones[i].p - c.milestones[i - 1].p >= 4 - 1e-7);
  // A first family that is already a crowd gets a single beat.
  const one = build(history([parent, ...kids.slice(1, 31)]));
  assert.deepEqual(one.milestones.filter(m => m.kind === "helpers").map(m => m.count), [30]);
  assert.equal(build(history([parent, small, ...kids]), {helperBeats: false})
    .milestones.some(m => m.kind === "helpers"), false);
});

test("a band that plays on closes before the next band opens", () => {
  const kinds = ["claude", "codex", "pi", "opencode", "gemini", "copilot", "cursor"];
  const sessions = kinds.map((harness, i) => session(harness, [usage(i * 20, 100), usage(140, 100)], {harness}));
  const beats = build(history(sessions)).milestones.filter(m => m.kind === "harness").sort((a, b) => a.p - b.p);
  assert.ok(beats.some(b => !b.pause));
  for (let i = 0; i < beats.length - 1; i++) {
    if (beats[i].pause) continue;
    assert.ok(beats[i + 1].p - beats[i].p >= beats[i].duration + 1 - 1e-6,
      `${beats[i].harness} at ${beats[i].p} runs into ${beats[i + 1].harness} at ${beats[i + 1].p}`);
  }
});
