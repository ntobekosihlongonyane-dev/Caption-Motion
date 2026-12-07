"""Compact, face-safe social graphics rendered into the shared RGBA overlay."""
from dataclasses import dataclass
from functools import lru_cache
import math

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .estate_render import bezier, editorial_font, line_icon

INK=(20,41,32,255)
MUTED=(64,88,74,255)
GREEN=(44,116,69,255)
GREEN_SOFT=(228,245,229,252)
WHITE=(253,255,252,245)
GLASS=(252,255,251,226)
IVORY_GREEN=(232,248,234,255)
CAPTION_EFFECT='focus'


@lru_cache(maxsize=96)
def social_font(size, weight=700):
    face=editorial_font(max(8,int(size)),'spec')
    # Avoid changing the cached font shared by the editorial renderer.
    try:
        face=face.font_variant()
        axes=face.get_variation_axes()
        face.set_variation_by_axes([weight if axis['name'] in (b'Weight','Weight') else axis['default']
                                    for axis in axes])
    except (AttributeError,OSError):
        pass
    return face


@dataclass(frozen=True)
class PopupType:
    heading: ImageFont.FreeTypeFont
    body: ImageFont.FreeTypeFont
    marker: ImageFont.FreeTypeFont
    gap: int


@lru_cache(maxsize=24)
def popup_type(unit):
    """Typography scales with the video frame, independent of card size and placement."""
    return PopupType(social_font(max(10,round(unit*.038)),760),
                     social_font(max(9,round(unit*.032)),690),
                     social_font(max(8,round(unit*.025)),720),
                     max(3,round(unit*.011)))


@lru_cache(maxsize=512)
def _lines(text, font, width):
    """Wrap at a fixed point size, including compounds that exceed a narrow lane."""
    width=max(1,width)
    rows=[]
    current=''
    for token in text.split():
        if current and font.getlength(current+' '+token)<=width:
            current+=' '+token
            continue
        if current:
            rows.append(current)
        while len(token)>1 and font.getlength(token)>width:
            end=1
            joiner='‐' if token.isalpha() else ''
            while end<len(token)-1 and font.getlength(token[:end+1]+joiner)<=width:
                end+=1
            rows.append(token[:end]+joiner)
            token=token[end:]
        current=token
    if current:
        rows.append(current)
    return tuple(rows)


def _row_height(font):
    return math.ceil(font.size*1.22)


def _capsule_inset(font, icon):
    return round(font.size*.55),round(font.size*1.22) if icon else 0


def _capsule_metrics(label,font,width,icon):
    pad,reserve=_capsule_inset(font,icon)
    longest=max((font.getlength(word) for word in label.split()),default=0)
    if longest<=width-2*pad-reserve:
        return pad,reserve,icon
    # Drop a decoration and reclaim padding before splitting a heading.
    minimum=max(3,round(font.size*.17))
    pad=max(minimum,min(pad,math.floor((width-longest)/2)))
    return pad,0,None


def _capsule_rows(label, font, width, icon):
    pad,reserve,_=_capsule_metrics(label,font,width,icon)
    return _lines(label,font,int(width)-2*pad-reserve)


def _capsule_height(label, font, width, icon=None):
    return max(1,len(_capsule_rows(label,font,width,icon)))*_row_height(font)+math.ceil(font.size*.52)


def _capsule_width(label,font,icon=None):
    pad,reserve=_capsule_inset(font,icon)
    return math.ceil(font.getlength(label))+2*pad+reserve+2


def _answer_label(chip, language):
    if chip.get('review'):
        return 'Text prüfen' if language=='de' else 'Check wording'
    return chip['label']


def _list_groups(chips):
    """Keep rapidly spoken items together without changing their reveal times."""
    groups=[]
    for chip in sorted(chips,key=lambda item:item['at']):
        if not groups or chip['at']-groups[-1][0]['at']>=.46:
            groups.append([])
        groups[-1].append(chip)
    return groups


