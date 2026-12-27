/* ---------- 自动化：到点写邮件（定期进展） ----------
   到时间照以前的格式把这一期写好，你看过再发。新建时说一句话，或者点一封以前的照着写；建好以后，右边每一处改了就存。 */
let RG={items:null,found:null,open:false,busy:{},facts:{},pick:null};
const rgBlank=()=>({text:'',form:null,say:'',unsure:'',missing:[],facts:[]});
let RF=null;
const RG_W='一二三四五六日',RG_ID='rg:';
const rgForm=(o={})=>({name:'',every:'week',days:[4],gap:1,day:1,time:'17:00',about:'',ask:'',to:[],cc:[],like:[],box:'',...o});
const rgCur=()=>RU&&String(RU.sel||'').startsWith(RG_ID)&&(RG.items||[]).find(x=>RG_ID+x.id===RU.sel)||null;
function rgLoad(){try{const x=JSON.parse(localStorage.getItem('regDraft')||'null');if(x&&typeof x.text==='string')return {...rgBlank(),...x,form:x.form?rgForm(x.form):null}}catch(e){}return rgBlank()}
function rgKeep(){try{RF.text||RF.form?localStorage.setItem('regDraft',JSON.stringify(RF)):localStorage.removeItem('regDraft')}catch(e){}}
async function rgGet(){const r=await post('/api/regular',{op:'get'});RG.items=r.ok?r.regulars:null;if(RG.items&&RG.items.some(x=>x.want))RG.open=false}
async function rgPost(b,quiet){const r=await post('/api/regular',b);if(!r.ok){RG.why=r.error;if(!quiet)toast(r.error==='not found'?'MindDesk 有更新，重启后才能用':r.error,6000);return null}if(r.regulars)RG.items=r.regulars;return r}
const rgWho=l=>l.sender==='我'||l.mine?'我':l.sender;

/* ---- 上面那张卡片 ---- */
const rgSeg=()=>RG.items?`<div class="seg rgseg" role="group" aria-label="什么时候自动处理"><button type="button" class="${RG.open?'':'on'}" aria-pressed="${!RG.open}" onclick="rgMode(false)">收到邮件时</button><button type="button" class="${RG.open?'on':''}" aria-pressed="${RG.open}" onclick="rgMode(true)">到点写邮件</button></div>`:'';
function rgMode(on){if(RG.open===on)return;const t=RN&&!RN.edit?RN.text:'';RG.open=on;RG.pick=null;if(on){RF=RF||rgLoad();if(!RF.text&&!RF.form&&/每[周天日月两隔]|周报|月报|日报|定期|定时/.test(t))RF.text=t}rnDraw();const e=$('#rg_t')||$('#rn_t');if(e)e.focus({preventScroll:true})}
function rgCard(top){if(!RF)RF=rgLoad();const n=RF,ai=D.ai_enabled;
  top.innerHTML=`<div class="panel runew"><div class="rnh">${ic('spark')}<b>让 AI 替你自动处理邮件</b>${rgSeg()}<span class="sp"></span>${n.form||n.text?'<a class="lnk" onclick="rgClear()">清空</a>':''}</div>
    ${ai?`<textarea id="rg_t" rows="2" maxlength="2000" aria-label="想定期发什么邮件" placeholder="说一句就行。比如：每周日晚上 8 点写项目进展，照小王发的格式，内容从最近的往来邮件里总结" oninput="RF.text=this.value;rgKeep()" onkeydown="if((event.metaKey||event.ctrlKey)&&event.key==='Enter')rgAi()">${esc(n.text)}</textarea>
    <div class="rnb"><button class="btn sm ${RG.pick==='n'?'on':''}" onclick="rgPick('n')">${ic('search')}挑一封以前的照着写</button>${n.form?'':'<a class="lnk" onclick="rgSelf()">自己填</a>'}<span class="sp"></span><button class="btn pri" id="rg_go" onclick="rgAi()">${ic('spark')}${n.form?'让 AI 改':'让 AI 整理'}</button></div>`
    :`<div class="rnoff">到点写邮件要用 AI。<a class="lnk" onclick="goSet('大模型')">去开启</a></div>`}
    <div id="rg_pickn"></div><div id="rg_air"></div><div id="rg_formn"></div></div>`;
  rgAir();if(RG.pick==='n')rgPickDraw('n');else if(ai&&!n.form)rgFound();if(n.form)rgFields('n')}
