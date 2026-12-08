# Faceless Video Maker

Turn a short script into a finished narrated video, with no camera, no microphone and no paid tools:

- **Voice**: free neural text-to-speech ([edge-tts](https://github.com/rany2/edge-tts)), one take per line so timing is exact.
- **Pictures**: public-domain art fetched from Wikimedia Commons, with credits saved for you.
- **Motion**: Ken Burns pans and zooms, crossfades, a warm film grade and a vignette (OpenCV).
- **Captions**: burned-in, word-chunked, timed to the voice.
- **Music** (optional): your background track, ducked under the voice and loudness-normalised to -14 LUFS.
- **Formats**: 9:16 Shorts/Reels or 16:9 YouTube.

## Requirements

- Python 3.10+
- [ffmpeg](https://ffmpeg.org/download.html) on your PATH (`ffmpeg -version` should work)

```powershell
git clone https://github.com/ashish20007/faceless-video-maker
cd faceless-video-maker
pip install -r requirements.txt
```

## Quick start

```powershell
cd example
python ../fetch_images.py queries.json     # downloads public-domain paintings into example/img
cd ..
python make_video.py example/script.json   # writes example/out/empires.mp4
```

## Write your own video

**1. List the pictures you need** in a `queries.json`. Each name is a Wikimedia search:

```json
{ "per": 2, "queries": { "throne": "throne room palace painting", "storm": "shipwreck storm painting" } }
```

Run `python fetch_images.py queries.json`. This saves `img/throne_0.jpg`, `img/throne_1.jpg` and so on, plus `img/credits.json` with each image's title, licence, author and page. Only public-domain and CC0 images at least 1500x900 are kept. You can also drop in your own pictures named `<name>_0.jpg`, `<name>_1.png` and so on.

**2. Write the script** as `script.json`:

```json
{
  "out": "out/video.mp4",
  "format": "short",
  "voice": "en-US-ChristopherNeural",
  "rate": "-6%",
  "pitch": "-6Hz",
  "music": "music/bed.mp3",
  "hook": ["BIG TITLE", "TWO LINES"],
  "images": "img",
  "lines": [
    { "say": "One sentence of narration.", "img": ["throne"] },
    { "say": "Another sentence, shown over two pictures.", "img": ["storm", "throne"] }
  ]
}
```

| Field | Meaning |
|---|---|
| `format` | `short` (1080x1920) or `landscape` (1920x1080). Or give `w` and `h`. |
| `voice`, `rate`, `pitch` | Any voice from `edge-tts --list-voices`. |
| `music` | Optional. It loops if it's shorter than the video. |
| `hook` | Optional. A big title over the first 2.6 seconds. |
| `img` | Names of the pictures for that line. The line's time is split evenly between them. Using a name again takes its next picture. |
| `encoder` | `x264` (CPU, default) or `nvenc` (NVIDIA GPU, faster). |

**3. Render**: `python make_video.py script.json`

## Advanced: render a plan directly

`make_video.py` writes `<script>_work/plan.json` and passes it to `render.py`. You can write or edit a plan yourself for full control: shot timing, camera moves (`in`, `out`, `left`, `right`, `up`, `down`, `still`), a `focus` point, video clips (`"vid"` instead of `"img"`), a `scan` light sweep, a dust overlay video, and caption style.

```powershell
python render.py my_plan.json
```

## Re-time captions to a new recording

If you record your own voice for an existing `.srt`:

```powershell
python tools/words.py my_voice.mp3            # word timestamps (needs faster-whisper)
python tools/align.py old.srt my_voice.mp3.words.json new.srt
```

## Licences

- The code is MIT. See [LICENSE](LICENSE).
- Check each image's licence in `credits.json` before you publish. Crediting public-domain works is good practice.
- Make sure you have the rights to any music you add.