def _layout(card, width, typography, unit, language):
    """Measure the exact text lanes before looking for a face-safe location."""
    title,body,marker,gap=(typography.heading,typography.body,typography.marker,typography.gap)
    label=card.get('label','')
    detail=card.get('value') or card.get('detail') or ''
    icon=card.get('social_topic') or 'home'
    template=card.get('template')
    if template=='social_title':
        inset=gap*2
        head_rows=_lines(label,title,width-2*inset)
        info=(card.get('detail') or card.get('value','')).upper()
        info_rows=_lines(info,body,width-2*inset-body.size*2)
        height=2*inset+len(head_rows)*_row_height(title)+max(1,len(info_rows))*_row_height(body)+gap
        return {'height':height,'inset':inset,'head_rows':head_rows,'info_rows':info_rows}
    if template=='social_rating':
        inner=width-2*gap
        if inner<10*(marker.getlength('10')+2):
            return None
        header=max(min(inner,_capsule_width(label,title,icon)),round(inner*.53))
        header_h=_capsule_height(label,title,header,icon)
        chips=card.get('social_chips',[])[:3]
        widths=[min(inner,_capsule_width(item['label'],body,item['icon'])) for item in chips]
        # Preserve body size. When three options do not fit together, put them on separate rows.
        packed=sum(widths)+gap*max(0,len(widths)-1)<=inner
        heights=[_capsule_height(item['label'],body,w,item['icon']) for item,w in zip(chips,widths)]
        chip_h=(max(heights,default=0) if packed else sum(heights)+gap*max(0,len(heights)-1))
        top=max(header_h,chip_h,round(unit*.105) if card.get('diagram_at') is not None else 0)
        badge=max(26,round(unit*.081))
        rail=_row_height(marker)+max(4,round(marker.size*.36))
        return {'height':top+badge+rail+4*gap,'header':header,'header_h':header_h,
                'widths':widths,'chip_heights':heights,'packed':packed,'top':top,'badge':badge,'rail':rail}
    if template=='social_season':
        compare=icon=='compare'
        column=(width-gap*3)//2 if compare else round(width*.76)
        if column<2*body.size:
            return None
        labels=('Sommer' if language=='de' else 'Summer','Winter') if compare else (label,)
        heading_h=max(_capsule_height(text,title,column) for text in labels)
        if compare:
            chips=card.get('social_chips',[])[:2]
            detail_h=max((_capsule_height(item['label'],body,column,item['icon']) for item in chips),default=0)
        else:
            detail_h=_capsule_height(detail,body,column) if detail else 0
        window=max(17,round(unit*(.066 if compare else .075)))
        return {'height':heading_h+math.ceil(window*1.27)+detail_h+gap*(4 if detail_h else 3),
                'column':column,'heading_h':heading_h,'detail_h':detail_h,'window':window,'labels':labels}
    choices=card.get('social_chips',[]) if template=='social_list' else []
    grouped=_list_groups(choices)
    answer_texts=[(' · '.join(_answer_label(item,language) for item in group),group[0]['icon'] if len(group)==1 else None)
                  for group in grouped]
    labels=[label]+[text for text,_ in answer_texts]
    longest=max((title.getlength(word) for text in labels for word in text.split()),default=0)
    min_pad=max(3,round(title.size*.17))
    lane_gap=max(0,min(gap,math.floor((width-longest)/2)-min_pad))
    lane=width-2*lane_gap
    head=max(_capsule_height(label,title,lane,icon),
             max((_capsule_height(text,title,lane,topic) for text,topic in answer_texts),default=0))
    if template=='social_list':
        rail=_capsule_height('1',marker,marker.size*4)
        return {'height':head+rail+3*gap,'head':head,'rail':rail,'lane_gap':lane_gap}
    # A manually entered detail gets its own body lane instead of reducing the title size.
    tail=_capsule_height(detail,body,lane) if detail and template!='social_question' else 0
    return {'height':head+tail+gap*(3 if tail else 2),'head':head,'tail':tail,'lane_gap':lane_gap}


def _draw_lines(draw, rows, font, x, y, width, height, color, *, left=False, stroke=0):
    line_height=_row_height(font)
    start=y+(height-len(rows)*line_height)/2
    for i,line in enumerate(rows):
        draw.text((x if left else x+width/2,start+(i+.5)*line_height),line,
                  anchor='lm' if left else 'mm',font=font,fill=color,
                  stroke_width=stroke,stroke_fill=(11,29,22,color[3]))


def _dim(color, opacity):
    return color[:3]+(round(color[3]*max(0,min(1,opacity))),)


def _ink_accent(rgb):
    r,g,b=rgb[:3]
    if (r,g,b)==(34,197,94):
        return GREEN
    luma=(.2126*r+.7152*g+.0722*b)
    scale=min(1,125/max(1,luma))
    return tuple(int(v*scale) for v in (r,g,b))+(255,)