function rgClear(){const old=JSON.stringify(RF);RF=rgBlank();RG.pick=null;rgKeep();rnDraw();toastBack('已清空',()=>{RF=JSON.parse(old);rgKeep();RG.open=true;rnDraw()})}
function rgSelf(){RF.form=rgForm();rgKeep();rnDraw()}
/* 还没说要写什么：先把邮箱里看起来定期发的列出来，点一下就照着写 */
async function rgFound(){const el=$('#rg_formn');if(!RG.found){const r=await rgPost({op:'found'},true);RG.found=r?r.result:[]}if(!el||!el.isConnected||RF.form||RG.pick)return;const l=RG.found.slice(0,4);
  el.innerHTML=l.length?`<div class="rgf"><small>你邮箱里这几种像是定期发的，点一个就照着写</small>${l.map(x=>`<button type="button" class="rgfi" onclick="rgTake('n',${jsArg(x.id)})"><b>${esc(x.subject)}</b><span>${esc(rgWho(x))}发的 · ${esc(x.habit.words)}前后 · 发过 ${x.n} 期</span></button>`).join('')}</div>`:''}
function rgAir(){const el=$('#rg_air');if(!el)return;const n=RF;if(!n.say&&!n.unsure&&!n.err&&!n.missing.length){el.innerHTML='';return}
  el.innerHTML=`<div class="auai-r">${n.err?`<div class="bad">${esc(n.err)}</div>`:''}${n.say?`<div><b>AI 的理解：</b>${esc(n.say)}</div>`:''}${n.unsure?`<div class="rnw">${esc(n.unsure)}</div>`:''}
    ${n.missing.map((m,i)=>`<div class="rnm"><span>${m.as==='cc'?'抄送':'收件人'}：没认出「<b>${esc(m.name)}</b>」${m.cands.length?'，是哪位？':'，在下面选人，或者写邮箱'}</span>${m.cands.map((c,j)=>`<button class="btn sm" onclick="rgPerson(${i},${j})" title="${esc(c.email)}">${esc(c.name)}${c.title?` <small>${esc(c.title)}</small>`:''}</button>`).join('')}</div>`).join('')}</div>`}
function rgPerson(i,j){const m=RF.missing.splice(i,1)[0],c=m.cands[j],l=RF.form[m.as];if(!l.includes(c.email))l.push(c.email);rgKeep();rgAir();rgFields('n')}
async function rgPlan(text,like,base){const b=$('#rg_go'),h=b&&b.innerHTML,n=RF;if(b)b.disabled=true;$('#rg_air').innerHTML='<div class="auai-r"><div><span class="spinner sm"></span>正在看以前是怎么写的…</div></div>';
  const r=await rgPost({op:'plan',text,like,base},true);if(RF!==n||!$('#rg_air'))return;if(b){b.disabled=false;b.innerHTML=h}
  if(!r){n.err=(RG.why||'没有整理成')+'。再点一次试试，或者自己填';return rgAir()}const x=r.result;Object.assign(n,{form:rgForm(x.form),say:x.say,unsure:x.unsure,missing:x.missing,facts:x.facts,err:''});RG.pick=null;rgKeep();rnDraw()}
