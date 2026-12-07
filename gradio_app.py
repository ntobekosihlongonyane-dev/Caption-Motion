"""Gradio/Hugging Face Spaces entrypoint for Motion Studio.

This uses the same engine as the local FastAPI editor and the Streamlit
version. Gradio is deliberately kept as a thin UI layer so caption timing,
face-safe placement, popup templates, and MP4 rendering stay identical.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("MOTION_LOCAL_ONLY", "0")

import gradio as gr

from app import engine
from app.social import make_social_popups, visual_scene_popups
from app.main import Settings


ROOT = Path(__file__).resolve().parent
WORK_ROOT = Path(tempfile.gettempdir()) / "motion-studio-gradio"
WORK_ROOT.mkdir(parents=True, exist_ok=True)


def _ensure_runtime_dependencies() -> None:
    """Make the entrypoint resilient on hosts that skip requirements.txt."""
    try:
        import cv2  # noqa: F401
        import faster_whisper  # noqa: F401
    except ImportError:
        requirements = ROOT / "requirements.txt"
        if requirements.exists():
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(requirements), "--quiet"])


_ensure_runtime_dependencies()


def _time(value: float) -> str:
    minutes, seconds = divmod(max(0.0, float(value)), 60)
    return f"{int(minutes):02d}:{seconds:04.1f}"


def _caption_rows(project: dict) -> list[list]:
    return [[_time(item["start"]), item["text"], round(item.get("confidence") or 0, 2)] for item in project.get("words", [])]


def _visual_rows(project: dict) -> list[list]:
    return [[_time(item["start"]), _time(item["end"]), item.get("template", ""), item.get("label", ""), item.get("position", "auto")] for item in project.get("popups", [])]


def _parse_time(value) -> float:
    text = str(value or "0").strip()
    if ":" in text:
        minutes, seconds = text.split(":", 1)
        return max(0.0, float(minutes) * 60 + float(seconds))
    return max(0.0, float(text))


def _update_project_from_tables(project: dict, captions, visuals) -> dict:
    project = copy.deepcopy(project or {})
    words = []
    for row in captions or []:
        if len(row) < 2 or not str(row[1]).strip():
            continue
        start = _parse_time(row[0])
        words.append({"start": start, "end": max(start + .04, start + .22), "text": str(row[1]).strip(), "confidence": float(row[2] or 0) if len(row) > 2 else None})
    if words:
        project["words"] = words
    popups = []
    for row in visuals or []:
        if len(row) < 4 or not str(row[3]).strip():
            continue
        start, end = _parse_time(row[0]), _parse_time(row[1])
        if end <= start:
            end = start + .5
        popups.append({"start": start, "end": end, "template": str(row[2] or "social_pill"), "label": str(row[3]).strip(), "position": str(row[4] or "auto"), "kind": "idea", "social_topic": "home", "social_chips": []})
    if popups:
        project["popups"] = popups
    return project


def analyse_video(video_path, language, model, theme, caption_surface, output_format, progress=gr.Progress()):
    if not video_path:
        raise gr.Error("Upload a video first.")
    source = Path(video_path)
    work = Path(tempfile.mkdtemp(prefix="motion-studio-", dir=WORK_ROOT))
    source_copy = work / (source.name or "source.bin")
    shutil.copy2(source, source_copy)
    normalized = work / "video.mp4"
    progress(0.05, desc="Preparing video…")
    meta = engine.normalize(source_copy, normalized)
    project = {"id": work.name, "name": source.name, "meta": meta, "words": [], "popups": [], "faces": [], "language": None, "visual_version": 2, "settings": Settings().model_dump()}
    project["settings"].update(theme=theme, caption_surface=caption_surface, format=output_format)
    progress(0.12, desc="Mapping faces and safe zones…")
    project["faces"] = engine.detect_faces(normalized, meta["duration"], lambda n: progress(.12 + n * .28, desc="Mapping faces and safe zones…"), scene_context=True)
    audio = engine.decode_audio(normalized)
    if len(audio):
        progress(.44, desc="Transcribing and aligning speech…")
        chosen = None
        for candidate in dict.fromkeys((model, "base", "tiny")):
            try:
                engine.speech_model(candidate)
                chosen = candidate
                break
            except Exception:
                continue
        if chosen is None:
            raise gr.Error("No Whisper model could be loaded. Try the tiny model or restart the Space.")
        project["words"], project["language"] = engine.transcribe(normalized, language, chosen, lambda n: progress(.44 + n * .32, desc="Transcribing and aligning speech…"), audio=audio)
    else:
        project["language"] = None
    progress(.82, desc="Generating face-safe visuals…")
    project["popups"] = make_social_popups(project["words"], project["language"], meta["duration"]) if project["words"] else visual_scene_popups(project["faces"], project["language"], meta["duration"])
    project["_video_path"] = str(normalized)
    progress(1, desc="Ready")
    message = f"Ready · {len(project['words'])} caption words · {len(project['popups'])} visual scenes · {project['meta']['width']}×{project['meta']['height']}"
    return normalized, _caption_rows(project), _visual_rows(project), project, message


def render_video(project, captions, visuals, theme, caption_surface, output_format, progress=gr.Progress()):
    if not project:
        raise gr.Error("Analyse a video first.")
    project = _update_project_from_tables(project, captions, visuals)
    project["settings"].update(theme=theme, caption_surface=caption_surface, format=output_format)
    source = Path(project["meta"].get("source", ""))
    # The normalized file path is stored in the private session field.
    source = Path(project.get("_video_path", source))
    if not source.exists():
        raise gr.Error("The analysis workspace expired. Upload and analyse the video again.")
    output = source.parent / "motion-studio-export.mp4"
    progress(0, desc="Rendering captions and motion graphics…")
    engine.render(project, project["settings"], source, output, lambda n: progress(n, desc="Rendering captions and motion graphics…"))
    progress(1, desc="Export ready")
    return str(output), project, f"Export ready · {output.name}"


def attach_video_path(video, captions, visuals, project):
    if project and video:
        project = copy.deepcopy(project)
        project["_video_path"] = str(video)
    return project


with gr.Blocks(title="Motion Studio", theme=gr.themes.Soft(primary_hue="green"), css="""
    .gradio-container { max-width: 1400px !important; }
    .hero { border: 1px solid #d9eadb; border-radius: 18px; padding: 18px 22px; background: linear-gradient(135deg,#f6fff7,#ffffff); }
    .hero h1 { margin-bottom: 4px; }
""") as demo:
    project_state = gr.State(value=None)
    gr.Markdown("# Motion Studio\nFace-safe bilingual captions and animated property popups for vertical, square, portrait, and landscape video.", elem_classes="hero")
    with gr.Row():
        with gr.Column(scale=1):
            video = gr.Video(label="1. Upload video", sources=["upload"])
            language = gr.Dropdown(["auto", "en", "de"], value="auto", label="Speech language")
            model = gr.Dropdown(["tiny", "base", "small"], value="base", label="Whisper model")
            theme = gr.Dropdown(["glass_white", "white_green", "transparent"], value="glass_white", label="Popup background", info="Glassy white, white + green, or text only")
            caption_surface = gr.Dropdown(["outline", "shadow", "panel"], value="outline", label="Caption treatment")
            output_format = gr.Dropdown(["original", "vertical", "portrait", "square", "landscape"], value="original", label="Output format")
            analyse = gr.Button("Generate captions & visuals", variant="primary")
            status = gr.Markdown("Upload a video to begin.")
        with gr.Column(scale=2):
            preview = gr.Video(label="Preview", interactive=False)
            with gr.Tabs():
                with gr.Tab("Captions"):
                    captions = gr.Dataframe(headers=["Time", "Text", "Confidence"], datatype=["str", "str", "number"], interactive=True, label="Editable captions")
                with gr.Tab("Visuals"):
                    visuals = gr.Dataframe(headers=["Start", "End", "Template", "Text", "Position"], datatype=["str", "str", "str", "str", "str"], interactive=True, label="Editable popup scenes")
                with gr.Tab("Export"):
                    render = gr.Button("Render MP4", variant="primary")
                    exported = gr.Video(label="Rendered export", interactive=False)
                    download = gr.File(label="Download MP4")

    video.change(attach_video_path, [video, captions, visuals, project_state], project_state)
    analyse.click(analyse_video, [video, language, model, theme, caption_surface, output_format], [preview, captions, visuals, project_state, status])
    render.click(render_video, [project_state, captions, visuals, theme, caption_surface, output_format], [exported, project_state, status]).then(lambda path: path, exported, download)


if __name__ == "__main__":
    demo.launch(server_name="0.0.0.0", server_port=int(os.environ.get("PORT", "7860")))
