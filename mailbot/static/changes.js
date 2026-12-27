/* 和上一期比：同一类邮件又来了一封，邮件标题下面写一行「和上期比」，点开看哪些数字变了、多了什么、少了什么。
   自动化管的邮件来了就已经比好；没设自动化的，点一下现比，比完可以设成以后每期都告诉你 */
const DF=new Map();                       // 邮件编号 → {prev, done, auto, can, open, busy, err}
async function dfPeek(id){if(DF.has(id)&&(DF.get(id).done||DF.get(id).busy))return dfDraw(id);
  const r=await post('/api/changes',{id});if(!r.ok||!r.result.prev){DF.delete(id);return}DF.set(id,{...r.result,open:!!(DF.get(id)||{}).want});dfDraw(id)}
function dfDraw(id){const el=$('#wbDiff');if(el&&WB.mid===id)el.innerHTML=dfHtml(id);if(DF.get(id)&&DF.get(id).open)dfBox(id)}
const dfDay=t=>`${+t.slice(5,7)}月${+t.slice(8,10)}日`;
function dfHtml(id){const x=DF.get(id);if(!x||!x.prev)return '';const d=x.done,go=jsArg(id),prev=`<a class="lnk" title="${esc(x.prev.subject)}" onclick="openWork(${jsArg(x.prev.id)},'reply')">${dfDay(x.prev.time)}那期</a>`;
  if(x.busy)return `<div class="dfb"><span class="spinner sm"></span><span>${x.busy==='ai'?'AI 正在看变化……':`正在和${dfDay(x.prev.time)}那期比，附件要去邮箱里取的话会慢一点……`}</span></div>`;
  if(x.err)return `<div class="dfb">${ic('info')}<span>没能和上期比：${esc(x.err)}</span><a class="lnk" onclick="dfRun(${go})">再试一次</a></div>`;
  if(!d)return `<div class="dfb">${ic('chart')}<span>这类邮件以前来过，上一封是 ${prev}</span><a class="lnk" onclick="dfRun(${go})">看看有什么变化</a></div>`;
  if(d.same)return `<div class="dfb">${ic('chart')}<span>和 ${prev}比，没有变化</span>${dfAuto(id,x)}</div>`;
  return `<div class="dfb on">${ic('chart')}<div class="dfm"><span>和 ${prev}比：</span>${esc(d.say||d.line)}</div><a class="lnk" onclick="dfOpen(${go})">看明细</a></div>`}
const dfAuto=(id,x)=>x.auto||!x.can?'':`<a class="lnk" onclick="dfKeep(${jsArg(id)})">以后每期都告诉我</a>`;
function dfOpen(id){DF.get(id).open=true;dfBox(id)}
/* 明细放在弹窗里看：邮件页的窗格窄，表格挤不下 */
function dfBox(id){const x=DF.get(id),d=x.done;let m=$('#dfMask');if(!d||d.same||x.err){if(m)m.close();return}
  if(!m){const back=document.activeElement;m=document.createElement('div');m.className='mask on';m.id='dfMask';document.body.appendChild(m);
    m.close=()=>{m.remove();DF.forEach(v=>v.open=false);if(back&&back.isConnected)back.focus()};
    m.onclick=e=>{if(maskHit(e,m)||e.target.closest('[data-x]'))m.close()};m.onkeydown=e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();m.close()}}}
  const old=m.querySelector('.dff'),y=old?old.scrollTop:0;
  m.innerHTML=`<div class="modal" style="width:min(760px,100%)" role="dialog" aria-modal="true" aria-label="和上期比" tabindex="-1"><div class="dfh"><div><h3>和 ${dfDay(d.prev.time)}那期比</h3><small>${esc(d.prev.subject)}</small></div><button class="btn sm" data-x>关闭</button></div>
    ${x.busy?`<div class="dfb" style="margin:0 20px">${'<span class="spinner sm"></span>'}<span>${x.busy==='ai'?'AI 正在看变化……':'正在重新比……'}</span></div>`:d.say?`<div class="dfsay">${esc(d.say)}</div>`:''}${dfFull(id,x)}</div>`;
  m.querySelector('.dff').scrollTop=y;if(!old)m.querySelector('.modal').focus()}
