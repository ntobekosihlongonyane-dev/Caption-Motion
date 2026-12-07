const $=id=>document.getElementById(id);
let project=null,busy=false,tab='transcript',effect='focus',format='vertical',dirty=false;
let overlayPending=false,lastOverlay=-1,settingsTimer,toastTimer,overlayURL;
const video=$('video');
let cueStopAt=null;
const time=t=>`${Math.floor(t/60).toString().padStart(2,'0')}:${Math.floor(t%60).toString().padStart(2,'0')}`;
function toast(message){$('toast').textContent=message;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,9000);}
async function api(url,options={}){const r=await fetch(url,options);if(!r.ok){let message=r.statusText;try{const b=await r.json();message=typeof b.detail==='string'?b.detail:JSON.stringify(b.detail);}catch{}throw Error(message);}return r.json();}
const json=(method,data)=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function controls(){for(const id of ['export','generate','play','scrub','add'])$(id).disabled=busy||!project?.meta;$('saveEdits').disabled=busy||!dirty;$('rebuildVisuals').disabled=busy||!project?.meta;
$('rebuildVisuals').textContent=project?.words?.length?'✦ Generate infographics from transcript':'✦ Generate scene markers';document.querySelectorAll('.inspector input,.inspector select,.style,.swatches button,#formats button,#timeline input,#timeline select,#timeline button').forEach(el=>el.disabled=busy);$('importTop').disabled=busy;$('importEmpty').disabled=busy;}
function setBusy(value){busy=value;$('busy').hidden=!value;if(value)video.pause();controls();}
async function poll(job){setBusy(true);try{while(true){const state=await api(`/api/jobs/${job}`);$('jobMessage').textContent=state.message;$('jobProgress').value=state.progress;$('jobPercent').textContent=state.progress+'%';if(state.status==='error')throw Error(state.message);if(state.status==='complete')break;await new Promise(r=>setTimeout(r,900));}}finally{setBusy(false);}}
async function list(){const items=await api('/api/projects');$('projects').replaceChildren();if(!items.length){const e=document.createElement('div');e.className='library-empty';e.textContent='A fresh canvas. Import your first video to begin.';$('projects').append(e);}for(const p of items){const b=document.createElement('button');b.className='project'+(p.id===project?.id?' current':'');b.textContent='▧  '+p.name;b.title=p.name;b.onclick=()=>{if(!busy)load(p.id).catch(e=>toast(e.message));};$('projects').append(b);}}
async function load(id){if(dirty&&!confirm('Discard your unsaved timeline changes?'))return;project=await api(`/api/projects/${id}`);dirty=false;
cueStopAt=null;
const page=new URL(location.href);
page.searchParams.set('project',id);
history.replaceState(null,'',page);
if(!project.meta){toast('This import is incomplete. Please import the original file again.');return;}$('projectName').textContent=project.name;$('videoInfo').textContent=`${project.meta.width} × ${project.meta.height} · ${time(project.meta.duration)}${project.model_used?' · '+project.model_used+' model':''}`;$('empty').hidden=true;$('composition').hidden=false;video.src=`/api/projects/${id}/video`;$('scrub').max=project.meta.duration;applySettings();renderTimeline();controls();$('srt').hidden=!project.words.length;$('srt').href=`/api/projects/${id}/subtitles`;lastOverlay=-1;await list();resizeComposition();refreshOverlay(true);}
function applySettings(){const s=project.settings;format=s.format;effect=s.effect;for(const id of ['safe','captions','popups'])$(id).checked=s[id];$('captionSurface').value=s.caption_surface||'outline';$('theme').value=s.theme||'glass_white';$('sound').checked=s.sound!==false;$('soundVolume').value=s.sound_volume??.25;$('accent').value=s.accent;$('fontScale').value=s.font_scale;$('captionY').value=s.caption_y;$('wordCount').value=s.words_per_caption;$('quality').value=s.crf;updateLabels();}
function updateLabels(){const surfaceLabel=document.querySelector('label[for="captionSurface"]');surfaceLabel.hidden=effect==='focus';$('captionSurface').hidden=effect==='focus';$('fontValue').textContent=Math.round($('fontScale').value*100)+'%';$('positionValue').textContent=Math.round($('captionY').value*100)+'%';document.querySelectorAll('[data-format]').forEach(e=>e.classList.toggle('selected',e.dataset.format===format));document.querySelectorAll('[data-effect]').forEach(e=>e.classList.toggle('selected',e.dataset.effect===effect));}
function currentSettings(){return {format,effect,profile:'social_property',caption_surface:$('captionSurface').value,sound:$('sound').checked,sound_volume:+$('soundVolume').value,accent:$('accent').value,theme:$('theme').value,safe:$('safe').checked,captions:$('captions').checked,popups:$('popups').checked,font_scale:+$('fontScale').value,caption_y:+$('captionY').value,words_per_caption:+$('wordCount').value,crf:+$('quality').value};}
let saveChain=Promise.resolve();
function queueSettings(){updateLabels();clearTimeout(settingsTimer);settingsTimer=setTimeout(()=>saveSettings().catch(e=>toast(e.message)),220);}
function saveSettings(){clearTimeout(settingsTimer);if(!project)return Promise.resolve();const id=project.id,s=currentSettings();saveChain=saveChain.catch(()=>{}).then(async()=>{const result=await api(`/api/projects/${id}/settings`,json('PUT',s));if(project.id===id){project.settings=s;project.layout=result.layout;resizeComposition();refreshOverlay(true);}});return saveChain;}
function resizeComposition(){if(!project?.layout)return;const g=project.layout;const scale=Math.min(($('dropzone').clientWidth-36)/g.width,($('dropzone').clientHeight-24)/g.height);Object.assign($('composition').style,{width:g.width*scale+'px',height:g.height*scale+'px'});Object.assign(video.style,{left:g.x*scale+'px',top:g.y*scale+'px',width:g.vw*scale+'px',height:g.vh*scale+'px'});}
async function refreshOverlay(force=false){if(!project?.meta||overlayPending||busy)return;const t=video.currentTime||0;if(!force&&Math.abs(lastOverlay-t)<.065)return;overlayPending=true;lastOverlay=t;const id=project.id;try{const r=await fetch(`/api/projects/${id}/overlay?t=${t.toFixed(3)}`);if(!r.ok)throw Error('Preview unavailable');const url=URL.createObjectURL(await r.blob());if(project.id===id){if(overlayURL)URL.revokeObjectURL(overlayURL);overlayURL=url;$('overlay').src=url;}else URL.revokeObjectURL(url);}catch(e){if(force)toast(e.message);}finally{overlayPending=false;}}
function tick(){
 if(cueStopAt!==null&&video.currentTime>=cueStopAt){cueStopAt=null;video.pause();}
 $('clock').innerHTML=`${time(video.currentTime||0)} <span>/ ${time(project?.meta?.duration||0)}</span>`;$('scrub').value=video.currentTime||0;$('play').textContent=video.paused?'▶':'Ⅱ';if(!video.paused)refreshOverlay();requestAnimationFrame(tick);}requestAnimationFrame(tick);