def _icon(d, name, x, y, size, color):
    paths={
        'clock': [[(12,5),(12,12),(17,14)]],
        'document': [[(5,2),(14,2),(20,8),(20,22),(5,22),(5,2)],[(14,2),(14,8),(20,8)],[(8,12),(16,12)],[(8,16),(16,16)]],
        'people': [[(2,21),(2,18),(5,15),(11,15),(14,18),(14,21)],[(16,15),(19,15),(22,18),(22,21)]],
        'heat': [[(3,6),(21,6),(21,17),(3,17),(3,6)],[(8,6),(8,17)],[(12,6),(12,17)],[(16,6),(16,17)],[(5,17),(5,21)],[(19,17),(19,21)]],
        'gas': [[(12,2),(17,9),(19,15),(16,20),(12,22),(7,20),(5,16),(7,11),(9,13),(12,8),(12,2)]],
        'pump': [[(2,4),(22,4),(22,20),(2,20),(2,4)],[(17,9),(20,9)],[(17,13),(20,13)]],
        'electric': [[(13,2),(5,14),(11,14),(10,22),(19,10),(13,10),(13,2)]],
        'roof': [[(2,12),(12,3),(22,12)],[(5,10),(5,20),(19,20),(19,10)],[(8,15),(16,15)]],
        'paint': [[(3,4),(19,4),(19,10),(3,10),(3,4)],[(19,7),(22,7),(22,13),(12,13),(12,22)]],
        'pool': [[(2,15),(6,12),(10,15),(14,12),(18,15),(22,12)],[(2,21),(6,18),(10,21),(14,18),(18,21),(22,18)],[(9,12),(9,4),(13,4),(13,12)]],
        'window': [[(3,3),(21,3),(21,21),(3,21),(3,3)],[(12,3),(12,21)],[(3,12),(21,12)]],
        'drop': [[(12,2),(6,11),(5,16),(8,21),(12,22),(16,21),(19,16),(18,11),(12,2)]],
        'home': [[(2,11),(12,2),(22,11)],[(5,9),(5,22),(19,22),(19,9)],[(10,22),(10,15),(14,15),(14,22)]],
    }
    if name not in paths:
        line_icon(d,{'bath':'baths','winter':'area','summer':'outdoor','compare':'area'}.get(name,name),
                  x,y,size,color)
        return
    stroke=max(1,round(size*.068))
    for path in paths[name]:
        d.line([(x+size*u/24,y+size*v/24) for u,v in path],fill=color,width=stroke,joint='curve')
    if name=='clock':
        d.ellipse((x+size*.08,y+size*.08,x+size*.92,y+size*.92),outline=color,width=stroke)
    elif name=='people':
        for a,b,r in ((.32,.34,.155),(.73,.33,.12)):
            d.ellipse((x+size*(a-r),y+size*(b-r),x+size*(a+r),y+size*(b+r)),outline=color,width=stroke)
    if name=='pump':
        d.ellipse((x+size*.16,y+size*.27,x+size*.63,y+size*.74),outline=color,width=stroke)
        d.line((x+size*.22,y+size*.61,x+size*.54,y+size*.40),fill=color,width=stroke)


