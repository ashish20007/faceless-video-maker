# One command from a script to a finished narrated video:
#   script.json -> free neural voice (edge-tts), one take per line -> captions (.srt)
#   -> optional background music, ducked under the voice -> plan.json -> render.py -> video.
#
#   python make_video.py example/script.json
#
# script.json (paths relative to the script's folder):
# {
#   "out": "out/video.mp4",
#   "format": "short" | "landscape",       9:16 1080x1920 or 16:9 1920x1080 (or give "w" and "h")
#   "voice": "en-US-ChristopherNeural",     any voice from:  edge-tts --list-voices
#   "rate": "-6%", "pitch": "-6Hz",
#   "music": "music/bed.mp3",               optional
#   "hook": ["LINE ONE", "LINE TWO"],       optional big title for the first 2.6 s
#   "images": "img",                        folder with the pictures
#   "encoder": "x264" | "nvenc",            CPU (default) or NVIDIA GPU
#   "lines": [{"say": "One sentence.", "img": ["throne", "crown"]}, ...]
# }
# An image name matches the files in the images folder that start with "<name>_" or "<name>.";
# using a name again takes the next match (<name>_0, <name>_1, ...).
import asyncio
import itertools
import json
import os
import subprocess
import sys

import edge_tts

GAP = 0.35          # silence between lines (s)
OFFSET = 0.5        # voice starts this late (s)
TAIL = 1.2          # video keeps running after the last word (s)
FORMATS = {"short": (1080, 1920), "landscape": (1920, 1080)}
MOVES = ["in", "left", "out", "right", "up", "down"]
DUCK = ("[m][vs]sidechaincompress=threshold=0.04:ratio=6:attack=20:release=400[md];"
        "[vm][md]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[o]")


def srt_time(t):
    return "%02d:%02d:%02d,%03d" % (t // 3600, t % 3600 // 60, t % 60, round(t % 1 * 1000) % 1000)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout
    return float(out)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def load_script(path):
    script = json.load(open(path, encoding="utf-8"))
    if not script.get("lines"):
        sys.exit("script.json needs a non-empty \"lines\" list")
    for i, line in enumerate(script["lines"]):
        if not line.get("say", "").strip() or not line.get("img"):
            sys.exit(f"line {i + 1} needs \"say\" text and at least one \"img\" name")
    return script


def image_finder(folder):
    files = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    used = {}

    def find(name):
        matches = [f for f in files if f.startswith(name + "_") or f.startswith(name + ".")]
        if not matches:
            sys.exit(f"no image for \"{name}\" in {folder}")
        k = used.get(name, 0)
        used[name] = k + 1
        return os.path.abspath(os.path.join(folder, matches[k % len(matches)]))
    return find


async def speak(lines, work, voice, rate, pitch):
    for i, line in enumerate(lines):
        await edge_tts.Communicate(line["say"], voice, rate=rate, pitch=pitch).save(os.path.join(work, f"v{i}.mp3"))


def build_voice(script, work):
    """Voice one line at a time so each line's start and end time is exact."""
    asyncio.run(speak(script["lines"], work, script.get("voice", "en-US-ChristopherNeural"),
                      script.get("rate", "+0%"), script.get("pitch", "+0Hz")))
    cues, t = [], 0.0
    with open(os.path.join(work, "list.txt"), "w") as f:
        for i, line in enumerate(script["lines"]):
            d = duration(os.path.join(work, f"v{i}.mp3"))
            cues.append((t, t + d, line["say"]))
            t += d + GAP
            f.write(f"file 'v{i}.mp3'\n")
    with open(os.path.join(work, "voice.srt"), "w", encoding="utf-8") as f:
        for i, (a, z, text) in enumerate(cues):
            f.write(f"{i + 1}\n{srt_time(a)} --> {srt_time(z)}\n{text}\n\n")
    ffmpeg("-f", "concat", "-safe", "0", "-i", os.path.join(work, "list.txt"), "-af", f"apad=pad_dur={GAP}",
           os.path.join(work, "voice.wav"))
    return cues, round(OFFSET + t + TAIL, 2)


def build_mix(script, work, total):
    voice, mix = os.path.join(work, "voice.wav"), os.path.join(work, "mix.wav")
    delay = int(OFFSET * 1000)
    if not script.get("music"):
        ffmpeg("-i", voice, "-af", f"adelay={delay}|{delay},apad,atrim=0:{total},loudnorm=I=-14:TP=-1.5", "-ar", "48000", mix)
        return mix
    graph = (f"[0]adelay={delay}|{delay},apad,atrim=0:{total},loudnorm=I=-16:TP=-2,asplit[vm][vs];"
             f"[1]aloop=loop=-1:size=2e9,atrim=0:{total},loudnorm=I=-24:TP=-3,afade=t=in:d=1,"
             f"afade=t=out:st={max(total - 2, 0)}:d=2[m];" + DUCK)
    ffmpeg("-i", voice, "-i", script["music"], "-filter_complex", graph, "-map", "[o]", "-ar", "48000", mix)
    return mix


def build_shots(script, cues, total):
    """Split each line's time across its images; camera moves cycle so no two shots in a row match."""
    find, moves, shots = image_finder(script.get("images", "img")), itertools.cycle(MOVES), []
    for i, (line, (a, _, _)) in enumerate(zip(script["lines"], cues)):
        start = 0 if i == 0 else OFFSET + a
        end = total if i == len(cues) - 1 else OFFSET + cues[i + 1][0]
        step = (end - start) / len(line["img"])
        for j, name in enumerate(line["img"]):
            shots.append({"t0": round(start + j * step, 3), "t1": round(start + (j + 1) * step, 3),
                          "move": next(moves), "img": find(name)})
    shots[-1]["t1"] = total
    return shots


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: python make_video.py script.json")
    script_path = os.path.abspath(sys.argv[1])
    os.chdir(os.path.dirname(script_path))
    script = load_script(script_path)
    work = os.path.abspath(os.path.splitext(os.path.basename(script_path))[0] + "_work")
    os.makedirs(work, exist_ok=True)
    out = os.path.abspath(script.get("out", "out/video.mp4"))
    os.makedirs(os.path.dirname(out), exist_ok=True)

    cues, total = build_voice(script, work)
    mix = build_mix(script, work, total)
    w, h = (script["w"], script["h"]) if "w" in script else FORMATS[script.get("format", "short")]
    portrait = h > w
    plan = {"w": w, "h": h, "duration": total, "voice_offset": OFFSET, "audio": mix, "out": out,
            "encoder": script.get("encoder", "x264"),
            "captions": {"srt": os.path.join(work, "voice.srt"), "size": 120 if portrait else 110, "words": 4,
                         "per_line": 99, "y": 0.70 if portrait else 0.86, "stroke": 3},
            "shots": build_shots(script, cues, total)}
    if script.get("hook"):
        plan["title"] = {"lines": script["hook"], "size": 170, "t0": 0.2, "t1": 2.8}
    plan_path = os.path.join(work, "plan.json")
    json.dump(plan, open(plan_path, "w", encoding="utf-8"), indent=1)

    print(f"rendering {total}s, {len(plan['shots'])} shots", flush=True)
    render = os.path.join(os.path.dirname(os.path.abspath(__file__)), "render.py")
    subprocess.run([sys.executable, render, plan_path], check=True)
    print("done:", out)


if __name__ == "__main__":
    main()
