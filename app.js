const $=id=>document.getElementById(id), modal=document.querySelector('dialog')
let profile={zone:'UTC'}
const today=()=>new Date().toLocaleDateString('sv-SE',{timeZone:profile.zone})
const fmt=(d,options)=>new Date(d+'T12:00Z').toLocaleDateString('en-US',{...options,timeZone:'UTC'})
const shift=(d,n)=>new Date(Date.parse(d)+n*86400000).toISOString().slice(0,10)
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const mins=t=>Number(t.slice(0,2))*60+Number(t.slice(3))
const duration=r=>r.minutes??(mins(r.end)-mins(r.start))
const sum=rows=>rows.reduce((n,r)=>n+duration(r),0)
const hm=n=>n>=0?Math.floor(n/60)+':'+String(n%60).padStart(2,'0'):'Invalid'
function normalize(t){
 const m=/^(\d{1,2}):(\d\d)\s*(am|pm)$/i.exec(t)
 if(!m)return t||''
 return String(+m[1]%12+(m[3].toLowerCase()==='pm'?12:0)).padStart(2,'0')+':'+m[2]
}
const clock=t=>/^\d\d:\d\d$/.test(t)?(Number(t.slice(0,2))%12||12)+t.slice(2)+(mins(t)<720?' AM':' PM'):t
let day=new URLSearchParams(location.search).get('date')||'', days={},live={},catalog=[],current, draft,dirty=false,busy=false

