"""Speech-to-infographic mapping and premium motion-graphics renderer.

Every spoken phrase receives a scene, so the conversation is always visualised.
Each phrase is classified into a graphic family, numeric values are only shown
when they were actually spoken, and every card, chart and transition is drawn
procedurally with deterministic, frame-accurate motion.
"""
import math
import re
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

# Graphic families. Kept in sync with the Popup model in app.main.
KINDS = (
    'growth', 'trend', 'money', 'stat', 'percent', 'idea', 'time', 'target',
    'people', 'spark', 'compare', 'process', 'location', 'warning', 'question',
    'success', 'calendar', 'heart', 'quote',
)

# Families that put a spoken number at the centre of the graphic.
METRIC_KINDS = {'growth', 'trend', 'money', 'stat', 'percent'}

# Connector topics that should yield to a spoken number.
WEAK_TOPICS = {'process', 'time', 'question', 'compare', 'location', 'warning',
               'calendar', 'quote'}

# Deterministic rotations for phrases that carry no strong keyword.
GENERIC_KINDS = (
    'idea', 'quote', 'spark', 'trend', 'target', 'heart', 'people', 'growth',
    'time', 'process', 'compare', 'success',
)

TOPICS = [
    ('growth', 'Growth', 'Wachstum', r'grow|growth|increase|success|wachstum|wachs|erfolg|steig|rise|rising|bigger|expand|boost'),
    ('idea', 'Big idea', 'Neue Idee', r'idea|creative|imagin|innovation|idee|kreativ|denken|vision|think|brainstorm'),
    ('time', 'Make time', 'Zeit nutzen', r'\btime\b|minute|hour|second|zeit|stunde|sekunde|today|tomorrow|heute|morgen'),
    ('money', 'Value', 'Mehrwert', r'money|price|cost|profit|revenue|geld|preis|kosten|umsatz|\beuros?\b|dollar|value|wert'),
    ('target', 'Stay focused', 'Fokus halten', r'goal|target|focus|ziel|fokus|konzent|mission|purpose'),
    ('people', 'Together', 'Gemeinsam', r'people|team|community|together|menschen|gemeinsam|kunde|audience|customer'),
    ('spark', 'Make it happen', 'Los geht’s', r'energy|power|start|launch|energie|kraft|begin|action|momentum'),
    ('compare', 'Progress', 'Fortschritt', r'better|worse|more than|less than|compared|versus|instead|besser|schlechter|mehr als|weniger|vergleich|statt|before|after|vorher|nachher'),
    ('process', 'The next step', 'Nächster Schritt', r'\bfirst\b|\bthen\b|\bnext\b|finally|step|process|zuerst|\bdann\b|danach|nächste|schritt|prozess|how to'),
    ('location', 'Location', 'Ort', r'\bhere\b|\bthere\b|\bwhere\b|city|country|place|world|global|location|hier|dort|stadt|land|\bort\b|welt|global'),
    ('warning', 'Heads up', 'Achtung', r'careful|warning|risk|danger|problem|mistake|avoid|achtung|warnung|risiko|gefahr|problem|fehler|vermeid'),
    ('question', 'The question', 'Die Frage', r'\?|\bwhy\b|\bhow\b|\bwhat\b|\bwhen\b|\bwho\b|\bwhich\b|warum|\bwie\b|\bwas\b|\bwann\b|\bwer\b|welche'),
    ('success', 'Done', 'Geschafft', r'\bdone\b|finish|complete|ready|achiev|fertig|geschafft|erledigt|bereit|erfolgreich|succeed'),
    ('calendar', 'On the calendar', 'Im Kalender', r'monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|june|july|august|september|october|november|december|montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|januar|februar|märz|mai|juni|juli|oktober|dezember|\bweek\b|\bmonth\b|\byear\b|woche|monat|jahr'),
    ('heart', 'From the heart', 'Mit Gefühl', r'love|feel|heart|happy|joy|passion|liebe|gefühl|herz|glück|freude|leidenschaft|care'),
]

KICKERS = {
    'growth': ('GROWTH', 'WACHSTUM'), 'trend': ('MOMENTUM', 'MOMENTUM'),
    'money': ('VALUE', 'WERT'), 'stat': ('BY THE NUMBERS', 'IN ZAHLEN'),
    'percent': ('SHARE', 'ANTEIL'), 'idea': ('BIG IDEA', 'NEUE IDEE'),
    'time': ('TIME', 'ZEIT'), 'target': ('FOCUS', 'FOKUS'),
    'people': ('TOGETHER', 'GEMEINSAM'), 'spark': ('ENERGY', 'ENERGIE'),
    'compare': ('COMPARE', 'VERGLEICH'), 'process': ('NEXT STEP', 'NÄCHSTER SCHRITT'),
    'location': ('LOCATION', 'ORT'), 'warning': ('HEADS UP', 'ACHTUNG'),
    'question': ('QUESTION', 'FRAGE'), 'success': ('DONE', 'GESCHAFFT'),
    'calendar': ('DATE', 'TERMIN'), 'heart': ('FEELING', 'GEFÜHL'),
    'quote': ('IN WORDS', 'IN WORTEN'),
}

METRIC_LABELS = {
    'percent': ('Share', 'Anteil'), 'money': ('Value', 'Mehrwert'),
    'stat': ('By the numbers', 'In Zahlen'), 'calendar': ('Milestone', 'Meilenstein'),
}

NUM_WORDS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
    'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12,
    'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'sixteen': 16, 'seventeen': 17,
    'eighteen': 18, 'nineteen': 19, 'twenty': 20, 'thirty': 30, 'forty': 40,
    'fifty': 50, 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
    'hundred': 100, 'thousand': 1000, 'million': 1000000, 'billion': 1000000000,
    'null': 0, 'eins': 1, 'ein': 1, 'eine': 1, 'zwei': 2, 'drei': 3, 'vier': 4,
    'fünf': 5, 'fuenf': 5, 'sechs': 6, 'sieben': 7, 'acht': 8, 'neun': 9, 'zehn': 10,
    'elf': 11, 'zwölf': 12, 'zwoelf': 12, 'dreizehn': 13, 'vierzehn': 14,
    'fünfzehn': 15, 'fuenfzehn': 15, 'sechzehn': 16, 'siebzehn': 17, 'achtzehn': 18,
    'neunzehn': 19, 'zwanzig': 20, 'dreißig': 30, 'dreissig': 30, 'vierzig': 40,
    'fünfzig': 50, 'fuenfzig': 50, 'sechzig': 60, 'siebzig': 70, 'achtzig': 80,
    'neunzig': 90, 'hundert': 100, 'tausend': 1000, 'millionen': 1000000,
    'milliarde': 1000000000, 'milliarden': 1000000000, 'mio': 1000000, 'mrd': 1000000000,
}

# Unit words should never open a scene on their own; they belong to the number.
UNIT_WORDS = {
    'million', 'millionen', 'mio', 'milliarde', 'milliarden', 'billion', 'mrd',
    'thousand', 'tausend', 'hundred', 'hundert', 'percent', 'prozent', 'euro',
    'euros', 'dollar', 'dollars', 'cent', 'pfund', 'pound',
}


def _clip(text, limit):
    text = re.sub(r'\s+', ' ', str(text or '')).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0]
    return (cut or text[:limit]).rstrip(' ,.;:') + '…'


def _phrase_label(text):
    clean = re.sub(r'\s+', ' ', str(text or '')).strip(' .,!?;:')
    words = clean.split()
    if not words:
        return 'Moment'
    label = ' '.join(words[:6])
    if len(words) > 6:
        label += '…'
    return label[:58]


