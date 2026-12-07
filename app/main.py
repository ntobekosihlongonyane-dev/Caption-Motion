import copy
import io
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from . import engine
from .social import SOCIAL_TEMPLATES, make_social_popups, visual_scene_popups

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'data'; DATA.mkdir(exist_ok=True)
app=FastAPI(title='Motion Caption Studio')
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
pool=ThreadPoolExecutor(max_workers=1)
lock=threading.RLock()
jobs={}
VISUAL_VERSION=2
SOCIAL_BACKDROPS=('glass_white','white_green','transparent')


class Settings(BaseModel):
    format: Literal['vertical','square','portrait','landscape','original']='original'
    accent: str=Field(default='#2c7445',pattern=r'^#[0-9a-fA-F]{6}$')
    effect: Literal['dissolve','glow','clean','focus']='focus'
    theme: Literal['glass_white','white_green','transparent']='glass_white'
    profile: Literal['social_property']='social_property'
    estate_sfx_db: float=Field(default=-27,ge=-30,le=-24)
    sound: bool=True
    sound_volume: float=Field(default=.25,ge=0,le=1)
    caption_surface: Literal['outline','shadow','panel']='outline'
    safe: bool=True
    captions: bool=True
    popups: bool=True
    words_per_caption: int=Field(default=3,ge=1,le=8)
    font_scale: float=Field(default=1,ge=.6,le=1.8)
    caption_y: float=Field(default=.73,ge=.55,le=.82)
    crf: int=Field(default=20,ge=16,le=28)


    @field_validator('profile',mode='before')
    @classmethod
    def retire_legacy_profiles(cls,value):
        # An older open tab cannot switch a saved project back to the legacy renderer.
        return 'social_property' if value in ('general','real_estate') else value

    @field_validator('theme',mode='before')
    @classmethod
    def retire_legacy_themes(cls,value):
        legacy=('dark_glass','aurora','noir','studio','signature')
        return 'glass_white' if value in legacy else value


class Analysis(BaseModel):
    language: Literal['auto','en','de']='auto'
    model: Literal['tiny','base','small','medium']='base'
    density: int=Field(default=1,ge=0,le=2)


class Word(BaseModel):
    text: str=Field(min_length=1,max_length=100)
    confidence: float | None=Field(default=None,ge=0,le=1,allow_inf_nan=False)
    start: float=Field(ge=0,allow_inf_nan=False)
    end: float=Field(gt=0,allow_inf_nan=False)

    @model_validator(mode='after')
    def valid_interval(self):
        if self.end<=self.start: raise ValueError('End must follow start.')
        return self


SocialTopic = Literal['home','heat','gas','pump','bath','electric','roof','paint','pool',
                      'window','kitchen','winter','summer','compare','drop','clock','people','document']


class SpeechCue(BaseModel):
    text: str=Field(min_length=1,max_length=180)
    start: float=Field(ge=0,allow_inf_nan=False)
    end: float=Field(gt=0,allow_inf_nan=False)
    confidence: float | None=Field(default=None,ge=0,le=1,allow_inf_nan=False)


class SocialChip(BaseModel):
    at: float=Field(ge=0,allow_inf_nan=False)
    label: str=Field(min_length=1,max_length=120)
    icon: SocialTopic='home'
    source: SpeechCue | None=None
    review: bool=False


class Popup(BaseModel):
    start: float=Field(ge=0,allow_inf_nan=False)
    end: float=Field(gt=0,allow_inf_nan=False)
    label: str=Field(min_length=1,max_length=60)
    kind: Literal['growth','trend','money','stat','percent','idea','time','target','people',
                  'spark','compare','process','location','warning','question','success',
                  'calendar','heart','quote']
    template: Literal['social_title','social_rating','social_season','social_pill',
                      'social_question','social_list','social_feature']
    property_icon: Literal['beds','baths','area','location','kitchen','outdoor','price','calendar','feature','person'] | None=None
    social_topic: SocialTopic | None=None
    rating: int | None=Field(default=None,ge=1,le=10)
    rating_at: float | None=Field(default=None,ge=0,allow_inf_nan=False)
    diagram_at: float | None=Field(default=None,ge=0,allow_inf_nan=False)
    social_chips: list[SocialChip]=Field(default_factory=list,max_length=60)
    expected_items: int | None=Field(default=None,ge=2,le=60)
    source: SpeechCue | None=None
    rating_source: SpeechCue | None=None
    rating_review: bool=False
    diagram_source: SpeechCue | None=None
    position: Literal['auto','top','left','right','bottom']='auto'
    scale: float=Field(default=1,ge=.5,le=1.4)
    detail: str=Field(default='',max_length=120)
    value: str=Field(default='',max_length=16)

    @model_validator(mode='after')
    def valid_interval(self):
        if self.end<=self.start: raise ValueError('End must follow start.')
        return self