function rgAi(){const t=RF.text.trim();if(!t)return $('#rg_t').focus();rgPlan(t,[],RF.form)}
/* ---- 挑以前的邮件 ---- */
function rgPick(w){RG.pick=RG.pick===w?null:w;RG.q='';RG.list=null;if(w==='n')rnDraw();else rgFields(w);if(RG.pick){const q=$('#rg_q');if(q)q.focus({preventScroll:true})}}
let RG_T=0;
function rgPickDraw(w){const el=$('#rg_pick'+w);if(!el)return;if(RG.pick!==w){el.innerHTML='';return}
  if(!$('#rg_q'))el.innerHTML='<div class="rnp"><input id="rg_q" aria-label="搜以前的邮件" placeholder="搜主题、内容、谁发的" oninput="RG.q=this.value;clearTimeout(RG_T);RG_T=setTimeout(rgFind,300)"><div class="rnpt" id="rg_pt"></div><div class="rnpl" id="rg_pl"></div></div>';
  if(!RG.list)return rgFind();const has=id=>rgOf(w).like.some(x=>x.id===id);$('#rg_pt').textContent=RG.q?'自己发的、别人发的都行。挑一封就够，会自动照这个系列最新的一期写':RG.list.length?'这些像是定期发的。没有想要的就搜一下':'搜一下想照着写的那封';
  $('#rg_pl').innerHTML=RG.list.length?RG.list.map(x=>`<div class="rnpi"><div class="rnp1" onclick="refPeek(${jsArg(x.id)})" title="看这封"><div class="rnps"><b>${esc(x.subject)}</b><span>${esc(rgWho(x))}发的 · ${fmtTime(x.time)}</span></div>${x.habit?`<div class="rnpd">${esc(x.habit.words)}前后，发过 ${x.n} 期</div>`:''}</div><button class="btn sm ${has(x.id)?'':'pri'}" onclick="rgTake('${w}',${jsArg(x.id)})">${has(x.id)?'去掉':'照着写'}</button></div>`).join(''):`<div class="auempty" style="padding:16px">${RG.q?'没找到，换个词试试':'还没有'}</div>`}
async function rgFind(){const q=RG.q||'',w=RG.pick;let l;if(q.trim()){const r=await post('/api/rules',{op:'past',q});l=r.ok?r.result:[]}else{if(!RG.found){const r=await rgPost({op:'found'},true);RG.found=r?r.result:[]}l=RG.found}if((RG.q||'')!==q||RG.pick!==w)return;RG.list=l;rgPickDraw(w)}
const rgOf=w=>w==='n'?RF.form||rgForm():(RG.ed||rgCur()||rgForm());
async function rgTake(w,id){const f=rgOf(w),i=f.like.findIndex(x=>x.id===id);
  if(w==='n'&&i<0&&!RF.form)return rgPlan('',[id],null);                         // 第一封：什么时候发、叫什么都按它的规律填好
  if(i>=0)f.like.splice(i,1);else{const x=[...(RG.list||[]),...(RG.found||[])].find(y=>y.id===id);if(f.like.length>=5)return toast('最多照着 5 封写');f.like.push({id,subject:x.subject,sender:rgWho(x),mine:!!x.mine})}
  if(w==='n'){rgKeep();rgFacts('n');rgFields('n');rgPickDraw('n')}else rgSave()}
async function rgFacts(w){const f=rgOf(w),k=f.like.map(x=>x.id).join();if(!k||RG.facts[k])return;const r=await rgPost({op:'facts',ids:f.like.map(x=>x.id)},true);if(!r)return;RG.facts[k]=r.result;const el=$('#rg_know'+w);if(el&&rgOf(w).like.map(x=>x.id).join()===k)el.innerHTML=knowHtml(r.result,[])}

