"""Local speech analysis and shared, frame-accurate preview/export renderer."""
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
cv2.setNumThreads(2)
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageFont

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

# The infographic engine lives in its own module and uses this module's font,
# layout and caption grouping helpers lazily so imports stay acyclic.
from .visuals import KINDS, make_popups, overlay  # noqa: E402


def run_ffmpeg(args):
    result = subprocess.run([FFMPEG, '-hide_banner', '-loglevel', 'error', '-y', *map(str, args)],
                            capture_output=True, creationflags=CREATE_FLAGS)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors='replace')[-1800:])


def normalize(source, target):
    # Auto-rotation, square pixels and CFR make timestamps/geometry deterministic.
    run_ffmpeg(['-i', source, '-map', '0:v:0', '-map', '0:a:0?', '-vf',
                "scale=trunc(iw*sar/2)*2:trunc(ih/2)*2,setsar=1,fps=30", '-c:v', 'libx264',
                '-preset', 'veryfast', '-crf', '20', '-c:a', 'aac', '-movflags', '+faststart', target])
    cap = cv2.VideoCapture(str(target))
    meta = dict(width=int(cap.get(3)), height=int(cap.get(4)), fps=30,
                duration=cap.get(cv2.CAP_PROP_FRAME_COUNT) / 30)
    cap.release()
    if not meta['width'] or not meta['duration']:
        raise ValueError('No readable video stream was found in this file.')
    return meta


def detect_faces(path, duration, progress=lambda _: None, *, scene_context=False):
    model_path = Path(__file__).resolve().parent.parent / 'models' / 'face_detection_yunet_2023mar.onnx'
    detector = cv2.FaceDetectorYN.create(str(model_path), '', (320,320), .7, .3, 5000)
    cap = cv2.VideoCapture(str(path))
    frames = []
    previous = None
    try:
        for t in np.arange(0, duration, .25):
            cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]
            scale = min(1, 640 / w)
            reduced = cv2.resize(frame, (round(w * scale), round(h * scale)))
            detector.setInputSize((reduced.shape[1], reduced.shape[0]))
            _, detections = detector.detect(reduced)
            boxes = [] if detections is None else detections[:, :4]
            # Extend face boxes to approximate hair and the entire head.
            frames.append({'time': round(float(t), 3), 'boxes': [
                [max(0, (x - bw*.18) / (w*scale)), max(0, (y - bh*.65) / (h*scale)),
                 min(1, (x+bw*1.18) / (w*scale)), min(1, (y+bh*1.15) / (h*scale))]
                for x,y,bw,bh in (map(float, box) for box in boxes)],
                'face_scores': [] if detections is None else [float(row[-1]) for row in detections]})
            if scene_context:
                gray = cv2.cvtColor(cv2.resize(frame,(96,144)),cv2.COLOR_BGR2GRAY)
                edges = (cv2.Canny(gray,55,125)>0).astype(np.float32)
                motion = np.zeros_like(edges)
                frames[-1]['scene_cut']=False
                if previous is not None:
                    difference=cv2.absdiff(gray,previous)
                    average=float(np.mean(difference))
                    # Strong broad changes indicate a likely shot boundary.
                    histogram=lambda image:cv2.calcHist([image],[0],None,[32],[0,256])
                    distance=cv2.compareHist(histogram(previous),histogram(gray),cv2.HISTCMP_BHATTACHARYYA)
                    frames[-1]['scene_cut']=bool(average>30 and distance>.31 and np.mean(difference>38)>.40)
                    if average<19:
                        motion=(difference>24).astype(np.float32)
                previous=gray
                edge_cells=edges.reshape(6,24,4,24).mean(axis=(1,3))
                motion_cells=motion.reshape(6,24,4,24).mean(axis=(1,3))
                frames[-1]['detail_grid']=(edge_cells*1.7+motion_cells*.9).ravel().tolist()
                subjects=[]
                for left,top,right,bottom in frames[-1]['boxes']:
                    width=right-left
                    height=bottom-top
                    # Extend below the face and protect nearby moving regions where hands may be.
                    subjects.append([max(0,left-width*.45),bottom,
                                     min(1,right+width*.45),min(1,bottom+height*.6)])
                    for row,col in np.argwhere(motion_cells>.22):
                        xx,yy=(col+.5)/4,(row+.5)/6
                        if left-width*2<xx<right+width*2 and top<yy<bottom+height*2.5:
                            subjects.append([col/4,row/6,(col+1)/4,(row+1)/6])
                frames[-1]['subjects']=subjects
            progress(float(t) / max(duration, 1))
    finally:
        cap.release()
    return frames


@lru_cache(maxsize=2)
def speech_model(size):
    from faster_whisper import WhisperModel
    # Local Studio keeps the offline-first behaviour by default. Streamlit
    # Cloud sets MOTION_LOCAL_ONLY=0 so the selected model can be downloaded
    # once into the runtime cache on first use.
    local_only = os.environ.get('MOTION_LOCAL_ONLY', '1').strip().lower() not in ('0', 'false', 'no')
    return WhisperModel(size, device='cpu', compute_type='int8',
                       local_files_only=local_only, cpu_threads=4)


