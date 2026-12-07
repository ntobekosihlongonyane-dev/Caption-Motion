import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import engine, main
from app.main import Popup, Settings
from app.social import make_social_popups
from app.social_render import _capsule_rows, popup_type, render_social, social_placement


def words(parts):
    return [dict(text=token,start=round(at+i*.20,3),end=round(at+(i+1)*.20,3))
            for at,speech in parts for i,token in enumerate(speech.split())]


class SocialPropertyTests(unittest.TestCase):
    def test_rating_scale_scores_and_heating_chips(self):
        transcript=words([(0,'Was macht das Haus wertvoller? 1 bis 10.'),(2,'Eine neue Heizung.'),
                          (3,'8.'),(3.8,'Gas oder Wärmepumpe.'),(5,'Ein neues Badezimmer.'),
                          (6,'7.'),(7,'Die Wasserleitungen sind alt.')])
        cards=make_social_popups(transcript,'de',10)
        self.assertEqual([card['template'] for card in cards],['social_title','social_rating','social_rating'])
        self.assertEqual([card['rating'] for card in cards[1:]],[8,7])
        self.assertEqual([card['rating_at'] for card in cards[1:]],[3.2,6.2])
        self.assertEqual([chip['label'] for chip in cards[1]['social_chips']],['Gas','Wärmepumpe'])
        self.assertIsNotNone(cards[2]['diagram_at'])
        for card in cards:
            Popup.model_validate(card)
        self.assertTrue(all(a['end']<=b['start'] for a,b in zip(cards,cards[1:])))

    def test_no_invented_rating_for_normal_property_speech(self):
        transcript=words([(0,'The new kitchen has 4 pendant lights.'),(2,'The roof was built in 2012.')])
        self.assertFalse(any('rating' in card for card in make_social_popups(transcript,'en',9)))

    def test_seasonal_window_and_compare(self):
        transcript=words([(0,'Im Winter läuft die Heizung.'),(3,'Am Fenster prüfen wir Feuchtigkeit.'),
                          (6,'Im Sommer ist es schön.'),(9,'Der Winter zeigt ob das Haus warm und trocken bleibt.')])
        cards=make_social_popups(transcript,'de',13)
        self.assertEqual([card['social_topic'] for card in cards],['winter','winter','summer','compare'])
        self.assertEqual([chip['icon'] for chip in cards[-1]['social_chips']],['heat','drop'])

    def test_headroom_and_animated_word_only_overlay(self):
        p={'meta':{'width':360,'height':640,'duration':5},'language':'de',
           'faces':[{'time':1,'boxes':[[.32,.32,.67,.62],[.19,.08,.41,.23]],'face_scores':[.95,.76]}],
           'popups':[dict(start=0,end=4,kind='idea',template='social_rating',label='Ein Pool?',
                          social_topic='pool',rating=5,rating_at=1)],
           'words':words([(0,'Ein neuer Pool')])}
        s=Settings(profile='social_property',effect='focus',caption_y=.73,captions=False).model_dump()
        g=engine.layout(p,s)
        box=social_placement(p['popups'][0],g,p,s)
        self.assertIsNotNone(box)
        self.assertLess(box[1]+box[3],640*.32)
        before=engine.overlay(p,s,.7)
        after=engine.overlay(p,s,1.5)
        self.assertNotEqual(before.tobytes(),after.tobytes())
        only=engine.overlay(p,dict(s,popups=False,captions=True),.3)
        self.assertGreater(only.getbbox()[1],640*.64)
        self.assertEqual(only.getpixel((40,467))[3],0)


    def test_legacy_track_is_replaced_and_cannot_be_restored_by_stale_client(self):
        transcript=words([(0,'Welche drei Dinge liebst du an deinem Job?'),
                          (3,'Die flexiblen Arbeitszeiten, unsere Kunden.')])
        legacy={'id':'1'*32,'name':'Interview','meta':{'width':360,'height':640,'duration':7},
                'settings':{'profile':'general','theme':'noir'},'words':transcript,
                'language':'de','faces':[],
                'popups':[{'start':0,'end':2,'kind':'question','label':'Old popup'}]}
        with TemporaryDirectory() as folder,patch.object(main,'DATA',Path(folder)):
            root=Path(folder)/legacy['id']
            root.mkdir()
            (root/'project.json').write_text(json.dumps(legacy),'utf-8')
            (root/'export.mp4').write_bytes(b'old-export')
            with TestClient(main.app) as client:
                route='/api/projects/'+legacy['id']
                response=client.get(route)
                self.assertEqual(response.status_code,200)
                project=response.json()
                self.assertEqual(project['words'],transcript)
                self.assertEqual(project['settings']['profile'],'social_property')
                self.assertEqual([item['template'] for item in project['popups']],['social_question','social_list'])
                self.assertEqual([chip['label'] for chip in project['popups'][1]['social_chips']],
                                 ['Flexible Arbeitszeiten','Unsere Kunden'])
                self.assertTrue((root/'project-before-social-refresh.json').is_file())
                self.assertEqual(client.get(route+'/download').status_code,409)
                stale=client.put(route+'/timeline',json={'words':transcript,'popups':legacy['popups']})
                self.assertEqual(stale.status_code,422)
                client.put(route+'/settings',json={'profile':'general','theme':'noir'}).raise_for_status()
                self.assertEqual(client.get(route).json()['settings']['profile'],'social_property')


    def test_popup_templates_use_shared_typography_and_wrap_without_shrinking(self):
        image=Image.new('RGBA',(576,720))
        typography=popup_type(576)
        self.assertEqual(_capsule_rows('Flexible Arbeitszeiten',typography.heading,162,'clock'),
                         ('Flexible','Arbeitszeiten'))
        font_sizes={}
        draw_text=ImageDraw.ImageDraw.text

        def record(draw, xy, text, *args, **kwargs):
            if str(text).lower() in ('headline','detail'):
                font_sizes.setdefault(str(text).lower(),set()).add(kwargs['font'].size)
            return draw_text(draw,xy,text,*args,**kwargs)

        with patch.object(ImageDraw.ImageDraw,'text',record):
            for template in ('social_title','social_question','social_feature','social_pill',
                             'social_season','social_rating','social_list'):
                card=dict(start=0,end=4,label='Headline',detail='Detail',template=template,
                          social_topic='winter' if template=='social_season' else 'home')
                if template=='social_list':
                    card['social_chips']=[dict(at=.4,label='Headline',icon='people')]
                render_social(image.copy(),card,1,(25,45,330,110),'glass_white',(44,116,69,255),'en')
            card=dict(start=0,end=4,label='Headline',template='social_rating',social_topic='heat',
                      social_chips=[dict(at=.4,label='Detail',icon='gas')])
            render_social(image.copy(),card,1,(25,45,270,110),'glass_white',(44,116,69,255),'en')
        self.assertEqual(font_sizes,{'headline':{typography.heading.size},'detail':{typography.body.size}})


    def test_all_list_items_keep_source_order_and_flag_an_unclear_word(self):
        transcript=words([(0,'Which four things?'),(2,'timber doors, a new roof, solar glass, and bright gardens.')])
        transcript[-1]['confidence']=.32
        cards=make_social_popups(transcript,'en',8)
        steps=cards[-1]['social_chips']
        self.assertEqual(cards[-1]['expected_items'],4)
        self.assertEqual([step['label'] for step in steps],['Timber doors','A new roof','Solar glass','Bright gardens'])
        self.assertEqual([step['at'] for step in steps],[2.,2.4,3.,3.6])
        self.assertTrue(steps[-1]['review'])
        self.assertEqual(steps[-1]['source']['text'],'bright gardens.')

    def test_ranges_measurements_and_uncertain_scores_are_not_ratings(self):
        transcript=words([(0,'Rate it 1 to 10.'),(2,'New roof?'),(3,'8 years old.'),(5,'New kitchen?'),
                          (6,'7 or 8.'),(8,'New bathroom?'),(9,'9.')])
        transcript[-1]['confidence']=.31
        cards=[card for card in make_social_popups(transcript,'en',13) if card.get('rating')]
        self.assertEqual([card['rating'] for card in cards],[9])
        self.assertTrue(cards[0]['rating_review'])

    def test_general_speech_highlight_preserves_exact_phrase(self):
        text='Take the next train after lunch.'
        cards=make_social_popups(words([(1,text)]),'en',9)
        self.assertEqual(cards[0]['label'],text)
        self.assertEqual(cards[0]['source']['start'],1.)


    def test_unreviewed_spoken_wording_stops_export(self):
        transcript=words([(0,'Which two things?'),(2,'Flexible hours, and customers.')])
        transcript[-1]['confidence']=.3
        cards=make_social_popups(transcript,'en',6)
        with TemporaryDirectory() as folder,patch.object(main,'DATA',Path(folder)):
            uid='b'*32
            (Path(folder)/uid).mkdir()
            main.save({'id':uid,'name':'Review test','meta':{'duration':6},
                       'settings':Settings().model_dump(),'words':transcript,
                       'visual_version':main.VISUAL_VERSION,'popups':cards})
            with TestClient(main.app) as client:
                response=client.post('/api/projects/'+uid+'/export')
            self.assertEqual(response.status_code,422)
            self.assertIn('flagged',response.json()['detail'])
