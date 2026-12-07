"""Speech-aligned cards for social property videos. All scores come from speech."""
from bisect import bisect_right
from dataclasses import dataclass
import re

from .visuals import _word_number


@dataclass(frozen=True)
class Topic:
    key: str
    pattern: str
    en: str
    de: str


TOPICS = (
    Topic('heat',r'\b(?:heizung(?:sanlage)?|heating(?: system)?|boiler)\b','A new heating system?','Eine neue Heizung?'),
    Topic('bath',r'\b(?:badezimmer|bäder|bathroom)\b','A new bathroom?','Ein neues Badezimmer?'),
    Topic('electric',r'\b(?:elektroleitung(?:en)?|elektrik|wiring|electrical(?: system)?)\b','New electrical wiring?','Neue Elektroleitungen?'),
    Topic('roof',r'\b(?:dach(?:dämmung)?|roof(?: insulation)?)\b','An insulated roof?','Ein gedämmtes Dach?'),
    Topic('paint',r'\b(?:wände|anstrich|streichen|paint(?:ed|ing)?|fresh paint)\b','A fresh coat of paint?','Frisch gestrichene Wände?'),
    Topic('pool',r'\b(?:pool|schwimmbecken)\b','A pool?','Ein Pool?'),
    Topic('window',r'\b(?:fenster|windows?|glazing)\b','New windows?','Neue Fenster?'),
    Topic('kitchen',r'\b(?:küche|kitchen)\b','A new kitchen?','Eine neue Küche?'),
)
WORD_NUMBERS = r'eins?|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|one|two|three|four|five|six|seven|eight|nine|ten'
RATING = re.compile(rf'(?:10|[1-9]|{WORD_NUMBERS})',re.I)
RANGE = re.compile(rf'\b(?:1|one|eins)\s*(?:bis|to|through|[-–])\s*(?:10|zehn|ten)\b',re.I)
OPTIONS = (
    ('gas',r'\b(?:gas(?:heizung)?)\b','Gas','Gas'),
    ('pump',r'\b(?:wärmepumpe|heat pump)\b','Heat pump','Wärmepumpe'),
)
SOCIAL_TEMPLATES = frozenset({'social_title','social_rating','social_season','social_pill',
                              'social_question','social_list','social_feature'})
WINTER = r'\b(?:winter|wintermonate)\b'
SUMMER = r'\b(?:sommer|summer|sommermonate)\b'


class Transcript:
    def __init__(self, words):
        self.words = words
        self.offsets = []
        cursor=0
        parts=[]
        for word in words:
            self.offsets.append(cursor)
            parts.append(word['text'])
            cursor+=len(word['text'])+1
        self.text=' '.join(parts)

    def index(self, offset):
        return max(0,bisect_right(self.offsets,offset)-1)

    def time(self, offset):
        return float(self.words[self.index(offset)]['start'])

    def matches(self, pattern):
        return re.finditer(pattern,self.text,re.I)

    def cue(self, start, end):
        first,last=self.index(start),self.index(max(start,end-1))
        words=self.words[first:last+1]
        confidence=[word['confidence'] for word in words if word.get('confidence') is not None]
        return {'text':' '.join(word['text'] for word in words)[:180],
                'start':float(words[0]['start']),'end':float(words[-1]['end']),
                'confidence':round(min(confidence),3) if confidence else None}

    def word_cue(self, index):
        word=self.words[index]
        return {'text':word['text'],'start':float(word['start']),'end':float(word['end']),
                'confidence':word.get('confidence')}


def _supported(cue, minimum=.52):
    return cue['confidence'] is None or cue['confidence']>=minimum


def _scene(start, end, template, label, *, topic='home', **fields):
    return {'start':round(max(0,start),3),'end':round(end,3),'kind':'idea','template':template,
            'label':label,'social_topic':topic,**fields}


def _token_score(text):
    match=RATING.fullmatch(text.strip('.,!?…;:“”„"() '))
    if not match:
        return None
    token=match.group()
    return int(token) if token.isdigit() else _word_number(token)


