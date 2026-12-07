"""Editorial property cards, with shared placement for video, preview and sound."""
from functools import lru_cache
import os
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, features


def bezier(progress, *, exit_curve=False):
    """Evaluate CSS cubic-bezier(.16,1,.3,1) or (.7,0,.84,0)."""
    x = max(0., min(1., progress))
    if x in (0.,1.):
        return x
    x1,x2 = (.7,.84) if exit_curve else (.16,.3)
    low, high = 0., 1.
    for _ in range(13):
        t = (low+high)/2
        u = 1-t
        if 3*x1*u*u*t+3*x2*u*t*t+t**3 < x:
            low = t
        else:
            high = t
    t = (low+high)/2
    return t**3 if exit_curve else 1-(1-t)**3


def safe_bounds(geo):
    """Reserve the top 65% and platform controls in vertical output coordinates."""
    w,h = geo['width'],geo['height']
    return (.055*w,.65*h,.85*w,.78*h) if h/w>=1.55 else (.055*w,.65*h,.945*w,.92*h)


def caption_position(geo, settings):
    # Keep this independent of the selected popup side so captions never jump.
    return min(.60,settings.get('caption_y',.70))


def template_for(popup):
    if popup.get('template'):
        return popup['template']
    return 'data' if popup.get('property_icon') in ('beds','baths','area','price','location','calendar') else 'feature'


