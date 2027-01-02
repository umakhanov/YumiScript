// Space: bodies and models (glTF, GLB) with light, soft shadows and reflections, drawn by the graphics card (WebGL 2).  Supplied by the toolchain, sent only with a page or a program
// that has ui.model or a scene of std.draw with shadows.  M.space(canvas) gives draw(picture); ui.model stands at the end of this file.
(() => {
  const M = YumiScriptMore, calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
  // ---- matrices: 16 numbers, column after column
  const mul = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 16; c += 4) for (let r = 0; r < 4; r++) o[c + r] = a[r] * b[c] + a[4 + r] * b[c + 1] + a[8 + r] * b[c + 2] + a[12 + r] * b[c + 3]; return o; };
  const unit = () => new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  const norm = (v) => { const l = Math.hypot(...v) || 1; return v.map((x) => x / l); }, dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const trs = (t, q, s) => { const [x, y, z, w] = q; return new Float32Array([(1 - 2 * (y * y + z * z)) * s[0], 2 * (x * y + z * w) * s[0], 2 * (x * z - y * w) * s[0], 0, 2 * (x * y - z * w) * s[1], (1 - 2 * (x * x + z * z)) * s[1], 2 * (y * z + x * w) * s[1], 0, 2 * (x * z + y * w) * s[2], 2 * (y * z - x * w) * s[2], (1 - 2 * (x * x + y * y)) * s[2], 0, t[0], t[1], t[2], 1]); };
  const view = (at, to) => { const z = norm(at.map((v, i) => v - to[i])), x = norm(cross(Math.abs(z[1]) > 0.999 ? [0, 0, 1] : [0, 1, 0], z)), y = cross(z, x); return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, at), -dot(y, at), -dot(z, at), 1]); };
  const look = (cam, aspect) => { const f = 1 / Math.tan((cam.angle || 60) * Math.PI / 360), n = 0.05, far = 500; return mul([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + n) / (n - far), -1, 0, 0, 2 * far * n / (n - far), 0], view(cam.at, cam.to)); };
  const turned = (a, b, c) => { const [sa, ca, sb, cb, sc, cc] = [Math.sin(a), Math.cos(a), Math.sin(b), Math.cos(b), Math.sin(c), Math.cos(c)]; return mul([cb, 0, -sb, 0, 0, 1, 0, 0, sb, 0, cb, 0, 0, 0, 0, 1], mul([1, 0, 0, 0, 0, ca, sa, 0, 0, -sa, ca, 0, 0, 0, 0, 1], [cc, sc, 0, 0, -sc, cc, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])); };
  // the matrix that turns normals: right also when a body is wider than high
  const normals = (m) => { const a = [m[0], m[1], m[2]], b = [m[4], m[5], m[6]], c = [m[8], m[9], m[10]], d = dot(a, cross(b, c)) || 1e-9; return new Float32Array([...cross(b, c), ...cross(c, a), ...cross(a, b)].map((x) => x / d)); };
  const inverse = (m) => { const n = normals(m), o = unit(); for (let i = 0; i < 3; i++) for (let k = 0; k < 3; k++) o[k * 4 + i] = n[i * 3 + k]; for (let i = 0; i < 3; i++) o[12 + i] = -(o[i] * m[12] + o[4 + i] * m[13] + o[8 + i] * m[14]); return o; };
  const lin = (c) => c.map((x) => x ** 2.2), colors = new Map();
  const rgb = (c) => { if (!colors.has(c)) { const g = document.createElement("canvas").getContext("2d", { willReadFrequently: true }); g.fillStyle = c; g.fillRect(0, 0, 1, 1); colors.set(c, [...g.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => v / 255)); } return colors.get(c); };

  // ---- the bodies: numbers of a point are place, normal, place in the picture
  const sheet = (n, k, f) => { const d = []; for (let i = 0; i < n; i++) for (let j = 0; j < k; j++) for (const [a, b] of [[0, 0], [0, 1], [1, 1], [0, 0], [1, 1], [1, 0]]) d.push(...f((i + a) / n, (j + b) / k)); return d; };
  const around = (n, k, f) => sheet(n, k, (u, v) => { const [r, y, nr, ny] = f(v), a = u * 2 * Math.PI, s = Math.sin(a), c = Math.cos(a), l = Math.hypot(nr, ny) || 1; return [r * s, y, r * c, nr * s / l, ny / l, nr * c / l, u, v]; });
  const cap = (n, y) => { const d = []; for (let i = 0; i < n; i++) for (const a of y > 0 ? [null, i, i + 1] : [null, i + 1, i]) { const t = a === null ? 0 : a / n * 2 * Math.PI, r = a === null ? 0 : 0.5; d.push(r * Math.sin(t), y, r * Math.cos(t), 0, Math.sign(y), 0, 0.5 + r * Math.sin(t), 0.5 + r * Math.cos(t)); } return d; };
  function box() {
    const d = [];
    for (const [n, u, v] of [[[1, 0, 0], [0, 0, -1], [0, 1, 0]], [[-1, 0, 0], [0, 0, 1], [0, 1, 0]], [[0, 1, 0], [1, 0, 0], [0, 0, -1]], [[0, -1, 0], [1, 0, 0], [0, 0, 1]], [[0, 0, 1], [1, 0, 0], [0, 1, 0]], [[0, 0, -1], [-1, 0, 0], [0, 1, 0]]])
      for (const [a, b] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) d.push(...n.map((c, i) => (c + u[i] * (2 * a - 1) + v[i] * (2 * b - 1)) / 2), ...n, a, 1 - b);
    return d;
  }
  // a box with round edges: a ball whose eight pieces are moved apart, and two lids
  function soft(w, h, d, r) {
    const N = 6, out = [], at = (i, j) => {
      const qx = Math.floor(i / (N + 1)), qy = Math.floor(j / (N + 1)), a = (qx + (i % (N + 1)) / N) * Math.PI / 2, b = (qy + (j % (N + 1)) / N) * Math.PI / 2, n = [Math.sin(b) * Math.sin(a), Math.cos(b), Math.sin(b) * Math.cos(a)];
      const s = [qx < 2 ? 1 : -1, qy < 1 ? 1 : -1, qx === 0 || qx === 3 ? 1 : -1], p = [w, h, d].map((x, k) => (s[k] * (x / 2 - r) + n[k] * r));
      return [p[0] / w, p[1] / h, p[2] / d, n[0] * w, n[1] * h, n[2] * d, p[0] / w + 0.5, 0.5 - (Math.abs(n[1]) > 0.7 ? p[2] / d : p[1] / h)];
    };
    const all = 4 * (N + 1);
    for (let i = 0; i < all; i++) for (let j = 0; j < 2 * N + 1; j++) for (const [a, b] of [[0, 0], [0, 1], [1, 1], [0, 0], [1, 1], [1, 0]]) out.push(...at((i + a) % all, j + b));
    for (const y of [1, -1]) for (const [a, b] of y > 0 ? [[1, 1], [1, -1], [-1, -1], [1, 1], [-1, -1], [-1, 1]] : [[1, 1], [-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]) out.push(a * (w / 2 - r) / w, y / 2, b * (d / 2 - r) / d, 0, y, 0, 0.5 + a / 2, 0.5 + b / 2);
    return out;
  }
  const BODIES = {
    1: () => box(), 2: () => around(48, 28, (v) => { const b = v * Math.PI; return [Math.sin(b) / 2, Math.cos(b) / 2, Math.sin(b), Math.cos(b)]; }),
    3: () => [...around(48, 1, (v) => [0.5, 0.5 - v, 1, 0]), ...cap(48, 0.5), ...cap(48, -0.5)], 4: () => [...around(48, 12, (v) => [v / 2, 0.5 - v, 1, 0.5]), ...cap(48, -0.5)],
  };
  const ring = (thin) => around(64, 24, (v) => { const b = v * 2 * Math.PI; return [0.5 - thin + Math.sin(b) * thin, Math.cos(b) * thin, Math.sin(b), Math.cos(b)]; });

  // ---- a model: one file .glb, or .gltf with its files beside it
  const PARTS = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT4: 16 }, TYPES = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
  async function bytes(address) {
    if (!address.startsWith("data:")) { const r = await fetch(address); if (!r.ok) throw new Error("the model " + address + " is not there (" + r.status + ")"); return r.arrayBuffer(); }
    const raw = atob(address.slice(address.indexOf(",") + 1)), b = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i++) b[i] = raw.charCodeAt(i); return b.buffer;
  }
  async function model(address) {
    let file = await bytes(address), body = null, words = new DataView(file);
    if (file.byteLength > 20 && words.getUint32(0, true) === 0x46546c67) { const n = words.getUint32(12, true); if (file.byteLength > 28 + n) body = file.slice(28 + n, 28 + n + words.getUint32(20 + n, true)); file = file.slice(20, 20 + n); }
    let j; try { j = JSON.parse(new TextDecoder().decode(file)); } catch (e) { throw new Error("the model " + address.slice(0, 80) + " is not a file .glb or .gltf"); }
    const packed = (j.extensionsRequired || []).filter((x) => /draco|meshopt|basisu/i.test(x));
    if (packed.length) throw new Error("the model " + address.slice(0, 80) + " is packed (" + packed.join(", ") + "): save it again without compression");
    const beside = (uri) => (uri.startsWith("data:") ? uri : new URL(uri, new URL(address, location.href)).href);
    const files = await Promise.all((j.buffers || []).map((b) => (b.uri ? bytes(beside(b.uri)) : body)));
    // every accessor becomes a dense array of floats; whole numbers of 0 to 255 that stand for 0 to 1 are divided
    const read = (i) => {
      const a = j.accessors[i], T = TYPES[a.componentType], n = PARTS[a.type], out = new Float32Array(a.count * n), v = j.bufferViews[a.bufferView]; if (!v) return out;
      const size = T.BYTES_PER_ELEMENT, step = (v.byteStride || size * n) / size, from = (v.byteOffset || 0) + (a.byteOffset || 0), all = new T(files[v.buffer].slice(from, from + (step * (a.count - 1) + n) * size)), k = a.normalized ? { 5120: 127, 5121: 255, 5122: 32767, 5123: 65535 }[a.componentType] || 1 : 1;
      for (let x = 0; x < a.count; x++) for (let y = 0; y < n; y++) out[x * n + y] = all[x * step + y] / k;
      return out;
    };
    const pictures = await Promise.all((j.images || []).map(async (p) => {
      const v = p.bufferView === undefined ? null : j.bufferViews[p.bufferView], data = v ? files[v.buffer].slice(v.byteOffset || 0, (v.byteOffset || 0) + v.byteLength) : await bytes(beside(p.uri));
      try { return await createImageBitmap(new Blob([data], { type: p.mimeType || "image/png" }), { premultiplyAlpha: "none", colorSpaceConversion: "none" }); } catch (e) { return null; }
    }));
    const texture = (t) => (t ? pictures[(j.textures[t.index] || {}).source] || null : null);
    const looks = (j.materials || []).map((m) => { const p = m.pbrMetallicRoughness || {}, c = p.baseColorFactor || [1, 1, 1, 1], e = m.emissiveFactor || [0, 0, 0], bright = ((m.extensions || {}).KHR_materials_emissive_strength || {}).emissiveStrength || 1;
      return { color: c.slice(0, 3), alpha: m.alphaMode === "BLEND" ? c[3] : 1, clear: m.alphaMode === "BLEND", cut: m.alphaMode === "MASK" ? m.alphaCutoff || 0.5 : 0, metal: p.metallicFactor === undefined ? 1 : p.metallicFactor, rough: p.roughnessFactor === undefined ? 1 : p.roughnessFactor, light: e.map((x) => x * bright), glow: m.extensions && m.extensions.KHR_materials_unlit ? 1 : 0, two: m.doubleSided,
        base: texture(p.baseColorTexture), mr: texture(p.metallicRoughnessTexture), bump: texture(m.normalTexture), shine: texture(m.emissiveTexture) }; });
    const plain = { color: [0.8, 0.8, 0.8], alpha: 1, cut: 0, metal: 0, rough: 0.7, light: [0, 0, 0], glow: 0 };
    const meshes = (j.meshes || []).map((m) => m.primitives.filter((p) => (p.mode === undefined || p.mode === 4) && p.attributes.POSITION !== undefined).map((p) => {
      const a = p.attributes, place = read(a.POSITION), n = place.length / 3, index = p.indices === undefined ? null : Uint32Array.from(read(p.indices));
      let normal = a.NORMAL === undefined ? null : read(a.NORMAL);
      if (!normal) { normal = new Float32Array(n * 3); const at = index || Uint32Array.from({ length: n }, (x, i) => i); for (let i = 0; i + 2 < at.length; i += 3) { const [q, r, s] = [at[i] * 3, at[i + 1] * 3, at[i + 2] * 3], c = cross([0, 1, 2].map((k) => place[r + k] - place[q + k]), [0, 1, 2].map((k) => place[s + k] - place[q + k])); for (const o of [q, r, s]) for (let k = 0; k < 3; k++) normal[o + k] += c[k]; } }
      const tint = a.COLOR_0 === undefined ? null : read(a.COLOR_0);
      return { place, normal, at: a.TEXCOORD_0 === undefined ? null : read(a.TEXCOORD_0), tint, wide: tint ? tint.length / n : 0, joints: a.JOINTS_0 === undefined ? null : read(a.JOINTS_0), weights: a.WEIGHTS_0 === undefined ? null : read(a.WEIGHTS_0), index, count: index ? index.length : n, look: looks[p.material] || plain };
    }));
    const nodes = (j.nodes || []).map((n) => ({ t: n.translation || [0, 0, 0], q: n.rotation || [0, 0, 0, 1], s: n.scale || [1, 1, 1], m: n.matrix && new Float32Array(n.matrix), kids: n.children || [], mesh: n.mesh === undefined ? null : meshes[n.mesh], skin: n.skin }));
    const roots = ((j.scenes || [])[j.scene || 0] || { nodes: nodes.map((x, i) => i).filter((i) => !nodes.some((n) => n.kids.includes(i))) }).nodes || [];
    const skins = (j.skins || []).map((s) => ({ joints: s.joints, back: s.inverseBindMatrices === undefined ? null : read(s.inverseBindMatrices) }));
    const plays = {}; (j.animations || []).forEach((a, i) => { const all = a.channels.filter((c) => c.target.node !== undefined && c.target.path !== "weights").map((c) => { const s = a.samplers[c.sampler]; return { node: c.target.node, path: { translation: "t", rotation: "q", scale: "s" }[c.target.path], times: read(s.input), values: read(s.output), step: s.interpolation === "STEP", cubic: s.interpolation === "CUBICSPLINE" }; }); plays[a.name || "play" + i] = { all, long: Math.max(0.01, ...all.map((c) => c.times[c.times.length - 1])) }; });
    const made = { nodes, roots, skins, plays, names: Object.keys(plays) };
    // how large it is, as it stands
    const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
    for (const [node, m] of pose(made, "", 0).list) for (const p of node.mesh) { const step = Math.max(1, Math.floor(p.place.length / 3 / 4000)) * 3; for (let i = 0; i < p.place.length; i += step) for (let k = 0; k < 3; k++) { const v = m[k] * p.place[i] + m[4 + k] * p.place[i + 1] + m[8 + k] * p.place[i + 2] + m[12 + k]; if (v < lo[k]) lo[k] = v; if (v > hi[k]) hi[k] = v; } }
    made.middle = lo.map((x, k) => (x + hi[k]) / 2); made.size = lo.map((x, k) => Math.max(1e-6, hi[k] - x));
    return made;
  }
  // where every part of the model is at a moment of one of its movements: [[node, matrix, joints or null]]
  function pose(m, play, now) {
    const moved = m.nodes.map((n) => ({ t: n.t, q: n.q, s: n.s, m: n.m })), a = m.plays[play] || (play && m.names.length && play === "*" ? m.plays[m.names[0]] : null);
    if (a) for (const c of a.all) {
      const t = now % a.long, k = c.times; let i = 0; while (i < k.length - 1 && k[i + 1] <= t) i++;
      const n = c.path === "q" ? 4 : 3, wide = c.cubic ? 3 * n : n, off = c.cubic ? n : 0, e = Math.min(k.length - 1, i + 1), f = c.step || e === i ? 0 : Math.max(0, Math.min(1, (t - k[i]) / (k[e] - k[i]))), v = c.values, one = moved[c.node]; one.m = null;
      let sign = 1; if (n === 4) { let s = 0; for (let x = 0; x < 4; x++) s += v[i * wide + off + x] * v[e * wide + off + x]; if (s < 0) sign = -1; }
      one[c.path] = Array.from({ length: n }, (x, y) => v[i * wide + off + y] * (1 - f) + sign * v[e * wide + off + y] * f); if (n === 4) one.q = norm(one.q);
    }
    const world = [], list = [], go = (i, up) => { const n = moved[i]; world[i] = mul(up, n.m || trs(n.t, n.q, n.s)); if (m.nodes[i].mesh) list.push([m.nodes[i], world[i], null]); m.nodes[i].kids.forEach((k) => go(k, world[i])); };
    m.roots.forEach((i) => go(i, unit()));
    for (const one of list) { const s = m.skins[one[0].skin]; if (s && s.joints.length <= 60) { const all = new Float32Array(16 * s.joints.length); s.joints.forEach((x, i) => all.set(s.back ? mul(world[x] || unit(), s.back.subarray(i * 16, i * 16 + 16)) : world[x] || unit(), i * 16)); one[2] = all; one[1] = unit(); } }
    return { list };
  }
  const models = new Map();       // address -> the model, null while it is on its way
  const wanted = (address, ready) => { address = M.asset ? M.asset(address) : address; if (!models.has(address)) { const one = { got: null, wait: [] }; models.set(address, one); model(address).then((m) => { one.got = m; }, (e) => { one.wrong = String(e.message || e); console.error("YumiScript: " + one.wrong); }).then(() => one.wait.splice(0).forEach((f) => f())); } const one = models.get(address); if (!one.got && !one.wrong && ready && !one.wait.includes(ready)) one.wait.push(ready); return one; };

  // ---- the two programs of the graphics card: how far everything is from the lamp, and what the eye sees
  const VERTEX = `#version 300 es
layout(location=0) in vec3 p;layout(location=1) in vec3 n;layout(location=2) in vec2 t;layout(location=3) in vec4 c;layout(location=4) in vec4 j;layout(location=5) in vec4 w;
uniform mat4 vp,m,lp;uniform mat3 nm;uniform bool skin;layout(std140) uniform B{mat4 b[60];};out vec3 P,N;out vec2 T;out vec4 C,L;
void main(){vec4 q=vec4(p,1.);vec3 o=n;if(skin){mat4 s=b[int(j.x)]*w.x+b[int(j.y)]*w.y+b[int(j.z)]*w.z+b[int(j.w)]*w.w;q=s*q;o=mat3(s)*o;}q=m*q;P=q.xyz;N=nm*o;T=t;C=c;L=lp*q;gl_Position=vp*q;}`;
  const FRAGMENT = `#version 300 es
precision highp float;precision highp sampler2DShadow;in vec3 P,N;in vec2 T;in vec4 C,L;out vec4 O;
uniform vec3 eye,sun,sunlight,sky,edge,earth,color,own,back;uniform float metal,rough,glow,alpha,cut,fog,lamps,texel,floor_;uniform bool bumped,two;uniform sampler2D base,mr,bump,shine;uniform sampler2DShadow shade;uniform vec4 spot;
// what is around: a sky, an edge, the ground and three soft lamps of a studio; the rougher the skin, the softer
vec3 around(vec3 d,float r){float w=.06+r*.9;vec3 o=mix(earth,edge,smoothstep(-w,w*.4,d.y));o=mix(o,sky,smoothstep(-.1,.35+w,d.y));
if(lamps>0.){float s=.05+r*.7,k=lamps/(1.+4.*r);o+=k*vec3(1.,.97,.92)*smoothstep(s,-s,abs(d.x-.62)-.16)*smoothstep(s,-s,abs(d.y-.35)-.5)*step(-.4,d.z);o+=.75*k*vec3(.86,.93,1.)*smoothstep(s,-s,abs(d.x+.75)-.09)*smoothstep(s,-s,abs(d.y-.2)-.6);o+=.9*k*smoothstep(s,-s,abs(d.y-.86)-.1);}return o;}
float lit(float wide){vec3 q=L.xyz/L.w*.5+.5;if(q.x<0.||q.y<0.||q.x>1.||q.y>1.||q.z>1.)return 1.;float s=0.,a=fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233)))*43758.5453)*6.283;
for(int i=0;i<12;i++){float f=float(i),r=sqrt((f+.5)/12.)*wide*texel;s+=texture(shade,vec3(q.xy+vec2(cos(a+f*2.4),sin(a+f*2.4))*r,q.z-.0012));}return s/12.;}
void main(){if(floor_>0.){float r=length((P.xz-spot.xy)/spot.z);float k=(1.-lit(9.))*.42+.30*exp(-r*r*3.2);O=vec4(0.,0.,0.,k*smoothstep(2.4,.7,r)*floor_);return;}
vec4 c=texture(base,T);if(cut>0.&&c.a*C.a<cut)discard;vec3 skin=pow(c.rgb,vec3(2.2))*color*C.rgb;vec4 q=texture(mr,T);float me=metal*q.b,ro=clamp(rough*q.g,.045,1.);vec3 v=normalize(eye-P),n=normalize(N);if(two&&!gl_FrontFacing)n=-n;
if(bumped){vec3 dx=dFdx(P),dy=dFdy(P);vec2 a=dFdx(T),b=dFdy(T);vec3 y1=cross(dy,n),x1=cross(n,dx),t=y1*a.x+x1*b.x,u=y1*a.y+x1*b.y;float k=1./sqrt(max(max(dot(t,t),dot(u,u)),1e-12));vec3 z=texture(bump,T).xyz*2.-1.;n=normalize(t*k*z.x-u*k*z.y+n*z.z);}
vec3 h=normalize(sun+v);float nl=max(dot(n,sun),0.),nv=max(dot(n,v),1e-3),nh=max(dot(n,h),0.),vh=max(dot(v,h),0.),a=ro*ro,a2=a*a;vec3 f0=mix(vec3(.04),skin,me),dif=skin*(1.-me);
float d=a2/(3.1416*pow(nh*nh*(a2-1.)+1.,2.)),g=.5/(nl*sqrt(nv*nv*(1.-a2)+a2)+nv*sqrt(nl*nl*(1.-a2)+a2)+1e-4);vec3 f=f0+(1.-f0)*pow(1.-vh,5.);
vec3 o=(dif/3.1416*(1.-f)+min(d*g,24.)*f)*nl*sunlight*(nl>0.?lit(2.2):0.);
vec4 e=ro*vec4(-1.,-.0275,-.572,.022)+vec4(1.,.0425,1.04,-.04);float x=min(e.x*e.x,exp2(-9.28*nv))*e.x+e.y;vec2 y=vec2(-1.04,1.04)*x+e.zw;
o+=dif*around(n,1.)*.95+around(reflect(-v,n),ro)*(f0*y.x+y.y);o=mix(o,skin*2.2,glow)+own*pow(texture(shine,T).rgb,vec3(2.2));
o*=.74;o=o*(2.51*o+.03)/(o*(2.43*o+.59)+.14);o=pow(clamp(o,0.,1.),vec3(1./2.2));if(fog>0.)o=mix(o,back,clamp((distance(P,eye)-fog*.45)/(fog*.55),0.,1.));float al=alpha*(alpha<1.?c.a:1.);O=vec4(o*al,al);}`;
  const AIRS = {   // sky, edge, ground, the light, lamps
    studio: [[0.62, 0.66, 0.74], [0.42, 0.43, 0.46], [0.2, 0.19, 0.19], [2.5, 2.45, 2.35], 3.2], day: [[0.32, 0.55, 0.95], [0.85, 0.9, 0.95], [0.3, 0.28, 0.22], [4.2, 3.9, 3.4], 0],
    evening: [[0.2, 0.17, 0.42], [1, 0.48, 0.3], [0.14, 0.09, 0.13], [4.2, 2.2, 1.1], 0.6], night: [[0.02, 0.03, 0.09], [0.07, 0.1, 0.24], [0.012, 0.012, 0.03], [0.7, 0.9, 1.5], 1.5],
  };

  M.space = (canvas, pictures) => {
    const g = canvas.getContext("webgl2", { antialias: true, alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true });
    if (!g) return null;
    const small = matchMedia("(max-width:800px)").matches, SIDE = small ? 1024 : 2048;
    const program = (fragment) => { const p = g.createProgram(); for (const [kind, code] of [[g.VERTEX_SHADER, VERTEX], [g.FRAGMENT_SHADER, fragment]]) { const s = g.createShader(kind); g.shaderSource(s, code); g.compileShader(s); if (!g.getShaderParameter(s, g.COMPILE_STATUS) && !g.isContextLost()) throw new Error(g.getShaderInfoLog(s)); g.attachShader(p, s); } g.linkProgram(p); const at = {}, n = g.getProgramParameter(p, g.ACTIVE_UNIFORMS) || 0; for (let i = 0; i < n; i++) { const u = g.getActiveUniform(p, i); at[u.name] = g.getUniformLocation(p, u.name); } g.uniformBlockBinding(p, g.getUniformBlockIndex(p, "B"), 0); return { p, at }; };
    const see = program(FRAGMENT), far = program("#version 300 es\nprecision highp float;void main(){}");
    const joints = g.createBuffer(); g.bindBuffer(g.UNIFORM_BUFFER, joints); g.bufferData(g.UNIFORM_BUFFER, 3840, g.DYNAMIC_DRAW); g.bindBufferBase(g.UNIFORM_BUFFER, 0, joints);
    const depth = g.createTexture(); g.bindTexture(g.TEXTURE_2D, depth); g.texImage2D(g.TEXTURE_2D, 0, g.DEPTH_COMPONENT24, SIDE, SIDE, 0, g.DEPTH_COMPONENT, g.UNSIGNED_INT, null);
    for (const [k, v] of [[g.TEXTURE_MIN_FILTER, g.LINEAR], [g.TEXTURE_MAG_FILTER, g.LINEAR], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE], [g.TEXTURE_COMPARE_MODE, g.COMPARE_REF_TO_TEXTURE]]) g.texParameteri(g.TEXTURE_2D, k, v);
    const room = g.createFramebuffer(); g.bindFramebuffer(g.FRAMEBUFFER, room); g.framebufferTexture2D(g.FRAMEBUFFER, g.DEPTH_ATTACHMENT, g.TEXTURE_2D, depth, 0); g.bindFramebuffer(g.FRAMEBUFFER, null);
    g.useProgram(see.p); ["base", "mr", "bump", "shine", "shade"].forEach((n, i) => g.uniform1i(see.at[n], i));
    const textures = new Map(), dot1 = (c) => { const t = g.createTexture(); g.bindTexture(g.TEXTURE_2D, t); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, 1, 1, 0, g.RGBA, g.UNSIGNED_BYTE, new Uint8Array(c)); return t; }, white = dot1([255, 255, 255, 255]);
    const texture = (source, crisp) => { if (!source) return white; if (!textures.has(source)) { const t = g.createTexture(); g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, t); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, source); if (crisp) { g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.NEAREST); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MAG_FILTER, g.NEAREST); } else g.generateMipmap(g.TEXTURE_2D); textures.set(source, t); } return textures.get(source); };
    const shapes = new Map();
    const put = (v, at, data, size, stride = 0, from = 0) => { if (!data) return; if (typeof data !== "number") { g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, data, g.STATIC_DRAW); } g.enableVertexAttribArray(at); g.vertexAttribPointer(at, size, g.FLOAT, false, stride, from); };
    function shape(key, make) { if (!shapes.has(key)) { const d = new Float32Array(make()), v = g.createVertexArray(); g.bindVertexArray(v); put(v, 0, d, 3, 32, 0); put(v, 1, 1, 3, 32, 12); put(v, 2, 1, 2, 32, 24); shapes.set(key, { v, count: d.length / 8 }); } return shapes.get(key); }
    function part(p) { if (!shapes.has(p)) { const v = g.createVertexArray(); g.bindVertexArray(v); put(v, 0, p.place, 3); put(v, 1, p.normal, 3); put(v, 2, p.at, 2); put(v, 3, p.tint, p.wide); put(v, 4, p.joints, 4); put(v, 5, p.weights, 4); if (p.index) { g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ELEMENT_ARRAY_BUFFER, p.index, g.STATIC_DRAW); } shapes.set(p, { v, count: p.count, index: Boolean(p.index) }); } return shapes.get(p); }
    g.vertexAttrib4f(3, 1, 1, 1, 1);
    // solids of std.draw: 17 numbers each (Solid in selfhost/std/draw.yus)
    function solids(f, t, now, again) {
      const list = [];
      for (let i = 0; i + 16 < f.length; i += 17) {
        const kind = f[i], w = f[i + 4] || 1e-6, h = f[i + 5] || 1e-6, d = f[i + 6] || 1e-6, m = turned(f[i + 7], f[i + 8], f[i + 9]); m[12] = f[i + 1]; m[13] = f[i + 2]; m[14] = f[i + 3];
        const name = t[f[i + 11]], own = { color: lin(rgb(t[f[i + 10]] || "#ffffff")), alpha: 1, cut: 0, metal: f[i + 14], rough: 0.85 - 0.8 * f[i + 13], glow: f[i + 12], light: [0, 0, 0] };
        if (kind === 6) { const one = wanted(name, again).got; if (one) list.push(...placed(one, m, w, t[f[i + 16]], now, own)); continue; }
        const c = f[i + 15], key = kind === 5 ? "5:" + (h / w).toFixed(3) : kind === 1 && c > 0 ? ["1", w, h, d, c].map((x) => (x.toFixed ? x.toFixed(3) : x)).join() : kind;
        const s = shape(key, kind === 5 ? () => ring(Math.min(0.24, h / w / 2)) : key !== kind ? () => soft(w, h, d, Math.min(c, w / 2, h / 2, d / 2)) : BODIES[kind] || BODIES[1]);
        const size = kind === 5 ? [w, w, w] : [w, h, d]; own.base = pictures && pictures.get(name); own.crisp = own.base && own.base.width <= 64;
        list.push({ s, m: mul(m, [size[0], 0, 0, 0, 0, size[1], 0, 0, 0, 0, size[2], 0, 0, 0, 0, 1]), look: own, low: Math.max(w, h, d) });
      }
      return list;
    }
    // a model stands with its middle at a place; size: of its longest side
    function placed(one, m, size, play, now, own) {
      const k = size / Math.max(...one.size), c = one.middle, whole = mul(m, [k, 0, 0, 0, 0, k, 0, 0, 0, 0, k, 0, -c[0] * k, -c[1] * k, -c[2] * k, 1]), out = [];
      for (const [node, w, bones] of pose(one, play || "", now).list) for (const p of node.mesh) out.push({ s: part(p), m: mul(whole, w), bones, look: own ? { ...p.look, color: p.look.color.map((x, i) => x * own.color[i]), glow: Math.max(p.look.glow, own.glow) } : p.look, low: size });
      return out;
    }
    // picture: {w, h, camera, list, sun, air, back, fog, shadows, middle, reach, floor}
    function draw(v) {
      const sun = norm(v.sun), up = view(v.middle.map((x, i) => x + sun[i] * v.reach * 2), v.middle), r = v.reach, step = 2 * r / SIDE;
      up[12] = Math.round(up[12] / step) * step; up[13] = Math.round(up[13] / step) * step;       // whole points: a shadow does not tremble while the camera moves
      const lp = mul([1 / r, 0, 0, 0, 0, 1 / r, 0, 0, 0, 0, -1 / (2 * r), 0, 0, 0, -1, 1], up), vp = look(v.camera, v.w / v.h);
      const bones = (one, at) => { g.uniform1i(at.skin, one.bones ? 1 : 0); if (one.bones) { g.bindBuffer(g.UNIFORM_BUFFER, joints); g.bufferSubData(g.UNIFORM_BUFFER, 0, one.bones); } };
      const go = (one) => { g.bindVertexArray(one.s.v); if (one.s.index) g.drawElements(g.TRIANGLES, one.s.count, g.UNSIGNED_INT, 0); else g.drawArrays(g.TRIANGLES, 0, one.s.count); };
      g.enable(g.DEPTH_TEST); g.depthMask(true); g.disable(g.BLEND);
      g.bindFramebuffer(g.FRAMEBUFFER, room); g.viewport(0, 0, SIDE, SIDE); g.clear(g.DEPTH_BUFFER_BIT);
      if (v.shadows) { g.useProgram(far.p); g.enable(g.POLYGON_OFFSET_FILL); g.polygonOffset(1.5, 3); g.uniformMatrix4fv(far.at.vp, false, lp); for (const one of v.list) if (one.look.glow < 0.9 && !one.look.clear) { g.uniformMatrix4fv(far.at.m, false, one.m); bones(one, far.at); go(one); } g.disable(g.POLYGON_OFFSET_FILL); }
      g.bindFramebuffer(g.FRAMEBUFFER, null); g.viewport(0, 0, v.w, v.h); if (v.back) g.clearColor(...v.back, 1); else g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT | g.DEPTH_BUFFER_BIT);
      g.useProgram(see.p); const at = see.at, a = v.air;
      g.uniformMatrix4fv(at.vp, false, vp); g.uniformMatrix4fv(at.lp, false, lp); g.uniform3fv(at.eye, v.camera.at); g.uniform3fv(at.sun, sun); g.uniform3fv(at.sky, a[0]); g.uniform3fv(at.edge, a[1]); g.uniform3fv(at.earth, a[2]); g.uniform3fv(at.sunlight, a[3]); g.uniform1f(at.lamps, a[4]); g.uniform1f(at.texel, 1 / SIDE); g.uniform1f(at.fog, v.fog || 0); g.uniform3fv(at.back, v.back || [0, 0, 0]); g.uniform1f(at.floor_, 0);
      g.activeTexture(g.TEXTURE4); g.bindTexture(g.TEXTURE_2D, depth);
      const clear = v.list.filter((x) => x.look.clear), one_of = (one) => {
        const l = one.look, b = [texture(l.base, l.crisp), texture(l.mr), texture(l.bump), texture(l.shine)]; b.forEach((t, i) => { g.activeTexture(g.TEXTURE0 + i); g.bindTexture(g.TEXTURE_2D, t); });
        g.uniform1i(at.bumped, l.bump ? 1 : 0); g.uniform1i(at.two, l.two ? 1 : 0); g.uniform3fv(at.color, l.color); g.uniform3fv(at.own, l.light); g.uniform1f(at.metal, l.metal); g.uniform1f(at.rough, l.rough); g.uniform1f(at.glow, l.glow); g.uniform1f(at.alpha, l.clear ? Math.min(0.999, l.alpha) : 1); g.uniform1f(at.cut, l.cut);
        g.uniformMatrix4fv(at.m, false, one.m); g.uniformMatrix3fv(at.nm, false, normals(one.m)); bones(one, at); go(one);
      };
      for (const one of v.list) if (!one.look.clear) one_of(one);
      g.enable(g.BLEND); g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA); g.depthMask(false);
      if (v.floor !== undefined) { const k = r * 3, [x, , z] = v.middle; g.uniform1f(at.floor_, 1); g.uniform4f(at.spot, x, z, r * 0.62, 0); const m = new Float32Array([k * 2, 0, 0, 0, 0, 1, 0, 0, 0, 0, k * 2, 0, x, v.floor - 0.5, z, 1]); g.uniformMatrix4fv(at.m, false, m); g.uniformMatrix3fv(at.nm, false, normals(m)); g.uniform1i(at.skin, 0); const s = shape("lid", () => cap(4, 0.5)); go({ s }); g.uniform1f(at.floor_, 0); }
      for (const one of clear) one_of(one);
      g.depthMask(true); g.bindVertexArray(null);
    }
    return { draw, solids, placed, AIRS, forget: () => {} };
  };
  M.wanted = wanted; M.rgb = rgb;

  // a scene of std.draw with shadows: the light and what is around come from the colour of the background
  M.scene = (item, f, textures, again) => {
    if (item.space === undefined) item.space = M.space(item.el, textures);
    const s = item.space; if (!s) return false;
    const back = rgb(item.background), b = lin(back), cam = item.camera, bright = Math.max(0.12, (b[0] + b[1] + b[2]) / 3), way = norm(cam.to.map((x, i) => x - cam.at[i])), long = Math.hypot(...cam.to.map((x, i) => x - cam.at[i])), reach = Math.max(6, Math.min(40, long * 1.5));
    const soft = b.map((x) => 0.16 + 0.5 * x + 0.1 * bright), k = 2.7 + 1.1 * bright;
    const air = [soft.map((x) => x * 0.9), soft.map((x) => x * 0.72), soft.map((x) => x * 0.34), [k * 1.06, k, k * 0.9], 0.3];
    s.draw({ w: item.el.width, h: item.el.height, camera: cam, list: s.solids(f, item.texts, performance.now() / 1000, again), sun: item.light, air, back, fog: item.fog, shadows: item.shadows !== false, middle: cam.at.map((x, i) => x + way[i] * Math.min(long, reach)), reach });
    return true;
  };

  // ---- ui.model: a thing in the page that turns by itself, with the scroll or under the hand
  M.up("[data-model]", (box) => {
    const d = box.dataset, canvas = document.createElement("canvas"), steps = JSON.parse(d.steps || "[]"), turn = d.turn, say = () => { box.dataset.plain = ""; canvas.remove(); };
    canvas.setAttribute("aria-hidden", "true"); box.append(canvas);
    let space = null, shown = false, asked = false, last = 0, spin = 0, push = 0, held = null, at = null, w = 0, h = 0, share = 1, slow = 0;
    try { space = M.space(canvas); } catch (e) { console.error(e); }
    if (!space) { say(); return; }
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); space = null; }); canvas.addEventListener("webglcontextrestored", () => { space = M.space(canvas); ask(); });
    const own = d.shapes ? (() => { const raw = atob(d.shapes), b = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i++) b[i] = raw.charCodeAt(i); return [new Float32Array(b.buffer, 0, raw.length >> 2), JSON.parse(d.texts)]; })() : null;
    const place = d.model, air = space.AIRS[d.light] || space.AIRS.studio;
    // the reach of the solids: a ball around all of them
    let ball = [[0, 0, 0], 1], low = -0.5;
    if (own) { const f = own[0], lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9]; for (let i = 0; i + 16 < f.length; i += 17) for (let k = 0; k < 3; k++) { const r = (f[i] === 5 ? [f[i + 4], f[i + 5], f[i + 4]] : [f[i + 4], f[i + 5], f[i + 6]])[k] / 2, x = f[i] === 5 && f[i + 7] ? f[i + 4] / 2 : r; lo[k] = Math.min(lo[k], f[i + 1 + k] - x); hi[k] = Math.max(hi[k], f[i + 1 + k] + x); } ball = [lo.map((x, k) => (x + hi[k]) / 2), Math.hypot(...lo.map((x, k) => hi[k] - x)) / 2]; low = lo[1]; }
    const pin = () => box.closest("[data-pin]");
    const far = () => { const p = pin(), r = (p || box).getBoundingClientRect(), all = p ? Math.max(1, r.height - innerHeight) : r.height + innerHeight; return Math.max(0, Math.min(1, (p ? -r.top : innerHeight - r.top) / all)); };
    const PLAIN = { turn: 0, tilt: 8, near: 1, right: 0, up: 0 };
    const wish = () => {
      if (steps.length < 2) { const s = { ...PLAIN, turn: -28, ...steps[0] }; if (turn === "scroll" && !calm) s.turn += far() * 360; return s; }
      const p = (calm ? 0 : far()) * (steps.length - 1), i = Math.min(steps.length - 2, Math.floor(p)), x = p - i, f = x * x * (3 - 2 * x), a = { ...PLAIN, ...steps[i] }, b = { ...PLAIN, ...steps[i + 1] }, out = {};
      for (const k in PLAIN) out[k] = a[k] + (b[k] - a[k]) * f; return out;
    };
    const frame = (now) => {
      asked = false; if (!shown || !space || !box.isConnected) return;
      const gap = Math.min(100, now - last), dt = gap / 1000; last = now;
      if (gap > 24 && gap < 100) { if (++slow > 6 && share > 0.5) { slow = 0; share = Math.max(0.5, share * 0.8); } } else slow = Math.max(0, slow - 0.5);
      const dense = Math.min(2, devicePixelRatio || 1) * share, nw = Math.max(1, Math.round(box.clientWidth * dense)), nh = Math.max(1, Math.round(box.clientHeight * dense)); if (nw !== w || nh !== h) { w = canvas.width = nw; h = canvas.height = nh; }
      const to = wish(); if (!at || calm) at = to; else { const k = 1 - Math.exp(-dt * 7); for (const x in to) at[x] += (to[x] - at[x]) * k; }
      if (turn === "slow" && !held && !calm) spin += dt * 16; if (!held) { spin += push * dt; push *= Math.exp(-dt * 2.2); }
      const one = own ? null : wanted(place, ask), yaw = (at.turn + spin) * Math.PI / 180, tip = at.tilt * Math.PI / 180;
      if (!own && one.wrong) { say(); return; }
      let list = [], middle = [0, 0, 0], reach = 1, floor = -0.5;
      if (own) { list = space.solids(own[0], own[1], now / 1000, ask); middle = ball[0]; reach = ball[1]; floor = low; }
      else if (one.got) { const size = 2 / Math.hypot(...one.got.size) * Math.max(...one.got.size); list = space.placed(one.got, unit(), size, d.play || (one.got.names.length ? "*" : ""), calm ? 0 : now / 1000, null); floor = -one.got.size[1] / Math.hypot(...one.got.size); }
      // the camera goes around the thing, so its light stays on the side of the reader: the light turns with the camera
      const wide = w / h, angle = 28, dist = reach * 1.04 / Math.sin(angle * Math.PI / 360) / Math.min(1, wide) / at.near, cy = Math.cos(tip), eye = [Math.sin(-yaw) * cy, Math.sin(tip), Math.cos(-yaw) * cy], right = [Math.cos(-yaw), 0, -Math.sin(-yaw)];
      const aim = middle.map((x, i) => x - right[i] * at.right * reach * 2 - (i === 1 ? at.up * reach * 2 : 0)), sun = [0.55, 0.9, 0.65], light = [sun[0] * right[0] + sun[2] * Math.sin(-yaw), sun[1], sun[0] * right[2] + sun[2] * Math.cos(-yaw)];
      space.draw({ w, h, camera: { at: aim.map((x, i) => x + eye[i] * dist), to: aim, angle }, list, sun: light, air, back: null, shadows: true, middle, reach: reach * 1.5, floor: d.shadow === "no" || tip < 0 ? undefined : floor });
      if (list.length && !("ready" in d)) box.dataset.ready = "";
      box.dataset.frames = Number(d.frames || 0) + 1;
      const rest = Object.keys(to).every((x) => Math.abs(to[x] - at[x]) < 0.002) && Math.abs(push) < 0.5 && !(turn === "slow") && !(one && one.got && one.got.names.length);
      if (!calm && !rest) ask();
    };
    function ask() { if (!asked) { asked = true; requestAnimationFrame(frame); } }
    if (turn !== "still") {
      const hand = turn !== "scroll" || steps.length < 2;
      if (hand) {
        canvas.style.cursor = "grab"; canvas.style.touchAction = "pan-y";
        canvas.addEventListener("pointerdown", (e) => { held = [e.clientX, e.timeStamp]; push = 0; canvas.setPointerCapture(e.pointerId); canvas.style.cursor = "grabbing"; });
        canvas.addEventListener("pointermove", (e) => { if (!held) return; const x = (e.clientX - held[0]) * 0.45; spin += x; push = x * 1000 / Math.max(8, e.timeStamp - held[1]); held = [e.clientX, e.timeStamp]; ask(); });
        const free = () => { held = null; canvas.style.cursor = "grab"; if (calm) push = 0; ask(); }; canvas.addEventListener("pointerup", free); canvas.addEventListener("pointercancel", free);
        box.tabIndex = 0; box.addEventListener("keydown", (e) => { const x = { ArrowLeft: -15, ArrowRight: 15 }[e.key]; if (x) { e.preventDefault(); spin += x; ask(); } });
      }
      addEventListener("scroll", () => { if (shown) ask(); }, { passive: true });
    }
    new IntersectionObserver((all) => { shown = all[all.length - 1].isIntersecting; if (shown) { last = performance.now(); ask(); } }, { rootMargin: "100px" }).observe(box);
    new ResizeObserver(() => { if (shown) ask(); }).observe(box);
  });
})();
