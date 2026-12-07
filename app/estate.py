"""Extract concrete, timed property and speaker facts from local transcripts."""
import bisect
from dataclasses import dataclass
import re

from .visuals import _word_number

HOLD = 3.5
BREATH = 4.0
LEAD = .25
NUMERIC = r'\d+(?:[.,]\d+)*(?:\s+\d{3}\b)*'
COUNT = r'(?:'+NUMERIC+r'|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|eins?|eine[snm]?|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn)'
AREA = r'(?:square\s+(?:feet|foot|meters?|metres?)|sq\.?\s*ft\.?|ft²|m²|qm|quadratmeter|acres?|hektar)'
AMOUNT = rf'(?:[$€£]\s*{NUMERIC}(?:\s*(?:millions?|millionen|mio\.?))?|{NUMERIC}(?:\s+(?:millions?|millionen|mio\.?))?\s*(?:euros?|dollars?|pounds?|USD|EUR|GBP)\b)'
DESTINATION = r"(?:the\s+)?(?:downtown(?:\s+[A-Z][\w-]+)?|city cent(?:er|re)|innenstadt|airport|flughafen|bahnhof|train station|beach|strand|[A-Z][a-zÀ-ÿ-]+(?:\s+[A-Z][a-zÀ-ÿ-]+){0,2})"
SPECS = {
    'beds': (rf'\b(?P<value>{COUNT}\s*-?\s*(?:bedrooms?|beds?|schlafzimmer))\b','Bedrooms','Schlafzimmer'),
    'baths': (rf'\b(?P<value>{COUNT}\s*-?\s*(?:bathrooms?|baths?|badezimmer|bäder))\b','Bathrooms','Badezimmer'),
    'lot': (rf'\b(?P<value>{COUNT}\s*{AREA})\s+(?:lot|parcel|grundstück)\b|\b(?:lot(?: size)?|parcel|grundstück(?:sfläche)?)\s*(?:of|is|with|mit|von|:)?\s*(?P<after>{COUNT}\s*{AREA})(?!\w)','Lot size','Grundstücksfläche'),
    'area': (rf'\b(?P<value>{COUNT}\s*{AREA})(?!\w)','Floor area','Fläche'),
    'built': (r'\b(?:built(?: in)?|constructed in|baujahr|erbaut(?: im jahr)?|gebaut(?: im jahr)?)\s*[: ]*\s*(?P<value>1[6-9]\d{2}|20[0-9]\d)\b','Year built','Baujahr'),
    'fees': (rf'\b(?:HOA(?: fees?| dues?)?|association dues|hausgeld|wohngeld)\s*(?:are|is|of|von|beträgt|:)?\s*(?P<value>{AMOUNT}(?:\s*(?:per month|monthly|pro monat|monatlich|per year|annually|pro jahr))?)','HOA fees','Hausgeld'),
    'price': (rf'(?P<value>{AMOUNT})', 'Price mentioned','Genannter Preis'),
    'location': (rf'\b(?P<value>(?i:{COUNT}\s*(?:minutes?|minuten|miles?|kilometers?|kilometres?|kilometer|km)\s*(?:away from|from|to|bis(?: zum?| zur)?|von(?: der| dem)?|zur|zum)\s+){DESTINATION})\b','Nearby','In der Nähe'),
}
FEATURES = [
    (r'\b(?:marble waterfall island|marmor[- ]?(?:wasserfall[- ]?)?kücheninsel)\b','kitchen','Waterfall Island','Kücheninsel','Marble finish','Marmor'),
    (r'\b(?:waterfall island|wasserfall[- ]?kücheninsel)\b','kitchen','Waterfall Island','Kücheninsel','Waterfall edge','Wasserfallkante'),
    (r'\b(?:infinity[- ]?pool)\b','outdoor','Infinity Pool','Infinity-Pool','Infinity edge','Endloskante'),
    (r'\b(?:wine cellar|weinkeller)\b','feature','Wine Cellar','Weinkeller','',''),
    (r'\b(?:white[- ]oak|wei(?:ß|ss)eiche)\b','feature','White Oak','Weißeiche','',''),
    (r'\btravertin(?:e)?\b','feature','Travertine','Travertin','',''),
]
BRANDS = {'sub-zero': 'Sub-Zero','sub zero':'Sub-Zero','subzero':'Sub-Zero','wolf':'Wolf',
          'lutron':'Lutron','miele':'Miele','gaggenau':'Gaggenau','smeg':'Smeg','thermador':'Thermador'}