def social_placement(card, geo, project, settings):
    """Anchor to free space above the head. Leave the source image and framing intact."""
    w,h=geo['width'],geo['height']
    vw,vh=geo['vw'],geo['vh']
    unit=min(w,h)
    vertical=h/w>=1.45
    template=card.get('template')
    typography=popup_type(unit)
    language='de' if str(project.get('language','')).startswith('de') else 'en'
    frames=[f for f in project.get('faces',[]) if card['start']-.20<=f['time']<=card['end']+.15]
    faces=[]
    for frame in frames:
        boxes=frame.get('boxes',[])
        scores=frame.get('face_scores')
        # Retain nearby speakers while rejecting lower-confidence background lookalikes.
        if scores and len(scores)==len(boxes) and max(scores)>=.88:
            boxes=[box for box,score in zip(boxes,scores) if score>=.86]
        faces.extend(boxes)
    faces=[(geo['x']+a*vw,geo['y']+b*vh,geo['x']+c*vw,geo['y']+d*vh) for a,b,c,d in faces]
    left=max(w*.05,geo['x']+unit*.027)
    right=min(w*(.92 if vertical else .95),geo['x']+vw-unit*.025)
    top=max(h*(.10 if vertical else .075),geo['y']+unit*.025)
    bottom=min(h*(.80 if vertical else .91),geo['y']+vh-unit*.03)
    gap=unit*.017
    pad=max(2,unit*.012)
    preferred=card.get('position','auto')
    max_width=min(unit*(.84 if vertical else 1.06),right-left-2*pad)
    compact=template in ('social_question','social_list','social_feature','social_pill')
    config_scale=card.get('scale',1)
    caption=h*settings.get('caption_y',.72)
    safe=settings.get('safe',True)
    options=[]

    def consider(name,x,y,width,height,priority):
        if compact:
            labels=[card.get('label','')]
            if template=='social_list':
                labels.extend(chip['label'] for chip in card.get('social_chips',[]))
            elif card.get('detail'):
                labels.append(card['detail'])
            available=width-2*max(3,round(typography.heading.size*.17))
            fragments=sum(typography.heading.getlength(word)>available for label in labels for word in label.split())
            longest=max((len(_lines(label,typography.heading,available)) for label in labels),default=1)
            priority+=fragments*10+max(0,longest-2)*3
        rect=(x-pad,y-pad,x+width+pad,y+height+pad)
        if rect[0]<left-1 or rect[2]>right+1 or y<top or rect[3]>bottom+1:
            return
        if safe and any(rect[0]<r and rect[2]>l and rect[1]<b and rect[3]>t for l,t,r,b in faces):
            return
        if settings.get('captions',True) and rect[1]<caption+unit*.076 and rect[3]>caption-unit*.076:
            return
        order=0 if preferred==name else 1
        options.append((order,priority,int(x),int(y),int(width),int(height)))

    for n,scale in enumerate((1,.89,.78,.66)):
        width=min(max_width,unit*(.80 if vertical else .99)*scale*config_scale)
        if compact:
            width=min(width,unit*.62*scale*config_scale)
        width=int(width)
        if width<unit*.35:
            continue
        layout=_layout(card,width,typography,unit,language)
        if not layout:
            continue
        height=layout['height']
        center=(left+right-width)/2
        head=min((face[1] for face in faces),default=top+height+gap)
        y_above=max(top,min(top+h*.052,head-height-gap-pad))
        consider('top',center,y_above,width,height,n)
        consider('bottom',center,bottom-height-pad,width,height,12+n)
        for index,fraction in enumerate((.28,.36,.45) if compact else (.30,.38)):
            y=max(top,h*fraction)
            for side in ('left','right'):
                bridge=width
                demand=height
                # Recompute the text wrap when a face narrows a side lane.
                for _ in range(3):
                    crossing=[box for box in faces if y-pad<box[3] and y+demand+pad>box[1]] if safe else []
                    boundary=min((box[0] for box in crossing),default=right) if side=='left' else max(
                        (box[2] for box in crossing),default=left)
                    room=boundary-left-2*pad if side=='left' else right-boundary-2*pad
                    smaller=min(bridge,int(room))
                    if smaller==bridge:
                        break
                    bridge=smaller
                    if bridge<unit*(.24 if compact else .39):
                        break
                    candidate=_layout(card,bridge,typography,unit,language)
                    if candidate is None:
                        bridge=0
                        break
                    demand=candidate['height']
                if bridge<unit*(.24 if compact else .39):
                    continue
                x=left+pad if side=='left' else right-bridge-pad
                consider(side,x,y,bridge,demand,5+n+index*.5+.2*(width-bridge)/unit)
    return min(options)[2:] if options else None


def _pill(draw, box, label, font, *, icon=None, fill=WHITE, color=INK, outline=None):
    x,y,w,h=box
    pad,reserve,icon=_capsule_metrics(label,font,w,icon)
    rows=_lines(label,font,int(w)-2*pad-reserve)
    radius=h*.46 if len(rows)<=1 else min(h*.46,font.size*.82)
    draw.rounded_rectangle((x,y,x+w-1,y+h-1),radius=radius,fill=fill,outline=outline,width=max(1,int(h*.025)))
    stroke=max(1,round(font.size*.078)) if fill[3]==0 and color[3]>0 else 0
    if icon:
        size=font.size*.92
        if stroke:
            _icon(draw,icon,x+pad+1,y+(h-size)/2+1,size,(11,29,22,color[3]))
        _icon(draw,icon,x+pad,y+(h-size)/2,size,color)
    _draw_lines(draw,rows,font,x+pad+reserve,y,w-2*pad-reserve,h,color,left=bool(icon),stroke=stroke)