/* ---- 填的那些格子：新建和改已有的用同一套。w：n 新建，e 已有的（改了就存） ---- */
function rgFields(w){const el=$('#rg_form'+w);if(!el)return;const f=rgOf(w),k=f.like.map(x=>x.id).join(),b=boxes().filter(x=>x.on),day=f.every==='month';
  const set=(key,v)=>`rgSet('${w}','${key}',${v})`;
  el.innerHTML=`<div class="rgg">
    <div class="f"><label for="rg_name${w}">叫什么</label><input id="rg_name${w}" maxlength="40" value="${esc(f.name)}" placeholder="比如：项目周报" ${w==='n'?'oninput':'onchange'}="${set('name','this.value')}"></div>
    <div class="f"><label>什么时候写</label><div class="rgw"><select class="sel" aria-label="多久一次" onchange="rgEvery('${w}',this.value)"><option value="1" ${!day&&f.gap!==2?'selected':''}>每周</option><option value="2" ${!day&&f.gap===2?'selected':''}>每两周</option><option value="m" ${day?'selected':''}>每月</option></select>
      ${day?`<select class="sel" aria-label="几号" onchange="${set('day','+this.value')}">${[...Array(28)].map((_,i)=>`<option value="${i+1}" ${f.day===i+1?'selected':''}>${i+1} 日</option>`).join('')}<option value="0" ${!f.day||f.day>28?'selected':''}>最后一天</option></select>`
        :`<span class="rgd" role="group" aria-label="星期几">${[...RG_W].map((d,i)=>`<button type="button" class="${f.days.includes(i)?'on':''}" aria-pressed="${f.days.includes(i)}" aria-label="周${d}" onclick="rgDay('${w}',${i})">${d}</button>`).join('')}</span>`}
      <input type="time" aria-label="几点" value="${esc(f.time)}" onchange="if(this.value)${set('time','this.value')}"></div></div>
    <div class="f"><label>照着谁的写</label><div class="rgl">${f.like.map((x,i)=>`<span class="rnx"><a onclick="refPeek(${jsArg(x.id)})" title="看这封">${esc(rgWho(x))}：${esc(x.subject.slice(0,26))}</a><button onclick="rgUnlike('${w}',${i})" aria-label="去掉这封">×</button></span>`).join('')}<a class="lnk" onclick="rgPick('${w}')">${f.like.length?'换一封':'挑一封以前的'}</a>${w==='e'?'<div id="rg_picke"></div>':''}</div></div>
    <div id="rg_know${w}">${RG.facts[k]||w==='n'&&RF.facts.length?knowHtml(RG.facts[k]||RF.facts,[]):''}</div>
    <div class="f"><label for="rg_about${w}">讲哪些事</label><textarea id="rg_about${w}" rows="2" maxlength="1000" placeholder="比如：官网改版和新品发布的进展，重点看小王、财务发来的。不写就按照着的那几封去找" ${w==='n'?'oninput':'onchange'}="${set('about','this.value')}">${esc(f.about)}</textarea></div>
    <div class="f"><label for="rg_ask${w}">写法要求</label><input id="rg_ask${w}" maxlength="1000" value="${esc(f.ask)}" placeholder="选填。比如：先写结论，控制在一屏以内" ${w==='n'?'oninput':'onchange'}="${set('ask','this.value')}"></div>
    <div class="f"><label>收件人</label><div>${rcpHtml('rg_to'+w)}${f.like.length?`<a class="lnk rgsame" onclick="rgSame('${w}',this)">和照着的那封发给一样的人</a>`:''}</div></div>
    <div class="f"><label>抄送</label>${rcpHtml('rg_cc'+w)}</div>
    ${b.length>1?`<div class="f"><label>发件邮箱</label><select class="sel" onchange="${set('box','this.value')}">${b.map(x=>`<option value="${x.key}" ${x.key===f.box||!f.box&&x.main?'selected':''}>${esc(x.account)}</option>`).join('')}</select></div>`:''}</div>
    ${w==='n'?`<div class="rnb"><span class="mut">到点写好会提醒你，看过再发，不会自己发出去</span><span class="sp"></span><button class="btn" onclick="rgAdd()">保存</button><button class="btn pri" onclick="rgAdd(true)">保存，现在就写一期看看</button></div>`:''}`;
  ['to','cc'].forEach(p=>RCP['rg_'+p+w]={get:()=>rgOf(w)[p],set:l=>{rgEd(w)[p]=l},label:p==='to'?'收件人':'抄送',ph:p==='to'?'输入姓名选人，可以先空着':'不抄送',ext:true,changed:()=>w==='n'?rgKeep():rgSave()});
  mountRecips(el);rgFacts(w);if(RG.pick===w&&w==='e')rgPickDraw(w)}