AMBIGUOUS = re.compile(rf'\b(?:{WORD_NUMBERS}|10|[1-9])\s*(?:oder|or|bis|to|[-–])\s*(?:{WORD_NUMBERS}|10|[1-9])\b',re.I)
MEASURE = re.compile(r'^(?:years?|jahre?n?|months?|monate?n?|rooms?|zimmer|beds?|minutes?|minuten|euro|percent|prozent|qm|m²|kilometer|miles?|\$|€|%)\b',re.I)


def _scored_topics(transcript):
    """Associate an isolated or explicitly qualified score with the nearest question."""
    matched=[]
    for topic in TOPICS:
        for match in transcript.matches(topic.pattern):
            source=transcript.cue(*match.span())
            question=transcript.index(match.end()-1)
            word=transcript.words[question]
            for n in range(question+1,min(len(transcript.words),question+15)):
                answer=transcript.word_cue(n)
                if answer['start']-float(word['end'])>4.8:
                    break
                score=_token_score(answer['text'])
                if not score:
                    continue
                previous=transcript.words[n-1]
                following=transcript.words[n+1] if n+1<len(transcript.words) else None
                neighborhood=' '.join(item['text'].strip(',.;:?!') for item in transcript.words[max(question,n-2):n+3])
                if AMBIGUOUS.search(neighborhood) or (following and MEASURE.match(following['text'])):
                    continue
                # "Eight out of ten" contributes eight only. The scale's denominator
                # and an introductory "1 to 10" cannot become a property score.
                phrase_before=' '.join(item['text'].strip(',.;:?!') for item in transcript.words[max(question,n-4):n])
                phrase_after=' '.join(item['text'].strip(',.;:?!') for item in transcript.words[n+1:n+4])
                if re.search(r'\b(?:out of|von|bis|to)$',phrase_before,re.I):
                    continue
                explicit=bool(re.match(r'^(?:out of (?:10|ten)|von (?:10|zehn)|punkte|points)\b',phrase_after,re.I)
                              or re.search(r'\b(?:ich gebe|i(?: would)? give|score(?: is)?|rating(?: is)?)$',phrase_before,re.I))
                standalone=(answer['start']-float(previous['end'])>=.18 and
                            (not following or float(following['start'])-answer['end']>=.15))
                ended_topic=bool(re.search(r'[?.!]$',word['text']))
                if explicit or (standalone and (ended_topic or n-question<=3)):
                    matched.append((answer['end'],question,topic,score,answer,source,explicit))
                    break
    by_answer={row[0]:row for row in sorted(matched,key=lambda item:item[1])}
    return [by_answer[t] for t in sorted(by_answer)]


def _options(transcript, start, end, german):
    result=[]
    for icon,pattern,en,de in OPTIONS:
        for match in transcript.matches(pattern):
            cue=transcript.cue(*match.span())
            if start<=cue['start'] and cue['end']<end and _supported(cue):
                result.append({'at':cue['end'],'label':de if german else en,'icon':icon,'source':cue})
                break
    return sorted(result,key=lambda item:item['at'])


TOPIC_NAMES={
    'heat':('Heating','Heizung'),'bath':('Bathroom','Badezimmer'),
    'electric':('Electrical wiring','Elektroleitungen'),'roof':('Roof','Dach'),
    'paint':('Paint and walls','Wände'),'pool':('Pool','Pool'),
    'window':('Windows','Fenster'),'kitchen':('Kitchen','Küche'),
}


