// Soft moving light behind the carousel (WebGL). Tinted by the playing album's cover.
// Drawn at half resolution and ~30 fps so it stays light on a Fire TV stick.
(function () {
  const canvas = document.getElementById('bg');
  const gl = canvas.getContext('webgl', { antialias: false, alpha: false, powerPreference: 'low-power' });
  const tint = { cur: [0.95, 0.65, 0.25], want: [0.95, 0.65, 0.25] };
  window.JukeboxBG = { setTint(rgb) { tint.want = rgb.map((v) => v / 255); }, pulse: 0 };
  if (!gl) { canvas.style.background = 'radial-gradient(ellipse 70% 55% at 50% 42%, #1E2230, #0B0C10 70%)'; return; }
  const vs = 'attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}';
  const fs = `precision mediump float;
uniform vec2 r;uniform float t;uniform vec3 c;uniform float k;
float n(vec2 p){return sin(p.x)*sin(p.y);}
void main(){
  vec2 uv=(gl_FragCoord.xy-.5*r)/r.y;
  float a=0.;
  for(int i=0;i<4;i++){float f=float(i)+1.;
    vec2 q=uv*f*1.3+vec2(t*.05*f,-t*.04*f);
    a+=n(q*2.+n(q*1.7+t*.1))*.5/f;}
  float glow=exp(-3.2*length(uv*vec2(.9,1.6)-vec2(0.,.12)));
  vec3 base=vec3(.043,.047,.063);
  vec3 col=base+c*(.10+.07*a+.05*k)*glow+c*.025*a;
  gl_FragColor=vec4(col,1.);
}`;
  function sh(type, src) { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; }
  const pr = gl.createProgram();
  gl.attachShader(pr, sh(gl.VERTEX_SHADER, vs)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(pr); gl.useProgram(pr);
  const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(pr, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const uR = gl.getUniformLocation(pr, 'r'), uT = gl.getUniformLocation(pr, 't'), uC = gl.getUniformLocation(pr, 'c'), uK = gl.getUniformLocation(pr, 'k');
  function size() { canvas.width = Math.round(innerWidth / 2); canvas.height = Math.round(innerHeight / 2); gl.viewport(0, 0, canvas.width, canvas.height); }
  addEventListener('resize', size); size();
  let last = 0;
  const t0 = performance.now();
  function frame(now) {
    requestAnimationFrame(frame);
    if (now - last < 33) return;
    last = now;
    for (let i = 0; i < 3; i++) tint.cur[i] += (tint.want[i] - tint.cur[i]) * 0.03;
    window.JukeboxBG.pulse *= 0.95;
    gl.uniform2f(uR, canvas.width, canvas.height);
    gl.uniform1f(uT, (now - t0) / 1000);
    gl.uniform3fv(uC, tint.cur);
    gl.uniform1f(uK, window.JukeboxBG.pulse);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  requestAnimationFrame(frame);
})();