/* 改已有的：先改在一份副本上，存好了才算 */
function rgEd(w){if(w==='n')return RF.form;if(!RG.ed||RG.ed.id!==(rgCur()||{}).id)RG.ed=JSON.parse(JSON.stringify(rgCur()));return RG.ed}
function rgSet(w,k,v){const f=rgEd(w);if(f[k]===v)return;f[k]=v;w==='n'?rgKeep():rgSave()}
function rgEvery(w,v){const f=rgEd(w);if(v==='m'){f.every='month';f.day=f.day||0}else{f.every='week';f.gap=+v;if(!(f.days||[]).length)f.days=[4]}w==='n'?(rgKeep(),rgFields(w)):rgSave()}
function rgDay(w,i){const f=rgEd(w),has=f.days.includes(i);if(has&&f.days.length===1)return toast('至少选一天');f.days=has?f.days.filter(d=>d!==i):[...f.days,i].sort();w==='n'?(rgKeep(),rgFields(w)):rgSave()}
function rgUnlike(w,i){rgEd(w).like.splice(i,1);w==='n'?(rgKeep(),rgFields(w)):rgSave()}
async function rgSame(w,a){const t=a.textContent;a.textContent='正在读那封的收件人…';const r=await rgPost({op:'same',mail:rgOf(w).like[0].id});a.textContent=t;if(!r)return;const x=r.result,f=rgEd(w),old={to:[...f.to],cc:[...f.cc]};if(!x.to.length&&!x.cc.length)return toast('没读到那封的收件人');
  f.to=[...new Set([...f.to,...x.to])];f.cc=[...new Set([...f.cc,...x.cc])].filter(e=>!f.to.includes(e));if(w==='e')return rgSave();rgKeep();rgFields(w);toastBack(`加了 ${f.to.length+f.cc.length-old.to.length-old.cc.length} 个人`,()=>{Object.assign(f,old);rgKeep();rgFields(w)})}
/* 一处改动存一次，按先后来，每次都能撤销 */
let RG_Q=Promise.resolve();
function rgSave(){const f=JSON.parse(JSON.stringify(RG.ed)),was=JSON.parse(JSON.stringify((RG.items||[]).find(x=>x.id===f.id)));
  RG_Q=RG_Q.then(async()=>{const r=await rgPost({op:'save',id:f.id,form:f});if(!r){RG.ed=null;return rgRedraw()}const x=RG.items.find(y=>y.id===f.id);if(RG.ed&&JSON.stringify(RG.ed)===JSON.stringify(f))RG.ed=null;rgRedraw();
    if(x&&x.send_off&&was.send)return toast('已保存。内容变了，「直接发出」先关了',5000);toastBack('已保存',async()=>{RG.ed=null;if(await rgPost({op:'save',id:was.id,form:was}))rgRedraw()})})}
const rgRedraw=()=>{if(view==='rules'&&RU)rulesDraw(RU)};
async function rgAdd(now){const f=RF.form;if(!rcpDone('rg_ton','rg_ccn'))return;const r=await rgPost({op:'save',form:f});if(!r)return;RF=rgBlank();rgKeep();RG.open=false;RG.pick=null;RU.sel=RG_ID+r.result.id;const t=$('#ruTop');if(t)t.innerHTML='';rulesDraw(RU);
  if(now)rgWrite(r.result.id);else toast('已保存，到点写好会提醒你');const d=$('#auDtl');if(d)d.scrollIntoView({block:'nearest'})}

/* ---- 左边的列表 ---- */
const rgChip=x=>({new:'<span class="chip c-wait">等你看</span>',draft:'<span class="chip c-mode">在草稿箱</span>',sent:'<span class="chip c-ok">已发出</span>',skip:'<span class="chip">不发了</span>'}[x.state]||'');
function rgList(){const l=RG.items||[];if(!l.length)return '';
  return `<div class="panel aulist"><div class="ph"><h2>到点写邮件</h2><span class="n">${l.length}</span></div>${l.map(x=>`<div class="aui ${x.on===false?'off':''} ${RU.sel===RG_ID+x.id?'on':''}" onclick="ruSel('${RG_ID+x.id}')"><div class="aut"><div class="aun"><b>${esc(x.name)}</b>${RG.busy[x.id]?'<span class="chip aij-b">正在写</span>':x.wait?'<span class="chip c-wait">1 期等你看</span>':''}</div>
    <div class="aum"><span>${esc(x.words)}</span><i>›</i><span>${x.to.length?`发给 ${esc(x.to.map(e=>nameOf(e)||e).slice(0,2).join('、'))}${x.to.length>2?` 等 ${x.to.length} 人`:''}`:'写好给你看'}</span></div>
    <small>${x.on===false?'已暂停':x.next?`下次 ${fmtTime(x.next)}`:''}</small></div>
    <label class="sw" onclick="event.stopPropagation()" title="${x.on!==false?'暂停':'打开'}"><input type="checkbox" ${x.on!==false?'checked':''} aria-label="开关「${esc(x.name)}」" onchange="rgSwitch('${x.id}',this.checked)"><i></i></label></div>`).join('')}</div>`}