def _badge(draw, x, y, size, icon, color, opacity=1):
    r=size*.5
    draw.ellipse((x-r,y-r,x+r,y+r),fill=_dim(color,opacity),outline=_dim(WHITE,opacity),width=max(1,round(size*.035)))
    _icon(draw,icon,x-size*.28,y-size*.28,size*.56,_dim((255,255,255,255),opacity))


def _rating(draw, card, t, history, w, typeface, plan, green, transparent, surface):
    title,body,marker,gap=typeface.heading,typeface.body,typeface.marker,typeface.gap
    rating=card.get('rating')
    answer=card.get('rating_at')
    answer=card['start'] if answer is None else answer
    scored=rating is not None and not card.get('rating_review') and t>=answer
    arrival=bezier((t-answer)/.48) if scored else 0
    badge=plan['badge']
    track_h=plan['rail']
    rule_y=plan['top']+badge+gap*3
    track_x=gap
    track_w=w-2*gap
    step=track_w/10
    cell_gap=max(1,step*.066)
    slate=(58,83,80,255)
    fill_color=green if not rating or rating>=6 else slate
    if not transparent:
        draw.rounded_rectangle((track_x-1,rule_y-2,track_x+track_w+1,rule_y+track_h+2),
                               radius=track_h*.56,fill=surface)
    for index in range(10):
        left=track_x+index*step
        cell_width=step-cell_gap
        reveal=bezier((t-answer-index*.038)/.18) if scored and index<rating else 0
        if reveal>0:
            draw.rounded_rectangle((left,rule_y,left+cell_width,rule_y+track_h),
                                   radius=track_h*.46,fill=_dim(fill_color,reveal))
        # White digits only take over once the green fill can back them.
        color=WHITE if reveal>=.75 or transparent else INK
        draw.text((left+cell_width/2,rule_y+track_h*.50),str(index+1),anchor='mm',font=marker,fill=color,
                  stroke_width=max(1,round(marker.size*.062)) if transparent else 0,stroke_fill=(14,31,25,255))

    previous={}
    for old in history:
        score=old.get('rating')
        at=old.get('rating_at')
        at=old['start'] if at is None else at
        if old is not card and old.get('template')=='social_rating' and not old.get('rating_review') and score and at<t:
            previous[score]=old.get('social_topic') or 'home'
    icon=card.get('social_topic') or 'home'
    mid=rule_y-badge*.58
    for number,previous_icon in previous.items():
        if not scored or number!=rating:
            _badge(draw,track_x+(number-.5)*step-cell_gap/2,mid,badge*.69,previous_icon,green,.72)
    if scored:
        x=track_x+(rating-.5)*step-cell_gap/2
        y=mid-badge*(.30*(1-arrival)+.18*math.sin(arrival*math.pi))
        _badge(draw,x,y,badge*(.65+.29*arrival),icon,fill_color,arrival)

    chips=[(item,width,height) for item,width,height in
           zip(card.get('social_chips',[])[:3],plan['widths'],plan['chip_heights']) if item['at']<=t]
    diagram_at=card.get('diagram_at')
    diagram_age=t-diagram_at if diagram_at is not None else -1
    if 0<=diagram_age<2.6:
        _bath_diagram(draw,w,plan['top'],gap,diagram_age,green,transparent,surface)
    elif chips:
        x=(w-sum(width for _,width,_ in chips)-gap*(len(chips)-1))/2
        offset=gap
        for index,(item,width,height) in enumerate(chips):
            appear=bezier((t-item['at'])/.25)
            y=offset+gap*.4*(1-appear)
            tint=GREEN_SOFT if index==0 else surface
            _pill(draw,(x if plan['packed'] else (w-width)/2,y,width,height),item['label'],body,icon=item['icon'],
                  fill=_dim(tint,appear) if not transparent else (0,0,0,0),
                  color=_dim(INK if not transparent else WHITE,appear))
            if plan['packed']:
                x+=width+gap
            else:
                offset+=height+gap
    else:
        width=plan['header']
        _pill(draw,((w-width)/2,gap,width,plan['header_h']),card.get('label',''),title,icon=icon,
              color=INK if not transparent else WHITE,fill=surface if not transparent else (0,0,0,0))