async function api(op,data={}){
 const res=await fetch('/'+op,{method:'POST',headers:{'Content-Type':'application/json','X-IP':'review'},body:JSON.stringify({date:day,...data})})
 const out=await res.json()
 if(!res.ok)throw Error(out.error)
 return out
}
async function run(fn){
 if(busy)return
 busy=true
 $('error').textContent=''
 document.querySelector('main').inert=document.querySelector('aside').inert=true
 $('ok').disabled=true
 try{await fn()}catch(e){modal.close();$('error').textContent=e.message}
 finally{busy=false;document.querySelector('main').inert=document.querySelector('aside').inert=false;$('ok').disabled=false}
}
function row(r,i,editable=false,evidence=true){
 return `<article><div class="time">${esc(clock(r.start))} – ${esc(r.running?'Running':clock(r.end))}</div>
 <div><strong>${esc(r.project)}</strong><span class="task">${esc(r.task)}</span>
 <p>${esc(r.notes)}</p>${evidence&&r.evidence?'<small>'+esc(r.evidence)+'</small>':''}</div>
 <b>${hm(duration(r))}</b>${editable?'<button data-edit="'+i+'">Edit</button>':''}</article>`
}
function merged(d){
 const {draft,archive={}}=days[d]
 const rows=[...draft.entries]
 for(const x of live[d]||[]){
  const pending=rows.find(r=>r.id===x.id)
  if(pending)continue
  const equal=rows.find(r=>!r.id&&['project_id','task_id','start','end','notes'].every(k=>r[k]===x[k]))
  if(equal){rows.splice(rows.indexOf(equal),1)}
  rows.push({...x,evidence:archive[x.id]?.evidence||equal?.evidence||'Harvest'})
 }
 return rows.sort((a,b)=>a.start.localeCompare(b.start))
}
function staged(r){return draft.entries.includes(r)}
function updateBlock(old,next){
 const i=draft.entries.indexOf(old)
 delete next.minutes
 if(i<0)draft.entries.push(next)
 else draft.entries.splice(i,1,next)
 draft.entries.sort((a,b)=>a.start.localeCompare(b.start))
 changed()
}
function tag(r){
 if(!r.id)return '○ Draft'
 if(staged(r))return live[day]?.some(x=>x.id===r.id&&x.base===r.base)?'◐ Edited':'⚠ Check edit'
 return r.locked?'✓ Locked':'✓ In Harvest'
}
function render(){
 current=days[day]; draft=current.draft
 $('date').value=day
 history.replaceState(null,'','?date='+day)
 $('external').href=profile.url.includes('.harvestapp.com')?profile.url+'/time/day/'+day.replaceAll('-','/')+'/'+profile.user:profile.url
 $('title').textContent=fmt(day,{weekday:'long',month:'long',day:'numeric',year:'numeric'})
 let total=0
 $('week').innerHTML=Object.entries(days).map(([d,x])=>{
  const n=sum(merged(d))
  total+=n
  return `<button data-day="${d}" class="${d===day?'active':''}">${fmt(d,{weekday:'short'})} ${+d.slice(-2)}<br><strong>${hm(n)}</strong></button>`
 }).join('')+'<div>Review total<br><strong>'+hm(total)+'</strong></div>'
 const locked=!!current.status, rows=draft.entries, all=merged(day)
 $('state').textContent=locked?'Reconcile receipt':!live[day]?'Not synced':(live[day].length+' in Harvest · '+rows.length+' pending')
 $('total').textContent=hm(sum(all))
 renderCalendar()
 $('questions').innerHTML=draft.unresolved.map((q,i)=>'<p>'+esc(q)+(locked?'':' <button data-resolve="'+i+'">Mark resolved</button>')+'</p>').join('')
 $('add').disabled=locked||!catalog.length
 $('save').disabled=locked||!dirty
 const duplicate=rows.filter(r=>!all.includes(r))
 if(duplicate.length)$('questions').insertAdjacentHTML('beforeend',duplicate.map(r=>'<p>Already in Harvest: '+esc(spanText(r))+' <button data-duplicate="'+rows.indexOf(r)+'">Remove duplicate draft</button></p>').join(''))
 $('push').disabled=locked||!live[day]||!!duplicate.length||dirty||!rows.length||!!draft.unresolved.length
 $('dirty').textContent=dirty?'Unsaved changes':rows.length?'Saved locally':''

}
async function pull(){
 $('sync').textContent='Checking Harvest…'
 try{
  const data=await api('pull')
  live=data.live;catalog=data.catalog
  for(const rows of Object.values(live)){
   for(const r of rows){r.start=normalize(r.start);r.end=normalize(r.end)}
   rows.sort((a,b)=>a.start.localeCompare(b.start))
  }
  $('sync').textContent='Pulled at '+new Date().toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit',timeZone:profile.zone})+' '+profile.zone
 }catch(e){live={};$('sync').textContent='Pull failed';throw e}
 finally{render()}
}
function go(d){
 if(!d||dirty&&!confirm('Discard unsaved changes?')){$('date').value=day;return}
 run(async()=>{
  const next=await api('week',{date:d})
  days=next;day=d;dirty=false;render()
  if(!live[d])await pull()
 })
}
function changed(){dirty=true;render()}
function show(title,html,label,fn){
 $('heading').textContent=title;$('content').innerHTML=html;$('ok').textContent=label
 $('ok').hidden=!label;$('ok').onclick=fn;modal.showModal()
}
function edit(i,initial,existing){
 if(!catalog.length){$('error').textContent='Pull assigned projects from Harvest first.';return}
 const r=existing||draft.entries[i]||initial||{start:draft.entries.at(-1)?.end||'09:00',end:'',evidence:'Manual entry'}
 const options=(list,id,key)=>'<option value="">Select…</option>'+[...new Map(list.map(a=>[a[key+'_id'],a[key]])).entries()].map(([k,v])=>'<option value="'+k+'" '+(k===id?'selected':'')+'>'+esc(v)+'</option>').join('')
 show(r.id?'Edit Harvest entry':i<0?'Add entry':'Edit entry',`<form id="editor"><div class="times"><label>Start<input type="time" id="start" required value="${esc(r.start)}"></label><label>End<input type="time" required id="end" value="${esc(r.end)}"></label></div>
 <label>Project<select required id="project">${options(catalog,r.project_id,'project')}</select></label>
 <label>Task<select required id="task"></select></label>
 <label>Harvest note<textarea id="note" required rows="3">${esc(r.notes)}</textarea></label>
 <label>Evidence · review only<textarea id="evidence" rows="2">${esc(r.evidence)}</textarea></label>
 ${i>=0?'<button type="button" id="remove">'+(r.id?'Discard local edit':'Remove from draft')+'</button>':''}</form>`,'Apply changes',()=>{
  if(!$('editor').reportValidity())return
  const start=$('start').value,end=$('end').value
  if(end<=start||merged(day).some(x=>x!==r&&(!r.id||x.id!==r.id)&&start<x.end&&end>x.start))return alert('Choose a positive same-day range without overlaps.')
  const a=catalog.find(x=>x.project_id===+$('project').value&&x.task_id===+$('task').value)
  modal.close()
  updateBlock(r,{...r,...a,start,end,notes:$('note').value.trim(),evidence:$('evidence').value.trim()||'Manual entry'})
 })
 $('editor').onsubmit=e=>e.preventDefault()
 $('project').onchange=()=>$('task').innerHTML=options(catalog.filter(a=>a.project_id===+$('project').value),r.task_id,'task')
 $('project').onchange()
 if(i>=0)$('remove').onclick=()=>{draft.entries.splice(i,1);modal.close();changed()}
}