def _rating_scenes(transcript, ranked, duration, german):
    starts=[]
    for i,(answer,question,_,_,score_cue,_,_) in enumerate(ranked):
        prefix=max(0,question-2)
        for j in range(prefix,question):
            if transcript.words[j]['text'].endswith(('.','?','!')):
                prefix=j+1
        begin=float(transcript.words[prefix]['start'])
        if i:
            begin=max(begin,ranked[i-1][0]+.38)
        starts.append(min(begin,score_cue['start']))
    cards=[]
    for i,(answer,question,topic,score,score_cue,source,_) in enumerate(ranked):
        begin=starts[i]
        end=min(duration,starts[i+1]) if i+1<len(starts) else duration
        if not begin<=answer<end:
            continue
        options=_options(transcript,answer,end,german) if topic.key=='heat' else []
        diagram=None
        if topic.key=='bath':
            for match in transcript.matches(r'\b(?:wasserleitungen?|elektroleitungen?|plumbing|pipes?|wiring)\b'):
                cue=transcript.cue(*match.span())
                if answer+.35<cue['end']<end-.25 and _supported(cue):
                    diagram=cue
                    break
        preceding=' '.join(w['text'] for w in transcript.words[max(0,question-2):question+1])
        qualifier=bool(re.search(r'\b(?:new|neue[nmrs]?|gedämmt\w*|insulat\w*|frisch\w*)\b',preceding,re.I))
        label=(topic.de if german else topic.en) if qualifier or topic.key=='pool' else TOPIC_NAMES[topic.key][int(german)]
        cards.append(_scene(begin,end,'social_rating',label,topic=topic.key,rating=score,
                            rating_at=answer,rating_source=score_cue,source=source,social_chips=options,
                            rating_review=not (_supported(score_cue,.57) and _supported(source)),
                            diagram_at=diagram['end'] if diagram else None,diagram_source=diagram))
    opening=transcript.word_cue(0)
    if cards and cards[0]['start']-opening['start']>.85:
        cards.insert(0,_scene(opening['start'],cards[0]['start'],'social_title',
            'Was macht ein Haus wertvoller?' if german else 'What adds value to a home?',
            source=opening,detail='IMMOBILIEN-CHECK  /  1–10' if german else 'PROPERTY CHECK  /  1–10'))
    return cards


def _season_scenes(transcript,duration,german):
    winters=[transcript.cue(*m.span()) for m in transcript.matches(WINTER)]
    summers=[transcript.cue(*m.span()) for m in transcript.matches(SUMMER)]
    winters=[cue for cue in winters if _supported(cue)]
    summers=[cue for cue in summers if _supported(cue)]
    if not winters or not summers or winters[0]['start']>=summers[0]['start']:
        return []
    summer=summers[0]
    switch=summer['start']
    heat=[transcript.cue(*m.span()) for m in transcript.matches(r'\b(?:warm|heizung|heating|heat)\b')]
    moisture=[transcript.cue(*m.span()) for m in transcript.matches(r'\b(?:feucht(?:igkeit)?|trocken|damp|dry|moisture)\b')]
    early=[cue for cue in heat+moisture if winters[0]['end']<=cue['start']<switch and _supported(cue)]
    opening=winters[0]
    winter=min(early,key=lambda cue:cue['start']) if early else opening
    begin=winter['start']
    if switch-begin<.65 or duration-switch<.65:
        return []
    comparison=next((cue for cue in winters[1:] if cue['start']>summers[-1]['start']),None)
    compare=comparison['start'] if comparison else duration
    if duration-compare<.38:
        comparison=None
        compare=duration
    chips=[]
    if comparison:
        for cues,label,icon in ((heat,'Wärme prüfen' if german else 'Check warmth','heat'),
                                (moisture,'Feuchte prüfen' if german else 'Check moisture','drop')):
            cue=next((span for span in cues if compare<=span['start'] and span['end']<duration
                      and _supported(span)),None)
            if cue:
                chips.append({'at':cue['end'],'label':label,'icon':icon,'source':cue})
    cards=[]
    if begin-opening['start']>=.55:
        cards.append(_scene(opening['start'],begin,'social_title','Winterbesichtigung' if german else 'A winter viewing',
                     topic='winter',source=opening,detail='IMMOBILIEN-CHECK' if german else 'PROPERTY CHECK'))
    cards.extend([
        _scene(begin,switch,'social_season','Winter',topic='winter',source=winter),
        _scene(switch,compare,'social_season','Sommer' if german else 'Summer',topic='summer',source=summer),
    ])
    if comparison:
        cards.append(_scene(compare,duration,'social_season','Sommer oder Winter?' if german else 'Summer or winter?',
                            topic='compare',source=comparison,social_chips=chips))
    return cards


