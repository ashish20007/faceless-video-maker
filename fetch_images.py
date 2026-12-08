# Downloads public-domain / CC0 images from Wikimedia Commons, one search per image name.
#   python fetch_images.py queries.json [out_dir]
# queries.json: {"queries": {"throne": "throne room palace painting", ...}, "per": 2, "lic": "public domain|^PD|CC0"}
# Files are saved as <out_dir>/<name>_0.jpg, <name>_1.jpg ...; licence and author go to <out_dir>/credits.json.
import json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
UA = {"User-Agent": "faceless-video-maker/1.0 (https://github.com/ashish20007/faceless-video-maker)"}
API = "https://commons.wikimedia.org/w/api.php"
def get(params, tries=5):
    params.update(format="json")
    for i in range(tries):
        try: return _get(params)
        except urllib.error.HTTPError as e:
            if e.code != 429 or i == tries-1: raise
            time.sleep(30*(i+1))
def _get(params):
    with urllib.request.urlopen(urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers=UA), timeout=60) as r:
        return json.load(r)
LIC = r"public domain|^PD|CC0"
PER = 2
if len(sys.argv) < 2: sys.exit("usage: python fetch_images.py queries.json [out_dir]")
cfg = json.load(open(sys.argv[1], encoding="utf-8")); QUERIES = cfg["queries"]; LIC = cfg.get("lic", LIC); PER = cfg.get("per", PER)
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "img")
os.makedirs(OUT, exist_ok=True)
CRED = os.path.join(OUT, "credits.json")
credits = json.load(open(CRED, encoding="utf-8")) if os.path.exists(CRED) else {}
for key, q in QUERIES.items():
    if any(k.startswith(key + "_") for k in credits): continue
    d = get(dict(action="query", generator="search", gsrsearch=f"filetype:bitmap {q}", gsrnamespace=6, gsrlimit=12,
                 prop="imageinfo", iiprop="url|size|extmetadata", iiurlwidth=1920))
    pages = sorted(d.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    got = 0
    for p in pages:
        ii = p["imageinfo"][0]; md = ii.get("extmetadata", {})
        lic = md.get("LicenseShortName", {}).get("value", "")
        if not re.search(LIC, lic, re.I): continue
        if ii["width"] < 1500 or ii["height"] < 900: continue
        url = ii["url"] if ii.get("size", 0) < 30e6 and ii["url"].lower().endswith((".jpg", ".jpeg", ".png")) else (ii.get("thumburl") or ii["url"])
        ext = os.path.splitext(url)[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".tif", ".tiff"): ext = ".jpg"
        name = f"{key}_{got}{ext}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r: open(os.path.join(OUT, name), "wb").write(r.read())
        except Exception as e:
            print("fail", name, e); time.sleep(30); continue
        credits[name] = {"title": p["title"], "license": lic, "artist": re.sub("<[^>]+>", "", md.get("Artist", {}).get("value", ""))[:120], "page": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(p["title"].replace(" ", "_"))}
        got += 1; time.sleep(3)
        if got == PER: break
    print(key, got, flush=True)
    json.dump(credits, open(CRED, "w", encoding="utf-8"), indent=1)
