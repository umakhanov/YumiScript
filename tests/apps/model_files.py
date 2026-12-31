"""Small models in the form GLB for the tests of ui.model and draw.model, drawn here with numbers: a mill whose sails turn (nodes, materials, a picture, a movement) and a worm that bends
(joints and weights).   python3 model_files.py DIRECTORY   writes mill.glb and worm.glb"""
import json, math, struct, sys, zlib
from pathlib import Path


def png(side, color):
    part = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    rows = b"".join(b"\0" + b"".join(bytes(color(x, y)) for x in range(side)) for y in range(side))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows, 9)) + part(b"IEND", b"")


class File:
    def __init__(self):
        self.data, self.j = b"", {"asset": {"version": "2.0"}, "bufferViews": [], "accessors": [], "meshes": [], "nodes": [], "materials": [], "scene": 0}

    def view(self, data):
        self.data += b"\0" * (-len(self.data) % 4)
        self.j["bufferViews"].append({"buffer": 0, "byteOffset": len(self.data), "byteLength": len(data)}); self.data += data
        return len(self.j["bufferViews"]) - 1

    def numbers(self, rows, kind, code="f", bounds=False):
        flat = [x for r in rows for x in (r if isinstance(r, (list, tuple)) else [r])]
        a = {"bufferView": self.view(struct.pack("<%d%s" % (len(flat), code), *flat)), "componentType": {"f": 5126, "H": 5123, "B": 5121}[code], "count": len(rows), "type": kind}
        if bounds: a["min"], a["max"] = [min(c) for c in zip(*rows)], [max(c) for c in zip(*rows)]
        self.j["accessors"].append(a)
        return len(self.j["accessors"]) - 1

    def mesh(self, place, normal, index, material, at=None, joints=None, weights=None):
        a = {"POSITION": self.numbers(place, "VEC3", bounds=True), "NORMAL": self.numbers(normal, "VEC3")}
        if at: a["TEXCOORD_0"] = self.numbers(at, "VEC2")
        if joints: a["JOINTS_0"], a["WEIGHTS_0"] = self.numbers(joints, "VEC4", "B"), self.numbers(weights, "VEC4")
        self.j["meshes"].append({"primitives": [{"attributes": a, "indices": self.numbers(index, "SCALAR", "H"), "material": material}]})
        return len(self.j["meshes"]) - 1

    def material(self, color, metal=0.0, rough=0.7, **more):
        self.j["materials"].append({"pbrMetallicRoughness": {"baseColorFactor": [*color, 1], "metallicFactor": metal, "roughnessFactor": rough}, **more})
        return len(self.j["materials"]) - 1

    def bytes(self):
        self.data += b"\0" * (-len(self.data) % 4); self.j["buffers"] = [{"byteLength": len(self.data)}]
        text = json.dumps(self.j, separators=(",", ":")).encode(); text += b" " * (-len(text) % 4)
        return struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(self.data)) + struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(self.data), 0x004E4942) + self.data


def lathe(profile, n=32):
    """a body of revolution: profile = [(radius, height)] from below"""
    place, normal, at, index = [], [], [], []
    for k, (r, y) in enumerate(profile):
        (r0, y0), (r1, y1) = profile[max(0, k - 1)], profile[min(len(profile) - 1, k + 1)]; nr, ny = y1 - y0, r0 - r1; l = math.hypot(nr, ny) or 1
        for i in range(n + 1):
            a = i / n * 2 * math.pi; place.append((r * math.sin(a), y, r * math.cos(a))); normal.append((nr / l * math.sin(a), ny / l, nr / l * math.cos(a))); at.append((i / n * 4, y))
    for k in range(len(profile) - 1):
        for i in range(n):
            a = k * (n + 1) + i; b = a + n + 1; index += [a, a + 1, b + 1, a, b + 1, b]
    return place, normal, index, at


def box(w, h, d, x=0, y=0, z=0):
    place, normal, index = [], [], []
    for n, u, v in (((1, 0, 0), (0, 0, -1), (0, 1, 0)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), ((0, 1, 0), (1, 0, 0), (0, 0, -1)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)), ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (-1, 0, 0), (0, 1, 0))):
        s = len(place)
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            p = [(n[i] + u[i] * a + v[i] * b) / 2 for i in range(3)]; place.append((p[0] * w + x, p[1] * h + y, p[2] * d + z)); normal.append(n)
        index += [s, s + 1, s + 2, s, s + 2, s + 3]
    return place, normal, index