LIST_PROMPT = re.compile(rf'\b(?P<count>{WORD_NUMBERS}|10|[2-9])\s+(?:[\wäöüß-]+\s+){{0,2}}'
                         r'(?:dinge|punkte|schritte|gründe|things|points|steps|reasons)\b',re.I)
ORDINAL = re.compile(r'^(?:erstens|zweitens|drittens|viertens|fünftens|sechstens|siebtens|achtens|neuntens|zehntens|first(?:ly)?|second(?:ly)?|third(?:ly)?|fourth(?:ly)?|fifth|finally)[,:.]?$',re.I)
LIST_CUES = (
    ('clock',r'\b(?:arbeitszeiten|gleitzeit|flexible hours|flexible schedule|working hours)\b','Arbeitszeiten','Working hours'),
    ('people',r'\b(?:kunden(?:schaft)?|clients?|customers?)\b','Kunden','Clients'),
    ('people',r'\b(?:team|kolleg(?:en|innen)|co-workers|colleagues)\b','Team','Team'),
    ('people',r'\b(?:chefs?|chefin|chefinnen|boss(?:es)?|managers?)\b','Vorgesetzte','Management'),
    ('document',r'\b(?:grundsteuer|property tax)\b','Grundsteuer','Property tax'),
    ('document',r'\b(?:wohngebäudeversicherung|gebäudeversicherung|home insurance|building insurance)\b','Gebäudeversicherung','Building insurance'),
    ('document',r'\b(?:baugenehmigung(?:en)?|building permits?)\b','Baugenehmigungen','Building permits'),
)


def _spoken_list(words, begin, expected):
    """Separate answer clauses in source order, using punctuation and spoken ordinals."""
    answers=[]
    current=[]
    for index in range(begin,len(words)):
        word=words[index]
        token=word['text']
        stripped=token.strip(',;:.!?').casefold()
        if token.endswith('?'):
            break
        if ORDINAL.fullmatch(token) or (stripped in ('and','und','sowie') and current):
            if current:
                answers.append(current)
                current=[]
            continue
        if not current and stripped in ('and','und','sowie','äh','ähm','um','uh'):
            continue
        current.append(index)
        if token.endswith((',', ';', '.','!')):
            answers.append(current)
            current=[]
            if token.endswith(('.','!')) and len(answers)>=expected:
                # Also accept a following explicitly numbered part.
                if index+1>=len(words) or not ORDINAL.fullmatch(words[index+1]['text']):
                    break
    if current:
        answers.append(current)
    return answers


