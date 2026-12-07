import tempfile
import unittest
from pathlib import Path

import cv2
from fastapi.testclient import TestClient

from app import engine
from app.main import Settings, app


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.settings=Settings().model_dump()
        self.project={'meta':{'width':360,'height':640,'duration':2},
            'words':[{'text':'Wachstum','start':.1,'end':1.3}],
            'popups':[{'label':'Wachstum','kind':'growth','start':0,'end':2}],
            'faces':[{'time':.5,'boxes':[[.2,.01,.8,.5]]}]}

    def test_original_frame_is_preserved(self):
        geo=engine.layout(self.project,self.settings)
        self.assertEqual(geo['header'],0)
        self.assertEqual((geo['vw'],geo['vh']),(360,640))
        overlay=engine.overlay(self.project,self.settings,.5)
        self.assertIsNotNone(overlay.getbbox())
        self.assertEqual(overlay.size,(360,640))

    def test_text_only_captions_have_no_panel(self):
        self.settings.update(popups=False,effect='clean',caption_surface='outline',caption_y=.70)
        image=engine.overlay(self.project,self.settings,.5)
        # Blank margin inside the old panel must be transparent.
        self.assertEqual(image.getpixel((180,426))[3],0)
        self.assertIsNotNone(image.getbbox())
        self.settings['caption_surface']='panel'
        panel=engine.overlay(self.project,self.settings,.5)
        self.assertGreater(panel.getpixel((180,426))[3],0)

    def test_popups_in_both_languages(self):
        for text,lang,expected in [('growth','en','Growth'),('Wachstum','de','Wachstum')]:
            found=engine.make_popups([{'text':text,'start':0,'end':1}],lang)
            self.assertEqual(found[0]['label'],expected)

    def test_pause_splits_captions(self):
        words=[{'text':'Hello','start':0,'end':.2},{'text':'again','start':1.5,'end':2}]
        self.assertEqual(len(engine.groups(words)),2)

    def test_every_phrase_becomes_an_infographic(self):
        spoken=['We','start','with','an','idea','and','then','we','grow','42','percent']
        words=[{'text':text,'start':i*.5,'end':i*.5+.45} for i,text in enumerate(spoken)]
        scenes=engine.make_popups(words,'en',1)
        self.assertGreaterEqual(len(scenes),2)
        for scene in scenes:
            self.assertIn(scene['kind'],engine.KINDS)
            self.assertLess(scene['start'],scene['end'])
            self.assertTrue(scene['label'])

    def test_spoken_numbers_become_metrics(self):
        percent=engine.make_popups([{'text':'42%','start':0,'end':1}],'en')[0]
        self.assertEqual((percent['kind'],percent['value']),('percent','42%'))
        money=engine.make_popups([{'text':'€5','start':0,'end':1}],'en')[0]
        self.assertEqual((money['kind'],money['value']),('money','€5'))
        bigger=engine.make_popups([{'text':'5','start':0,'end':.4},{'text':'million','start':.4,'end':.8},
                                   {'text':'euros','start':.8,'end':1.2}],'en')[0]
        self.assertEqual((bigger['kind'],bigger['value']),('money','€5M'))
        for text,expected in (('forty percent','40%'),('5k users','5K'),('1.5 million','1.5M')):
            self.assertEqual(engine.make_popups([{'text':text,'start':0,'end':1.2}],'en')[0]['value'],expected)
        # "Europe" contains "euro" but is not a currency.
        europe=engine.make_popups([{'text':'10','start':0,'end':.4},{'text':'countries','start':.4,'end':.8},
                                   {'text':'in','start':.8,'end':1},{'text':'Europe','start':1,'end':1.4}],'en')[0]
        self.assertEqual((europe['kind'],europe['value']),('stat','10'))
        plain=engine.make_popups([{'text':'just','start':0,'end':.4},{'text':'words','start':.4,'end':.8}],'en')[0]
        self.assertEqual(plain['value'],'')

    def test_scenes_do_not_overlap(self):
        words=[{'text':text,'start':i*.3,'end':i*.3+.26} for i,text in enumerate('one small step at a time then we move again'.split())]
        for density in (0,1,2):
            scenes=engine.make_popups(words,'en',density)
            for scene in scenes:
                self.assertLess(scene['start'],scene['end'])
            for left,right in zip(scenes,scenes[1:]):
                self.assertLessEqual(left['end'],right['start']+1e-6)

    def test_all_graphic_families_and_themes_render(self):
        settings=dict(self.settings,captions=False,profile='general')
        for kind in engine.KINDS:
            project={'meta':{'width':360,'height':640,'duration':2},'words':[],'faces':[],
                     'popups':[{'label':'Momentum','kind':kind,'start':0,'end':2,
                                'detail':'A spoken phrase','value':'42%' if kind in ('growth','money','stat','percent') else ''}]}
            scene=engine.overlay(project,settings,.6,True)
            self.assertIsNotNone(scene.getbbox(),kind)
        project['popups']=[{'label':'Studio','kind':'idea','start':0,'end':2,'detail':'Editorial','value':''}]
        for theme in ('aurora','noir','studio'):
            settings['theme']=theme
            self.assertIsNotNone(engine.overlay(project,settings,.6,True).getbbox(),theme)

    def test_original_size_and_actual_export(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'input.mp4'; normalized=Path(d)/'video.mp4'; output=Path(d)/'export.mp4'
            engine.run_ffmpeg(['-f','lavfi','-i','color=c=navy:s=360x640:r=30:d=2','-f','lavfi','-i',
                'sine=frequency=440:duration=2','-c:v','libx264','-c:a','aac','-shortest',source])
            meta=engine.normalize(source,normalized)
            self.assertAlmostEqual(meta['duration'],2,places=1)
            detections=engine.detect_faces(normalized,meta['duration'])
            self.assertGreater(len(detections),0)
            self.project['meta']=meta; self.settings['format']='original'
            engine.render(self.project,self.settings,normalized,output)
            cap=cv2.VideoCapture(str(output))
            self.assertEqual((int(cap.get(3)),int(cap.get(4))),(360,640))
            self.assertEqual(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),60)
            cap.set(cv2.CAP_PROP_POS_MSEC,500); ok,frame=cap.read(); cap.release()
            self.assertTrue(ok)
            self.assertGreater(frame.std(),20)
            # Re-decode the audio stream: validates it survived rendering.
            engine.run_ffmpeg(['-i',output,'-map','0:a:0','-f','null','-'])

    def test_api_and_validation(self):
        client=TestClient(app)
        self.assertEqual(client.get('/').status_code,200)
        self.assertEqual(client.get('/api/projects/not-a-project').status_code,404)
        self.assertEqual(client.put('/api/projects/'+'a'*32+'/settings',json={'accent':'bad'}).status_code,422)
        self.assertEqual(client.put('/api/projects/'+'a'*32+'/settings',json={'theme':'bad'}).status_code,422)


if __name__=='__main__': unittest.main()