def _currency(text):
    low = text.lower()
    if '€' in text or re.search(r'\beuros?\b', low):
        return '€'
    if '£' in text or re.search(r'\b(pounds?|pfund)\b', low):
        return '£'
    if '$' in text or re.search(r'\b(dollars?|usd)\b', low):
        return '$'
    return ''


def _word_number(text):
    total = current = 0
    found = False
    magnitude_only = True
    for raw in re.findall(r'[A-Za-zÀ-ÿ]+', text.lower()):
        value = NUM_WORDS.get(raw)
        if value is None:
            continue
        found = True
        if value >= 1000:
            total += (current or 1) * value
            current = 0
        elif value == 100:
            current = (current or 1) * 100
        else:
            current += value
            magnitude_only = False
    if not found or magnitude_only:
        return None
    return total + current


def _format_count(n):
    if n >= 1000000:
        return f'{n / 1000000:g}M'
    if n >= 1000:
        return f'{n / 1000:g}K'
    return str(n)


def _metric(text):
    """Return a spoken metric only when the words actually contained one."""
    low = text.lower()
    match = re.search(r'(-?\d+(?:[.,]\d+)?)', text)
    if match:
        num = match.group(1)
        around = text[max(0, match.start() - 3):match.end() + 26]
        lowr = around.lower()
        tail = text[match.end():match.end() + 14].lower()
        suffix = ''
        if re.match(r'\s*(k|thousand|tausend)\b', tail):
            suffix = 'K'
        elif re.match(r'\s*(m|mio|million|millionen|billion|billionen|milliarde|milliarden|mrd|bn)\b', tail):
            suffix = 'M'
        if re.search(r'%|percent|prozent', lowr):
            return {'value': num + '%', 'kind': 'percent'}
        symbol = _currency(around)
        if symbol:
            return {'value': symbol + num + suffix, 'kind': 'money'}
        if suffix:
            return {'value': num + suffix, 'kind': 'stat'}
        if re.match(r'\s*(x|×|times|mal|fach)\b', tail):
            return {'value': num + '×', 'kind': 'stat'}
        if re.fullmatch(r'(19|20)\d{2}', num):
            return {'value': num, 'kind': 'calendar'}
        return {'value': num, 'kind': 'stat'}
    n = _word_number(text)
    if n is not None:
        unit = bool(_currency(text)) or bool(re.search(r'%|percent|prozent', low)) \
            or bool(re.search(r'\b(x|times|mal|fach)\b', low))
        if unit or n >= 100:
            if re.search(r'%|percent|prozent', low):
                return {'value': f'{n}%', 'kind': 'percent'}
            symbol = _currency(text)
            if symbol:
                return {'value': symbol + _format_count(n), 'kind': 'money'}
            if re.search(r'\b(x|times|mal|fach)\b', low):
                return {'value': _format_count(n) + '×', 'kind': 'stat'}
            return {'value': _format_count(n), 'kind': 'stat'}
    return None


def _classify(chunk, lang, seed):
    text = ' '.join(str(word['text']) for word in chunk).strip()
    metric = _metric(text)
    topic = None
    for kind, en, de, pattern in TOPICS:
        if re.search(pattern, text, re.I):
            topic = (kind, de if lang == 'de' else en)
            break
    if topic:
        kind, label = topic
        if metric and kind in WEAK_TOPICS:
            kind = metric['kind']
            label = METRIC_LABELS.get(kind, METRIC_LABELS['stat'])[1 if lang == 'de' else 0]
        return {'kind': kind, 'label': label, 'value': metric['value'] if metric else '',
                'detail': _clip(text, 110), 'strong': True}
    if metric:
        kind = metric['kind']
        return {'kind': kind, 'label': METRIC_LABELS[kind][1 if lang == 'de' else 0],
                'value': metric['value'], 'detail': _clip(text, 110), 'strong': True}
    return {'kind': GENERIC_KINDS[seed % len(GENERIC_KINDS)], 'label': _phrase_label(text),
            'value': '', 'detail': '', 'strong': False}


def _phrase_chunks(words, size):
    chunks, current = [], []
    for word in words:
        if current and (len(current) >= size or word['start'] - current[-1]['end'] > .62):
            chunks.append(current)
            current = []
        current.append(word)
        if re.search(r'[.!?]$', str(word.get('text', ''))):
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    merged = []
    for chunk in chunks:
        duration = chunk[-1]['end'] - chunk[0]['start']
        start_token = re.sub(r'[^\w%€$£]', '', str(chunk[0].get('text', '')).lower())
        starts_unit = start_token in UNIT_WORDS or (start_token[:1] and start_token[:1] in '€$£%')
        if merged:
            previous = merged[-1]
            previous_duration = previous[-1]['end'] - previous[0]['start']
            if (previous_duration < .55 or duration < .55 or starts_unit) and \
                    chunk[-1]['end'] - previous[0]['start'] < 7:
                previous.extend(chunk)
                continue
        merged.append(list(chunk))
    return merged


def make_popups(words, language, density=1):
    """Build a back-to-back infographic track from spoken phrases.

    density 0 keeps only recognisable topics/metrics, 1 visualises every phrase
    and 2 uses shorter phrases so the graphic changes more often.
    """
    if not words:
        return []
    lang = 'de' if str(language or '').lower().startswith('de') else 'en'
    size = {0: 8, 1: 5, 2: 3}.get(int(density), 5)
    hold = {0: 2.4, 1: 1.6, 2: 1.1}.get(int(density), 1.6)
    chunks = _phrase_chunks(words, size)
    result, last_strong = [], -99
    for index, chunk in enumerate(chunks):
        info = _classify(chunk, lang, index)
        start = float(chunk[0]['start'])
        if density == 0:
            if not info['strong'] or start - last_strong < 4:
                continue
        if info['strong']:
            last_strong = start
        last_end = float(chunk[-1]['end'])
        next_start = float(chunks[index + 1][0]['start']) if index + 1 < len(chunks) else None
        end = last_end + hold
        if next_start is not None:
            # Never overlap the next scene; the hold yields to the following phrase.
            end = min(end, next_start - .03)
            end = max(end, min(start + .75, next_start - .03))
        else:
            end = max(end, start + .75)
        result.append({'start': round(start, 3), 'end': round(end, 3),
                        'label': info['label'], 'kind': info['kind'],
                        'detail': info['detail'], 'value': info['value']})
    if not result and words and density == 0:
        return make_popups(words, language, 1)
    return result


# ---------------------------------------------------------------- motion + style
def _font(size, bold=True):
    from .engine import font
    return font(size, bold)


def _clamp(value, low=0.0, high=1.0):
    return low if value < low else high if value > high else value


def _ease_out_cubic(x):
    x = _clamp(x)
    return 1 - (1 - x) ** 3


def _ease_out_back(x):
    x = _clamp(x) - 1
    s = 1.70158
    return 1 + (s + 1) * x ** 3 + s * x ** 2


def _alpha(color, amount):
    return (color[0], color[1], color[2], max(0, min(255, int(amount))))


def _luminance(color):
    return .299 * color[0] + .587 * color[1] + .114 * color[2]


def _ink_accent(accent, theme):
    if theme in ('glass_white', 'white_green'):
        return (18, 104, 61, 255)
    if theme == 'studio' and _luminance(accent) > 142:
        f = .42
        return (int(accent[0] * f), int(accent[1] * f), int(accent[2] * f), 255)
    return accent