class Edit(BaseModel):
    words: list[Word]=Field(max_length=100000)
    popups: list[Popup]=Field(max_length=10000)


def directory(pid):
    if not (len(pid)==32 and all(c in '0123456789abcdef' for c in pid)):
        raise HTTPException(404,'Project not found')
    path=DATA/pid
    if not (path/'project.json').exists(): raise HTTPException(404,'Project not found')
    return path


def read(pid):
    with lock:
        folder=directory(pid)
        raw=(folder/'project.json').read_text('utf-8')
        project=json.loads(raw)
        if project.get('visual_version')!=VISUAL_VERSION:
            return upgrade_visuals(project,folder,raw)
        return project


def upgrade_visuals(project,folder,original_json):
    old=project['settings']
    retired=[card for card in project.get('popups',[]) if card.get('template') not in SOCIAL_TEMPLATES]
    legacy=old.get('profile')!='social_property' or bool(retired)
    if legacy:
        # Save the editable legacy track separately. Never touch the source video or transcript.
        backup=folder/'project-before-social-refresh.json'
        if not backup.exists():
            backup.write_text(original_json,'utf-8')
        kept=[card for card in project.get('popups',[]) if card.get('template') in SOCIAL_TEMPLATES]
        words=project.get('words',[])
        meta=project.get('meta')
        project['popups']=kept or (make_social_popups(words,project.get('language'),meta['duration'])
                                 if words and meta else [])
        if old.get('profile')!='social_property':
            old['effect']='focus'
            old['words_per_caption']=3
            old['caption_y']=.73
        if old.get('accent') in (None,'#22c55e','#b5ff67'):
            old['accent']='#2c7445'
        if old.get('theme') not in SOCIAL_BACKDROPS:
            old['theme']='glass_white'
        if (folder/'export.mp4').exists():
            project['export_requires_refresh']=True
    project['settings']=Settings.model_validate(old).model_dump()
    project['visual_version']=VISUAL_VERSION
    save(project)
    return project


def save(project):
    with lock:
        path=DATA/project['id']/'project.json'
        temp=path.with_suffix('.tmp')
        temp.write_text(json.dumps(project,ensure_ascii=False,indent=2),'utf-8')
        temp.replace(path)


def submit(pid,task):
    with lock:
        if any(j['project']==pid and j['status'] in ('queued','running') for j in jobs.values()):
            raise HTTPException(409,'This project already has a task running.')
        jid=uuid.uuid4().hex
        jobs[jid]={'id':jid,'project':pid,'status':'queued','progress':0,'message':'Waiting for processing slot'}
    def update(progress,message):
        with lock: jobs[jid].update(progress=round(progress*100),message=message)
    def work():
        with lock: jobs[jid]['status']='running'
        try:
            task(update)
            with lock: jobs[jid].update(status='complete',progress=100,message='Ready')
        except Exception as exc:
            import logging
            logging.exception('Processing job failed')
            with lock: jobs[jid].update(status='error',message=str(exc) or type(exc).__name__)
    pool.submit(work)
    return {'job':jid,'project':pid}


def editable(pid):
    if any(j['project']==pid and j['status'] in ('queued','running') for j in jobs.values()):
        raise HTTPException(409,'Wait for the current operation to finish before editing.')


@app.get('/')
def home(): return FileResponse(ROOT/'static/index.html')


