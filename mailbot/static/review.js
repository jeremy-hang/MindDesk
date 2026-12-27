/* 逐个过：一次只看一件，备好的草稿就在眼前，键盘就能处理完。
   发送仍然走统一入口 sendDrafts：列出收件人，由你确认。 */
let RV=null;   // {q:[{k:'late'|'sus'|'todo',id}], i, done}
const rvItem=x=>x.k==='late'?(D.late||[]).find(m=>m.id===x.id):findTodoAny(x.id);
function rvQueue(){
  const snz=t=>isSnz(t);
  return [...(D.late||[]).map(m=>({k:'late',id:m.id})),...D.suspected.map(t=>({k:'sus',id:t.id})),
    ...[...D.alerts,...D.forwards,...D.mine,...D.approves].filter(t=>!snz(t)).map(t=>({k:'todo',id:t.id}))]}
function rvLeft(){return RV?RV.q.slice(RV.i).filter(rvItem).length:0}
function rvBtn(){const n=rvQueue().length;if(!n)return '';const l=rvLeft(),more=[(D.late||[]).length?`补收 ${D.late.length}`:'',D.suspected.length?`待确认 ${D.suspected.length}`:''].filter(Boolean).join('、');   // 比待办多出来的是哪些，写明白
  return `<button class="btn sm soft" onclick="openReview()" title="一次只看一件，用键盘就能处理完">${ic('zap')}${l&&RV.i?`继续逐个过（剩 ${l} 件）`:`逐个过（${n}${more?`，含${more}`:''}）`}</button>`}
function openReview(){if(!RV||!rvLeft())RV={q:rvQueue(),i:0,done:0};
  if(!$('#rvMask')){const m=document.createElement('div');m.className='mask';m.id='rvMask';m.innerHTML='<div class="modal rv" role="dialog" aria-modal="true" aria-label="逐个过" tabindex="-1"></div>';document.body.appendChild(m)}
  $('#rvMask').classList.add('on');loadDir().then(rvDraw)}
function closeReview(){const m=$('#rvMask');if(m)m.classList.remove('on');render()}
function rvNext(step=1){RV.i=Math.max(0,RV.i+step);rvDraw()}
const rvPeople=l=>l.map(e=>esc(nameOf(e)||e)).join('、')||'还没有收件人';
function rvDraw(){const el=$('#rvMask .modal');if(!el||!$('#rvMask').classList.contains('on'))return;
  while(RV.i<RV.q.length&&!rvItem(RV.q[RV.i]))RV.i++;                       // 已经处理掉的跳过
  const n=RV.q.length,x=RV.q[RV.i];
  const head=(t='')=>`<div class="rv-h"><b>逐个过</b><span>${x?`${RV.i+1} / ${n}`:`共 ${n} 件`}</span><div class="rv-bar"><i style="width:${n?Math.min(100,RV.i/n*100):100}%"></i></div><button class="btn sm ghost" onclick="closeReview()">关闭<kbd>Esc</kbd></button></div>`;
  if(!x){el.innerHTML=head()+`<div class="rv-b rv-end">${ic('check')}<h3>都过了一遍</h3><p>处理了 ${RV.done} 件，${n-RV.done} 件留着。</p></div><div class="rv-f"><span class="sp"></span><button class="btn pri" onclick="RV=null;closeReview()">完成</button></div>`;el.querySelector('.btn.pri').focus();return}
  const t=rvItem(x),r=t.ready,d=r&&r.draft;let body='',btns=[];
  if(x.k==='late'){
    body=`<div class="rv-k amber">以前漏掉的邮件</div><h3>${esc(t.subject)}</h3><div class="rv-m">${esc(shortName(t.sender_name))} · ${fmtTime(t.time)}</div><p>${esc(t.summary||'')}</p>`;
    btns=[['Enter','加入待办',`rvLate(true)`,'pri'],['X','不用管',`rvLate(false)`],['O','看原邮件',`openMsg(${jsArg(t.id)})`]]}
  else{
    const due=dueWord(t);
    body=`<div class="rv-k">${x.k==='sus'?'可能已经办完':esc(t.kind_label)}</div><h3>${esc(t.title)}</h3>
      <div class="rv-m">${t.manual?'自己记的':esc(shortName(t.sender))} · ${fmtTime(t.last_time)}${due?` · <b class="${t.due_cls==='over'||t.due_cls==='today'?'red':''}">${esc(due)}</b>`:''}${t.deadline_text?` · 「${esc(t.deadline_text)}」`:''}</div>
      <p>${esc(x.k==='sus'?t.suspect_reason:t.detail||t.summary||t.snippet||'')}</p>
      ${r&&r.say?`<div class="rv-say">${ic('spark')}${esc(r.say)}</div>`:''}
      ${d?`<div class="rv-d"><div class="rv-to"><span>${{reply:'回复',reply_all:'回复全部',forward:'转发'}[d.action]||'回复'}给</span>${rvPeople(d.to)}${d.cc&&d.cc.length?`<span>抄送</span>${rvPeople(d.cc)}`:''}</div><textarea id="rv_body" aria-label="正文">${esc(d.body)}</textarea></div>`:''}`;
    const work=`rvWork()`;
    if(x.k==='sus')btns=[['Enter','确认完成','rvDone()','pri'],['N','还没办完','rvKeep()']];
    else if(t.manual)btns=[['Enter','办完了','rvDone()','pri'],['E','编辑',`openTodoEdit(${jsArg(t.id)})`]];
    else if(d)btns=[['⌘Enter',D.allow_send?'发送':'存草稿','rvSend()','pri'],['E','改一下',work]];
    else if(r&&r.act==='none')btns=[['Enter','办完了','rvDone()','pri'],['E','打开处理',work]];
    else btns=[['Enter',t.kind==='forward'?'去拆分分发':'AI 处理',work,'pri']];
    if(x.k==='todo'){if(!(r&&r.act==='none')&&!t.manual)btns.push(['D','办完了','rvDone()']);btns.push(['S','明天再说','rvSnooze()']);if(!t.manual)btns.push(['X','不用管','rvSkip()'])}
    if(!t.manual)btns.push(['O','看原邮件',`openMsg(${jsArg(t.msg_id)})`])}
  RV.btns=btns;
  el.innerHTML=head()+`<div class="rv-b">${body}</div><div class="rv-f"><button class="btn ghost" onclick="rvNext(-1)" ${RV.i?'':'disabled'}>上一件<kbd>←</kbd></button><button class="btn ghost" onclick="rvNext()">先跳过<kbd>→</kbd></button><span class="sp"></span>${btns.slice().reverse().map(b=>`<button class="btn ${b[3]||''}" onclick="${b[2]}">${b[1]}<kbd>${b[0]==='⌘Enter'?(/Mac/.test(navigator.platform)?'⌘⏎':'Ctrl ⏎'):b[0]==='Enter'?'⏎':b[0]}</kbd></button>`).join('')}</div>`;
  el.focus({preventScroll:true})}