async function importFile(file){if(!file||busy)return;if(dirty&&!confirm('Discard unsaved timeline edits and import a new video?'))return;dirty=false;setBusy(true);$('jobMessage').textContent='Importing '+file.name+'…';$('jobProgress').value=0;try{const data=new FormData();data.append('file',file);const result=await api('/api/import',{method:'POST',body:data});await poll(result.job);await load(result.project);toast('Video imported. Generate captions & visuals to begin.');}catch(e){toast(e.message);}finally{setBusy(false);$('file').value='';}}
$('file').onchange=()=>importFile($('file').files[0]);for(const id of ['importTop','importEmpty'])$(id).onclick=()=>$('file').click();
for(const event of ['dragenter','dragover'])$('dropzone').addEventListener(event,e=>{e.preventDefault();$('dropzone').classList.add('drag');});
for(const event of ['dragleave','drop'])$('dropzone').addEventListener(event,e=>{e.preventDefault();$('dropzone').classList.remove('drag');if(event==='drop')importFile(e.dataTransfer.files[0]);});
$('generate').onclick=async()=>{if((project.words.length||project.popups.length)&&!confirm('Regenerate and replace the current captions and popups?'))return;try{await saveSettings();const r=await api(`/api/projects/${project.id}/analyze`,json('POST',{language:$('language').value,model:$('model').value}));await poll(r.job);dirty=false;await load(project.id);toast(project.words.length?`Generated ${project.words.length} words and ${project.popups.length} popups. ${project.notice||'Review and edit below.'}`:'No speech detected. Created '+project.popups.length+' scene markers.');}catch(e){toast(e.message);}};
$('export').onclick=async()=>{
 if($('popups').checked&&project.popups.some(pendingReview)){
  openSpeechReview();
  toast('Listen to the flagged phrases and check their wording before exporting.');
  return;
 }
 try{await saveSettings();if(dirty)await saveTimeline();const r=await api(`/api/projects/${project.id}/export`,{method:'POST'});await poll(r.job);$('download').href=`/api/projects/${project.id}/download?v=${Date.now()}`;$('result').showModal();}catch(e){toast(e.message);}};