async function rgSwitch(id,on){if(await rgPost({op:'switch',id,on}))toast(on?'已打开':'已暂停');rgRedraw()}
async function rgDel(id){const x=RG.items.find(y=>y.id===id),r=await rgPost({op:'delete',id});if(!r)return;RU.sel=null;RG.ed=null;rgRedraw();toastBack(`已删除「${x.name.slice(0,20)}」`,async()=>{const b=await rgPost({op:'restore',undo:r.result.undo});if(b){RU.sel=RG_ID+id;rgRedraw()}},12000)}

/* ---- 右边的详情 ---- */
function rgDetail(){const x=rgCur(),r0=x.runs[0],busy=RG.busy[x.id],old=x.runs.slice(1);
  const from=r=>r.from.length||r.notes.length?`<details class="rgfr"><summary>用了${[r.from.length?` ${r.from.length} 封邮件`:'',r.notes.length?` ${r.notes.length} 条你记的`:''].filter(Boolean).join('、')}</summary>${r.from.map(m=>`<a class="lnk" onclick="refPeek(${jsArg(m.id)})">${esc(m.who)} ${fmtTime(m.time)}《${esc(m.subject)}》</a>`).join('')}</details>`:'<span class="mut">这段时间没找到相关的往来</span>';
  const warn=r=>[...r.gaps.map(g=>`待确认：${g}`),...(r.check.length?[`这几个数字资料里没找到，请核对：${r.check.join('、')}`]:[])];
  const sent=x.runs.some(r=>r.state==='sent'),why=!x.to.length?'先填收件人才能用':!sent?'先自己看过、发出一期，再打开':'';
  return `<div class="hd"><div class="aut"><b>${esc(x.name)}</b><span class="rgwhen">${esc(x.words)}${x.on===false?' · 已暂停':x.next?` · 下次 ${fmtTime(x.next)}`:''}</span></div><button class="btn sm auhdb del" onclick="rgDel('${x.id}')">删除</button></div>
   <div class="rgb">
   ${x.err?`<div class="warn">上次到点没写成：${esc(x.err.text)}</div>`:''}
   ${busy?`<div class="rgr"><div class="rgr1"><span class="spinner sm"></span><b>正在写这一期</b></div><div class="mut">先看以前的格式，再翻这段时间的邮件，大约一两分钟。可以先去忙别的，写好会告诉你</div></div>`
     :r0?`<div class="rgr ${r0.state==='new'?'hot':''}"><div class="rgr1"><b>${esc(r0.subject)}</b>${rgChip(r0)}</div><p>${esc(r0.gist)}…</p>${warn(r0).map(t=>`<div class="rnw">${esc(t)}</div>`).join('')}<div class="rgr2">${from(r0)}<span class="sp"></span><small>${fmtTime(r0.time)} 写的</small></div>
       <div class="rgr3"><button class="btn sm ${r0.state==='new'?'pri':''}" onclick="rgOpen('${x.id}','${r0.id}')">${r0.state==='new'?'打开看看，改好再发':r0.state==='draft'?'去草稿箱看':'看这一期'}</button>${r0.state==='new'?`<button class="btn sm" onclick="rgSkip('${x.id}','${r0.id}')">这期不发了</button>`:r0.state==='skip'?`<button class="btn sm" onclick="rgSkip('${x.id}','${r0.id}',false)">恢复</button>`:''}<button class="btn sm" onclick="rgWrite('${x.id}')">${r0.state==='new'?'重新写一版':'现在写下一期'}</button></div></div>`
     :`<div class="rgr"><div class="mut">还没写过。到点会自动写，也可以现在就写一期看看</div><div class="rgr3"><button class="btn sm pri" onclick="rgWrite('${x.id}')">现在写一期</button></div></div>`}
   <div class="rgn"><b>随手记</b><small>想到什么记一句，下一期会写进去。跟 AI 助理说「记到进展里」也行</small>
     <div class="rgni"><input id="rg_note" maxlength="2000" aria-label="随手记一句" placeholder="比如：样机今天到了，下周二开始测" onkeydown="if(event.key==='Enter'&&!event.isComposing)rgNote('${x.id}')"><button class="btn sm" onclick="rgNote('${x.id}')">记下</button></div>
     ${x.notes.map(n=>`<div class="rgnl"><span>${esc(n.text)}</span><small>${fmtTime(n.time)}</small><button onclick="rgNoteDel('${x.id}','${n.id}')" aria-label="删掉这条">×</button></div>`).join('')}</div>
   <details class="rgset" ${RG.shut?'':'open'} ontoggle="RG.shut=!this.open"><summary><b>怎么写、发给谁</b><small>改了就存</small></summary>${D.ai_enabled?`<div class="rutpla"><input id="rg_ai" maxlength="500" aria-label="跟 AI 说怎么改" placeholder="跟 AI 说怎么改，比如：改到周五下午 5 点，再抄送小李" onkeydown="if(event.key==='Enter'&&!event.isComposing)rgAiEdit()"><button type="button" class="btn sm" id="rg_aib" onclick="rgAiEdit()">${ic('spark')}让 AI 改</button></div>`:''}<div id="rg_forme"></div></details>
   <label class="ausend ${x.send?'on':''}"><span class="sw"><input type="checkbox" ${x.send?'checked':''} ${why&&!x.send?'disabled':''} aria-label="写好直接发出" onchange="rgSendOn('${x.id}',this)"><i></i></span><span><b>写好直接发出</b><small>${x.send?'已打开。有【待补】、数字对不上或没有新内容时不发，等你看':why||(x.send_off?'你改过内容，已经关掉':'现在写好先给你看。打开后到点直接发给上面的收件人')}</small></span></label>
   ${old.length?`<div class="ausec"><div class="auhh">以前写的<em>${old.length}</em></div>${old.map(r=>`<div class="rgo" onclick="rgOpen('${x.id}','${r.id}')"><b>${esc(r.subject)}</b><small>${fmtTime(r.time)}</small>${rgChip(r)}</div>`).join('')}</div>`:''}
   </div>`}
