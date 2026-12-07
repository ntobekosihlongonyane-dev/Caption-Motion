"""Deterministic, locally synthesized effects mixed below speech."""
import subprocess
import math
import wave
from pathlib import Path
import numpy as np
import cv2


def camera_events(source):
    cap=cv2.VideoCapture(str(source)); previous=None; result=[]; last=-3.; index=0
    try:
        while True:
            ok,frame=cap.read()
            if not ok:break
            index+=1
            if index%6:continue
            gray=cv2.cvtColor(cv2.resize(frame,(160,90)),cv2.COLOR_BGR2GRAY)
            t=(index-1)/30
            if previous is not None:
                # Median optical flow discounts isolated gestures; cuts also trigger.
                flow=cv2.calcOpticalFlowFarneback(previous,gray,None,.5,3,15,3,5,1.2,0)
                motion=float(np.linalg.norm(np.median(flow.reshape(-1,2),axis=0)))
                cut=float(np.mean(np.abs(gray.astype(float)-previous)))>45
                if (motion>1.8 or cut) and t-last>1.2:
                    result.append(t);last=t
            previous=gray
    finally:cap.release()
    return result


def mix_effects(project, settings, source, output):
    from .engine import FFMPEG,CREATE_FLAGS,run_ffmpeg
    rate=24000; duration=project['meta']['duration']; n=int(duration*rate)
    track=np.zeros(n,dtype=np.float32);rng=np.random.default_rng(7)
    events=[(p['start'],'pop') for p in project.get('popups',[]) if settings.get('popups',True)]
    profile=settings.get('profile')
    quiet=profile in ('real_estate','social_property')
    if quiet:
        from .engine import layout
        geo=layout(project,settings)
        events=[]
        if profile=='real_estate':
            from .estate import paced_cards
            from .estate_render import placement
            cards=list(paced_cards(project.get('popups',[]),duration))
        else:
            from .social import SOCIAL_TEMPLATES
            from .social_render import social_placement as placement
            cards=sorted((card for card in project.get('popups',[]) if card.get('template') in SOCIAL_TEMPLATES),
                         key=lambda card:card['start'])
        if settings.get('popups',True):
            for index,popup in enumerate(cards):
                first_frame=(math.floor(popup['start']*30+1e-6)+1)/30
                next_start=cards[index+1]['start'] if index+1<len(cards) else duration
                if first_frame>=min(next_start,popup['end'],duration) or not placement(popup,geo,project,settings):
                    continue
                events.append((first_frame,'paper'))
                reveal=popup.get('rating_at')
                if profile=='social_property' and reveal is not None and popup.get('rating') and not popup.get('rating_review') and reveal-first_frame>=.18:
                    events.append((math.ceil(reveal*30)/30,'tick'))
                if popup.get('template')=='social_list':
                    events.extend((math.ceil(chip['at']*30)/30,'tick') for chip in popup.get('social_chips',[])
                                  if first_frame+.18<=chip['at']<min(next_start,popup['end']))
    else:
        events += [(t,'move') for t in camera_events(source)]
    for start,kind in events:
        length={'pop':.22,'paper':.18,'move':.42,'tick':.13}[kind]
        t=np.arange(int(rate*length))/rate
        envelope=np.sin(np.pi*t/length)**2
        if kind=='pop':
            signal=np.sin(2*np.pi*(700*t-600*t*t))*np.exp(-t*18)*.45
        elif kind=='tick':
            signal=np.sin(2*np.pi*(670*t-690*t*t))*np.exp(-t*38)*np.minimum(1,t/.009)
            signal *= .028/max(1e-6,np.max(np.abs(signal)))
        elif kind=='paper':
            # A short band-limited paper slide with a rounded, quiet transient.
            noise=rng.normal(0,1,len(t))
            smooth=np.convolve(noise,np.ones(11)/11,mode='same')
            low=np.convolve(noise,np.ones(95)/95,mode='same')
            signal=(smooth-low)*envelope+np.sin(2*np.pi*260*t)*np.exp(-t*41)*envelope*.3
            signal *= 10**(settings.get('estate_sfx_db',-27)/20)/max(1e-6,np.max(np.abs(signal)))
        else:
            noise=rng.normal(0,1,len(t));signal=np.convolve(noise,np.ones(12)/12,mode='same')*envelope
        if profile=='social_property':
            signal*=min(1.5,settings.get('sound_volume',.25)/.25)
        at=int(start*rate);count=min(len(signal),n-at)
        if count>0:track[at:at+count]+=signal[:count]*(1 if quiet else settings.get('sound_volume',.25))
    audio=subprocess.run([FFMPEG,'-v','error','-i',str(source),'-vn','-ac','1','-ar',str(rate),'-f','f32le','-'],capture_output=True,creationflags=CREATE_FLAGS)
    original=np.frombuffer(audio.stdout,dtype=np.float32) if audio.returncode==0 else np.zeros(0)
    # Preserve the original stereo audio in the FFmpeg mix; this probe checks presence only.
    wav=Path(output).with_suffix('.sfx.wav');temp=Path(output).with_name('mixed-output.mp4')
    with wave.open(str(wav),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate)
        f.writeframes((np.clip(track,-.8,.8)*32767).astype('<i2').tobytes())
    args=['-i',output,'-i',wav]
    if len(original):
        args+=['-filter_complex','[0:a:0][1:a:0]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=false:latency=1[a]','-map','0:v:0','-map','[a]']
    else:args+=['-map','0:v:0','-map','1:a:0']
    run_ffmpeg(args+['-c:v','copy','-c:a','aac','-b:a','192k','-t',str(duration),'-movflags','+faststart',temp])
    temp.replace(output);wav.unlink(missing_ok=True)