THEMES = {
    'dark_glass': {'top':(22,32,49,210),'bottom':(15,23,42,192),
                   'ink':(255,255,255,255),'muted':(222,233,226,255),'glow':58,'sheen':22},
    'glass_white': {'top': (255,255,255,236), 'bottom': (231,246,239,205),
                    'ink': (11,35,26,255), 'muted': (37,65,53,255), 'glow': 80, 'sheen': 34},
    'white_green': {'top': (255,255,255,255), 'bottom': (225,247,232,255),
                    'ink': (10,42,27,255), 'muted': (36,72,54,255), 'glow': 105, 'sheen': 54},
    'transparent': {'top': (0,0,0,0), 'bottom': (0,0,0,0),
                    'ink': (255,255,255,255), 'muted': (242,255,247,255), 'glow': 0, 'sheen': 0},
    'signature': {'top': (64,64,64,220), 'bottom': (20,20,20,235),
                  'ink': (255,255,255,255), 'muted': (220,230,223,240),
                  'glow': 90, 'sheen': 44},
    'aurora': {'top': (31, 35, 64, 243), 'bottom': (9, 11, 22, 249),
               'ink': (247, 248, 255, 255), 'muted': (184, 191, 214, 235),
               'glow': 118, 'sheen': 34},
    'noir': {'top': (13, 14, 21, 249), 'bottom': (0, 0, 0, 252),
             'ink': (247, 247, 251, 255), 'muted': (149, 155, 172, 230),
             'glow': 158, 'sheen': 22},
    'studio': {'top': (251, 250, 247, 246), 'bottom': (232, 230, 225, 250),
               'ink': (22, 24, 36, 255), 'muted': (86, 91, 107, 230),
               'glow': 74, 'sheen': 40},
}


def _palette(theme):
    values = THEMES.get(theme, THEMES['aurora'])
    return values['ink'], values['muted']


@lru_cache(maxsize=32)
def _gradient(w, h, top, bottom):
    image = Image.new('RGBA', (w, h))
    draw = ImageDraw.Draw(image)
    for y in range(h):
        t = y / max(1, h - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(4))
        draw.line((0, y, w, y), fill=color)
    return image


