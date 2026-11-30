// The glow that rises from the bottom while talking. Height follows the voice; colour follows who speaks.
const FRAG = `precision highp float;uniform vec2 r;uniform float t,l,m;
float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float n(vec2 p){return .5+.25*(sin(p.x*1.7+1.3*sin(p.y*1.1+.7))+sin(p.y*1.9+p.x*.6));}
void main(){vec2 p=gl_FragCoord.xy/r;float x=(p.x-.5)*min(r.x/r.y,2.6);
float lift=.16+.34*l;vec3 c=vec3(0.);float a=0.;
for(int i=0;i<3;i++){float k=float(i);
float y=lift*(1.-.24*k)+(.035+.09*l)*sin(x*(2.1+k*.8)+t*(.55+k*.21)+k*2.)+(.05+.06*l)*(n(vec2(x*1.3+k*7.,t*.35))-.5);
float d=p.y-y;float g=d>0.?exp(-d*(8.5-l*3.)):exp(d*(2.4+k));
vec3 u=i==0?vec3(.16,.40,1.):i==1?vec3(.42,.36,1.):vec3(.35,.72,1.);
vec3 b=i==0?vec3(.20,.34,.95):i==1?vec3(.95,.48,.30):vec3(.62,.45,1.);
c+=mix(u,b,m)*g*.42;a+=g*.36;}
float v=smoothstep(1.,.45,p.y);c*=v;a*=v;a=clamp(a*(.75+.4*l),0.,1.);
c+=(h(gl_FragCoord.xy+fract(t))-.5)*.02*a;gl_FragColor=vec4(c*a*1.5,a*.8);}`;

export function aurora(canvas, source) {
  const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false });
  if (!gl) return { start() {}, stop() {} };
  const mk = (type, s) => { const o = gl.createShader(type); gl.shaderSource(o, s); gl.compileShader(o); return o; };
  const prog = gl.createProgram();
  gl.attachShader(prog, mk(gl.VERTEX_SHADER, "attribute vec2 a;void main(){gl_Position=vec4(a,0,1);}"));
  gl.attachShader(prog, mk(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(prog); gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, "a");
  gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const U = Object.fromEntries(["r", "t", "l", "m"].map((k) => [k, gl.getUniformLocation(prog, k)]));
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let raf = 0, l = 0, m = 0, clock = 0, last = 0;
  const size = () => {
    const k = Math.min(devicePixelRatio, 1) * 0.75; // it is all blur: cheap is fine
    canvas.width = innerWidth * k; canvas.height = innerHeight * 0.62 * k;
    gl.viewport(0, 0, canvas.width, canvas.height);
  };
  addEventListener("resize", size); size();
  const frame = (ms) => {
    const dt = Math.min(0.05, (ms - last) / 1000); last = ms;
    const s = source();
    l += (s.level - l) * (s.level > l ? 0.28 : 0.08);
    m += ((s.speaking ? 1 : 0) - m) * 0.06;
    clock += dt * (still ? 0.15 : 0.8 + l * 1.6);
    gl.uniform2f(U.r, canvas.width, canvas.height); gl.uniform1f(U.t, clock);
    gl.uniform1f(U.l, l); gl.uniform1f(U.m, m);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    raf = requestAnimationFrame(frame);
  };
  return { start() { if (!raf) raf = requestAnimationFrame(frame); },
    stop() { cancelAnimationFrame(raf); raf = 0; } };
}
