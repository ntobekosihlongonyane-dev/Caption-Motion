---
title: Motion Studio
emoji: ✦
colorFrom: green
colorTo: gray
sdk: gradio
app_file: gradio_app.py
pinned: false
---

# Motion — Caption Studio

A local Python video editor for English and German speech, dissolving word-highlight captions, and automatic animated infographics. Built with FastAPI, Faster Whisper, OpenCV, Pillow, and FFmpeg. No paid API is required.

## Start on Windows

Double-click **Start Studio.bat** in this folder. The launcher installs missing Python dependencies, starts the server, and opens **http://127.0.0.1:8765**. Keep its console open while editing. Close the console or press Ctrl+C to stop.

Alternatively:

```powershell
python -m pip install -r requirements.txt
python run.py
```

Python 3.11+ recommended. This installation was tested with Python 3.14 on Windows. For an isolated install, create and activate a virtual environment before installing. FFmpeg is included through imageio-ffmpeg; a separate system installation is unnecessary.

## Workflow

1. Import or drop a video. The app prepares an editing copy; the source is retained.
2. Select auto language detection, English, or German. Choose a speech model and infographic coverage.
3. Select **Generate captions & visuals**. First use downloads the selected multilingual Whisper model from Hugging Face. Subsequent processing runs locally using cached weights. Tiny is the quickest; small/medium are better suited to difficult speech but use more memory and CPU time. Captions and a continuous infographic track are generated together.
4. Play or scrub the composition. Choose 9:16 (1080×1920), 4:5, square, landscape, or original dimensions. Video is fitted without cropping, so other aspect ratios may have borders.
5. Adjust color, infographic style, text size, caption position, word grouping, and dissolve/glow/clean style. Captions default to 70% of the frame height, below center. These settings save automatically.
6. Review individual words and timestamps in **Transcript**. Edit/add/remove infographics and labels in **Infographics**. Click **Save edits** to update the preview. Timestamps are in seconds.
7. **Export video** renders an H.264 MP4 at 30 fps with audio. Download the MP4 or an SRT caption file. Exports bake in animated graphics; video files themselves cannot contain clickable interactions.

## Overlay placement and sound

The original aspect ratio is now the default. No header is added and the video is never shrunk to make room for graphics. Popups use clear areas inside the actual footage, preferring above the head, then the sides and lower frame. Face bounds are checked over the whole popup interval. Graphics shrink or are suppressed if no safe location is available. Missed face detections can still cause overlap; review before sharing.

The default Signature palette uses green #22c55e, white, and charcoal #404040 (black 700). Each infographic has editable label, detail, numerical value, type, preferred position, and scale. Face safety can override a preferred position. Timing remains editable.

Sound effects are synthesized locally: popup transients and whooshes at detected camera moves/cuts. Camera motion uses median optical flow and cut detection; it is heuristic and may miss or misclassify motion. Effects volume and an on/off switch are in Export settings. Effects are mixed into MP4 exports, preserving source stereo audio. The interactive preview plays original audio only. No camera movement is added to the footage.

## Infographics and motion