@app.get('/api/projects')
def projects():
    result=[]
    for path in sorted(DATA.glob('*/project.json'),key=lambda p:p.stat().st_mtime,reverse=True):
        try:
            p=json.loads(path.read_text('utf-8'))
            result.append({'id':p['id'],'name':p['name'],'ready':bool(p.get('meta'))})
        except (ValueError,KeyError): pass
    return result


@app.post('/api/import')
async def upload(file:UploadFile=File(...)):
    pid=uuid.uuid4().hex; folder=DATA/pid; folder.mkdir()
    source=folder/'source.bin'
    try:
        with source.open('wb') as out:
            while chunk:=await file.read(8*1024*1024): out.write(chunk)
    finally: await file.close()
    p={'id':pid,'name':Path(file.filename or 'Untitled video').name,'meta':None,'words':[],
       'popups':[],'faces':[],'settings':Settings().model_dump(),'language':None,'visual_version':VISUAL_VERSION}
    save(p)
    def prepare(update):
        update(.1,'Preparing video for editing…')
        p['meta']=engine.normalize(source,folder/'video.mp4')
        save(p)
    return submit(pid,prepare)


@app.get('/api/projects/{pid}')
def project(pid:str):
    p=read(pid)
    if p['meta']: p['layout']=engine.layout(p,p['settings'],True)
    return p


@app.get('/api/projects/{pid}/video')
def video(pid:str):
    path=directory(pid)/'video.mp4'
    if not path.exists(): raise HTTPException(404,'Video is still preparing')
    return FileResponse(path,media_type='video/mp4')


@app.post('/api/projects/{pid}/analyze')
def analyze(pid:str,options:Analysis):
    p=read(pid); folder=directory(pid)
    if not p['meta']: raise HTTPException(400,'Import must finish first.')
    def work(update):
        update(.01,'Checking for audio…')
        audio=engine.decode_audio(folder/'video.mp4')
        language=options.language if options.language!='auto' else p.get('language')
        words=[]
        chosen=None
        p['notice']=''
        if len(audio):
            update(.04,'Loading installed speech model…')
            for candidate in dict.fromkeys((options.model,'base','tiny')):
                try:
                    engine.speech_model(candidate)
                    chosen=candidate
                    break
                except Exception:
                    continue
            if chosen is None:
                raise ValueError('Install a speech model or use Generate infographics to make scene markers.')
            if chosen!=options.model:
                p['notice']=f'Requested {options.model}; used installed {chosen} model.'
            words,language=engine.transcribe(folder/'video.mp4',options.language,chosen,
                lambda n:update(.08+n*.58,'Transcribing speech and aligning words…'),audio=audio)
        duration=p['meta']['duration']
        update(.66,'Mapping faces and scene changes…')
        faces=engine.detect_faces(folder/'video.mp4',duration,
            lambda n:update(.66+n*.32,'Mapping faces and scene changes…'),scene_context=True)
        popups=make_social_popups(words,language,duration) if words else visual_scene_popups(faces,language,duration)
        p.update(words=words,language=language,faces=faces,popups=popups,model_used=chosen)
        save(p)
    return submit(pid,work)


@app.put('/api/projects/{pid}/settings')
def settings(pid:str,settings:Settings):
    with lock:
        editable(pid); p=read(pid); p['settings']=settings.model_dump(); save(p)
    return {'layout':engine.layout(p,p['settings'],True)}


@app.put('/api/projects/{pid}/timeline')
def edit(pid:str,body:Edit):
    with lock:
        editable(pid); p=read(pid)
        duration=p['meta']['duration']
        if any(w.end>duration+.5 for w in body.words) or any(x.start>=duration for x in body.popups):
            raise HTTPException(422,'Timing is outside this video.')
        p['words']=sorted([w.model_dump() for w in body.words],key=lambda w:w['start'])
        scenes=sorted([item.model_dump() for item in body.popups],key=lambda item:item['start'])
        if any(item['end']>duration+.001 for item in scenes):
            raise HTTPException(422,'End the card within the video.')
        if any(b['start']<a['end']-.001 for a,b in zip(scenes,scenes[1:])):
            raise HTTPException(422,'Cards cannot overlap.')
        for item in scenes:
            events=[item['rating_at'],item['diagram_at'],*(chip['at'] for chip in item['social_chips'])]
            if any(event is not None and not item['start']<=event<item['end'] for event in events):
                raise HTTPException(422,'Place scores, chips and diagrams between the card start and end.')
        p['popups']=scenes
        save(p)
    return {'saved':True}