$('closeResult').onclick=()=>$('result').close();$('play').onclick=()=>{cueStopAt=null;return video.paused?video.play().catch(e=>toast(e.message)):video.pause();};$('mute').onclick=()=>{video.muted=!video.muted;$('mute').textContent=video.muted?'⊘':'♫';};$('scrub').oninput=()=>{cueStopAt=null;video.currentTime=+$('scrub').value;refreshOverlay(true);};video.onseeked=()=>refreshOverlay(true);video.onloadedmetadata=()=>{resizeComposition();refreshOverlay(true);};video.onpause=()=>refreshOverlay(true);window.addEventListener('resize',resizeComposition);
for(const id of ['captionSurface','sound','soundVolume','accent','safe','captions','popups','theme','fontScale','captionY','wordCount','quality']){
 $(id).addEventListener('input',queueSettings);
}
document.querySelectorAll('[data-format]').forEach(b=>b.onclick=()=>{format=b.dataset.format;queueSettings();});document.querySelectorAll('[data-effect]').forEach(b=>b.onclick=()=>{effect=b.dataset.effect;queueSettings();});document.querySelectorAll('[data-color]').forEach(b=>b.onclick=()=>{$('accent').value=b.dataset.color;queueSettings();});
function markDirty(){dirty=true;controls();}
const socialIcons={home:'Property',heat:'Heating',gas:'Gas',pump:'Heat pump',bath:'Bath',
 electric:'Electrical',roof:'Roof',paint:'Paint',pool:'Pool',window:'Window',kitchen:'Kitchen',
 winter:'Winter',summer:'Summer',compare:'Summer & winter',drop:'Moisture',
 clock:'Clock',people:'People',document:'Document'};

