// Microphone -> live transcript, and reply audio playback. Both expose a 0..1 level for the aurora.
//
// Listening tries, in order: 1. Sarvam realtime over /ws/stt (partial transcripts as you speak),
// 2. the browser's own SpeechRecognition (also live), 3. record and send to /voice.

const WORKLET = `class P extends AudioWorkletProcessor{constructor(){super();this.k=sampleRate/16000;this.pos=0;this.buf=new Int16Array(1600);this.n=0;this.last=0}
process(inputs){const c=inputs[0][0];if(!c)return true;
while(this.pos<c.length){const i=Math.floor(this.pos),f=this.pos-i;const a=i?c[i-1]:this.last;const v=a+(c[i]-a)*f;
this.buf[this.n++]=Math.max(-1,Math.min(1,v))*32767;if(this.n===1600){this.port.postMessage(this.buf.slice(0));this.n=0}this.pos+=this.k}
this.pos-=c.length;this.last=c[c.length-1];return true}}registerProcessor("pcm16k",P);`;

let ctx;
let workletReady;
export function audioContext() {
  ctx ||= new (window.AudioContext || window.webkitAudioContext)();
  if (ctx.state === "suspended") ctx.resume();
  return ctx;
}
function loadWorklet(ac) {
  workletReady ||= ac.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" })));
  return workletReady;
}

function meter(ac, node) {
  const an = ac.createAnalyser();
  an.fftSize = 512; an.smoothingTimeConstant = 0.75;
  node.connect(an);
  const data = new Uint8Array(an.fftSize);
  return () => {
    an.getByteTimeDomainData(data);
    let s = 0;
    for (const v of data) s += (v - 128) ** 2;
    return Math.min(1, Math.sqrt(s / data.length) / 34);
  };
}

function wav(chunks) {
  const n = chunks.reduce((a, c) => a + c.byteLength, 0);
  const head = new DataView(new ArrayBuffer(44));
  const str = (o, s) => [...s].forEach((ch, i) => head.setUint8(o + i, ch.charCodeAt(0)));
  str(0, "RIFF"); head.setUint32(4, 36 + n, true); str(8, "WAVEfmt "); head.setUint32(16, 16, true);
  head.setUint16(20, 1, true); head.setUint16(22, 1, true); head.setUint32(24, 16000, true);
  head.setUint32(28, 32000, true); head.setUint16(32, 2, true); head.setUint16(34, 16, true);
  str(36, "data"); head.setUint32(40, n, true);
  return new Blob([head, ...chunks], { type: "audio/wav" });
}

let realtimeDown = false; // one failure is enough: use the fallback for the rest of the visit

/**
 * Start listening. cb: {partial(text), final(text), clip(blob), state(s), end(reason)}
 * Returns {stop(), cancel(), level()}. `stop` finishes the sentence; `cancel` throws it away.
 */