def mill():
    f = File()
    bricks = f.view(png(32, lambda x, y: (150, 92, 70) if y % 8 == 0 or (x + (y // 8 % 2) * 8) % 16 == 0 else (226 - y % 5 * 4, 208 - x % 3 * 5, 182)))
    f.j["images"], f.j["textures"] = [{"bufferView": bricks, "mimeType": "image/png"}], [{"source": 0}]
    wall, roof, wood, metal = f.material((1, 1, 1)), f.material((0.62, 0.1, 0.06), rough=0.45), f.material((0.85, 0.72, 0.5)), f.material((0.9, 0.75, 0.3), 1.0, 0.25)
    f.j["materials"][wall]["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
    p, n, i, at = lathe([(0.0, 0), (0.95, 0), (0.92, 0.2), (0.62, 2.4)]); f.mesh(p, n, i, wall, [(u, y * 2) for u, y in at])
    p, n, i, _ = lathe([(0.0, 2.38), (0.78, 2.38), (0.7, 2.55), (0.4, 2.95), (0.0, 3.2)]); f.mesh(p, n, i, roof)
    sails = [[], [], []]
    for k in range(4):
        a = k * math.pi / 2; c, s = math.cos(a), math.sin(a)
        for one in (box(0.07, 1.7, 0.07, 0, 0.85, 0), box(0.42, 1.2, 0.03, 0.24, 1.05, 0)):
            start = len(sails[0]); turn = lambda v: (v[0] * c - v[1] * s, v[0] * s + v[1] * c, v[2])
            sails[0] += [turn(v) for v in one[0]]; sails[1] += [turn(v) for v in one[1]]; sails[2] += [x + start for x in one[2]]
    f.mesh(*sails, wood); f.mesh(*box(0.24, 0.24, 0.5), metal)
    f.j["nodes"] = [{"name": "mill", "children": [1, 2, 3]}, {"mesh": 0}, {"mesh": 1}, {"name": "sails", "translation": [0, 2.45, 0.95], "mesh": 2, "children": [4]}, {"mesh": 3, "translation": [0, 0, -0.12]}]; f.j["scenes"] = [{"nodes": [0]}]
    times = f.numbers([0.0, 1.0, 2.0, 3.0, 4.0], "SCALAR"); turn = f.numbers([(0, 0, math.sin(k * math.pi / 4), math.cos(k * math.pi / 4)) for k in range(5)], "VEC4")
    f.j["animations"] = [{"name": "turn", "samplers": [{"input": times, "output": turn}], "channels": [{"sampler": 0, "target": {"node": 3, "path": "rotation"}}]}]
    return f.bytes()


def worm():
    f = File(); skin = f.material((0.2, 0.75, 0.35), rough=0.35)
    rows = [(0.34 * math.sin(min(1, k / 3) * math.pi / 2) * math.sin(min(1, (24 - k) / 3) * math.pi / 2) + 0.001, k / 24 * 3) for k in range(25)]
    p, n, i, _ = lathe(rows, 24); joints, weights = [], []
    for v in p:
        x = v[1]; a = min(2, int(x)); w = min(1.0, max(0.0, x - a)); joints.append((a, min(2, a + 1), 0, 0)); weights.append((1 - w, w, 0, 0) if a < 2 else (1, 0, 0, 0))
    f.mesh(p, n, i, skin, joints=joints, weights=weights)
    f.j["nodes"] = [{"mesh": 0, "skin": 0}, {"children": [2]}, {"translation": [0, 1, 0], "children": [3]}, {"translation": [0, 1, 0]}]; f.j["scenes"] = [{"nodes": [0, 1]}]
    back = f.numbers([[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -k, 0, 1] for k in range(3)], "MAT4"); f.j["skins"] = [{"joints": [1, 2, 3], "inverseBindMatrices": back}]
    times = f.numbers([0.0, 0.5, 1.5, 2.0], "SCALAR"); bend = f.numbers([(0, 0, math.sin(a), math.cos(a)) for a in (0, 0.4, -0.4, 0)], "VEC4")
    f.j["animations"] = [{"name": "wave", "samplers": [{"input": times, "output": bend}], "channels": [{"sampler": 0, "target": {"node": k, "path": "rotation"}} for k in (2, 3)]}]
    return f.bytes()


if __name__ == "__main__":
    for name, make in (("mill", mill), ("worm", worm)): Path(sys.argv[1], name + ".glb").write_bytes(make())