def _bath_diagram(draw,w,h,gap,phase,green,transparent,surface):
    width=w*.66
    x=(w-width)/2
    y=gap
    if not transparent:
        draw.rounded_rectangle((x,y,x+width,y+h-1),radius=h*.13,fill=surface)
    icon_size=h*.64
    _icon(draw,'bath',(w-icon_size)/2,y+h*.25,icon_size,INK if not transparent else WHITE)
    if phase>.16:
        progress=bezier((phase-.16)/.63)
        yy=y+h*.23
        stroke=max(1,int(h*.034))
        draw.line((x+width*.11,yy,x+width*(.11+.78*progress),yy),fill=green,width=stroke)
        travel=(.18+(phase%1.2)*.50)*width
        draw.ellipse((x+travel-stroke,yy-stroke,x+travel+stroke,yy+stroke),fill=GREEN_SOFT)


def _window(draw, box, *, winter, phase, green, transparent, damp=False):
    x,y,w,h=box
    radius=h*.083
    sky=(227,241,247,234) if winter else (246,251,230,242)
    border=WHITE if winter else (251,255,247,255)
    if not transparent:
        draw.rounded_rectangle((x,y,x+w,y+h),radius=radius,fill=sky,outline=border,width=max(1,round(h*.065)))
    else:
        draw.rounded_rectangle((x,y,x+w,y+h),radius=radius,outline=border,width=max(1,round(h*.046)))
    cx=x+w*.5
    draw.line((cx,y,cx,y+h),fill=border,width=max(1,round(h*.055)))
    if winter:
        for index in range(10):
            px=x+w*(.09+(index*.381)% .82)
            py=y+h*(.08+(.24*phase+index*.173)%.75)
            r=h*(.013+(index%3)*.004)
            draw.ellipse((px-r,py-r,px+r,py+r),fill=(255,255,255,250))
        for index in range(3):
            progress=(phase*.60+index*.31)%1
            px=x+w*(.24+.17*index)
            py=y+h*(.83-.33*progress)
            path=[(px+math.sin(k*.38+phase*3+index)*w*.024,py-h*k*.019) for k in range(10)]
            draw.line(path,fill=_dim((198,108,50,230),math.sin(progress*math.pi)),width=max(1,round(h*.034)))
        if damp:
            _icon(draw,'drop',x+w*.73,y+h*.45,h*.24,(53,112,139,245))
    else:
        sun_x=x+w*.73+math.sin(phase*1.25)*w*.021
        sun_y=y+h*.32
        r=h*.14
        draw.ellipse((sun_x-r,sun_y-r,sun_x+r,sun_y+r),fill=(239,187,76,250))
        for i in range(8):
            angle=phase*.48+i*math.pi/4
            xx,yy=math.cos(angle),math.sin(angle)
            draw.line((sun_x+xx*r*1.25,sun_y+yy*r*1.25,sun_x+xx*r*1.62,sun_y+yy*r*1.62),
                      fill=(239,187,76,200),width=max(1,round(h*.025)))
    if winter:
        yy=y+h*1.11
        for i in range(13):
            left=x+i*w/13
            glow=.69+.31*math.sin(phase*3-i*.38)
            draw.rounded_rectangle((left,yy,left+w*.052,yy+h*.13),radius=h*.026,
                                   fill=_dim((233,161,103,245),glow))
    else:
        draw.line((x,y+h*1.16,x+w,y+h*1.16),fill=_dim(green,.45),width=max(1,round(h*.032)))