const rvCur=()=>rvItem(RV.q[RV.i]);
let RV_BUSY=false;
async function rvDo(path,body,msg,undo){if(RV_BUSY)return;RV_BUSY=true;try{const r=await post(path,body);if(!r.ok){toast(r.error,5000);return null}
  RV.done++;RV.i++;const u=undo&&undo(r);if(u)toastUndo(msg,u);else if(msg)toast(msg,2500);
  if(r.learned&&r.learned.length)toastGo(`学会了：以后「${r.learned[0]}」这类邮件不再提醒`,()=>{closeReview();goSet('AI 记忆')},8000);
  DONE=null;await load();rvDraw();return r}finally{RV_BUSY=false}}
const rvLate=add=>rvDo('/api/late',{ids:[rvCur().id],add},add?'已加入待办':'好的，不用管');
const rvDone=()=>{const t=rvCur();return rvDo('/api/todo',{id:t.id,status:'done'},'已完成：'+t.title,()=>({todos:[{id:t.id,prev:t.status}]}))};
const rvKeep=()=>rvDo('/api/todo',{id:rvCur().id,status:'open'},'好的，继续留在待办里');
const rvSnooze=()=>rvDo('/api/todo/snooze',{id:rvCur().id,when:'tomorrow'},'明天 9:00 再提醒');
const rvSkip=()=>{const t=rvCur();return rvDo('/api/todo/skip',{id:t.id},'不用管：'+t.title,r=>r.learned.length?null:r.undo)};
async function rvKeepEdit(){const t=rvCur(),d=t&&t.ready&&t.ready.draft,b=$('#rv_body');if(!d||!b||b.value===d.body)return;   // 在这里改过的正文，带到处理页也在
  d.body=b.value;const e=await post('/api/edit/get',{key:'cmp:'+t.ready.mid});const data=e.ok&&e.result&&e.result.data;if(data)await post('/api/edit/put',{key:'cmp:'+t.ready.mid,data:{...data,draft:d}})}
async function rvWork(){const t=rvCur();await rvKeepEdit();RV.i++;$('#rvMask').classList.remove('on');const r=t.ready;
  openWork(r?r.mid:t.kind==='forward'?t.forward_msg||t.msg_id:t.msg_id,t.kind==='forward'||r&&r.act==='split'?'split':r&&r.draft?r.draft.action:'reply')}
