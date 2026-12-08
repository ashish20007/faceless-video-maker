# Renders a plan (shots of still images or clips with Ken Burns moves, crossfades, colour grade,
# captions, optional title, dust overlay and scan effect) to a video file with ffmpeg.
#   python render.py plan.json
# Paths inside the plan are relative to the plan file's folder. See README.md for the plan format.
import json, math, subprocess, sys, os, re
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

P = json.load(open(sys.argv[1], encoding="utf-8"))
W, H, FPS = P["w"], P["h"], 30
XF = 0.8                                   # crossfade seconds
DUR = P["duration"]
ROOT = os.path.dirname(os.path.abspath(sys.argv[1]))
os.chdir(ROOT)
k = H / 2160                               # font scale vs 4K landscape height
if H > W: k = W / 2160

def ease(p): return 0.5 - 0.5 * math.cos(math.pi * min(max(p, 0), 1))

_cache = {}
def load(name):
    if name not in _cache:
        if len(_cache) > 6: _cache.pop(next(iter(_cache)))
        path = name if os.path.exists(name) else os.path.join("img", name)
        im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR) if os.path.exists(path) else None
        assert im is not None, f"cannot read image {name}"
        _cache[name] = im
    return _cache[name]

_caps = {}
def vid_frame(path, t):
    # sequential reader per file; t = seconds into the clip (loops)
    c = _caps.get(path)
    if c is None:
        cap = cv2.VideoCapture(path); c = _caps[path] = {"cap": cap, "fps": cap.get(5) or 30, "n": int(cap.get(7)), "i": -1, "fr": None}
    want = int(t * c["fps"]) % max(c["n"] - 1, 1)
    if want < c["i"] or want > c["i"] + 30: c["cap"].set(1, want); c["i"] = want - 1
    while c["i"] < want:
        ok, fr = c["cap"].read(); c["i"] += 1
        if not ok: c["cap"].set(1, 0); c["i"] = 0; ok, fr = c["cap"].read()
        c["fr"] = fr
    return c["fr"]

def shot_frame(s, t):
    im = vid_frame(s["vid"], s.get("ss", 0) + t - s["t0"] + XF / 2) if "vid" in s else load(s["img"])
    ih, iw = im.shape[:2]
    p = ease((t - s["t0"] + XF / 2) / (s["t1"] - s["t0"] + XF))
    ar = W / H
    cw, ch = (iw, iw / ar) if iw / ih < ar else (ih * ar, ih)      # largest crop with output aspect
    move = s.get("move", "in")
    z0, z1 = {"in": (1.0, 1.15), "out": (1.15, 1.0), "still": (1.0, 1.0)}.get(move, (1.08, 1.08))   # still: full frame (HUD clips)
    z = z0 + (z1 - z0) * p
    cw2, ch2 = cw / z, ch / z
    fx, fy = s.get("focus", [0.5, 0.5])
    cx, cy = fx * iw, fy * ih
    sx, sy = (iw - cw2) / 2, (ih - ch2) / 2                          # slack around center
    span = 0.8
    if move == "left":  cx = iw / 2 + sx * span * (0.5 - p) * 2 * -1
    if move == "right": cx = iw / 2 + sx * span * (p - 0.5) * 2 * -1
    if move == "up":    cy = ih / 2 + sy * span * (0.5 - p) * 2 * -1
    if move == "down":  cy = ih / 2 + sy * span * (p - 0.5) * 2 * -1
    cx = min(max(cx, cw2 / 2), iw - cw2 / 2); cy = min(max(cy, ch2 / 2), ih - ch2 / 2)
    sc = W / cw2
    M = np.float32([[sc, 0, W / 2 - cx * sc], [0, sc, H / 2 - cy * sc]])
    interp = cv2.INTER_AREA if sc < 1 else cv2.INTER_CUBIC
    return cv2.warpAffine(im, M, (W, H), flags=cv2.INTER_LINEAR if sc < 1 else cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)