/* 超过几条的先收着，点「还有几条」再展开 */
const dfMore=(l,n)=>l.length<=n?l.join(''):l.slice(0,n).join('')+`<details class="dfd"><summary>还有 ${l.length-n} 条</summary>${l.slice(n).join('')}</details>`;
const dfN=v=>{const a=Math.abs(v);return a.toLocaleString('zh-CN',{maximumFractionDigits:a>=1000||Number.isInteger(a)?0:2})};
const dfUp=([a,b])=>`<b>${b>=a?'+':'−'}${dfN(b-a)}</b>`;
const dfCell=c=>`<li><span class="dfr">${esc(c.row)}</span><span>${esc(c.old||'空')} → <b>${esc(c.new||'空')}</b></span></li>`;
const dfRow=r=>`<li><span class="dfr">${esc(r.name)}</span><span>${r.more.map(([h,v])=>`${esc(h)} ${esc(v)}`).join('，')}</span></li>`;
function dfSheet(s){if(s.differ)return `<div class="dfs"><h4>${esc(s.name)}</h4><p>列和上期对不上，没法比</p></div>`;if(s.same)return '';
  const tot=s.cols.filter(c=>c.total),part=(t,n,l,f)=>n?`<div class="dfp"><h5>${t}<em>${n}</em></h5><ul>${dfMore(l.map(f),5)}</ul>${n>l.length?`<p>只列出前 ${l.length} 条</p>`:''}</div>`:'';
  return `<div class="dfs"><h4>${esc(s.name)}<em>${s.rows[0]===s.rows[1]?`${s.rows[1]} 行`:`${s.rows[0]} → ${s.rows[1]} 行`}</em></h4>
   ${tot.length?`<table class="dft"><tr><th>合计</th><th>上期</th><th>这期</th><th>变化</th></tr>${tot.slice(0,8).map(c=>`<tr><td>${esc(c.name)}</td><td>${dfN(c.total[0])}</td><td>${dfN(c.total[1])}</td><td>${dfUp(c.total)}</td></tr>`).join('')}</table>`:''}
   ${part('新增',s.n_add,s.add,dfRow)}${part('少了',s.n_del,s.del,dfRow)}
   ${s.cols.filter(c=>c.n).slice(0,12).map(c=>part(esc(c.name)+' 改了',c.n,c.cells,dfCell)).join('')}
   ${s.cols_new.length?`<p>多了这几列：${s.cols_new.map(esc).join('、')}</p>`:''}${s.cols_gone.length?`<p>少了这几列：${s.cols_gone.map(esc).join('、')}</p>`:''}
   ${s.unsure?'<p>这张表认不出哪一行对应上期的哪一行，只比了合计</p>':''}${s.over?'<p>表太大，只比了前 20,000 行</p>':''}</div>`}
const dfText=(t,name)=>t&&(t.moved.length||t.add.length||t.del.length)?`<div class="dfs"><h4>${name}</h4><ul>${dfMore(t.moved.map(m=>`<li><span class="dfr">${esc(m.text)}</span><span>${m.moves.length?m.moves.map(([a,b])=>`${esc(a)} → <b>${esc(b)}</b>`).join('，'):`上期写的是：${esc(m.was)}`}</span></li>`),6)}</ul>
   ${t.add.length?`<div class="dfp"><h5>新写的</h5><ul>${dfMore(t.add.map(s=>`<li>${esc(s)}</li>`),4)}</ul></div>`:''}${t.del.length?`<div class="dfp"><h5>不再提的</h5><ul>${dfMore(t.del.map(s=>`<li>${esc(s)}</li>`),4)}</ul></div>`:''}</div>`:'';
function dfFull(id,x){const d=x.done,list=(l,t)=>l&&l.length?`<p>${t}：${l.map(esc).join('、')}</p>`:'';
  return `<div class="dff">${d.files.map(f=>`${f.inside?'':`<div class="dfn">${ic('clip')}${esc(f.name)}</div>`}${f.error?`<p class="bad">这个附件没比成：${esc(f.error)}</p>`:f.doc?dfText(f.doc,'文字'):`${f.sheets.map(dfSheet).join('')||''}${f.sheets.some(s=>s.same)?`<p>没有变化：${f.sheets.filter(s=>s.same).map(s=>esc(s.name)).join('、')}</p>`:''}${list(f.sheets_new,'多了工作表')}${list(f.sheets_gone,'少了工作表')}`}`).join('')}
   ${dfText(d.text,'正文')}${list(d.files_new,'多了附件')}${list(d.files_gone,'少了附件')}</div>
   <div class="dfa">${D.ai_enabled&&!d.say?`<a class="lnk" onclick="dfRun(${jsArg(id)},'ai')">让 AI 说说重点</a>`:''}${dfAuto(id,x)}<a class="lnk" onclick="dfRun(${jsArg(id)},'again')">重新比一次</a></div>`}
async function dfRun(id,how){const x=DF.get(id);if(!x||x.busy)return;const open=x.open;x.busy=how||'run';x.err='';dfDraw(id);
  const r=await post('/api/changes',{id,op:how==='ai'?'ai':'run',again:how==='again'});x.busy='';
  if(!r.ok)x.err=r.error;else if(r.result.none)x.err=r.result.none;
  else{if(how==='ai'&&!r.result.say)toast('AI 这次没有说成，下面的明细是准的',5000);x.done=r.result;x.prev=r.result.prev;x.open=open}
  dfDraw(id)}
async function dfKeep(id){const r=await post('/api/rules',{op:'add',action:'changes',msg_id:id});if(!r.ok)return toast('没设成：'+r.error,5000);
  DF.get(id).auto=true;dfDraw(id);RU=null;toastBack('已设好，下一期到了会自动比，在「消息」里告诉你',async()=>{await post('/api/rules',{op:'update',id:r.result.id,delete:true});DF.get(id).auto=false;dfDraw(id)})}
/* 自动化详情里：这一类最近几期的变化 */
function dfRule(h,x){const l=(h.mails||[]).filter(m=>m.diff&&!m.diff.none).slice(0,3);if(!x||x.sg||!('diff' in ((h.mails||[])[0]||{})))return '';
  return `<div class="ausec"><div class="auhh">和上期比</div>${l.length?l.map(m=>`<div class="dfl" onclick="dfGo(${jsArg(m.id)})"><span class="auhd">${fmtTime(m.time)}</span><span>${m.diff.same?'没有变化':esc(m.diff.line)}</span></div>`).join(''):'<div class="ausub" style="padding:0 18px 10px">下一期到了会自动和上一期比，变化写在这里，也会在「消息」里告诉你</div>'}</div>`}
function dfGo(id){const x=DF.get(id);if(x)x.open=true;else DF.set(id,{want:1});openWork(id,'reply')}
