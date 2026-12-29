"""Generate self-contained HTML5 Canvas worlds from YumiScript scene descriptions."""
from dataclasses import dataclass, field
from html import escape
import json
import math
import re


@dataclass(repr=False)
class World:
    title: str
    width: int
    height: int
    scenes: dict = field(default_factory=dict)

    def __repr__(self):
        return "<World>"


def _check_world(value):
    # a non-world used to reach `world.width` and raise a Python AttributeError that no YumiScript program can catch
    if not isinstance(value, World):
        raise ValueError("expected a game world")


def world(title, width=640, height=400):
    if not isinstance(title, str) or not all(type(v) is int and 16 <= v <= 4096 for v in (width, height)):
        raise ValueError("expected a title and canvas dimensions between 16 and 4096")
    return World(title, width, height)


def sprite(world, scene, role, x, y, width, height, color):
    _check_world(world)
    if not isinstance(scene, str) or role not in {"player", "wall", "coin"}:
        raise ValueError("invalid scene or sprite role")
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y, width, height)):
        raise ValueError("expected finite sprite coordinates")
    if min(x, y) < 0 or min(width, height) <= 0 or x + width > world.width or y + height > world.height:
        raise ValueError("sprite exceeds world bounds")
    if not isinstance(color, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
        raise ValueError("expected a #RRGGBB colour")
    world.scenes.setdefault(scene, []).append(dict(role=role, x=x, y=y, w=width, h=height, color=color))


ENGINE = """const data=JSON.parse(document.querySelector('#world').textContent);
const canvas=document.querySelector('canvas'), ctx=canvas.getContext('2d');
const info=document.querySelector('output'), held=new Set();
const W=canvas.width, H=canvas.height, calm=matchMedia('(prefers-reduced-motion: reduce)').matches;
const fresh=()=>JSON.parse(JSON.stringify(data));
let index=0, world=fresh(), score=0, last=0, target=null, sound=null, over=false, look=[1,0], sparks=[];
const keys=['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'];
function sharp(){const k=Math.min(3,window.devicePixelRatio||1)*Math.max(1,canvas.clientWidth/W);
if(Math.abs(canvas.width-W*k)>1){canvas.width=Math.round(W*k);canvas.height=Math.round(H*k);}ctx.setTransform(canvas.width/W,0,0,canvas.height/H,0,0);}
function unlock(){if(!sound && window.AudioContext) sound=new AudioContext();if(sound && sound.state==='suspended') sound.resume().catch(()=>{});}
function again(){if(!over)return false;over=false;world=fresh();index=0;score=0;last=0;target=null;requestAnimationFrame(frame);return true;}
window.addEventListener('keydown',e=>{if(keys.includes(e.key)){e.preventDefault();held.add(e.key);unlock();}
if(e.key===' '||e.key==='Enter'){if(again())e.preventDefault();}});
window.addEventListener('keyup',e=>held.delete(e.key));
window.addEventListener('blur',()=>{held.clear();target=null;});
function aim(e){const box=canvas.getBoundingClientRect();target=[(e.clientX-box.left)*W/box.width,(e.clientY-box.top)*H/box.height];}
canvas.addEventListener('pointerdown',e=>{unlock();if(!again())aim(e);});
canvas.addEventListener('pointermove',e=>{if(e.buttons)aim(e);});
function beep(){if(!sound || sound.state!=='running')return;
for(const [pitch,wait] of [[560,0],[840,.07]]){const tone=sound.createOscillator(),gain=sound.createGain(),at=sound.currentTime+wait;
tone.frequency.value=pitch;gain.gain.setValueAtTime(.05,at);gain.gain.exponentialRampToValueAtTime(.001,at+.12);
tone.connect(gain);gain.connect(sound.destination);tone.start(at);tone.stop(at+.13);}}
function overlaps(a,b){return a.x<b.x+b.w && a.x+a.w>b.x && a.y<b.y+b.h && a.y+a.h>b.y;}
function block(x,y,w,h,r,color){ctx.fillStyle=color;ctx.beginPath();ctx.roundRect(x,y,w,h,Math.min(r,w/2,h/2));ctx.fill();}
function draw(items,p,now,dt){
sharp();ctx.fillStyle='#111826';ctx.fillRect(0,0,W,H);
ctx.fillStyle='#1c2638';for(let x=20;x<W;x+=24)for(let y=20;y<H;y+=24)ctx.fillRect(x,y,2,2);
for(const s of items)if(s.role==='wall'){block(s.x,s.y+3,s.w,s.h,5,'#070b13');block(s.x,s.y,s.w,s.h,5,s.color);block(s.x+3,s.y+2,s.w-6,2,1,'#ffffff55');}
for(const s of items)if(s.role==='coin' && !s.taken){const t=calm?0:now/500+s.x,x=s.x+s.w/2,y=s.y+s.h/2+Math.sin(t*2)*(calm?0:2),k=.55+.45*Math.abs(Math.cos(t));
const shine=ctx.createRadialGradient(x,y,1,x,y,s.w*2.2);shine.addColorStop(0,s.color+'66');shine.addColorStop(1,s.color+'00');ctx.fillStyle=shine;ctx.fillRect(x-s.w*2.2,y-s.w*2.2,s.w*4.4,s.w*4.4);
ctx.fillStyle=s.color;ctx.beginPath();ctx.ellipse(x,y,s.w/2*k,s.h/2,0,0,7);ctx.fill();ctx.fillStyle='#ffffff99';ctx.beginPath();ctx.ellipse(x-s.w*.12*k,y-s.h*.14,s.w*.1*k,s.h*.17,0,0,7);ctx.fill();}
for(const s of sparks){s.life-=dt*1.8;s.x+=s.dx*dt;s.y+=s.dy*dt;s.dy+=160*dt;if(s.life>0){ctx.globalAlpha=s.life;block(s.x-2,s.y-2,4,4,2,s.color);}}
ctx.globalAlpha=1;sparks=sparks.filter(s=>s.life>0);
block(p.x+1,p.y+p.h-2,p.w-2,5,3,'#070b13');block(p.x,p.y,p.w,p.h,p.w*.36,p.color);
for(const side of [-1,1]){const x=p.x+p.w*(.5+side*.2+look[0]*.1),y=p.y+p.h*(.42+look[1]*.1);
ctx.fillStyle='#0b1220';ctx.beginPath();ctx.ellipse(x,y,p.w*.09,p.h*.13,0,0,7);ctx.fill();}}
function frame(now){
const dt=Math.min(.04,(now-(last||now))/1000);last=now;
const [name,items]=world[index],p=items.find(s=>s.role==='player');
let dx=Number(held.has('ArrowRight'))-Number(held.has('ArrowLeft'));
let dy=Number(held.has('ArrowDown'))-Number(held.has('ArrowUp'));
if(dx||dy)target=null;
if(target){dx=target[0]-p.x-p.w/2;dy=target[1]-p.y-p.h/2;if(Math.hypot(dx,dy)<4){target=null;dx=0;dy=0;}}
const norm=Math.hypot(dx,dy)||1;if(dx||dy)look=[dx/norm,dy/norm];
for(const [axis,delta,limit] of [['x',dx,W-p.w],['y',dy,H-p.h]]){
const old=p[axis];p[axis]=Math.min(limit,Math.max(0,old+delta/norm*dt*160));
if(items.some(s=>s.role==='wall' && overlaps(p,s)))p[axis]=old;}
for(const s of items)if(s.role==='coin' && !s.taken && overlaps(p,s)){s.taken=true;score++;beep();
if(!calm)for(let i=0;i<14;i++)sparks.push({x:s.x+s.w/2,y:s.y+s.h/2,dx:Math.cos(i)*90,dy:Math.sin(i)*90-40,life:1,color:s.color});}
draw(items,p,now,dt);
info.textContent=name+' · '+score;
if(!items.some(s=>s.role==='coin' && !s.taken) && !sparks.length){
if(index+1===world.length){info.textContent+=' · Finished';over=true;
ctx.fillStyle='#0b1220cc';ctx.fillRect(0,0,W,H);ctx.fillStyle='#fff';ctx.textAlign='center';
ctx.font='700 '+Math.round(H*.13)+'px system-ui';ctx.fillText('Well done!',W/2,H*.5);
ctx.font=Math.round(H*.065)+'px system-ui';ctx.fillStyle='#c5cfe2';ctx.fillText('Tap or press Space to play again',W/2,H*.64);return;}
index++;target=null;}
requestAnimationFrame(frame);}
requestAnimationFrame(frame);"""

STYLE = ":root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;display:flex;flex-direction:column;justify-content:center;gap:16px;max-width:920px;margin:0 auto;padding:24px 16px;font:17px/1.5 system-ui,sans-serif;color:#eef2fa}html{background:radial-gradient(80vw 60vh at 15% -10%,#2b3a6e88,#0000),radial-gradient(70vw 60vh at 110% 110%,#17605355,#0000),#0a0e17}header{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 20px}h1{margin:0;font-size:clamp(28px,7vw,46px);line-height:1.1;letter-spacing:-.03em}output{padding:6px 16px;border-radius:99px;background:#1a2334;border:1px solid #2c3850;font-weight:600;font-variant-numeric:tabular-nums}canvas{display:block;width:100%;height:auto;touch-action:none;border-radius:20px;border:1px solid #2c3850;box-shadow:0 24px 70px #000a}p{margin:0;color:#a9b5cb;text-align:center}"


def page(world):
    _check_world(world)
    if not world.scenes or any(sum(s["role"] == "player" for s in sprites) != 1
                               or not any(s["role"] == "coin" for s in sprites)
                               for sprites in world.scenes.values()):
        raise ValueError("each scene needs one player and at least one coin")
    data = json.dumps(list(world.scenes.items()), allow_nan=False).replace("<", "\\u003c")
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(world.title)}</title><style>' + STYLE + f'canvas,header{{width:100%;max-width:calc(74dvh*{world.width}/{world.height});margin:0 auto}}</style>'
            f'<header><h1>{escape(world.title)}</h1><output></output></header>'
            f'<canvas width="{world.width}" height="{world.height}"></canvas><p>Arrow keys or tap to move.</p>'
            f'<script type="application/json" id="world">{data}</script><script>{ENGINE}</script>')


BINDINGS = {"world": world, "sprite": sprite, "page": page}