async function rvSend(){if(RV_BUSY)return;const t=rvCur(),r=t.ready,d=r.draft;await rvKeepEdit();
  if(!d.to.length){toast('还没有收件人，先补上');return rvWork()}
  if(/【[^】]*】/.test(d.body)){toast('正文里还有【】要你补充',4000);const b=$('#rv_body'),i=b.value.indexOf('【');b.focus();b.setSelectionRange(i,b.value.indexOf('】')+1);return}
  RV_BUSY=true;let s;try{s=r.saved?{ok:true,result:{draft_id:r.saved}}:await post('/api/compose/save',{email_id:r.mid,draft:d})}finally{RV_BUSY=false}
  if(!s.ok)return toast(s.error,6000);
  if(!D.allow_send){RV.done++;RV.i++;toast('已存入草稿箱，检查后在邮箱里发送',5000);preCheck([s.result.draft_id]);post('/api/edit/put',{key:'cmp:'+r.mid,data:null});await load();return rvDraw()}
  r.saved=s.result.draft_id;                                                  // 取消发送后再点，不会多存一封
  const ok=await sendDrafts([s.result.draft_id]);if(!ok||!ok.sentIds.length)return;
  post('/api/edit/put',{key:'cmp:'+r.mid,data:null});RV.done++;RV.i++;await load();rvDraw()}
document.addEventListener('keydown',e=>{const m=$('#rvMask');if(!m||!m.classList.contains('on')||e.isComposing||document.querySelector('.uidlg')||$('#teMask').classList.contains('on'))return;
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();return closeReview()}
  const typing=/INPUT|TEXTAREA|SELECT/.test(e.target.tagName),mod=e.metaKey||e.ctrlKey;
  const run=k=>{const b=(RV.btns||[]).find(b=>b[0]===k);if(b){e.preventDefault();e.stopPropagation();m.querySelectorAll('.rv-f .btn').forEach(x=>{if(x.getAttribute('onclick')===b[2])x.click()})}};
  if(e.key==='Enter'&&mod)return run('⌘Enter');
  if(typing||mod||e.altKey)return;
  if(e.key==='Enter'&&e.target.tagName!=='BUTTON')return run('Enter');
  if(e.key==='ArrowRight'){e.preventDefault();return rvNext()}
  if(e.key==='ArrowLeft'){e.preventDefault();return rvNext(-1)}
  if(e.key.length===1)run(e.key.toUpperCase())},true);

/* 首页顶上的提示：补收的邮件、从备份恢复 */
function homeNotes(){const l=D.late||[],r=D.rescued;return aiDownHtml()+(r?`<div class="abar"><span class="ic amber">${ic('info')}</span><div class="t">数据文件坏了，已自动换回 ${esc(r.day)} 的备份<br><small>那天之后的邮件会重新读取；你手动做的修改可能要再做一次</small></div><button class="btn sm" onclick="goSet('备份与恢复')">看看备份</button><button class="btn sm" onclick="post('/api/rescued_ok').then(load)">知道了</button></div>`:'')
  +(l.length?`<div class="abar"><span class="ic amber">${ic('inbox')}</span><div class="t">补收：以前漏掉的 ${l.length} 封邮件看起来要处理<br><small>${l.slice(0,3).map(m=>esc(m.subject)).join(' · ')}${l.length>3?' 等':''}</small></div>
    <button class="btn sm" onclick="lateAll(false)">都不用管</button><button class="btn sm" onclick="lateAll(true)">都加入待办</button><button class="btn sm pri" onclick="RV=null;openReview()">逐个看</button></div>`:'')
  +(D.scene_ai_tip&&!D.ai_down?`<div class="abar"><span class="ic">${ic('spark')}</span><div class="t">AI 已经开好了，可以让它读你的邮件，优化「${esc(D.scene_name)}」的分类和回复模板<br><small>你选好后才会生效</small></div>
    <button class="btn sm" onclick="sceneTipOff()">不用了</button><button class="btn sm pri" onclick="sceneAiGo()">让 AI 看看</button></div>`:'')}
async function lateAll(add){const l=D.late||[];if(!await uiConfirm(add?`把这 ${l.length} 封都加入待办？`:`这 ${l.length} 封都不用管？\n邮件还在，只是不再提醒。`))return;const r=await post('/api/late',{ids:l.map(m=>m.id),add});toast(r.ok?(add?`已加入 ${r.n} 条待办`:'好的'):r.error);load()}