@app.get('/api/projects/{pid}/overlay')
def overlay(pid:str,t:float=0):
    if not 0<=t<1e8: raise HTTPException(422,'Invalid timestamp')
    p=read(pid)
    if not p['meta']: raise HTTPException(400,'Video is still preparing')
    buf=io.BytesIO()
    engine.overlay(p,p['settings'],t,True).save(buf,format='PNG')
    return Response(buf.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store'})


@app.post('/api/projects/{pid}/export')
def export(pid:str):
    p=copy.deepcopy(read(pid)); folder=directory(pid)
    if not p['meta']: raise HTTPException(400,'Import must finish first.')
    if p['settings'].get('popups',True) and any(
            (card['template']=='social_rating' and card.get('rating_review')) or
            (card['template']=='social_list' and any(chip.get('review') for chip in card.get('social_chips',[])))
            for card in p['popups']):
        raise HTTPException(422,'Check the flagged popup wording in the Infographics timeline before exporting.')
    def work(update):
        update(0,'Rendering captions and motion graphics…')
        temporary=folder/'rendering.mp4'
        engine.render(p,p['settings'],folder/'video.mp4',temporary,
                      lambda n:update(n,'Rendering captions and motion graphics…'))
        temporary.replace(folder/'export.mp4')
        if p.pop('export_requires_refresh',False):
            save(p)
    return submit(pid,work)


@app.get('/api/projects/{pid}/download')
def download(pid:str):
    path=directory(pid)/'export.mp4'
    if read(pid).get('export_requires_refresh'):
        raise HTTPException(409,'Export again to use the updated graphics.')
    if not path.exists(): raise HTTPException(404,'Export a video first.')
    return FileResponse(path,filename='motion-caption.mp4',media_type='video/mp4')


@app.get('/api/projects/{pid}/subtitles')
def subtitles(pid:str):
    def stamp(t):
        ms=round(t*1000); seconds,ms=divmod(ms,1000); minutes,seconds=divmod(seconds,60); hours,minutes=divmod(minutes,60)
        return f'{hours:02}:{minutes:02}:{seconds:02},{ms:03}'
    p=read(pid)
    chunks=[f"{i}\n{stamp(g[0]['start'])} --> {stamp(g[-1]['end'])}\n{' '.join(w['text'] for w in g)}\n"
            for i,g in enumerate(engine.groups(p['words'],p['settings']['words_per_caption']),1)]
    return Response('\n'.join(chunks),media_type='text/plain; charset=utf-8',headers={'Content-Disposition':'attachment; filename="captions.srt"'})


@app.get('/api/jobs/{jid}')
def job(jid:str):
    with lock:
        if jid not in jobs: raise HTTPException(404,'Job not found')
        return dict(jobs[jid])


@app.post('/api/projects/{pid}/visuals')
def regenerate_visuals(pid:str,options:Analysis):
    with lock:
        editable(pid)
        p=read(pid)
        if not p.get('meta'):
            raise HTTPException(400,'Import must finish first.')
        def prepare():
            duration=p['meta']['duration']
            p['popups']=(make_social_popups(p['words'],p.get('language'),duration) if p['words']
                         else visual_scene_popups(p['faces'],p.get('language') or options.language,duration))
            p['settings']['popups']=True
            save(p)
        required='face_scores' if p['words'] else 'scene_cut'
        if not any(required in f for f in p['faces']):
            def work(update):
                update(.01,'Mapping faces and clear space…')
                p['faces']=engine.detect_faces(directory(pid)/'video.mp4',p['meta']['duration'],
                    lambda n:update(n*.95,'Mapping faces and clear space…'),scene_context=True)
                prepare()
            return submit(pid,work)
        prepare()
    return {'count':len(p['popups'])}