def placement(popup, geo, project, settings):
    unit = min(geo['width'],geo['height'])
    l,t,r,b = safe_bounds(geo)
    l,t = max(l,geo['x']+unit*.01),max(t,geo['y']+unit*.01)
    r,b = min(r,geo['x']+geo['vw']-unit*.01),min(b,geo['y']+geo['vh']-unit*.01)
    frames = [f for f in project.get('faces',[]) if popup['start']-.35 <= f['time'] <= popup['end']+.35]
    faces = [box for f in frames for box in f.get('boxes',[])]
    protected = faces+[box for f in frames for box in f.get('subjects',[])]
    grids = [f['detail_grid'] for f in frames if f.get('detail_grid')]
    centers = sorted((box[0]+box[2])/2 for box in faces)
    speaker_x = centers[len(centers)//2] if centers else None
    opposite = ('right' if speaker_x<.5 else 'left') if speaker_x is not None else None
    caption = geo['height']*caption_position(geo,settings)
    caption_bottom = caption+unit*.072*max(1,settings.get('font_scale',1))
    pad = max(2,unit*.009)
    requested = popup.get('position','auto')
    layout = template_for(popup)
    vertical = geo['height']/geo['width']>=1.55
    width_ratio = {'speaker':.66,'feature':.66,'data':.71}[layout] if vertical else {
                   'speaker':.42,'feature':.40,'data':.44}[layout]
    height_ratio = {'speaker':.19,'feature':.20,'data':.16}[layout]
    scale = popup.get('scale',1)*(1.10 if frames and not faces else 1)
    if settings.get('captions',True):
        t=max(t,caption_bottom)
    for shrink in (1,.88,.76):
        width=min((r-l)-2*pad,geo['width']*width_ratio*scale*shrink)
        height=min((b-t)-2*pad,unit*height_ratio*scale*shrink)
        if width<unit*.25 or height<unit*.088:
            continue
        y=b-height-pad
        options=[]
        for side,x in [('left',l+pad),('right',r-width-pad)]:
            rect=((x-pad-geo['x'])/geo['vw'],(y-pad-geo['y'])/geo['vh'],
                  (x+width+pad-geo['x'])/geo['vw'],(y+height+pad-geo['y'])/geo['vh'])
            if settings.get('safe',True) and any(rect[0]<u and rect[1]<v and rect[2]>a and rect[3]>c
                                                for a,c,u,v in protected):
                continue
            cells=[i for i in range(24) if rect[0]<(i%4+1)/4 and rect[2]>i%4/4
                   and rect[1]<(i//4+1)/6 and rect[3]>i//4/6]
            detail=sum(grid[i] for grid in grids for i in cells)/max(1,len(grids)*len(cells))
            manual_mismatch=requested in ('left','right') and side!=requested
            speaker_mismatch=opposite is not None and side!=opposite
            options.append((manual_mismatch,speaker_mismatch,detail,x,y,width,height))
        if options:
            return min(options)[3:]
    return None


@lru_cache(maxsize=96)
def editorial_font(size, role):
    bundled=Path(__file__).with_name('fonts')
    preferred='PlayfairDisplay.ttf' if role=='title' else 'Inter.ttf'
    windows=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
    system='georgia.ttf' if role=='title' else 'segoeui.ttf'
    for path in (bundled/preferred,windows/system):
        if path.is_file():
            return ImageFont.truetype(str(path),size)
    return ImageFont.load_default(size=size)


@lru_cache(maxsize=1)
def icon_paths():
    from xml.etree.ElementTree import parse
    return {node.get('id'):list(node) for node in parse(Path(__file__).with_name('property-icons.svg')).getroot()}


def line_icon(draw, kind, x, y, size, ink):
    """Render the original 24-unit SVG pictograms at the output scale."""
    icons=icon_paths()
    for shape in icons.get(kind,icons['area']):
        width=max(1,round(float(shape.get('stroke-width'))*size/24))
        if shape.tag.endswith('polyline'):
            points=[tuple(map(float,pair.split(','))) for pair in shape.get('points').split()]
            draw.line([(x+size*u/24,y+size*v/24) for u,v in points],fill=ink,width=width,joint='curve')
        else:
            px=x+size*float(shape.get('cx'))/24
            py=y+size*float(shape.get('cy'))/24
            r=size*float(shape.get('r'))/24
            draw.ellipse((px-r,py-r,px+r,py+r),outline=ink,width=width)


def render_card(image, popup, t, bounds, theme, accent, background=None):
    """Line at 0 ms, glass mask at 80 ms, masked title at 140 ms."""
    from .visuals import _rounded_mask, _wrap
    x,y,w,h = bounds
    phase,remaining=t-popup['start'],popup['end']-t
    if phase<0 or remaining<=0:
        return
    drift=bezier(phase/3.5)*h*.018
    x,y,w,h=map(round,(x,y-drift,w,h))
    card=Image.new('RGBA',(w,h))
    transparent=theme=='transparent'
    light=theme in ('glass_white','white_green','studio')
    ink=(23,40,33,255) if light else (252,250,245,255)
    secondary=(53,71,63,255) if light else (231,228,216,255)
    champagne=(111,83,40,255) if light else (229,208,166,255)
    template=template_for(popup)
    radius=max(2,int(h*(.30 if template=='data' else .08)))
    margin=max(8,h*.22)
    reveal=bezier((phase-.08)/.38)
    if not transparent and reveal>0:
        tint={'glass_white':(249,253,251,219),'white_green':(244,255,248,255),
              'studio':(249,253,251,245)}.get(theme,(10,14,20,184))
        panel=Image.new('RGBA',(w,h),tint)
        source=background() if callable(background) and tint[3]<255 else background
        if source is not None and tint[3]<255:
            # Scale the 16px reference blur with the output resolution.
            blur=max(2,min(image.size)*16/1080)
            padding=round(blur*2)
            region=source.crop((x-padding,y-padding,x+w+padding,y+h+padding)).convert('RGBA')
            softened=region.filter(ImageFilter.GaussianBlur(blur)).crop((padding,padding,padding+w,padding+h))
            panel=Image.alpha_composite(softened,panel)
        mask=_rounded_mask(w,h,radius)
        # Composite a hairline into the glass before running the horizontal wipe.
        rim=Image.new('RGBA',(w,h))
        ImageDraw.Draw(rim).rounded_rectangle((0,0,w-1,h-1),radius=radius,
            outline=(255,255,255,36),width=max(1,round(min(image.size)/1080)))
        panel.alpha_composite(rim)
        panel.putalpha(ImageChops.multiply(panel.getchannel('A'),mask))
        card.alpha_composite(panel.crop((0,0,max(1,round(w*reveal)),h)))
    line_extent=bezier(phase/.22)
    if line_extent>0:
        line_x=round(h*.14)
        line_y=round(h*.23)
        line_width=max(1,round(min(image.size)*2/1080))
        ImageDraw.Draw(card).rectangle((line_x,line_y,line_x+line_width-1,
            line_y+round(h*.54*line_extent)),fill=champagne)

    title=popup.get('label','')
    value=popup.get('value','')
    detail=popup.get('detail','')
    spec_value=value or detail
    icon=popup.get('property_icon') or 'area'
    show_icon=template!='speaker'
    icon_size=h*(.32 if template=='data' else .42)
    icon_x=w-margin-icon_size
    text_left=max(margin,h*.32)
    text_width=w-text_left-margin-(icon_size+h*.12 if show_icon else 0)
    draw=ImageDraw.Draw(card)
    digits={'features':['tnum']} if features.check_feature('raqm') else {}
    if template=='data':
        rows=[(title,.16,.20,'spec',secondary,.14),
              (spec_value or title,.39,.54,'spec',ink,.22)]
    else:
        rows=[(title,.14,.48,'title',ink,.34),
              (detail or value,.61,.32,'spec',secondary,.21)]
    for row,(content,top,height,role,color,size) in enumerate(rows):
        if not content:
            continue
        progress=bezier((phase-.14-row*.075)/.31)
        if not progress:
            continue
        options=digits if role=='spec' else {}
        font_size=max(7,round(h*size))
        face=editorial_font(font_size,role)
        max_lines=2 if template=='data' and row==1 and len(content)>28 else 1
        while font_size>7 and draw.textlength(content,font=face,**options)>text_width*max_lines:
            font_size-=1
            face=editorial_font(font_size,role)
        lines=_wrap(draw,content,face,text_width,max_lines)
        lane=Image.new('RGBA',(w,max(2,round(h*height))))
        line_draw=ImageDraw.Draw(lane)
        for index,line in enumerate(lines):
            line_draw.text((text_left,(1-progress)*lane.height+index*font_size*1.12),
                line,font=face,anchor='lt',fill=color[:3]+(round(255*progress),),
                stroke_width=max(1,int(h*.025)) if transparent else 0,
                stroke_fill=(10,14,20,round(255*progress)),**options)
        card.alpha_composite(lane,(0,round(h*top)))
    icon_progress=bezier((phase-.215)/.32)
    if show_icon and icon_progress:
        icon_y=h*.5-icon_size*.5+(1-icon_progress)*h*.10
        line_icon(ImageDraw.Draw(card),icon,icon_x,icon_y,icon_size,
                  champagne[:3]+(round(255*icon_progress),))
    # Run elapsed time through the ease-in curve, then invert it for the fade.
    opacity=1-bezier(1-remaining/.24,exit_curve=True)
    if opacity<.999:
        card.putalpha(card.getchannel('A').point(lambda a:round(a*opacity)))
    image.alpha_composite(card,(x,y))