async function rgNote(id){const i=$('#rg_note'),t=i.value.trim();if(!t)return i.focus();i.disabled=true;const r=await rgPost({op:'note',id,text:t});i.disabled=false;if(!r)return i.focus();i.value='';ruPaint();const j=$('#rg_note');if(j)j.focus({preventScroll:true})}
async function rgNoteDel(id,note){const r=await rgPost({op:'note_del',id,note});if(!r)return;ruPaint();toastBack('已删掉',async()=>{if(await rgPost({op:'note_back',id,note:r.result.note}))ruPaint()})}
async function rgAiEdit(){const x=rgCur(),i=$('#rg_ai'),t=i.value.trim(),b=$('#rg_aib');if(!t)return i.focus();b.disabled=true;b.innerHTML='<span class="spinner sm"></span>正在改…';const r=await rgPost({op:'plan',text:t,base:{...x,runs:undefined,notes:undefined}});
  if(!r||!rgCur()||rgCur().id!==x.id){if($('#rg_aib')){$('#rg_aib').disabled=false;$('#rg_aib').innerHTML=ic('spark')+'让 AI 改'}return}const y=r.result;RG.ed={...x,...y.form,id:x.id};
  if(y.missing.length)toast(`没认出：${y.missing.map(m=>m.name).join('、')}，在收件人里选一下`,6000);rgSave()}