def _season(draw,card,t,w,typeface,plan,green,transparent,surface):
    phase=t-card['start']
    topic=card.get('social_topic')
    title,body,gap=typeface.heading,typeface.body,typeface.gap
    column=plan['column']
    head=plan['heading_h']
    window=plan['window']
    tail=plan['detail_h']
    clear=(0,0,0,0)
    color=WHITE if transparent else INK
    fill=clear if transparent else surface
    if topic=='compare':
        for index,label in enumerate(plan['labels']):
            x=gap+index*(column+gap)
            enter=bezier((phase-index*.075)/.38)
            offset=gap*.45*(1-enter)
            winter=index==1
            _window(draw,(x+gap,gap*2+head+offset,column-2*gap,window),winter=winter,
                    phase=phase+index*.4,green=green,transparent=transparent,damp=winter and phase>1.1)
            _pill(draw,(x,gap+offset,column,head),label,title,color=color,fill=fill)
        for i,item in enumerate(card.get('social_chips',[])[:2]):
            if item['at']<=t:
                _pill(draw,(gap+i*(column+gap),3*gap+head+math.ceil(window*1.27),column,tail),
                      item['label'],body,icon=item['icon'],color=WHITE,fill=clear if transparent else green)
    else:
        x=(w-column)/2
        _window(draw,(x+gap,gap*2+head,column-2*gap,window),winter=topic=='winter',phase=phase,
                green=green,transparent=transparent,damp=topic=='winter' and phase>3)
        _pill(draw,(x,gap,column,head),card.get('label',''),title,color=color,fill=fill)
        if tail:
            detail=card.get('value') or card.get('detail','')
            _pill(draw,(x,3*gap+head+math.ceil(window*1.27),column,tail),detail,body,
                  color=color,fill=clear if transparent else GREEN_SOFT)


def _title(draw,card,w,h,typeface,plan,green,transparent,surface):
    title,body,gap=typeface.heading,typeface.body,typeface.gap
    inset=plan['inset']
    if not transparent:
        draw.rounded_rectangle((0,0,w-1,h-1),radius=title.size*.53,fill=surface,
                               outline=WHITE,width=max(1,round(title.size*.057)))
    info_height=max(1,len(plan['info_rows']))*_row_height(body)
    color=WHITE if transparent else green
    _icon(draw,card.get('social_topic') or 'home',inset,inset+(info_height-body.size)/2,body.size,color)
    _draw_lines(draw,plan['info_rows'],body,inset+body.size*1.5,inset,
                w-inset*2-body.size*1.5,info_height,color,left=True,stroke=1 if transparent else 0)
    _draw_lines(draw,plan['head_rows'],title,inset,inset+info_height+gap,w-inset*2,
                len(plan['head_rows'])*_row_height(title),WHITE if transparent else INK,
                left=True,stroke=1 if transparent else 0)


def _question(draw,card,w,typeface,plan,surface,transparent):
    gap=typeface.gap
    inset=plan['lane_gap']
    _pill(draw,(inset,gap,w-2*inset,plan['head']),card.get('label',''),typeface.heading,
          icon=card.get('social_topic') or 'home',fill=(0,0,0,0) if transparent else surface,
          color=WHITE if transparent else INK)


def _answer_steps(draw,card,t,w,typeface,plan,green,surface,transparent,language):
    gap=typeface.gap
    choices=card.get('social_chips',[])
    groups=_list_groups([chip for chip in choices if chip['at']<=t])
    if not groups:
        _question(draw,card,w,typeface,plan,surface,transparent)
        return
    current=groups[-1]
    count_seen=sum(map(len,groups))
    label=' · '.join(_answer_label(chip,language) for chip in current)
    icon=current[0]['icon'] if len(current)==1 else None
    progress=bezier((t-current[-1]['at'])/.27)
    inset=plan['lane_gap']
    width=w-2*inset
    height=_capsule_height(label,typeface.heading,width,icon)
    y=gap+(plan['head']-height)/2+gap*.32*(1-progress)
    clear=(0,0,0,0)
    _pill(draw,(inset,y,width,height),label,typeface.heading,icon=icon,
          fill=clear if transparent else surface,color=WHITE if transparent else INK)
    count=max(card.get('expected_items') or len(choices),len(choices),1)
    rail=plan['rail']
    if count>6 or width/count<typeface.marker.size*1.6:
        counter=f'{count_seen} / {count}'
        counter_w=min(width,_capsule_width(counter,typeface.marker))
        _pill(draw,((w-counter_w)/2,plan['head']+2*gap,counter_w,rail),counter,typeface.marker,
              fill=clear if transparent else green,color=WHITE)
        return
    segment=min(typeface.marker.size*2.4,(width-gap*(count-1))/count)
    x=(w-count*segment-(count-1)*gap)/2
    for i in range(count):
        active=i<count_seen
        fill=green if active else clear if transparent else surface
        box=(x,plan['head']+2*gap,segment,rail)
        _pill(draw,box,str(i+1),typeface.marker,fill=_dim(fill,1 if active else .88),
              color=WHITE if active or transparent else INK,
              outline=WHITE if i==count_seen-1 and not transparent else None)
        x+=segment+gap