def scan_fx(f, p):
    y = int(p * H)
    band = int(140 * k)
    y0, y1 = max(0, y - band), min(H, y + 8)
    if y1 > y0:
        a = np.linspace(0, 0.35, y1 - y0, dtype=np.float32)[:, None, None]
        gold = np.array([60, 190, 255], np.float32)                  # BGR
        f[y0:y1] = (f[y0:y1] * (1 - a) + gold * a).astype(np.uint8)
    cv2.line(f, (0, y), (W, y), (120, 220, 255), max(2, int(4 * k)), cv2.LINE_AA)
    return f

# grade: warm, slightly crushed, vignette
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
VIG = np.clip(1.15 - 0.55 * r ** 1.8, 0.35, 1.0)[..., None].astype(np.float32)
del yy, xx, r
x = np.arange(256, dtype=np.float32) / 255
curve = np.clip((x - 0.03) / 0.97, 0, 1) ** 1.08
LUT = np.stack([np.clip(curve * 0.92, 0, 1), np.clip(curve * 0.98, 0, 1), np.clip(curve * 1.04, 0, 1)], -1)  # B,G,R
LUT = (LUT * 255).astype(np.uint8).reshape(256, 1, 3)

# captions: split SRT sentences into short chunks, prerender each
FONT_DIRS = ["", "C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/", "/Library/Fonts/", "/System/Library/Fonts/Supplemental/"]
def font(name, size):
    """Load a TrueType font by path or file name; falls back to a common bold font."""
    for d in FONT_DIRS:
        for n in (name, "georgiab.ttf", "DejaVuSerif-Bold.ttf", "Georgia Bold.ttf"):
            try: return ImageFont.truetype(d + n, int(size))
            except OSError: pass
    return ImageFont.load_default(int(size))