@lru_cache(maxsize=32)
def _rounded_mask(w, h, radius):
    mask = Image.new('L', (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    return mask


@lru_cache(maxsize=48)
def _card_bg(w, h, accent, theme):
    values = THEMES.get(theme, THEMES['aurora'])
    image = _gradient(w, h, values['top'], values['bottom']).copy()
    sheen = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sheen)
    draw.ellipse((-w * .25, -h * .55, w * .72, h * .58), fill=_alpha(accent, values['sheen']))
    draw.ellipse((w * .58, -h * .45, w * 1.2, h * .55), fill=_alpha(accent, values['sheen'] * .7))
    image.alpha_composite(sheen.filter(ImageFilter.GaussianBlur(max(4, int(h * .14)))))
    draw = ImageDraw.Draw(image)
    if theme in ('glass_white', 'white_green'):
        rim = (255,255,255,248) if theme=='glass_white' else (27,145,84,200)
        draw.rounded_rectangle((1,1,w-2,h-2),radius=max(6,int(h*.085)),outline=rim,width=max(1,int(h*.012)))
    draw.line((w * .06, 1, w * .94, 1), fill=(255, 255, 255, 34 if theme != 'studio' else 80), width=1)
    return image


@lru_cache(maxsize=32)
def _card_glow(cw, ch, pad, radius, accent, theme):
    values = THEMES.get(theme, THEMES['aurora'])
    image = Image.new('RGBA', (cw + 2 * pad, ch + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle((pad, pad, pad + cw, pad + ch),
                                            radius=radius, fill=_alpha(accent, values['glow']))
    return image.filter(ImageFilter.GaussianBlur(max(3, int(pad * .55))))


def _fit_font(draw, text, max_w, size, min_size, bold=True):
    size, min_size = int(size), max(8, int(min_size))
    face = _font(size, bold)
    while size > min_size and draw.textlength(text, font=face) > max_w:
        size -= 1
        face = _font(size, bold)
    return face


def _wrap(draw, text, face, max_w, max_lines=2):
    words = str(text).split()
    if not words:
        return []
    lines, current = [], ''
    for word in words:
        trial = (current + ' ' + word).strip()
        if not current or draw.textlength(trial, font=face) <= max_w:
            current = trial
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines and current:
        lines.append(current)
    elif current and len(lines) == max_lines:
        last = lines[-1]
        while len(last) > 2 and draw.textlength(last + ' …', font=face) > max_w:
            last = last[:-1]
        lines[-1] = last.rstrip(' ,.;:') + '…'
    return lines


def _tracked(draw, xy, text, face, fill, tracking):
    x, y = xy
    for char in text:
        draw.text((x, y), char, font=face, fill=fill, anchor='lm')
        x += draw.textlength(char, font=face) + tracking
    return x


def _dot(draw, x, y, radius, fill):
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill)


def _paste(base, card, x, y):
    x, y = max(0, int(round(x))), max(0, int(round(y)))
    cw, ch = card.size
    if x + cw > base.width:
        cw = base.width - x
    if y + ch > base.height:
        ch = base.height - y
    if cw <= 0 or ch <= 0:
        return
    base.alpha_composite(card.crop((0, 0, cw, ch)), (x, y))


# ---------------------------------------------------------------- card layout
def _draw_content(card, popup, phase, dur, accent, stroke, ink, muted, theme, lang, w, h, prog):
    decor = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(decor)
    margin = h * .105
    kind = popup.get('kind') if popup.get('kind') in KINDS else 'idea'
    label = str(popup.get('label') or 'Moment')
    detail = str(popup.get('detail') or '')
    value = str(popup.get('value') or '')
    kicker = KICKERS.get(kind, ('INSIGHT', 'EINBLICK'))[1 if lang == 'de' else 0]
    transparent = theme == 'transparent'
    chip = bool(value) and kind not in ('stat', 'percent')
    outline = max(2,int(h*.012)) if transparent else 0

    if kind == 'quote':
        graphic = 0
        text_w = w - 2 * margin
    else:
        graphic = h - 2 * margin
        text_w = w - 2 * margin - graphic - margin * .45
        if text_w < w * .3:
            graphic *= .8
            text_w = w - 2 * margin - graphic - margin * .45

    if theme == 'white_green' and graphic:
        bay_left = w - margin - graphic - margin*.25
        draw.rounded_rectangle((bay_left, margin*.54, w-margin*.54, h-margin*.54),
                               radius=h*.13, fill=(29,157,83,33), outline=(29,157,83,90),
                               width=max(1,int(h*.007)))

    # Corner registration ticks for a designed, editorial finish.
    tick = h * .05
    for ax, ay, sx, sy in ((margin * .45, margin * .45, 1, 1),
                           (w - margin * .45, h - margin * .45, -1, -1)):
        draw.line((ax, ay, ax + sx * tick, ay), fill=_alpha(stroke, 105), width=max(1, int(h * .006)))
        draw.line((ax, ay, ax, ay + sy * tick), fill=_alpha(stroke, 105), width=max(1, int(h * .006)))

    # Kicker with a small status dot and letter-spacing.
    kicker_size = h * .065
    kicker_face = _font(max(8, int(kicker_size)))
    kicker_y = margin + kicker_size * .55
    _dot(draw, margin + kicker_size * .26, kicker_y, kicker_size * .23, _alpha(stroke, 235))
    if transparent:
        draw.text((margin+kicker_size*.85,kicker_y),kicker,font=kicker_face,anchor='lm',
                  fill=(230,255,238),stroke_width=outline,stroke_fill=(8,20,14))
    else:
        _tracked(draw,(margin+kicker_size*.85,kicker_y),kicker,kicker_face,
                 _alpha(stroke,238),kicker_size*.11)

    top = margin + kicker_size * 1.8
    bottom = h - margin - (h * .18 if chip else h * .075)
    # Fit to a two-line editorial grid, not a tiny single-line headline.
    label_size = h * .17
    label_face = _font(label_size)
    while label_face.size > h*.105:
        trial=_wrap(draw,label,label_face,text_w,8)
        if len(trial)<=2:break
        label_face=_font(label_face.size-1)
    lines = _wrap(draw, label, label_face, text_w, 2)
    line_h = label_face.size * 1.18
    y = top
    for line in lines:
        draw.text((margin, y), line, font=label_face, fill=ink, stroke_width=outline, stroke_fill=(8,20,14,255))
        y += line_h

    detail = detail.strip()
    if detail and detail.lower() != label.strip().lower():
        detail_size = h * .075
        detail_face = _font(detail_size, bold=False)
        detail_lines = _wrap(draw, detail, detail_face, text_w, 2)
        detail_h = detail_face.size * 1.2
        y += h * .035
        while detail_lines and y + len(detail_lines) * detail_h > bottom - h * .012:
            detail_lines = detail_lines[:-1]
        for line in detail_lines:
            draw.text((margin, y), line, font=detail_face, fill=muted, stroke_width=outline, stroke_fill=(8,20,14,255))
            y += detail_h

    if chip:
        value_face = _font(max(8, int(h * .082)))
        text_width = draw.textlength(value, font=value_face)
        box_w = text_width + h * .075
        box_h = h * .11
        box_y = h - margin - box_h
        draw.rounded_rectangle((margin, box_y, margin + box_w, box_y + box_h),
                               radius=box_h * .5, fill=_alpha(accent, 238))
        text_color = (13, 15, 24, 255) if _luminance(accent) > 135 else (255, 255, 255, 255)
        draw.text((margin + h * .038, box_y + box_h * .5), value, font=value_face,
                  anchor='lm', fill=text_color)

    # Animated progress rule anchors the typography.
    rule_y = h - margin
    draw.line((margin, rule_y, margin + text_w, rule_y), fill=_alpha(ink, 32),
              width=max(1, int(h * .006)))
    draw.line((margin, rule_y, margin + text_w * prog, rule_y), fill=_alpha(stroke, 238),
              width=max(2, int(h * .009)))

    if kind == 'quote':
        draw.text((w - margin - h * .06, h * .30), '“', font=_font(int(h * .82)),
                  anchor='mm', fill=_alpha(stroke, 70))
    else:
        gx, gy = w - margin - graphic / 2, h * .5
        # The icon and its orbit move at different rates for a layered, dimensional reveal.
        lift = math.sin(phase*3.6)*graphic*.027-(1-prog)*graphic*.1
        size = graphic*(.76+.17*_ease_out_back(prog))
        if kind not in ('growth','trend','stat','percent','compare','process'):
            orbit = (gx-graphic*.49,gy-graphic*.30,gx+graphic*.49,gy+graphic*.30)
            turn = phase*125
            draw.arc(orbit,turn,turn+112,fill=_alpha(stroke,155),width=max(1,int(graphic*.015)))
            draw.arc(orbit,turn+175,turn+235,fill=_alpha(stroke,80),width=max(1,int(graphic*.01)))
        if transparent:
            # A shadow hugs the illustration itself, leaving the rest of the footage clear.
            icon = Image.new('RGBA',(w,h))
            _illustration(ImageDraw.Draw(icon),kind,gx,gy+lift,size,accent,stroke,ink,muted,phase,value)
            mask=icon.getchannel('A').filter(ImageFilter.MaxFilter(5))
            shadow=Image.new('RGBA',(w,h),(8,20,14));shadow.putalpha(mask)
            decor.alpha_composite(shadow,(0,max(1,int(graphic*.012))))
            decor.alpha_composite(icon)
        else:
            _illustration(draw,kind,gx,gy+lift,size,accent,stroke,ink,muted,phase,value)
        for index in range(3):
            angle=phase*1.8+index*2.1
            px=gx+math.cos(angle)*graphic*.48
            py=gy+math.sin(angle)*graphic*.41
            r=graphic*(.022+.012*math.sin(phase*5+index))
            draw.polygon([(px,py-r),(px+r*.65,py),(px,py+r),(px-r*.65,py)],fill=_alpha(stroke,190))
        divider_x = margin + text_w + margin * .2
        draw.line((divider_x, margin + h * .05, divider_x, h - margin - h * .05),
                  fill=_alpha(ink, 24), width=1)

    # Blend all translucent decoration over the glass card in one pass.
    card.alpha_composite(decor)

    if transparent:
        return

    # Glass sheen travelling across the card (stepped alpha, no per-frame blur).
    sheen = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheen)
    sweep = (phase / 2.7) % 1
    sx = -w * .38 + sweep * (w * 1.76)
    base_alpha = 5 if theme != 'studio' else 10
    for inset, alpha in ((0, base_alpha), (w * .028, base_alpha + 4),
                         (w * .056, base_alpha + 8)):
        left = sx + inset
        right = sx + w * .15 - inset
        sd.polygon([(left, 0), (right, 0), (right - h * .55, h), (left - h * .55, h)],
                   fill=(255, 255, 255, alpha))
    card.alpha_composite(sheen)


def _popup_card(popup, phase, dur, width, height, accent, theme, lang):
    """Render one popup at output resolution (with its own glow padding)."""
    ss = 2.0 if width < 620 else 1.5
    cw, ch = max(2, int(round(width * ss))), max(2, int(round(height * ss)))
    outer = max(6, int(round(height * .10)))
    pad = max(3, int(round(outer * ss)))
    radius = max(6, int(round(ch * .085)))
    ink, muted = _palette(theme)
    stroke = _ink_accent(accent, theme)
    panel = _card_glow(cw, ch, pad, radius, accent, theme).copy()
    card = Image.new('RGBA', (cw, ch), (0, 0, 0, 0))
    if theme != 'transparent':
        card.alpha_composite(_card_bg(cw, ch, accent, theme))
    prog = _ease_out_cubic(_clamp(phase / max(.45, dur * .38)))
    _draw_content(card, popup, phase, dur, accent, stroke, ink, muted, theme, lang, cw, ch, prog)
    card.putalpha(ImageChops.multiply(card.getchannel('A'), _rounded_mask(cw, ch, radius)))
    panel.alpha_composite(card, (pad, pad))
    out = panel.resize((max(1, width + 2 * outer), max(1, height + 2 * outer)), Image.LANCZOS)
    return out, outer


# ---------------------------------------------------------------- illustrations
def _g_growth(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    base = cy + s * .35
    count, bw, gap = 4, s * .12, s * .058
    total = count * bw + (count - 1) * gap
    heights, shades = (.26, .45, .66, .92), (90, 135, 185, 255)
    for j in range(1, 4):
        y = base - s * .92 * j / 3
        d.line((cx - total / 2 - s * .03, y, cx + total / 2 + s * .03, y),
               fill=_alpha(ink, 22), width=max(1, int(s * .007)))
    tops = []
    for i, height in enumerate(heights):
        grow = _ease_out_cubic(_clamp((phase - .09 * i) / .55))
        x = cx - total / 2 + i * (bw + gap)
        bh = s * height * grow
        depth = min(bw*.30,bh*.25)
        if depth > 1:
            d.polygon([(x+bw,base-bh),(x+bw+depth,base-bh-depth),(x+bw+depth,base-depth),(x+bw,base)],
                      fill=_alpha(stroke,180))
            d.polygon([(x,base-bh),(x+depth,base-bh-depth),(x+bw+depth,base-bh-depth),(x+bw,base-bh)],
                      fill=_alpha(ink,120))
        d.rounded_rectangle((x, base - bh, x + bw, base), radius=bw * .27,
                            fill=_alpha(accent, shades[i]))
        tops.append((x + bw / 2, base - bh))
    if len(tops) > 1:
        d.line(tops, fill=_alpha(ink, 215), width=max(2, int(s * .02)), joint='curve')
    _dot(d, tops[-1][0], tops[-1][1], s * .055, _alpha(accent, 55))
    _dot(d, tops[-1][0], tops[-1][1], s * .03, stroke)
    d.line((cx - total / 2 - s * .03, base, cx + total / 2 + s * .03, base),
           fill=_alpha(ink, 120), width=max(1, line // 2))


def _g_trend(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    prog = _ease_out_cubic(_clamp(phase / .7))
    line = max(2, int(s * .024))
    base, top, n, points = cy + s * .34, cy - s * .3, 22, []
    for i in range(n):
        t = i / (n - 1)
        x = cx - s * .43 + s * .86 * t
        rise = .78 * t + .1 * math.sin(t * 6.4 + phase * 1.5) * (1 - t * .35)
        points.append((x, base - (base - top) * rise * prog))
    for j in range(1, 4):
        y = base - (base - top) * j / 3
        d.line((cx - s * .46, y, cx + s * .46, y), fill=_alpha(ink, 20), width=1)
    d.polygon([(points[0][0], base), *points, (points[-1][0], base)], fill=_alpha(accent, 42))
    d.line(points, fill=stroke, width=line, joint='curve')
    d.line((cx - s * .46, base, cx + s * .46, base), fill=_alpha(ink, 110), width=max(1, line // 2))
    tip = points[-1]
    _dot(d, tip[0], tip[1], s * .06, _alpha(accent, 45))
    _dot(d, tip[0], tip[1], s * .032, stroke)
    orbit = phase * 1.3
    _dot(d, tip[0] + math.cos(orbit) * s * .09, tip[1] + math.sin(orbit) * s * .09,
         s * .014, _alpha(accent, 150))


def _g_money(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    w, h = s * .76, s * .4
    x0, y0 = cx - w / 2, cy - h * .05
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=h * .22,
                        fill=_alpha(accent, 58), outline=_alpha(stroke, 210), width=line)
    d.ellipse((x0 + w * .07, y0 + h * .2, x0 + w * .43, y0 + h * .8),
              outline=_alpha(ink, 160), width=max(1, line // 2))
    symbol = _currency(value) or '¤'
    d.text((x0 + w * .72, y0 + h * .5), symbol, font=_font(max(8, int(h * .55))),
           anchor='mm', fill=ink)
    ax, ay0, ay1 = cx + w * .34, cy + s * .33, cy - s * .26
    d.line((ax, ay0, ax, ay1), fill=_alpha(ink, 200), width=line)
    d.polygon([(ax, ay1 - s * .08), (ax - s * .07, ay1 + s * .02),
               (ax + s * .07, ay1 + s * .02)], fill=stroke)
    for i in range(3):
        a = phase * .9 + i * 2.1
        rr = s * (.32 + .04 * math.sin(phase * 2 + i))
        _dot(d, cx + math.cos(a) * rr, cy + math.sin(a) * rr, s * .013, _alpha(accent, 120))


def _g_target(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    pulse = (phase * .75) % 1
    rr = s * (.14 + .4 * pulse)
    d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr),
              outline=_alpha(accent, 140 * (1 - pulse)), width=max(1, line // 2))
    for i, radius in enumerate((.42, .28, .14)):
        d.ellipse((cx - radius * s, cy - radius * s, cx + radius * s, cy + radius * s),
                  outline=_alpha(stroke, 255 - i * 55), width=line)
    tail, tip = (cx - s * .4, cy + s * .4), (cx, cy)
    d.line((tail, tip), fill=ink, width=line * 2)
    dx, dy = tip[0] - tail[0], tip[1] - tail[1]
    length = math.hypot(dx, dy) or 1
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    hl, hw = s * .12, s * .065
    d.polygon([tip, (tip[0] - ux * hl + px * hw, tip[1] - uy * hl + py * hw),
               (tip[0] - ux * hl - px * hw, tip[1] - uy * hl - py * hw)], fill=stroke)
    _dot(d, cx, cy, s * .025, ink)


def _g_time(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    r, line = s * .4, max(2, int(s * .022))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_alpha(ink, 16),
              outline=_alpha(stroke, 220), width=line)
    for i in range(12):
        angle = -math.pi / 2 + i * math.pi / 6
        inner = r * (.82 if i % 3 else .74)
        d.line((cx + math.cos(angle) * inner, cy + math.sin(angle) * inner,
                cx + math.cos(angle) * r * .9, cy + math.sin(angle) * r * .9),
               fill=_alpha(ink, 160 if i % 3 == 0 else 90), width=max(1, line // 2))
    angle = -math.pi / 2 + phase * .85
    d.line((cx, cy, cx + math.cos(angle) * r * .58, cy + math.sin(angle) * r * .58),
           fill=stroke, width=line)
    d.line((cx, cy, cx - s * .2, cy - s * .06), fill=ink, width=max(2, line // 2))
    _dot(d, cx, cy, s * .028, ink)
    orbit = -math.pi / 2 + phase * 1.25
    _dot(d, cx + math.cos(orbit) * r * 1.08, cy + math.sin(orbit) * r * 1.08,
         s * .018, _alpha(accent, 170))


def _g_people(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    d.arc((cx - s * .38, cy - s * .2, cx + s * .38, cy + s * .34), 200, 340,
          fill=_alpha(stroke, 145), width=max(1, line // 2))
    for i, (dx, dy) in enumerate(((-.27, .07), (0, -.08), (.27, .07))):
        x = cx + s * dx
        y = cy + s * dy + math.sin(phase * 1.5 + i * 1.6) * s * .012
        radius = s * .095
        d.ellipse((x - radius, y - radius - s * .13, x + radius, y - radius + s * .13),
                  fill=_alpha(accent, 225 - i * 35))
        d.rounded_rectangle((x - s * .16, y + s * .02, x + s * .16, y + s * .32),
                            radius=s * .09, fill=_alpha(ink, 190))
    for i in range(3):
        angle = phase * .8 + i * 2.09
        rr = s * (.44 + .03 * math.sin(phase * 2 + i))
        _dot(d, cx + math.cos(angle) * rr, cy + math.sin(angle) * rr, s * .013,
             _alpha(accent, 110))


def _g_spark(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    prog = _ease_out_cubic(_clamp(phase / .5))
    _dot(d, cx, cy, s * .5, _alpha(accent, 14))
    bolt = [(cx + s * .14, cy - s * .46), (cx - s * .3, cy + s * .08),
            (cx - s * .03, cy + s * .08), (cx - s * .14, cy + s * .46),
            (cx + s * .32, cy - s * .06), (cx + s * .04, cy - s * .06)]
    bolt = [(cx + (x - cx) * prog, cy + (y - cy) * prog) for x, y in bolt]
    d.polygon(bolt, fill=accent)
    d.line([*bolt, bolt[0]], fill=_alpha(stroke, 230), width=max(2, int(s * .018)), joint='curve')
    for i in range(6):
        angle = phase * 1.4 + i * math.pi / 3
        rr = s * (.46 + .06 * math.sin(phase * 2 + i))
        _dot(d, cx + math.cos(angle) * rr, cy + math.sin(angle) * rr, s * .017,
             _alpha(accent, 130))


def _g_idea(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    d.ellipse((cx - s * .35, cy - s * .46, cx + s * .35, cy + s * .22),
              fill=_alpha(accent, 26))
    for angle in (-2.7, -2.2, -1.65, -1.1, -.5):
        r0 = s * (.39 + .02 * math.sin(phase * 2 + angle))
        r1 = r0 + s * (.08 + .03 * math.sin(phase * 3 + angle))
        d.line((cx + math.cos(angle) * r0, cy + math.sin(angle) * r0,
                cx + math.cos(angle) * r1, cy + math.sin(angle) * r1),
               fill=stroke, width=max(1, line // 2))
    d.ellipse((cx - s * .26, cy - s * .38, cx + s * .26, cy + s * .14),
              outline=stroke, width=line * 2)
    d.line((cx - s * .1, cy - s * .02, cx - s * .03, cy + s * .1,
            cx + s * .03, cy - s * .06, cx + s * .1, cy + s * .04),
           fill=ink, width=max(1, line // 2), joint='curve')
    d.line((cx - s * .12, cy + s * .16, cx - s * .12, cy + s * .34,
            cx + s * .12, cy + s * .34, cx + s * .12, cy + s * .16),
           fill=ink, width=line, joint='curve')
    for yy in (cy + s * .23, cy + s * .29):
        d.line((cx - s * .1, yy, cx + s * .1, yy), fill=ink, width=max(1, line // 2))


def _g_compare(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    prog = _ease_out_cubic(_clamp(phase / .6))
    line = max(2, int(s * .022))
    d.line((cx, cy - s * .42, cx, cy + s * .42), fill=_alpha(ink, 40), width=1)
    bh = s * .5 * prog
    d.rounded_rectangle((cx - s * .32, cy + s * .36 - bh, cx - s * .1, cy + s * .36),
                        radius=s * .04, fill=accent)
    d.line((cx - s * .32, cy + s * .36 - bh - s * .06, cx - s * .21,
            cy + s * .36 - bh - s * .15, cx - s * .1, cy + s * .36 - bh - s * .06),
           fill=stroke, width=line, joint='curve')
    bh2 = s * .3 * prog
    d.rounded_rectangle((cx + s * .1, cy + s * .36 - bh2, cx + s * .32, cy + s * .36),
                        radius=s * .04, fill=_alpha(ink, 110))
    d.line((cx + s * .1, cy + s * .36 - bh2 - s * .14, cx + s * .21,
            cy + s * .36 - bh2 - s * .05, cx + s * .32, cy + s * .36 - bh2 - s * .14),
           fill=_alpha(ink, 160), width=line, joint='curve')
    d.line((cx - s * .38, cy + s * .37, cx + s * .38, cy + s * .37),
           fill=_alpha(ink, 120), width=max(1, line // 2))


def _g_process(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    prog = _ease_out_cubic(_clamp(phase / .7))
    line = max(2, int(s * .022))
    count, x0, step = 4, cx - s * .36, s * .24
    positions = [x0 + step * i for i in range(count)]
    for i in range(1, count):
        active = _clamp(prog * 1.35 * count - i)
        d.line((positions[i] - step, cy, positions[i], cy),
               fill=_alpha(accent, 210) if active > 0 else _alpha(ink, 45), width=line)
    for i, x in enumerate(positions):
        active = _clamp(prog * 1.35 * count - i)
        radius = s * .072
        fill = _alpha(accent, 225) if active > 0 else _alpha(ink, 40)
        d.ellipse((x - radius, cy - radius, x + radius, cy + radius), fill=fill,
                  outline=_alpha(ink, 150), width=max(1, line // 2))
        d.text((x, cy), str(i + 1), font=_font(max(8, int(s * .08))), anchor='mm',
               fill=(10, 12, 20, 255) if active > 0 and _luminance(accent) > 135 else ink)
    tip = positions[-1]
    d.line((tip, cy, tip + s * .1, cy - s * .13), fill=_alpha(ink, 140),
           width=max(1, line // 2))
    d.line((tip, cy, tip + s * .1, cy + s * .13), fill=_alpha(ink, 140),
           width=max(1, line // 2))


def _g_location(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    r, line = s * .37, max(2, int(s * .022))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_alpha(ink, 16),
              outline=_alpha(stroke, 200), width=line)
    d.arc((cx - r * .5, cy - r, cx + r * .5, cy + r), 0, 360,
          fill=_alpha(stroke, 130), width=max(1, line // 2))
    d.arc((cx - r * .85, cy - r, cx + r * .85, cy + r), 0, 360,
          fill=_alpha(stroke, 80), width=max(1, line // 2))
    for yy in (-.25, 0, .25):
        d.line((cx - r * .93, cy + r * yy, cx + r * .93, cy + r * yy),
               fill=_alpha(stroke, 85), width=max(1, line // 2))
    bob = math.sin(min(phase, 1) * math.pi) * s * .03
    py = cy - s * .12 - bob
    d.ellipse((cx - s * .085, py - s * .085, cx + s * .085, py + s * .085), fill=accent)
    d.polygon([(cx - s * .07, py + s * .03), (cx + s * .07, py + s * .03),
               (cx, py + s * .23)], fill=accent)
    _dot(d, cx, py, s * .03, ink)
    pulse = (phase * .8) % 1
    rr = s * (.04 + .16 * pulse)
    d.ellipse((cx - rr, cy + s * .22 - rr * .35, cx + rr, cy + s * .22 + rr * .35),
              outline=_alpha(accent, 130 * (1 - pulse)), width=max(1, line // 2))


def _g_warning(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    pulse = (phase * .85) % 1
    rr = s * (.4 + .14 * pulse)
    d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr),
              outline=_alpha(accent, 90 * (1 - pulse)), width=max(1, line // 2))
    triangle = [(cx, cy - s * .42), (cx - s * .42, cy + s * .34),
                (cx + s * .42, cy + s * .34)]
    d.polygon(triangle, fill=_alpha(accent, 34))
    d.line([*triangle, triangle[0]], fill=stroke, width=line * 2, joint='curve')
    d.line((cx, cy - s * .14, cx, cy + s * .1), fill=ink, width=line * 2)
    _dot(d, cx, cy + s * .23, s * .025, ink)


def _g_question(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    d.text((cx - s * .01, cy - s * .04), '?', font=_font(max(8, int(s * .7))),
           anchor='mm', fill=accent)
    for i in range(3):
        angle = phase * 1.2 + i * 2.09
        rr = s * (.43 + .02 * math.sin(phase * 2 + i))
        _dot(d, cx + math.cos(angle) * rr, cy + math.sin(angle) * rr, s * .016,
             _alpha(stroke, 160))
    d.line((cx - s * .3, cy + s * .42, cx, cy + s * .22, cx + s * .3, cy + s * .42),
           fill=_alpha(ink, 90), width=max(1, line // 2), joint='curve')


def _g_success(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    sweep = _ease_out_cubic(_clamp(phase / .8))
    d.arc((cx - s * .4, cy - s * .4, cx + s * .4, cy + s * .4), -90, -90 + 330 * sweep,
          fill=_alpha(accent, 185), width=line)
    points = [(cx - s * .22, cy + s * .02), (cx - s * .06, cy + s * .2),
              (cx + s * .24, cy - s * .2)]
    grow = _clamp(phase / .55)
    if grow < .4:
        t = grow / .4
        end = (points[0][0] + (points[1][0] - points[0][0]) * t,
               points[0][1] + (points[1][1] - points[0][1]) * t)
        d.line((points[0], end), fill=stroke, width=line * 2)
    else:
        t = (grow - .4) / .6
        end = (points[1][0] + (points[2][0] - points[1][0]) * t,
               points[1][1] + (points[2][1] - points[1][1]) * t)
        d.line((points[0], points[1], end), fill=stroke, width=line * 2, joint='curve')
    for i in range(8):
        angle = i * math.pi / 4 + phase * .2
        rr = s * (.46 + .05 * math.sin(phase * 3 + i))
        _dot(d, cx + math.cos(angle) * rr, cy + math.sin(angle) * rr, s * .014,
             _alpha(accent, 140))


def _g_calendar(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    w, h = s * .68, s * .64
    x0, y0 = cx - w / 2, cy - h / 2
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=s * .06,
                        fill=_alpha(ink, 16), outline=_alpha(stroke, 200), width=line)
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h * .23), radius=s * .05,
                        fill=_alpha(accent, 215))
    for dx in (.3, .7):
        d.line((x0 + w * dx, y0 - h * .05, x0 + w * dx, y0 + h * .08),
               fill=ink, width=line)
    for row in range(3):
        for col in range(4):
            x = x0 + w * (.18 + .21 * col)
            y = y0 + h * (.36 + .19 * row)
            if row == 1 and col == 2:
                pulse = 1 + .08 * math.sin(phase * 4)
                d.ellipse((x - s * .045 * pulse, y - s * .045 * pulse,
                           x + s * .045 * pulse, y + s * .045 * pulse), fill=accent)
            else:
                _dot(d, x, y, s * .02, _alpha(ink, 110))


def _g_heart(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    line = max(2, int(s * .022))
    points = []
    for i in range(48):
        a = 2 * math.pi * i / 48
        x = 16 * math.sin(a) ** 3
        y = 13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)
        points.append((cx + x * s * .021, cy - y * s * .019 + s * .03))
    d.polygon(points, fill=accent)
    base = cy + s * .03
    ecg = [(cx - s * .4, base), (cx - s * .16, base), (cx - s * .1, base - s * .11),
           (cx - s * .03, base + s * .12), (cx + s * .04, base - s * .18),
           (cx + s * .1, base), (cx + s * .4, base)]
    d.line(ecg, fill=_alpha(ink, 220), width=max(2, int(s * .02)), joint='curve')
    pulse = (phase * .7) % 1
    idx = min(len(ecg) - 1, int(pulse * (len(ecg) - 1)))
    _dot(d, ecg[idx][0], ecg[idx][1], s * .022, _alpha(ink, 230))
    for i in range(4):
        angle = phase * .8 + i * 1.57
        rr = s * (.42 + .03 * math.sin(phase * 2 + i))
        _dot(d, cx + math.cos(angle) * rr, cy + math.sin(angle) * rr, s * .012,
             _alpha(stroke, 120))


def _g_stat(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    prog = _ease_out_cubic(_clamp(phase / .7))
    line = max(2, int(s * .026))
    radius = s * .46
    d.arc((cx - radius, cy - radius, cx + radius, cy + radius), -90, 270,
          fill=_alpha(ink, 28), width=line)
    d.arc((cx - radius, cy - radius, cx + radius, cy + radius), -90, -90 + 340 * prog,
          fill=stroke, width=line)
    if value:
        size = int(s * .33)
        face = _font(size)
        while size > s * .11 and d.textlength(value, font=face) > s * .8:
            size -= 1
            face = _font(size)
        d.text((cx, cy), value, font=face, anchor='mm', fill=ink)
    else:
        base, points = cy + s * .18, []
        for i in range(9):
            t = i / 8
            x = cx - s * .3 + s * .6 * t
            y = base - s * .36 * (t * .8 + .15 * math.sin(t * 7 + phase)) * (.4 + .6 * prog)
            points.append((x, y))
        d.line(points, fill=stroke, width=max(2, int(s * .02)), joint='curve')
        _dot(d, points[-1][0], points[-1][1], s * .026, stroke)
    for i in range(12):
        angle = -math.pi / 2 + i * math.pi / 6
        d.line((cx + math.cos(angle) * radius * 1.04, cy + math.sin(angle) * radius * 1.04,
                cx + math.cos(angle) * radius * 1.1, cy + math.sin(angle) * radius * 1.1),
               fill=_alpha(ink, 65), width=max(1, line // 3))


def _g_percent(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    prog = _ease_out_cubic(_clamp(phase / .7))
    radius, line = s * .42, max(3, int(s * .045))
    pct = None
    match = re.search(r'(\d+(?:[.,]\d+)?)', value or '')
    if match:
        try:
            pct = _clamp(float(match.group(1).replace(',', '.')) / 100)
        except ValueError:
            pct = None
    target = pct if pct is not None else .72
    d.arc((cx - radius, cy - radius, cx + radius, cy + radius), 0, 360,
          fill=_alpha(ink, 30), width=line)
    d.arc((cx - radius, cy - radius, cx + radius, cy + radius), -90,
          -90 + 360 * target * prog, fill=stroke, width=line)
    for i in range(24):
        angle = i * math.pi / 12
        r1, r2 = radius * 1.08, radius * 1.16
        d.line((cx + math.cos(angle) * r1, cy + math.sin(angle) * r1,
                cx + math.cos(angle) * r2, cy + math.sin(angle) * r2),
               fill=_alpha(ink, 60), width=max(1, line // 5))
    if value:
        size = int(s * .28)
        face = _font(size)
        while size > s * .1 and d.textlength(value, font=face) > s * .56:
            size -= 1
            face = _font(size)
        d.text((cx, cy), value, font=face, anchor='mm', fill=ink)
    else:
        _dot(d, cx, cy, s * .06, accent)


def _g_list(d, cx, cy, s, accent, stroke, ink, muted, phase, value):
    for i in range(4):
        y = cy - s * .34 + i * s * .22
        grow = _ease_out_cubic(_clamp((phase - .08 * i) / .5))
        _dot(d, cx - s * .3, y, s * .028, accent)
        width = s * (.38 + .16 * ((i * 37) % 3) / 2) * grow
        d.rounded_rectangle((cx - s * .2, y - s * .028, cx - s * .2 + width, y + s * .028),
                            radius=s * .028, fill=_alpha(ink, 170 if i == 0 else 90))


_DRAWERS = {
    'growth': _g_growth, 'trend': _g_trend, 'money': _g_money, 'target': _g_target,
    'time': _g_time, 'people': _g_people, 'spark': _g_spark, 'idea': _g_idea,
    'compare': _g_compare, 'process': _g_process, 'location': _g_location,
    'warning': _g_warning, 'question': _g_question, 'success': _g_success,
    'calendar': _g_calendar, 'heart': _g_heart, 'stat': _g_stat,
    'percent': _g_percent, 'quote': _g_list,
}


def _illustration(draw, kind, cx, cy, size, accent, stroke, ink, muted, phase, value=''):
    drawer = _DRAWERS.get(kind, _g_idea)
    drawer(draw, cx, cy, size, accent, stroke, ink, muted, phase, value)


# ---------------------------------------------------------------- composition
def _caption_groups(words, count):
    from .engine import groups
    return groups(words, count)


def _draw_popup(image, popup, t, geo, project, settings, accent, theme, lang):
    w, h = image.size
    unit = min(w, h)
    start = float(popup.get('start', 0))
    end = float(popup.get('end', start + .1))
    duration = max(.02, end - start)
    phase = max(0.0, t - start)
    enter = min(.5, duration * .38)
    leave = min(.45, duration * .30)
    appear = _ease_out_cubic(_clamp(phase / max(.05, enter)))
    disappear = _ease_out_cubic(_clamp((end - t) / max(.05, leave)))
    alpha = _clamp(min(appear, disappear))
    if alpha <= .005:
        return image

    height = min(geo['vh']*.19, unit*.25) * popup.get('scale',1)
    width = min(geo['vw']*.86, height*2.7)
    # Conservative interval union prevents jumping into a moving speaker's head.
    boxes = [(geo['x']+b[0]*geo['vw'],geo['y']+b[1]*geo['vh'],
              geo['x']+b[2]*geo['vw'],geo['y']+b[3]*geo['vh'])
             for frame in project.get('faces',[]) if start-.5<=frame['time']<=end+.5
             for b in frame['boxes']]
    chosen = None
    margin=unit*.035
    for shrink in [1,.85,.7]:
        ww,hh=width*shrink,height*shrink
        left=geo['x']+margin; right=geo['x']+geo['vw']-ww-margin
        top_y=geo['y']+margin; bottom=geo['y']+geo['vh']-hh-margin
        center=geo['x']+(geo['vw']-ww)/2
        candidates={'top':(center,top_y),'left':(left,geo['y']+geo['vh']*.36),
                    'right':(right,geo['y']+geo['vh']*.36),'bottom':(center,bottom)}
        preference=popup.get('position','auto')
        order=([preference] if preference!='auto' else [])+['top','left','right','bottom']
        for name in order:
            xx,yy=candidates[name]
            rect=(xx-margin*.5,yy-margin*.5,xx+ww+margin*.5,yy+hh+margin*.5)
            overlaps=any(rect[0]<bx2 and rect[2]>bx1 and rect[1]<by2 and rect[3]>by1 for bx1,by1,bx2,by2 in boxes)
            caption=settings.get('caption_y',.7)*h
            caption_overlap=settings.get('captions',True) and yy<caption+unit*.07 and yy+hh>caption-unit*.07
            if not caption_overlap and (not settings.get('safe',True) or not overlaps):
                chosen=(xx,yy,ww,hh);break
        if chosen:break
    if not chosen:return image
    left,top,width,height=chosen
    pop = _ease_out_back(_clamp(phase / max(.05, enter)))
    scale = round(.78 + .22 * min(pop, 1.12), 2)
    scaled_top = top + (height - height * scale) / 2 \
        + (1 - appear) * unit * .018 - (1 - disappear) * unit * .012
    cw = max(2, int(round(width * scale)))
    ch = max(2, int(round(height * scale)))
    card, outer = _popup_card(popup, phase, duration, cw, ch, accent, theme, lang)
    if alpha < .999:
        card.putalpha(card.getchannel('A').point(lambda a: int(a * alpha)))
    _paste(image, card, left + (width-cw)/2 - outer, scaled_top - outer)
    return image


def overlay(project, settings, t, preview=False, *, background=None):
    from .engine import layout
    geo = layout(project, settings, preview)
    w, h = geo['width'], geo['height']
    unit = min(w, h)
    image = Image.new('RGBA', (w, h))
    try:
        accent = tuple(bytes.fromhex(str(settings.get('accent', '#b5ff67')).lstrip('#'))) + (255,)
    except ValueError:
        accent = (181, 255, 103, 255)
    theme = settings.get('theme') if settings.get('theme') in THEMES else 'aurora'
    lang = 'de' if str(project.get('language') or '').lower().startswith('de') else 'en'

    estate=settings.get('profile')=='real_estate'
    social=settings.get('profile')=='social_property'
    focus=settings.get('effect')=='focus'
    caption_left,caption_right = 0,w
    if estate:
        from .estate_render import caption_position, safe_bounds
        if h/w>=1.55:
            caption_left,_,caption_right,_=safe_bounds(geo)
    if settings.get('captions', True):
        for group in _caption_groups(project.get('words', []), settings.get('words_per_caption', 4)):
            start, end = group[0]['start'], group[-1]['end'] + .14
            if not start <= t < end:
                continue
            if focus:
                from .social_render import draw_focus_caption
                y=caption_position(geo,settings) if estate else settings.get('caption_y',.72)
                draw_focus_caption(image,group,t,settings,y,caption_left,caption_right)
                break
            alpha = min(1, (t - start) / .12, (end - t) / .18)
            layer = Image.new('RGBA', (w, h))
            draw = ImageDraw.Draw(layer)
            size = unit * .057 * settings.get('font_scale', 1)
            face = _font(size)
            text = ' '.join(word['text'] for word in group)
            while draw.textlength(text, font=face) > (caption_right-caption_left) * .84 and size > 12:
                size -= 1
                face = _font(size)
            total = draw.textlength(text, font=face)
            caption_y = caption_position(geo,settings) if estate else settings.get('caption_y',.70)
            y = h*caption_y+(1-alpha)*unit*.018
            x = (caption_left+caption_right-total)/2
            pad = unit * .025
            surface=settings.get('caption_surface','outline')
            if surface=='panel':
                draw.rounded_rectangle((x-pad,y-size*.65-pad,x+total+pad,y+size*.65+pad),
                                       radius=unit*.025,fill=(20,20,20,215))
            positions, cursor = [], x
            for word in group:
                width = draw.textlength(word['text'], font=face)
                positions.append((cursor, width))
                cursor += draw.textlength(word['text'] + ' ', font=face)
            for word, (wx, ww) in zip(group, positions):
                if surface=='panel' and word['start'] <= t < word['end']:
                    draw.rounded_rectangle((wx - pad * .32, y - size * .47,
                                            wx + ww + pad * .32, y + size * .47),
                                           radius=size * .3, fill=_alpha(accent, 64))
            for word, (wx, _) in zip(group, positions):
                active = word['start'] <= t < word['end']
                if surface=='shadow':
                    draw.text((wx+unit*.003,y+unit*.005),word['text'],font=face,anchor='lm',
                              fill=(0,0,0,235),stroke_width=max(2,int(unit*.004)),stroke_fill=(0,0,0,220))
                draw.text((wx, y), word['text'], font=face,
                          fill=accent if active else (255, 255, 255, 255), anchor='lm',
                          stroke_width=max(1, int(unit * (.004 if surface=='outline' else .002))), stroke_fill=(0, 0, 0, 245))
            # Blur only the caption's own rectangle, never the whole frame.
            glow_margin = int(unit * .03)
            box = (max(0, int(x - pad - glow_margin)),
                   max(0, int(y - size * .65 - pad - glow_margin)),
                   min(w, int(x + total + pad + glow_margin) + 1),
                   min(h, int(y + size * .65 + pad + glow_margin) + 1))
            effect = settings.get('effect', 'dissolve')
            if effect == 'glow':
                glow = layer.crop(box).filter(ImageFilter.GaussianBlur(unit * .012))
                image.alpha_composite(glow, (box[0], box[1]))
            blur = (1 - alpha) * unit * .008
            if effect == 'dissolve' and blur >= .5:
                layer.paste(layer.crop(box).filter(ImageFilter.GaussianBlur(blur)), (box[0], box[1]))
            layer.putalpha(layer.getchannel('A').point(lambda a: int(a * max(0, alpha))))
            image = Image.alpha_composite(image, layer)
            break

    if settings.get('popups', True):
        chosen = None
        cards=project.get('popups',[])
        if estate:
            from .estate import paced_cards
            duration=project['meta'].get('duration',float('inf'))
            cards=paced_cards(cards,duration)
        else:
            if social:
                from .social import SOCIAL_TEMPLATES
                cards=[card for card in cards if card.get('template') in SOCIAL_TEMPLATES]
            cards=sorted(cards,key=lambda item:float(item.get('start',0)))
        for popup in cards:
            start = float(popup.get('start', 0))
            if start > t:
                break
            if t < float(popup.get('end', 0)):
                chosen = popup
        if chosen is not None:
            if estate:
                from .estate_render import placement, render_card
                bounds=placement(chosen,geo,project,settings)
                if bounds:
                    render_card(image,chosen,t,bounds,theme,accent,background)
            elif social:
                from .social_render import render_social, social_placement
                bounds=social_placement(chosen,geo,project,settings)
                if bounds:
                    render_social(image,chosen,t,bounds,theme,accent,lang,project.get('popups',[]))
            else:
                image = _draw_popup(image, chosen, t, geo, project, settings, accent, theme, lang)
    return image







