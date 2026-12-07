"""Streamlit Cloud entrypoint for Motion Studio.

The original FastAPI editor remains available through ``run.py``. This file
provides a single-session, cloud-friendly workflow for Streamlit Community
Cloud: upload a video, analyse bilingual speech, review the generated
captions/popups, and export an MP4 with the graphics baked into the footage.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

# Streamlit Cloud has no pre-cached Whisper weights. Keep local development
# offline-first while allowing the cloud runtime to download a model once.
os.environ.setdefault("MOTION_LOCAL_ONLY", "0")

import streamlit as st

from app import engine
from app.main import Settings
from app.social import make_social_popups


st.set_page_config(
    page_title="Motion Studio",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_data(show_spinner=False)
def _save_upload(data: bytes, name: str) -> str:
    root = Path(tempfile.mkdtemp(prefix="motion-studio-"))
    source = root / (Path(name).name or "upload.bin")
    source.write_bytes(data)
    return str(source)


def _new_project(source: Path, work: Path) -> dict:
    video = work / "video.mp4"
    meta = engine.normalize(source, video)
    return {
        "id": work.name,
        "name": source.name,
        "meta": meta,
        "words": [],
        "popups": [],
        "faces": [],
        "settings": Settings().model_dump(),
        "language": None,
        "visual_version": 2,
    }


def _progress(label: str):
    bar = st.progress(0, text=label)

    def update(value: float):
        bar.progress(min(1.0, max(0.0, float(value))), text=label)

    return bar, update


def _format_seconds(value: float) -> str:
    minutes, seconds = divmod(max(0.0, float(value)), 60)
    return f"{int(minutes):02d}:{seconds:04.1f}"


st.title("Motion Studio")
st.caption("Face-safe bilingual captions and animated property popups for vertical, square, portrait, and landscape video.")

with st.sidebar:
    st.subheader("1. Import")
    uploaded = st.file_uploader(
        "Upload a video",
        type=["mp4", "mov", "mkv", "webm", "avi", "m4v"],
        help="The source stays in this session's temporary workspace and is never committed to the repository.",
    )
    language = st.selectbox("Speech language", ["auto", "en", "de"], format_func=lambda x: {"auto": "Auto detect", "en": "English", "de": "German"}[x])
    model = st.selectbox("Whisper model", ["tiny", "base", "small"], index=1, help="The first run downloads the selected model on Streamlit Cloud.")
    density = st.slider("Infographic coverage", 0, 2, 1, help="0 = sparse, 2 = dense. Every spoken phrase still receives a readable visual scene.")
    st.divider()
    st.subheader("2. Style")
    theme = st.selectbox("Popup background", ["glass_white", "white_green", "transparent"], format_func=lambda x: {"glass_white": "Glassy white", "white_green": "White + green", "transparent": "Text only"}[x])
    caption_surface = st.selectbox("Caption treatment", ["outline", "shadow", "panel"], format_func=lambda x: {"outline": "Text only · outline", "shadow": "Text only · soft shadow", "panel": "Readable panel"}[x])
    output_format = st.selectbox("Output format", ["original", "vertical", "portrait", "square", "landscape"], format_func=lambda x: x.title())

if uploaded is None:
    st.info("Upload a video in the sidebar to begin. The app supports English, German, silent footage, and common social-media formats.")
    st.stop()


upload_key = f"{uploaded.name}:{uploaded.size}:{uploaded.file_id if hasattr(uploaded, 'file_id') else ''}"
if st.session_state.get("upload_key") != upload_key:
    source_path = Path(_save_upload(uploaded.getvalue(), uploaded.name))
    work_path = source_path.parent / "project"
    work_path.mkdir(exist_ok=True)
    try:
        project = _new_project(source_path, work_path)
    except Exception as exc:
        st.error(f"The video could not be decoded: {exc}")
        st.stop()
    st.session_state.update(upload_key=upload_key, source_path=str(source_path), work_path=str(work_path), project=project, analysed=False, rendered=None)

project = st.session_state["project"]
source_path = Path(st.session_state["source_path"])
work_path = Path(st.session_state["work_path"])
video_path = work_path / "video.mp4"

project["settings"].update({"theme": theme, "caption_surface": caption_surface, "format": output_format})

left, right = st.columns([1.25, 1])
with left:
    st.subheader(project["name"])
    st.video(str(video_path))
    st.caption(f"{project['meta']['width']}×{project['meta']['height']} · {project['meta']['duration']:.1f}s")

with right:
    st.subheader("Analysis")
    if st.button("Generate captions & visuals", type="primary", use_container_width=True):
        try:
            bar, update = _progress("Detecting faces and safe zones…")
            project["faces"] = engine.detect_faces(video_path, project["meta"]["duration"], update, scene_context=True)
            bar.empty()
            audio = engine.decode_audio(video_path)
            if len(audio):
                bar, update = _progress("Transcribing speech…")
                project["words"], project["language"] = engine.transcribe(video_path, language, model, update, audio=audio)
                bar.empty()
            else:
                project["words"], project["language"] = [], None
                st.info("No speech track detected. You can still export the video with scene-aware visuals after adding edits in the local Studio.")
            # The social-property generator keeps every spoken cue in sequence;
            # density is retained as a UI control for compatibility with the
            # local editor and can be used for future pacing presets.
            project["popups"] = make_social_popups(project["words"], project["language"], project["meta"]["duration"])
            st.session_state.analysed = True
            st.success(f"Generated {len(project['words'])} words and {len(project['popups'])} visual scenes.")
        except Exception as exc:
            st.error(f"Analysis failed: {exc}")

    if st.session_state.get("analysed"):
        st.metric("Detected language", project.get("language") or "Silent")
        st.metric("Captions", len(project["words"]))
        st.metric("Visual scenes", len(project["popups"]))

if st.session_state.get("analysed"):
    st.divider()
    tab_caption, tab_visuals, tab_export = st.tabs(["Captions", "Visuals", "Export"])
    with tab_caption:
        rows = [{"Time": _format_seconds(w["start"]), "Text": w["text"], "Confidence": round(w.get("confidence") or 0, 2)} for w in project["words"]]
        st.dataframe(rows, use_container_width=True, hide_index=True)
    with tab_visuals:
        rows = [{"Start": _format_seconds(p["start"]), "End": _format_seconds(p["end"]), "Template": p.get("template", ""), "Text": p.get("label", ""), "Position": p.get("position", "auto")} for p in project["popups"]]
        st.dataframe(rows, use_container_width=True, hide_index=True)
        st.caption("The same face-safe placement and social-property templates used by the local Motion Studio renderer are used for export.")
    with tab_export:
        st.write("Export bakes captions, animated graphics, and the original audio into a new MP4.")
        if st.button("Render MP4", type="primary"):
            try:
                output = work_path / "motion-studio-export.mp4"
                bar, update = _progress("Rendering video…")
                engine.render(project, project["settings"], video_path, output, update)
                bar.empty()
                st.session_state.rendered = str(output)
                st.success("Export ready.")
            except Exception as exc:
                st.error(f"Render failed: {exc}")
        if st.session_state.get("rendered"):
            output = Path(st.session_state["rendered"])
            st.video(str(output))
            st.download_button("Download MP4", output.read_bytes(), file_name=f"{Path(project['name']).stem}-motion.mp4", mime="video/mp4", use_container_width=True)

with st.expander("Session details"):
    st.code(json.dumps({"settings": project["settings"], "language": project.get("language"), "words": len(project["words"]), "popups": len(project["popups"])}, indent=2), language="json")