- Every spoken phrase is turned into an infographic scene. The generator groups speech into natural phrases, classifies each one in English or German, and renders a matching animated card. Nothing spoken is left without a visual; even neutral phrases receive an editorial motion card built from the spoken words themselves.
- Nineteen procedural graphic families are available: growth bars, trend charts, value/currency, big statistics, percentage rings, ideas/lightbulbs, clocks, targets, people, energy bolts, comparisons, multi-step processes, locations, warnings, questions, success checks, calendars, hearts, and pull quotes. Open the **Infographics** tab to switch any scene’s family manually.
- Numbers are only visualised when they were actually spoken. A phrase such as “42 percent” or “€5 million” becomes a percentage ring or a value card with that exact value; charts never invent statistics.
- Three high-end looks are included: **Aurora** (glowing glass), **Noir** (cinematic contrast), and **Studio** (editorial light). Choose one in **Infographic style**.
- Motion is procedural and frame-accurate: spring-eased entrances with overshoot, staggered chart reveals, sweeping progress rings, travelling light sheen, orbiting particles, pulsing rings, animated clocks, gloss highlights, floating icons, and smooth dissolves on exit. Captions also gain a sliding active-word highlight beside the existing dissolve/glow styles.
- Detection is still heuristic: it uses multilingual keyword families and spoken number parsing, not an LLM semantic analysis. Unsupported topics fall back to an editorial card and can be reclassified manually. Review the preview before publishing.
- Effects include fades/dissolve blur, active-word highlights, soft glow, sliding entrances, growing bars, clock motion, orbiting sparks, and animated underlines.
- Imports support arbitrary dimensions and containers/codecs that the bundled FFmpeg can decode, including common MP4, MOV, MKV, WebM, and AVI. Corrupt, encrypted, and unsupported codecs cannot be imported. There is no application upload-size limit; disk, RAM, and processing time are practical limits.
- Output is SDR, 8-bit H.264, square-pixel, constant 30 fps. HDR mastering and original variable-frame-rate preservation are outside this version. Only the first video and first audio stream are used.
- CPU rendering is frame-by-frame and may be slower than real time at 1080p/4K. Original-size export can be expensive for large sources. Preview is capped at a 720-pixel longest side and overlay updates are throttled; final animation renders at 30 fps.
- Auto-detection selects the predominant spoken language; frequent language switching may need manual correction. Silent videos can still be edited manually.
- Projects, uploaded media, editing copies, and exports are stored in `data/<project-id>/`. They survive restarts; in-progress jobs do not. Remove an unwanted project's directory while the server is stopped to reclaim space. One heavy job runs at a time.
- Local-only server binds to 127.0.0.1. It has no authentication and is not intended for public hosting.

## Checks

```powershell
python -m unittest discover -s tests -v
node --check static/app.js
```

## Deploy to Streamlit Community Cloud

The repository includes `streamlit_app.py`, a cloud entrypoint that reuses the
same face-safe popup renderer and MP4 exporter as the local FastAPI Studio.

1. Push this repository to GitHub.
2. Open [share.streamlit.io](https://share.streamlit.io/) and sign in with the
   GitHub account that owns `ntobekosihlongonyane-dev/Caption-Motion`.
3. Choose **New app**, select the `main` branch, and set **Main file path** to
   `streamlit_app.py`.
4. Deploy. The first transcription downloads the selected Whisper model into
   the temporary cloud runtime; later runs in the same runtime reuse it.

Streamlit sessions use temporary storage, so uploaded footage and exports are
session-scoped. Do not place credentials in the repository; use Streamlit
Secrets only if a future integration needs them. The local FastAPI workflow is
unchanged and remains available through `run.py`.

## Deploy as a Gradio Space

`gradio_app.py` is also provided for Hugging Face Spaces. Create a new Space
with the Gradio SDK, point it at this repository, and set the app file to
`gradio_app.py`. The Space uses the same engine as the local editor and keeps
uploaded footage in a temporary session workspace.

Tests cover bilingual infographic rules, complete spoken-phrase coverage, spoken-number metrics, scene timing, caption grouping, headroom geometry, API validation, rendering of every graphic family and theme, and actual FFmpeg export with audio preservation.

Upstream implementation references: [Faster Whisper](https://github.com/SYSTRAN/faster-whisper), [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg).

## Offline reliability update

Generation loads locally cached Whisper models without contacting Hugging Face. If a selected model is unavailable, it falls back to installed base, then tiny. The actual model appears beside the video title. At least one complete cached model is required; new installations must download a Whisper model before offline generation. This supersedes the first-use automatic download instructions above.


## Reference-style popups

Motion Studio generates white-and-green graphics by default. There are no legacy graphics to select. The editor has editable question capsules, sequential answer rails, scored 1–10 rails, seasonal windows, frosted titles and compact property details. It only assigns ratings that were spoken and leaves unclear answers unfilled. Graphics look for space above the speaker, then try the sides when the shot is framed tightly.

**Generate infographics from transcript** rebuilds the track without replacing captions. Open a card’s details to change its template, topic icon, score, answer chips or reveal timing. Export can mix subtle popup and score cues. **Word Focus** captions are text-only and selected for new projects by default.

Legacy project timelines are replaced on first load, with the previous project data saved locally in project-before-social-refresh.json. Source footage and transcript words are preserved. Export the project again to bake the replacement graphics into a new MP4.


Popup scores appear after the spoken number finishes. Unclear list wording stays in sequence and is marked for review. In the Infographics timeline, **Listen** plays the source phrase. Correct its text and choose **Mark wording checked** before exporting. Ordinary speech can produce short verbatim highlights. With silent footage, **Generate scene markers** produces editable labels at detected shot changes without captions or scores.