function timelineInput(label,value,change,options={}){
 const input=document.createElement('input');
 const {min,max,step,maxLength,compact=false}=options;
 input.className=compact?'time':'text';
 input.setAttribute('aria-label',label);
 input.placeholder=label;
 input.title=label;
 if(min!==undefined){
  input.type='number';input.min=min;input.step=step??'.01';
  if(max!==undefined)input.max=max;
 }else if(maxLength)input.maxLength=maxLength;
 input.value=value??'';
 input.oninput=()=>{change(input.type==='number'?(input.value===''?null:Number(input.value)):input.value);markDirty();};
 return input;
}
function timelineSelect(label, choices, value, change){
 const select=document.createElement('select');
 select.setAttribute('aria-label',label);
 select.title=label;
 for(const [id,text] of Object.entries(choices)){
  const option=document.createElement('option');option.value=id;option.textContent=text;select.append(option);
 }
 select.value=value;
 select.onchange=()=>{change(select.value);markDirty();};
 return select;
}
function labeledEditor(label, field){
 const wrap=document.createElement('label');
 wrap.textContent=label;
 wrap.append(field);
 return wrap;
}
function cueTime(seconds){
 return time(seconds)+'.'+String(Math.floor((seconds%1)*100+1e-6)).padStart(2,'0');
}
function speechSource(cue, name){
 const line=document.createElement('div');line.className='speech-source';
 const source=document.createElement('span');
 source.textContent=name+' · '+cueTime(cue.start)+'–'+cueTime(cue.end)+' · “'+cue.text+'”';
 const listen=document.createElement('button');
 listen.type='button';listen.className='text-button';listen.textContent='Listen';
 listen.setAttribute('aria-label','Listen to '+name.toLowerCase());
 listen.onclick=()=>{
  video.currentTime=Math.max(0,cue.start-.1);
  cueStopAt=Math.min(project.meta.duration,cue.end+.15);
  video.play().catch(error=>toast(error.message));
 };
 line.append(source,listen);
 return line;
}
function pendingReview(card){
 if(card.template==='social_rating')return Number(card.rating_review||false);
 if(card.template==='social_list')return (card.social_chips||[]).filter(chip=>chip.review).length;
 return 0;
}
function openSpeechReview(){
 tab='popups';
 document.querySelectorAll('[data-tab]').forEach(button=>button.classList.toggle('selected',button.dataset.tab===tab));
 renderTimeline();
 const first=$('timeline').querySelector('.needs-review');
 if(first){first.open=true;first.scrollIntoView({block:'nearest'});}
}