$('push').onclick=()=>run(async()=>{
 $('sync').textContent='Checking this draft…'
 const revision=current.revision
 try{
 const plan=await api('review',{revision})
 show('Push '+day+' to Harvest?', '<p>'+esc(profile.name)+' · '+esc(profile.company)+' · '+esc(profile.zone)+' · '+(plan.clocks?'Clock times':'Duration only')+'</p>'+plan.draft.entries.map((r,i)=>(plan.before?.[i]?'<b>Currently in Harvest</b>'+row(plan.before[i],i,false,false)+'<b>Update to</b>':'<b>Create</b>')+row(r,i,false,false)).join('')+'<h3>Confirm '+plan.draft.entries.length+' entries · '+hm(Math.round(plan.hours*60))+'</h3>','Confirm push',()=>run(async()=>{
  modal.close();$('sync').textContent='Sending and verifying…'
  try{
   const result=await api('submit',{revision,confirm:plan.token})
   alert(result.count+' entries verified in Harvest.')
  }finally{
   $('push').disabled=true
   days=await api('week');render();await pull()
  }
 }))
 }finally{$('sync').textContent=''}
})
$('save').onclick=()=>run(async()=>{
 days[day]=await api('save',{confirm_edits:true,revision:current.revision,entries:draft.entries,unresolved:draft.unresolved})
 dirty=false;render()
})
$('inbox').onclick=()=>run(async()=>{
 const dates=await api('dates')
 show('Saved drafts',dates.map(d=>'<button data-day="'+d+'">'+d+'</button>').join(' ')||'No unsubmitted drafts.','')
})
$('cancel').onclick=()=>modal.close()
$('add').onclick=()=>edit(-1)
$('pull').onclick=()=>run(pull)
$('today').onclick=$('now').onclick=()=>go(today())
$('prev').onclick=()=>go(shift(day,-1))
$('next').onclick=()=>go(shift(day,1))
$('date').onchange=e=>go(e.target.value)
$('prompt').onclick=async()=>{
 const request='Prepare '+day+' '+profile.zone+' in IP Harvest Entry using Calendar, Slack, accessible Google transcripts, Codex and work Git. Preserve saved edits, check existing time, save suggestions and questions only. Do not submit.'
 try{await navigator.clipboard.writeText(request);$('sync').textContent='Request copied. Paste in Codex.'}catch{prompt('Copy into Codex',request)}
}
document.addEventListener('click',e=>{
 const t=e.target.closest('button')?.dataset
 if(!t)return
 if(t.day){modal.close();go(t.day)}
 if(t.edit!=null)edit(+t.edit)
 if(t.duplicate!=null){draft.entries.splice(+t.duplicate,1);changed()}
 if(t.resolve!=null){draft.unresolved.splice(+t.resolve,1);changed()}
})
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=true}}
let detailed=false, listView=false
const asTime=n=>hm(n).padStart(5,'0')
const spanText=r=>clock(r.start)+' – '+clock(r.end)
const palette=['Zapier','Products','Upwork','Admin','Pizza Hut','Research / Marketing']
function source(r){
 const raw=r.evidence||'Not recorded'
 const labels=['Calendar','Slack','Codex','Git','Transcript','Gmail','Asana','Manual','Harvest','ChatGPT'].filter(s=>raw.toLowerCase().includes(s.toLowerCase()))
 return labels.length?labels.join(' + ')+( /estimat|infer/i.test(raw)?' · est.':''):raw
}
function inspect(r){
 show(spanText(r),row(r,0,false,false)+'<h3>Source</h3><p>'+esc(r.evidence||'Not recorded')+'</p>','')
}
function bounds(entries){
 return [Math.min(360,...entries.map(r=>Math.floor(mins(r.start)/60)*60)),
         Math.max(1380,...entries.map(r=>Math.ceil(mins(r.end)/60)*60))]
}
function resizeTime(entries,index,edge,target){
 const r=entries[index],start=mins(r.start),end=mins(r.end)
 let lo=edge==='start'?0:start+Math.min(15,end-start)
 let hi=edge==='start'?end-Math.min(15,end-start):1439
 for(const other of entries){
  if(mins(other.end)<=start)lo=Math.max(lo,mins(other.end))
  if(mins(other.start)>=end)hi=Math.min(hi,mins(other.start))
 }
 return asTime(Math.min(hi,Math.max(lo,Math.round(target/15)*15)))
}
function renderCalendar(){
 const box=$('rows'), locked=!!current.status
 const entries=merged(day)
 const editable=!locked&&!!live[day]
 const timed=entries.filter(r=>r.start&&r.end&&r.end>r.start&&!r.running)
 const [first,last]=bounds(timed)
 const hours=(last-first)/60
 box.innerHTML=`<div class="tools"><small>${locked?'Reconcile receipt':entries.length?'Drag left ↕ start · Right ↕ end · 15 min':'Ask Codex for suggestions or click a gap to add time.'}</small>
 <button id="reload" ${dirty?'disabled':''}>Reload draft</button>
 ${listView?'':'<button id="zoom">'+(detailed?'Fit day':'Zoom in')+'</button>'}
 <button id="view">${listView?'Calendar':'Table'}</button></div>
 <div class="cols"><span>Time</span><span>${'Time entries'}</span><span>Source</span></div>
 <div id="grid" class="${listView?'list':'calendar'}"></div><output id="bubble" hidden></output>`
 $('reload').onclick=()=>go(day)
 $('view').onclick=()=>{listView=!listView;renderCalendar()}
 if($('zoom'))$('zoom').onclick=()=>{detailed=!detailed;renderCalendar()}
 const grid=$('grid')
 const position=(el,r)=>{
  el.style.top=(mins(r.start)-first)*100/(last-first)+'%'
  el.style.height=(mins(r.end)-mins(r.start))*100/(last-first)+'%'
 }
 if(!listView){
  grid.style.setProperty('--hours',hours)
  grid.style.height=detailed?hours*144+'px':'max('+hours*27+'px, calc(100svh - 446px))'
  for(let n=last;n>=first;n-=60){
   const line=document.createElement('div')
   line.className='hour'
   line.style.top=(n-first)*100/(last-first)+'%'
   line.textContent=clock(asTime(n%1440)).replace(':00','')
   grid.append(line)
  }
  if(editable)grid.onclick=e=>{
   if(e.target!==grid)return
   const start=first+Math.floor((e.clientY-grid.getBoundingClientRect().top)/grid.clientHeight*hours*4)*15
   const next=Math.min(1439,start+60,...timed.map(r=>mins(r.start)).filter(t=>t>start))
   if(next>start)edit(-1,{start:asTime(start),end:asTime(next),evidence:'Manual entry'})
  }
 }
 entries.forEach((r,i)=>{
  if(!listView&&!timed.includes(r)){
   box.insertAdjacentHTML('beforeend',esc(tag(r))+row(r,i,false));return
  }
  const el=document.createElement('div')
  el.className='slot tone'+palette.indexOf(r.project)
  const note=esc(r.notes), title=esc(r.project), task=esc(r.task)
  el.innerHTML=`<button class="event"><strong>${title}</strong> <span class="when">${esc(spanText(r))}</span> <span class="what">${task}</span><span class="desc">${note}</span></button>
  <button class="source"><strong>${esc(source(r))}</strong><span class="desc">${esc(r.evidence)}</span></button>`
  const btn=el.querySelector('.event'),src=el.querySelector('.source')
  if(!listView && (!r.evidence || source(r)===r.evidence || /^(codex|git|slack|calendar|gmail|asana|transcript|and|estimated|inferred|[ ;,+.])+$/i.test(r.evidence)))src.querySelector('.desc').remove()
  btn.title=spanText(r)+' · '+r.project+' / '+r.task+'\n'+r.notes
  src.title=r.evidence||'Not recorded'
  const canEdit=editable&&(!r.locked||staged(r))
  const label=document.createElement('span')
  label.className='badge '+(staged(r)?'pending':'synced')
  label.textContent=tag(r)
  btn.prepend(label)
  btn.onclick=()=>canEdit?edit(draft.entries.indexOf(r),null,r):inspect(r)
  src.onclick=()=>inspect(r)
  grid.append(el)
  if(listView)return
  position(el,r)
  const overlapping=timed.filter(x=>x.start<r.end&&x.end>r.start)
  if(overlapping.length>1){
   el.style.left=overlapping.indexOf(r)*100/overlapping.length+'%'
   el.style.width=100/overlapping.length+'%'
  }
  if(!canEdit)return
  for(const edge of ['start','end']){
   const handle=document.createElement('div')
   handle.className='handle '+edge
   handle.title='Drag up or down to change '+edge+' by 15 minutes'
   el.append(handle)
   handle.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary)return
    e.preventDefault()
    handle.setPointerCapture(e.pointerId)
    const original=mins(r[edge]),y=e.clientY+window.scrollY
    const scale=(last-first)/grid.clientHeight
    const preview={...r},bubble=$('bubble')
    el.classList.add('resizing')
    handle.onpointermove=move=>{
     const delta=move.clientY+window.scrollY-y
     preview[edge]=delta===0?r[edge]:resizeTime(entries,i,edge,original+delta*scale)
     position(el,preview)
     el.querySelector('.when').textContent=spanText(preview)
     bubble.hidden=false
     bubble.textContent=spanText(preview)+' · '+hm(duration(preview))
     bubble.style.top=Math.max(4,move.clientY-48)+'px'
     bubble.style.left=Math.min(innerWidth-220,Math.max(0,move.clientX-90))+'px'
    }
    const finish=commit=>{
     handle.onpointermove=handle.onpointerup=handle.onlostpointercapture=null
     if(commit&&preview[edge]!==r[edge])updateBlock(r,preview)
     else renderCalendar()
    }
    handle.onpointerup=()=>finish(true)
    handle.onlostpointercapture=()=>finish(false)
   }
  }
 })
}
async function boot(){
 profile=await (await fetch('/profile')).json()
 $('person').textContent=profile.name
 $('initials').textContent=profile.name.split(' ').map(s=>s[0]).join('').slice(0,2)
 $('org').textContent=profile.company
 $('zone').textContent=profile.zone
 if(!/^\d{4}-\d\d-\d\d$/.test(day)||isNaN(Date.parse(day)))day=today()
 go(day)
}
boot().catch(()=>{$('error').textContent='Restart IP Harvest Entry to load your profile.'})
