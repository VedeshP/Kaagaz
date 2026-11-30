import { apply, getLang, linkStudio, onLang, setLang, t } from "/assets/i18n.js";

const $ = (id) => document.getElementById(id);
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------- language ----------
const label = () => { $("lang").textContent = getLang() === "hi" ? "EN" : "हिं"; };
apply(); label(); linkStudio();
$("lang").onclick = () => setLang(getLang() === "hi" ? "en" : "hi");
onLang(() => { label(); liveLabel(); });

// ---------- silk waves ----------
const FRAG = `precision highp float;uniform vec2 r;uniform float t;
float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float n(vec2 p){return .5+.25*(sin(p.x*1.7+1.3*sin(p.y*1.1+.7))+sin(p.y*1.9+p.x*.6));}
float fold(vec2 p,float y,float up,float down){float d=p.y-y;return d>0.?exp(-d*up):exp(d*down);}
void main(){vec2 p=gl_FragCoord.xy/r;float x=p.x*max(r.x/r.y,.9);
float w=n(vec2(x*.8-t*.05,t*.04))*.12;
float a=.30+.13*sin(x*1.9-1.1+t*.16)+w;
float b=.42-.16*sin(x*1.5+.5+t*.11)+w*.6;
float c=.22+.08*sin(x*2.6+2.+t*.2)-w*.5;
float d=.52-.2*smoothstep(0.,1.9,x)+.05*sin(x*3.1+t*.14);
vec3 col=vec3(.018,.01,.006);
col+=vec3(.50,.17,.06)*fold(p,b,3.6,7.)*(.55+.45*smoothstep(-.1,1.5,x));
col+=vec3(.78,.40,.25)*fold(p,a,5.2,15.)*.62;
col+=vec3(.80,.74,.70)*fold(p,d,10.,26.)*.34*smoothstep(1.9,.5,x)*smoothstep(-.1,.5,x);
col+=vec3(.85,.70,.60)*fold(p,c+.05,13.,44.)*.42*smoothstep(-.2,.7,x);
float s=n(vec2(x*2.2-p.y*9.+w*30.,p.y*3.+t*.05));col*=.86+.24*s;
col*=mix(1.,.12,smoothstep(.55,.98,p.y));col*=mix(.2,1.,smoothstep(-.08,.26,p.y));
col=col/(1.+col*.32);col+=(h(gl_FragCoord.xy+fract(t))-.5)*.032;
gl_FragColor=vec4(col,1.);}`;

function silk(canvas) {
  const gl = canvas.getContext("webgl", { antialias: false, powerPreference: "low-power" });
  if (!gl) return; // the CSS gradient stays
  const make = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const prog = gl.createProgram();
  gl.attachShader(prog, make(gl.VERTEX_SHADER, "attribute vec2 a;void main(){gl_Position=vec4(a,0,1);}"));
  gl.attachShader(prog, make(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return;
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.bindAttribLocation(prog, 0, "a");
  gl.vertexAttribPointer(gl.getAttribLocation(prog, "a"), 2, gl.FLOAT, false, 0, 0);
  const ur = gl.getUniformLocation(prog, "r"), ut = gl.getUniformLocation(prog, "t");
  let visible = true, raf = 0;
  const draw = (ms) => {
    gl.uniform2f(ur, canvas.width, canvas.height); gl.uniform1f(ut, 14 + ms / 1000);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
  const loop = (ms) => { draw(ms); raf = visible && !still ? requestAnimationFrame(loop) : 0; };
  const size = () => {
    const k = Math.min(devicePixelRatio, 1) * 0.65; // soft gradients: full resolution is wasted GPU time
    canvas.width = Math.round(canvas.clientWidth * k); canvas.height = Math.round(canvas.clientHeight * k);
    gl.viewport(0, 0, canvas.width, canvas.height); draw(performance.now());
  };
  new ResizeObserver(size).observe(canvas);
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(loop); }).observe(canvas);
}
silk($("silk"));

// ---------- name match dial: the real score the rules engine gives these two names ----------
const SCORE = 87.5;
const ruler = $("ruler"), score = $("score");
const setScore = (v) => { score.textContent = v.toFixed(1); ruler.style.setProperty("--at", v + "%"); };
if (still) setScore(SCORE);
else {
  const start = performance.now() + 500;
  const tick = (ms) => {
    const k = Math.min(Math.max((ms - start) / 1600, 0), 1);
    setScore(SCORE * (1 - Math.pow(1 - k, 4)));
    if (k < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

// ---------- live MCP status ----------
let live = null;
function liveLabel() {
  if (!live) return;
  $("live").hidden = false;
  $("live-n").textContent = t(`${live.tool_count} AI tools चालू`, `${live.tool_count} AI tools live`);
  $("live-t").textContent = live.services.map((s) => t(s.name_hi, s.name_en)).slice(0, 2).join(", ")
    + (live.services.length > 2 ? ` +${live.services.length - 2}` : "");
}
async function poll() {
  if (!document.hidden) try { live = await (await fetch("/live-services")).json(); liveLabel(); } catch {}
  setTimeout(poll, 6000);
}
poll();

// ---------- the spoken advice ----------
const audio = new Audio();
$("say").onclick = async () => {
  if (!audio.paused) return audio.pause();
  const r = await fetch("/tts", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: $("fix").textContent, lang: getLang() }) }).catch(() => null);
  if (r?.ok) { audio.src = URL.createObjectURL(await r.blob()); audio.play(); }
  else if (window.speechSynthesis) {
    const u = new SpeechSynthesisUtterance($("fix").textContent);
    u.lang = getLang() === "hi" ? "hi-IN" : "en-IN"; speechSynthesis.speak(u);
  }
};
audio.onplay = () => $("say").classList.add("on");
audio.onpause = audio.onended = () => $("say").classList.remove("on");