def _feature(draw,card,w,typeface,plan,green,surface,transparent):
    _question(draw,card,w,typeface,plan,surface,transparent)
    if plan['tail']:
        gap=typeface.gap
        inset=plan['lane_gap']
        _pill(draw,(inset,plan['head']+2*gap,w-2*inset,plan['tail']),card.get('value') or card.get('detail',''),
              typeface.body,fill=(0,0,0,0) if transparent else green,color=WHITE)


def render_social(image,card,t,bounds,theme,accent,language,history=()):
    x,y,w,h=bounds
    phase=t-card['start']
    remaining=card['end']-t
    if phase<0 or remaining<=0:
        return
    enter=bezier(phase/.28)
    fade=min(enter,bezier(remaining/.20))
    if fade<=0:
        return
    transparent=theme=='transparent'
    green=_ink_accent(accent)
    surface=IVORY_GREEN if theme=='white_green' else GLASS
    unit=min(image.size)
    typeface=popup_type(unit)
    plan=_layout(card,w,typeface,unit,language)
    if plan is None:
        return
    layer=Image.new('RGBA',(w,max(h,plan['height'])))
    draw=ImageDraw.Draw(layer)
    template=card.get('template')
    if template=='social_rating':
        _rating(draw,card,t,history,w,typeface,plan,green,transparent,surface)
    elif template=='social_season':
        _season(draw,card,t,w,typeface,plan,green,transparent,surface)
    elif template=='social_list':
        _answer_steps(draw,card,t,w,typeface,plan,green,surface,transparent,language)
    elif template=='social_title':
        _title(draw,card,w,layer.height,typeface,plan,green,transparent,surface)
    else:
        _feature(draw,card,w,typeface,plan,green,surface,transparent)
    if fade<.999:
        layer.putalpha(layer.getchannel('A').point(lambda a:round(a*fade)))
    y+=round(typeface.gap*.40*(1-enter))
    image.alpha_composite(layer,(x,y))


def draw_focus_caption(image,group,t,settings,caption_y,left=0,right=None):
    """Keep lyric-like word reveals legible over video without adding a panel."""
    w,h=image.size
    unit=min(w,h)
    start,end=group[0]['start'],group[-1]['end']+.13
    if not start<=t<end:
        return
    alpha=bezier((t-start)/.10)*bezier((end-t)/.15)
    probe=ImageDraw.Draw(image)
    tokens=[word['text'] for word in group]
    size=max(10,round(unit*.065*settings.get('font_scale',1)))
    font=social_font(size,780)
    right=w if right is None else right
    while probe.textlength(' '.join(tokens),font=font)>(right-left)*.84 and size>10:
        size-=1
        font=social_font(size,780)
    total=probe.textlength(' '.join(tokens),font=font)
    gap=probe.textlength(' ',font=font)
    x=(left+right-total)/2
    baseline=h*caption_y
    for word,token in zip(group,tokens):
        age=t-word['start']
        width=probe.textlength(token,font=font)
        if age>=-.10:
            reveal=bezier((age+.065)/.15)
            if reveal>0:
                active=t<word['end']+.035
                pad=max(4,round(size*.22))
                chip=Image.new('RGBA',(round(width)+pad*2+2,round(size*1.55)+pad*2))
                d=ImageDraw.Draw(chip)
                y=chip.height/2
                outline=max(1,round(size*.062))
                opacity=round(255*alpha*reveal*(1 if active else .86))
                d.text((pad,y+max(1,size*.061)),token,font=font,anchor='lm',fill=(8,17,14,opacity),
                       stroke_width=outline+1,stroke_fill=(8,17,14,opacity))
                d.text((pad,y),token,font=font,anchor='lm',fill=(255,255,255,opacity),
                       stroke_width=outline,stroke_fill=(15,27,23,round(opacity*.88)))
                blur=(1-reveal)*size*.12+(1-alpha)*size*.025
                if blur>.55:
                    chip=chip.filter(ImageFilter.GaussianBlur(blur))
                motion=size*.12*(1-reveal)
                image.alpha_composite(chip,(round(x)-pad,round(baseline-y+motion)))
        x+=width+gap