def _list_scenes(transcript, duration, german):
    """Keep each spoken item, including unfamiliar terms, in its original sequence."""
    question=LIST_PROMPT.search(transcript.text)
    words=transcript.words
    if question:
        number=question['count']
        expected=int(number) if number.isdigit() else (_word_number(number) or 3)
        if expected<2:
            return []
        stop=transcript.text.find('?',question.end(),question.end()+130)
        if stop<0:
            sentence=re.search(r'[.!?]',transcript.text[question.end():question.end()+95])
            stop=question.end()+sentence.start() if sentence else question.end()
        prompt=transcript.cue(question.start(),stop+1)
        begin_index=transcript.index(stop)+1
    else:
        ordinals=[i for i,w in enumerate(words) if ORDINAL.fullmatch(w['text'])]
        if len(ordinals)<2:
            return []
        begin_index=ordinals[0]
        expected=len(ordinals)
        prompt=transcript.word_cue(begin_index)
    spoken_prompt=prompt['text']
    steps=[]
    for part in _spoken_list(words,begin_index,expected):
        first,last=part[0],part[-1]
        source=transcript.cue(transcript.offsets[first],transcript.offsets[last]+len(words[last]['text']))
        raw=source['text'].strip(' .,;!?')
        label=re.sub(r'^(?:(?:und|and|natürlich|of course|die|der|das)\s+)+','',raw,flags=re.I)
        if not label or source['start']>=duration:
            continue
        topic=next((item for item in LIST_CUES if re.search(item[1],label,re.I)),None)
        # Correct this common transcription inflection only when the following
        # noun identifies the phrase. Unfamiliar words retain the transcript text.
        if german and re.fullmatch(r'flexi\w*\s+Arbeitszeiten',label,re.I):
            label='Flexible Arbeitszeiten'
        label=label[0].upper()+label[1:]
        confidence=source['confidence']
        review=(confidence is not None and confidence<.64) or (confidence is None and topic is None)
        steps.append({'at':source['start'],'label':label[:120],'icon':topic[0] if topic else 'home',
                      'source':source,'review':review or len(label)>120})
    if not steps:
        return []
    if re.search(r'\b(?:job|beruf|work)\b',spoken_prompt,re.I):
        title='Dinge am Job' if german else 'Things about the job'
        if expected==3:
            title='Drei Dinge am Job' if german else 'Three things about the job'
    elif re.search(r'\b(?:makler|markler|immobilie|mobile|realtor|agent|property)\w*\b',spoken_prompt,re.I):
        title='Was Makler brauchen' if german else 'What agents need'
    else:
        title='Im Überblick' if german else 'At a glance'
    first=steps[0]['at']
    end=min(duration,steps[-1]['source']['end']+1.15)
    cards=[_scene(first,end,'social_list',title,topic='document' if any(c['icon']=='document' for c in steps) else 'people',
                  source=prompt,social_chips=steps,expected_items=expected)]
    if first-prompt['start']>=.55:
        cards.insert(0,_scene(prompt['start'],first,'social_question',title,topic='people',source=prompt))
    return cards


def _property_features(words,language,duration):
    """Use compact diagram chips when the speech has a property fact but no rating."""
    from .estate import property_popups
    icons={'kitchen':'kitchen','price':'home','location':'home','baths':'bath','beds':'home',
           'area':'window','calendar':'document','person':'people','outdoor':'pool'}
    return [dict(card,template='social_feature',social_topic=icons.get(card.get('property_icon'),'home'))
            for card in property_popups(words,language,duration,lead=0,verify=True)]


def visual_scene_popups(frames, language, duration):
    """Offer neutral chapter markers for footage without a usable transcript."""
    if duration<.75:
        return []
    german=str(language or '').startswith('de')
    starts=[0.]
    for frame in frames:
        t=float(frame['time'])
        if frame.get('scene_cut') and t-starts[-1]>=3.5 and duration-t>=.8:
            starts.append(t)
    return [_scene(t,min(duration,t+1.8),'social_question',f'{"Szene" if german else "Scene"} {i+1:02d}')
            for i,t in enumerate(starts)]


def _spoken_highlights(transcript,duration):
    """Fallback for general speech: display a complete, short verbatim excerpt."""
    from .engine import groups
    end=0.
    for group in groups(transcript.words,10):
        if float(group[0]['start'])<end+.3 or len(group)<4:
            continue
        text=' '.join(word['text'] for word in group).strip()
        if not re.search(r'\w{4,}',text) or not 10<=len(text)<=60:
            continue
        confidence=[word['confidence'] for word in group if word.get('confidence') is not None]
        cue={'text':text,'start':float(group[0]['start']),'end':float(group[-1]['end']),
             'confidence':min(confidence,default=None)}
        if not _supported(cue,.66):
            continue
        start=cue['start']
        end=min(duration,cue['end']+.75)
        if end-start>=.55:
            yield _scene(start,end,'social_question',text,source=cue)


def make_social_popups(words, language, duration):
    if not words:
        return []
    transcript=Transcript(words)
    german=str(language or '').startswith('de')
    ranked=_scored_topics(transcript)
    has_rating_context=bool(RANGE.search(transcript.text)) or any(row[-1] for row in ranked)
    if ranked and has_rating_context:
        return _rating_scenes(transcript,ranked,duration,german)
    if seasons:=_season_scenes(transcript,duration,german):
        return seasons
    if answers:=_list_scenes(transcript,duration,german):
        return answers
    return _property_features(words,language,duration) or list(_spoken_highlights(transcript,duration))