def decode_audio(path):
    # Align the sample clock with the video timeline, including a delayed audio track.
    decoded=subprocess.run([FFMPEG,'-hide_banner','-loglevel','error','-i',str(path),
        '-map','0:a:0','-vn','-af','aresample=16000:async=1:first_pts=0','-ac','1','-ar','16000',
        '-f','f32le','-'],capture_output=True,creationflags=CREATE_FLAGS)
    if decoded.returncode:
        error=decoded.stderr.decode(errors='replace')
        if 'matches no streams' in error.lower() or 'does not contain any stream' in error.lower():
            return np.empty(0,dtype=np.float32)
        raise ValueError('The audio could not be decoded from this video.')
    audio=np.frombuffer(decoded.stdout,dtype=np.float32).copy()
    if not np.any(np.abs(audio)>.0001):
        return np.empty(0,dtype=np.float32)
    return audio


def transcribe(path, language, model, progress=lambda _: None, *, audio=None):
    audio=decode_audio(path) if audio is None else audio
    if not len(audio):
        return [],language if language!='auto' else None
    segments, info = speech_model(model).transcribe(audio, language=None if language == 'auto' else language,
                                                   word_timestamps=True, vad_filter=True, beam_size=5)
    words = []
    for seg in segments:
        for word in seg.words or []:
            if word.word.strip():
                start=max(0.,float(word.start))
                end=min(len(audio)/16000,max(float(word.end),start+.04))
                if end>start:
                    words.append({'text':word.word.strip(),'start':round(start,3),'end':round(end,3),
                                  'confidence':round(float(word.probability),3)})
        progress(seg.end / max(info.duration, 1))
    return words, info.language


def groups(words, count=4):
    result, group = [], []
    for word in words:
        if group and (len(group) >= count or word['start'] - group[-1]['end'] > .55):
            result.append(group)
            group = []
        group.append(word)
        if re.search(r'[.!?]$', word['text']):
            result.append(group)
            group = []
    if group:
        result.append(group)
    return result


def layout(project, settings, preview=False):
    meta = project['meta']
    formats = {'vertical': (1080,1920), 'square': (1080,1080), 'landscape': (1920,1080),
               'portrait': (1080,1350), 'original': (meta['width'],meta['height'])}
    w,h = formats[settings['format']]
    if preview:
        scale = min(1, 720 / max(w,h))
        w,h = max(2,round(w*scale/2)*2), max(2,round(h*scale/2)*2)
    top = 0
    scale = min(w/meta['width'], (h-top)/meta['height'])
    vw, vh = round(meta['width']*scale), round(meta['height']*scale)
    return {'width':w,'height':h,'x':(w-vw)//2,'y':top+(h-top-vh)//2,'vw':vw,'vh':vh,'header':top}


@lru_cache(maxsize=128)
def font(size, bold=True):
    candidates = [Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/('arialbd.ttf' if bold else 'arial.ttf'),
                  Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')]
    for path in candidates:
        if path.exists():
            return ImageFont.truetype(str(path), max(8,int(size)))
    return ImageFont.load_default(size=max(8,int(size)))


def video_frame(frame, geo):
    base=Image.new('RGBA',(geo['width'],geo['height']),(10,12,22,255))
    rgb=cv2.cvtColor(cv2.resize(frame,(geo['vw'],geo['vh'])),cv2.COLOR_BGR2RGB)
    base.paste(Image.fromarray(rgb),(geo['x'],geo['y']))
    return base


def preview_frame(path, geometry, t):
    cap=cv2.VideoCapture(str(path))
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC,t*1000)
        ok,frame=cap.read()
        return video_frame(frame,geometry) if ok else None
    finally:
        cap.release()


def render(project, settings, source, output, progress=lambda _:None):
    geo=layout(project,settings); w,h=geo['width'],geo['height']
    cap=cv2.VideoCapture(str(source))
    log_path=Path(output).with_suffix('.log')
    with log_path.open('wb') as log:
        proc=subprocess.Popen([FFMPEG,'-hide_banner','-loglevel','error','-y','-f','rawvideo','-vcodec','rawvideo',
            '-pix_fmt','rgb24','-s',f'{w}x{h}','-r','30','-i','-','-i',str(source),'-map','0:v:0','-map','1:a:0?',
            '-c:v','libx264','-preset','veryfast','-crf',str(settings['crf']),'-pix_fmt','yuv420p',
            '-c:a','aac','-b:a','192k','-movflags','+faststart',str(output)],stdin=subprocess.PIPE,stderr=log,creationflags=CREATE_FLAGS)
        try:
            frame_count=0
            while True:
                ok,frame=cap.read()
                if not ok: break
                base=video_frame(frame,geo)
                graphics=overlay(project,settings,frame_count/30,background=base)
                base=Image.alpha_composite(base,graphics)
                proc.stdin.write(base.convert('RGB').tobytes())
                frame_count+=1
                if frame_count%15==0: progress(min(.99,frame_count/(project['meta']['duration']*30)))
            proc.stdin.close()
            if proc.wait()!=0: raise RuntimeError('Video encoder failed. See export.log in the project folder.')
        except BaseException:
            proc.kill(); proc.wait(); raise
        finally:
            cap.release()
    if settings.get('sound',True) and (project.get('words') or settings.get('profile')!='social_property'):
        from .sound import mix_effects
        mix_effects(project, settings, source, output)
    return output