BRAND_PATTERN = r'\b(?:sub[- ]?zero|wolf|lutron|miele|gaggenau|smeg|thermador)\b'
ROLE = r'(?i:real estate (?:agent|broker|advisor)|realtor|broker|listing agent|property consultant|architect|interior designer|immobilienmakler(?:in)?|makler(?:in)?|architekt(?:in)?|immobilienberater(?:in)?)'
NAME = r"[A-ZÀ-Þ][a-zà-ÿ]+(?:[-'][A-ZÀ-Þ]?[a-zà-ÿ]+)*(?:\s+[A-ZÀ-Þ][a-zà-ÿ]+(?:[-'][A-ZÀ-Þ]?[a-zà-ÿ]+)*){1,3}"
INTRO = re.compile(
    rf"(?i:\bmy name is|\bi['’]m|\bi am|\bthis is|\bich heiße|\bmein name ist|\bich bin|\bdas ist)\s+"
    rf"(?P<name>{NAME})\s*(?:,|—|-)?\s*(?i:(?:and|und)?\s*(?:i['’]m|i am|ich bin)?\s*(?:an?|the|ein(?:e)?)?)\s*"
    rf"(?P<role>{ROLE})(?:\s+(?i:at|with|from|bei|von)\s+(?P<company>[A-ZÀ-Þ][\w&'’\-]*(?:\s+(?:&|[A-ZÀ-Þ][\w&'’\-]*)){{0,4}}))?"
)

COMPANY_INTRO = re.compile(
    rf"(?i:\bmy name is|\bi['’]m|\bi am|\bthis is|\bich heiße|\bmein name ist|\bich bin|\bdas ist)\s+"
    rf"(?P<name>{NAME})\s*,?\s+(?i:with|from|at|bei|von)\s+"
    r"(?P<company>[A-ZÀ-Þ][\w&'’\-]*(?:\s+(?:&|[A-ZÀ-Þ][\w&'’\-]*)){0,4})"
)


@dataclass(frozen=True)
class Fact:
    start: int
    end: int
    template: str
    label: str
    detail: str
    icon: str
    value: str = ''
    priority: int = 2


def _short(text, limit):
    if len(text)<=limit:
        return text
    return text[:limit-1].rsplit(' ',1)[0]+'…' if ' ' in text[:limit-1] else text[:limit-1]+'…'


def _affirmed(text, start):
    prefix = re.split(r'[.!?;,]',text[max(0,start-70):start])[-1]
    return not re.search(
        r"\b(?:no|not|without|isn['’]t|aren['’]t|kein(?:e[nmrs]?)?|ohne)\s+(?:[a-zäöüß'-]+\s+){0,3}$",
        prefix, re.I)


def _facts(text, german):
    lang = int(german)
    intros=list(INTRO.finditer(text))
    intros.extend(match for match in COMPANY_INTRO.finditer(text)
                  if re.search(r'\b(?:realty|real estate|properties|estates|immobilien|brokerage|compass|keller williams|sotheby)\b',
                               match['company'],re.I)
                  and not any(other.start()==match.start() for other in intros))
    for match in intros:
        company=match['company']
        role=match.groupdict().get('role')
        detail=' · '.join(filter(None,(role.capitalize() if role else None,company)))
        yield Fact(*match.span(),'speaker',match['name'],detail,'person',priority=6)

    claimed = []
    for kind,(pattern,en,de) in SPECS.items():
        for match in re.finditer(pattern,text,re.I if kind!='location' else 0):
            if not _affirmed(text,match.start()):
                continue
            if any(start<match.end() and end>match.start() for start,end in claimed):
                continue
            value = match.groupdict().get('after') or match['value']
            if kind in ('beds','baths'):
                quantity,unit = value.split(maxsplit=1) if ' ' in value else (value,'')
                number = _word_number(quantity)
                value = f'{number} {unit}' if number is not None else value
            if kind=='location':
                proximity=re.match(rf'(?P<number>{COUNT})\s*(?P<unit>minutes?|minuten|miles?|kilometers?|kilometres?|kilometer|km)\s+'
                                   r'(?:away from|from|to|bis(?: zum?| zur)?|von(?: der| dem)?|zur|zum)\s+(?P<destination>.+)',
                                   value,re.I)
                if proximity:
                    amount=_word_number(proximity['number']) or proximity['number']
                    unit=proximity['unit'].lower()
                    unit='min' if unit.startswith('minut') else 'mi' if unit.startswith('mile') else 'km'
                    destination=proximity['destination']
                    value=f'{amount} {unit} · {destination[0].upper()+destination[1:]}'
            icon = {'lot':'area','built':'calendar','fees':'price'}.get(kind,kind)
            priority = 4 if kind in ('fees','price','lot','area') else 3
            yield Fact(*match.span(),'data',(en,de)[lang],'',icon,value,priority)
            if kind in ('lot','fees'):
                claimed.append(match.span())

    # Brands are useful only in a property context. "Wolf" in casual talk is ambiguous.
    brand_matches = []
    for match in re.finditer(BRAND_PATTERN,text,re.I):
        before = re.split(r'[.!?;]',text[max(0,match.start()-85):match.start()])[-1]
        after = re.split(r'[.!?;]',text[match.end():match.end()+55])[0]
        context = before+' '+after
        brand = BRANDS[match.group().lower()]
        kitchen = bool(re.search(r'\b(?:kitchen|appliances?|oven|range|fridge|refrigerator|stove|küche|einbauküche|geräte|herd|backofen|kühlschrank)\b',context,re.I))
        if not _affirmed(text,match.start()) or (brand=='Wolf' and not kitchen):
            continue
        icon = 'feature' if brand=='Lutron' else 'kitchen'
        brand_matches.append((match,brand,icon))
    index=0
    while index<len(brand_matches):
        match,brand,icon=brand_matches[index]
        end=match.end()
        names=[brand]
        index+=1
        while index<len(brand_matches):
            other,name,other_icon=brand_matches[index]
            between=text[end:other.start()]
            if other_icon!=icon or len(between)>48 or re.search(r'[.!?;]',between):
                break
            names.append(name)
            end=other.end()
            index+=1
        label=(('Chef’s Kitchen','Die Ausstattung') if icon=='kitchen' else ('Lighting & Controls','Lichtsteuerung'))[lang]
        yield Fact(match.start(),end,'feature',label,' & '.join(dict.fromkeys(names)),icon,priority=5)

    claimed = []
    for pattern,icon,en,de,english_detail,german_detail in FEATURES:
        for match in re.finditer(pattern,text,re.I):
            if not _affirmed(text,match.start()) or any(a<match.end() and b>match.start() for a,b in claimed):
                continue
            claimed.append(match.span())
            yield Fact(*match.span(),'feature',(en,de)[lang],(english_detail,german_detail)[lang],icon,priority=4)