function renderSocialControls(row,item){
 const panel=document.createElement('details');
 panel.className='social-editor';
 const summary=document.createElement('summary');
 const pending=pendingReview(item);
 panel.classList.toggle('needs-review',pending>0);
 summary.textContent=pending
  ? pending+(pending===1?' item to review':' items to review')
  : item.template==='social_rating'
  ? (item.rating==null?'Score rail · edit settings':`Score ${item.rating}/10 · edit settings`)
  : 'Edit graphic details';
 panel.append(summary);
 const inputs=document.createElement('div');
 inputs.className='social-editor-fields';
 const add=(label,field)=>inputs.append(labeledEditor(label,field));
 add('Template',timelineSelect('Social template',{
  social_question:'Question capsule',social_list:'Numbered answers',social_rating:'Rating rail',
  social_season:'Seasonal window',social_feature:'Feature & detail',social_title:'Frosted title',social_pill:'Single capsule'
 },item.template??'social_question',value=>{
  item.template=value;
  renderSelected(true);
 }));
 add('Topic / icon',timelineSelect('Topic or icon',socialIcons,item.social_topic||'home',value=>{item.social_topic=value;}));
 if(item.template==='social_rating'){
  add('Score (1–10)',timelineInput('Rating',item.rating,value=>{
   item.rating=value;
   if(value!==null&&item.rating_at==null)item.rating_at=item.start;
   summary.textContent=value===null?'Score rail · edit settings':`Score ${value}/10 · edit settings`;
  },{min:1,max:10,step:1}));
  add('Score reveal (s)',timelineInput('Score reveal',item.rating_at,value=>{item.rating_at=value;},{min:0}));
  add('Diagram reveal (s)',timelineInput('Diagram reveal',item.diagram_at,value=>{item.diagram_at=value;},{min:0}));
 }
 panel.append(inputs);
 for(const [cue,name] of [[item.source,'Anchor'],[item.rating_source,'Spoken score'],[item.diagram_source,'Diagram cue']]){
  if(cue)panel.append(speechSource(cue,name));
 }
 if(item.template==='social_rating'&&item.rating_review){
  const check=document.createElement('button');check.type='button';check.className='text-button';
  check.textContent='Mark score checked';
  check.onclick=()=>{item.rating_review=false;markDirty();renderSelected(true);};
  panel.append(check);
 }
 if(['social_rating','social_season','social_list'].includes(item.template)){
  const chips=document.createElement('div');
  chips.className='social-editor-chips';
  const options=item.social_chips??=[];
  if(item.template==='social_list'&&item.expected_items>options.length){
   const missing=document.createElement('p');missing.className='hint';
   missing.textContent=options.length+' of '+item.expected_items+' announced items were found. Add a timed item if speech was missed.';
   chips.append(missing);
  }
  options.forEach((chip,index)=>{
   const line=document.createElement('div');line.className='social-chip-row';
   if(item.template==='social_list'){
    const order=document.createElement('span');order.className='cue-number';order.textContent=index+1;
    line.append(order);
   }
   line.append(timelineInput('Chip text',chip.label,value=>{chip.label=value;},{maxLength:120}),
    timelineInput('Chip reveal (s)',chip.at,value=>{chip.at=value;},{min:0,compact:true}),
    timelineSelect('Chip icon',socialIcons,chip.icon,value=>{chip.icon=value;}));
   const remove=document.createElement('button');remove.textContent='×';remove.className='remove';
   remove.setAttribute('aria-label','Remove chip');
   remove.onclick=()=>{options.splice(index,1);markDirty();renderSelected(true);};
   line.append(remove);chips.append(line);
   if(chip.source)chips.append(speechSource(chip.source,'Item '+(index+1)));
   if(chip.review){
    const check=document.createElement('button');
    check.type='button';check.className='text-button';check.textContent='Mark wording checked';
    check.onclick=()=>{
     if(!chip.label.trim()){toast('Enter the wording before marking it checked.');return;}
     chip.review=false;markDirty();renderSelected(true);
    };
    chips.append(check);
   }
  });
  if(options.length<(item.template==='social_list'?60:3)){
   const button=document.createElement('button');button.className='text-button';button.textContent='＋ Add timed chip';
   button.onclick=()=>{options.push({at:item.start,label:'New detail',icon:'home'});markDirty();renderSelected(true);};
   chips.append(button);
  }
  panel.append(chips);
 }
 function renderSelected(open){
  renderTimeline();
  const index=project.popups.indexOf(item);
  const details=$('timeline').children[index]?.querySelector('details');
  if(details)details.open=open;
 }
 row.append(panel);
}
function renderTimeline(){
 const timeline=$('timeline');
 timeline.replaceChildren();
 const reviewCount=project?.popups.reduce((count,item)=>count+pendingReview(item),0)||0;
 $('speechReview').hidden=!reviewCount;
 $('speechReview').textContent='Check '+reviewCount+(reviewCount===1?' unclear popup phrase':' unclear popup phrases');
 $('speechReview').onclick=openSpeechReview;
 $('popupCount').textContent=project?.popups.length||0;
 const transcript=tab==='transcript';
 const items=transcript?project?.words:project?.popups;
 $('timelineEmpty').hidden=!!items?.length;
 $('timelineEmpty').textContent=project
  ? (transcript?'Generate captions, or add timed words manually.':'No infographics yet. Add one, or generate from speech.')
  : 'Your words will appear here. Import a video and generate your first sequence.';
 if(!items)return;
 items.forEach((item,index)=>{
  const row=document.createElement('div');row.className='edit-row';
  const seek=document.createElement('button');seek.className='seek';seek.textContent=time(item.start);
  seek.title='Jump to this moment';seek.onclick=()=>{video.currentTime=item.start+.2;refreshOverlay(true);};
  row.append(seek);
  for(const field of ['start','end']){
   row.append(timelineInput(`${field} time in seconds`,item[field],value=>{item[field]=value;},{min:0,compact:true}));
  }
  const field=transcript?'text':'label';
  row.append(timelineInput(transcript?'Spoken word':'Popup label',item[field],value=>{
   if(transcript&&value!==item.text)delete item.confidence;
   item[field]=value;
  },{maxLength:transcript?100:60}));
  if(transcript&&item.confidence!=null&&item.confidence<.64){
   const check=document.createElement('span');check.className='unclear-word';check.textContent='Check';
   row.append(check);
  }
  if(!transcript){
   const positions=['auto','top','left','right','bottom'];
   row.append(timelineSelect('Graphic placement',Object.fromEntries(positions.map(pos=>[pos,pos])),
    positions.includes(item.position)?item.position:'auto',value=>{item.position=value;}));
   for(const name of ['detail','value','scale']){
    row.append(timelineInput(name,item[name]??(name==='scale'?1:''),
     value=>{item[name]=value;},name==='scale'?{min:.5,max:1.4,step:.1}:{maxLength:name==='detail'?120:16}));
   }
  }
  const remove=document.createElement('button');remove.className='remove';remove.textContent='×';
  remove.setAttribute('aria-label','Remove item');
  remove.onclick=()=>{items.splice(index,1);markDirty();renderTimeline();};
  row.append(remove);
  if(!transcript)renderSocialControls(row,item);
  timeline.append(row);
 });
 controls();
}
async function saveTimeline(){const items=[...project.words,...project.popups];if(items.some(i=>i.end<=i.start||!Number.isFinite(i.start)||!Number.isFinite(i.end)||i.start<0||!(i.text||i.label)?.trim()))throw Error('Every item needs text and a valid start/end time.');await api(`/api/projects/${project.id}/timeline`,json('PUT',{words:project.words,popups:project.popups}));dirty=false;controls();$('srt').hidden=!project.words.length;$('srt').href=`/api/projects/${project.id}/subtitles`;refreshOverlay(true);}
$('saveEdits').onclick=()=>saveTimeline().then(()=>toast('Timeline saved.')).catch(e=>toast(e.message));$('add').onclick=()=>{
 const duration=project.meta.duration;
 let start=Math.max(0,Math.min(video.currentTime,duration-.1));
 if(tab==='transcript'){
  project.words.push({start,end:Math.min(start+.5,duration),text:'Word'});
 }else{
  if(project.popups.some(card=>card.start<=start&&start<card.end)){
   toast('Choose an open time on the infographic track.');return;
  }
  const next=project.popups.filter(card=>card.start>start).sort((a,b)=>a.start-b.start)[0];
  const end=Math.min(start+2.6,duration,next?.start??duration);
  project.popups.push({start,end,label:'Property highlight',kind:'idea',detail:'',value:'',
   template:'social_question',social_topic:'home'});
 }
 markDirty();renderTimeline();$('timeline').scrollTop=$('timeline').scrollHeight;
};
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;document.querySelectorAll('[data-tab]').forEach(e=>e.classList.toggle('selected',e===b));renderTimeline();});$('refresh').onclick=()=>list().catch(e=>toast(e.message));window.addEventListener('beforeunload',e=>{if(dirty||busy){e.preventDefault();e.returnValue='';}});
const initialProject=new URL(location.href).searchParams.get('project');
if(initialProject&&/^[a-f0-9]{32}$/.test(initialProject)){
 load(initialProject).catch(error=>{toast(error.message);list();});
}else{
 list().catch(error=>toast(error.message));
}

$('rebuildVisuals').onclick=async()=>{
 if(!project?.meta)return;
 if(busy)return;
 if(project.popups.length&&!confirm('Replace the existing infographic track? Caption edits will be kept.'))return;
 try{
  if(dirty)await saveTimeline();
  await saveSettings();
  const result=await api(`/api/projects/${project.id}/visuals`,json('POST',{language:$('language').value}));
  if(result.job)await poll(result.job);
  await load(project.id);
  tab='popups';document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('selected',b.dataset.tab===tab));renderTimeline();
  if(project.popups.length)video.currentTime=project.popups[0].start+.35;
    toast(project.popups.length
   ? `Generated ${project.popups.length} infographics. Play the video to see them.`
   : 'No supported property facts matched. You can still add property cards manually.');
 }catch(e){toast(e.message);}
};