def text_img(lines, f, fill, stroke=0, shadow=True, spacing=1.25):
    asc, desc = f.getmetrics(); lh = int((asc + desc) * spacing)
    ws = [f.getbbox(l)[2] for l in lines]
    pad = int(40 * k)
    im = Image.new("RGBA", (max(ws) + 2 * pad, lh * len(lines) + 2 * pad), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(sh)
        for i, l in enumerate(lines): d.text(((im.width - ws[i]) / 2, pad + i * lh), l, font=f, fill=(0, 0, 0, 230))
        im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(10 * k)))
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        d.text(((im.width - ws[i]) / 2, pad + i * lh), l, font=f, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    a = np.array(im); return a[..., [2, 1, 0]].astype(np.float32), a[..., 3:].astype(np.float32) / 255

def srt(path, offset):
    out = []
    for b in open(path, encoding="utf-8").read().strip().split("\n\n"):
        l = b.split("\n"); a, z = l[1].split(" --> ")
        ts = lambda s: int(s[:2]) * 3600 + int(s[3:5]) * 60 + float(s[6:].replace(",", "."))
        out.append((ts(a) + offset, ts(z) + offset, " ".join(l[2:])))
    return out

caps = []
cs = P.get("captions")
if cs:
    f = font(cs.get("font", "georgiab.ttf"), cs["size"] * k)
    for i, (a, z, txt) in enumerate(srt(cs["srt"], P["voice_offset"])):
        if i in cs.get("skip", []): continue
        words = txt.split(); n = cs["words"]
        chunks = [words[j:j + n] for j in range(0, len(words), n)]
        if len(chunks) > 1 and len(chunks[-1]) <= 2: last = chunks.pop(); chunks[-1] += last
        total = sum(len(" ".join(c)) for c in chunks); t = a
        for c in chunks:
            d = (z - a) * len(" ".join(c)) / total
            line = " ".join(c)
            lines = [line] if len(c) <= cs.get("per_line", 99) else [" ".join(c[:len(c) // 2 + len(c) % 2]), " ".join(c[len(c) // 2 + len(c) % 2:])]
            rgb, al = text_img(lines, f, (255, 244, 220, 255), stroke=int(cs.get("stroke", 0) * k))
            caps.append((t, t + d, rgb, al)); t += d

title = None
if P.get("title"):
    T = P["title"]
    rgb, al = text_img(T["lines"], font(T.get("font", "georgia.ttf"), T["size"] * k), (226, 186, 110, 255), spacing=1.15)
    title = (T["t0"], T["t1"], rgb, al)

def paste(f, rgb, al, cx, cy, op):
    h, w = al.shape[:2]; x0, y0 = int(cx - w / 2), int(cy - h / 2)
    x1, y1 = min(W, x0 + w), min(H, y0 + h); sx0, sy0 = max(0, -x0), max(0, -y0); x0, y0 = max(0, x0), max(0, y0)
    a = al[sy0:sy0 + y1 - y0, sx0:sx0 + x1 - x0] * op
    reg = f[y0:y1, x0:x1].astype(np.float32)
    f[y0:y1, x0:x1] = (reg * (1 - a) + rgb[sy0:sy0 + y1 - y0, sx0:sx0 + x1 - x0] * a).astype(np.uint8)

shots = P["shots"]
dust = P.get("dust")
vf = "format=yuv420p"
inputs = ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
if dust:
    inputs += ["-stream_loop", "-1", "-i", dust]
    vf = f"[1:v]scale={W}:{H},format=gbrp,setpts=PTS-STARTPTS[d];[0:v]format=gbrp[v];[v][d]blend=all_mode=screen:all_opacity={P.get('dust_op', 0.18)},format=yuv420p[o]"
ST = P.get("start", 0)
cmd = ["ffmpeg", "-y", "-v", "error"] + inputs + ["-ss", str(ST), "-i", P["audio"]]
cmd += (["-filter_complex", vf, "-map", "[o]"] if dust else ["-vf", vf, "-map", "0:v"])
ENCODERS = {   # "encoder" in the plan: x264 (CPU, works everywhere) or nvenc (NVIDIA GPU, much faster)
    "x264": ["-c:v", "libx264", "-preset", "medium", "-crf", "18"],
    "nvenc": ["-c:v", "hevc_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "19", "-b:v", P.get("bitrate", "45M"), "-maxrate", "80M", "-tag:v", "hvc1"],
}
cmd += ["-map", f"{2 if dust else 1}:a"] + ENCODERS[P.get("encoder", "x264")]
cmd += ["-c:a", "aac", "-b:a", "320k", "-t", str(DUR - ST), "-movflags", "+faststart", P["out"]]
ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
N = int(DUR * FPS)
for i in range(int(ST * FPS), N):
    t = i / FPS
    acc, wsum = None, 0.0
    for s in shots:
        if s["t0"] - XF / 2 <= t < s["t1"] + XF / 2:
            w = min(1.0, (t - (s["t0"] - XF / 2)) / XF, ((s["t1"] + XF / 2) - t) / XF)
            if s is shots[0] and t < s["t0"] + XF / 2: w = 1.0
            if s is shots[-1] and t > s["t1"] - XF / 2: w = 1.0
            fr = shot_frame(s, t)
            if s.get("fx") == "scan": fr = scan_fx(fr, (t - s["t0"]) / (s["t1"] - s["t0"]))
            if s.get("ember"):
                e = cv2.resize(vid_frame(P["ember"], t), (W, H)).astype(np.float32)
                fr = (255 - (255 - fr.astype(np.float32)) * (255 - e * 0.8) / 255).astype(np.uint8)   # screen blend
            acc = fr.astype(np.float32) * w if acc is None else acc + fr.astype(np.float32) * w; wsum += w
    f = (acc / max(wsum, 1e-6)) if acc is not None else np.zeros((H, W, 3), np.float32)
    f = (f * VIG).astype(np.uint8)
    f = cv2.LUT(f, LUT)
    fade = min(1.0, t / 0.8, (DUR - t) / 1.5)
    if fade < 1: f = (f * max(fade, 0)).astype(np.uint8)
    if title and title[0] <= t < title[1]:
        op = min(1, (t - title[0]) / 0.8, (title[1] - t) / 0.8)
        f = (f * (1 - 0.55 * op)).astype(np.uint8)
        paste(f, title[2], title[3], W / 2, H * 0.5, op)
    for (a, z, rgb, al) in caps:
        if a <= t < z:
            op = min(1, (t - a) / 0.15, (z - t) / 0.15)
            paste(f, rgb, al, W / 2, H * cs.get("y", 0.86), op); break
    ff.stdin.write(f.tobytes())
    if i % 300 == 0: print(f"{i}/{N}", flush=True)
ff.stdin.close(); ff.wait()
print("done", P["out"], ff.returncode)