def property_popups(words, language, duration, *, lead=LEAD, verify=False):
    """Select high-value anchors with a quarter-second lead and true after-card cooldown."""
    if not words:
        return []
    offsets, parts = [], []
    cursor = 0
    for word in words:
        offsets.append(cursor)
        parts.append(word['text'])
        cursor += len(word['text'])+1
    german = str(language or '').startswith('de')
    events = []
    def speech_cue(fact):
        first=bisect.bisect_right(offsets,fact.start)-1
        last=bisect.bisect_right(offsets,fact.end-1)-1
        sample=words[first:last+1]
        probabilities=[w['confidence'] for w in sample if w.get('confidence') is not None]
        return {'text':' '.join(w['text'] for w in sample)[:180],'start':float(sample[0]['start']),
                'end':float(sample[-1]['end']),'confidence':min(probabilities,default=None)}
    for fact in _facts(' '.join(parts),german):
        if verify:
            confidence=speech_cue(fact)['confidence']
            if confidence is not None and confidence<.52:
                continue
        last_word = bisect.bisect_right(offsets,fact.end-1)-1
        events.append((words[last_word]['end'],fact))
    events.sort(key=lambda event:event[0])
    popups, seen_speakers = [], set()
    available_at = 0.
    index = 0
    while index<len(events):
        finish,fact = events[index]
        index += 1
        name_key = fact.label.casefold()
        repeated = fact.template=='speaker' and name_key in seen_speakers
        if fact.template=='speaker':
            seen_speakers.add(name_key)
        if repeated or max(0,round(finish-lead,3))<available_at:
            continue

        # Pair adjacent room counts and dimensions, and prefer a meaningful fact over
        # weaker nearby facts. Suppressed events are never moved away from the speech.
        room_fact = fact.icon in ('beds','baths','area')
        if fact.template!='speaker':
            nearby = [event for event in events[index:] if event[0]<=finish+1.8]
            better = next((other for other in nearby if other[1].priority>fact.priority),None)
            if better and not (room_fact and better[1].icon=='area'):
                continue
        if room_fact:
            related=[(finish,fact)]
            while index<len(events) and events[index][0]<=finish+1.8:
                other_end,other=events[index]
                if other.icon not in ('beds','baths','area'):
                    break
                related.append((other_end,other))
                index+=1
            if len(related)>1:
                values=' · '.join(dict.fromkeys(item.value for _,item in related))
                fact=Fact(fact.start,related[-1][1].end,'data','Eckdaten' if german else 'Property Specs',
                          values,fact.icon)
                finish=related[-1][0]
        start=max(0.,round(finish-lead,3))
        end=round(start+HOLD,3)
        if end>duration:
            continue  # A clip-end fragment cannot meet the minimum hold.
        value,detail=fact.value,fact.detail
        if len(value)>16:
            detail,value=value,''
        kind='stat' if fact.template=='data' else 'people' if fact.template=='speaker' else 'idea'
        popups.append({'start':start,'end':end,'kind':kind,'template':fact.template,
                       'label':_short(fact.label,60),'detail':_short(detail,120),
                       'value':value,'property_icon':fact.icon,
                       **({'source':speech_cue(fact)} if verify else {})})
        available_at=round(end+BREATH,3)
    return popups


def paced_cards(popups, duration):
    """Apply the same hold and quiet interval to legacy timelines in editorial mode."""
    available_at=0.
    for popup in sorted(popups,key=lambda item:item['start']):
        if (popup['start']<available_at-.001 or popup['end']>duration+.001 or
                popup['end']-popup['start']<HOLD-.001):
            continue
        yield popup
        available_at=popup['end']+BREATH
