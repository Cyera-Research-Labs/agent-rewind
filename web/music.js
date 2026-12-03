/* Background music. Made live with Web Audio from a few notes written here, so
   there is no audio file, nothing to license and nothing to download. On from the
   first click on Play (browsers allow sound only after a click); the switch in the
   top bar turns it off, and that choice is remembered on this computer only. */
"use strict";

const RewindMusic = (() => {
  const BPM = 84, STEP = 60 / BPM / 2;           // eighth notes
  // Four bars, one chord each: A minor, F, C, G. MIDI note numbers.
  const CHORDS = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]];
  const BASS = [45, 41, 36, 43];
  const ARP = [0, 1, 2, 1, 2, 0, 1, 2];           // which chord note each eighth plays
  const VOLUME = 0.16, KEY = "rewind-music";
  const hz = n => 440 * Math.pow(2, (n - 69) / 12);
  let ctx = null, master = null, echo = null, timer = null, next = 0, step = 0, on = false;
  const listeners = new Set();

  function build() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return false;
    ctx = new Ctx();
    master = ctx.createGain();
    master.gain.value = 0;
    const tone = ctx.createBiquadFilter();
    tone.type = "lowpass"; tone.frequency.value = 2200;
    master.connect(tone).connect(ctx.destination);
    // A soft echo for the plucks, a dotted eighth behind the beat.
    echo = ctx.createDelay(1);
    echo.delayTime.value = STEP * 1.5;
    const back = ctx.createGain();
    back.gain.value = 0.32;
    echo.connect(back).connect(echo);
    back.connect(master);
    return true;
  }

  function voice(type, freq, at, length, level, out, attack = 0.02) {
    const osc = ctx.createOscillator(), amp = ctx.createGain();
    osc.type = type; osc.frequency.value = freq;
    amp.gain.setValueAtTime(0, at);
    amp.gain.linearRampToValueAtTime(level, at + attack);
    amp.gain.exponentialRampToValueAtTime(0.0001, at + length);
    osc.connect(amp).connect(out);
    osc.start(at); osc.stop(at + length + 0.05);
    return osc;
  }

  function play(i, at) {
    const bar = Math.floor(i / 8) % CHORDS.length, beat = i % 8, chord = CHORDS[bar];
    if (beat === 0) {
      const barLength = STEP * 8;
      for (const n of chord) {                    // warm pad: two slightly detuned saws
        const pad = ctx.createBiquadFilter();
        pad.type = "lowpass"; pad.frequency.value = 900; pad.connect(master);
        voice("sawtooth", hz(n), at, barLength, 0.035, pad, 0.6).detune.value = -6;
        voice("sawtooth", hz(n), at, barLength, 0.035, pad, 0.6).detune.value = 6;
      }
      voice("sine", hz(BASS[bar]), at, barLength * 0.9, 0.22, master, 0.08);
    }
    if (beat === 4) voice("sine", hz(BASS[bar] + 12), at, STEP * 3, 0.08, master, 0.04);
    const pluck = ctx.createGain();
    pluck.connect(master); pluck.connect(echo);
    voice("triangle", hz(chord[ARP[beat]] + 12), at, STEP * 1.6, beat % 2 ? 0.05 : 0.08, pluck, 0.005);
  }

  function schedule() {
    while (next < ctx.currentTime + 0.25) { play(step, next); next += STEP; step += 1; }
  }

  function set(value) {
    if (value === on) return;
    if (value && !ctx && !build()) return;
    on = value; wanted = value;
    const now = ctx.currentTime;
    master.gain.cancelScheduledValues(now);
    master.gain.setValueAtTime(master.gain.value, now);
    if (on) {
      ctx.resume();
      master.gain.linearRampToValueAtTime(VOLUME, now + 1.2);
      next = now + 0.05; step = 0;
      clearInterval(timer); timer = setInterval(schedule, 60); schedule();
    } else {
      master.gain.linearRampToValueAtTime(0, now + 0.5);
      clearInterval(timer); timer = null;
    }
    try { localStorage.setItem(KEY, on ? "on" : "off"); } catch (e) { /* private window */ }
    listeners.forEach(fn => fn(on));
  }

  // Quiet while the page is hidden, back when it returns.
  document.addEventListener("visibilitychange", () => {
    if (!ctx || !on) return;
    if (document.hidden) ctx.suspend(); else ctx.resume();
  });

  // Music is on by default from Play My Rewind to the end, unless
  // the person turned it off before on this computer.
  let wanted = true;
  try { wanted = localStorage.getItem(KEY) !== "off"; } catch (e) { /* private window */ }

  return {
    get on() { return on; },
    // Browsers only allow sound after a click, so a remembered "on" waits for one.
    get wanted() { return wanted; },
    toggle() { set(!on); },
    set,
    onChange(fn) { listeners.add(fn); }
  };
})();