export async function listen(lang, cb) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (realtimeDown && SR) return browserListen(SR, lang, cb);

  const ac = audioContext();
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  await loadWorklet(ac);
  const src = ac.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ac, "pcm16k", { numberOfOutputs: 0 });
  src.connect(node);
  const level = meter(ac, src);
  const chunks = [];
  let ws = null, open = false, over = false, heard = false, handed = null, ending = 0;

  const release = () => {
    over = true; node.port.onmessage = null; src.disconnect(); stream.getTracks().forEach((t) => t.stop());
    clearTimeout(ending);
  };
  const finish = (reason) => { if (!over) { release(); try { ws?.close(); } catch {} cb.end(reason); } };

  node.port.onmessage = ({ data }) => {
    if (over) return;
    chunks.push(data.buffer);
    if (chunks.length > 290) chunks.shift();         // /voice takes clips up to 29 s
    if (open) ws.send(data.buffer);
  };

  if (!realtimeDown) {
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/stt?lang=${lang}`);
    ws.binaryType = "arraybuffer";
    let shown = "";
    const failed = async () => {
      if (over || handed) return;
      realtimeDown = true;
      if (SR && !heard) { release(); handed = await browserListen(SR, lang, cb); }
      else cb.state("record");                       // keep recording; stop() sends the clip
    };
    ws.onmessage = ({ data }) => {
      const m = JSON.parse(data);
      if (over) return;
      if (m.type === "ready") { chunks.slice(0, 30).forEach((c) => ws.send(c)); open = true; cb.state("listening"); }
      else if (m.type === "partial") {
        heard = true;                                // a revised partial restarts from word one: wait until it catches up
        if (m.text.length >= shown.length && m.text !== shown) { shown = m.text; cb.partial(shown); }
      } else if (m.type === "final") {
        shown = "";
        if (m.text) { const text = m.text; finish("final"); cb.final(text); }
      } else if (m.type === "done") finish("silence");
      else if (m.type === "error") { open = false; failed(); }
    };
    ws.onerror = () => { open = false; failed(); };
    ws.onclose = () => { open = false; if (!over && !realtimeDown) finish("closed"); };
  } else cb.state("record");

  return {
    level: () => (handed ? handed.level() : over ? 0 : level()),
    cancel: () => { if (handed) return handed.cancel(); finish("cancel"); },
    stop: () => {
      if (handed) return handed.stop();
      if (over) return;
      if (open) {
        ws.send(JSON.stringify({ type: "stop" })); open = false; cb.state("thinking");
        ending = setTimeout(() => finish("silence"), 7000);
      } else { const clip = chunks.length > 4 ? wav(chunks) : null; finish(clip ? "clip" : "silence"); if (clip) cb.clip(clip); }
    },
  };
}

function browserListen(SR, lang, cb) {
  const rec = new SR();
  rec.lang = lang === "hi" ? "hi-IN" : "en-IN"; rec.interimResults = true; rec.continuous = false;
  let over = false, text = "", last = 0;
  const done = (reason) => { if (!over) { over = true; cb.end(reason); } };
  rec.onresult = (e) => {
    text = [...e.results].map((r) => r[0].transcript).join(" ").trim();
    last = performance.now();
    if (!over && text) cb.partial(text);
    if (!over && e.results[e.results.length - 1].isFinal) { done("final"); cb.final(text); }
  };
  rec.onerror = (e) => done(e.error === "not-allowed" ? "denied" : "silence");
  rec.onend = () => { if (!over) { const t = text; done(t ? "final" : "silence"); if (t) cb.final(t); } };
  rec.onstart = () => cb.state("listening");
  rec.start();
  return { level: () => (performance.now() - last < 350 ? 0.5 : 0.12),
    stop: () => rec.stop(), cancel: () => { done("cancel"); rec.abort(); } };
}

// ---------- speaking ----------
const el = new Audio();
let speakMeter = null;
let current = null;

/** Play a reply. cb: {progress(0..1), start(), end()}. Falls back to the browser's own voice. */
export function speak(url, text, lang, cb) {
  stopSpeaking();
  const me = { done: false, raf: 0, url };
  current = me;
  const end = () => { if (!me.done) { me.done = true; cancelAnimationFrame(me.raf); cb.progress(1); if (current === me) current = null; cb.end(); } };
  me.cancel = () => { me.done = true; cancelAnimationFrame(me.raf); };
  const guess = Math.max(1.6, text.length / 13.5);   // seconds; used while a streamed MP3 has no known length
  const track = () => {
    const d = Number.isFinite(el.duration) && el.duration > 0.5 ? el.duration : guess;
    cb.progress(Math.min(1, el.currentTime / d));
    me.raf = requestAnimationFrame(track);
  };
  const viaBrowser = () => {
    if (me.done) return;
    cancelAnimationFrame(me.raf);
    const synth = window.speechSynthesis;
    if (!synth) { cb.start(); return setTimeout(end, 400); }
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang === "hi" ? "hi-IN" : "en-IN";
    u.voice = synth.getVoices().find((v) => v.lang.startsWith(lang)) || null;
    if (!u.voice) { cb.start(); return setTimeout(end, 400); } // no such voice installed: text only
    u.onstart = cb.start; u.onend = u.onerror = end;
    u.onboundary = (e) => cb.progress(e.charIndex / text.length);
    synth.speak(u);
  };
  const ac = audioContext();
  if (!speakMeter) { const s = ac.createMediaElementSource(el); s.connect(ac.destination); speakMeter = meter(ac, s); }
  el.onplaying = () => { if (!me.done) { cb.start(); cancelAnimationFrame(me.raf); track(); } };
  el.onended = end;
  el.onerror = viaBrowser;
  if (!url) return viaBrowser();
  el.src = url;
  el.play().catch((e) => { if (!me.done && e.name !== "AbortError") (e.name === "NotAllowedError" ? end : viaBrowser)(); });
}
export function stopSpeaking() {
  current?.cancel(); current = null;
  el.onerror = null;
  el.pause();
  window.speechSynthesis?.cancel();
}
export const speakLevel = () => (speakMeter && !el.paused ? speakMeter() : 0);
