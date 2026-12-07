import unittest

from app import engine
from app.estate import BREATH, HOLD, paced_cards, property_popups
from app.estate_render import placement, safe_bounds
from app.main import Settings


def timed(text, offset=0):
    return [dict(text=word,start=round(offset+i*.22,3),end=round(offset+(i+1)*.22,3))
            for i,word in enumerate(text.split())]


class PropertyTests(unittest.TestCase):
    def test_related_kitchen_features_and_phrase_lead(self):
        words=timed("We're just five minutes from downtown, and this kitchen has brand new Wolf appliances.")
        cards=property_popups(words,'en',10)
        self.assertEqual(len(cards),1)
        self.assertEqual((cards[0]['template'],cards[0]['property_icon'],cards[0]['detail']),
                         ('feature','kitchen','Wolf'))
        self.assertAlmostEqual(cards[0]['start'],words[12]['end']-.25)

    def test_speaker_title_and_brokerage_once(self):
        talk="I'm Jane Doe, a realtor at Green Estates."
        cards=property_popups(timed(talk)+timed(talk,10),'en',20)
        self.assertEqual(len(cards),1)
        self.assertEqual((cards[0]['template'],cards[0]['label'],cards[0]['detail']),
                         ('speaker','Jane Doe','Realtor · Green Estates'))

    def test_casual_and_negative_speech_produces_no_cards(self):
        words=timed("I'm John Smith from New York. I love this kitchen. There isn't an infinity pool.")
        self.assertEqual(property_popups(words,'en',20),[])

    def test_german_specs_and_cooldown(self):
        words=timed('Drei Schlafzimmer und zwei Badezimmer auf 150 Quadratmeter.')
        words+=timed('Die Küche hat Miele Geräte.',4)
        words+=timed('Draußen sehen Sie den Infinity-Pool.',9)
        cards=property_popups(words,'de',16)
        self.assertEqual([card['template'] for card in cards],['data','feature'])
        self.assertIn('3 Schlafzimmer',cards[0]['detail'])
        self.assertIn('2 Badezimmer',cards[0]['detail'])
        self.assertIn('150 Quadratmeter',cards[0]['detail'])
        self.assertAlmostEqual(cards[0]['end']-cards[0]['start'],HOLD)
        self.assertGreaterEqual(cards[1]['start']-cards[0]['end'],BREATH)

    def test_data_types(self):
        cases=[
            ('The HOA fee is $350 monthly.','HOA fees','$350 monthly'),
            ('The house was built in 2012.','Year built','2012'),
            ('This is a 2 acre lot.','Lot size','2 acre'),
            ('Just five minutes from downtown.','Nearby','5 min · Downtown'),
        ]
        for speech,label,value in cases:
            with self.subTest(label=label):
                card,=property_popups(timed(speech),'en',10)
                self.assertEqual((card['template'],card['label'],card['value']),('data',label,value))

    def test_short_end_and_legacy_overlaps_are_suppressed(self):
        self.assertEqual(property_popups(timed('There is a wine cellar.'),'en',2),[])
        existing=[{'start':1.,'end':4.5},{'start':5.,'end':9.},{'start':8.5,'end':12.}]
        self.assertEqual(list(paced_cards(existing,12)),[existing[0],existing[2]])

    def test_safe_area_and_side_for_both_aspects(self):
        settings=Settings(profile='real_estate').model_dump()
        card={'start':0,'end':4}
        for width,height in ((360,640),(640,360)):
            project={'meta':{'width':width,'height':height},'faces':[]}
            geo=engine.layout(project,settings)
            left,top,right,bottom=safe_bounds(geo)
            px,y,w,h=placement(card,geo,project,settings)
            self.assertTrue(left<px<px+w<right and top<y<y+h<bottom)
            self.assertGreaterEqual(y,height*.65)
            for side,face in [('left',[.05,.12,.25,.35]),('right',[.75,.12,.95,.35])]:
                project['faces']=[{'time':1,'boxes':[face]}]
                x,*_=placement(card,geo,project,settings)
                if side=='left':
                    self.assertGreater(x,px)
                else:
                    self.assertEqual(x,px)
            project['faces']=[{'time':1,'boxes':[],'subjects':[[0,0,1,1]]}]
            self.assertIsNone(placement(card,geo,project,settings))