/* 写一期：要一两分钟，切走也会继续，写好了提醒 */
async function rgWrite(id,say=''){if(RG.busy[id])return;const x=RG.items.find(y=>y.id===id);if(!x)return;if(!D.ai_enabled)return toast('到点写邮件要先开启 AI');RG.busy[id]=1;rgRedraw();const key='rg:'+id;aiStart(key,x.name,()=>rgShow(id));
  const r=await rgPost({op:'write',id,say},true);delete RG.busy[id];const here=view==='rules'&&RU&&RU.sel===RG_ID+id;aiEnd(key,!!r,here);if(!r){const e=await post('/api/regular',{op:'get'});if(e.ok)RG.items=e.regulars}
  if(here&&!r)toast('没有写成：'+(RG.why||'再试一次'),6000);rgRedraw()}
function rgShow(id){RG.want=RG_ID+id;NAV=[];if(view==='rules'){RU.sel=RG.want;RG.want=null;rgRedraw()}else go('rules')}
/* 打开一期：没发的到「写邮件」里改和发，和平时写邮件一样；没写完的另一封不会丢 */
async function rgOpen(id,run){const x=RG.items&&RG.items.find(y=>y.id===id),r=await rgPost({op:'run',id,run});if(!r)return;const d=r.result;if(d.state==='draft'&&d.draft){BOXSEL=d.draft;await mbox('drafts');return boxOpen(d.draft)}
  if(d.state!=='new'){const m=$('#pvMask');m.classList.add('on');$('#pvModal').innerHTML=`<div class="mh"><h3>${esc(d.subject)}</h3><button class="x" onclick="$('#pvMask').classList.remove('on')">×</button></div><div class="refb"><div class="mprev rte">${rtHtml(d.body,d.look)}</div></div>`;return}
  if(NM)nmFlush();const e=await post('/api/edit/get',{key:'new:reg:'+run}),s=e.ok&&e.result&&e.result.data;await loadDir();await loadPeople();
  NM=s&&s.regular&&s.regular.time===d.time?Object.assign(nmBlank(),s,{busy:false,aiBusy:false,hist:histFix(s.hist)}):Object.assign(nmBlank(),{to:d.to,cc:d.cc,subject:d.subject,body:d.body,look:d.look,box:d.box,track:false,
    regular:{id,run,time:d.time,name:x?x.name:'',from:d.from,since:d.since},hist:[{role:'assistant',content:[(d.say||'这一期写好了')+'。可以直接改，也可以告诉我怎么改。',...d.gaps.map(g=>'待确认：'+g),...(d.check.length?['这几个数字资料里没找到，请核对：'+d.check.join('、')]:[])].join('\n')}]});
  await openNewMail(NM)}
/* 「写邮件」里正在改的是定期进展的一期：写明用了哪些资料，能恢复成刚写好的样子 */
const rgBar=g=>`<div class="rgbar"><div><b>${esc(g.name)}</b>　${(g.from||[]).length?`<details class="rgfr"><summary>用了 ${g.from.length} 封邮件</summary>${g.from.map(m=>`<a class="lnk" onclick="refPeek(${jsArg(m.id)})">${esc(m.who)} ${fmtTime(m.time)}《${esc(m.subject)}》</a>`).join('')}</details>`:''}</div><a class="lnk" onclick="rgShow('${g.id}')">回到这条自动化</a></div>`;
async function rgReset(){const g=NM.regular,old=nmSnap();await post('/api/edit/put',{key:nmKey(),data:null});NM=null;await rgOpen(g.id,g.run);toastBack('已恢复成刚写好的样子',()=>{NM=Object.assign(nmBlank(),old);renderNewMail();nmSaveSoon()})}
async function rgSkip(id,run,on=true){if(!await rgPost({op:'skip',id,run,on}))return;rgRedraw();on?toastBack('这期不发了，下一期照常写',()=>rgSkip(id,run,false)):toast('已恢复')}
async function rgSendOn(id,el){const on=el.checked;el.checked=!on;if(!on){if(await rgPost({op:'send',id,on:false}))toast('已关闭，以后写好先给你看');return rgRedraw()}
  if(!await ruAllow())return;if(await rgPost({op:'send',id,on:true}))toastBack('已打开，下一期写好直接发出',async()=>{await rgPost({op:'send',id,on:false});rgRedraw()});rgRedraw()}
