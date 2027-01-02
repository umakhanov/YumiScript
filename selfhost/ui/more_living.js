// Living backgrounds of a page (ui.backdrop): silk, orb, stars, particles, grid, grain.  Supplied by the toolchain, sent only with a page that has one of them.
// A canvas is drawn only while it is in sight, with fewer pixels and fewer pictures a second when a device is slow, and once only for a person who asked for less movement.
"use strict";
(() => {
  // what this device can: the share of the pixels and how many pictures are left out; one background learns it for all
  const able = { share: 1, skip: 0, wait: 150, rose: 0 };
  const calm = matchMedia("(prefers-reduced-motion:reduce)").matches, known = new WeakSet();
  const rgb = (c) => { const h = c.length === 4 ? c.replace(/[0-9a-f]/gi, "$&$&") : c; return [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255); };
  const NOISE = `float h(vec3 p){p=fract(p*.3183+.1);p*=17.;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float n(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(h(i),h(i+vec3(1,0,0)),f.x),mix(h(i+vec3(0,1,0)),h(i+vec3(1,1,0)),f.x),f.y),mix(mix(h(i+vec3(0,0,1)),h(i+vec3(1,0,1)),f.x),mix(h(i+vec3(0,1,1)),h(i+vec3(1,1,1)),f.x),f.y),f.z);}
`;
  const HEAD = "precision highp float;uniform vec2 r,m;uniform float t,k;uniform vec3 a,b,c;\n" + NOISE;
  // folded light: noise that is bent by noise
  const SILK = HEAD + `void main(){vec2 u=(gl_FragCoord.xy-.5*r)/min(r.x,r.y);u+=m*.06;float s=t*.12;vec3 p=vec3(u*1.25,s);
float q=n(p*1.6+vec3(0,0,s)),w=n(p*2.1+vec3(q*2.6,q*1.4,s*1.3)),v=n(vec3(u.x*1.1+w*1.9,u.y*2.4-q*1.2,s*.8+w));
float f=pow(.5+.5*sin(v*9.+u.x*2.+w*4.),3.);vec3 o=mix(a,b,smoothstep(.2,.8,w));o=mix(o,c,smoothstep(.45,.95,v));
o*=.10+1.05*f*smoothstep(.15,.9,v+.25*q);o+=c*pow(f,8.)*.28;float e=k*o.r+k*o.g+k*o.b;gl_FragColor=vec4(o*k,clamp(e,0.,1.));}`;
  // a body in space that breathes: a ball whose skin is moved by noise, lit from two sides, with a rim of light.  A ray that passes the skin by less than a point still takes a share
  // of its colour (`j`), so the outline is smooth at every density of the screen
  const ORB = HEAD + `float d(vec3 p){float s=t*.35;return length(p)-1.-.20*(n(p*1.7+vec3(0,s,s*.6))-.5)-.05*sin(p.y*5.+s*2.+3.*n(p*1.2+s));}
void main(){vec2 u=(gl_FragCoord.xy-.5*r)/min(r.x,r.y)*2.7;float ul=length(u);if(ul>1.35){gl_FragColor=vec4(0);return;}
vec3 o=vec3(0,0,3.4),w=normalize(vec3(u,-3.));float px=3.1/min(r.x,r.y),mid=-dot(o,w),half_=sqrt(max(mid*mid-10.1,0.)),z=mid-half_,far=mid+half_+.25,g=9.,at=z;
for(int i=0;i<64;i++){float x=d(o+w*z);if(x<g){g=x;at=z+x*.9;}if(x<.0015||z>far)break;z+=max(x*.75,.003);}
float cov=1.-smoothstep(.0015,.0015+1.6*px,g);vec3 q=vec3(0),s=vec3(0);float al=0.;
if(cov>0.){vec3 p=o+w*at;vec2 e=vec2(.012,0);vec3 v=normalize(vec3(d(p+e.xyy)-d(p-e.xyy),d(p+e.yxy)-d(p-e.yxy),d(p+e.yyx)-d(p-e.yyx)));
vec3 l=normalize(vec3(-.6+m.x,.8+m.y,.7)),y=normalize(vec3(.9,-.5,.25));float f=pow(1.-max(dot(v,-w),0.),2.6),i=max(dot(v,l),0.),j=max(dot(v,y),0.);
float bands=.5+.5*sin(6.*n(p*1.3+t*.1)+v.y*4.+f*5.);vec3 sk=mix(a,b,bands);s=sk*(.05+.55*i*i)+c*.75*j*j+mix(b,c,bands)*f*1.5+vec3(1)*pow(max(dot(reflect(w,v),l),0.),42.)*.75;s=min(s,1.);}
float ed=smoothstep(.03,.0,g),ha=exp(-max(g,0.)*3.4)*.42*smoothstep(1.34,.95,ul);q=mix(b,c,.5)*ed*.9+mix(b,a,.5+.5*u.y/2.7)*ha;al=max(ed,ha);
q=mix(q,s,cov);al=mix(al,1.,cov);gl_FragColor=vec4(q*k,al*min(k,1.));}`;

  // ui.paint: every layer adds a light of its colour; the numbers were checked where the page was written
  const LAYERS = {
    fog: "n(vec3(u*S*1.5+2.*n(vec3(u*S,T*.13)),T*.2));v=smoothstep(.4,.9,v)", waves: "pow(.5+.5*sin(u.y*S*7.+sin(u.x*S*2.+T*.6)*1.6+n(vec3(u*S,T*.2))*3.+T*.4),5.)",
    rays: "atan(u.y,u.x);v=pow(n(vec3(cos(v)*S*3.,sin(v)*S*3.,T*.25)),3.)*2.4*smoothstep(1.1,.0,length(u))", rings: "length(u);v=pow(.5+.5*sin(v*S*14.-T*1.2),8.)*exp(-v*2.)",
    lights: "0.;for(int i=0;i<3;i++){float f=float(i)*2.1;v+=exp(-pow(length(u-vec2(cos(T*.23+f),sin(T*.31+f*1.7))*.5)*S*3.,2.));}", dots: "length(fract(u*S*9.)-.5);v=smoothstep(.13,.05,v)*(.15+.85*pow(n(vec3(floor(u*S*9.)*.7,T*.6)),2.))",
  };
  const paint = (all) => HEAD + "void main(){vec2 u=(gl_FragCoord.xy-.5*r)/min(r.x,r.y)+m*.08;vec3 o=vec3(0);" + all.map(([kind, color, size, speed, amount]) =>
    `{float S=${Number(size).toFixed(3)},T=t*${Number(speed).toFixed(3)},v=${LAYERS[kind]};o+=vec3(${rgb(color).map((x) => x.toFixed(4))})*v*${Number(amount).toFixed(3)};}`).join("") + "gl_FragColor=vec4(min(o,1.),clamp(max(o.r,max(o.g,o.b)),0.,1.));}";

  function shader(canvas, text, colors, strength) {
    const g = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, preserveDrawingBuffer: calm, powerPreference: "low-power" });
    if (!g) return null;
    const part = (kind, code) => { const s = g.createShader(kind); g.shaderSource(s, code); g.compileShader(s); return s; };
    const p = g.createProgram();
    g.attachShader(p, part(g.VERTEX_SHADER, "attribute vec2 v;void main(){gl_Position=vec4(v,0,1);}")); g.attachShader(p, part(g.FRAGMENT_SHADER, text)); g.linkProgram(p);
    if (!g.getProgramParameter(p, g.LINK_STATUS)) return null;
    g.useProgram(p); g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW);
    g.enableVertexAttribArray(0); g.bindAttribLocation(p, 0, "v"); g.vertexAttribPointer(g.getAttribLocation(p, "v"), 2, g.FLOAT, false, 0, 0);
    const at = (name) => g.getUniformLocation(p, name), where = { r: at("r"), m: at("m"), t: at("t") };
    ["a", "b", "c"].forEach((name, i) => g.uniform3fv(at(name), rgb(colors[i % colors.length]))); g.uniform1f(at("k"), strength);
    return (t, w, h, x, y) => { g.viewport(0, 0, w, h); g.uniform2f(where.r, w, h); g.uniform2f(where.m, x, y); g.uniform1f(where.t, t); g.drawArrays(g.TRIANGLES, 0, 3); };
  }
  function dots(canvas, kind, colors, strength) {
    const g = canvas.getContext("2d"), linked = kind === "particles", many = linked ? 70 : 220, all = [];
    let seed = 7; const some = () => (seed = seed * 16807 % 2147483647) / 2147483647;
    for (let i = 0; i < many; i++) all.push({ x: some(), y: some(), z: 0.25 + some() * 0.75, a: some() * 6.3, c: colors[i % colors.length] });
    return (t, w, h, mx, my) => {
      const k = Math.min(1, w / 1400 + 0.35), unit = Math.max(1, Math.min(w, h) / 700), far = 150 * unit;
      g.clearRect(0, 0, w, h);
      const seen = [];
      for (const p of all.slice(0, many * k)) {
        const speed = linked ? 0.012 : 0.004, x = (((p.x + Math.cos(p.a) * t * speed * p.z + mx * 0.02 * p.z) % 1 + 1) % 1) * w, y = (((p.y + (linked ? Math.sin(p.a) : -1) * t * speed * p.z - my * 0.02 * p.z) % 1 + 1) % 1) * h;
        g.globalAlpha = strength * (linked ? 0.8 * p.z : p.z * (0.45 + 0.55 * Math.sin(t * (0.6 + p.z) + p.a * 5) ** 2)); g.fillStyle = p.c; g.beginPath(); g.arc(x, y, (linked ? 1.9 : 1.35) * p.z * unit, 0, 6.3); g.fill();
        if (linked) { for (const q of seen) { const d = Math.hypot(q[0] - x, q[1] - y); if (d < far) { g.globalAlpha = strength * 0.28 * (1 - d / far); g.strokeStyle = p.c; g.lineWidth = unit * 0.8; g.beginPath(); g.moveTo(x, y); g.lineTo(q[0], q[1]); g.stroke(); } } seen.push([x, y]); }
      }
    };
  }
  function grain(canvas, strength) {
    const g = canvas.getContext("2d"), one = document.createElement("canvas"); one.width = one.height = 160;
    const o = one.getContext("2d"), d = o.createImageData(160, 160);
    for (let i = 0; i < d.data.length; i += 4) { d.data[i] = d.data[i + 1] = d.data[i + 2] = Math.random() * 255; d.data[i + 3] = 34 * strength; }
    o.putImageData(d, 0, 0);
    let last = -1;
    return (t, w, h) => { const turn = Math.floor(t * 12); if (turn === last) return; last = turn; g.clearRect(0, 0, w, h); g.fillStyle = g.createPattern(one, "repeat"); g.save(); g.translate(-Math.random() * 160, -Math.random() * 160); g.fillRect(0, 0, w + 160, h + 160); g.restore(); };
  }

  // lines that vanish towards the edges; drawn once
  function grid(canvas, colors, strength) {
    const g = canvas.getContext("2d");
    return (t, w, h) => {
      const step = 64 * w / Math.max(1, canvas.clientWidth); g.clearRect(0, 0, w, h); g.globalCompositeOperation = "source-over"; g.globalAlpha = 0.22 * strength; g.fillStyle = colors[0];
      for (let x = w / 2 % step; x < w; x += step) g.fillRect(Math.round(x), 0, 1, h);
      for (let y = h / 2 % step; y < h; y += step) g.fillRect(0, Math.round(y), w, 1);
      g.globalAlpha = 1; g.globalCompositeOperation = "destination-in"; g.setTransform(w / 2, 0, 0, h * 0.6, w / 2, h * 0.4);
      const fade = g.createRadialGradient(0, 0, 0.1, 0, 0, 1); fade.addColorStop(0, "#000"); fade.addColorStop(1, "transparent"); g.fillStyle = fade; g.fillRect(-2, -2, 4, 4); g.setTransform(1, 0, 0, 1, 0, 0);
    };
  }

  function live(box) {
    const canvas = document.createElement("canvas"), d = box.dataset, kind = d.living, colors = d.colors.split(" "), strength = Number(d.strength || 1), heavy = kind === "silk" || kind === "orb" || kind === "paint";
    canvas.setAttribute("aria-hidden", "true"); box.append(canvas);
    const draw = kind === "paint" ? shader(canvas, paint(JSON.parse(d.layers)), colors, strength) : kind === "silk" ? shader(canvas, SILK, colors, strength) : kind === "orb" ? shader(canvas, ORB, colors, strength) : kind === "grain" ? grain(canvas, strength) : kind === "grid" ? grid(canvas, colors, strength) : dots(canvas, kind, colors, strength);
    if (!draw) { canvas.remove(); box.dataset.plain = ""; return; }
    let turn = 0, best = 1; let shown = false, asked = false, last = 0, slow = 0, quick = 0, x = 0, y = 0, tx = 0, ty = 0, w = 0, h = 0;
    // the soft ones are drawn with few points; the body has an outline, so it gets the real points of the screen, up to about a million
    const most = () => { const wide = Math.max(1, box.clientWidth), dense = Math.min(2, devicePixelRatio || 1); return kind === "orb" ? Math.min(dense, Math.sqrt(1.1e6 / (wide * Math.max(1, box.clientHeight)))) : heavy ? Math.min(1, 900 / wide) : dense; };
    // never coarser than one point for two of the page: less than that is seen as blocks
    const fine = () => { best = most(); return heavy ? Math.max(Math.min(best, 0.5), best * able.share) : best; };
    const size = () => { const nw = Math.max(1, Math.round(box.clientWidth * fine())), nh = Math.max(1, Math.round(box.clientHeight * fine())); if (nw !== w || nh !== h) { w = canvas.width = nw; h = canvas.height = nh; } };
    const frame = (now) => {
      asked = false;
      if (!shown || !box.isConnected) return;
      // a scene that waits for its turn (ui.scenes) is not drawn
      const scene = box.closest("[data-scene]");
      if (scene && scene.dataset.scene !== "now" && w) { last = now; ask(); return; }
      const gap = now - last; last = now;
      // slow pictures in a row: fewer pixels down to a half, then only every second, third, fourth picture, so that the page itself scrolls smoothly.  When there is time again it goes back
      // by one step; a step that was too much is tried again only after twice the time
      if (gap > 22 && gap < 600) {
        quick = 0;
        if (++slow > 4) { slow = 0; if (now - able.rose < 3000) { able.wait = Math.min(3600, able.wait * 2); able.rose = 0; } if (able.share > 0.35) able.share = Math.max(0.35, able.share * (gap > 45 ? 0.6 : 0.8)); else if (able.skip < 3 && gap > 36) able.skip++; }
      } else {
        slow = Math.max(0, slow - 0.25);
        if (++quick > able.wait && (able.skip || able.share < 1)) { quick = 0; able.rose = now; if (able.skip) able.skip--; else able.share = Math.min(1, able.share * 1.25); }
      }
      box.dataset.pace = able.share.toFixed(2) + "/" + (able.skip + 1);
      if (++turn % (able.skip + 1) && w) { ask(); return; }
      size(); x += (tx - x) * 0.05; y += (ty - y) * 0.05;
      draw(now / 1000 + 20, w, h, x, y); box.dataset.frames = Number(box.dataset.frames || 0) + 1;
      if (!calm && kind !== "grid") ask();
    };
    const ask = () => { if (!asked) { asked = true; requestAnimationFrame(frame); } };
    if (!calm) addEventListener("pointermove", (e) => { tx = e.clientX / innerWidth - 0.5; ty = 0.5 - e.clientY / innerHeight; }, { passive: true });
    new IntersectionObserver((list) => { shown = list[list.length - 1].isIntersecting; if (shown) { last = performance.now(); ask(); } }).observe(box);
    new ResizeObserver(() => { if (shown) ask(); }).observe(box);
  }
  const begin = (el) => { for (const box of [...(el.matches("[data-living]") ? [el] : []), ...el.querySelectorAll("[data-living]")]) if (!known.has(box)) { known.add(box); live(box); } };
  const open = () => { begin(document.body); new MutationObserver((list) => { for (const m of list) for (const el of m.addedNodes) if (el.nodeType === 1) begin(el); }).observe(document.body, { childList: true, subtree: true }); };
  if (document.body && document.readyState !== "loading") open(); else addEventListener("DOMContentLoaded", open);
})();
