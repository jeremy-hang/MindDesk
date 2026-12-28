const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
/* 把任意文本安全地放进 onclick 等属性里的 JS 参数：JSON 编码后再做 HTML 转义，引号无法截断 */
const jsArg=v=>esc(JSON.stringify(v==null?null:String(v)));
const ic=(n,cls='i')=>`<svg class="${cls}"><use href="#i-${n}"/></svg>`;
const WD='日一二三四五六';
let D=null,CFG=null,MAILS=null,view='home',q='',mailFilter='all',mailStat='unhandled',mailDays=30,mailMerge=true;
try{mailDays=+localStorage.getItem('mailDays')||30;mailMerge=localStorage.getItem('mailMerge')!=='0'}catch(e){}
try{view=localStorage.getItem('view')||'home';if(view==='work')view='home';if(view==='faq')view='about';if(view==='done'){view='todos';TF='done'}}catch(e){}
/* 网址带上当前页（#todos、#agenda…）：刷新还在这一页，也能收藏或直接打开某一页 */
const TOPV=['home','todos','agenda','mail','contacts','kb','summary','rules','about','settings'];
const IS_MAC=/Mac|iPhone|iPad/.test(navigator.platform||navigator.userAgent),KEY=IS_MAC?'⌘':'Ctrl';
/* 看板插件（plugins/ 文件夹，见 mailbot/plugins.py）登记在 PLUG[类型]；没装就是空的 */
if(typeof PLUG==='undefined')window.PLUG={};
if(!IS_MAC)document.addEventListener('DOMContentLoaded',()=>{const k=document.getElementById('omk');if(k)k.textContent='Ctrl K'});
const plugOf=b=>b&&PLUG[b.type],isPlug=v=>!!PLUG[v];
/* 数据与应用：使用者自己添加的，每个启用的看板是一页，页面叫 b-编号；插件看板的页面用它的类型名 */
const isBoard=v=>/^b-[0-9a-f]+$/.test(v||'')||isPlug(v);
const boardList=()=>((D||{}).boards||[]).filter(b=>/^(metrics|table|sync|web)$/.test(b.type)||plugOf(b));
const boardView=b=>plugOf(b)?b.type:'b-'+b.id;
const boardOf=v=>boardList().find(b=>boardView(b)===v);
const vurl=v=>TOPV.includes(v)||isBoard(v)?location.pathname+'#'+v:location.pathname;
{const h=location.hash.slice(1);if(TOPV.includes(h)||isBoard(h))view=h}
try{history.replaceState({v:view},'',vurl(view))}catch(e){}

/* 侧栏和首页指标卡用同一套名称（LABEL），分组顺序也一致：截止预警 → 全部待办（按类型）→ 跟进 */
const LABEL={all:'待办',alert:'截止预警',over:'已逾期',today:'今天到期',soon:'即将到期',later:'以后 / 无截止',todo:'需要我处理',forward:'需要转发',approve:'审批提醒',suspected:'可能已办完',waits:'跟进',done:'已完成',stale:'放了 7 天+'};
const VIEWS=[
 {id:'home',name:'工作台',icon:'home'},
 {id:'todos:all',name:'待办',icon:'list',hot:true},
 {id:'agenda',name:'日程',icon:'cal'},
 {id:'mail',name:'邮件',icon:'inbox'},
 {id:'notices',name:'消息',icon:'bell'},
 {sep:1},
 {id:'contacts',name:'联系人',icon:'users'},
 {id:'kb',name:'资料',icon:'folder'},{id:'summary',name:'报告',icon:'text'},{id:'rules',name:'自动化',icon:'zap'},{boards:1},
 {sep:1},
 {id:'about',name:'关于',icon:'info'},
 {id:'settings',name:'设置',icon:'gear'},
];
const TITLES={agenda:'日程',alerts:LABEL.alert,forwards:LABEL.forward,waits:LABEL.waits,compose:'写邮件',todos:LABEL.all,mine:LABEL.todo,approves:LABEL.approve,suspected:LABEL.suspected,done:LABEL.done};

/* 页面自己出错时说出来，不能让人点了没反应 */
for(const k of ['error','unhandledrejection'])addEventListener(k,e=>{const x=e.reason||e.error;if((x instanceof TypeError||x instanceof ReferenceError||x instanceof RangeError)&&!/fetch|network|load failed/i.test(x.message))toast('这一步没有成功，页面出错了。刷新后再试一次',6000)});
function toast(m,ms=3500){if(FP_BG)return;const t=$('#toast');t.textContent=m;t.classList.remove('act');t.classList.add('show');clearTimeout(t._h);t._h=setTimeout(()=>t.classList.remove('show'),ms)}
/* 改完就自动保存：联系人和设置共用。run() 存一次，返回 true / false；show(状态) 负责显示：saving、ok、bad。
   存的过程中又改了，存完接着存；没存上的留着，过 10 秒再试 */
const SAVERS=[];
function autoSaver(run,show){let t=0,p=null;const S={dirty:false,
  touch(ms=400){S.dirty=true;clearTimeout(t);t=setTimeout(S.flush,ms)},
  async flush(){clearTimeout(t);while(p)await p;if(!S.dirty)return true;S.dirty=false;show('saving');
    p=(async()=>{try{return await run()}catch(e){console.error(e);return false}})();const ok=await p;p=null;
    if(!ok){S.dirty=true;clearTimeout(t);t=setTimeout(S.flush,10000)}show(ok?'ok':'bad');return ok&&S.dirty?S.flush():ok},
  get busy(){return !!p}};SAVERS.push(S);return S}
/* 离开、重启、刷新之前：先把手上的存完。正在输入的那一格要先离开它才算改完 */
async function saveAll(){const a=document.activeElement;if(a&&a!==document.body&&a.blur)a.blur();let ok=true;for(const s of SAVERS)ok=await s.flush()&&ok;return ok}
addEventListener('beforeunload',e=>{const a=document.activeElement;if(a&&/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)&&a.closest('#v-contacts,#v-settings'))a.blur();
  if(SAVERS.some(s=>s.dirty||s.busy)){SAVERS.forEach(s=>s.flush());e.preventDefault();e.returnValue=''}});
/* 改错了可以撤回：只在这个页面里还原 */
function toastBack(m,fn,ms=6000){toastGo(m,fn,ms,'撤销')}
/* 带「撤销」的提示：完成、批量完成之后 6 秒内可以撤回 */
function toastUndo(m,undo,ms=6000){const t=$('#toast');t.innerHTML=`<span>${esc(m)}</span><button class="tu">撤销</button>`;t.classList.add('show','act');clearTimeout(t._h);
  t.querySelector('.tu').onclick=async()=>{clearTimeout(t._h);t.classList.remove('show','act');const r=await post('/api/todo/undo',{undo});
    if(!r.ok)return toast('没撤销成功：'+(r.error||''),5000);toast(r.n?`已撤销（恢复 ${r.n} 项）`:'已撤销');DONE=null;await loadMails();load()};
  t._h=setTimeout(()=>t.classList.remove('show','act'),ms)}
/* ---------- AI 在后台写 ----------
   切到别的邮件、别的页面，AI 继续写，写好放回原来那封；几封可以同时写。
   1. 所有 AI 请求都走 post → aiQueue：最多同时 4 个。浏览器对同一个地址只给 6 条连接，全被 AI 占住的话，点哪里都没反应
   2. 每件活用 aiStart / aiEnd 登记：左下角显示进度，写好了提醒，点一下就回去
   3. 写的时候一律拿住「那一封」自己的数据（cp、nm、fpIn），不能用「当前打开的这一封」，不然会写丢或者写错人 */
const AI_API=/^\/api\/(assistant|plan|compose\/turn|newmail\/(turn|ai_bodies)|forward\/(chat|plan|ai_body|ai_map)|box\/refine|boards\/suggest|scene\/(suggest|templates)|report\/write|kb\/ask|summary(\/week)?|tips\/line|meeting\/(prep|extract|followup)|todo\/manual\/extract)$/;
const AIQ=[];let AIN=0;
function aiQueue(p,b){const body=JSON.parse(JSON.stringify(b||{}));   // 排队时内容可能又被改动，先定下来
  return new Promise(res=>{AIQ.push({p,body,res});aiPump()})}
function aiPump(){while(AIN<4&&AIQ.length){let k=AIQ.findIndex(x=>x.p!=='/api/plan');if(k<0)k=0;   // 自动给的建议排在你让它写的后面
    const x=AIQ.splice(k,1)[0];AIN++;postNow(x.p,x.body).then(x.res).finally(()=>{AIN--;aiPump()})}}
const AIJ=new Map();   // 正在写 / 写好还没看的：key → {title,open,st,n,quiet}
function aiStart(key,title,open,quiet){const o=AIJ.get(key);
  if(o&&o.st==='busy'){o.n++;o.quiet=o.quiet&&quiet}else AIJ.set(key,{title:title||'（无主题）',open,st:'busy',n:1,quiet:!!quiet});aiJobsDraw()}
/* seen：写完时你正看着这一封，就不用再提醒 */
function aiEnd(key,ok,seen){const o=AIJ.get(key);if(!o||o.st!=='busy')return;if(!ok)o.bad=true;if(--o.n>0)return;
  if(seen||o.quiet)AIJ.delete(key);else{o.st=o.bad?'bad':'ok';toastGo(o.bad?`《${o.title}》没写成，点开看原因`:`《${o.title}》写好了`,()=>aiOpen(key))}aiJobsDraw()}
function aiSeen(key){const o=AIJ.get(key);if(o&&o.st!=='busy'){AIJ.delete(key);aiJobsDraw()}}
function aiOpen(key){const o=AIJ.get(key);if(!o)return;aiSeen(key);const m=$('#aiJobPop');if(m)m.remove();o.open()}
const aiMailSt=mid=>{const a=[AIJ.get('cp:'+mid),AIJ.get('fp:'+mid)].filter(x=>x&&!(x.quiet&&x.st==='busy'));return (a.find(x=>x.st==='busy')||a[0]||{}).st||''};
const aiTag=st=>st==='busy'?'<span class="chip aij-b">AI 正在写</span>':st==='ok'?'<span class="chip aij-k">AI 写好了</span>':st==='bad'?'<span class="chip aij-x">没写成</span>':'';
function aiJobsDraw(){const b=$('#aiJobs');if(!b)return;const l=[...AIJ.values()],n=l.filter(x=>x.st==='busy').length,k=l.length-n;
  b.style.display=l.length?'':'none';b.title=b.dataset.tip=[n?`AI 正在写 ${n} 件`:'',k?`${k} 件写好了`:''].filter(Boolean).join('，');
  b.innerHTML=`<span class="ico">${n?'<span class="spinner sm"></span>':ic('check')}</span><span class="tx"><b>${n?`AI 在写 ${n} 件`:`写好 ${k} 件`}</b>${n&&k?`<small>写好 ${k} 件</small>`:`<small>${n?'可以忙别的':'点开查看'}</small>`}</span><em>${l.length}</em>`;
  const pop=$('#aiJobPop');if(pop){if(l.length)pop.innerHTML=aiPopHtml();else pop.remove()}
  if(view==='work')renderWorkList()}
const aiPopHtml=()=>[...AIJ].map(([k,o])=>`<a onclick="aiOpen(${jsArg(k)})">${aiTag(o.st)}<span>${esc(o.title)}</span></a>`).join('');
function aiJobsPop(b){const old=$('#aiJobPop');if(old)return old.remove();if(AIJ.size===1)return aiOpen([...AIJ.keys()][0]);
  const d=document.createElement('div');d.id='aiJobPop';d.className='aipop';d.innerHTML=aiPopHtml();document.body.appendChild(d);
  const q=b.getBoundingClientRect();d.style.left=Math.max(8,Math.min(q.left,innerWidth-d.offsetWidth-8))+'px';d.style.top=(q.top-d.offsetHeight-8>8?q.top-d.offsetHeight-8:q.bottom+8)+'px';
  setTimeout(()=>document.addEventListener('click',e=>{if(!d.contains(e.target))d.remove()},{once:true}),0)}
addEventListener('beforeunload',e=>{if([...AIJ.values()].some(o=>o.st==='busy'&&!o.quiet)){e.preventDefault();e.returnValue=''}});   // 关掉或刷新页面会中断，先问一声
/* 上次写到一半页面就关了：对话停在你说的那句，补一句说明，免得以为还在写 */
const histFix=h=>{h=h||[];if(h.length&&h[h.length-1].role==='user')h.push({role:'assistant',content:'上次还没写完，页面就关掉或刷新了。把要求再发一遍就行。'});return h};

/* ---------- 操作后停在原处 ----------
   列表重画、换成「正在读取」时页面会突然变短，浏览器就跳回顶部。这里统一兜住：没有换页，就回到原来的位置。
   真要回顶部只能用 toTop()，不要直接 window.scrollTo */
let PY=0;
function toTop(){PY=0;const m=$('main');if(m)m.style.minHeight='';window.scrollTo({top:0})}
function keepPage(){const m=$('main');if(!m||!PY)return;const need=PY+innerHeight,d=document.documentElement;
  if(scrollY<PY&&scrollY+innerHeight>=d.scrollHeight-2){m.style.minHeight=need-m.getBoundingClientRect().top-scrollY+'px';window.scrollTo(0,PY)}
  if(m.style.minHeight&&!m.querySelector('.view.on .wbwait')){m.style.minHeight='';if(scrollY<PY)window.scrollTo(0,PY)}}   // 内容回来了就不用再撑着；确实变短了就停在最底下
addEventListener('scroll',()=>{PY=scrollY},{passive:true});
new MutationObserver(keepPage).observe($('main'),{childList:true,subtree:true});
/* 同一页整个重画：眼前这几行还停在眼前。重画时整页会先藏一下，浏览器那一刻就跳回顶部了，所以要自己记着。
   认的是眼前几行挪了多少，按挪得最少的那一行对齐：办完一条，上面的不动、下面的补上来；上面的提示条收起来、来了新的，眼前也不晃 */
function stay(fn){const y=scrollY;if(!y)return fn();
  const sel='.view.on [data-id]',at=()=>{const o=new Map();document.querySelectorAll(sel).forEach(e=>{if(!o.has(e.dataset.id))o.set(e.dataset.id,e)});return o};
  const was=[];for(const [id,e] of at()){const r=e.getBoundingClientRect();if(r.height&&r.top>=0&&r.top<innerHeight)was.push([id,r.top]);if(was.length>7)break}
  fn();if(document.body.dataset.view!==view)return;
  const now=was.length?at():null;if(scrollY!==y)window.scrollTo(0,y);
  const d=was.map(([id,t])=>now.get(id)&&Math.round(now.get(id).getBoundingClientRect().top-t)).filter(x=>typeof x==='number').sort((a,b)=>Math.abs(a)-Math.abs(b))[0];
  if(d&&Math.abs(d)<innerHeight)window.scrollBy(0,d);PY=scrollY}
/* 整块重画前后，里面各个小滚动区也停在原处 */
function keepInner(fn){const read=()=>{const v=document.querySelector('.view.on'),n={},o=new Map();if(v)v.querySelectorAll('*').forEach(e=>{const c=e.id||e.classList[0];if(!c)return;const k=v.id+'|'+c+'|'+(n[c]=(n[c]||0)+1);o.set(k,e)});return o};
  const top={};read().forEach((e,k)=>{if(e.scrollTop)top[k]=e.scrollTop});fn();
  if(Object.keys(top).length)read().forEach((e,k)=>{if(top[k]&&!e.scrollTop)e.scrollTop=top[k]})}
/* 重画时，正在输入框里打的下一句话不能丢 */
const ASKS=['cp_ask','fw_ask','nm_ask','bx_ask'];
function keepAsk(fn){const a=ASKS.map(k=>$('#'+k)).filter(e=>e&&(e.value||e===document.activeElement)).map(e=>[e.id,e.value,e===document.activeElement,e.selectionStart]);fn();
  a.forEach(([id,v,f,p])=>{const e=$('#'+id);if(!e)return;if(v&&!e.value)e.value=v;dinFit(e);if(f){e.focus({preventScroll:true});try{e.setSelectionRange(p,p)}catch(x){}}})}
const askClear=id=>{const e=$('#'+id);if(e){e.value='';dinFit(e)}};
/* 读取中：已经有内容就先留着，读好了直接换，不闪成空白 */
function waiting(box,key,text){if(box.dataset.k===key&&box.innerHTML.trim())return;box.dataset.k=key;box.innerHTML=`<div class="wbwait"><div class="spinner"></div>${text||''}</div>`}

/* 带「查看」的提示 */
function toastGo(m,fn,ms=8000,label='查看'){const t=$('#toast');t.innerHTML=`<span>${esc(m)}</span><button class="tu">${label}</button>`;t.classList.add('show','act');clearTimeout(t._h);
  const off=()=>{clearTimeout(t._h);t.classList.remove('show','act')};t.querySelector('.tu').onclick=()=>{off();fn()};t._h=setTimeout(off,ms)}
/* 所有请求统一兜底：服务重启 / 断开时返回 ok:false，按钮不会一直卡在「处理中」 */
/* 设置、联系人自动保存没存上：为什么 */
let SAVE_WHY='';const SAVE_NO=()=>SAVE_WHY?'（'+SAVE_WHY.replace(/[。；]+$/,'')+'）':'';
const OFFLINE='连不上 MindDesk 的后台程序，可能正在重启。等几秒再试，还不行就重新打开 MindDesk';
async function post(p,b){return AI_API.test(p)?aiQueue(p,b):postNow(p,b)}
async function postNow(p,b){try{const r=await fetch(p,{method:'POST',headers:{'X-Mailbot':'1','Content-Type':'application/json'},body:JSON.stringify(b||{})});
  const j=await r.json();if(r.status>=400&&j.ok===undefined)return {ok:false,error:j.error||('出错了（'+r.status+'）')};if(j.ok===false&&!j.error)j.error='程序没有说明原因，请到「关于」里反馈（'+p+'）';return j}catch(e){return {ok:false,error:OFFLINE}}}
async function getJ(u){try{const r=await fetch(u);const j=await r.json();return r.ok?j:null}catch(e){return null}}
/* 防重复点击：同一类操作（存草稿 / 发送 / 生成转发）进行中时，再点或按 ⌘↵ 都不会重复执行 */
const BUSY={};
function once(key,fn){return async(...a)=>{if(BUSY[key]){toast('正在处理上一次操作，请稍等…',1800);return false}BUSY[key]=true;try{return await fn(...a)}finally{BUSY[key]=false}}}
const createForward=once('fwd',(...a)=>_createForward(...a)),sendDrafts=once('send',(...a)=>_sendDrafts(...a)),
  cpSave=once('cp',(...a)=>_cpSave(...a)),cpSendMail=once('cp',(...a)=>_cpSendMail(...a)),
  nmSave=once('nm',(...a)=>_nmSave(...a)),nmSend=once('nm',(...a)=>_nmSend(...a));
/* 演示模式：一直标着，免得把虚构邮件当真 */
function demoBar(){if(D.mail_kind!=='demo'||$('#demoBar'))return;const b=document.createElement('div');b.id='demoBar';b.className='demobar';b.textContent='演示：邮件都是虚构的，不会真的发出去';document.body.appendChild(b)}
function setOffline(on){let b=$('#offline');if(!on){if(b)b.remove();return}
  if(!b){b=document.createElement('div');b.id='offline';b.className='offline';document.body.appendChild(b)}
  b.innerHTML=`${ic('refresh')}<span>${OFFLINE}</span><button class="btn sm" onclick="load()">重试</button>`}
const pad=n=>String(n).padStart(2,'0');
function fmtTime(s){if(!s)return'';const d=new Date(s),n=new Date();const same=d.toDateString()===n.toDateString();
  const y=new Date(n);y.setDate(n.getDate()-1);const hm=`${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if(same)return '今天 '+hm; if(d.toDateString()===y.toDateString())return '昨天 '+hm; return `${d.getMonth()+1}月${d.getDate()}日 ${hm}`}
const COLORS=['#4f46e5','#0369a1','#0f766e','#b45309','#c9282e','#6d28d9','#be185d','#15803d','#475569'];   // 头像底色：都保证白字对比度 ≥4.5
/* 姓名解析统一一处（和后端 contacts.parse_name 同一规则）：括号里的中文名优先，再去掉「-部门」之类的后缀 */
function cnName(n){n=n||'';const m=n.match(/[（(]([一-龥]{2,4})[)）]/);return m?m[1]:n.replace(/\s*[-—].*$/,'').trim()}
function av(name){const n=cnName(name)||'?';const m=n.match(/[一-龥]{2,4}/);
  const disp=m?m[0]:n;const ch=/[一-龥]/.test(disp)?disp.slice(-2):disp.slice(0,1).toUpperCase();
  let h=0;for(const c of disp)h=(h*31+c.charCodeAt(0))>>>0;return `<span class="av${ch.length>1?' two':''}" style="background:${COLORS[h%COLORS.length]}"><i data-s="${esc(ch.slice(-1))}">${esc(ch)}</i></span>`}
const shortName=n=>cnName(n).slice(0,16);

/* 刷新数据。工作台 / 写邮件页只刷新侧栏和列表，不重建正在编辑的区域（否则输入框、光标、输入法会被打断） */
let LOAD_SIG='',LOAD_T=0;
/* 页面代码更新后（改了 app.js / app.css / index.html），提示刷新一下，免得还在用旧页面 */
let UI_VER=null;
function uiVerCheck(v){if(!v)return;if(UI_VER===null){UI_VER=v;return}if(v===UI_VER||$('#uiUpd'))return;
  const b=document.createElement('div');b.id='uiUpd';b.className='uiupd';
  b.innerHTML=`${ic('refresh')}<span>页面有更新，刷新后才能用上</span><button class="btn sm pri" onclick="saveAll().then(()=>location.reload())">刷新</button><b onclick="this.parentElement.remove()" title="稍后">×</b>`;
  document.body.appendChild(b)}
/* 后台代码更新过但还没重启：页面是新的、后台是旧的，功能会对不上，要提醒并能一键重启 */
function staleCheck(d){const old=d.stale===undefined,b0=$('#bkUpd');if(d.stale===false){if(b0&&!b0.dataset.busy)b0.remove();return}
  if(b0||$('#uiUpd'))return;const b=document.createElement('div');b.id='bkUpd';b.className='uiupd';
  b.innerHTML=old?`${ic('refresh')}<span>后台还是旧版本，新功能用不了。请双击「启动MindDesk」重启，再刷新页面</span><b onclick="this.parentElement.remove()" title="稍后">×</b>`
    :`${ic('refresh')}<span>MindDesk 有更新，重启后生效</span><button class="btn sm pri" onclick="restartBk(this)">重启</button>`;
  document.body.appendChild(b)}
/* 设置里的「重启」：用同一条提示显示进度，好了自动刷新页面 */
function restartNow(){let b=$('#bkUpd');if(b&&b.dataset.busy)return;if(b)b.remove();b=document.createElement('div');b.id='bkUpd';b.className='uiupd';
  b.innerHTML=`${ic('refresh')}<span>重启 MindDesk</span><button class="btn sm pri" onclick="restartBk(this)">重启</button>`;document.body.appendChild(b);restartBk(b.querySelector('button'))}
async function restartBk(btn){if(!await saveAll())return toast('有修改还没存上'+SAVE_NO()+'，先不重启',5000);const b=btn.parentElement;
  try{if(WB&&WB.mid)wbSave()}catch(e){}
  const p0=await pingBk(),r=await post('/api/restart',{});if(!r.ok)return toast('没有重启：'+(r.error||''),6000);
  b.dataset.busy='1';const say=t=>b.innerHTML=`${ic('refresh')}<span>${t}</span>`;say('正在重启，等当前操作完成…');
  const w=await waitBk(p0&&p0.boot,t=>say(esc(t)));if(w===true)return;
  delete b.dataset.busy;b.innerHTML=`${ic('refresh')}<span>${w==='cancelled'?'有操作两分钟内没做完，这次没有重启':'还没等到新后台，可能已经好了'}</span>`+
    (w==='cancelled'?`<button class="btn sm pri" onclick="restartBk(this)">再试一次</button>`:`<button class="btn sm pri" onclick="location.reload()">刷新</button>`)}
/* 重启时的状态检查：每次最多等 3 秒，不会因为一个请求没回来就一直卡住 */
async function pingBk(){const c=new AbortController(),t=setTimeout(()=>c.abort(),3000);
  try{const r=await fetch('/api/ping',{cache:'no-store',signal:c.signal});return r.ok?await r.json():null}catch(e){return null}finally{clearTimeout(t)}}
/* 等新后台起来（启动编号变了）再刷新；按真实时间算最多 3 分钟，页面切到后台、计时变慢也不会多等；后台说取消了就马上告诉你 */
async function waitBk(boot0,show){boot0=boot0||(D&&D.boot);let end=Date.now()+180000;
  while(Date.now()<end){const d=await pingBk();
    if(d&&d.restart&&d.restart.state==='moving')end=Date.now()+180000;   // 搬数据可能要很久，有进展就一直等
    if(d&&(boot0?d.boot!==boot0:d.stale===false)){location.reload();return true}
    if(d&&d.restart&&d.restart.state==='cancelled')return 'cancelled';
    if(show)show(d?(d.restart&&d.restart.wait?`正在重启，等当前操作完成：${d.restart.wait}…`:'正在重启，等当前操作完成…'):'正在启动新后台…');
    await new Promise(s=>setTimeout(s,1000))}
  return false}
/* Outlook 弹过安全提示：后台不再自己去读，免得反复弹。说清楚原因，并能马上再试 */
let HOLD_X=false;
function holdBar(on){const b0=$('#olHold');if(!on){HOLD_X=false;if(b0)b0.remove();return}if(b0||HOLD_X)return;
  const b=document.createElement('div');b.id='olHold';b.className='uiupd';
  b.innerHTML=`${ic('mail')}<span>Outlook 弹出安全提示，自动同步已暂停</span><button class="btn sm" onclick="holdHelp()">怎么解决</button><button class="btn sm pri" onclick="$('#btnScan').click()">立即同步</button><b onclick="HOLD_X=true;this.parentElement.remove()" title="稍后">×</b>`;
  document.body.appendChild(b)}
async function holdHelp(){if(await uiConfirm('点「允许 10 分钟」只管这一次。要彻底解决：\n\n1. 在 Outlook 里打开「文件 → 选项 → 信任中心 → 信任中心设置 → 编程访问」，看「防病毒状态」\n2. 显示「无效」：在「Windows 安全中心」开启并更新病毒防护，再重启 Outlook，变成「有效」就不会再弹\n3. 显示「有效」还弹：看是不是选了总是警告，改成标着「推荐」的那一项\n\n还不行，或者选项是灰的，「常见问题」里有其他办法。',{title:'怎么让 Outlook 不再弹出提示',ok:'看完整办法',cancel:'关闭'}))faqOpen(/正试图访问|trying to access/)}
/* 打开常见问题里标题对得上的那一条 */
async function faqOpen(re){NAV=[];go('settings');await SETV;const p=$('#setFaq');if(!p)return;setTo(p.closest('.panel'));await faqFill(p);const d=[...p.querySelectorAll('details')].find(x=>re.test(x.querySelector('summary').textContent));if(d){d.open=true;d.scrollIntoView({block:'center'})}}
async function load(){const d=await getJ('/api/data');
  if(!d){setOffline(true);if(!D)$('#v-home').innerHTML=`<div class="wbwait">${esc(OFFLINE)}<button class="btn sm" onclick="load()">重试</button></div>`;return false}
  setOffline(false);D=d;applyLabels(d.labels);demoBar();if(!onDone()){DONE=null;DONE_N=100}uiVerCheck(d.ui_ver);staleCheck(d);holdBar(d.ol_hold);
  // 首页：数据没变就不整页重画（不然展开的「相关邮件」「识别依据」每分钟被收起）；10 分钟至少重画一次，让「今天 / 昨天」这类时间跟上
  const sig=JSON.stringify(d,(k,v)=>k==='now'||k==='scan'?undefined:v);
  if(view==='home'&&sig===LOAD_SIG&&$('#v-home').classList.contains('on')&&Date.now()-LOAD_T<600000){renderNav();header();renderScan();return true}
  LOAD_SIG=sig;LOAD_T=Date.now();
  const dt=$('#tdDtl'),af=document.activeElement;if(view==='todos'&&dt&&dt.contains(af)&&af.matches('input,textarea,select')){renderNav();header();renderScan();return true}
  if(view==='work'||view==='compose'){renderNav();header();renderScan();renderAI();
    const wl=$('#wbList');if(view==='work'&&wl&&!wl.contains(document.activeElement))renderWorkList()}
  else render();
  if(D.setup_needed&&!SU)openSetup();return true}
/* ---------- 首次使用向导：选邮箱账号、填姓名职位、设置拆分分发的分组 ---------- */
let SU=null;
async function openSetup(q){const keep=SU&&!SU.loading&&q!==undefined?SU:null;SU={loading:true};$('#suMask').classList.add('on');renderSetup();
  const r=await getJ('/api/setup'+(q||''));if(!r){SU={error:OFFLINE,accounts:[],name:'',role:'',custom:'',sig:'',sigText:''};renderSetup();return}
  SU={...r,acc:r.account||((r.accounts.find(a=>a.supported)||{}).name)||'',name:r.my_name||'',role:r.my_role||'',custom:r.groups.map(g=>g.name).join('、')};
  SU.mail=Object.assign({preset:'qq',user:''},r.mail||{},{password:''});SU.sig=r.signature_text?'text':r.signature_name?'o:'+r.signature_name:'';SU.sigText=r.signature_text||'';
  if(keep){['name','role','custom','sigText'].forEach(k=>SU[k]=keep[k])}
  renderSetup()}
/* 邮箱连接方式：直接连邮箱（IMAP，Mac 和 Windows 都行），或者读本机 Outlook 里的账号（Mac 是旧版，Windows 是经典版） */
const olName=p=>p+((SU||D||{}).win||(D||{}).win?(p?' ':'')+'Outlook 经典版':'旧版 Outlook');
const SU_DOM={'qq.com':'qq','vip.qq.com':'qq','foxmail.com':'qq','163.com':'163','126.com':'126','gmail.com':'gmail','icloud.com':'icloud','me.com':'icloud'};
function suKind(k){if(SU.kind===k)return;if(k==='outlook'){if(!SU.add)return openSetup('?outlook=1');const s=SU;SU={loading:true};renderSetup();getJ('/api/setup?outlook=1').then(r=>{if(!SU)return;SU={...s,kind:'outlook',accounts:(r&&r.accounts)||[],error:r?r.error:OFFLINE,used:(r&&r.used)||s.used};renderSetup()});return}SU.kind=k;SU.error='';renderSetup()}
function suPreset(k){SU.mail.preset=k;SU.manual=true;renderSetup()}
function suUser(v){SU.mail.user=v.trim();const p=SU_DOM[v.trim().toLowerCase().split('@')[1]||''];if(p&&p!==SU.mail.preset&&!SU.manual){SU.mail.preset=p;renderSetup();const i=$('#su_user');i.focus();i.setSelectionRange(v.length,v.length)}}
function suMailHtml(){const m=SU.mail,p=(SU.presets||[]).find(x=>x.id===m.preset)||{},same=SU.has_password&&m.user===(D.my_email||'');
  return `<div style="display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 8px">${(SU.presets||[]).map(x=>`<span class="pv ${x.id===m.preset?'on':''}" onclick="suPreset('${x.id}')">${esc(x.name)}</span>`).join('')}</div>
    <div class="sumail"><input id="su_user" aria-label="邮箱地址" placeholder="邮箱地址" autocomplete="off" value="${esc(m.user||'')}" oninput="suUser(this.value)">
      <input id="su_pwd" type="password" aria-label="授权码" autocomplete="new-password" placeholder="${same?'授权码已保存，不改就留空':'授权码或密码'}" value="${esc(m.password||'')}" oninput="SU.mail.password=this.value">
      ${p.custom?`<input aria-label="收信服务器" placeholder="收信服务器（IMAP），比如 imap.example.com" value="${esc(m.imap_host||'')}" oninput="SU.mail.imap_host=this.value"><input aria-label="收信端口" type="number" placeholder="端口" value="${esc(m.imap_port||993)}" oninput="SU.mail.imap_port=this.value">
      <input aria-label="发信服务器" placeholder="发信服务器（SMTP），比如 smtp.example.com" value="${esc(m.smtp_host||'')}" oninput="SU.mail.smtp_host=this.value"><input aria-label="发信端口" type="number" placeholder="端口" value="${esc(m.smtp_port||465)}" oninput="SU.mail.smtp_port=this.value">
      <input aria-label="登录名" placeholder="登录名（和邮箱地址不同时才填）" value="${esc(m.login&&m.login!==m.user?m.login:'')}" oninput="SU.mail.login=this.value">`:''}</div>
    <div class="su-d" style="margin-top:6px">${esc(p.tip||'')}。授权码只保存在这台电脑上。微软邮箱（Outlook.com、Microsoft 365）请选「${olName('读取')}」。</div>`}
function renderSetup(){const m=$('#suModal'),add=SU.add,used=add?SU.used||[]:[];
  if(SU.loading){m.innerHTML=`<div class="wbwait"><div class="spinner"></div>正在读取邮箱账号……</div>`;return}
  const accs=SU.accounts||[];
  m.innerHTML=`<div class="mh"><div><h3>${add?(SU.edit?'更新授权码':'添加邮箱'):SU.done?'更换邮箱':'欢迎使用 MindDesk'}</h3><div style="font-size:12px;color:var(--sub);margin-top:3px">${add?'和现在的邮箱一起用，互不影响':SU.done?'换一个邮箱，或者换一种连接方式。姓名、岗位、签名在「设置 → 基本」里改':'填好就能用；以后都可以在「设置」和「联系人」里修改。想在工作台看业务数据，可以之后到「设置 → 数据与应用」添加'}</div></div>${SU.done?'<button class="x" onclick="closeSetup()">×</button>':''}</div>
   <div class="mmain" style="overflow:auto">
    ${SU.error?`<div class="warn" style="margin:0 0 14px">${esc(SU.error)} <a class="lnk" onclick="${add?"SU.kind='';suKind('outlook')":"openSetup(SU.kind==='outlook'?'?outlook=1':'')"}">重新读取</a></div>`:''}
    <div class="su-step">${SU.done?'':'<b>1</b>'}<div style="flex:1"><div class="su-t">${add?(SU.edit?'重新填授权码':'添加哪个邮箱'):SU.done?'用哪个邮箱':'连接你的邮箱'}</div>
      <div class="su-d">只读取这个账号的收件箱、已发送和草稿箱；邮件存在这台电脑上，打开 AI 模式后相关内容才会发给你选的大模型。${SU.done&&!add?'换成别的账号时，现在这个账号的待办和记录会单独保存，换回来还在。':''}</div>
      ${SU.can_outlook&&!SU.edit?`<div style="display:flex;gap:6px;margin-top:10px">${[['imap','直接连邮箱'],['outlook',olName('读取')]].map(([k,l])=>`<button type="button" class="btn sm ${SU.kind===k?'pri':''}" aria-pressed="${SU.kind===k}" onclick="suKind('${k}')">${l}</button>`).join('')}</div>`:''}
      ${SU.kind==='imap'?suMailHtml():`<div style="display:flex;flex-direction:column;gap:6px;margin-top:8px">${accs.map(a=>[a,used.includes(a.name.toLowerCase())]).map(([a,has])=>`<label class="file" style="${a.supported&&!has?'':'opacity:.55'}"><input type="radio" name="su_acc" value="${esc(a.name)}" ${SU.acc===a.name?'checked':''} ${a.supported&&!has?'':'disabled'} onchange="SU.acc=this.value">${ic('mail')}<span>${esc(a.email||a.name)}</span><span class="how">${has?'已经在用':a.supported?(a.kind==='exchange'?'Exchange 账号':'可以使用'):'暂不支持 '+esc(a.kind.toUpperCase())+' 账号'}</span></label>`).join('')||'<div class="su-d">没有读到账号</div>'}</div>`}</div></div>
    ${SU.done?'':`<div class="su-step"><b>2</b><div style="flex:1"><div class="su-t">你是谁</div>
      <div class="su-d">AI 写回复、做总结时会用到，让它知道站在谁的角度说话。</div>
      <div style="display:flex;gap:10px;margin-top:8px;flex-wrap:wrap"><input id="su_name" placeholder="姓名（必填）" value="${esc(SU.name)}" oninput="SU.name=this.value" style="width:180px">
        <input id="su_role" placeholder="岗位（选填，比如 项目经理、班主任、HRBP）" value="${esc(SU.role)}" oninput="SU.role=this.value" style="flex:1;min-width:260px"></div>${suScene()}${suSigHtml()}</div></div>
    <div class="su-step"><b>3</b><div style="flex:1"><div class="su-t">常给哪些分组转发资料？<span style="font-weight:400;color:var(--sub);font-size:12px;margin-left:6px">选填</span></div>
      <div class="su-d">收到汇总表时，AI 会自己看邮件和表格，判断按哪一列拆、给谁，不设也能用。有固定的分组可以先写上，AI 会优先按它来；名字自己起，以后在「联系人」里增减。</div>
      <input id="su_custom" placeholder="比如：财务部、项目一组、大客户（用顿号或逗号分开）" value="${esc(SU.custom)}" oninput="SU.custom=this.value" style="width:100%;margin-top:8px"></div></div>`}
   </div>
   <div class="mf">${ic('shield')}<span style="font-size:12px;color:var(--sub)">默认只写草稿；发给别人必须你本人确认，AI 不会自动发送</span><span class="sp"></span>
     ${SU.done?'<button class="btn" onclick="closeSetup()">取消</button>':''}<button class="btn pri" id="su_go" onclick="${add?'finishAdd()':'finishSetup()'}">${ic('check')}${add&&!SU.edit?'添加':SU.done?'保存':'完成设置'}</button></div>`}
/* 邮件签名：用 Outlook 里现成的，或者自己写；加在 MindDesk 写的每封草稿末尾 */
function sigHtml(v,text,list,id,set){if(v.startsWith('o:')&&!list.some(x=>'o:'+x.name===v))list=[...list,{name:v.slice(2),text:''}];const cur=list.find(x=>'o:'+x.name===v);
  return `<select class="sel" id="${id}" aria-label="邮件签名" style="width:100%" onchange="${set}('sig',this.value)"><option value="">不加签名</option>${list.map(x=>`<option value="${esc('o:'+x.name)}" ${'o:'+x.name===v?'selected':''}>Outlook 里的签名：${esc(x.name)}</option>`).join('')}<option value="text" ${v==='text'?'selected':''}>自己写</option></select>
    ${v==='text'?`<textarea id="${id}t" aria-label="签名内容" placeholder="比如：&#10;张三 | 项目经理&#10;电话 138 0000 0000" style="width:100%;min-height:76px;margin-top:8px" oninput="${set}('text',this.value)">${esc(text)}</textarea>`
      :cur&&cur.text?`<div class="su-sig">${esc(cur.text)}</div>`:''}
    <div class="su-d" style="margin-top:6px">加在 MindDesk 写的每封草稿末尾${v.startsWith('o:')?'，字体和颜色按 Outlook 里的原样':''}。</div>`}
function suSigHtml(){const ol=SU.kind==='outlook';return `<div class="su-sub">邮件签名</div>`+sigHtml(!ol&&SU.sig.startsWith('o:')?'':SU.sig,SU.sigText,ol?SU.signatures||[]:[],'su_sig','suSigSet')}
function suSigSet(k,v){if(k==='text')SU.sigText=v;else{SU.sig=v;renderSetup()}}
/* 设置页「基本」里的签名。Outlook 里有哪些签名要现读，读过一次就记住 */
let SIGN={sig:'',text:'',list:null};
const sgImap=()=>(CFG.mail||{}).kind==='imap';
/* 设置页「我的邮箱」：几个邮箱一起收，从哪收就从哪回 */
const bxKind=k=>k==='imap'?'直接连邮箱（IMAP）':k==='demo'?'演示用的虚构邮箱':olName('读取本机');
const bxAll=()=>(CFG.boxes||[]).length?CFG.boxes:[{account:CFG.account,name:'',kind:(CFG.mail||{}).kind||'outlook',main:true,on:true}];
function bxDraw(){const el=$('#bxList');if(!el)return;const l=bxAll(),many=l.length>1;
  el.innerHTML=l.map((b,n)=>`<div class="bxl"><span class="bxl-i">${ic('mail')}</span><div class="bxl-b"><div><b>${esc(b.account)}</b>${many&&b.main?'<span class="tg b">默认</span>':''}${b.on?'':'<span class="tg">已停用</span>'}</div>
      <div class="tipline">${many?`<span>标记显示为</span> <span>${esc(b.name)}</span> · `:''}${bxKind(b.kind)}</div>${b.error?`<div class="tipline" style="color:var(--redInk)">上次没收到：${esc(b.error)}</div>`:''}</div>
      ${many?`<button type="button" class="btn sm" aria-haspopup="menu" onclick="bxMenu(this,${n})">管理 ▾</button>`:`<button type="button" class="btn sm" onclick="openSetup()">更换邮箱或连接方式</button>`}</div>`).join('')
    +`<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:8px"><button type="button" class="btn sm" onclick="openAddBox()">${ic('plus')}添加邮箱</button><span class="tipline">${many?'邮件和待办放在一起看；回信从收到它的邮箱发出。写新邮件、日历和每日总结用默认邮箱':'可以同时收几个邮箱，邮件和待办放在一起看，回信从收到它的邮箱发出'}</span></div>`}
function bxMenu(btn,n){const b=bxAll()[n],p=popNew('pop gmenu2'),o=(l,f)=>`<div class="o" onclick="closePop();${f}">${l}</div>`;
  p.innerHTML=(b.main?'':o('设为默认邮箱',`bxMain(${n})`))+o('改标记名字…',`bxName(${n})`)+(b.main?'':o('这个邮箱的签名…',`bxSign(${n})`))+(b.kind==='imap'&&!b.main?o('更新授权码…',`openAddBox(${n})`):'')
    +(b.main&&b.kind==='imap'?o('更新授权码…','openSetup()'):'')+(b.main?'':`<div class="sepl"></div>`+o(b.on?'停用':'启用',`bxDo({op:'set',key:bxAll()[${n}].key,on:${!b.on}},'${b.on?'已停用，不再读取它的新邮件':'已启用，下次同步开始读取'}')`)+o('移除…',`bxDel(${n})`));
  popShow(p,btn)}
async function bxDo(body,ok){const r=await post('/api/boxes',body);if(!r.ok){toast(r.error||OFFLINE,7000);return false}CFG=await getJ('/api/config')||CFG;SIGN.list=null;BOX={};settingsView();sgInit();load();if(ok)toast(ok,4000);return true}
async function bxMain(n){const b=bxAll()[n];if(await uiConfirm(`把 ${b.account} 设为默认邮箱？\n以后写新邮件、写日历、发每日总结都用它。已有的待办和邮件不变，签名跟着各自的邮箱走。`,{ok:'设为默认'}))bxDo({op:'main',key:b.key},'已换成默认邮箱')}
async function bxName(n){const b=bxAll()[n],v=await uiDialog({title:'标记名字',msg:'邮件和待办上用它标明来自哪个邮箱，比如「工作」「个人」。留空就用邮箱的域名。',input:true,def:b.named,ph:b.name});if(v!=null)bxDo({op:'set',key:b.key,name:v},'已改好')}
function bxSign(n){const b=bxAll()[n],m=document.createElement('div');m.className='mask on uidlg';m.style.zIndex='var(--z-dialog)';
  m.innerHTML=`<div class="modal" style="width:min(460px,100%)"><div class="dlg-b"><h3>${esc(b.account)} 的签名</h3><div class="dlg-m">加在从这个邮箱写的草稿末尾。留空就不加，不会用到别的邮箱的签名。</div><textarea aria-label="签名内容" style="width:100%;min-height:96px;margin-top:10px">${esc(b.signature||'')}</textarea></div>
    <div class="dlg-f"><span class="sp"></span><button class="btn">取消</button><button class="btn pri">保存</button></div></div>`;
  const [no,yes]=m.querySelectorAll('.dlg-f .btn'),t=m.querySelector('textarea');no.onclick=()=>m.remove();yes.onclick=async()=>{yes.disabled=true;if(await bxDo({op:'set',key:b.key,signature:t.value},'签名已保存'))m.remove();else yes.disabled=false};
  m.addEventListener('keydown',e=>{if(e.key==='Escape'){e.stopPropagation();m.remove()}});document.body.appendChild(m);t.focus()}
async function bxDel(n){const b=bxAll()[n];if(await uiConfirm(`移除 ${b.account}？\nMindDesk 不再读取它，保存在这台电脑上的授权码一起删掉。邮箱里的邮件不受影响；已经生成的待办和资料会留着，但不能再从这里回复它收到的邮件。`,{ok:'移除',danger:true}))bxDo({op:'remove',key:b.key},'已移除')}
/* 添加邮箱：和首次设置用同一套填写界面 */
async function openAddBox(n){const old=n==null?null:bxAll()[n];SU={loading:true};$('#suMask').classList.add('on');renderSetup();
  const r=await getJ('/api/setup');if(!r){SU={error:OFFLINE,accounts:[],done:true};return renderSetup()}
  SU={...r,add:true,edit:!!old,acc:'',kind:r.kind==='outlook'&&!old&&r.accounts.some(a=>a.supported&&!r.used.includes(a.name.toLowerCase()))?'outlook':'imap',error:'',name:'',role:'',custom:'',sig:'',sigText:'',has_password:false};
  SU.mail=old?{...old.mail,password:''}:{preset:'qq',user:'',password:''};renderSetup()}
async function finishAdd(){const b=$('#su_go');if(SU.kind==='outlook'&&!SU.acc)return toast('请选择要添加的账号');
  b.disabled=true;b.textContent=SU.kind==='imap'?'正在登录邮箱……':'正在检测邮箱文件夹……';
  const r=await post('/api/boxes',{op:'add',kind:SU.kind,mail:SU.mail,account:SU.acc});
  if(!SU)return;if(!r.ok){b.disabled=false;b.innerHTML=ic('check')+(SU.edit?'保存':'添加');return toast(r.error,9000)}
  const e=SU.edit;closeSetup();toast(e?'已更新，正在重新读取……':'已添加，开始读取它最近的邮件……',6000);BOX={};MAILS=null;CFG=await getJ('/api/config')||CFG;await load();if(view==='settings')settingsView()}
function sgInit(){bxDraw();const c=CFG,old=sgImap()?(c.mail||{}).signature||'':'';SIGN.text=c.signature_text||old;SIGN.sig=SIGN.text?'text':c.signature_name&&!sgImap()?'o:'+c.signature_name:'';sgDraw();
  if(!sgImap()&&!SIGN.list)getJ('/api/signatures').then(r=>{if(r&&r.ok){SIGN.list=r.result;sgDraw()}})}
function sgDraw(){const el=$('#sigBox');if(!el||document.activeElement===$('#s_sigt'))return;el.innerHTML=sigHtml(SIGN.sig,SIGN.text,sgImap()?[]:SIGN.list||[],'s_sig','sgSet')}
function sgSet(k,v){if(k==='text')SIGN.text=v;else{SIGN.sig=v;sgDraw()}}
function closeSetup(){$('#suMask').classList.remove('on');SU=null}
async function finishSetup(){const b=$('#su_go');
  /* 已经在用的人不从这里改分组：不传 groups，后台保持原样 */
  const groups=SU.done?undefined:[...new Set((SU.custom||'').split(/[、,，;；\n]+/).map(x=>x.trim()).filter(Boolean))].map(n=>({name:n}));
  if(!SU.done&&SU.sig==='text'&&!SU.sigText.trim())return toast('签名内容还是空的，请填写，或选「不加签名」');
  b.disabled=true;b.textContent=SU.kind==='imap'?'正在登录邮箱……':'正在检测邮箱文件夹……';
  const r=await post('/api/setup',{kind:SU.kind,mail:SU.mail,account:SU.acc,...SU.done?{}:{my_name:(SU.name||'').trim(),my_role:(SU.role||'').trim(),groups,scene:SU.scene||'',
    signature:{name:SU.kind==='outlook'&&SU.sig.startsWith('o:')?SU.sig.slice(2):'',text:SU.sig==='text'?SU.sigText:''}}});
  b.disabled=false;b.innerHTML=ic('check')+(SU.done?'保存':'完成设置');
  if(!r.ok)return toast(r.error,9000);
  if(r.restart){closeSetup();toast('邮箱已连接，正在切换到这个账号的记录…',8000);return waitBk()}
  HAG=AG=null;const first=!SU.done;closeSetup();toast(first?'设置完成，开始第一次扫描邮件（读取最近 30 天）……':'设置已保存',5000);
  if(first){try{await post('/api/scan')}catch(e){}}load();if(!first&&view==='settings')settingsView()}
let TIPS_BUSY=false;
/* 今日工作建议：3 张等高行动卡（截止/发件人 → 标题 → 摘要 + 理由 → 直达按钮）+ 底部闪电条（AI 一两句今日安排）。
   点卡片空白处打开这件事；点按钮直接开始 AI 处理（转发类进入拆分分发） */
function tipsCard(){const tp=D.tips||{};if(!tp.total&&!tp.area)return '';
  const t0=tp.line_time||tp.time||D.now;const upd=t0?`${String(t0).slice(11,16)} 更新`:'';
  const btn=D.ai_enabled?`<a class="lnk tips-re" onclick="genTips(this)" title="让 AI 按现在的待办重新规划今天">${TIPS_BUSY?'<span class="spinner sm"></span>正在规划…':ic('refresh')+'重新规划'}</a>`:'';
  const tone=c=>c==='over'||c==='today'?'red':c==='soon'?'amber':'';
  setTimeout(ensureLine,0);
  const line=tp.line?`<div class="tm2">${ic('zap')}<span class="tm2-ai">${esc(tp.line)}</span></div>`
    :tp.line_old&&(tp.advice||[]).length?`<div class="tm2">${ic('zap')}<span class="tm2-ai">${esc(tp.line_old)}</span>${D.ai_enabled&&!LINE_ERR[tp.line_key]?'<span class="tm2-up"><span class="spinner sm"></span>待办有变化，正在更新建议</span>':''}</div>`
    :(D.ai_enabled&&!LINE_ERR[tp.line_key]?`<div class="tm2 wait">${ic('zap')}<span class="tm2-ai">AI 正在结合邮件、待办${boardList().some(b=>b.ai)?'和业务数据':''}安排今天……</span></div>`:'');
  const rows=(tp.top||[]).map((x,i)=>{const open=x.manual?`openTodoEdit(${jsArg(x.id)})`:`openWork(${jsArg(x.email_id)},${jsArg(x.tab||'reply')})`;
    const act=x.manual?`openTodoEdit(${jsArg(x.id)})`:`tipsAI(${jsArg(x.email_id)},${jsArg(x.tab||'reply')},${jsArg(x.kind)})`;
    return `<div class="tr2 ${i===0?'first':''}" onclick="${open}"><span class="tno">${String(i+1).padStart(2,'0')}</span>
      <span class="ttl" title="${esc(x.title)}">${esc(x.title)}</span>
      ${x.due?`<span class="tdue ${x.has_due?tone(x.cls):'gray'}">${esc(x.has_due&&findTodoAny(x.id)?dueWord(findTodoAny(x.id)):x.due.replace('截止','到期'))}</span>`:''}
      <span class="twho">${esc(x.manual?'自己记的':x.who||'')}</span>
      <span class="tact" onclick="event.stopPropagation()"><button class="btn sm ${i===0?'pri':''}" onclick="${act}">${x.manual?ic('pen'):x.kind==='approve'?'':ic('spark')}${esc(x.btn||(x.manual?'查看详情':'AI 处理'))}</button>
      <button class="ibtn tmore" title="更多" onclick="moreMenu(this,${jsArg(x.id)},${jsArg(x.msg_id)},${jsArg(x.email_id)},${jsArg(x.manual?'edit,del':x.kind==='forward'?'open,notfwd,nothing':'open,nothing')})">···</button></span></div>`}).join('');
  const adv=(tp.advice||[]).map((a,i)=>{const x=a.todo;
    const open=x?(x.manual?`openTodoEdit(${jsArg(x.id)})`:`openWork(${jsArg(x.email_id)},${jsArg(x.tab||'reply')})`):advGo(a);
    const act=x?(x.manual?`openTodoEdit(${jsArg(x.id)})`:`tipsAI(${jsArg(x.email_id)},${jsArg(x.tab||'reply')},${jsArg(x.kind)})`):open;
    const tg={'邮件':'mail','经营':'biz','邮件+经营':'mix','数据':'biz','邮件+数据':'mix'}[a.tag]||'mail';
    return `<div class="adv ${i===0?'first':''}" onclick="${open}"><span class="tno">${String(i+1).padStart(2,'0')}</span>
      <div class="adv-b"><div class="adv-t"><span class="atag ${tg}">${esc(a.tag)}</span><b title="${esc(a.title)}">${esc(a.title)}</b>
        ${x&&x.due?`<span class="tdue ${x.has_due?tone(x.cls):'gray'}">${esc(x.has_due&&findTodoAny(x.id)?dueWord(findTodoAny(x.id)):x.due.replace('截止','到期'))}</span>`:''}</div>
        <div class="adv-w">${esc(a.why)}${a.next?`<span class="adv-n">${ic('arrow')}${esc(a.next)}</span>`:''}</div>
        ${!x&&(a.region||a.who)?`<div class="adv-m">${a.region?`<span>${esc(a.region)}</span>`:''}${a.who?`<span>${ic('user')}建议联系 ${esc(a.who)}</span>`:''}</div>`:''}</div>
      <span class="tact" onclick="event.stopPropagation()">${x?`<button class="btn sm" onclick="${act}">${x.manual?ic('pen')+'查看详情':ic('spark')+esc(x.btn||'AI 处理')}</button>`
        :(a.added||ADV_DONE.has(a.title))?`<button class="btn sm" disabled>${ic('check')}已加待办</button>`:`<button class="btn sm" onclick="advTodo(${i})">${ic('plus')}加待办</button>`}
      ${x?`<button class="ibtn tmore" title="更多" onclick="moreMenu(this,${jsArg(x.id)},${jsArg(x.msg_id)},${jsArg(x.email_id)},${jsArg(x.manual?'edit,del':x.kind==='forward'?'open,notfwd,nothing':'open,nothing')})">···</button>`:`<button class="ibtn tmore" title="查看数据" onclick="${advGo(a)}">${ic('chart')}</button>`}</span></div>`}).join('');
  const nA=(tp.advice||[]).length;
  return `<div class="tips v2"><div class="tips-h">${ic('sun')}<b>今日工作建议</b>${nA?`<span class="tips-src">${nA} 条</span>`:''}<span class="sp"></span>${upd?`<span class="tips-upd">${upd}</span>`:''}${btn}</div>
    ${line}<div class="trs ${adv?'advs':''}">${adv||rows||`<div class="tipline">没有待办，状态很好</div>`}</div>
    ${tp.late?`<div class="tn">${ic('clock')}<a onclick="go('waits')" title="打开「跟进」">${tp.late.n} 件等对方回复已过截止：${esc(tp.late.subjects.map(s=>'《'+(s.length>18?s.slice(0,18)+'…':s)+'》').join('、'))}${tp.late.n>tp.late.subjects.length?' 等':''}</a><span class="tn-a">${tp.late.n===1?`<button class="btn sm" onclick="waitRemind(${jsArg(tp.late.ids[0])},this)">催一下</button>`:`<button class="btn sm" onclick="go('waits')">去催办</button>`}<button class="btn sm ghost" onclick="lateAck(this)" title="这几件不再在这里提醒，仍然保留在「跟进」里">不再提醒</button></span></div>`
      :tp.note?`<div class="tn">${ic('clock')}<a onclick="go('waits')">${esc(tp.note)}</a></div>`:''}</div>`}
async function lateAck(b){b.disabled=true;const r=await post('/api/wait/ack',{ids:D.tips.late.ids});b.disabled=false;if(!r.ok)return toast(r.error,5000);await load();toastGo('不再提醒了，需要时到「跟进」里看',()=>go('waits'))}
/* 没有对应待办的建议来自数据与应用：点开就去那个看板 */
function advGo(a){const L=boardList().filter(b=>b.ai),b=(/数据/.test(a.tag)?L.find(x=>!plugOf(x)):L.find(plugOf))||L[0];
  return b?`NAV=[];go('${boardView(b)}')`:''}
/* 达成环形图 */
function ring(r,cls){const R=30,C=2*Math.PI*R,v=Math.max(0,Math.min(1,r||0));
  return `<svg viewBox="0 0 76 76" class="ring ${cls}" aria-hidden="true"><circle cx="38" cy="38" r="${R}" class="rg-bg"/><circle cx="38" cy="38" r="${R}" class="rg-v" stroke-dasharray="${(C*v).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 38 38)"/></svg>`}
/* 来自数据的建议一键加成待办（标题、依据和下一步写进详情；地区做标签，联系人放进相关人） */
const ADV_DONE=new Set();
async function advTodo(i){const a=((D.tips||{}).advice||[])[i];if(!a||ADV_DONE.has(a.title))return;
  const people=(a.who||'').split(/[、,，\s]+/).filter(Boolean);
  const item={title:a.title,detail:[a.why,a.next?'下一步：'+a.next:''].filter(Boolean).join('\n'),tags:a.region?a.region.split(/[、,，\s]+/).filter(Boolean):[],people,source:'今日工作建议'};
  const r=await post('/api/todo/manual/add',{item});if(!r.ok)return toast('添加失败：'+(r.error||''),5000);
  ADV_DONE.add(a.title);toast('已加到待办：'+a.title);load()}
/* 建议卡片上的「完成」：标记完成后刷新，建议会自动补上下一件 */
/* 卡片上的按钮：打开这件事并直接开始 AI 处理（回复类自动让 AI 起草；转发类进入拆分分发，系统会自动分析怎么拆） */
async function tipsAI(mid,tab,kind){await openWork(mid,tab);
  if(tab!=='split'&&kind!=='approve'&&CP&&CP.id===String(mid)&&CP.info&&CP.info.ai_ready&&!(CP.hist||[]).length&&!CP.busy)cpAuto()}
/* AI 一句话：待办一变（完成、推迟、新来）就重写一次；同一组待办只请求一次，失败就不再显示占位 */
let LINE_REQ='';const LINE_ERR={};
function ensureLine(){const tp=D.tips||{};if(!D.ai_enabled||!tp.total||tp.line||!tp.line_key||LINE_REQ===tp.line_key)return;
  const key=LINE_REQ=tp.line_key;
  post('/api/tips/line').then(r=>{if(!D.tips||D.tips.line_key!==key)return;
    if(r.ok){D.tips.line=r.result.text;D.tips.line_time=r.result.time;load()}else LINE_ERR[key]=1;if(view==='home')render()})}
async function genTips(b){if(TIPS_BUSY)return;TIPS_BUSY=true;if(view==='home')render();
  const r=await post('/api/summary');const l=await post('/api/tips/line',{force:true});TIPS_BUSY=false;
  if(!r.ok)toast('生成失败：'+r.error,6000);else toast('已重新规划今天的工作（同时更新了每日总结）');await load()}
/* 首页标签条：待办 / 截止预警 / 跟进（转发、审批本来就在待办里，想单独看到待办页筛选），点一下下面的列表就换成这一类，不跳页 */
let HOME_TAB=null;
function homeTab(){if(!HOME_TAB||!['all','alert','follow'].includes(HOME_TAB))HOME_TAB=(D.stats.overdue||D.stats.today)?'alert':'all';return HOME_TAB}   // 有逾期/今天到期才默认看截止预警，否则看全部待办（截止事项本来就在其中）
function setHomeTab(k){HOME_TAB=k;render()}
function sumBar(){const s=D.stats,cur=homeTab();
  const al=live(D.alerts),first=al.map(t=>t.deadline).filter(Boolean).sort()[0];
  const tabs=[
    ['all',LABEL.all,s.active,'list',(s.done_today?`<span class="sb-n good">今天已完成 ${s.done_today}</span>`:'')+(s.snoozed?`<span class="sb-n lk" title="到点自动回来。点这里去看" onclick="event.stopPropagation();TD.status='snoozed';go('todos')">推迟中 ${s.snoozed}</span>`:'')],
    ['alert',LABEL.alert,al.length,'alarm',s.overdue?`<span class="sb-n red">${s.overdue} 件已逾期</span>`:s.today?`<span class="sb-n orange">${s.today} 件今天到期</span>`:first?`<span class="sb-n amber">最早 ${+first.slice(5,7)}/${+first.slice(8,10)}</span>`:''],
    ['follow',LABEL.waits,(D.waits_open||0)+s.suspected,'clock',(D.waits_open||0)+s.suspected?`<span class="sb-n">${[s.suspected?`${s.suspected} 待确认`:'',D.waits_open?`${D.waits_open} 等回复`:''].filter(Boolean).join(' · ')}</span>`:'']];
  return `<div class="sb">${tabs.filter(([k,,n])=>n||k==='all'||k==='alert'||k===cur).map(([k,name,n,icon,extra])=>`<a class="sb-s sb-tab ${cur===k?'on':''} ${n?'':'zero'} ${k==='alert'&&(s.overdue||s.today)?(s.overdue?'red':'orange'):''}" onclick="setHomeTab('${k}')">
      ${k==='alert'&&(s.overdue||s.today)?'<i class="sb-flag"></i>':''}${ic(icon)}<span class="sb-t">${name}</span><b>${n}</b>${extra}</a>`).join('')}</div>`}
/* 首页左栏：当前标签对应的列表 */
function homeList(alertHtml,MAX=20){const k=homeTab();
  if(k==='follow')return waitsCard();
  const conf={all:[LABEL.all,'list',live(todosAll()),D.last_scan?'没有待办，状态很好':'还没有读取邮件，读取后要办的事会自动列在这里'],alert:[LABEL.alert,'alarm',live(D.alerts),'近期没有到期事项，状态很好']}[k];
  const arr=conf[2].filter(match);
  const body=k==='alert'?(arr.length?alertHtml:emptyBox(q?'没有匹配的结果':conf[3])):list(arr.slice(0,MAX),conf[3]);
  return `<div class="panel"><div class="ph">${ic(conf[1])}<h2>${conf[0]}</h2><span class="n">${arr.length} 项</span><span class="sp"></span>${rvBtn()}<a class="lnk" onclick="openTodos('${k}')">在待办页查看 ›</a></div>
    <div class="pb">${body}${k!=='alert'&&arr.length>MAX?`<button class="btn sm" onclick="openTodos('${k}')">查看全部 ${arr.length} 项</button>`:''}</div></div>`}
/* 推迟中的：每个数字都先不算，到点一起回来。所有计数和列表都从 live 过一遍，几处的数才对得上 */
const live=a=>(a||[]).filter(t=>!isSnz(t));
function typeAll(k){return live([...D.alerts,...D.mine,...D.forwards,...D.approves]).filter(t=>t.kind===k)}
function counts(){return {notices:D.notices||0,'todos:all':D.stats.active,'todos:alert':live(D.alerts).length,'todos:forward':typeAll('forward').length,'todos:approve':typeAll('approve').length,'todos:suspected':D.suspected.length,waits:D.waits_open||0,alerts:live(D.alerts).length,forwards:typeAll('forward').length,mine:typeAll('todo').length,approves:typeAll('approve').length,suspected:D.suspected.length,done:0}}
/* 有新版本：左侧「设置」和设置页里的「版本更新」都点上小红点，更新后自动消失 */
function updDot(){const b=$('#updBox'),i=b?+b.closest('.panel').dataset.g:-1;
  document.querySelectorAll('.setnav button').forEach((x,k)=>x.classList.toggle('upd',k===i&&!!(D&&D.update)))}
function renderNav(){
  const c=D?counts():{};
  $('#nav').innerHTML=VIEWS.flatMap(v=>v.boards?boardList().map(b=>({id:boardView(b),name:esc(b.name),icon:(plugOf(b)||{}).icon||'chart'})):[v]).map(v=>v.sep?`<div class="navsep"></div>`:v.grp?`<div class="grp">${v.grp}</div>`:
    `<a class="${(view===v.id||(v.id==='todos:all'&&view==='todos')||(v.id==='mail'&&view==='work'))?'on':''}" data-tip="${v.name}${c[v.id]?' '+c[v.id]:''}${v.id==='settings'&&D&&D.update?' · 有新版本':''}" data-nav="${v.id}" onclick="${v.id==='notices'?'ntOpen()':v.id.startsWith('todos:')?`navTodos('${v.id.slice(6)}')`:`NAV=[];go('${v.id}',true,true)`}">${ic(v.icon)}${v.name}${c[v.id]?`<em class="${(v.hot&&D.stats.overdue)||v.id==='notices'?'hot':''}">${c[v.id]}</em>`:''}${v.id==='settings'&&D&&D.update?`<i class="updot" role="img" aria-label="有新版本 ${esc(D.update)}"></i>`:''}</a>`).join('');
  updDot();
  const nb=$('#btnNew');if(nb)nb.classList.toggle('on',view==='compose');
}
/* 侧栏和首页指标卡共用：打开待办页并选中某个筛选 */
function navTodos(k){NAV=[];TF=k;go('todos',true,true)}
function openTodos(k){TF=k;go('todos')}
const soonLabel=()=>`${warnDays()} 天内到期`;
const warnDays=()=>(D&&D.warn_days)||7;
let NAV=[];
function goBack(){const v=NAV.pop();if(v){go(v,true)}}
window.addEventListener('popstate',e=>{const h=location.hash.slice(1),v=(e.state||{}).v||(TOPV.includes(h)||isBoard(h)?h:'');if(v&&v!==view){if(view==='work'){wbSave();WB.mid=null;CP=null;FP=null}NAV.pop();go(v,true,true)}});
const OLD_VIEW={alerts:'alert',forwards:'forward',mine:'todo',approves:'approve',suspected:'suspected',done:'done',waits:'waits'};
function go(v,isBack,fromPop){if(OLD_VIEW[v]){TF=OLD_VIEW[v];v='todos'}if(!isBack&&v!==view&&view!=='work'&&v!=='work'){NAV.push(view);if(NAV.length>20)NAV.shift();try{history.pushState({v},'',vurl(v))}catch(e){}}
  else if(!isBack&&view==='work'&&v!=='work'){try{history.pushState({v},'',vurl(v))}catch(e){}}
  if(isBack&&!fromPop){try{history.back()}catch(e){}}
  if(fromPop){try{history.replaceState({v},'',vurl(v))}catch(e){}}   // 侧栏切页 / 浏览器前进后退：当前这条历史记录就是这一页
  if(view==='work'&&v!=='work'&&WB.mid){wbSave();WB.mid=null;CP=null;FP=null}if(SEL.on){SEL.on=false;SEL.ids.clear();renderSelBar()}if(v==='assistant'){openAssistant();return}if(v==='contacts'){const vc=$('#v-contacts');if(vc)vc.dataset.loaded=''}if(v==='summary'){SUMDATE='';const vs=$('#v-summary');if(vs)vs.dataset.loaded=''}if(v==='kb')KB.items=null;view=v;try{if(v!=='work')localStorage.setItem('view',v)}catch(e){}render();if(v==='settings')SETV=settingsView();toTop()}
/* ---------- 几个邮箱一起用：标记和筛选（只有一个邮箱时都不出现） ---------- */
let BXF=(()=>{try{return localStorage.getItem('boxFilter')||''}catch(e){return ''}})();
const boxes=()=>(D&&D.boxes)||[],boxBy=k=>boxes().find(b=>b.key===k),boxOn=()=>boxBy(BXF)?BXF:'';
const boxOk=x=>!boxOn()||x.box===BXF;
const boxTag=k=>{const b=!boxOn()&&boxBy(k);return b?`<span class="tg bxt" title="${esc(b.account)}">${esc(b.name)}</span>`:''};
function boxSel(){return boxes().length?`<select class="sel bxsel" aria-label="看哪个邮箱" title="只看某一个邮箱" onchange="boxPick(this.value)"><option value="">全部邮箱</option>${boxes().map(b=>`<option value="${b.key}" ${b.key===BXF?'selected':''}>${esc(b.name)}</option>`).join('')}</select>`:''}
function boxPick(k){BXF=k;try{localStorage.setItem('boxFilter',k)}catch(e){}if(view==='todos'){TD.sel=null;return render()}if(MBOX!=='inbox'){BOXSEL=null;renderWorkList();boxRead();return boxActRender()}mlRefresh()}
function match(t){if(!q)return true;const s=(t.title+t.sender+(t.subject||'')+(t.snippet||'')+(t.tags||[]).join(' ')+(t.people||[]).join(' ')+(t.note||'')).toLowerCase();return s.includes(q.toLowerCase())}

/* 邮件正文 + 可展开的历史邮件 */
const mailHtml=h=>`${h.html?`<div class="wbm-b mhtml">${h.html}</div>`:'<div class="wbm-b" style="color:var(--sub)">（没有正文）</div>'}${h.quote?`<div class="wbm-q"><a class="lnk" onclick="this.parentNode.classList.toggle('on')">${ic('mail')}<span class="qo">展开</span><span class="qc">收起</span>历史邮件</a><div class="mhtml">${h.quote}</div></div>`:''}`;
/* ---------- 事项卡片 ---------- */
/* 截止标签。推迟过的直接写「推迟到 …」（推迟时间就是新的截止时间），旁边写原来的截止日期 */
function dueTag(t,snz){if(t.moved&&snz)return `<span class="due ${t.due_cls}" title="原截止 ${esc(t.deadline_fmt)}">推迟到 ${fmtTime(t.snooze_until)}</span><span class="dd">原截止 ${esc((t.deadline_fmt||'').split(' ')[0])}</span>`;
  return dueWord(t)?`<span class="due ${t.due_cls}" title="${esc(t.deadline_fmt)}">${esc(dueWord(t))}</span>`:''}
const snzTag=(t,snz)=>snz&&!t.moved?`<div class="hsrow"><span class="hs draft">${ic('alarm')}推迟到 ${fmtTime(t.snooze_until)}</span><a class="lnk" onclick="doSnooze(${jsArg(t.id)},'cancel')">取消推迟</a></div>`:'';
function checkBtn(t){const id=jsArg(t.id);return SEL.on&&t.status!=='done'?`<label class="selbox"><input type="checkbox" ${SEL.ids.has(t.id)?'checked':''} onchange="selToggle(${id},this.checked)"></label>`
  :t.status==='done'?`<button class="chk done" title="恢复为待办" onclick="setS(this,${id},'open')">${ic('check')}</button>`:`<button class="chk" title="标记完成" onclick="setS(this,${id},'done')">${ic('check')}</button>`}
const tplPick=fn=>(D.templates||[]).length?`<select class="sel" style="height:28px" onchange="if(this.value!=='')${fn}(+this.value);this.value=''"><option value="">插入常用模板…</option>${D.templates.map((t,i)=>`<option value="${i}">${esc(t.name)}</option>`).join('')}</select>`:'';
function item(t){
  const snz=isSnz(t);   // 推迟中
  if(t.manual)return manualItem(t,snz);
  const cls=[t.due_cls||'', 'k-'+t.kind, snz&&!t.moved?'snz':''].join(' ');
  const due=dueTag(t,snz);
  let fwd='';
  if(t.kind==='forward'&&t.status!=='done'){
    const mid=t.forward_msg||t.msg_id;
    fwd=''
      +(t.draft_groups.length?`<div class="note ok">已在草稿箱生成 ${t.draft_groups.length} 封草稿，检查无误后请手动发送</div>`:'')
      +(t.draft_notes.length?`<div class="note">${t.draft_notes.map(esc).join('<br>')}</div>`:'');
  }
  const why=(t.evidence&&t.evidence.length)?`<div style="margin-top:6px"><span class="lnk" onclick="this.nextElementSibling.style.display=this.nextElementSibling.style.display==='none'?'block':'none'">为什么识别为「${esc(t.kind_label)}」${t.engine==='ai'?'（AI）':'（规则）'}</span><div class="why" style="display:none"><ul>${t.evidence.map(e=>`<li>${esc(e)}</li>`).join('')}</ul></div></div>`:'';
  const sus=t.status==='suspected'?`<div class="note">${esc(t.suspect_reason)}</div>`:'';
  // 相关邮件：展开后先看这几封的总结，再逐封切换查看（内容在 threadHtml 里按需生成）
  const links=t.msgs.length>1?`<div class="links" data-tid="${esc(t.id)}" style="display:none"></div>`:'';
  const atts=t.attachments.filter(a=>!/^(image\d+|~WRD)/i.test(a));
  const check=checkBtn(t);
  const fmid=t.forward_msg||t.msg_id;
  // 每张卡片常驻一个主按钮（待转发 = 拆分分发，其它 = AI 处理）；转发、推迟、「···」鼠标移上来才出现
  const isF=t.kind==='forward';
  const more=['open','edit',...(canCal(t)?['cal']:[]),...(snz?['unsnooze']:[]),...(isF&&t.draft_groups.length?['files']:[]),
    ...(t.status!=='done'&&isF?['notfwd']:[]),...(t.status!=='done'&&t.kind!=='approve'?['nothing']:[])];
  const actions=t.status==='suspected'
    ?`<button class="btn sm pri" onclick="setS(this,${jsArg(t.id)},'done')">确认完成</button><button class="btn sm" onclick="setS(this,${jsArg(t.id)},'open')">还没完成</button>`
    :t.status==='done'?'':
    `<button class="btn sm soft ${isF?'hv':''}" onclick="openReply(${jsArg(t.msg_id)})">${ic('spark')}AI 处理</button>
     <button class="btn sm ${isF?'fwd':'hv'}" onclick="openForward(${jsArg(isF?fmid:t.msg_id)})">${ic('send')}${isF?(t.draft_groups.length?'再次拆分分发':'拆分分发'):'转发'}</button>
     ${t.status==='open'?`<button class="btn sm hv" onclick="snoozeMenu(this,${jsArg(t.id)})">${ic('alarm')}推迟</button>`:''}`;
  const moreBtn=more.length&&t.status!=='suspected'?`<button class="btn sm ghost more hv" title="更多" onclick="moreMenu(this,${jsArg(t.id)},${jsArg(t.msg_id)},${jsArg(fmid)},${jsArg(more.join(','))})">···</button>`:'';
  return `<div class="item ${cls}">${t.status==='suspected'?'':check}<div class="body">
    <div class="ttr"><div class="tt"><span class="chip kd ${t.evidence&&t.evidence.length?'cw':''}" title="点击查看识别依据" onclick="event.stopPropagation();toggleWhy(this)">${esc(t.kind_label)}</span><span style="cursor:pointer" title="点击处理这封邮件" onclick="openWork(${jsArg(t.kind==='forward'?(t.forward_msg||t.msg_id):t.msg_id)},${jsArg(t.kind==='forward'?'split':'reply')})">${esc(t.title)}</span></div>
      ${due?`<div class="duew" title="${esc(t.deadline_fmt||'')}">${due}</div>`:''}</div>
    ${(t.evidence&&t.evidence.length)?`<div class="why" style="display:none"><b>识别依据（${t.engine==='ai'?'AI':'规则'}）</b><ul>${t.evidence.map(e=>`<li>${esc(e)}</li>`).join('')}</ul></div>`:''}
    ${snzTag(t,snz)}
    ${(t.detail||t.summary)?`<div class="snip">${esc(t.detail||t.summary)}</div>`:''}
    <div class="ib"><div class="im">${av(t.sender)}<span class="im-n">${esc(shortName(t.sender))}</span><span>${fmtTime(t.last_time)}</span>${t.status!=='done'&&t.age>=3?`<span class="agep ${t.age>=14?'red':t.age>=7?'amber':''}" title="从收到第一封相关邮件算起">已等 ${t.age} 天</span>`:''}
      ${t.msgs.length>1?`<span class="lnk lk-tg" onclick="toggleLinks(this)">${t.msgs.length} 封相关 ▾</span>`:''}
      ${t.deadline_text?`<span class="qi" title="邮件原文里的时间要求">「${esc(t.deadline_text.length>18?t.deadline_text.slice(0,18)+'…':t.deadline_text)}」</span>`:''}
      ${atts.length?`<span class="ai" title="${esc(atts.join('、'))}">${ic('clip')}${esc(midCut(atts[0],14))}${atts.length>1?` 等 ${atts.length} 个`:''}</span>`:''}
      ${t.has_event?`<span title="已加入日历">${ic('cal','i" style="width:13px;height:13px')}</span>`:''}
      ${t.ready&&t.status==='open'?`<span class="chip rdy" title="${esc(t.ready.say||'')}">${t.ready.draft?'草稿已备好':t.ready.act==='none'?'不用写邮件':'建议拆分'}</span>`:''}${hsBadges(t.handled,true)}</div>
      ${actions||moreBtn?`<div class="ia">${actions}${moreBtn}</div>`:''}</div>
    ${links}${sus}${fwd}
  </div></div>`;
}
/* 文件名太长时截掉中间：促销跟进…张三.xlsx（保留开头和结尾、扩展名） */
function midCut(n,max){n=String(n||'');if(n.length<=max)return n;const dot=n.lastIndexOf('.');const ext=dot>0&&n.length-dot<=6?n.slice(dot):'';const stem=ext?n.slice(0,dot):n;const keep=max-ext.length-1;const a=Math.ceil(keep*0.55),b=keep-a;return stem.slice(0,a)+'…'+stem.slice(stem.length-b)+ext}
function toggleLinks(el){const l=el.closest('.body').querySelector('.links');if(!l)return;const open=l.style.display==='none';
  l.style.display=open?'flex':'none';el.textContent=el.textContent.replace(/[▾▴]/,open?'▴':'▾');if(open)drawThread(l)}
/* 合并在一条待办里的几封邮件：顶部一段总结（AI 写，同一组邮件只写一次），下面按封切换查看正文 */
const THREAD={},DIG={};
function drawThread(box){const t=findTodoAny(box.dataset.tid);if(!t)return;const ms=[...t.msgs].sort((a,b)=>a.time.localeCompare(b.time));
  const i=Math.min(THREAD[t.id]??ms.length-1,ms.length-1);const m=ms[i];const sameSubj=new Set(ms.map(x=>x.subject)).size===1;
  const dg=DIG[t.id];
  box.innerHTML=`<div class="th-sum">${ic('spark')}<span>${dg?esc(dg):'正在总结这几封邮件……'}</span></div>
    <div class="th-tabs">${ms.map((x,k)=>`<span class="th-tab ${k===i?'on':''}" onclick="event.stopPropagation();THREAD['${t.id}']=${k};drawThread(this.closest('.links'))" title="${esc(x.subject)}">${k+1}<em>${fmtTime(x.time).replace('今天 ','')}</em></span>`).join('')}</div>
    <div class="th-body">
      <div class="th-meta">${esc(shortName(m.sender))} · ${fmtTime(m.time)}${sameSubj?'':` · ${esc(m.subject)}`}</div>
      <div class="th-text">${esc(m.snippet||'（没有正文预览）')}</div>
      <div class="th-act"><button class="btn sm soft" onclick="event.stopPropagation();openWork(${jsArg(m.id)},${jsArg(t.kind==='forward'?'split':'reply')})">${ic('spark')}处理这一封</button>
        <button class="btn sm ghost" onclick="event.stopPropagation();openMsg(${jsArg(m.id)})">${ic('open')}在 Outlook 打开</button></div></div>`;
  if(dg===undefined){DIG[t.id]=null;post('/api/todo/digest',{id:t.id}).then(r=>{DIG[t.id]=r.ok?r.result.text:`共 ${ms.length} 封相关邮件。`;
    document.querySelectorAll(`.links[data-tid="${t.id}"]`).forEach(b=>{if(b.style.display!=='none')drawThread(b)})})}}
function emptyBox(txt){return `<div class="empty">${ic('check')}${txt}</div>`}
function list(arr,txt='没有需要处理的事项'){arr=arr.filter(match);return arr.length?arr.map(item).join(''):emptyBox(q?'没有匹配的结果':txt)}

/* ---------- 工作台：今日建议、标签列表、跟进、日程 ---------- */
const waitLeft=w=>w.people.filter(p=>!p.replied_at&&!p.ignored),waitDays=w=>Math.max(0,Math.round((Date.now()-new Date(w.created))/86400000));
/* 首页「跟进」标签：可能已办完的（确认一下）+ 在等别人回复的（催一下 / 忽略）。数据、忽略和撤销都和待办页的「跟进」共用 */
function waitsCard(){waitsFresh();
  const ws=waitsOpen(),sus=(D.suspected||[]).filter(match);
  const wr=ws.slice(0,6).map(w=>{const l=waitLeft(w),d=waitDays(w);return `<div class="fu2"><span class="ftag ${w.overdue?'r':'b'}">${d?`已等 ${d} 天`:'今天发出'}</span><div class="bd" onclick="waitOpenMail(${jsArg(w.msg_id)})" style="cursor:pointer" title="打开发出的邮件"><div class="tt">${esc(w.subject)}</div>
      <div class="mm">${w.overdue?'<b class="red">已过截止</b> · ':''}等 ${esc(l.slice(0,3).map(p=>p.name||p.email).join('、'))}${l.length>3?` 等 ${l.length} 人`:''}</div></div>
      ${waitActs(w)}</div>`}).join('');
  const sr=sus.map(t=>`<div class="fu2"><span class="ftag g">可能办完了</span><div class="bd" onclick="openTodoById(${jsArg(t.id)})" style="cursor:pointer"><div class="tt">${esc(t.title)}</div>
      <div class="mm">${esc(t.suspect_reason||'你已经回复或转发过')}</div></div>
      <span class="fu-a"><button class="btn sm" onclick="setS(this,${jsArg(t.id)},'done')">${ic('check')}确认完成</button><button class="btn sm ghost" onclick="setS(this,${jsArg(t.id)},'open')">还没完成</button></span></div>`).join('');
  const empty=WT&&!ws.length&&!sus.length;
  return `<div class="panel fucard"><div class="ph">${ic('clock')}<h2>${LABEL.waits}</h2><span class="n">${[sus.length?`可能办完了 ${sus.length}`:'',ws.length?`等回复 ${ws.length}`:''].filter(Boolean).join(' · ')}</span><span class="sp"></span>
      ${sus.length>1?`<a class="lnk" onclick="confirmAll()">全部确认完成</a>`:''}<a class="lnk" onclick="go('waits')">在待办页查看 ›</a></div>
    ${sr}${WT?wr:`<div class="pb">${WT_BAD?emptyBox(OFFLINE):'<div class="spinner sm"></div>'}</div>`}${empty?`<div class="pb">${emptyBox('没有要跟进的事')}</div>`:''}</div>`}
/* 一件在等回复的事能做什么：首页、待办页、联系人页都用这一组按钮，不要各写一套 */
const waitActs=w=>`<span class="fu-a"><button class="btn sm" onclick="waitRemind(${jsArg(w.msg_id)},this)">${ic('pen')}催一下</button><button class="btn sm ghost" title="不用再等这件事的回复" onclick="waitStatus(${jsArg(w.msg_id)},'ignored')">忽略</button></span>`;
/* 邮件主题去掉 回复/转发 前缀，用于同主题合并 */
const subjKey=s=>String(s||'').replace(/^\s*((回复|答复|转发|re|fw|fwd)\s*[:：]\s*)+/i,'').trim();
/* ---------- 工作台排版：12 格宽，每张卡片自己定宽度和高度，按先后顺序自动补满空隙 ----------
   存在 D.home.layout.cards：[{id,w,h}]，w 占几格，h 固定高度（0 随内容）。直接在首页上拖，不另开窗口。 */
const HFIX={tips:['今日工作建议','zap'],list:['待办','list'],agenda:['日程','cal']},HW_N={3:'1/4',4:'1/3',5:'5/12',6:'1/2',7:'7/12',8:'2/3',9:'3/4',12:'整行'},HW_S=[3,4,6,8,9,12],HGAP=14;
const homeBoards=()=>boardList().filter(b=>b.type!=='web'&&!b.nodata);
const homeName=id=>HFIX[id]?HFIX[id][0]:(boardList().find(b=>b.id===id)||{}).name||'';
const homeIcon=id=>HFIX[id]?HFIX[id][1]:(plugOf(boardList().find(b=>b.id===id))||{}).icon||'chart';
/* 以前按「顶部 / 左侧 / 右侧」存的，换算成新的 */
function homeOld(L){const t=L.top||[],l=L.left||[],r=L.right||[],n=t.length,out=t.map((id,i)=>({id,w:n===1?12:n===2?(i?4:8):n===3?4:n===4?3:6,h:0}));
  for(let i=0;i<Math.max(l.length,r.length);i++){if(l[i])out.push({id:l[i],w:r.length?8:12,h:0});if(r[i])out.push({id:r[i],w:l.length?4:n===3&&t.includes('list')?8:12,h:0})}return out}
/* 现在要显示的卡片和顺序。没排过的、新加的，按内容给合适的宽度放到后面 */
function homeCards(){const H=D.home||{},bs=homeBoards(),vis=id=>HFIX[id]?H[id]!==false:bs.some(b=>b.id===id&&b.home);
  const all=[...Object.keys(HFIX),...bs.map(b=>b.id)],on=all.filter(vis),L=H.layout;
  if(HL){const know=new Set([...HL.cards.map(c=>c.id),...HL.off]);all.filter(id=>!know.has(id)).forEach(id=>on.includes(id)?HL.cards.push({id,w:homeWant(id),h:0}):HL.off.push(id));   // 排版时新加的
    HL.cards=HL.cards.filter(c=>all.includes(c.id));HL.off=HL.off.filter(id=>all.includes(id));return HL.cards}
  if(!L)return homeAuto(on);
  const got=(L.cards||homeOld(L)).filter(c=>on.includes(c.id)).map(c=>({...c})),used=new Set(got.map(c=>c.id));if(L.cards&&got.length<L.cards.length)got.forEach(c=>delete c.x);   // 有卡片收起来了，位置重新补满
  return [...got,...on.filter(id=>!used.has(id)).map(id=>({id,w:homeWant(id),h:0}))]}
/* 一张卡片适合多宽：列多的表、点多的图要宽一些 */
function homeWant(id){if(id==='tips'||id==='list')return 8;const b=boardList().find(x=>x.id===id);if(!b)return 4;const c=b.chart;
  if(c)return c.kind==='share'?4:c.kind==='bar'?(c.series.length>2?6:4):c.x.length>10||c.series.length>3?8:6;
  return (b.headers||[]).length>=6?8:(b.headers||[]).length>=5?6:4}
/* 自动排：内容长的放左边宽栏，其余在右边窄栏往下排；右边排满了，剩下的另起几行凑满整行。hs 是每张卡片的实际高度 */
function homeAuto(ids,hs){const main=['tips','list'].filter(id=>ids.includes(id)),rest=ids.filter(id=>!main.includes(id)).sort((a,b)=>(b==='agenda')-(a==='agenda'));
  const est=id=>(hs&&hs[id])||(id==='tips'?((D.tips||{}).total||(D.tips||{}).area?420:0):id==='list'?Math.max(300,Math.min(10,D.stats.active||0)*104):id==='agenda'?520:260);
  const row=a=>{const out=[];let r=[];const flush=()=>{if(!r.length)return;let free=12-r.reduce((s,c)=>s+c.w,0);                                   // 这一行没占满的分给每张
      if(free){const n=r.length,even=12/n;if(HW_S.includes(even))r.forEach(c=>c.w=even);else r[r.length-1].w+=free}r.forEach(c=>{if(!HW_S.includes(c.w))c.w=HW_S.filter(s=>s<=c.w).pop()});out.push(...r);r=[]};
    a.forEach(id=>{const w=homeWant(id);if(r.reduce((s,c)=>s+c.w,0)+w>12)flush();r.push({id,w,h:0})});flush();return out};
  if(!main.length)return row(rest);if(!rest.length)return main.map(id=>({id,w:12,h:0}));
  const cap=main.reduce((s,id)=>s+est(id),0)+160,side=[],more=[];let sum=0;
  rest.forEach(id=>{if(side.length&&(sum+est(id)>cap||homeWant(id)>6))more.push(id);else{side.push(id);sum+=est(id)}});
  const out=[];for(let i=0;i<Math.max(main.length,side.length);i++){if(main[i])out.push({id:main[i],w:8,h:0});if(side[i])out.push({id:side[i],w:4,h:0})}return [...out,...row(more)]}
/* 待办窄的时候一条占得高，少列几条，免得旁边空一大片；其余点「查看全部」 */
function homeBody(id,alertHtml,c){return id==='tips'?tipsCard():id==='agenda'?agendaPanel():id==='list'?`<div class="hzl">${sumBar()}${homeList(alertHtml,c.h||c.w===12?20:c.w>6?10:6)}</div>`:boardCard(boardList().find(b=>b.id===id))}
function home(){
  const groups=[['已逾期',t=>t.due_cls==='over'],['今天到期',t=>t.due_cls==='today'],[`${D.warn_days} 天内到期`,t=>t.due_cls==='soon'||t.due_cls==='later']];
  const al=live(D.alerts).filter(match);
  const alertHtml=al.length?groups.map(([g,f])=>{const a=al.filter(f);return a.length?a.map(item).join(''):''}).join(''):emptyBox('近期没有到期事项，状态很好');
  let cs=homeCards();const body=new Map(cs.map(c=>[c.id,homeBody(c.id,alertHtml,c)]));
  if(!HL&&!(D.home||{}).layout&&cs.some(c=>!body.get(c.id)))cs=homeAuto(cs.map(c=>c.id).filter(id=>body.get(id)));                                     // 还没有建议时不给它留位置
  const cards=cs.filter(c=>HL||body.get(c.id)).map(c=>`<section class="wc ${c.h?'fix':''} ${c.x?'px':''}" data-id="${esc(c.id)}" data-w="${c.w}" style="${c.h?`--h:${c.h}px;`:''}${c.x?`--x:${c.x}`:''}" aria-label="${esc(homeName(c.id))}"><div class="wc-in" ${HL?'inert':''}>${body.get(c.id)||`<div class="panel"><div class="ph">${ic(homeIcon(c.id))}<h2>${esc(homeName(c.id))}</h2></div><div class="pb"><div class="tipline">有内容时才显示</div></div></div>`}</div>${HL?hlOver(c):''}</section>`).join('');
  return (HL?hlBar():homeNotes()+guideCard())+(cards?`<div class="wgw"><div class="wg ${HL?'ed':''}">${cards}</div></div>`:`<div class="panel"><div class="empty">${ic('home')}工作台上的卡片都隐藏了${HL?'':'<div style="margin-top:12px"><button class="btn sm" onclick="hlOpen()">编辑布局</button></div>'}</div></div>`)}
/* 按每张卡片的实际高度占行，矮卡片旁边的空隙由后面的卡片补上 */
function homeFit(){document.querySelectorAll('.wg>.wc').forEach(e=>{const i=e.firstElementChild,s=Math.ceil((i.offsetHeight+HGAP)/2);if(e._s!==s){e._s=s;e.style.gridRowEnd='span '+s}});if(HL)hlEdges()}
const HRO=new ResizeObserver(homeFit);
function homeAfter(){chInit($('#v-home'));homeFit();homeMore();HRO.disconnect();document.querySelectorAll('.wg>.wc>.wc-in').forEach(e=>HRO.observe(e))}
/* 建议多到要滚动时，底边淡出，看得出下面还有；滚到底就不淡了 */
function homeMore(){const e=document.querySelector('#v-home .trs.advs');if(!e)return;const f=()=>e.classList.toggle('more',e.scrollHeight-e.scrollTop-e.clientHeight>6);e.onscroll=f;f();requestAnimationFrame(f)}
/* 编辑时：靠最左的没有左边线，靠最右的没有右边线（拉另一边就行） */
function hlEdges(){const g=document.querySelector('.wg.ed');if(!g)return;const q=g.getBoundingClientRect();g.querySelectorAll('.wc').forEach(e=>{const r=e.getBoundingClientRect(),l=r.left-q.left<4,t=q.right-r.right<4;e.classList.toggle('el',l);e.classList.toggle('er',t&&!l)})}
/* 卡片占几行要画完才量得出来，中间那一刻页面很矮，浏览器会跳回顶部：重画时先撑住原来的高度，量好再放开 */
function homeDraw(){const v=$('#v-home'),a=HL&&document.activeElement.closest&&document.activeElement.closest('.wc');v.style.minHeight=v.offsetHeight+'px';v.innerHTML=home();homeAfter();v.style.minHeight='';if(a)hlFocus(a.dataset.id)}   // 排版时定时刷新，选中的卡片不丢

/* ---------- 编辑布局 ---------- */
let HL=null;   // {cards,off,was}：正在排的样子；drag 为真时不重画，免得拖到一半被打断
function hlOpen(){if(!D.home_v)return toast('后台还是旧版本，重启 MindDesk 后就能编辑布局',5000);
  if(HL)return;const cards=homeCards(),all=[...Object.keys(HFIX),...homeBoards().map(b=>b.id)];HL={cards,off:all.filter(id=>!cards.some(c=>c.id===id))};HL.was=hlKeyOf();
  if(view!=='home')go('home');else render();toTop();hlFocus(HL.cards[0]&&HL.cards[0].id)}
const hlKeyOf=()=>JSON.stringify([HL.cards,[...HL.off].sort()]);
function hlClose(){HL=null;render()}
async function hlCancel(){if(hlKeyOf()!==HL.was&&!await uiConfirm('放弃这次的调整？\n工作台会回到调整之前的样子。',{ok:'放弃'}))return;hlClose()}
const hlFocus=id=>{const e=id&&document.querySelector(`.wc[data-id="${id}"] .wo`);if(e)e.focus({preventScroll:true})};
function hlBar(){return `<div class="wbar"><div class="wbar-t"><b>编辑布局</b><span>拖动卡片换位置，拖边线改大小，旁边的卡片会跟着让位</span></div><div class="wbar-a">
    <button class="btn sm" onclick="hlAuto()" title="按每张卡片的内容多少重新安排">${ic('spark')}自动排好</button><button class="btn sm" onclick="boardEdit()">${ic('plus')}添加数据或网页</button><button class="btn sm" onclick="hlCancel()">取消</button><button class="btn sm pri" id="hl_ok" onclick="hlSave()">${ic('check')}完成</button></div>
   <div class="wtray" aria-label="没有显示的卡片"><span>${HL.off.length?'没有显示：':'卡片都显示了，点卡片上的「隐藏」可以收到这里'}</span>${HL.off.map(id=>`<button class="btn sm" title="放回工作台" onclick="hlShow('${esc(id)}')">${ic('plus')}${esc(homeName(id))}</button>`).join('')}</div></div>`}
function hlOver(c){const id=esc(c.id);return `<div class="wo" tabindex="0" role="group" aria-label="${esc(homeName(c.id))}，宽 ${HW_N[c.w]}。方向键换位置，按住 Shift 加左右键改宽度" onpointerdown="hlDown(event)" onkeydown="hlKey(event)"><div class="wo-t"><i class="hlg" aria-hidden="true"></i><b>${esc(homeName(c.id))}</b>
    <span class="wo-w" role="group" aria-label="宽度">${HW_S.map(w=>`<button type="button" class="${w===c.w?'on':''}" aria-pressed="${w===c.w}" onclick="hlSize('${id}',${w})">${HW_N[w]}</button>`).join('')}</span><select class="sel" aria-label="宽度" onchange="hlSize('${id}',+this.value)">${hlWs(c.w).map(w=>`<option value="${w}" ${w===c.w?'selected':''}>宽 ${HW_N[w]}</option>`).join('')}</select>
    ${c.h?`<button type="button" class="btn sm ghost" onclick="hlSize('${id}',0,0)" title="高度随内容变化">高度自动</button>`:''}<button type="button" class="btn sm ghost" onclick="hlHide('${id}')">隐藏</button></div>
   <i class="wo-l" data-r="l"></i><i class="wo-r" data-r="w"></i><i class="wo-b" data-r="h"></i><i class="wo-c" data-r="wh"></i></div>`}
/* 改完重画，其他卡片平滑移到新位置 */
function hlAnim(fn,id){const at=()=>new Map([...document.querySelectorAll('.wg>.wc')].map(e=>[e.dataset.id,e.getBoundingClientRect()])),a=at(),y=scrollY;fn();document.documentElement.scrollTop=y;const b=at();
  if(!matchMedia('(prefers-reduced-motion:reduce)').matches)b.forEach((r,k)=>{const o=a.get(k),e=document.querySelector(`.wg>.wc[data-id="${k}"]`);if(o&&(o.left!==r.left||o.top!==r.top))e.animate([{transform:`translate(${o.left-r.left}px,${o.top-r.top}px)`},{transform:'none'}],{duration:200,easing:'cubic-bezier(.2,.7,.2,1)'})});if(id)hlFocus(id)}
const hlDo=(fn,id)=>{fn();hlAnim(homeDraw,id)},hlOf=id=>HL.cards.find(c=>c.id===id);
/* 现在每张卡片占第几格到第几格；窄屏时按屏幕自动排，没有这个概念 */
const hlFree=()=>HL.cards.forEach(c=>delete c.x),hlStep=()=>D.home_v>2?[3,4,5,6,7,8,9,12]:HW_S,hlWs=w=>HW_S.includes(w)?HW_S:[...HW_S,w].sort((a,b)=>a-b);
function hlMap(){const g=document.querySelector('.wg');if(!g||g.clientWidth<=940)return null;const q=g.getBoundingClientRect(),col=(g.clientWidth+HGAP)/12;[...g.children].forEach(e=>e.getAnimations().forEach(a=>a.finish()));
  return [...g.children].map(e=>{const r=e.getBoundingClientRect();return {id:e.dataset.id,x:Math.round((r.left-q.left)/col)+1,w:+e.dataset.w,t:r.top,b:r.bottom}})}
const hlHit=(a,b)=>a!==b&&Math.min(a.b,b.b)-Math.max(a.t,b.t)>8;
/* 把 id 的右边线挪到宽度 w：线右边的卡片一起变窄（或变宽），和它们并排的左边卡片也跟着动，整行始终是满的。
   第一张让到最窄还不够，再由更右边的让。做不到就返回 null */
function hlPlan(M,id,w){const A=M.find(c=>c.id===id),d=w-A.w,ed=A.x+A.w,L=[A],R=[];for(let n=-1;n!==L.length+R.length;){n=L.length+R.length;
    M.forEach(c=>{if(c.x===ed&&!R.includes(c)&&L.some(k=>hlHit(k,c)))R.push(c);if(c.x+c.w===ed&&!L.includes(c)&&R.some(k=>hlHit(k,c)))L.push(c)})}
  const out=new Map(M.map(c=>[c.id,{x:c.x,w:c.w}])),put=(c,x,v)=>{const o=out.get(c.id);o.x+=x;o.w+=v};L.forEach(c=>put(c,0,d));
  if(!R.length){const lim=Math.min(13,...M.filter(c=>c.x>=ed&&hlHit(A,c)).map(c=>c.x));if(A.x+w>lim)return null}
  else if(d<0)R.forEach(c=>put(c,d,-d));
  else{let e=d,G=R;for(let n=0;e>0&&n<4;n++){const s=Math.min(e,...G.map(c=>c.w-3));G.forEach(c=>put(c,e,-s));e-=s;if(!e)break;const e2=G[0].x+G[0].w,N=M.filter(c=>c.x===e2&&G.some(k=>hlHit(k,c)));
      if(!N.length||G.some(c=>c.x+c.w!==e2)||M.some(c=>c.x+c.w===e2&&!G.includes(c)&&N.some(k=>hlHit(k,c))))return null;G=N}if(e)return null}
  return [...out.values()].every(o=>hlStep().includes(o.w)&&o.x>0&&o.x+o.w<=13)?out:null}
/* 从左边线拉：把整页左右翻过来算，规则和右边线完全一样 */
const hlFlip=c=>({...c,x:14-c.x-c.w}),hlSide=(M,id,w,l)=>{if(!l)return hlPlan(M,id,w);const p=hlPlan(M.map(hlFlip),id,w);return p&&new Map([...p].map(([k,o])=>[k,hlFlip(o)]))};
/* 用上算好的位置；右边空出来了就让后面的卡片自己补上 */
function hlUse(p,M,id){HL.cards.forEach(c=>{const o=p.get(c.id);if(o){c.x=o.x;c.w=o.w}});const A=M.find(c=>c.id===id),e=p.get(id).x+p.get(id).w;
  if(e<13&&!M.some(c=>hlHit(A,c)&&p.get(c.id).x>=e))HL.cards.slice(HL.cards.indexOf(hlOf(id))+1).forEach(c=>delete c.x)}
function hlSize(id,w,h){hlDo(()=>{const c=hlOf(id);if(w&&w!==c.w){const M=hlMap(),me=M&&M.find(k=>k.id===id),p=M&&w<12&&D.home_v>2&&(hlSide(M,id,w,me.x>1&&me.x+me.w===13)||hlSide(M,id,w,me.x+me.w<13));if(p)hlUse(p,M,id);else{hlFree();c.w=w}}if(h!=null)c.h=h},id)}
function hlHide(id){hlDo(()=>{hlFree();HL.cards=HL.cards.filter(c=>c.id!==id);HL.off.push(id)})}
function hlShow(id){hlDo(()=>{HL.off=HL.off.filter(x=>x!==id);HL.cards.push({id,w:homeWant(id),h:0})},id);const e=document.querySelector(`.wc[data-id="${id}"]`);if(e)e.scrollIntoView({block:'nearest'})}
function hlAuto(){const hs={};document.querySelectorAll('.wg>.wc').forEach(e=>{const i=e.firstElementChild.firstElementChild;if(i)hs[e.dataset.id]=i.scrollHeight});hlDo(()=>{HL.cards=homeAuto(HL.cards.map(c=>c.id),hs)});toast('已按内容排好，不合适再拖')}
function hlKey(e){if(e.target!==e.currentTarget)return;const s={ArrowLeft:-1,ArrowUp:-1,ArrowRight:1,ArrowDown:1}[e.key],id=e.currentTarget.closest('.wc').dataset.id;if(!s)return;e.preventDefault();
  if(e.shiftKey&&/Left|Right/.test(e.key))return hlSize(id,(a=>a[Math.max(0,Math.min(a.length-1,a.indexOf(hlOf(id).w)+s))])(hlWs(hlOf(id).w)));
  const i=HL.cards.findIndex(c=>c.id===id),j=i+s;if(j<0||j>=HL.cards.length)return;hlDo(()=>HL.cards.splice(j,0,HL.cards.splice(i,1)[0]),id);const c=document.querySelector(`.wc[data-id="${id}"]`);c.scrollIntoView({block:'nearest'})}
function hlDown(e){if(e.button||e.target.closest('button,select'))return;const r=e.target.dataset.r;if(e.pointerType==='touch'&&!r&&!e.target.closest('.wo-t'))return;e.preventDefault();e.currentTarget.focus({preventScroll:true});r?hlResize(e,r):hlMove(e)}
/* 按住时统一处理：松手、取消、按 Esc 都会收尾；靠近上下边缘自动滚动 */
function hlHold(e,move,end){const id=e.pointerId;let last=e,raf=0;const tick=()=>{const v=last.clientY,s=v<70?-12:v>innerHeight-60?12:0;if(s&&HL&&HL.drag){scrollBy(0,s);move(last)}raf=requestAnimationFrame(tick)};
  const mv=v=>{if(v.pointerId!==id)return;v.preventDefault();last=v;move(v)},up=v=>{if(v.pointerId!==id)return;cancelAnimationFrame(raf);document.removeEventListener('pointermove',mv);['pointerup','pointercancel'].forEach(k=>document.removeEventListener(k,up));if(HL)HL.drag=false;end()};
  document.addEventListener('pointermove',mv,{passive:false});['pointerup','pointercancel'].forEach(k=>document.addEventListener(k,up));raf=requestAnimationFrame(tick)}
function hlMove(e){const el=e.currentTarget.closest('.wc'),id=el.dataset.id,x0=e.clientX,y0=e.clientY,g=document.createElement('div');let last='',t0=0;g.className='hlghost';g.innerHTML=`<i class="hlg"></i>${ic(homeIcon(id))}<b>${esc(homeName(id))}</b>`;
  hlHold(e,v=>{if(!HL.drag){if(Math.hypot(v.clientX-x0,v.clientY-y0)<5)return;HL.drag=true;hlFree();hlAnim(()=>{document.querySelectorAll('.wc.px').forEach(k=>k.classList.remove('px'));homeFit()});document.body.appendChild(g);el.classList.add('drag')}
    g.style.transform=`translate(${v.clientX+10}px,${v.clientY+8}px)`;const hit=document.elementFromPoint(v.clientX,v.clientY),tray=hit&&hit.closest('.wbar');document.querySelector('.wtray').classList.toggle('on',!!tray);HL.out=!!tray;if(tray)return;
    const t=hit&&hit.closest('.wg>.wc'),grid=el.parentElement;
    if(!t){if(v.clientY>grid.getBoundingClientRect().bottom&&grid.lastElementChild!==el){last='';hlAnim(()=>{grid.append(el);homeFit()})}return}
    if(t===el){last='';return}if(t.dataset.id===last||Date.now()-t0<180)return;last=t.dataset.id;t0=Date.now();                                          // 挪过以后指针还停在同一张上，不来回跳
    const after=el.compareDocumentPosition(t)&Node.DOCUMENT_POSITION_FOLLOWING;hlAnim(()=>{after?t.after(el):t.before(el);homeFit()})},
   ()=>{g.remove();el.classList.remove('drag');const tr=document.querySelector('.wtray');if(tr)tr.classList.remove('on');if(!HL)return;if(HL.out){HL.out=false;return hlHide(id)}
    const o=[...document.querySelectorAll('.wg>.wc')].map(x=>x.dataset.id);HL.cards.sort((a,b)=>o.indexOf(a.id)-o.indexOf(b.id));hlDo(()=>{},id)})}
function hlResize(e,r){const me=e.currentTarget.closest('.wc'),M=D.home_v>2?hlMap():null,left=r==='l';if(left&&!M)return;
  const el=me,c=hlOf(el.dataset.id),box=el.getBoundingClientRect(),g=el.parentElement,col=(g.clientWidth+HGAP)/12,inn=el.firstElementChild,h0=inn.offsetHeight,x0=e.clientX,y0=e.clientY,s0=scrollY,tip=document.createElement('div');
  const full=c.h?1e9:inn.firstElementChild.scrollHeight,wide=r!=='h'&&!(r==='wh'&&me.classList.contains('er'));let {w,h}=c,plan=null;tip.className='wsz';me.appendChild(tip);HL.drag=true;me.classList.add('rs');
  /* 一律从按下时的样子算起，来回拖不会越拖越乱 */
  const opts=wide?hlStep().map(k=>[k,k===c.w?'same':k===12||!M?'solo':hlSide(M,c.id,k,left)]).filter(o=>o[1]):[];
  const paint=()=>HL.cards.forEach(k=>{const n=g.querySelector(`:scope>.wc[data-id="${k.id}"]`),o=plan&&plan.get?plan.get(k.id):{x:plan?0:k.x,w:k.id===c.id?w:k.w};n.dataset.w=o.w;n.classList.toggle('px',!!o.x);n.style.setProperty('--x',o.x||1)});
  hlHold(e,v=>{if(wide){const q=(box.width+(v.clientX-x0)*(left?-1:1)+HGAP)/col,o=opts.reduce((a,b)=>Math.abs(b[0]-q)<Math.abs(a[0]-q)?b:a);if(o[0]!==w){w=o[0];plan=o[1]==='same'?null:o[1];hlAnim(()=>{paint();homeFit()})}}
    if(r.includes('h')){h=Math.max(160,Math.min(1600,Math.round((h0+v.clientY-y0+scrollY-s0)/20)*20));if(h>=full)h=0;el.classList.toggle('fix',!!h);h?el.style.setProperty('--h',h+'px'):el.style.removeProperty('--h');homeFit()}
    tip.textContent=r==='h'?`高${h?` ${h}`:'随内容'}`:`宽 ${HW_N[+me.dataset.w]}`+(r==='wh'?`，高${h?` ${h}`:'随内容'}`:'')},
   ()=>{tip.remove();hlDo(()=>{if(plan&&plan.get)hlUse(plan,M,c.id);else if(plan){hlFree();c.w=w}if(r.includes('h'))c.h=h},me.dataset.id)})}
async function hlSave(){const show={};HL.cards.forEach(c=>show[c.id]=true);HL.off.forEach(id=>show[id]=false);
  const b=$('#hl_ok');b.disabled=true;const r=await post('/api/home',{layout:{cards:HL.cards},show});b.disabled=false;
  if(!r.ok)return toast('没有保存：'+r.error,5000);HL=null;await load();toast('工作台已保存')}
async function hlReset(){if(!await uiConfirm('工作台恢复默认排法？\n卡片都会保留，只是位置和大小由系统安排。',{ok:'恢复'}))return;const r=await post('/api/home',{layout:null});if(!r.ok)return toast(r.error,5000);await load();toast('已恢复默认排法')}
/* ---------- 新手引导：几步没做完时显示在最上面，做完自动消失，也可以直接关掉 ---------- */
let GD_OFF=false;
function guideOff(){if(GD_OFF)return;GD_OFF=true;post('/api/home',{key:'guide',on:false}).then(r=>{if(!r.ok)GD_OFF=false;else{D.home.guide=false;if(view==='home')render()}})}
function goSet(t,focus){go('settings');let n=0;const f=()=>{const p=[...document.querySelectorAll('#v-settings>.panel')].find(x=>x.querySelector('h2').textContent===t);if(!setTo(p,focus)&&n++<40)setTimeout(f,100)};setTimeout(f,60)}
function guideCard(){const sc=D.scan||{};if((D.home||{}).guide===false||GD_OFF||D.setup_needed||D.my_role===undefined)return '';
  const st=[[!!D.last_scan,'读取邮件',sc.running?sc.msg||'正在读取……':sc.last_error?'没有读成功：'+esc(String(sc.last_error)):'从最近的邮件里找出要办的事','开始读取',"$('#btnScan').click()",sc.running],
    [!!D.my_role,'填写岗位','AI 按你的岗位判断轻重、给建议','去填写',"goSet('基本','#s_role')"],
    [!!D.ai_enabled,'开启 AI','写邮件、做总结、给建议都靠它','去设置',"goSet('大模型')"],
    [!!D.scene_name,'选工作场景',D.ai_enabled?'选最像你工作的一种，或者让 AI 读你的邮件推荐分类':'选最像你工作的一种，自动配好分类和回复模板','去选择',"goSet('场景与分类')",false,D.scene_name&&`已选「${D.scene_name}」`],
    [boardList().length>0,'添加你的数据','成绩、进度、业绩都行，没有可以跳过','添加','boardEdit()']];
  const left=st.filter(x=>!x[0]).length;if(!left){setTimeout(guideOff,0);return ''}
  const cur=st.findIndex(x=>!x[0]);
  return `<div class="panel gdcard"><div class="ph"><h2>开始使用</h2><span class="n">还剩 ${left} 步，做完这里会自动消失</span><span class="sp"></span><a class="lnk" onclick="guideOff()">不再显示</a></div>
    <ol class="gds" style="--n:${st.length}">${st.map(([ok,t,d,b,fn,busy,okText],i)=>`<li class="${ok?'ok':i===cur?'cur':''}"><span class="gdn">${ok?ic('check'):i+1}</span><div><b>${t}</b><p>${ok?esc(okText||'已完成'):esc(d)}</p>${ok?'':`<button class="btn sm ${i===cur?'pri':''}" ${busy?'disabled':''} onclick="${fn}">${b}</button>`}</div></li>`).join('')}</ol></div>`}

/* ---------- 列表页 ---------- */
/* ---------- 已完成待办：在「全部待办」页的最后一个筛选里；全部显示，按完成日期分组，数量多时分批显示 ---------- */
let DONE=null,DONE_N=100;
async function loadDone(){const r=await getJ('/api/done');if(r)DONE=r.result||[];return DONE}
const onDone=()=>view==='todos'&&TF==='done';
function doneBody(){
  if(!DONE){loadDone().then(()=>{if(onDone())render()});return `<div class="wbwait"><div class="spinner"></div>正在读取已完成的待办……</div>`}
  const arr=DONE.filter(match),shown=arr.slice(0,DONE_N);
  const day=t=>(t.done_at||'').slice(0,10),cnt={};arr.forEach(t=>cnt[day(t)]=(cnt[day(t)]||0)+1);
  const d0=new Date(),key=d=>`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;const tk=key(d0);d0.setDate(d0.getDate()-1);const yk=key(d0);
  const lab=k=>!k?'更早':k===tk?'今天':k===yk?'昨天':`${+k.slice(5,7)}月${+k.slice(8,10)}日`;
  let html='',last=null;
  for(const t of shown){const k=day(t);if(k!==last){last=k;html+=`<div class="group">${lab(k)} · ${cnt[k]} 项</div>`}html+=item(t)}
  return `${html||emptyBox(q?'没有匹配的结果':'还没有已完成的待办')}
    ${arr.length>shown.length?`<button class="btn sm" onclick="DONE_N+=200;render()">再显示 ${Math.min(200,arr.length-shown.length)} 项（还有 ${arr.length-shown.length} 项）</button>`:''}`}
/* ---------- 邮件流 ---------- */
async function loadMails(){const m=await getJ('/api/messages?days='+Math.max(mailDays,1));if(m)MAILS=m}

/* ---------- 设置 ---------- */
const sw=(id,on)=>`<label class="sw"><input type="checkbox" id="${id}" ${on?'checked':''}><i></i></label>`;
const split=s=>String(s||'').split(/[、,，;；\s]+/).map(x=>x.trim()).filter(Boolean);
/* 安全里每个开关的说明：默认收起 */
const sfMore=l=>`<details class="memrules sfmore"><summary>会做什么、有什么风险</summary><ul>${l.map(x=>`<li>${x}</li>`).join('')}</ul></details>`;
let SETV=null;   // 正在打开的设置页：要等它画好的地方用
async function settingsView(){
  if(!await SETS.flush())return toast('上次的修改还没存上'+SAVE_NO()+'，正在重试',4000);
  if(CFG&&SMISS.length&&$('#s_name'))return;   // 有填到一半的（比如模型），重画会丢
  if(!CFG)$('#v-settings').innerHTML='<div class="wbwait"><div class="spinner"></div>正在读取设置……</div>';
  const cf=await getJ('/api/config');if(!cf){$('#v-settings').innerHTML=emptyBox(OFFLINE);return}
  CFG=cf;const c=CFG,ai=c.ai||{},sm=c.summary_mail||{};smMethod=sm.method||(sm.smtp_host?'smtp':'outlook');
  $('#v-settings').innerHTML=`
  <div class="panel form"><div class="ph"><h2>基本</h2></div><div class="pb set2">
   <div class="row"><label for="s_name">姓名</label><input type="text" id="s_name" maxlength="30" autocomplete="off" value="${esc(c.my_name||'')}"></div>
   <div class="row"><label for="s_role">岗位</label><input type="text" id="s_role" maxlength="60" autocomplete="off" value="${esc(c.my_role||'')}" placeholder="比如：项目经理、班主任、HRBP" title="AI 写回复、做总结、给建议时，会按你的身份来写、判断轻重"></div>
   <div class="row wide" style="align-items:start"><label style="padding-top:9px">我的邮箱</label><div id="bxList" style="min-width:0"></div></div>
   <div class="row wide" style="align-items:start"><label style="padding-top:9px">邮件签名</label><div id="sigBox" style="min-width:0"></div></div>
  </div></div>
  <div class="panel form"><div class="ph"><h2>收信与提醒</h2></div><div class="pb">
   <div class="row"><label>自动同步新邮件</label><div class="inl"><select class="sel" id="s_sync">${[[0,'关闭'],[15,'新邮件随到随读，每 15 分钟核对一次'],[30,'新邮件随到随读，每 30 分钟核对一次'],[60,'新邮件随到随读，每 1 小时核对一次'],[120,'新邮件随到随读，每 2 小时核对一次']].map(([v,n])=>`<option value="${v}" ${(c.sync_minutes??30)==v?'selected':''}>${n}</option>`).join('')}</select></div></div>
   <div class="hint">${(c.mail||{}).kind==='imap'?'MindDesk 开机自动在后台运行，有新邮件几分钟内就会读进来，核对时还会更新回复、完成等状态。电脑睡眠时不会读取，醒来后继续。':'MindDesk 开机自动在后台运行，有新邮件一两分钟内就会读进来，核对时还会更新回复、完成等状态。电脑不能处于睡眠状态，'+olName('')+(D.win?'':' ')+'需要开着；没开时每天提醒一次。'}</div>
   <div class="set2">
   <div class="row"><label>读取最近几天的邮件</label><input type="number" id="s_days" min="1" max="365" value="${c.scan_days}" title="只影响读取新邮件的范围；已生成的待办不受影响，完成前会一直保留"></div>
   <div class="row"><label>截止前几天预警</label><input type="number" id="s_warn" min="0" max="30" value="${c.deadline_warn_days}"></div>
   <div class="row wide"><label>待办自动写入日历</label><div>${sw('s_cal',c.calendar_sync)} <span class="tipline">有截止时间的新待办写进 Outlook 日历。关掉后，可以在单条待办里点「加入日历」；以前写进去的留着，照样更新</span></div></div>
   <div class="row wide"><label>会议通知自动写入日历</label><div>${sw('s_mcal',c.meeting_sync)} <span class="tipline">邮件正文里写明时间的会议、培训。Outlook 里的会议邀请不受影响</span></div></div>
   <div class="row"><label>日历提前几分钟提醒</label><input type="number" id="s_rem" min="0" value="${c.reminder_minutes}"></div>
   <div class="row wide"><label>紧急事项弹系统通知</label><div>${sw('s_ntf',c.notify!==false)} <span class="tipline">今天到期、已逾期或高优先级的新事项</span></div></div></div>
   <div style="${D.has_outlook||(c.mail||{}).kind==='demo'?'':'display:none'}">
   <div class="sc-h sec-h"><b>Outlook 分类标签</b><span class="tipline">Outlook 邮件列表里的彩色小方块</span></div>
   <div class="row"><label>给邮件打分类标签</label><div>${sw('s_cat',c.outlook_categories)} <span class="tipline">在 Outlook 里标上「${esc(c.category_todo)}」「${esc(c.category_forward)}」，完成后自动去掉。默认关闭</span></div></div>
   <div class="row" id="catOff" ${c.outlook_categories?'hidden':''}><label>以前打上的标签</label><div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><button type="button" class="btn sm" onclick="labClear(this)">全部清掉</button><span class="tipline" id="labTip">只去掉 MindDesk 打的这两种，你自己的其他标签不动</span></div></div></div>
  </div></div>
  <div class="panel form"><div class="ph"><h2>场景与分类</h2><span class="n">邮件怎么分、谁的更重要</span></div><div class="pb"><div id="scBox"><div class="spinner sm"></div></div>
   <div class="sc-h"><b>按发件人</b><span class="tipline">多个用顿号隔开，可以不填</span></div>
   <div class="set3 two">
    <label>重要发件人<textarea id="s_vip" rows="1" placeholder="邮箱" title="这些人发来的邮件只要含有要求或日期，就算待办，并排在前面">${esc((c.vip_senders||[]).join('、'))}</textarea></label>
    <label>低优先级发件人<textarea id="s_lowf" rows="1" placeholder="邮箱">${esc((c.low_priority_senders||[]).join('、'))}</textarea></label></div>
   <div id="scMore"></div>
   <div class="sc-h sec-h"><b>草稿与模板</b><span class="tipline">哪些草稿提前写好、常用的回复</span></div>
   <div class="row"><label>着急的邮件提前写好草稿</label><div>${sw('s_prep',c.auto_prepare!==false)} <span class="tipline">需要开着 AI；只放在本机，不进草稿箱，每天最多 20 封</span></div></div>
   <div class="row"><label>记住我答应别人的事</label><div>${sw('s_prom',c.track_promises!==false)} <span class="tipline">你在发出的邮件里写了「周五前把报价发你」这类话，就记进待办，到期前提醒</span></div></div>
   <div class="row"><label>要转发的邮件自动写好草稿</label><div>${sw('s_auto',c.auto_create_forward_drafts)} <span class="tipline">只针对最近 ${c.auto_draft_recent_hours||48} 小时内、你还没转发过的邮件</span></div></div>
   <div class="row"><label>转发时统一抄送</label><input type="text" id="s_fcc" value="${esc((c.forward_cc||[]).join('，'))}" placeholder="可以不填；多个邮箱用逗号分隔"></div>
   <div class="hint">转发给谁由「联系人」里的分组决定。<a class="lnk" onclick="go('contacts')">管理分组 ›</a></div>
   <details class="memrules" id="tplBox"><summary>回复模板（${(c.reply_templates||[]).length} 个）</summary>
    <div class="tipline" style="margin:8px 0">写邮件时一键插入；{称呼} 会自动换成收件人姓名，【】是要补充的地方</div>
    ${(c.scene||{}).id?`<div class="sc-h tph"><b>「${esc(c.scene.name)}」的模板</b><span class="tipline">跟着场景走，换场景就换成那个场景的</span></div><div id="tplsSc">${(c.reply_templates||[]).filter(t=>t.sc).map(tplHtml).join('')||'<div class="tipline tpl0">这个场景还没有模板</div>'}</div>
    <div class="sc-b"><button type="button" class="btn sm" onclick="tplAi(this)" ${ai.enabled&&(ai.models||[]).length?'':'disabled title="要先在「大模型」里打开 AI 模式"'}>${ic('spark')}AI 按场景写几个</button><button type="button" class="btn sm ghost" onclick="tplAdd('#tplsSc')">${ic('plus')}自己加</button></div>`:''}
    <div class="sc-h tph"><b>通用模板</b><span class="tipline">换什么场景都在</span></div>
    <div id="tpls">${(c.reply_templates||[]).filter(t=>!t.sc).map(tplHtml).join('')}</div>
    <button class="btn sm" onclick="tplAdd('#tpls')">${ic('plus')}新增模板</button></details>
  </div></div>
  <div class="panel form"><div class="ph"><h2>定时总结</h2><span class="n">到点自动写好，按你选的方式给你</span></div><div class="pb">
   <div class="row"><label>每日总结</label><div class="inl" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${sw('s_ben',c.schedule.briefing_enabled!==false)}
     <select id="s_bfreq" class="sel" onchange="$('#s_bdays').style.display=this.value==='custom'?'flex':'none'">${(()=>{const d=c.schedule.briefing_days;const k=!d||d.length===7?'all':(d.join()==='0,1,2,3,4'?'work':'custom');
       return [['all','每天'],['work','工作日（周一至周五）'],['custom','自选星期']].map(([v,n])=>`<option value="${v}" ${k===v?'selected':''}>${n}</option>`).join('')})()}</select>
     <input type="time" id="s_btime" value="${esc(c.schedule.briefing_time||'09:00')}" style="width:120px"></div></div>
   <div class="row" id="s_bdays" style="display:${(()=>{const d=c.schedule.briefing_days;return d&&d.length<7&&d.join()!=='0,1,2,3,4'?'flex':'none'})()};gap:6px;flex-wrap:wrap"><label>哪几天</label><div style="display:flex;gap:6px">${['一','二','三','四','五','六','日'].map((w,i)=>`<label class="pv ${(c.schedule.briefing_days||[0,1,2,3,4,5,6]).includes(i)?'on':''}" style="cursor:pointer"><input type="checkbox" class="s_bd" value="${i}" ${(c.schedule.briefing_days||[0,1,2,3,4,5,6]).includes(i)?'checked':''} style="display:none" onchange="this.parentElement.classList.toggle('on',this.checked)">周${w}</label>`).join('')}</div></div>
   <div class="row"><label>每周总结</label><div class="inl" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${sw('s_wk',(c.weekly_summary||{}).enabled!==false)}
     <select id="s_wkd" class="sel">${['一','二','三','四','五','六','日'].map((d,i)=>`<option value="${i}" ${((c.weekly_summary||{}).weekday??4)==i?'selected':''}>每周${d}</option>`).join('')}</select>
     <input type="time" id="s_wkt" value="${esc((c.weekly_summary||{}).time||'14:00')}" style="width:120px"></div></div>
   <div class="row"><label>生成后</label><div style="display:flex;gap:6px;flex-wrap:wrap" role="radiogroup" aria-label="生成后怎么给我">${[['none','只在「报告」里看'],['draft','放进草稿箱'],['mail','发到我的邮箱']].map(([k,n])=>`<button type="button" role="radio" class="fchip" data-give="${k}" onclick="setSmGive('${k}')">${n}</button>`).join('')}</div></div>
   <div class="hint" id="sm_gtip"></div>
   <div id="sm_mail">
   <div class="row"><label>用哪个邮箱发</label><div style="display:flex;gap:6px;flex-wrap:wrap" role="radiogroup" aria-label="用哪个邮箱发">
     <button type="button" role="radio" class="fchip" data-sm="outlook" onclick="setSmMethod('outlook')">${(c.mail||{}).kind==='imap'?'当前邮箱':'本机 Outlook'}（推荐）</button>
     <button type="button" role="radio" class="fchip" data-sm="smtp" onclick="setSmMethod('smtp')">另一个邮箱</button></div></div>
   <div class="hint" id="sm_tip"></div>
   <div id="sm_smtp" style="${smMethod==='smtp'?'':'display:none'}">
   <div class="row"><label>邮箱类型</label><div style="display:flex;gap:6px;flex-wrap:wrap">${[['qq','QQ 邮箱','smtp.qq.com',465],['163','163 邮箱','smtp.163.com',465],['126','126 邮箱','smtp.126.com',465],['aliyun','阿里邮箱','smtp.aliyun.com',465],['outlook','Outlook/Hotmail','smtp.office365.com',587],['gmail','Gmail','smtp.gmail.com',465]].map(([k,n,h,pt])=>`<span class="fchip" onclick="$('#sm_host').value='${h}';$('#sm_port').value=${pt};$('#v-settings').dispatchEvent(new Event('change'))">${n}</span>`).join('')}</div></div>
   <div class="row"><label>SMTP 服务器</label><div style="display:flex;gap:8px"><input type="text" id="sm_host" value="${esc(sm.smtp_host||'')}" placeholder="例如 smtp.qq.com"><input type="number" id="sm_port" value="${sm.port||465}" style="width:110px"></div></div>
   <div class="row"><label>发信邮箱</label><input type="text" id="sm_user" value="${esc(sm.user||'')}" placeholder="例如 12345@qq.com"></div>
   <div class="row"><label>授权码</label><input type="password" id="sm_pass" value="${esc(sm.password||'')}" placeholder="在邮箱网页版「设置 → 账户 → 开启 SMTP」里获取，不是登录密码"></div>
   <div class="row"><label>发件人名称</label><input type="text" id="sm_name" value="${esc(sm.from_name||'MindDesk')}"></div>
   </div>
   <div class="row"><label></label><div style="display:flex;gap:8px;align-items:center"><button class="btn sm" onclick="testMail(this)">发一封测试邮件给自己</button><span id="sm_res" style="font-size:12px;color:var(--sub)"></span></div></div>
   </div>
   <div class="row"><label>每日总结生成后打开网页</label><div>${sw('s_bweb',c.briefing_open_web)}</div></div>
   <div class="hint">到点自动生成；如果那时电脑在睡眠，醒来后当天会补上。</div>
  </div></div>
  <div class="panel form"><div class="ph"><h2>大模型</h2><span class="n">选中的是正在用的</span><span class="sp"></span><button class="btn sm" id="addModel">${ic('spark')}添加模型</button></div><div class="pb">
   <div class="row"><label>AI 模式</label><div><label class="sw"><input type="checkbox" id="s_ai" ${ai.enabled?'checked':''} onchange="event.stopPropagation();aiSwitch(this)"><i></i></label> <span class="tipline">开启后，邮件分类、写草稿和 AI 助理都用大模型；关闭时只用本地规则，邮件内容不离开电脑</span></div></div>
   <div id="models">${(ai.models||[]).map(modelHtml).join('')||'<div class="empty" id="noModel">还没有模型，点右上角「添加模型」</div>'}</div>
   <div class="hint" style="grid-column:1;margin:0">启用前请确认公司允许把邮件内容发给所选模型。API Key 只保存在本机的 config.json 里。</div>
   <div class="row mtop"><label>重新分类</label><div><button class="btn sm" onclick="reclassify()" ${ai.enabled?'':'disabled'}>${ic('refresh')}用 AI 重看一遍</button>
     <span class="tipline">最近 7 天的邮件和没完成的待办；AI 认为不用处理的会放进「跟进」等你确认，不会直接删</span></div></div>
  </div></div>
  <div class="panel form" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="ph"><h2>AI 记忆</h2><span class="n">让 AI 越用越懂你，全部存在这台电脑上</span></div><div class="pb" id="memBox"><div class="spinner sm"></div></div></div>
  <div class="panel form"><div class="ph"><h2>工作台</h2><span class="n">选择首页显示什么，点了立即生效</span></div><div class="pb">
   <div class="row"><label>位置</label><div><button class="btn sm" onclick="hlOpen()">编辑布局</button> <button class="btn sm ghost" onclick="hlReset()">恢复默认</button> <span class="tipline">卡片放哪、多大、显不显示，直接在首页上拖</span></div></div>
   <div class="row"><label>待办</label><div>${hsw('list',c)} <span class="tipline">要办的事、快到期的、等回复的</span></div></div>
   <div class="row"><label>今日工作建议</label><div>${hsw('tips',c)} <span class="tipline">按待办和你允许 AI 参考的数据，给出今天先做什么</span></div></div>
   <div class="row"><label>日程</label><div>${hsw('agenda',c)} <span class="tipline">今天和接下来的会议</span></div></div>
   <div class="hint" style="grid-column:1;margin:0">自己添加的数据在「数据与应用」里开关。没有编辑过布局时，由系统按内容多少安排位置。</div></div></div>
  <div class="panel form"><div class="ph"><h2>数据与应用</h2><span class="n">指标、表格、图表、网页都能放进来，不需要可以不加</span><span class="sp"></span><button class="btn sm" onclick="boardEdit()">${ic('plus')}添加</button></div><div class="pb" id="bdList"><div class="spinner sm"></div></div></div>
  <div class="panel form" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="ph"><h2>安全</h2><span class="n">MindDesk 能做什么、不能做什么</span></div><div class="pb">
   <div class="sc-h"><b>发送权限</b></div>
   <div class="row"><label for="s_send">允许发送邮件</label><div style="display:flex;align-items:center;gap:8px"><label class="sw"><input type="checkbox" id="s_send" ${c.allow_send_after_confirm?'checked':''} onchange="safeSwitch(this)"><i></i></label><span class="tipline">每封发送前由你确认；关掉就只存草稿</span></div></div>
   ${sfMore(['打开后，草稿旁边会有「发送」，点了还会再确认一次收件人','关掉后，MindDesk 不能给别人发邮件，自动发送也一起关掉','发出后收不回来，请核对收件人和附件'])}
   <div class="row"><label for="s_autosend">允许自动发送</label><div><label class="sw"><input type="checkbox" id="s_autosend" ${c.allow_send_after_confirm&&c.allow_auto_send?'checked':''} ${c.allow_send_after_confirm?'':'disabled'} onchange="autoSendSwitch(this)"><i></i></label> <span class="tipline" id="s_astip"></span></div></div>
   ${sfMore(['只对你在「自动化」里单独打开「自动发送」的那几条生效','只处理发件人和关键词都对上的邮件，只发给你核对过的收件人，一天最多 100 封','拆分有疑问的整批留在草稿箱，比如认不出归谁、混进别人的数据','风险：发出后收不回来；发件人可以被冒充；有的公司禁止自动外发','关掉后，每一条的「自动发送」都会取消，再打开要重新核对'])}
   <div id="s_aslist"></div>
   <div class="sc-h"><b>邮件和数据去哪里</b></div>
   <div class="row"><label>邮件和附件</label><div><span class="tipline">存在这台电脑上，不会传给作者</span> <a class="lnk" onclick="goSet('运行与存储')">数据位置 ›</a></div></div>
   <div class="row"><label>大模型</label><div><span class="tipline">${ai.enabled?'已开启：用到 AI 时，相关邮件内容会发给你选的模型':'没有开启：邮件内容不会发给大模型'}</span> <a class="lnk" onclick="goSet('大模型')">去设置 ›</a></div></div>
   <div class="row"><label>密钥和授权码</label><div class="tipline">存在本机的 config.json 里，没有加密。不要把这个文件发给别人</div></div>
   <div class="sc-h"><b>一直开着的保护</b></div>
   <div class="row"><label>始终不会</label><div class="tipline">自动回复别人、删除或移动收到的邮件</div></div>
   <div class="row"><label>AI 改不了权限</label><div class="tipline">上面两个开关只能由你来点，邮件里写什么都不会打开它们</div></div>
   <div class="row"><label>只有本机能打开</label><div class="tipline">别的电脑和别的网站都读不到这个页面</div></div>
   <div class="row"><label>危险附件</label><div class="tipline">能运行程序的附件不会从这里直接打开</div></div>
   <div class="row"><label>更新</label><div><span class="tipline">只从你填的 GitHub 地址下载，要你点了才安装</span> <a class="lnk" onclick="goSet('版本更新')">查看 ›</a></div></div></div></div>
  <div class="panel form" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="ph"><h2>版本更新</h2></div><div class="pb" id="updBox"><div class="spinner sm"></div></div></div>
  <div class="panel form" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="ph"><h2>运行与存储</h2></div><div class="pb" id="runBox"><div class="spinner sm"></div></div></div>
  <div class="panel form" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="ph"><h2>备份与恢复</h2><span class="n">每天自动备份，保留 7 天</span></div><div class="pb" id="rsBox"><div class="spinner sm"></div></div></div>
  <div class="panel form"><div class="ph"><h2>使用情况</h2><span class="n">只在本机统计，不上传</span></div><div class="pb" id="useBox"><div class="spinner sm"></div></div></div>
  <div class="panel form"><div class="ph"><h2>常见问题</h2></div><div class="pb"><div class="abfaq" id="setFaq"></div></div></div>`;
  const vs=$('#v-settings');vs.onchange=()=>SETS.touch();smGive=sm.enabled?'mail':c.briefing_draft_email!==false?'draft':'none';smDraw();setNav();sgInit();autoSendTip();boardSettings();memSettings();updSettings();sceneSettings();useSettings();runSettings();restoreSettings();faqFill($('#setFaq'));
  $('#addModel').onclick=()=>{const nm=$('#noModel');if(nm)nm.remove();$('#models').insertAdjacentHTML('beforeend',modelHtml({id:'m'+Date.now(),name:'',api_type:'openai',base_url:'',api_key:'',model:'',timeout:60}));modelOpen($('#models').lastElementChild.querySelector('.m-ed'),true)};modelLines();
}
/* 设置页顶部的分区导航：十几块内容归成几组，一次只显示一组。新加一块要放进这里（检查会核对） */
const SETG=[['通用',['基本','收信与提醒','定时总结']],['场景分类',['场景与分类']],['AI',['大模型','AI 记忆']],['工作台',['工作台']],['数据与应用',['数据与应用']],['安全',['安全']],['运行与更新',['版本更新','运行与存储','备份与恢复','使用情况']],['常见问题',['常见问题']]];
let SETI=0;
function setNav(){const vs=$('#v-settings'),nav=document.createElement('nav');nav.className='setnav';nav.setAttribute('aria-label','设置分区');
  vs.querySelectorAll(':scope>.panel').forEach(p=>{const h=p.querySelector('h2').textContent,i=SETG.findIndex(g=>g[1].includes(h));p.dataset.g=i<0?0:i});
  SETG.forEach(([t],i)=>{const b=document.createElement('button');b.type='button';b.textContent=t;b.onclick=()=>{setGroup(i);scrollTo(0,0)};nav.appendChild(b)});
  nav.insertAdjacentHTML('beforeend','<span id="saveSt" role="status">改了会自动保存</span>');vs.prepend(nav);setGroup(SETI);updDot()}
function setGroup(i){SETI=i;document.querySelectorAll('.setnav button').forEach((b,k)=>{b.classList.toggle('on',k===i);if(k===i)b.setAttribute('aria-current','true');else b.removeAttribute('aria-current')});
  document.querySelectorAll('#v-settings>.panel').forEach(p=>p.hidden=+p.dataset.g!==i)}
/* 切到某一块所在的那一组，并滚到那里 */
function setTo(p,focus){if(!p||p.dataset.g===undefined)return false;setGroup(+p.dataset.g);const first=document.querySelector('#v-settings>.panel:not([hidden])');if(p===first)scrollTo(0,0);else p.scrollIntoView({block:'start'});
  if(focus&&$(focus))$(focus).focus({preventScroll:true});return true}
/* 设置的自动保存。没填好的那一项先不存（保留原来的），在右上角说清楚是哪一项，点一下就过去 */
let SMISS=[];
const SETS=autoSaver(()=>saveSettings(),k=>{const e=$('#saveSt');if(!e)return;const m=SMISS[0];e.className=k==='bad'||(k==='ok'&&m)?'bad':'';
  if(k==='ok'&&m){e.innerHTML=`<a>${esc(m[1])}</a>`;e.firstChild.onclick=()=>{const x=$(m[0]);if(x){setTo(x.closest('.panel'));x.focus&&x.focus()}}}
  else e.textContent={saving:'正在保存…',ok:'已保存 ✓ '+fmtTime(new Date().toISOString()),bad:'没有存上，正在重试'+SAVE_NO()}[k]});

/* ---------- 设置：运行与存储 ---------- */
const fmtSize=n=>n>=1e9?(n/1e9).toFixed(1)+' GB':n>=1e6?Math.round(n/1e6)+' MB':Math.ceil(n/1e3)+' KB';
async function runSettings(r){r=r||await post('/api/storage',{});const el=$('#runBox');if(!el)return;if(!r.ok){el.innerHTML='<div class="tipline">重启 MindDesk 后可用</div>';return}
  el.innerHTML=`<div class="row"><label>开机自动运行</label><div><label class="sw"><input type="checkbox" ${r.autostart?'checked':''} onchange="autoStart(this)"><i></i></label> <span class="tipline">关掉后，双击「启动MindDesk」才会运行</span></div></div>
   <div class="row"><label>重启和退出</label><div><button class="btn sm" onclick="restartNow()">重启</button> <button class="btn sm" onclick="quitApp()">退出 MindDesk</button> <span class="tipline">关掉网页不会退出，后台还在收邮件</span></div></div>
   <div class="row"><label>遇到问题</label><div><button class="btn sm" onclick="diagOpen(this)">导出诊断信息</button> <span class="tipline">Outlook 卡、读不到邮件时，导出来发给作者。不含邮件内容</span></div></div>
   <div class="row"><label>数据位置</label><div style="min-width:0"><span style="word-break:break-all">${esc(r.path)}</span> <button class="btn sm ghost" onclick="post('/api/storage',{op:'open'})">打开文件夹</button> <button class="btn sm" onclick="placeChange(this)">更改位置</button></div></div>
   <div class="row"><label>占用空间</label><div><b>${fmtSize(r.total)}</b> <button class="btn sm" onclick="cleanCache(this)">清理缓存</button><div class="tipline">${r.parts.map(([n,s])=>`<span>${esc(n)}</span> <span>${fmtSize(s)}</span>`).join(' · ')}</div></div></div>
   <div class="hint">清理缓存只清掉能重新生成的文件和更新留下的旧程序，待办、资料库和附件原件不动。要卸载，请双击文件夹里的「卸载MindDesk」。</div>`}
/* 诊断信息：整份给你看过，再由你自己复制或保存，不会自动发出去 */
async function diagOpen(b){b.disabled=true;const h=b.textContent;b.textContent=D&&D.win?'正在检查，大约半分钟…':'正在整理…';const r=await post('/api/diag',{});b.disabled=false;b.textContent=h;if(!r.ok)return toast(r.error,6000);
  const m=document.createElement('div');m.className='mask on';m.style.zIndex='var(--z-dialog)';
  m.innerHTML=`<div class="modal" style="width:min(760px,100%)" role="dialog" aria-label="诊断信息"><div class="dlg-b"><h3>诊断信息</h3><div class="dlg-m">邮箱、人名、邮件标题和文件名都已遮住；会写明装了哪些安全软件、哪些程序最占资源。发出去之前可以看一遍，不想给的直接删掉。</div>
    <textarea class="diagt" spellcheck="false" aria-label="诊断信息内容"></textarea>
    <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px"><button class="btn" data-x>关闭</button><button class="btn" data-c>复制</button><button class="btn pri" data-s>保存成文件</button></div></div></div>`;
  document.body.appendChild(m);const t=m.querySelector('textarea');t.value=r.text;
  m.onclick=async e=>{if(maskHit(e,m)||e.target.dataset.x!==undefined)return m.remove();
    if(e.target.dataset.c!==undefined){t.select();let ok=false;try{await navigator.clipboard.writeText(t.value);ok=true}catch(x){ok=document.execCommand('copy')}toast(ok?'已复制，可以直接粘贴发送':'没有复制成功，请用「保存成文件」')}
    if(e.target.dataset.s!==undefined){const a=document.createElement('a'),d=new Date();a.href=URL.createObjectURL(new Blob(['\ufeff'+t.value],{type:'text/plain;charset=utf-8'}));a.download=`MindDesk诊断-${d.getMonth()+1}月${d.getDate()}日.txt`;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);toast('已保存到「下载」文件夹')}}}
async function autoStart(el){const on=el.checked;el.disabled=true;const r=await post('/api/autostart',{on});el.disabled=false;if(!r.ok){el.checked=!on;return toast('没有改成：'+r.error,5000)}toast(on?'以后开机会自动运行':'以后开机不会自动运行')}
/* 换数据位置：选文件夹 → 先看能不能用 → 说清楚要做什么 → 搬好自动重启 */
async function placeChange(b){if(D.mail_kind==='demo')return toast('演示模式不能更改数据位置');if(!await saveAll())return toast('有修改还没存上'+SAVE_NO()+'，存上以后再点',5000);
  b.disabled=true;let r=await post('/api/place',{op:'pick'});b.disabled=false;
  if(r.error==='not found')return toast('MindDesk 有更新，重启后才能选文件夹。请点页面下方的「重启」',6000);
  let p=r.path;if(!r.ok)p=await uiPrompt('没能打开选择窗口，请填写文件夹的完整路径','','比如 '+(D.win?'D:\\MindDesk数据':'/Users/你的名字/MindDesk数据'));if(!p)return;
  r=await post('/api/place',{op:'check',path:p});if(!r.ok)return toast(r.error,6000);const x=r.result;
  if(!await uiConfirm(x.mode==='use'?`那里已经有一份 MindDesk 数据：\n${x.path}\n\n换过去以后用那一份的设置、待办和记录。现在这份原样留着，可以再换回来。`
    :`数据会搬到：\n${x.path}\n\n一共 ${fmtSize(x.size)}，搬好并核对后自动重启，原来位置的会清掉。请不要选网盘的同步文件夹；放在移动硬盘上的话，用的时候要一直插着。`,{title:x.mode==='use'?'换用那里的数据？':'更改数据位置？',ok:x.mode==='use'?'换过去':'开始搬',danger:false}))return;
  const p0=await pingBk();r=await post('/api/place',{op:'go',path:x.path,mode:x.mode});if(!r.ok)return toast(r.error,6000);
  const m=document.createElement('div');m.className='mask on';m.style.zIndex='var(--z-dialog)';m.innerHTML='<div class="modal" style="width:min(440px,100%)"><div class="dlg-b"><h3>正在更改数据位置</h3><div class="dlg-m"></div></div></div>';document.body.appendChild(m);
  const w=await waitBk(p0&&p0.boot,t=>m.querySelector('.dlg-m').textContent=t);if(w===true)return;m.remove();
  const e=await pingBk();toast(w==='cancelled'?((e&&e.restart&&e.restart.error)||'有操作两分钟内没做完，位置没有改'):'还没重启成功，请双击「启动MindDesk」',8000)}
async function cleanCache(b){b.disabled=true;const r=await post('/api/storage',{op:'clean'});b.disabled=false;if(!r.ok)return toast(r.error,5000);runSettings(r);toast(r.freed>=1000?`已腾出 ${fmtSize(r.freed)}`:'没有可以清理的缓存')}
async function quitApp(){if(!await saveAll()&&!await uiConfirm('有修改还没存上，直接退出吗？',{ok:'退出',danger:true}))return;
  if(!await uiConfirm('退出 MindDesk？\n退出后不再收邮件和提醒。双击「启动MindDesk」可以再打开。',{ok:'退出'}))return;
  const r=await post('/api/quit',{});if(!r.ok)return toast(r.error,5000);
  document.body.innerHTML='<div class="wbwait">MindDesk 已退出，可以关掉这个页面。双击「启动MindDesk」可以再打开。</div>'}
/* ---------- 设置：使用情况 ---------- */
async function useSettings(){const r=await post('/api/stats',{days:30}),el=$('#useBox');if(!el)return;if(!r.ok){el.innerHTML='<div class="tipline">重启 MindDesk 后可用</div>';return}
  const s=r.result,c=(n,u,l)=>`<div><b>${n==null?'—':n}<small>${n==null?'':u}</small></b><span>${l}</span></div>`;
  el.innerHTML=`<div class="useg">${c(s.mails,'',`近 ${s.days} 天收到的邮件`)}${c(s.done,'','已完成')}${c(s.median_hours,' h','处理一件的中位用时')}${c(s.ontime,'%','按时完成')}${c(s.found_late,'','找回漏掉的邮件')}${c(s.ready_used,'%','备好的草稿用上了')}</div>`}
/* ---------- 关于 ---------- */
function aboutView(){
  const mods=[['事项管理','识别邮件中的待办、转发与审批事项，统一管理截止时间与处理进度。'],
    ['邮件协同','辅助起草回复与转发，支持总表按地区、部门、人名等任意列拆分、定向分发与回复跟踪。'],
    ['日程与会议','整合会议与截止事项，提供会前准备、会议纪要与行动项提取。'],
    ['资料与报告','归档附件与会议纪要，支持检索问答，生成每日总结、周报与团队汇总。']];
  const sec=[['本地存储','业务数据与配置保存于本机，服务仅限本机访问。'],['发送管控','默认仅生成草稿，对外邮件须经人工确认；自动发送须由本人逐条开启。'],['模型可控','模型可自选或关闭；启用后，邮件与附件内容将传输至所选模型服务。']];
  const cell=([t,d])=>`<div><h3>${t}</h3><p>${d}</p></div>`;
  const qr=(src,t,d)=>`<figure class="${src}"><img onerror="this.parentElement.remove()" src="/static/${src}.png" alt="${t}二维码：${d}"><figcaption>${d}<span>${t}</span></figcaption></figure>`;
  return `<div class="about">
    <section class="panel abl">
      <img class="ablogo lk-l" src="/static/logo-full-light.png" alt="MindDesk"><img class="ablogo lk-d" src="/static/logo-full-dark.png" alt="MindDesk">
      <h2>智能邮件与业务协同平台</h2>
      ${D&&D.version?`<div class="abver">版本 ${esc(D.version)}<a class="lnk" onclick="goSet('版本更新')">更新了什么 ›</a><a class="lnk" onclick="$('#abFaqs').scrollIntoView()">常见问题 ›</a></div>`:''}
      <p class="ablead">MindDesk 将邮件、日程与业务资料整合为统一的工作视图，覆盖事项识别、任务分发与回复跟踪的完整流程。</p>
      <div class="abmods">${mods.map(cell).join('')}</div>
      <div class="absec">${sec.map(cell).join('')}</div>
    </section>
    <section class="abr">
      <div class="abk">开发者</div>
      <h2>杰瑞米</h2>
      <p>探索 AI 时代的组织形态与工作方式。让智能深入真实业务，连接信息、流程与人，驱动个人效能跃升与组织智能化转型。</p>
      <a class="absite" href="https://jeremyhang.online" target="_blank" rel="noopener"><span>个人网站</span><b>jeremyhang.online${ic('open')}</b></a>
      <div class="abfb"><div class="abk">交流与反馈</div>
        <p>使用中遇到问题、有改进建议，或者想交流项目与合作，欢迎加我微信${D.repo?`，也可以在 <a href="https://github.com/${esc(D.repo)}/issues" target="_blank" rel="noopener">GitHub</a> 上提问题`:''}。关注公众号可以看到产品更新和使用技巧。</p>
        <p><button class="btn sm" onclick="diagOpen(this)">导出诊断信息</button> <span class="tipline">反馈问题时一起发来，能更快找到原因</span></p>
        <div class="abqrs">${qr('qr-gzh','公众号 · 产品更新','识野 Insight')}${qr('qr-wechat','个人微信 · 问题反馈','Jeremy')}</div></div>
    </section>
    <section class="panel abfaqs" id="abFaqs"><h2>常见问题</h2><div class="abfaq" id="abFaq"></div></section></div>`}
/* 常见问题：内容在 static/faq.md，README 也链接到它，只改一处 */
const faqLine=s=>esc(s).replace(/`([^`]+)`/g,'<code>$1</code>');
function faqHtml(md){let h='',ul=false,q=false;const end=()=>{if(ul)h+='</ul>';ul=false},shut=()=>{end();if(q)h+='</div></details>';q=false};
  for(const l of md.split(/\r?\n/)){
    if(l.startsWith('### ')){shut();h+=`<details><summary>${faqLine(l.slice(4))}</summary><div>`;q=true}
    else if(l.startsWith('## ')){shut();h+=`<h3>${faqLine(l.slice(3))}</h3>`}
    else if(l.startsWith('# '))h+=`<h2>${faqLine(l.slice(2))}</h2>`;
    else if(l.startsWith('- ')){if(!ul)h+='<ul>';ul=true;h+=`<li>${faqLine(l.slice(2))}</li>`}
    else if(l.trim()){end();h+=`<p>${faqLine(l)}</p>`}}
  shut();return h}
let FAQP=null;   // 「关于」和「设置」都显示这一份，只读一遍
async function faqFill(el){if(!el||el.innerHTML)return;FAQP=FAQP||fetch('/static/faq.md').then(r=>{if(!r.ok)throw 0;return r.text()});
  try{const h=faqHtml(await FAQP);if(!el.innerHTML)el.innerHTML=h}catch(e){FAQP=null;toast('常见问题没有读出来，请重启 MindDesk 后再试',5000)}}
const PRESETS={deepseek:['DeepSeek','openai','https://api.deepseek.com/v1','deepseek-flash'],qwen:['通义千问','openai','https://dashscope.aliyuncs.com/compatible-mode/v1','qwen-plus'],doubao:['豆包','openai','https://ark.cn-beijing.volces.com/api/v3',''],kimi:['Kimi','openai','https://api.moonshot.cn/v1','moonshot-v1-32k'],claude:['Claude','anthropic','https://api.anthropic.com',''],ollama:['Ollama（本机）','openai','http://127.0.0.1:11434/v1','']};
/* 自己搭的模型（这台电脑、公司内部）可以没有 Key；上面这些公开的服务一定要。后台的规则在 llm.needs_key */
const needKey=u=>{try{const h=new URL(u).hostname.split('.').slice(-2).join('.');return Object.entries(PRESETS).some(([k,v])=>k!=='ollama'&&v[2].split('/')[2].endsWith(h))}catch(e){return false}};
function modelHtml(m){const act=(CFG.ai||{}).active===m.id;
  return `<div class="mcard ${act?'act-on':''}" data-id="${esc(m.id)}">
   <div class="mline"><label class="m-use" title="用这个模型"><input type="radio" name="m_active" value="${esc(m.id)}" ${act?'checked':''} aria-label="使用 ${esc(m.name||'这个模型')}" onchange="modelPick()"></label><div class="m-n"><b></b><span></span></div>
     <span class="m_res"></span><button class="btn sm ghost" onclick="testModel(this)">测试</button><button class="btn sm ghost m-ed" onclick="modelOpen(this)">编辑</button><button class="btn sm ghost" onclick="modelDel(this)">删除</button></div>
   <div class="mbody">
   <div class="row"><label>名称</label><input type="text" class="m_name" value="${esc(m.name)}" placeholder="例如：DeepSeek / 公司内部模型"></div>
   <div class="row"><label>快速填写</label><div style="display:flex;gap:6px;flex-wrap:wrap">${Object.entries(PRESETS).map(([k,v])=>`<span class="fchip" onclick="preset(this,'${k}')">${v[0]}</span>`).join('')}</div></div>
   <div class="row"><label>接口类型</label><select class="m_type"><option value="openai" ${m.api_type!=='anthropic'?'selected':''}>OpenAI 兼容（DeepSeek / 通义千问 / 豆包 / Kimi / 公司内部模型等）</option><option value="anthropic" ${m.api_type==='anthropic'?'selected':''}>Anthropic Claude</option></select></div>
   <div class="row"><label>接口地址</label><input type="text" class="m_url" value="${esc(m.base_url)}" placeholder="例如 https://api.deepseek.com/v1"></div>
   <div class="row"><label>API Key</label><input type="password" class="m_key" value="${esc(m.api_key)}" placeholder="自己搭的模型不要 Key 就空着"></div>
   <div class="row"><label>模型名称</label><input type="text" class="m_model" value="${esc(m.model)}" placeholder="例如 deepseek-flash"></div>
   <div class="row"><label>回答上限</label><div><input type="number" class="m_max" min="1000" max="400000" step="1000" value="${m.max_out||''}" placeholder="自动"><div class="tipline">一次最多写多少 token，思考也算在里面。一般不用填，会自动给足</div></div></div>
   <div class="row" style="margin:0"><label></label><div style="display:flex;gap:8px"><button class="btn sm" onclick="testModel(this)">测试连接</button><button class="btn sm pri" onclick="modelDone(this)">${ic('check')}完成</button></div></div></div></div>`}
/* 平时一个模型一行：名称、用的哪个模型、哪个地址；点「编辑」才展开 */
function modelLines(){const cs=[...document.querySelectorAll('.mcard')],cur=aiForm().active;cs.forEach(c=>{const m=readModel(c);let h='';try{h=new URL(m.base_url).host}catch(e){h=m.base_url}
  c.querySelector('.m-n b').textContent=m.name||'新模型';c.querySelector('.m-n span').textContent=[m.model!==m.name&&m.model,h,!m.api_key&&needKey(m.base_url)&&'还没填 API Key'].filter(Boolean).join('，');c.classList.toggle('act-on',m.id===cur)})}
function modelOpen(b,on){const c=b.closest('.mcard'),o=c.classList.toggle('open',on);c.querySelector('.m-ed').textContent=o?'收起':'编辑';c.querySelector('.m-ed').setAttribute('aria-expanded',o);modelLines();if(o)c.querySelector('.m_name').focus({preventScroll:true})}
const modelDirty=()=>SETS.touch();
const modelOk=m=>!!(m.base_url&&m.model);   // 地址和模型名都有才算填好；公司内部的模型可以没有 Key
async function modelDone(b){const c=b.closest('.mcard'),m=readModel(c);if(!modelOk(m))return toast('接口地址和模型名称都要填',4000);SETS.dirty=true;if(await SETS.flush())modelOpen(c.querySelector('.m-ed'),false)}
function modelPick(){modelLines();modelDirty()}
async function modelDel(b){const c=b.closest('.mcard');if(readModel(c).base_url&&!await uiConfirm(`删除模型「${c.querySelector('.m-n b').textContent}」？`,{ok:'删除'}))return;c.remove();modelLines();modelDirty()}
function preset(el,k){const c=el.closest('.mcard'),v=PRESETS[k];if(!c.querySelector('.m_name').value)c.querySelector('.m_name').value=v[0];c.querySelector('.m_type').value=v[1];c.querySelector('.m_url').value=v[2];if(v[3])c.querySelector('.m_model').value=v[3];toast(k==='ollama'?'已填好接口地址，再填模型名称就行，不用 API Key。邮件内容不会离开这台电脑':'已填好接口地址，请填写 API Key'+(v[3]?'':'和模型名称'),5000)}
function readModel(c){return {id:c.dataset.id,name:c.querySelector('.m_name').value.trim()||c.querySelector('.m_model').value.trim(),api_type:c.querySelector('.m_type').value,base_url:c.querySelector('.m_url').value.trim(),api_key:c.querySelector('.m_key').value.trim(),model:c.querySelector('.m_model').value.trim(),max_out:+c.querySelector('.m_max').value||0,timeout:60}}
async function testModel(b){const c=b.closest('.mcard');const res=c.querySelector('.m_res');res.style.color='';res.textContent='测试中…';const r=await post('/api/ai_test',readModel(c));res.style.color=r.ok?'var(--green)':'var(--red)';res.textContent=r.ok?'连接正常':'失败：'+r.error;res.title=r.ok?'模型回复：'+r.reply:r.error}
let smMethod='outlook';
const smTip=()=>D.mail_kind==='imap'?'用当前连接的邮箱发给自己，不用再填授权码。':olName('用这台电脑上的')+' 发给自己：不用授权码，需要电脑和 Outlook 都开着。';
/* 总结生成后怎么给我：none 只在报告页看 / draft 放草稿 / mail 发给自己。三选一，每日和每周都按这个来 */
let smGive='none';
function smDraw(){const pick=(a,v)=>document.querySelectorAll(`#v-settings [data-${a}]`).forEach(x=>{const on=x.dataset[a]===v;x.classList.toggle('on',on);x.setAttribute('aria-checked',on)});
  pick('give',smGive);pick('sm',smMethod);$('#sm_mail').style.display=smGive==='mail'?'':'none';$('#sm_smtp').style.display=smMethod==='smtp'?'':'none';
  $('#sm_gtip').textContent={none:'不动你的邮箱。',draft:'每次在草稿箱放一封，要不要发由你决定。',mail:`只发给你自己：${CFG.account}，不能改成别人。`}[smGive];
  $('#sm_tip').textContent=smMethod==='outlook'?smTip():'用 QQ、163 等邮箱发给你自己，需要授权码。总结里有邮件摘要，发送前请确认单位允许；也可能被当成外部邮件拦下。'}
const smSet=()=>{smDraw();$('#v-settings').dispatchEvent(new Event('change'))};
function setSmGive(k){smGive=k;smSet()}
function setSmMethod(m){smMethod=m;smSet()}
function smForm(){return {method:smMethod,enabled:smGive==='mail',smtp_host:$('#sm_host').value.trim(),port:+$('#sm_port').value||465,user:$('#sm_user').value.trim(),password:$('#sm_pass').value.trim(),from_name:$('#sm_name').value.trim()||'MindDesk'}}
/* 关掉分类标签后，以前打上的要不要也去掉 */
document.addEventListener('change',e=>{if(e.target.id==='s_cat'){const r=$('#catOff');if(r)r.hidden=e.target.checked}});
async function labClear(b){if(!await uiConfirm('把 MindDesk 以前打的标签都从 Outlook 邮件上去掉？\n邮件本身不受影响。',{ok:'清掉'}))return;
  b.disabled=true;if(!await saveAll()){b.disabled=false;return toast('有修改还没存上'+SAVE_NO()+'，存上以后再点',5000)}
  let r=await post('/api/labels/clear',{go:1});if(!r.ok){b.disabled=false;return toast(r.error,5000)}
  while(r.ok&&r.labels.running){const t=$('#labTip');if(t)t.textContent=r.labels.left?`等你不用 Outlook 时一封封清理，还剩 ${r.labels.left} 封，可以离开这个页面`:`正在清理 ${r.labels.done} / ${r.labels.total}`;await new Promise(s=>setTimeout(s,1000));r=await post('/api/labels/clear',{})}
  b.disabled=false;const t=$('#labTip');if(!r.ok)return toast(r.error,5000);const all=r.labels.done>=r.labels.total;if(t)t.textContent=all?'已清理完':'没有全部清完，可以再点一次'}
async function testMail(b){const res=$('#sm_res');res.style.color='var(--sub)';res.textContent='发送中…';b.disabled=true;
  const r=await post('/api/mail_test',smForm());b.disabled=false;res.style.color=r.ok?'var(--green)':'var(--red)';
  res.textContent=r.ok?(`已通过${r.via}发到 ${r.to}，请到收件箱查看`):('失败：'+r.error)}
function aiForm(){const models=[...document.querySelectorAll('.mcard')].map(readModel).map(m=>modelOk(m)?m:((CFG.ai||{}).models||[]).find(x=>x.id===m.id)).filter(Boolean);   // 填到一半的先不存，原来有的保留原样
  const sel=document.querySelector('input[name=m_active]:checked');let active=sel?sel.value:'';if(!models.find(m=>m.id===active))active=models[0]?models[0].id:'';
  return {enabled:$('#s_ai').checked&&models.length>0,active,models,only_candidates:true}}
async function saveSettings(){
  if(!CFG||!$('#s_name'))return true;const miss=[],bad=(sel,msg)=>miss.push([sel,msg]);
  const c=JSON.parse(JSON.stringify(CFG)),ai0=JSON.stringify(CFG.ai||{}),hadModel=((CFG.ai||{}).models||[]).length>0;
  c.my_name=$('#s_name').value.trim();c.my_role=$('#s_role').value.trim();if(!c.my_name){c.my_name=CFG.my_name;bad('#s_name','姓名不能空着')}
  let sign;if(SIGN.sig==='text'&&!SIGN.text.trim())bad('#s_sigt','签名内容还是空的');
  else{sign={name:SIGN.sig.startsWith('o:')?SIGN.sig.slice(2):'',text:SIGN.sig==='text'?SIGN.text.trim():''};c.signature_name=sign.name;c.signature_text=sign.text}
  c.scan_days=+$('#s_days').value||30;c.deadline_warn_days=+$('#s_warn').value;c.reminder_minutes=+$('#s_rem').value;
  c.calendar_sync=$('#s_cal').checked;c.meeting_sync=$('#s_mcal').checked;c.outlook_categories=$('#s_cat').checked;c.auto_create_forward_drafts=$('#s_auto').checked;c.auto_prepare=$('#s_prep').checked;c.track_promises=$('#s_prom').checked;
  const s0=CFG.schedule||{},w0=CFG.weekly_summary||{},hm=(sel,old)=>{const v=$(sel).value.trim();if(/^\d{1,2}:\d{2}$/.test(v))return v;bad(sel,'时间没有填好');return old};
  const bf=$('#s_bfreq').value;let bdays=bf==='all'?[0,1,2,3,4,5,6]:bf==='work'?[0,1,2,3,4]:[...document.querySelectorAll('.s_bd')].filter(x=>x.checked).map(x=>+x.value);
  if(!bdays.length){bdays=s0.briefing_days;bad('#s_bfreq','每日总结请至少选一天')}
  c.schedule={briefing_time:hm('#s_btime',s0.briefing_time||'09:00'),briefing_enabled:$('#s_ben').checked,...(bdays?{briefing_days:bdays}:{})};c.sync_minutes=+$('#s_sync').value;
  c.briefing_open_web=$('#s_bweb').checked;
  c.weekly_summary={enabled:$('#s_wk').checked,weekday:+$('#s_wkd').value,time:hm('#s_wkt',w0.time||'14:00')};c.notify=$('#s_ntf').checked;
  c.reply_templates=[...document.querySelectorAll('.tpl')].map(el=>({name:el.querySelector('.tn').value.trim(),text:el.querySelector('.tx').value,...(el.closest('#tplsSc')?{sc:true}:{})})).filter(t=>t.name&&t.text.trim());c.ai=aiForm();
  {const m=smForm();if(m.enabled&&m.method==='smtp'&&!(m.smtp_host&&m.user&&m.password))bad('#sm_host','发信邮箱还没填完整');else{c.summary_mail=m;c.briefing_draft_email=smGive!=='none'}}
  c.forward_cc=split($('#s_fcc').value);
  c.vip_senders=split($('#s_vip').value);c.low_priority_senders=split($('#s_lowf').value);
  if([...document.querySelectorAll('.mcard')].some(x=>{const m=readModel(x);return (m.base_url||m.api_key||m.model)&&!modelOk(m)}))bad('.mcard.open .m_model','模型还没填完整');
  const sc=await sceneSave();if(!sc.ok)bad('#scBox','分类没有存上：'+sc.error);
  const r=await post('/api/config',{...c,...(sign?{signature:sign}:{})});SMISS=miss;SAVE_WHY=r.ok?'':r.error;if(!r.ok)return false;
  CFG=c;modelLines();await load();if(JSON.stringify(c.ai)!==ai0){await sceneAiSync();if(c.ai.models.length&&!c.ai.enabled&&!hadModel)aiAskOn()}
  return true
}


/* ---------- AI 模式 ---------- */
function renderAI(){
  const ai=D.ai||{models:[]};const on=ai.enabled&&ai.models.length;
  const m=ai.models.find(x=>x.id===ai.active);
  $('#dmodel').textContent=on?('当前模型：'+(m?m.name:'')):'AI 模式未开启';
}
/* 设置 → 安全：能不能在这里发送。立即生效；关掉时自动发送也一起关 */
async function safeSwitch(el){const on=el.checked;el.disabled=true;const r=await post('/api/safety',{on:!on});el.disabled=false;
  if(!r.ok){el.checked=!on;return toast('没有改成：'+r.error,5000)}
  if(CFG){CFG.allow_send_after_confirm=on;if(!on){CFG.allow_auto_send=false;(CFG.auto_rules||[]).forEach(x=>delete x.send)}RU=null}const a=$('#s_autosend');if(a){a.disabled=!on;if(!on)a.checked=false}autoSendTip();toast(on?'可以发送了，每封发送前由你确认':'已关闭发送，只存草稿',4000);await load()}
function autoSendTip(){const e=$('#s_astip');if(!e||!CFG)return;const l=CFG.allow_send_after_confirm&&CFG.allow_auto_send?(CFG.auto_rules||[]).filter(r=>r.send):[],n=l.length;
  $('#s_aslist').innerHTML=l.map(r=>{const to=Object.values(r.send_to||{}).flatMap(x=>x.to||[]);return `<div class="row"><label>直接发出</label><div style="min-width:0"><span><b>${esc(r.kw||r.example||'')}</b> <span class="tipline">→ ${esc([...new Set(to.map(m=>nameOf(m)||m))].join('、'))}</span></span> <button class="btn sm" onclick="autoSendOff(${jsArg(r.id)},this)">关掉</button></div></div>`}).join('');
  e.innerHTML=!CFG.allow_send_after_confirm?'要先打开上面的「允许发送邮件」':!CFG.allow_auto_send?'不经你确认就发出去，有风险，默认关闭':(n?`有 ${n} 条自动化会直接发出`:'还没有自动化用到，要到每条自动化里单独打开')+` · <a class="lnk" onclick="NAV=[];go('rules')">去看看 ›</a>`}
async function autoSendOff(id,b){b.disabled=true;const r=await post('/api/rules',{op:'send',id,on:false});b.disabled=false;if(!r.ok)return toast('没有改成：'+r.error,5000);const x=(CFG.auto_rules||[]).find(r=>r.id===id);if(x)delete x.send;RU=null;autoSendTip();toast('已关闭，以后先放进草稿箱')}
async function autoSendSwitch(el){const on=el.checked;if(on&&!await uiConfirm('打开后，你单独选定的自动化会直接把邮件发出去，不再让你确认。\n\n· 发出去就收不回来\n· 整封转发时，原邮件的附件和往来记录会一起发出\n· 拆分是程序做的，有疑问的会留在草稿箱，但不能保证一定没错\n· 发件人可以被冒充，主题对得上也会发出\n· 有的公司禁止自动外发，请先确认规定\n\n打开这里还不会发送，要再到「自动化」里给某一条单独打开。一天最多自动发 100 封，每封都会在「消息」里告诉你。',{title:'允许自动发送？',ok:'我知道风险，打开',danger:true})){el.checked=false;return}
  el.disabled=true;const r=await post('/api/auto_send',{on});el.disabled=false;if(!r.ok){el.checked=!on;return toast(r.error==='not found'?'MindDesk 有更新，重启后才能用':'没有改成：'+r.error,5000)}
  if(CFG){CFG.allow_auto_send=on;if(!on)(CFG.auto_rules||[]).forEach(x=>delete x.send)}RU=null;autoSendTip();toast(on?'已打开。再到「自动化」里给要用的那一条单独打开':'已关闭，自动化只放进草稿箱',5000);await load()}
/* 模型加好了、但开关没开：问一次。邮件内容会发出去，所以必须本人点 */
async function aiAskOn(){if(!await uiConfirm('现在开启 AI 模式？\n模型已经保存，还差打开开关。开启后，邮件内容会发给你选的大模型。',{ok:'开启'}))return false;
  const el=$('#s_ai');if(!el)return false;el.checked=true;await aiSwitch(el);return el.checked}
/* 设置页里的 AI 模式开关：立即生效（不用再点保存），失败时开关弹回 */
async function aiSwitch(el){const on=el.checked;el.disabled=true;
  const r=await post('/api/ai_mode',{enabled:on});el.disabled=false;
  if(!r.ok){el.checked=!on;return toast(r.error,5000)}
  if(CFG&&CFG.ai)CFG.ai.enabled=on;
  sceneAiSync();
  toast(r.reclassify?'AI 模式已开启：只补分类关闭期间到的邮件，之前分好的不变':(on?'AI 模式已开启，新邮件由 AI 筛选和分类':'AI 模式已关闭，只用本地规则，邮件内容不离开电脑'),5000);
  if(r.reclassify)poll();const rb=$('#v-settings [onclick="reclassify()"]');if(rb)rb.disabled=!on;await load()}

/* ---------- 转发预览 ---------- */
let FP=null,FI=0,FP_BG=false,FP_SID=0;
/* 拆分分发的后台机制：fpJob 记住是哪一封，fpIn 在那一封自己的数据上改。
   你已经切到别的邮件时，先换上它的数据，改完存好再换回来，屏幕上的不动 */
const FPS=new Map(),FPN=new Map();
const fpJob=()=>({mid:FP.msg_id,sid:FP.sid});
function fpIn(J,fn){if(FP&&FP.msg_id===J.mid&&FP.sid===J.sid)return fn();
  const s=FPS.get(J.mid);if(!s||s.sid!==J.sid)return;   // 已经「恢复默认」或生成过草稿，这次的结果不要了
  const keep=[FP,FI];FP=s;FI=s.fi||0;FP_BG=true;
  try{return fn()}finally{FP.fi=FI;FPS.set(J.mid,FP);fwdPut();[FP,FI]=keep;FP_BG=false}}
function fpBusy(J,quiet){const key='fp:'+J.mid,mine=FP&&FP.sid===J.sid;if(mine)FPS.set(J.mid,FP);FPN.set(J.sid,(FPN.get(J.sid)||0)+1);
  aiStart(key,(CP&&CP.info&&String(CP.id)===J.mid&&CP.info.subject)||(FPS.get(J.mid)||{}).title,()=>openWork(J.mid,'split'),quiet);
  return ok=>{const n=FPN.get(J.sid)-1;n?FPN.set(J.sid,n):FPN.delete(J.sid);const here=!!FP&&FP.sid===J.sid&&view==='work',s=FPS.get(J.mid);
    if(!n&&here&&s&&s.sid===J.sid)FPS.delete(J.mid);aiEnd(key,ok!==false,here||!s)}}
async function openForward(mid,forceMode){return openWork(mid,'split',forceMode==='__reset'?{reset:true}:null)}
/* 能不能分发：表格能按行拆、附件本来就一人一份，两种都算 */
function fwdCheckSplit(){FP.unsplit='';FP.unsplitTo=[];
  if(FP.by_file||FP.items.some(x=>!x.skip&&x.files.some(f=>f.rows))||(FP.checks||[]).length)return;
  FP.unsplitTo=[...new Set(FP.items.filter(x=>x.selected).flatMap(x=>FP.contacts[x.group].to))];
  const ft=FP.file_targets||[];
  FP.unsplit=ft.length?`还认不出附件（${ft.map(f=>f.name).join('、')}）分别该给谁`:FP.whole.files.length?`附件（${FP.whole.files.map(f=>f.name).join('、')}）里没有能按人或分组拆分的表格`:'这封邮件没有附件，没有可拆分的内容'}
/* 附件归谁：认不出来的，或者判断错的，自己选一下；同一类文件下次自动照办 */
function fwdFilesHtml(){const ft=FP.file_targets||[];if(!ft.length)return '';const miss=ft.filter(f=>!f.target).length;
  if(!miss&&!FP.ftOpen)return `<div class="ftb"><span>${ic('clip')}${ft.length} 个附件已按对象分好，每一份只带自己的</span><a class="lnk" onclick="FP.ftOpen=true;renderForward()">调整归属</a></div>`;
  return `<div class="ftb open"><b>${miss?`有 ${miss} 个附件不确定该给谁，请选一下`:'附件归属'}</b>${ft.map(f=>`<div class="ftr"><span title="${esc(f.name)}">${ic('clip')}${esc(f.name)}</span><select class="sel" aria-label="${esc(f.name)} 给谁" onchange="setFileTarget(${jsArg(f.name)},this.value)"><option value="">不附上</option>${(FP.targets||[]).map(p=>`<option value="${esc(p)}" ${f.target===p?'selected':''}>给 ${esc(p)}</option>`).join('')}</select></div>`).join('')}</div>`}
function setFileTarget(name,p){const o=FP.splitOpts=FP.splitOpts||{};o.__files__=Object.assign({},o.__files__,{[name]:p});resplit()}
/* 怎么拆：点列名直接拆；或者让 AI 分析、用一句话告诉它。地区、部门、人名……哪一列都行 */
function fwdHowHtml(){const ck=FP.checks||[];if(!ck.length)return '';
  const sheets=ck.flatMap(c=>c.sheets.filter(s=>!s.hidden).map(s=>({...s,file:c.file}))),cols={};
  sheets.forEach(s=>(s.cols||[]).forEach(c=>{const k=cols[c.name]=cols[c.name]||{name:c.name,n:0,on:false};k.n=Math.max(k.n,c.n);if(s.mode==='split'&&s.col===c.col)k.on=true}));
  const now=[...new Set(sheets.filter(s=>s.mode==='split'&&s.col_name).map(s=>s.col_name))],list=Object.values(cols).sort((a,b)=>b.on-a.on).slice(0,8);
  const hint=FP.howBusy?`<div class="ftb"><span>${ic('spark')}AI 正在看邮件和表格，分析怎么拆…</span></div>`
    :FP.aiHint?`<div class="ftb"><span>${ic('spark')}AI 建议换一种拆法：${esc(FP.aiHint.say)}</span><a class="lnk" onclick="useHint()">用这个拆法</a><a class="lnk" onclick="FP.aiHint=null;renderForward()">不用</a></div>`:'';
  if(now.length&&!FP.howOpen)return hint+`<div class="ftb"><span>${ic('list')}按「${now.map(esc).join('、')}」拆分${FP.ai_say?`：${esc(FP.ai_say)}`:''}</span><a class="lnk" onclick="syncForm();FP.howOpen=true;renderForward()">换一种拆法</a></div>`;
  return hint+`<div class="ftb open how"><b>${now.length?'换一种拆法':'按哪一列拆？'}</b>
    ${list.length?`<div class="howc">${list.map(c=>`<button class="btn sm ${c.on?'pri':''}" aria-pressed="${c.on}" onclick="splitBy(${jsArg(c.name)})">${esc(c.name)}<small>${c.n} 种</small></button>`).join('')}</div>`:'<div class="tipline" style="margin-top:6px">没有找到适合拆分的列</div>'}
    <div class="howa"><input id="how_in" type="text" aria-label="告诉 AI 怎么拆" value="${esc(FP.howText||'')}" placeholder="也可以直接说，比如：按部门拆，财务部发给张三，其他不发" ${FP.ai_ready?'':'disabled'} oninput="event.stopPropagation();FP.howText=this.value" onkeydown="if(event.key==='Enter'&&!event.isComposing){event.preventDefault();aiSplit(this.value)}">
      <button class="btn sm" onclick="aiSplit($('#how_in').value)" ${FP.ai_ready&&!FP.howBusy?'':'disabled'}>${ic('spark')}${FP.howBusy?'正在分析…':'让 AI 拆'}</button></div>
    ${FP.ai_ready?'':'<div class="tipline" style="margin-top:6px">打开 AI 模式后，可以用一句话告诉它怎么拆</div>'}</div>`}
async function splitBy(name){const o={};if((FP.splitOpts||{}).__files__)o.__files__=FP.splitOpts.__files__;
  FP.checks.forEach(c=>{const sh={};c.sheets.forEach(s=>{if(s.hidden)return;const h=(s.headers||[]).find(h=>h.name===name);if(h)sh[s.sheet]={mode:'split',col:h.col}});if(Object.keys(sh).length)o[c.file]={sheets:sh}});
  await resplit(o,false,true)}
async function aiSplit(say,J){J=J||fpJob();say=(say||'').trim();let opts=null;
  if(!fpIn(J,()=>{if(FP.howBusy)return;syncForm();FP.howBusy=true;FP.howText=say;opts=FP.splitOpts||{};renderForward();return true}))return;
  const off=fpBusy(J),r=await post('/api/forward/plan',{msg_id:J.mid,say,split_opts:opts});
  fpIn(J,()=>{FP.howBusy=false;if(!r.ok){FP.howOpen=true;renderForward();toast(r.error,6000)}});
  if(r.ok){await resplit(r.result.split_opts,false,true,J);fpIn(J,()=>{FP.howText='';if(say&&!FP.ai_say)FP.ai_say=r.result.say;renderForward()})}
  off(r.ok)}
/* 打开时自动分析：和现在的拆法一样就只说明理由；不一样就换过去。你已经动过内容的，只给建议，不覆盖 */
async function autoSplit(){const J=fpJob(),snap=()=>JSON.stringify({...fwdSnapshot(),fi:0});syncForm();const was=snap(),mine=!!FP.restored;
  const chk=FP.chkOpen;FP.chkOpen=false;FP.howBusy=true;renderForward();       /* 分析完再决定要不要展开「拆分检查」 */
  const off=fpBusy(J,true),r=await post('/api/forward/plan',{msg_id:J.mid,say:'',split_opts:FP.splitOpts||{}});
  const go=fpIn(J,()=>{if(!FP.items||FP.done||!FP.howBusy)return;FP.howBusy=false;syncForm();
    if(!r.ok){FP.chkOpen=FP.chkOpen||chk;if(!FP.items.some(x=>x.files.some(f=>f.rows)))FP.howOpen=true;renderForward();toast('AI 没有分析成功，先按规则拆：'+r.error,5000);return}
    if(r.result.same){FP.ai_say=r.result.say;FP.splitOpts=Object.assign({},FP.splitOpts,{__ai__:{say:r.result.say,map:{}}});renderForward();saveFwdSoon();return}
    if(snap()!==was||mine&&FP.items.some(x=>x.files.some(f=>f.rows))){FP.aiHint=r.result;renderForward();return}
    return true});
  if(go)await resplit(r.result.split_opts,false,true,J);off()}
async function useHint(){const h=FP.aiHint;FP.aiHint=null;if(h)await resplit(h.split_opts,false,true)}
function restrictHtml(){const r=FP.restrict;return r?`<div class="note" style="margin:0 0 12px"><b>原文对转发有要求：</b>${esc(r.text)}</div>`:''}
async function loadSplit(mid,reset){
  const s=FPS.get(mid);if(s&&!reset&&s.items){FP=s;FI=Math.min(s.fi||0,s.items.length-1);if(!FPN.has(s.sid))FPS.delete(mid);
    if(FP.goWhole){const to=FP.goWhole;FP.goWhole=null;return wbToForward(to,'已按你的要求改成「转发」（不拆分），收件人已填好。')}return renderWork()}
  if(reset)FPS.delete(mid);const sid=++FP_SID;
  FP={loading:true,msg_id:mid};renderWork();
  await loadPeople();
  const r=await post('/api/forward/preview',{msg_id:mid});
  if(WB.mid!==mid)return;
  if(!r.ok){FP={error:r.error,msg_id:mid};renderWork();return}
  FP=r.result;FP.msg_id=mid;FP.sid=sid;FP.mode='split';FP.leaderOn=FP.leader_cc_on;FP.splitOpts=FP.split_opts||{};FP.opts0=JSON.stringify(FP.splitOpts);FP.chkOpen=FP.needs_review;FP.infoOpen=false;
  if((FP.drafts||[]).length&&!reset){FP.done=FP.drafts;FP.doneNotes=[];FP.earlier=true;const fp=FP;post('/api/rules',{op:'find',msg_id:mid}).then(x=>{if(x.ok){fp.rule=x.result||null;if(FP===fp&&view==='work')renderWork()}})}   // 已经拆好的：直接看草稿、发送
  fwdCheckSplit();
  fpInit();
  FI=Math.max(0,FP.items.findIndex(x=>x.on));
  if(!reset&&!FP.unsplit){const mine=()=>WB.mid===mid&&FP&&FP.sid===sid;   // 等的时候你可能已经切到别的邮件：不能写进那一封
    const e=await post('/api/edit/get',{key:'fwd:'+mid});if(!mine())return;if(e.ok&&e.result&&(!(e.result.data||{}).mid||String(e.result.data.mid)===String(mid))){const d=e.result.data;
    if(d&&d.splitOpts&&Object.keys(d.splitOpts).length){await resplit(d.splitOpts,true);if(!mine())return}applyFwdEdit(d,e.result.time)}}
  const df=fwdDiff();FP.last=JSON.stringify(df);if(!df)FP.restored=null;   // 以前存的是整份，和默认一样的不算改过
  FP.mode='split';
  renderWork();
  /* AI 开着就自动分析怎么拆；你认可过的同类文件、这封已经定过拆法的，直接沿用 */
  if(FP.ai_ready&&!FP.done&&!FP.unsplit&&!FP.known&&(FP.checks||[]).some(c=>c.sheets.some(s=>(s.cols||[]).length))&&!Object.keys(FP.splitOpts).some(k=>k!=='__files__'))autoSplit();
}
function fwdSnapshot(){const items={};FP.items.forEach(x=>items[x.group]={on:x.on,to:x.to,cc:x.cc,subject:x.subject,body:x.body,fileOn:x.fileOn,edited:x.edited});
  const W=FP.whole;return {mid:FP.msg_id,mode:FP.mode,fi:FI,leaderOn:FP.leaderOn,splitOpts:FP.splitOpts||{},chat:FP.chat||[],items,whole:{provs:W.provs,to:W.to,cc:W.cc,subject:W.subject,body:W.body,fileOn:W.fileOn,quote:W.quote,toEdited:W.toEdited}}}
/* 只存你动过的那几项。没动过的不存：下次打开按最新的联系人和设置来，不会拿着旧的收件人，也不会说「已恢复修改」 */
function fwdDiff(){const s=fwdSnapshot(),b=FP.base,J=JSON.stringify;if(!b)return s;
  const dif=(x,y)=>Object.fromEntries(Object.entries(x).filter(([k,v])=>J(v)!==J((y||{})[k]))),items={},o={mid:s.mid};
  for(const g in s.items){const d=dif(s.items[g],b.items[g]);if(Object.keys(d).length)items[g]=d}
  if(Object.keys(items).length)o.items=items;const w=dif(s.whole,b.whole);if(Object.keys(w).length)o.whole=w;if(s.chat.length)o.chat=s.chat;
  if(J(s.splitOpts)!==FP.opts0)o.splitOpts=s.splitOpts;if(s.leaderOn!==FP.leader_cc_on)o.leaderOn=s.leaderOn;if(s.mode!==b.mode)o.mode=s.mode;
  return Object.keys(o).length>1?{...o,fi:s.fi}:null}
function fwdPut(){if(!FP||!FP.items||FP.done||FP.unsplit)return;const data=fwdDiff(),k=JSON.stringify(data);if(k===FP.last)return;FP.last=k;return post('/api/edit/put',{key:'fwd:'+FP.msg_id,data})}
function applyFwdEdit(d,time){if(!d)return;FP.mode=d.mode||FP.mode;const has=(o,l)=>Object.fromEntries(l.filter(k=>k in o&&o[k]!=null).map(k=>[k,o[k]]));
  FP.items.forEach(x=>{const o=(d.items||{})[x.group];if(!o)return;Object.assign(x,has(o,['on','to','cc','subject','body','edited']));x.on=x.on&&!x.skip;
    x.files.forEach(f=>{if(o.fileOn&&f.name in o.fileOn)x.fileOn[f.name]=o.fileOn[f.name]})});
  if(d.whole){const W=FP.whole,o=d.whole;Object.assign(W,has(o,['provs','to','cc','subject','body','quote','toEdited']));
    W.files.forEach(f=>{if(o.fileOn&&f.name in o.fileOn)W.fileOn[f.name]=o.fileOn[f.name]})}
  if(typeof d.fi==='number'&&FP.items[d.fi])FI=d.fi;FP.chat=histFix(d.chat);if(typeof d.leaderOn==='boolean')FP.leaderOn=d.leaderOn;
  if(time&&(['items','whole'].some(k=>Object.keys(d[k]||{}).length)||(d.chat||[]).length||typeof d.leaderOn==='boolean'))FP.restored=time}   // 只是记着 AI 怎么拆的，不算你改过
let fwdSaveH=null;
function saveFwdSoon(){if(!FP||FP_BG||FP.done)return;clearTimeout(fwdSaveH);fwdSaveH=setTimeout(()=>{if(FP&&!FP.done){syncForm();fwdPut()}},600)}
async function resetForward(){if(!await uiConfirm('放弃你的修改，恢复成系统默认的收件人、附件和正文？'))return;const mid=FP.msg_id;post('/api/edit/put',{key:'fwd:'+mid,data:null}).then(()=>loadSplit(mid,true))}
function fwdSaveNow(){if(FP_BG)return;if(FP&&FPS.has(FP.msg_id)&&FPS.get(FP.msg_id).sid===FP.sid){syncForm();FP.fi=FI;FPS.set(FP.msg_id,FP)}
  if(FP&&FP.items&&!FP.done&&!FP.unsplit){syncForm();clearTimeout(fwdSaveH);fwdPut()}}
function wholeRecalc(){const W=FP.whole;if(W.toEdited)return;const to=[],cc=[...FP.forward_cc];
  Object.entries(W.provs).forEach(([p,on])=>{if(!on)return;const c=FP.contacts[p];c.to.forEach(x=>!to.includes(x)&&to.push(x));c.cc.forEach(x=>!cc.includes(x)&&cc.push(x))});W.to=to;W.cc=cc}
function syncForm(){if(!FP||FP_BG)return;
  if(FP.mode==='whole'){const W=FP.whole;if(!$('#fw_body'))return;W.subject=$('#fw_subj').value;W.body=$('#fw_body').value;
    document.querySelectorAll('#fw_files input').forEach(c=>W.fileOn[c.value]=c.checked);const q=$('#fw_quote');if(q)W.quote=q.checked;return}
  const it=FP.items[FI];if(!it||($('#ff_body')||{dataset:{}}).dataset.mid!==String(FP.msg_id))return;   // 输入框还是上一封的
  it.subject=$('#ff_subj').value;it.body=$('#ff_body').value;
  document.querySelectorAll('#ff_files input').forEach(c=>it.fileOn[c.value]=c.checked)}
function leaksIn(it){const others=[];FP.items.forEach(o=>{if(o.group!==it.group&&(it.body+it.subject).includes(o.group))others.push(o.group)});return others}
/* 刚拿到拆分结果：默认勾哪些份、带哪些附件 */
function fpInit(){FP.items.forEach(it=>{it.on=!it.skip&&it.selected;it.fileOn={};it.files.forEach(f=>it.fileOn[f.name]=!f.warn)});
  const W=FP.whole;W.provs={};FP.items.forEach(it=>W.provs[it.group]=it.selected);W.fileOn={};W.files.forEach(f=>W.fileOn[f.name]=true);W.quote=false;W.toEdited=false;wholeRecalc();FP.base=JSON.parse(JSON.stringify(fwdSnapshot()))}
function renderForward(){if(WB.tab==='split')renderWork()}   // 正在写回复时，不去动它
function fwdTargetsHtml(){
  return `<div class="tgts">${FP.items.map((x,i)=>{const rows=x.files.reduce((n,f)=>n+(f.rows||0),0);
    return `<div class="tgt ${i===FI?'on':''} ${x.skip?'skip':''}" onclick="syncForm();FI=${i};renderForward()" title="${esc(x.skip||((x.to_names||[]).join('、')))}">
      <input type="checkbox" ${x.on&&!x.skip?'checked':''} ${x.skip?'disabled':''} onclick="event.stopPropagation();syncForm();FP.items[${i}].on=this.checked;renderForward()">
      ${x.kind==='person'?ic('user','i" style="width:13px;height:13px'):''}<b>${esc(x.group)}</b><span>${x.skip?esc(x.skip):(x.already?'已生成过':(rows?rows+' 行':x.files.length+' 个附件'))}</span></div>`}).join('')}</div>`}
function fwdFormHtml(){
  const it=FP.items[FI];if(!it)return '<div class="empty">没有可以分发的对象</div>';const lk=leaksIn(it);
  return `
     <div class="f"><label>收件人</label>${rcpHtml('ff_to')}${it.role_note?`<div class="rolen">${esc(it.role_note)}</div>`:''}</div>
     <div class="f"><label>抄送</label>${rcpHtml('ff_cc')}${(it.leaders||[]).some(e=>!it.cc.includes(e))?`<button class="btn sm" style="margin-top:6px" onclick="ffAddLeaders()">${ic('book')}+ 抄送：${esc((it.leaders||[]).filter(e=>!it.cc.includes(e)).map(e=>(personOf(e)||{}).name||e).join('、'))}</button>`:''}</div>
     <div class="f"><label>主题</label><input id="ff_subj" value="${esc(it.subject)}"></div>
     <div class="f"><label>${it.files.some(f=>f.inbody)?it.files.every(f=>f.inbody)?'正文下面的表格':'附件和正文下面的表格':'附件'}</label><div class="files" id="ff_files">${it.files.length?it.files.map(f=>`<label class="file"><input type="checkbox" value="${esc(f.name)}" ${it.fileOn[f.name]?'checked':''}>${ic(f.inbody?'list':'clip')}<span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(f.inbody?f.name.replace(/\.xlsx$/,''):f.name)}</span><span class="how">${esc(f.how)}${f.warn?`<br><b style="color:var(--redInk)">${esc(f.warn)}</b>`:''}</span>${fileBtns(f.name,it.group)}</label>`).join(''):'<div style="font-size:12px;color:var(--sub)">没有附件</div>'}</div></div>
     <div class="f"><label style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">正文<span class="sp"></span>
        ${FP.ai_ready&&FP.items.filter(x=>x.on&&!x.skip).length>1?`<button class="btn sm soft" onclick="aiRewriteAllBtn()" ${FP.aiAll?'disabled':''} title="一次写好所有勾选的，每封只用它自己的数据">${ic('spark')}${FP.aiAll?'AI 正在写…':`AI 按每份数据写正文（全部 ${FP.items.filter(x=>x.on&&!x.skip).length} 份）`}</button>`:''}
        <button class="btn sm" id="aiBodyBtn" onclick="aiRewrite()" ${FP.ai_ready?it.aiBusy?'disabled':'':'disabled title="请先开启 AI 模式"'}>${ic('spark')}${it.aiBusy?'AI 正在写…':'AI 改写正文'}</button>
        <button class="btn sm ghost" onclick="applyAll()">套用到全部</button></label>
        <textarea id="ff_body" data-mid="${esc(String(FP.msg_id))}" style="min-height:180px" oninput="FP.items[FI].body=this.value;FP.items[FI].edited=true">${esc(it.body)}</textarea>
        ${lk.length?`<div class="warn">正文里提到了其他对象：${lk.map(esc).join('、')}，每一份只能看到自己的信息，请检查</div>`:''}
        ${it.aiLeaks&&it.aiLeaks.length?`<div class="warn">AI 写的正文提到了：${it.aiLeaks.map(esc).join('、')}，请检查后再生成</div>`:''}</div>`}
function fwdBodyHtml(){
  if(!FP||FP.loading)return `<div class="wbwait"><div class="spinner"></div>正在保存附件、分析怎么拆分……大文件可能需要半分钟</div>`;
  if(FP.error)return `<div class="wbwait" style="color:var(--redInk)">${esc(FP.error)}</div>`;
  if(FP.done)return fwdDoneHtml();
  if(FP.unsplit){const ft=(FP.file_targets||[]).length;return `${restrictHtml()}<div class="note" style="margin:0 0 14px"><b>${ft?'还不能分发：':'这封邮件没法拆分分发：'}</b>${esc(FP.unsplit)}。</div>
     ${ft?fwdFilesHtml():''}
     <div style="font-size:13px;color:var(--ink2);line-height:1.8">${ft?'选好以后，每个人只会收到自己的那份。':'拆分分发是让每个人只收到自己那一部分。'}也可以用「转发」，但所有收件人会看到同样的内容和全部附件。</div>
     <div style="margin-top:14px;display:flex;gap:8px"><button class="btn ${ft||FP.restrict?'':'pri'}" onclick="wbToForward(FP.unsplitTo)">${ic('send')}改用转发${FP.unsplitTo.length?'，填好收件人':''}</button><button class="btn" onclick="wbTab('reply')">回复发件人</button></div>`}
  return `${topBar()}${whoBox(FP)}${FP.chkOpen?checkPanel():''}${FP.infoOpen?infoPanel():''}${restrictHtml()}${fwdHowHtml()}${fwdFilesHtml()}${fwdTargetsHtml()}<div style="margin-top:14px">${fwdFormHtml()}</div>`}
function fwdFootHtml(){
  if(!FP||FP.loading||FP.error||FP.unsplit)return '';
  if(FP.done){const left=FP.done.filter(x=>!x.sent&&!x.off);return `<span class="sp"></span>
    ${left.length>1?`<button class="btn ghost" onclick="offDrop(${esc(JSON.stringify(left.map(x=>x.id)))},this)">都不发了</button>`:''}<button class="btn" onclick="wbDone()">${ic('check')}完成，下一封</button>
    ${left.length&&D.allow_send?`<button class="btn pri" onclick="sendAllDone()">${ic('send')}全部发送（${left.length} 封）…</button>`:''}`}
  const n=FP.items.filter(x=>x.on&&!x.skip).length;
  return `<label style="display:flex;gap:6px;align-items:center;font-size:13px;color:var(--ink2)" title="对方回信后自动打勾，在「跟进」里可以一键催办；要他们填表交回的，收齐后自动填回总表"><input type="checkbox" ${(FP.track??autoTrack((FP.items[FI]||{}).body))?'checked':''} onchange="FP.track=this.checked">追踪各份的回复</label><span class="sp"></span>
    <button class="btn pri" onclick="createForward()" title="${KEY}+回车" ${n?'':'disabled'}>${ic('send')}${FP.redo?`更新草稿（${n} 封）`:`生成 ${n} 封草稿`}</button>`}
function fwdAfter(){const box=$('#wbAct');
  if(FP&&FP.items&&!FP.done&&!FP.unsplit&&FP.items[FI]){const it=FP.items[FI];RCP.ff_to={get:()=>it.to,set:l=>{const first=!it.to.length&&l.length;it.to=l;if(first&&!it.skip&&(FP.new_objects||[]).includes(it.group)&&!it.on){it.on=true;setTimeout(renderForward,0)}},changed:saveFwdSoon};RCP.ff_cc={get:()=>it.cc,set:l=>{it.cc=l},changed:saveFwdSoon,ph:'可空'};
    mountRecips(box);hlArea('ff_body');box.oninput=saveFwdSoon;box.onchange=saveFwdSoon;saveFwdSoon()}
  const fc=$('#fw_chat');if(fc)fc.scrollTop=fc.scrollHeight}
async function applyAll(){syncForm();const src=FP.items[FI];
  /* AI 改写过的正文里是这个对象自己的数据，照抄过去会串到别人那里：改成让 AI 按各自的数据分别改写 */
  if(src.aiDone){const n=FP.items.filter(x=>x!==src&&x.on&&!x.skip).length;if(!n)return toast('没有其他要发的对象');
    if(!await uiConfirm(`${src.group} 的正文是 AI 按${src.group}自己的数据写的，直接套用会把${src.group}的客户和金额带到别的地方。\n改成让 AI 按各自的数据，把其余 ${n} 份分别改写？`))return;
    return aiRewriteAll(src)}
  FP.items.forEach(x=>{if(x!==src){const names=x.to_names.join('、');x.body=src.body.replace(/^.*?，你好：/, names+'，你好：').split(src.group).join(x.group)}});toast('已套用到每一份（称呼和对象名已自动替换），请逐个检查');renderForward()}
async function aiRewrite(){syncForm();const it=FP.items[FI];if(it.aiBusy)return;await aiRewriteAll(null,[it],'',null,true)}
async function aiRewriteAllBtn(){syncForm();const J=fpJob(),l=await skipEdited(FP.items.filter(x=>x.on&&!x.skip),x=>x.group);if(!l.length)return;
  fpIn(J,()=>{FP.aiAll=true;renderForward()});const off=fpBusy(J);await aiRewriteAll(null,l,'',J);fpIn(J,()=>{FP.aiAll=false;renderForward();saveFwdSoon()});off()}
/* 按各自的数据改写若干份。返回没写成的；one=只改一份时不报数 */
async function aiRewriteAll(src,only,how,J,one){J=J||fpJob();const list=(only||FP.items.filter(x=>x!==src&&x.on&&!x.skip)).map(x=>({p:x.group,body:x.body}));let done=0,bad=[],err='';
  const off=fpBusy(J),cur=p=>FP.items.find(x=>x.group===p),tip=()=>{if(!one)toast(`AI 正在按各自的数据改写：${done}/${list.length}`,60000)};
  fpIn(J,()=>{list.forEach(x=>{const i=cur(x.p);if(i)i.aiBusy=true});tip();renderForward()});
  await Promise.all(list.map(async({p,body})=>{const r=await post('/api/forward/ai_body',{msg_id:J.mid,group:p,current:body,instruction:how||''});done++;if(!r.ok){bad.push(p);err=r.error}
    fpIn(J,()=>{syncForm();const x=cur(p);if(x){x.aiBusy=false;if(r.ok){x.body=r.result.body;x.aiLeaks=r.result.leaks;x.aiDone=true;x.edited=false}}tip();renderForward()})}));
  fpIn(J,()=>{if(!one)toast(bad.length?`改写完成，${bad.join('、')} 没写成：${err}。可以单独再点一次`:`${list.length} 份都按各自的数据改写好了，请逐个检查`,6000);else if(bad.length)toast('没写成：'+err,6000);saveFwdSoon()});
  off(bad.length<list.length);return bad}
async function _createForward(){syncForm();if(FPN.has(FP.sid))return toast('AI 还在写这一封，写完再生成草稿');let payload;
  if(FP.mode==='whole'){const W=FP.whole;const provs=Object.keys(W.provs).filter(p=>W.provs[p]);
    if(!W.to.length)return toast('请填写收件人');
    if(!await uiConfirm(`直接转发给：${W.to.join('、')}\n原邮件内容和所选附件会原样给到他们，确定生成草稿？`))return;
    payload=[{mode:'whole',groups:provs,to:W.to,cc:W.cc,subject:W.subject,body:W.body,files:W.files.filter(f=>W.fileOn[f.name]).map(f=>f.name),include_quote:W.quote}];
  }else{
    const items=FP.items.filter(x=>x.on&&!x.skip);
    const bad=items.filter(x=>leaksIn(x).length);
    if(bad.length&&!await uiConfirm(`${bad.map(x=>x.group).join('、')} 的正文提到了其他对象，确定继续？`))return;
    payload=items.map(x=>({same:!!(FP.redo&&FP.seed&&FP.seed[x.group]&&FP.seed[x.group].body===x.body),group:x.group,to:x.to,cc:x.cc,subject:x.subject,body:x.body,files:x.files.filter(f=>x.fileOn[f.name]).map(f=>f.name),track:FP.track??autoTrack(x.body)}));
  }
  const pb=$('#wbAct .wf .pri');if(pb)pb.disabled=true;
  const fp=FP,r=await post('/api/forward/create',{msg_id:fp.msg_id,items:payload,replace:!!FP.redo});
  if(!r.ok){if(pb)pb.disabled=false;return toast('失败：'+r.error,6000)}
  const res=r.result;load();post('/api/edit/put',{key:'fwd:'+fp.msg_id,data:null});if(FP===fp)clearTimeout(fwdSaveH);
  const by={};res.drafts.forEach(d=>{(by[d.draft_id]=by[d.draft_id]||{id:d.draft_id,provs:[],to:d.to,files:[...d.files,...(d.inbody||[])]}).provs.push(d.group)});
  fp.done=Object.values(by);fp.doneNotes=[...res.warnings,...res.skipped,...oldSay(res.swept)];fp.redid=!!fp.redo;fp.redo=0;fp.seed=null;fp.auto_note=null;post('/api/rules',{op:'find',msg_id:fp.msg_id}).then(x=>{if(x.ok){fp.rule=x.result||null;if(FP===fp&&view==='work')renderWork()}});FPS.delete(fp.msg_id);if(FP===fp)renderWork();else toast(`${fp.redid?'已改好':'已生成'} ${fp.done.length} 封草稿，在草稿箱里`,4000);wbRefreshList();}
function renderForwardDone(){renderWork()}
async function ruleFromFwd(b){const fp=FP;b.disabled=true;const r=await post('/api/rules',{op:'add',action:'split',msg_id:fp.msg_id});if(!r.ok){b.disabled=false;return toast('没设成：'+r.error,5000)}
  fp.rule=r.result;RU=r.rules;toast('已加到「自动化」：以后这类邮件一到就自动拆好，放进草稿箱等你发',5000);if(FP===fp)renderWork()}
/* 草稿写好以后还要改：回到编辑，从草稿现在的内容开始；改完点「更新草稿」，直接改在原来那几封上 */
function fwdSeed(all){const s=FP.seed;if(!s)return;FP.items.forEach(it=>{const d=s[it.group];if(all)it.on=!!d;if(!d)return;it.skip='';it.on=it.on||all;Object.assign(it,{to:[...d.to],cc:[...d.cc],subject:d.subject});if(d.body!=null){it.body=d.body;it.edited=true}
  if(all)it.files.forEach(f=>it.fileOn[f.name]=d.files.includes(f.name))})}
function fwdRedo(seed){FP.redo=FP.done.filter(d=>!d.sent&&!d.off&&(d.provs||[]).length).length;FP.done=null;FP.earlier=false;FP.seed=seed&&Object.keys(seed).length?seed:null;fwdSeed(true)}
async function fwdRedoNow(){const J=fpJob();toast('正在读取草稿现在的内容…',20000);const r=await post('/api/forward/drafted',{msg_id:J.mid});fpIn(J,()=>{if(!FP.done)return;fwdRedo(r.ok?r.result:null);renderWork();toast(r.ok?'改好后点「更新草稿」，直接改在草稿箱里原来那几封上':'没读到草稿现在的内容，先按默认写法：'+r.error,r.ok?4000:8000)})}
/* 哪里不对，直接说：说完就到这封邮件的 AI 助理里照着改 */
const askFixHtml=mid=>`<div class="askfix">${ic('spark')}<input type="text" maxlength="300" aria-label="跟 AI 说要怎么改" placeholder="哪里不对，直接说要怎么改" onkeydown="if(event.key==='Enter'&&!event.isComposing)askFix(${jsArg(mid)},this)"><button type="button" class="btn sm pri" onclick="askFix(${jsArg(mid)},this.previousElementSibling)">让 AI 改</button></div>`;
async function askFix(mid,el){const t=el.value.trim();mid=String(mid);if(!t)return el.focus();el.value='';
  if(!(view==='work'&&FP&&String(FP.msg_id)===mid&&FP.items)){openWork(mid,'split');for(let i=0;i<240&&!(WB.mid===mid&&FP&&(FP.items||FP.error)&&!FP.loading);i++){await new Promise(r=>setTimeout(r,250));if(i>8&&WB.mid!==mid)return}
    if(!FP||!FP.items)return toast('这封邮件没有打开成功，没有改',6000)}
  fwdChat(t)}
/* 不再要的旧草稿没删成：说清楚是哪封、为什么 */
const oldSay=r=>[...Object.entries(r&&r.left||{}).map(([k,w])=>`${k}：原来那封草稿还在，请到草稿箱看一下再删，免得发重复（${w}）`)].filter(Boolean);
function fwdDoneHtml(){const list=FP.done,over=list.every(x=>x.sent||x.off);
  const rk=FP.rule===undefined?'':FP.rule?`<div class="note" style="margin:0 0 12px">${ic('zap')} 这类邮件已经设了自动化：以后一到就自动拆好，${FP.rule.send?'没有疑问就直接发出':'放进草稿箱等你发'}。<a class="lnk" onclick="go('rules')">查看</a></div>`
    :`<div class="note" style="margin:0 0 12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap"><span style="flex:1;min-width:200px">以后同一个人发来的这类邮件，要不要一到就按这次的拆法自动拆好？只放进草稿箱，不会自动发送。</span><button class="btn sm" onclick="ruleFromFwd(this)">${ic('zap')}以后都自动拆好</button></div>`;
  return `<div class="note ok" style="margin:0 0 12px"><b>${FP.earlier?'已经拆好':FP.redid?'已改好':'已生成'} ${list.length} 封草稿</b>，都在${D.mail_kind==='outlook'?' Outlook ':''}草稿箱里。${list.every(x=>x.sent)?'都已发送。':over?'没有等你发的了。':'检查后可以在这里发送。'}${FP.earlier?` <a class="lnk" onclick="fwdRedoNow()">重新拆分</a>`:''}</div>${over?'':autoNote(FP.auto_note,FP.msg_id,list.some(x=>x.sent))}${FP.ai_ready&&!over?askFixHtml(FP.msg_id):''}${ownHtml(FP.owners)}${rk}
    ${FP.doneNotes.length?`<div class="note" style="margin-top:0">${FP.doneNotes.map(esc).join('<br>')}</div>`:''}
    ${list.map(x=>`<div class="item" style="align-items:center"><div class="body"><div class="tt">${esc(x.provs.join('、'))}</div>
      <div class="meta">收件人：${x.to.map(e=>esc((nameOf(e)?nameOf(e)+' ':'')+e)).join('、')}</div>
      ${x.files.length?`<div class="att">${ic('clip')}<span>${attLinks(x.files,FP.msg_id,x.provs[0])}</span></div>`:''}</div>
      <div class="right">${x.sent?'<span class="due" style="background:var(--greenSoft);color:var(--greenInk)">已发送</span>':x.off?`<span class="chip">不发了</span>${offHtml(x,'btn sm ghost')}`:`<button class="btn sm ghost" onclick="offDrop([${jsArg(x.id)}],this)">不发了</button>${!D.allow_send?'':`<button class="btn sm" onclick="sendOne(${jsArg(x.id)})">${ic('send')}发送</button>`}`}</div></div>`).join('')}`}
async function sendOne(id){const fp=FP;await loadDir();if(await sendDrafts([id])){fp.done.find(x=>x.id===id).sent=true;if(FP===fp)renderForwardDone()}}
async function sendAllDone(){const fp=FP;await loadDir();const ids=fp.done.filter(x=>!x.sent&&!x.off).map(x=>x.id);const ok=await sendDrafts(ids);if(ok){(ok.sentIds||[]).forEach(i=>{const x=fp.done.find(d=>d.id===i);if(x)x.sent=true});if(FP===fp)renderForwardDone()}}

/* ---------- 发送草稿（统一入口：先确认开关，再列出收件人确认） ---------- */
const myDom=from=>((from||D.my_email||'').split('@')[1]||'').toLowerCase(),isExt=(e,from)=>!!myDom(from)&&!String(e).toLowerCase().endsWith('@'+myDom(from));
/* 存成草稿以后你可能到邮箱里去发，不经过下面的确认框：看着不对劲的，存的时候就说 */
async function preCheck(ids){const r=await post('/api/precheck',{draft_ids:ids});if(!r.ok||!r.result.length)return;
  await uiDialog({title:'草稿存好了，发之前看一下',ok:'知道了',cancel:'',msg:r.result.map(x=>`${x.subject}\n${x.warn.map(w=>'⚠ '+w).join('\n')}`).join('\n\n')})}
async function _sendDrafts(ids,own){   // own：发完由调用的地方自己标完成
  if(!D.allow_send){   // 发送开关只在「设置」里开，不在发送流程里顺手打开
    if(await uiConfirm('这封邮件已经在草稿箱里，可以到邮箱里检查后发送。\n想在这里直接发送，先到「设置 → 安全」打开「允许发送邮件」。',{ok:'去设置',title:'现在只存草稿'}))goSet('安全');
    return false}
  const p=await post('/api/send/prepare_batch',{draft_ids:ids});
  if(!p.ok){toast(p.error,6000);return false}
  // 防误发：不是自己公司域名的收件人标出「外部」
  const dom=[...new Set(p.result.map(x=>myDom(x.from)))].join('、@');
  const lab=(l,from)=>l.map(e=>(nameOf(e)?nameOf(e)+' ':'')+e+(isExt(e,from)?'【外部】':'')).join('、')||'无';
  const nExt=new Set(p.result.flatMap(x=>[...x.to,...x.cc].filter(e=>isExt(e,x.from)))).size;
  const text=p.result.map((x,i)=>`${i+1}. ${x.subject}${x.from?`\n   发件邮箱：${x.from}`:''}\n   收件人：${lab(x.to,x.from)}\n   抄送：${lab(x.cc,x.from)}${x.blank?'\n   ⚠ 正文是空的，只有签名':x.say?`\n   正文：${x.say}…`:''}${(x.gaps||[]).length?`\n   ⚠ 正文里还有没填的：${x.gaps.join('、')}`:''}${(x.warn||[]).map(w=>`\n   ⚠ ${w}`).join('')}`).join('\n\n');
  const nW=p.result.filter(x=>x.blank||(x.gaps||[]).length||(x.warn||[]).length).length;
  if(!await uiConfirm(`${nW?`⚠ ${p.result.length>1?`有 ${nW} 封`:'这封'}可能有问题，看一下下面标了 ⚠ 的地方。\n`:''}${nExt?`⚠ 其中有 ${nExt} 个外部地址（不是 @${dom}），请再核对一遍。`:''}\n\n${text}`,{title:`确认发送 ${p.result.length} 封邮件？发出后无法撤回`,danger:true,ok:nW?'没问题，发送':'确认发送'})){toast('已取消，草稿仍在草稿箱');return false}
  const r=await post('/api/send/confirm_batch',{items:p.result.map(x=>({draft_id:x.draft_id,token:x.token}))});
  if(!r.ok){toast('发送失败：'+r.error,6000);return false}
  const okList=r.result.filter(x=>x.ok),bad=r.result.filter(x=>!x.ok);
  const no=okList.filter(x=>(x.refused||[]).length).map(x=>`《${x.subject}》有人的邮箱拒收，没有收到：${x.refused.join('、')}`);
  const said=`已发送 ${okList.length} 封`+(bad.length?`，失败 ${bad.length} 封：${bad.map(x=>x.error).join('；')}`:'')+(no.length?`。${no.join('；')}`:''),ms=bad.length||no.length?12000:6000;toast(said,ms);
  await load();if(!own)askDone(okList.filter(x=>x.msg_id&&!x.left).map(x=>String(x.msg_id)),said,Math.max(ms,10000));
  return {sentIds:okList.map(x=>x.draft_id)}}
/* 发完不弹窗：这封的草稿都发出去了，提示条上顺手能把待办标为完成；还有没发的就先不提 */
async function askDone(msgIds,said='邮件已发出',ms=10000){const ts=[...new Map((D.open_all||[]).filter(t=>t.status==='open'&&t.msgs.some(m=>msgIds.includes(String(m.id)))).map(t=>[t.id,t])).values()];
  if(ts.length)toastGo(said,()=>bulkDone(ts.map(t=>t.id)),ms,ts.length>1?`${ts.length} 条待办标为完成`:'待办标为完成')}
async function dismissFwd(id){const r=await post('/api/forward/dismiss',{todo_id:id});if(!r.ok)return toast(r.error,6000);toastUndo('已标记为不是转发',r.undo,8000);DONE=null;load()}

/* ---------- AI 助理 ---------- */
/* 每个对话各管各的：一个还在回答时可以去开新的或翻旧的，答完存进它自己那里。历史存在本机（后台 chats.py） */
const chNew=msgs=>({id:Date.now().toString(36)+Math.random().toString(36).slice(2,8),msgs:msgs||[]});
let CH=chNew(),CHL=null;   // CH 正在看的对话；CHL 不为空时显示历史列表
try{const o=JSON.parse(sessionStorage.getItem('chat')||'null');if(Array.isArray(o))CH=chNew(o);else if(o&&o.id)CH={id:o.id,msgs:o.msgs}}catch(e){}
const CHBUSY=new Map();    // 还在回答的对话
const QUICK=['今天我最该先处理哪几件事？','有哪些转发还没做？','最近谁找我有急事？','帮我总结一下昨天的邮件','哪些待办已经逾期了？'];
function chKeep(){try{sessionStorage.setItem('chat',JSON.stringify({id:CH.id,msgs:CH.msgs.slice(-40)}))}catch(e){}}
function saveChat(ch=CH){if(ch===CH)chKeep();if(ch.msgs.length&&!ch.dead)return post('/api/chats',{op:'save',id:ch.id,msgs:ch.msgs})}
function openAssistant(){$('#drawer').classList.add('on');document.body.classList.add('aion');renderChat();setTimeout(()=>$('#ask').focus(),200)}
function closeAssistant(){$('#drawer').classList.remove('on');document.body.classList.remove('aion')}
function newChat(){CH=chNew();CHL=null;chKeep();renderChat();$('#ask').focus()}
async function chList(){if(CHL){CHL=null;return renderChat()}const r=await getJ('/api/chats');if(!r||!r.ok)return toast('现在看不了历史对话，重启 MindDesk 后再试',5000);CHL=r.result;renderChat()}
async function chOpen(id){let c=id===CH.id?CH:CHBUSY.get(id);if(!c){const r=await post('/api/chats',{op:'get',id});if(!r.ok)return toast(r.error,5000);c=r.result}
  CH=c;CHL=null;chKeep();renderChat()}
function chGone(id){const c=CHBUSY.get(id);if(c)c.dead=true;if(CH.id===id){CH=chNew();chKeep()}}
async function chDel(id){const x=CHL.find(c=>c.id===id);if(!await uiConfirm(`删除对话「${x.title}」？删除后无法恢复。`,{ok:'删除'}))return;
  const r=await post('/api/chats',{op:'delete',id});if(!r.ok)return toast(r.error,5000);chGone(id);if(CHL)CHL=CHL.filter(c=>c.id!==id);renderChat();toast('已删除')}
async function chClear(){if(!await uiConfirm(`删除全部 ${CHL.length} 个历史对话？删除后无法恢复。`,{ok:'全部删除'}))return;
  const r=await post('/api/chats',{op:'clear'});if(!r.ok)return toast(r.error,5000);[...CHBUSY.keys(),CH.id].forEach(chGone);CHL=[];renderChat();toast('已全部删除')}
function chListHtml(){return CHL.length?`<div class="chl-h"><span>共 ${CHL.length} 个对话，只存在这台电脑上</span><span class="sp"></span><a class="lnk" onclick="chClear()">全部删除</a></div>`+CHL.map(c=>`<div class="chl ${c.id===CH.id?'on':''}"><div class="chl-m" onclick="chOpen('${c.id}')"><b>${esc(c.title)}</b><span>${fmtTime(c.time)} · ${c.n} 次提问${CHBUSY.has(c.id)?' · 正在回答':''}</span></div><button class="btn sm ghost" aria-label="删除对话：${esc(c.title)}" onclick="chDel('${c.id}')">删除</button></div>`).join(''):emptyBox('还没有历史对话')}
function fmtReply(t){return esc(t).replace(/\[\[(email|todo):([0-9a-f]{1,32})\|([^\]]+)\]\]/g,(m,k,id,title)=>k==='email'?`<a class="ref" onclick="openMsg('${id}')">${title}</a>`:`<a class="ref" onclick="openTodo('${id}')">${title}</a>`).replace(/\*\*(.+?)\*\*/g,'<b>$1</b>')}
const STEPN={get_overview:'查看工作概况',search_emails:'搜索邮件',search_library:'查资料库',get_board:'查你的数据',read_email:'阅读邮件',list_todos:'查看待办',explain_email:'查识别依据',suggest_open_email:'建议打开邮件',suggest_complete_todo:'建议完成待办',suggest_forward:'建议转发',suggest_reply_draft:'起草回复',suggest_new_mail:'写邮件',suggest_add_todo:'建议加待办',get_meeting:'查会议',list_meetings:'查日程',read_attachment:'读附件表格',list_waits:'查等待回复',compare_with_last:'和上期比'};
Object.values(PLUG).forEach(p=>Object.assign(STEPN,p.steps||{}));
function actHtml(a,i,j){
  const short=t=>esc((t||'').length>18?(t||'').slice(0,18)+'…':(t||''));
  if(a.type==='open_email')return `<button class="btn sm" title="${esc(a.subject)}" onclick="openMsg(${jsArg(a.email_id)})">${ic('open')}${short(a.subject)}</button>`;
  if(a.type==='complete_todo')return a.done?`<button class="btn sm" disabled>${ic('check')}已完成</button>`:`<button class="btn sm" title="${esc(a.title)}" onclick="doAct(${i},${j})">${ic('check')}完成：${short(a.title)}</button>`;
  if(a.type==='forward')return `<button class="btn sm${a.whole?' pri':''}" title="${esc(a.subject)}" onclick="${a.whole?`openPassFromChat(${i},${j})`:`openForward(${jsArg(a.email_id)})`}">${ic('send')}转发：${short(String(a.subject||'').replace(/^((回复|答复|转发|RE|FW|Fwd)\s*[:：]\s*)+/i,''))}</button>`;
  if(a.type==='new_mail')return `<button class="btn sm pri" title="${esc(a.subject)}" onclick="openNewMailFromChat(${i},${j})">${ic('mail')}在写邮件里打开：${short(a.subject)}</button>`;
  if(a.type==='rule')return `<button class="btn sm pri" title="${esc(a.text)}" onclick="rnFromChat(${jsArg(a.text)},${jsArg(a.email_id||'')})">${ic('zap')}设成自动化</button>`;
  if(a.type==='reply_draft')return `<button class="btn sm pri" title="${esc(a.subject)}" onclick="openReplyFromChat(${i},${j})">${ic('mail')}查看回复草稿</button>`;
  if(a.type==='memory')return a.done?`<button class="btn sm" disabled>已撤销</button>`:`<span class="memchip" title="${esc(a.text)}">${ic('check')}已记住：${short(a.text)}</span><button class="btn sm ghost" onclick="doAct(${i},${j})">撤销</button>`;
  if(a.type==='regnote')return a.done?`<button class="btn sm" disabled>已撤销</button>`:`<span class="memchip" title="${esc(a.text)}">${ic('check')}记到「${short(a.name)}」：${short(a.text)}</span><button class="btn sm ghost" onclick="doAct(${i},${j})">撤销</button>`;
  if(a.type==='add_todo')return a.done?`<button class="btn sm" disabled>${ic('check')}已添加：${short(a.title)}</button>`
    :`<span style="display:inline-flex;gap:4px"><button class="btn sm pri" title="${esc(a.title)}${a.deadline?' · '+esc(dlShort(a.deadline)):''}" onclick="doAct(${i},${j})">${ic('plus')}添加待办：${short(a.title)}${a.deadline?' · '+esc(dlShort(a.deadline)):''}</button><button class="btn sm ghost" onclick="actEditTodo(${i},${j})">先编辑</button></span>`;
  return '';
}
function renderChat(){
  const box=$('#chat'),CHAT=CH.msgs;$('#chHist').textContent=CHL?'返回':'历史';$('#drawer').classList.toggle('hist',!!CHL);
  if(CHL){const top=box.scrollTop,was=box.dataset.l;box.dataset.l='1';box.innerHTML=chListHtml();box.scrollTop=was?top:0;return}delete box.dataset.l;
  if(!CHAT.length){box.innerHTML=`<div class="bub ai">你好，我是 AI 助理。可以帮你：\n· 找邮件、读邮件、总结邮件\n· 梳理今天该先做什么\n· 解释某封邮件为什么被识别成待办或待转发\n· 起草回复、准备转发（放进草稿箱，由你确认）${D&&D.ai_enabled?'':'\n\n现在 AI 模式还没开启，请先到「设置 → 大模型」里打开。'}</div>`}
  else box.innerHTML=CHAT.map((m,i)=>m.role==='user'?`<div class="bub me">${esc(m.content)}${bubFiles(m)}</div>`:
     (m.steps&&m.steps.length?`<div class="steps">${m.steps.map(s=>`<span>${esc(STEPN[s.tool]||s.tool)}</span>`).join('')}</div>`:'')+
     `<div class="bub ai">${m.error?`<span style="color:var(--redInk)">${esc(m.error)}</span>`:fmtReply(m.content)}</div>`+((m.actions||[]).length?`<div class="acts2">${m.actions.map((a,j)=>actHtml(a,i,j)).join('')}</div>`:'')).join('')
     +(CHBUSY.has(CH.id)?'<div class="bub ai typing"><i></i><i></i><i></i></div>':'');
  $('#quick').innerHTML=CHAT.length?'':QUICK.map(q=>`<span onclick="send(${jsArg(q)})">${esc(q)}</span>`).join('');
  box.scrollTop=box.scrollHeight;
}
/* 对话框附件：点回形针、粘贴截图或拖进来；上传后服务器先取出文字（截图做文字识别），发送时随这句话一起给 AI */
let ASKF=[];
function renderAskFiles(){const b=$('#askFiles');if(!b)return;b.innerHTML=ASKF.map((f,i)=>`<span class="afc" title="${esc(f.name)}${f.kind?'（'+esc(f.kind)+'）':''}">${f.busy?'<span class="spinner sm"></span>':ic(f.kind==='图片'?'image':'clip')}<span>${esc(f.name)}</span>${f.busy?'':`<b onclick="ASKF.splice(${i},1);renderAskFiles()" title="移除">×</b>`}</span>`).join('')}
async function askUpload(files){for(const f of files){if(!f)continue;if(f.size>25*1048576){toast(`${f.name||'文件'} 超过 25MB`,5000);continue}
    const name=f.name&&f.name!=='image.png'?f.name:`截图-${new Date().toTimeString().slice(0,8).replace(/:/g,'')}.png`;
    const it={name,busy:true};ASKF.push(it);renderAskFiles();
    const data=await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(fr.result);fr.readAsDataURL(f)});
    const r=await post('/api/assistant/upload',{name,data});
    if(!r.ok){ASKF=ASKF.filter(x=>x!==it);renderAskFiles();toast(`${name} 添加失败：${r.error}`,6000);continue}
    Object.assign(it,r.result,{busy:false});renderAskFiles()}}
document.addEventListener('paste',e=>{if(!$('#drawer')||!$('#drawer').classList.contains('on')||!e.target.closest||!e.target.closest('#drawer'))return;
  const fs=[...(e.clipboardData||{}).files||[]];if(fs.length){e.preventDefault();askUpload(fs)}});
/* 写邮件：把文件拖到右侧编辑区，或在那里粘贴文件，都当作附件（拆分分发里是共同附件） */
['dragover','dragleave','drop'].forEach(ev=>document.addEventListener(ev,e=>{if(view!=='compose'||!e.target.closest)return;const d=e.target.closest('#v-compose .nm-ed')||e.target.closest('#v-compose .wbcol');if(!d)return;
  if(!e.dataTransfer||![...e.dataTransfer.types].includes('Files'))return;e.preventDefault();d.classList.toggle('drop',ev==='dragover');if(ev==='drop')nmUpload({files:e.dataTransfer.files})}));
document.addEventListener('paste',e=>{if(view!=='compose'||!e.target.closest||!e.target.closest('#v-compose'))return;
  const fs=[...((e.clipboardData||{}).files||[])];if(!fs.length)return;e.preventDefault();nmUpload({files:fs})});
['dragover','dragleave','drop'].forEach(ev=>document.addEventListener(ev,e=>{const d=$('#drawer');if(!d||!d.classList.contains('on')||!e.target.closest||!e.target.closest('#drawer'))return;
  if(!e.dataTransfer||![...e.dataTransfer.types].includes('Files'))return;e.preventDefault();d.classList.toggle('drop',ev==='dragover');if(ev==='drop')askUpload([...e.dataTransfer.files])}));
async function send(text){
  text=(text||$('#ask').value).trim();const ch=CH;if(CHBUSY.has(ch.id))return toast('上一个问题还在回答，稍等一下，或者先开个新对话',2500);
  if(ASKF.some(f=>f.busy))return toast('附件还在读取，稍等一下再发送');
  const files=ASKF.map(f=>({id:f.id,name:f.name,kind:f.kind}));if(!text&&files.length)text='看一下这个附件';
  if(!text)return;askClear('ask');ASKF=[];renderAskFiles();
  CHL=null;ch.msgs.push({role:'user',content:text,...(files.length?{files}:{})});CHBUSY.set(ch.id,ch);renderChat();saveChat(ch);
  const hist=ch.msgs.filter(m=>!m.error).map(m=>({role:m.role,content:m.content,...(m.files?{files:m.files.map(f=>f.id)}:{})}));
  let r;try{r=await post('/api/assistant',{history:hist})}catch(e){r={ok:false,error:String(e)}}
  CHBUSY.delete(ch.id);
  if(r.ok)ch.msgs.push({role:'assistant',content:r.result.reply,actions:r.result.actions,steps:r.result.steps});
  else ch.msgs.push({role:'assistant',content:'',error:r.error});
  if(ch.dead)return;saveChat(ch);
  if(CH===ch||CHL)renderChat();if(CH!==ch)toastGo('AI 助理回答好了：'+ch.msgs.find(m=>m.role==='user').content.slice(0,20),()=>{openAssistant();chOpen(ch.id)});
}
function openTodo(id){const all=[...(D.open_all||[]),...D.alerts,...D.forwards,...D.mine,...D.approves,...D.suspected,...(DONE||[])];
  const t=all.find(x=>x.id===id);if(t)openMsg(t.msg_id);else toast('这条待办可能已完成或已被移除')}
async function doAct(i,j){const ch=CH,a=ch.msgs[i].actions[j];
  if(a.type==='complete_todo'){const r=await post('/api/todo',{id:a.todo_id,status:'done'});if(r.ok){a.done=true;toast('已完成');load()}}
  if(a.type==='memory'){const r=await post('/api/memory',{op:'delete',id:a.id});if(!r.ok)return toast(r.error,5000);a.done=true;toast('已撤销，没有记住')}
  if(a.type==='regnote'){const r=await post('/api/regular',{op:'note_del',id:a.reg,note:a.id});if(!r.ok)return toast(r.error,5000);a.done=true;if(r.regulars)RG.items=r.regulars;toast('已撤销，没有记')}
  if(a.type==='add_todo'){const {type,done,...item}=a;const r=await post('/api/todo/manual/add',{item});if(!r.ok)return toast('添加失败：'+(r.error||''),5000);a.done=true;toast('已添加：'+a.title);load()}
  saveChat(ch);renderChat()}

/* 助理写好的新邮件 → 「写邮件」：收件人、正文、附件都带过去，你检查、可以继续让 AI 改，确认后才放进草稿箱 */
async function openNewMailFromChat(i,j){const a=CH.msgs[i].actions[j];await openNewMail();
  if(NM&&(NM.subject||NM.body||NM.to.length)&&!await uiConfirm('「写邮件」里还有一封没写完的邮件，换成这一封吗？（没写完的那封会被清掉）',{ok:'换成这封'}))return;
  const miss=(a.unresolved||[]).length?`；联系人里没找到：${a.unresolved.join('、')}，右边列出了可能是谁，确认一下就填上`:'';
  NM=Object.assign(nmBlank(),{to:a.to||[],cc:a.cc||[],unres:(a.unresolved||[]).map(n=>({name:n,as:'to'})),subject:a.subject,body:a.body,files:a.files||[],
    hist:[{role:'assistant',content:`这是 AI 助理写好的邮件${miss}。可以直接改，或者告诉我怎么改；确认后点「放进草稿箱」。`}]});
  closeAssistant();nmSaveSoon();renderNewMail()}
function actEditTodo(i,j){const a=CH.msgs[i].actions[j];openTodoEdit(null,{title:a.title,deadline:a.deadline,priority:a.priority,detail:a.detail,repeat:a.repeat,tags:a.tags,people:a.people})}
async function reclassify(){if(!await uiConfirm('用 AI 重新分类最近 7 天的邮件和所有未完成待办？大约需要 1~3 分钟，进度见左下角。'))return;
  const r=await post('/api/reclassify',{days:7});if(!r.ok)return toast(r.error);toast('已开始，进度见左下角');poll()}
function toggleWhy(el){const w=el.closest('.body').querySelector('.why');if(w)w.style.display=w.style.display==='none'?'block':'none'}

/* ---------- 对话式处理邮件（回复 / 回复全部 / 转发） ---------- */
let CP=null,DIR=null;
async function loadDir(){if(!DIR){const r=await getJ('/api/directory');if(r)DIR=r.contacts||[]}return DIR||[]}
function nameOf(e){const x=(DIR||[]).find(c=>c.email===e)||(CP&&CP.info.participants.find(p=>p.email===e));return x&&x.name?x.name:''}
async function openReply(id,body='',opts=null){return openWork(id,(opts&&opts.action)||'',{body,opts})}
function applyForwardPreset(opts){const d=CP.draft,i=CP.info;CP.pristine=true;CP.notice=opts.notice||'';d.action=opts.action||'forward';d.to=opts.to||[];d.cc=opts.cc||[];
  d.subject='转发：'+(i.subject||'').replace(/^((回复|答复|转发|RE|FW|Fwd)\s*[:：]\s*)+/i,'');d.attach_original=i.attachments.length>0;d.quote=false;
  const names=d.to.map(e=>(personOf(e)||{}).name).filter(Boolean);d.body=(names.length?names.join('、')+'，你好：':'各位好：')+'\n转发'+shortName(i.sender)+'的邮件《'+d.subject.replace(/^转发：/,'')+'》，请查收。\n{原文}\n谢谢！';CP.saved=null}
const CPS=new Map();   // AI 正在写、或写好你还没打开的回复：直接接着用，不重新读
/* 恢复的旧草稿，主题和这封邮件完全对不上：只用来判断没记归属的旧草稿（以前切换太快时可能存错过） */
function cpStray(cp){const n=s=>String(s||'').replace(/^((回复|答复|转发|RE|FW|Fwd)\s*[:：]\s*)+/i,'').replace(/[\s\W_]+/gu,m=>/[\p{L}\p{N}]/u.test(m)?m.replace(/[^\p{L}\p{N}]/gu,''):'').toLowerCase();
  const a=n(cp.draft.subject),b=n(cp.info.subject);if(a.length<4||b.length<4||a.includes(b)||b.includes(a))return false;
  const g=s=>new Set([...s].slice(1).map((c,i)=>s[i]+c)),x=g(a),y=g(b);let k=0;x.forEach(v=>{if(y.has(v))k++});return k/Math.min(x.size,y.size)<.3}
async function loadCompose(id,body='',opts=null){
  await loadDir();await loadPeople();
  const s=CPS.get(id);if(s&&(s.busy||!opts&&!(body&&body.trim()))){if(WB.mid!==id)return;if(!s.busy)CPS.delete(id);else if(opts||body&&body.trim())toast('AI 还在写这一封，写完再改',3000);s.resume=true;CP=s;return}
  CPS.delete(id);
  const r=await post('/api/compose/start',{email_id:id});
  if(WB.mid!==id)return;
  if(!r.ok){CP={id,error:r.error};return}
  const cp={id,info:r.result,draft:r.result.draft,hist:[],busy:false,saved:null,warn:[],cand:[],unres:[]};
  if(opts){CP=cp;applyForwardPreset(opts)}
  else if(body&&body.trim())cp.draft.body=body;
  else{const e=await post('/api/edit/get',{key:'cmp:'+id});if(WB.mid!==id)return;   // 读草稿时你已经切走了：不能放进现在打开的那封
    const dd=e.ok&&e.result&&e.result.data;
    if(dd&&((dd.hist||[]).length||(dd.draft&&(dd.draft.body||'').trim())||dd.saved)){
      /* 草稿上记着它属于哪封邮件；对不上的绝不放进来，另存一边 */
      if(dd.mid?String(dd.mid)!==String(id):dd.draft&&cpStray({draft:dd.draft,info:cp.info})){cp.aside=dd;post('/api/edit/put',{key:'aside:'+id,data:dd}).then(r=>{if(r.ok)post('/api/edit/put',{key:'cmp:'+id,data:null})})}
      else{Object.assign(cp,{draft:dd.draft||cp.draft,hist:histFix(dd.hist),saved:dd.saved||null,sent:!!dd.sent});cp.restored=e.result.time}}}
  CP=cp}
let cpSaveH=null;
function cpSnapshot(cp=CP){return {mid:cp.id,draft:cp.draft,hist:cp.hist,saved:cp.saved,sent:!!cp.sent}}
function cpMeaningful(){return CP&&!CP.sent&&!CP.pristine&&(CP.hist.length||(CP.draft.body||'').trim()||CP.saved)}
/* 没改过就不重新存：只是打开看看，不能把旧草稿的时间刷成现在 */
function cpPut(){const data=cpMeaningful()?cpSnapshot():null,k=JSON.stringify(data);if(k===CP.last)return;CP.last=k;post('/api/edit/put',{key:'cmp:'+CP.id,data})}
function cpTake(){const a=CP&&CP.aside;if(!a)return;CP.aside=null;CP.draft=a.draft;CP.hist=histFix(a.hist);CP.saved=null;CP.pristine=false;WB.tab=CP.draft.action||'reply';renderCompose()}
function saveCpSoon(){if(!CP)return;clearTimeout(cpSaveH);const cp=CP;cpSaveH=setTimeout(()=>{if(CP===cp&&CP){syncCompose();cpPut()}},600)}
async function resetCompose(){if(!await uiConfirm('清空对话和草稿，重新开始？'))return;const id=CP.id,t=WB.tab;post('/api/edit/put',{key:'cmp:'+id,data:null}).then(async()=>{CPS.delete(id);if(WB.mid!==id)return;CP=null;renderWork();await loadCompose(id,' ');if(WB.mid!==id)return;if(!CP||CP.error)return renderWork();CP.draft.body='';CP.restored=null;if(t!=='split'&&t!==CP.draft.action)setAction(t);else renderWork()})}
function cpSaveNow(){if(CP&&CP.info){syncCompose();clearTimeout(cpSaveH);cpPut()}}
function syncCompose(){if(!CP||($('#cp_body')||{dataset:{}}).dataset.mid!==String(CP.id))return;   // 输入框还是上一封的，不能当成这一封的
  const d=CP.draft;
  CP.badNames=[];d.subject=$('#cp_subj').value;d.body=$('#cp_body').value;
  const a=$('#cp_att');if(a)d.attach_original=a.checked;const q=$('#cp_quote');if(q)d.quote=q.checked;const t=$('#cp_tabs');if(t)d.tables=t.checked}
/* 转发分两种：不带原邮件（默认）和带原邮件。{原文} 发出时换成原邮件写的内容，格式不变 */
const FW_BODY='各位好：\n下面这件事请查看：\n{原文}';
function cpKind(q){syncCompose();CP.draft.quote=q;CP.pristine=false;CP.saved=null;renderCompose()}
function cpSlot(){syncCompose();const d=CP.draft;d.body=(d.body.trimEnd()+'\n{原文}').trimStart();CP.pristine=false;CP.saved=null;renderCompose()}
const tabFrame=h=>`<iframe class="fwtab" sandbox="" title="原文里的表格" srcdoc="${esc('<body style="margin:8px;font:14px sans-serif;background:#fff">'+h+'</body>')}"></iframe>`;
function cpKindHtml(){const i=CP.info,d=CP.draft,n=(i.tables||[]).length,has=d.body.includes('{原文}');
  return `<div class="f fwk"><label>转发方式</label><div class="seg" role="group" aria-label="转发方式"><button type="button" class="${d.quote?'':'on'}" aria-pressed="${!d.quote}" onclick="cpKind(false)">不带原邮件</button><button type="button" class="${d.quote?'on':''}" aria-pressed="${!!d.quote}" onclick="cpKind(true)">带原邮件</button></div>
    <div class="tipline">${d.quote?'你写的话下面，附上完整的原邮件，包括发件人、收件人和以前的往来':has?'对方看不到原邮件是谁发的、发给了谁。正文里的 {原文} 发出时换成原邮件写的内容，格式不变':`对方只看到你写的话${n&&d.tables!==false?'和下面的表格':''}。<a class="lnk" onclick="cpSlot()">把原文放进来</a>`}</div>
    ${!d.quote&&!has&&n?`<label class="ck"><input type="checkbox" id="cp_tabs" ${d.tables!==false?'checked':''} onchange="syncCompose();CP.saved=null;CP.pristine=false;renderCompose()">带上原文里的 ${n} 张表格，样式不变</label>${d.tables!==false?`<details class="fwtabs"><summary>看看表格的样子</summary>${i.tables.map(tabFrame).join('')}</details>`:''}`:''}</div>`}
function setAction(a){syncCompose();CP.notice='';const d=CP.draft,i=CP.info,f=a==='forward';if(f!==(d.action==='forward')){d.quote=!f;if(f&&!d.body.trim())d.body=FW_BODY;else if(!f&&d.body===FW_BODY)d.body=''}d.action=a;
  const base=(i.subject||'').replace(/^((回复|答复|转发|RE|FW|Fwd)\s*[:：]\s*)+/i,'');
  d.subject=(a==='forward'?'转发：':'回复：')+base;
  if(a==='reply')d.to=i.sender_email?[i.sender_email]:[];
  if(a==='reply_all'){d.to=[...new Set([i.sender_email,...(i.orig_to||[])].filter(Boolean))];d.cc=(i.orig_cc||[]).filter(e=>!d.to.includes(e))}
  if(a==='forward'){d.to=[];d.attach_original=i.attachments.length>0}
  CP.saved=null;if(WB.tab!=='split')WB.tab=a;renderCompose()}
function renderCompose(){if(WB.tab==='split')syncForm();renderWork()}
function cpChatHtml(){const i=CP.info;
  const chat=CP.hist.map(h=>h.role==='user'?`<div class="bub me">${esc(h.shown||h.content)}</div>`:`<div class="bub ai">${esc(h.content)}</div>`+ruleBtn(h,CP.id)).join('')+(CP.busy?'<div class="bub ai typing"><i></i><i></i><i></i></div>':'');
  return `<div class="wbai-h">${ic('spark')}<span class="wbai-t">AI 助理</span><span class="sp"></span>${CP.hist.length?`<a class="lnk" onclick="resetCompose()">重新开始</a>`:''}${mvSw()}</div>
     <div class="wbai-c" id="cp_chat"><div id="wbPlan">${mailPlanHtml(String(CP.id))}</div>${chat||`<div class="wbai-tip">也可以直接说怎么处理，比如「回复说本周内完成」「转发给张三，抄送李四」</div>`}</div>
     <div class="quick one"><span class="qmain" title="AI 看完这封邮件，自己判断该回复、转发、拆分，还是不用写" onclick="cpAuto()">${ic('spark')}智能处理</span>${cpQuicks().map(l=>`<span onclick="cpSend(${jsArg(l)})">${esc(l)}</span>`).join('')}</div>
     <div class="din" style="padding:10px 12px 12px"><textarea id="cp_ask" placeholder="${i.ai_ready?'说说要怎么处理，回车发送':'AI 模式未开启，可直接在右边手动编辑'}" ${i.ai_ready?'':'disabled'} onkeydown="if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();cpSend()}"></textarea><button class="btn pri" onclick="cpSend()" ${i.ai_ready&&!CP.busy?'':'disabled'}>发送</button></div>`}
function cpFormHtml(){const i=CP.info,d=CP.draft;
  const warnHtml=[CP.aside?`<div class="note" style="margin:0 0 10px">有一份旧草稿的主题和这封邮件对不上，没有放进来。<a class="lnk" onclick="cpTake()">还是要用它</a></div>`:'',CP.notice?`<div class="note" style="margin:0 0 10px"><b>说明：</b>${esc(CP.notice)}</div>`:'',...(CP.warn||[]).filter(w=>w!=='SPLIT_HINT').map(w=>`<div class="warn">${esc(w)}</div>`),
    d.action==='forward'&&i.restrict?`<div class="warn"><b>原文对转发有要求：</b>${esc(i.restrict.text)}${d.to.length+d.cc.length>1?`<br>现在有 ${d.to.length+d.cc.length} 个人在同一封里，会看到彼此和全部附件。建议改用 <a class="lnk" onclick="wbTab('split')">拆分分发</a>，每人单独一封。`:''}</div>`:'',
    !(d.action==='forward'&&i.restrict)&&(CP.warn||[]).includes('SPLIT_HINT')?`<div class="warn" style="color:var(--orangeInk);background:var(--orangeSoft)">收件人是分组对接人，原附件里可能有其他人的数据。建议改用 <a class="lnk" onclick="wbTab('split')">拆分分发</a>（每人只收到自己那部分）。</div>`:'',
    (CP.badNames||[]).length?`<div class="warn">这些名字在联系人里找不到或有重名：${CP.badNames.map(esc).join('、')}。请写邮箱，或先加到联系人</div>`:'',
    (CP.unres||[]).length?`<div class="note">没找到：${CP.unres.map(esc).join('、')}。${CP.cand.length?'可能是：':''}${CP.cand.map((c,k)=>`<button class="btn sm" style="margin:4px 4px 0 0" onclick="useCand(${k})">${c.as==='cc'?'抄送':'收件'}：${esc(c.name)} &lt;${esc(c.email)}&gt;（往来 ${c.count} 封）</button>`).join('')}${CP.unres.filter(u=>!CP.cand.some(c=>c.for===u)).map(u=>`<div class="unr"><input type="email" aria-label="${esc(u)} 的邮箱" placeholder="以前的邮件里也没有，填上 ${esc(u)} 的邮箱，下次自动认识" onkeydown="if(event.key==='Enter'){event.preventDefault();addUnres(${jsArg(u)},this)}"><button class="btn sm" onclick="addUnres(${jsArg(u)},this.previousElementSibling)">填入并记住</button></div>`).join('')}</div>`:''].join('');
  return `${i.from_box?(i.from_box.cannot?`<div class="warn">${esc(i.from_box.cannot)}</div>`:`<div class="bxfrom">从 <b>${esc(i.from_box.account)}</b> 发出，这封邮件就是它收到的</div>`):''}
     <div class="f"><label>收件人</label>${rcpHtml('cp_to')}</div>
     <div class="f"><label>抄送</label>${rcpHtml('cp_cc')}<span id="cp_ldr">${leaderBtnHtml(leadersFor(d.to,[...d.to,...d.cc]),'cpAddLeaders()')}</span></div>
     <div class="f"><label>主题</label><input id="cp_subj" value="${esc(d.subject)}"></div>
     <div class="f"><label style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">正文<span class="sp"></span>
       ${tplPick('useTpl')}</label><textarea id="cp_body" data-mid="${esc(String(CP.id))}" style="min-height:220px">${esc(d.body)}</textarea></div>
     ${d.action==='forward'?cpKindHtml():''}
     <div class="f" style="display:flex;gap:18px;flex-wrap:wrap">
       ${d.action==='forward'&&i.attachments.length?`<label style="display:flex;gap:6px;align-items:center;color:var(--ink2);margin:0"><input type="checkbox" id="cp_att" ${d.attach_original?'checked':''} onchange="CP.draft.attach_original=this.checked;renderCompose()">带上原附件</label>`:''}
       ${d.action==='forward'?'':`<label style="display:flex;gap:6px;align-items:center;color:var(--ink2);margin:0"><input type="checkbox" id="cp_quote" ${d.quote!==false?'checked':''}>正文下方附上原邮件</label>`}${i.signature?`<span style="color:var(--sub)" title="在 设置 → 基本 → 邮件签名 里修改">末尾自动加签名：${esc(i.signature)}</span>`:''}
       <label style="display:flex;gap:6px;align-items:center;color:var(--ink2);margin:0" title="对方回信后自动打勾；可以在「跟进」里一键催办"><input type="checkbox" id="cp_track" ${(d.track??autoTrack(d.body))?'checked':''} onchange="CP.draft.track=this.checked">追踪对方回复${d.track===undefined&&autoTrack(d.body)?'<span style="color:var(--sub);font-size:12px">（正文要求对方回复，已自动勾上）</span>':''}</label></div>
     ${CP.prev&&!CP.busy?`<div style="margin:-6px 0 10px;font-size:12px;color:var(--sub)">AI 刚改写了草稿 · <a class="lnk" onclick="cpUndo()">撤销 AI 修改</a></div>`:''}
     ${warnHtml}
     ${CP.saved&&!CP.sent&&(CP.saved.missing||[]).length?`<div class="warn">原邮件的附件${CP.saved.missing.map(n=>`《${esc(n)}》`).join('')}没有取出来，这封草稿里没有。请在邮箱里打开原邮件存下来，再加到草稿里</div>`:''}
     ${CP.saved?(CP.sent?`<div class="note ok">已发送给：${esc(CP.saved.to.map(e=>nameOf(e)||e).join('、'))}</div>`:`<div class="note ok" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><span>已存入草稿箱（收件人：${esc(CP.saved.to.map(e=>nameOf(e)||e).join('、'))}）${D.allow_send?'。现在发送吗？':''}</span><span class="sp"></span>
        ${D.allow_send?`<button class="btn sm pri" onclick="cpSendMail()">${ic('send')}发送…</button>`:''}<button class="btn sm" onclick="wbDone()">${ic('check')}完成，下一封</button></div>`)+(CP.draft.action==='forward'&&D.ai_enabled?`<div class="cp-auto"><a class="lnk" onclick="rnFromMail(${jsArg(CP.info.id||WB.mid)})">${ic('zap')}以后这类事都这样处理</a></div>`:''):''}`}
// 没允许发送时不放「发送」按钮，免得点了才说不能发
function cpFootHtml(){const sendPri=!!D.allow_send;return `<span class="sp"></span>
    <button class="btn ${sendPri?'':'pri'}" onclick="cpSave()" title="${KEY}+回车">${ic('mail')}${CP.saved?'更新草稿箱':'放进草稿箱'}</button>
    ${sendPri?`<button class="btn pri" onclick="cpSendMail()" ${CP.sent?'disabled':''} title="发出前会再让你确认一次">${ic('send')}发送邮件…</button>`:''}`}
function cpAfter(){const ch=$('#cp_chat');if(ch)ch.scrollTop=ch.scrollHeight;
  RCP.cp_to={get:()=>CP.draft.to,set:l=>{CP.draft.to=l},changed:()=>{CP.saved=null;CP.pristine=false;saveCpSoon();updLdr()},ph:'输入姓名或邮箱搜索'};
  RCP.cp_cc={get:()=>CP.draft.cc,set:l=>{CP.draft.cc=l},changed:()=>{CP.saved=null;CP.pristine=false;saveCpSoon();updLdr()},ph:'可空'};
  const box=$('#wbAct');mountRecips(box);hlArea('cp_body');
  box.oninput=()=>{CP.pristine=false;saveCpSoon()};box.onchange=()=>{CP.pristine=false;saveCpSoon()};
  if(CP.last===undefined&&CP.restored){syncCompose();CP.last=JSON.stringify(cpSnapshot())}else saveCpSoon()}
function cpUndo(){if(!CP||!CP.prev)return;CP.draft=CP.prev;CP.prev=null;CP.saved=null;CP.warn=[];renderCompose();saveCpSoon();toast('已恢复到 AI 修改前的草稿')}
/* 快捷说法只列这封用得上的 */
const cpQuicks=()=>{const i=CP.info,n=[...(i.orig_to||[]),...(i.orig_cc||[])].length;return [(CP.draft.body||'').trim()&&'语气再正式一点','回复：收到，本周内完成',n>1&&'回复全部，说已知悉','转发给相关同事，请他们跟进',i.attachments.length&&'把附件拆分发给对应的人'].filter(Boolean)};
/* 智能处理：不预设是回复，由 AI 判断。已经选好转发给谁的，就按选好的写 */
function cpAuto(){syncCompose();if(CP.draft.action==='forward'&&CP.draft.to.length)return cpSend('保持转发给现在的收件人：根据这封邮件写好说明，讲清楚是什么事、要他们做什么、什么时候前完成。','智能处理：写给已选的收件人');
  return cpSend('看一下这封邮件，判断该怎么处理，并直接准备好。','智能处理',true)}
async function cpSend(text,shown,auto){if(CP.busy)return toast('AI 正在写，请稍等…',1800);syncCompose();text=(text||($('#cp_ask')||{}).value||'').trim();if(!text)return;
  if(!shown)askClear('cp_ask');CP.hist.push({role:'user',content:text,shown:shown||''});CP.pristine=false;CP.busy=true;renderCompose();
  const cp=CP,id=cp.id,key='cp:'+id;CPS.set(id,cp);aiStart(key,cp.info.subject,()=>openWork(id,cp.goSplit?'split':cp.draft.action));
  const r=await post('/api/compose/turn',{email_id:id,history:cp.hist,draft:cp.draft,auto:!!auto});
  cp.busy=false;const here=CP===cp&&view==='work',valid=CPS.get(id)===cp;if(here||!valid)CPS.get(id)===cp&&CPS.delete(id);
  if(!r.ok)cp.hist.push({role:'assistant',content:'出错了：'+r.error});
  else if(r.result.switch==='split'){cp.hist.push({role:'assistant',content:r.result.say});if(here){cpSaveNow();setTimeout(()=>{if(CP===cp)wbTab('split')},600)}else cp.goSplit=true}
  else if(r.result.switch==='none')cp.hist.push({role:'assistant',content:r.result.say});
  else{const x=r.result;if((cp.draft.body||'').trim())cp.prev=JSON.parse(JSON.stringify(cp.draft));   // 留一份，可以「撤销 AI 修改」
    cp.draft=x.draft;cp.warn=x.warnings;cp.unres=x.unresolved;cp.roles=x.roles||{};cp.cand=x.candidates||[];cp.saved=null;
    cp.hist.push({role:'assistant',content:x.say||'已更新右边的草稿，请检查。'});if(here&&WB.tab!=='split')WB.tab=cp.draft.action}
  if(r.ok&&r.result.rule){cp.hist[cp.hist.length-1].rule=r.result.rule;if(here&&r.result.switch==='split')toastGo('要以后这类都自动拆分，点这里设成自动化',()=>rnFromChat(r.result.rule,id),12000,'去设置')}
  if(here)renderCompose();else if(valid)post('/api/edit/put',{key:'cmp:'+id,data:cpSnapshot(cp)});   // 你在看别的：先存好，打开就能看到
  aiEnd(key,r.ok,here||!valid)}
function addUnres(u,inp){const e=(inp.value||'').trim().toLowerCase();if(!/^[\w.+-]+@[\w-]+(\.[\w-]+)+$/.test(e)){toast('请填写完整的邮箱地址');return inp.focus()}
  CP.cand.push({for:u,name:u.replace(/(总|老师|经理|主任)$/,m=>u.length>3?'':m),email:e,count:0,as:(CP.roles||{})[u]||'to'});useCand(CP.cand.length-1)}
async function useCand(k){const cp=CP,d=cp.draft,c=cp.cand[k];syncCompose();
  await loadDir();PEOPLE=null;if(!DIR.find(x=>x.email===c.email)){DIR.push({name:c.name,email:c.email,title:'',groups:[],phone:'',note:'',forward:false});await post('/api/directory',{contacts:DIR})}
  if(!d.to.includes(c.email)&&!d.cc.includes(c.email))(c.as==='cc'?d.cc:d.to).push(c.email);
  await loadPeople();cp.unres=cp.unres.filter(u=>u!==c.for);cp.cand=cp.cand.filter(x=>x.for!==c.for);toast(`已加入联系人：${c.name}，并填入${c.as==='cc'?'抄送':'收件人'}`,4000);if(CP===cp)renderCompose();else cpStore(cp)}
/* 等结果时你可能已经切到别的邮件：下面几步从头到尾只认 cp（按下按钮时的那封） */
const cpStore=cp=>post('/api/edit/put',{key:'cmp:'+cp.id,data:cp.sent?null:cpSnapshot(cp)});
async function _cpSave(going){if(CP.busy){toast('AI 还在写这一封，写完再存');return false}syncCompose();const d=CP.draft;if(d.track===undefined)d.track=autoTrack(d.body);
  if((CP.badNames||[]).length)return renderCompose();
  if(!d.to.length)return toast('请填写收件人');if(!d.body.trim())return toast('正文是空的');
  if(/【[^】]*】/.test(d.body)&&!await uiConfirm('正文里还有【】需要补充的地方，确定继续？'))return false;
  const cp=CP,r=await post('/api/compose/save',{email_id:cp.id,draft:d});
  if(!r.ok){toast('失败：'+r.error,6000);return false}
  cp.saved=r.result;cp.sent=false;toast('已存入草稿箱'+(r.result.files.length?`（带附件 ${r.result.files.length} 个）`:''),4000);if(CP===cp)renderCompose();else cpStore(cp);if(!(going&&D.allow_send))preCheck([r.result.draft_id]);return true}
async function _cpSendMail(){const cp=CP;
  if(!cp.saved){const ok=await _cpSave(true);if(!ok)return}
  if(CP!==cp)return toast('你已经切到别的邮件，刚才那封存成了草稿，没有发送',5000);
  const r=await sendDrafts([cp.saved.draft_id],true);if(r&&r.sentIds&&r.sentIds.length){cp.sent=true;
    if(CP!==cp){askDone([String(cp.id)]);return cpStore(cp)}renderCompose();
    if(view!=='work')askDone([String(cp.id)]);else{toast('已发送，这件事已完成，正在打开下一封',2500);setTimeout(()=>{if(CP===cp&&view==='work')wbDone(true)},900)}}}
/* 整封转发：原来的附件和表格由程序带上。body 是 AI 写好的话；没有就把他说的那句话（say）交给转发页的 AI 写 */
async function openPass(o){const id=String(o.email_id);await openWork(id,'forward',{opts:{action:'forward',to:o.to||[],cc:o.cc||[]}});
  if(WB.mid!==id||!CP||!CP.info)return;CP.pristine=false;if(o.body)CP.draft.body=o.body;CP.unres=o.unresolved||[];renderCompose();saveCpSoon();
  if(!o.body&&o.say&&CP.info.ai_ready)cpSend(o.say)}
function openPassFromChat(i,j){const a=CH.msgs[i].actions[j];closeAssistant();return openPass(a)}
function openReplyFromChat(i,j){const a=CH.msgs[i].actions[j];openReply(a.email_id,a.body)}

/* ---------- 处理邮件工作台：左边列表 · 中间原邮件和 AI 助理 · 右边回复 / 转发 / 拆分分发 ---------- */
const WB={mid:null,tab:'reply',list:'todo',q:'',back:'home'};
try{const b=localStorage.getItem('bodyFull');if(b)WB.bodyFull=b==='1'}catch(e){}
const WB_TABS=[['reply','回复'],['reply_all','回复全部'],['forward','转发'],['split','拆分分发']];
/* 窗口窄的时候放不下三栏：先看列表，点开一封再看内容，随时能返回列表（宽窗口不受影响） */
function wbRead(on){document.body.classList.toggle('wbread',!!on)}
const wbBack=()=>`<button class="btn sm ghost wbback" onclick="wbRead(false);toTop()">${ic('back')}返回列表</button>`;
document.addEventListener('click',e=>{if(e.target.closest&&e.target.closest('#wbList .wbi')){const was=document.body.classList.contains('wbread');wbRead(true);if(!was&&innerWidth<=1080)toTop()}},true);   // 点下去列表会重画，要赶在前面认出来
async function openWork(mid,tab,o){o=o||{};mid=String(mid);MBOX='inbox';
  if(view==='work'&&WB.mid&&WB.mid!==mid)wbSave();
  if(view!=='work'){WB.back=view;WB.list=(view==='mail')?'mail':'todo';wbRead(view!=='mail')}
  const fresh=WB.mid!==mid||!CP||CP.id!==mid||o.body||o.opts;
  if(WB.mid!==mid){FP=null}
  WB.mid=mid;aiSeen('cp:'+mid);aiSeen('fp:'+mid);WB.tab=tab||WB.tab||'reply';if(WB.list==='mail')LAST_MAIL=mid;
  if(view!=='work'){view='work';render();toTop()}else{renderWorkList()}
  if(fresh){CP=null;renderWork();await loadCompose(mid,o.body||'',o.opts||null);if(WB.mid!==mid)return;
    if(CP&&CP.resume){CP.resume=false;if(!FPS.has(mid)&&!AIJ.has('fp:'+mid))WB.tab=CP.goSplit?'split':CP.draft.action||'reply';CP.goSplit=false}
    else if(CP&&CP.info&&CP.restored&&tab!=='split')WB.tab=CP.draft.action||'reply';   // 有没写完的草稿：按草稿原来的方式打开，不覆盖
    if(!WB.tab)WB.tab='reply'}
  if(!CP||CP.error)return renderWork();
  dfPeek(mid);
  if(WB.tab==='split'){if(!FP||FP.msg_id!==mid||o.reset)await loadSplit(mid,o.reset);else renderWork()}
  else{if(CP.draft.action!==WB.tab&&!o.opts)setAction(WB.tab);else renderWork()}
}
function wbTab(t){if(!CP||!CP.info)return;
  if(WB.tab==='split')fwdSaveNow();else syncCompose();
  WB.tab=t;
  if(t==='split'){if(!FP||FP.msg_id!==WB.mid)return loadSplit(WB.mid);return renderWork()}
  if(CP.draft.action!==t)setAction(t);else renderWork()}
async function wbToForward(to,notice){
  if(FP&&(FP.restrict||FP.by_file)&&FP.whole&&FP.whole.files.length&&!await uiConfirm(`${FP.restrict?'原文要求：'+FP.restrict.text+'\n':''}改用「转发」后，所有收件人都会收到全部 ${FP.whole.files.length} 个附件，能看到彼此的数据。确定要这样发吗？`,{title:'所有人都会看到全部附件',ok:'仍然转发',danger:true}))return;
  WB.tab='forward';syncCompose();
  applyForwardPreset({action:'forward',to:to||[],notice:notice||(FP&&FP.unsplit?FP.unsplit+'，所以改成「转发」：原附件会原样带给所有收件人，他们能看到彼此的数据。只想发给部分人的话，删掉收件人即可。':'')});
  CP.pristine=false;renderWork();saveCpSoon()}
function wbSave(){cpSaveNow();fwdSaveNow()}
function wbClose(){wbSave();const b=WB.back&&WB.back!=='work'?WB.back:'home';WB.mid=null;CP=null;FP=null;go(b)}
/* ---------- 邮件页：列表 | 阅读 | 回复 三栏合一 ---------- */
let LAST_MAIL='';
function mailBase(){const now=new Date();return (MAILS||[]).filter(m=>boxOk(m)&&(now-new Date(m.time))<=mailDays*86400000)}
const mIsH=m=>(m.handled||[]).length>0,mNeed=m=>(m.category==='todo'||m.category==='forward')&&!mIsH(m);
function mailGroups(){const qq=(WB.q||q||'').toLowerCase();
  const base=mailBase().filter(m=>!qq||(m.subject+m.sender+(m.summary||'')).toLowerCase().includes(qq));
  const st=base.filter(m=>mailStat==='all'||(mailStat==='handled'?mIsH(m):mNeed(m)));
  const arr=st.filter(m=>mailFilter==='all'||(mailFilter[0]==='#'?m.tag===mailFilter.slice(1):m.category===mailFilter));
  let gs;if(mailMerge){const g=new Map();arr.forEach(m=>{const k=subjKey(m.subject)+'|'+m.category;if(!g.has(k))g.set(k,[]);g.get(k).push(m)});gs=[...g.values()]}else gs=arr.map(m=>[m]);
  return {base,st,gs}}
function mailItems(){return mailGroups().gs.map(a=>{const m=a[0];return {mid:String(m.id),title:m.subject,sender:m.sender,time:m.time,kind:m.category==='forward'?'forward':'',group:a,m,todo:m.todo_id&&mNeed(m)&&findTodoAny(m.todo_id)?m.todo_id:null}})}
function enterMail(){if(!MAILS)return false;const l=mailItems();
  const pick=l.find(x=>x.mid===LAST_MAIL)||l[0];WB.list='mail';WB.back='home';wbRead(false);
  if(!pick){WB.mid=null;view='work';document.body.classList.add('work');applySide();renderNav();header();document.querySelectorAll('.view').forEach(v=>v.classList.remove('on'));$('#v-work').classList.add('on');
    $('#v-work').innerHTML=`<div class="wb mailmode"><div class="wbcol wblist" id="wbList"></div><div class="wbcol wbmail" style="grid-column:span 2">${emptyBox(mailStat==='unhandled'?'没有待处理的邮件，状态很好':'没有邮件')}</div></div>`;renderWorkList();return true}
  openWork(pick.mid,pick.kind==='forward'?'split':'reply');WB.back='home';return true}
function mailListHtml(){if(MBOX!=='inbox')return boxListHtml();const {base,st,gs}=mailGroups();
  const sc={unhandled:base.filter(mNeed).length,all:base.length,handled:base.filter(mIsH).length};
  const cc={};st.forEach(m=>{cc[m.category]=(cc[m.category]||0)+1;if(m.tag)cc['#'+m.tag]=(cc['#'+m.tag]||0)+1});
  const cats=[['all','全部分类'],...CATS,...(D.tags||[]).filter(t=>st.some(m=>m.tag===t)).map(t=>['#'+t,t])];
  const pend=gs.flat().filter(mNeed);
  return `${boxTabs()}<div class="mlh"><div class="seg">${[['unhandled','待处理'],['all','全部'],['handled','已处理']].map(([k,n])=>`<span class="${mailStat===k?'on':''}" onclick="mailStat='${k}';mlRefresh()">${n}<em>${sc[k]}</em></span>`).join('')}</div>
    <select class="sel" onchange="mailDays=+this.value;try{localStorage.setItem('mailDays',mailDays)}catch(e){};loadMails().then(()=>{mlRefresh();renderNav()})">${[[1,'今天'],[3,'3 天'],[7,'7 天'],[30,'30 天'],[90,'90 天']].map(([v,n])=>`<option value="${v}" ${mailDays==v?'selected':''}>${n}</option>`).join('')}</select></div>
    <div class="mlc">${cats.map(([k,n])=>`<span class="fchip ${mailFilter===k?'on':''} ${k!=='all'&&!cc[k]?'zero':''}" onclick="mailFilter=${jsArg(k)};mlRefresh()">${n}${k==='all'?'':` ${cc[k]||0}`}</span>`).join('')}</div>
    <div class="mls">${searchBox('wb_q',WB.q,'搜索邮件','WB.q=this.value;renderWorkList();keepFocus(\'wb_q\')')}${boxSel()}
      <label class="mmg" title="同一主题的往来邮件合成一行"><input type="checkbox" ${mailMerge?'checked':''} onchange="mailMerge=this.checked;try{localStorage.setItem('mailMerge',mailMerge?'1':'0')}catch(e){};renderWorkList()">同主题合并</label></div>
    <div class="wbl-c">${gs.length?gs.map(a=>{const m=a[0];const isF=m.category==='forward';const names=[...new Set(a.map(x=>shortName(x.sender)))];const hd=a.filter(mIsH).length;
      return `<div class="wbi mi ${String(m.id)===WB.mid?'on':''} ${mIsH(m)&&a.length===1?'done':''}" onclick="LAST_MAIL=${jsArg(String(m.id))};openWork(${jsArg(String(m.id))},'${isF?'split':'reply'}')">${av(m.sender)}<div class="wbi-b">
        <div class="mi1"><b>${esc(names.slice(0,2).join('、'))}${names.length>2?'等':''}</b>${a.length>1?`<span class="cnt">${a.length}</span>`:''}${(m.attachments||[]).length?ic('clip','i ac'):''}<span class="sp"></span><span class="tm">${fmtTime(m.time)}</span></div>
        <div class="wbi-t">${esc(m.subject)}</div>${m.summary?`<div class="wbi-m">${esc(m.summary)}</div>`:''}
        <div class="wbi-g">${boxTag(m.box)}${aiTag(aiMailSt(String(m.id)))}<span class="chip c-${m.category}">${esc(m.cat_label)}</span>${m.unreadable?`<span class="chip c-noread" title="${esc(m.unreadable)}">读不到正文</span>`:''}${m.tag?`<span class="tg b">${esc(m.tag)}</span>`:''}${m.todo_id&&!mIsH(m)?'<span class="tg a">已变成待办</span>':''}${a.length>1&&hd?`<span class="tg g">${hd} 封已处理</span>`:hsBadges(m.handled,true)}</div></div></div>`}).join('')
      :`<div class="empty" style="padding:30px 10px">${mailStat==='unhandled'?'没有待处理的邮件':'没有邮件'}</div>`}</div>
    ${mailStat==='unhandled'&&pend.length?`<div class="mlf"><button class="btn sm ghost" onclick="markAllHandled(${jsArg(pend.map(m=>m.id).join(','))})">${ic('check')}全部标为不需要回复（${pend.length} 封）…</button></div>`:''}`}
function mlRefresh(){const l=mailItems();if(!l.some(x=>x.mid===WB.mid)&&l[0]){LAST_MAIL=l[0].mid;openWork(l[0].mid,l[0].kind==='forward'?'split':'reply')}else if(!l.length&&view==='work'){view='mail';_render()}else renderWorkList()}
/* ---------- 邮件页：已发送 / 草稿箱（直接从 Outlook 读，只读） ---------- */
let MBOX='inbox',BOX={},BOXSEL=null;
const BOXN=[['inbox','收件箱','inbox'],['sent','已发送','send'],['drafts','草稿箱','mail']];
function boxTabs(){return `<div class="mbx">${BOXN.map(([k,n,i])=>`<span class="${MBOX===k?'on':''}" onclick="mbox('${k}')">${ic(i)}${n}</span>`).join('')}</div>`}
async function mbox(k,force){if(k==='inbox'){MBOX='inbox';BOXSEL=null;view='mail';WB.mid=null;CP=null;FP=null;return render()}
  if(view==='work'&&WB.mid){wbSave();WB.mid=null;CP=null;FP=null}
  if(MBOX!==k&&!(k==='drafts'&&BXD[BOXSEL]))BOXSEL=null;MBOX=k;if(!BOXSEL||!force)wbRead(false);showBox();
  const b=BXS[k],n=++b.n,q=`/api/box?box=${k}&days=${Math.max(mailDays,7)}`,open1=()=>{const l=BOX[k];if(MBOX===k&&view==='work'&&!WB.mid&&Array.isArray(l)&&l.length&&!BOXSEL)boxOpen(l[0].id)};
  if(BOX[k]&&BOX[k].error)BOX[k]=null;b.busy=true;renderWorkList();open1();
  if(!BOX[k]){const s=await getJ(q+'&saved=1');if(n!==b.n)return;if(s&&s.ok&&s.result&&!BOX[k]){BOX[k]=s.result;b.time=s.time;if(MBOX===k){renderWorkList();open1()}}}
  const r=await getJ(q+(force?'&force=1':''));if(n!==b.n)return;b.busy=false;b.warn=r&&r.ok?r.warn||'':'';
  if(r&&r.ok)b.time=r.time;else if(BOX[k])b.warn='没更新成功：'+((r&&r.error)||OFFLINE);
  const old=BOX[k],next=r&&r.ok?r.result:old||{error:(r&&r.error)||OFFLINE};BOX[k]=next;if(MBOX!==k||view!=='work'||WB.mid)return;
  const f=document.activeElement&&document.activeElement.id==='wb_q';
  if(JSON.stringify(old)===JSON.stringify(next)){const h=$('#bxst');if(h)h.outerHTML=boxStat();if(!b.warn)return}
  renderWorkList();if(f)keepFocus('wb_q');
  if(BOXSEL&&Array.isArray(next)){const x=next.find(m=>m.id===BOXSEL),y=Array.isArray(old)&&old.find(m=>m.id===BOXSEL);
    if(!x&&!(y&&BXD[BOXSEL]&&bxDirty(y,BXD[BOXSEL]))){delete BXD[BOXSEL];BOXSEL=null;boxRead();boxActRender()}else if(x&&y&&x.time!==y.time&&!(BXD[BOXSEL]&&(BXD[BOXSEL].busy||BXD[BOXSEL].body!==BXD[BOXSEL].obody))){delete BXD[BOXSEL];boxRead();boxActRender()}}
  open1()}
/* 列表右上角：正在更新 / 刷新 */
const BXS={sent:{n:0},drafts:{n:0}};
const boxStat=()=>{const b=BXS[MBOX];return b.busy&&BOX[MBOX]?'<span id="bxst" class="bxst"><i class="spinner sm"></i>正在更新</span>':`<a id="bxst" class="lnk" onclick="mbox('${MBOX}',true)" title="${b.time?'更新于 '+esc(fmtTime(b.time))+'。':''}重新从邮箱读取">刷新</a>`};
function showBox(){view='work';WB.list='mail';document.body.classList.add('work');document.body.classList.add('nofab');applySide();renderNav();header();renderScan();
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('on'));const w=$('#v-work');w.classList.add('on');
  if(!$('#boxRead'))w.innerHTML=`<div class="wb mailmode"><div class="wbcol wblist" id="wbList"></div><div class="wbcol wbmail" id="boxRead">${emptyBox('选一封邮件查看')}</div><div class="wbcol wbact" id="boxAct"></div></div>`;
  renderWorkList();if(BOXSEL)boxRead();boxActRender()}
const boxTo=m=>[...m.to,...m.cc].map(e=>shortName(nameOf(e)||e.split('@')[0]));
function boxListHtml(){const l=BOX[MBOX],qq=(WB.q||'').toLowerCase();
  const arr=Array.isArray(l)?l.filter(m=>boxOk(m)&&(!qq||(m.subject+' '+boxTo(m).join(' ')+' '+m.to.join(' ')).toLowerCase().includes(qq))):[];
  const nm=MBOX==='sent'?'已发送':'草稿箱';
  return `${boxTabs()}<div class="mlh"><span class="bxh">${MBOX==='sent'?`近 ${Math.max(mailDays,7)} 天`:'草稿箱'}${Array.isArray(l)?` · ${l.length} 封`:''}</span><span class="sp"></span>${boxStat()}</div>
    <div class="mls">${searchBox('wb_q',WB.q,'搜索主题或收件人','WB.q=this.value;renderWorkList();keepFocus(\'wb_q\')')}${boxSel()}</div>
    ${BXS[MBOX].warn?`<div class="warn" style="margin:0 12px 8px">${esc(BXS[MBOX].warn)}。下面先显示上次读到的</div>`:''}
    <div class="wbl-c">${!l?`<div class="wbwait"><div class="spinner"></div>第一次读取${nm}，读完会存在本机……</div>`
      :l.error?`<div class="empty" style="padding:30px 10px;color:var(--redInk)">${esc(l.error)}</div>`
      :arr.length?arr.map(m=>{const ns=boxTo(m);return `<div class="wbi mi ${m.id===BOXSEL?'on':''}" onclick="boxOpen(${jsArg(m.id)})">${av(ns[0]||'?')}<div class="wbi-b">
        <div class="mi1"><b>${ns.length?'发给 '+esc(ns.slice(0,2).join('、'))+(ns.length>2?` 等 ${ns.length} 人`:''):'<span style="color:var(--sub)">还没填收件人</span>'}</b>${m.attachments.length?ic('clip','i ac'):''}<span class="sp"></span><span class="tm">${fmtTime(m.time)}</span></div>
        <div class="wbi-t">${esc(m.subject||'（无主题）')}</div>${m.by_app||boxTag(m.box)||(m.wait&&m.wait.status==='open')?`<div class="wbi-g">${boxTag(m.box)}${m.by_app?'<span class="tg a">MindDesk 生成</span>':''}${m.wait&&m.wait.status==='open'?`<span class="tg ${m.wait.replied>=m.wait.total?'g':'a'}">${m.wait.replied>=m.wait.total?'都回复了':`追踪中 · 已回复 ${m.wait.replied}/${m.wait.total}`}</span>`:''}</div>`:''}</div></div>`}).join('')
      :`<div class="empty" style="padding:30px 10px">${qq?'没有匹配的邮件':MBOX==='sent'?'这段时间没有发出的邮件':'草稿箱是空的'}</div>`}</div>`}
let BOXH={};
function boxOpen(id){BOXSEL=id;aiSeen('bx:'+id);renderWorkList();boxRead();boxActRender()}
async function boxRead(){const id=BOXSEL,el=$('#boxRead');if(!el)return;const m=(Array.isArray(BOX[MBOX])?BOX[MBOX]:[]).find(x=>x.id===id);if(!m){el.innerHTML=emptyBox('选一封邮件查看');return}
  const who=(l,lab)=>l.length?`<div class="bxr"><span>${lab}</span><div>${l.map(e=>`<span class="bxp" title="${esc(e)}">${esc(nameOf(e)||e)}</span>`).join('')}</div></div>`:'';
  const head=`<div class="wbm-h">${wbBack()}<div class="wbm-s">${esc(m.subject||'（无主题）')}</div>
    ${who(m.to,'收件人')}${who(m.cc,'抄送')}
    <div class="wbm-f" style="margin-top:8px"><span style="color:var(--sub);font-size:12px">${MBOX==='sent'?'发送于 ':'最后修改 '}${fmtTime(m.time)}</span><span class="sp"></span>
      <button class="btn sm ${MBOX==='drafts'?'pri':''}" onclick="boxOutlook(${jsArg(id)})" title="${MBOX==='drafts'?'在 Outlook 里打开这封草稿，修改或发送':'在 Outlook 里打开'}">${ic('mail')}${MBOX==='drafts'?'在 Outlook 里编辑 / 发送':'在 Outlook 里打开'}</button>${MBOX==='drafts'?`<button class="btn sm ghost" onclick="bxErase(${jsArg(id)},this)" title="从草稿箱删掉，在「已删除邮件」里能找回">${ic('trash')}删除</button>`:''}</div></div>`;
  const body=h=>`${mailHtml(h)}
    ${m.attachments.length?`<div class="wbm-a">${ic('clip')}<span>${m.attachments.map(esc).join('、')}</span></div>`:''}`;
  if(BOXH[id]){el.innerHTML=`<div class="bxsc">${head}${body(BOXH[id])}</div>`;return}
  el.innerHTML=`<div class="bxsc">${head}<div class="wbwait"><div class="spinner"></div>正在读取正文……</div></div>`;
  const r=await getJ('/api/box/msg?id='+encodeURIComponent(id));if(BOXSEL!==id)return;
  if(!r||!r.ok){el.innerHTML=`<div class="bxsc">${head}<div class="wbwait" style="color:var(--redInk)">${esc((r&&r.error)||OFFLINE)}</div></div>`;return}
  if(MBOX==='sent')BOXH[id]=r.result;el.innerHTML=`<div class="bxsc">${head}${body(r.result)}</div>`}
/* 右栏：这封邮件能做什么 */
let BXD={};
const boxCur=()=>(Array.isArray(BOX[MBOX])?BOX[MBOX]:[]).find(x=>x.id===BOXSEL);
function boxActRender(){const el=$('#boxAct');if(!el)return;const m=boxCur();
  if(!m){el.innerHTML=`<div class="wbwait" style="color:var(--sub)">${MBOX==='drafts'?'选一封草稿，可以让 AI 帮你改':'选一封邮件，可以设置追踪回复、提醒跟进'}</div>`;return}
  const st=(el.querySelector('.bxa')||{}).scrollTop||0;
  el.innerHTML=MBOX==='drafts'?bxDraftHtml(m):bxSentHtml(m);
  if($('#bx_body')){const d=BXD[m.id];mountRich('bx_body',d.body,{min:260}).oninput=bxEdit;mountRecips(el);if(!PEOPLE)loadPeople().then(()=>{if(boxCur()===m)mountRecips(el)})}
  const a=el.querySelector('.bxa');if(a)a.scrollTop=st;const c=$('#bx_chat');if(c)c.scrollTop=c.scrollHeight}
/* 说了不要的草稿：草稿箱列表里马上去掉，正看着的换成旁边那封 */
function bxGone(ids){const l=Array.isArray(BOX.drafts)?BOX.drafts:[];ids.forEach(id=>{const i=l.findIndex(m=>m.id===id);if(i>=0)l.splice(i,1);if(BOXSEL===id)BOXSEL=i>=0?(l[i]||l[i-1]||{}).id||null:null;delete BXD[id]})}
/* 草稿箱里删一封：点了就不见，十几秒内能撤销，过后进邮箱的「已删除邮件」 */
async function bxErase(id,b){b.disabled=true;const x=await offPost([id]);if(!x){b.disabled=false;return}
  if(!x.off.length)return toast('这封已经发出了，没有删',6000);
  bxGone([id]);
  if(MBOX==='drafts'&&view==='work'&&!WB.mid){renderWorkList();boxRead();boxActRender()}load();toastBack('草稿删掉了',()=>offBack([id]),OFF_WAIT);offCheck([id])}
/* 草稿箱：和 AI 对话改草稿；主题、正文、收件人、附件都直接改在草稿箱里的同一封上 */
function bxD(m){let d=BXD[m.id];if(!d){d=BXD[m.id]={subject:m.subject,body:null,osubj:m.subject,obody:null,hist:[],busy:false,to:[...m.to],cc:[...m.cc],drop:[],add:[]};
    post('/api/box/draft_text',{id:m.id}).then(r=>{d.body=d.obody=r.ok?r.result.body:'';d.ctx=r.ok?r.result.context:'';d.keep=r.ok?r.result.keep:0;if(!r.ok)d.err=r.error;if(BOXSEL===m.id)boxActRender()})}return d}
const bxDirty=(m,d)=>d.body!=null&&(d.subject!==d.osubj||d.body!==d.obody||d.drop.length>0||d.add.length>0||d.to.join()!==m.to.join()||d.cc.join()!==m.cc.join());
const bxBtn=()=>{const m=boxCur(),d=m&&BXD[m.id],b=$('#bx_upd');if(!d||!b)return;const y=bxDirty(m,d);b.disabled=!y;const u=$('#bx_undo');if(u)u.style.visibility=y?'':'hidden'};
function bxFilesHtml(m,d){return [...m.attachments.filter(n=>!d.drop.includes(n)).map(n=>`<span class="nmf">${ic('clip')}${esc(n)}<b role="button" aria-label="去掉 ${esc(n)}" onclick="bxRmFile(${jsArg(n)})">×</b></span>`),
  ...d.add.map(f=>`<span class="nmf">${ic('clip')}${esc(f.name)} <em>新加的</em><b role="button" aria-label="去掉 ${esc(f.name)}" onclick="bxRmFile(null,${jsArg(f.id)})">×</b></span>`)].join('')+`<label class="lnk">＋ 加附件<input type="file" multiple hidden onchange="bxAddFile(this)"></label>`}
function bxRmFile(n,id){const m=boxCur(),d=m&&BXD[m.id];if(!d)return;if(id)d.add=d.add.filter(f=>f.id!==id);else d.drop.push(n);$('#bx_files').innerHTML=bxFilesHtml(m,d);bxBtn()}
async function bxAddFile(inp){const m=boxCur(),d=m&&BXD[m.id],fs=[...inp.files];if(!d)return;for(const f of fs){if(f.size>25*1048576){toast(`${f.name} 超过 25MB，很难发出去`,5000);continue}
    const data=await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(fr.result);fr.readAsDataURL(f)}),r=await post('/api/newmail/upload',{name:f.name,data});if(!r.ok){toast('添加失败：'+r.error,5000);continue}d.add.push(r.result)}
  if(boxCur()===m&&$('#bx_files')){$('#bx_files').innerHTML=bxFilesHtml(m,d);bxBtn()}}
function bxDraftHtml(m){const d=bxD(m);
  const chat=d.hist.map(h=>`<div class="bub ${h.role==='user'?'me':'ai'}">${esc(h.content)}</div>`).join('')+(d.busy?'<div class="bub ai typing"><i></i><i></i><i></i></div>':'');
  const quick=d.body===''&&d.ctx?['根据历史邮件起草一封回复','简短回复：收到，按时反馈']:['语气更正式一点','精简一些，突出重点','检查错别字和不通顺的地方','补上明确的截止时间','语气更客气一点'];
  const dirty=bxDirty(m,d);['to','cc'].forEach(k=>RCP['bx_'+k]={get:()=>d[k],set:l=>{d[k]=l},changed:bxBtn,label:k==='to'?'收件人':'抄送',ph:k==='to'?'输入姓名或邮箱':'可空',ext:true});
  return `<div class="wbai-h">${ic('spark')}AI 优化这封草稿${d.hist.length?'<span class="sp"></span><a class="lnk" onclick="bxClearChat()">清空对话</a>':''}</div>
   <div class="bxa">
    <div class="bxchat" id="bx_chat">${chat||`<div class="wbai-tip">${d.body===''&&d.ctx?'这封草稿还没写正文。可以说「帮我回复：10月计划已更新，周一前补齐材料」，AI 会参考下面的历史邮件起草':'说说想怎么改，比如「语气客气一点，补一句请周五前回复」'}，改好后填到下面，你看过再更新到草稿箱</div>`}</div>
    <div class="quick" style="padding:0 0 8px;flex-wrap:wrap">${quick.map(q=>`<span onclick="bxAsk(${jsArg(q)})">${esc(q)}</span>`).join('')}</div>
    <div class="din"><textarea id="bx_ask" rows="1" placeholder="${D.ai_enabled?'想怎么改？回车发送':'AI 模式未开启，可以直接在下面手动改'}" ${D.ai_enabled?'':'disabled'} onkeydown="if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();bxAsk()}"></textarea><button class="btn pri" onclick="bxAsk()" ${D.ai_enabled&&!d.busy&&d.body!=null?'':'disabled'}>发送</button></div>
    <div class="bxed">
     ${d.body==null?'<div class="wbwait"><div class="spinner"></div>正在读取草稿正文……</div>':`
     <div class="f"><label>收件人</label>${rcpHtml('bx_to')}</div><div class="f"><label>抄送</label>${rcpHtml('bx_cc')}</div>
     <div class="f"><label>主题</label><input id="bx_subj" value="${esc(d.subject)}" oninput="bxEdit()"></div>
     <div class="f"><label>正文<span style="color:var(--sub);font-weight:400">（下面引用的历史邮件会保留）</span></label><div id="bx_body"></div></div>
     ${d.keep?`<div class="tipline">正文里的 {保留内容1} 是带的原文或表格，格式不变，更新时原样放回去；删掉这几个字就不带了</div>`:''}<div class="f"><label>附件</label><div class="nmfs" id="bx_files">${bxFilesHtml(m,d)}</div></div><div class="bxnote">直接改在草稿箱里的这一封上，不会发送。</div>
     <div class="wf"><a class="lnk" id="bx_undo" style="${dirty?'':'visibility:hidden'}" onclick="bxUndo()">还原</a><span class="sp"></span>
       <button class="btn" onclick="boxOutlook(${jsArg(m.id)})">${ic('mail')}在 Outlook 里打开</button>
       <button class="btn pri" id="bx_upd" onclick="bxUpdate()" ${dirty?'':'disabled'}>${ic('check')}更新到草稿箱</button></div>`}
    </div></div>`}
function bxEdit(){const m=boxCur();const d=m&&BXD[m.id];if(!d)return;d.subject=$('#bx_subj').value;d.body=$('#bx_body').value;
  bxBtn()}
function bxUndo(){const m=boxCur(),d=BXD[m.id];Object.assign(d,{subject:d.osubj,body:d.obody,to:[...m.to],cc:[...m.cc],drop:[],add:[]});boxActRender()}
function bxClearChat(){const m=boxCur();BXD[m.id].hist=[];boxActRender()}
async function bxAsk(text){const m=boxCur();if(!m)return;const d=BXD[m.id];if(!d||d.busy||d.body==null)return;
  text=(text||($('#bx_ask')||{}).value||'').trim();if(!text)return;
  d.hist.push({role:'user',content:text});d.busy=true;boxActRender();
  const key='bx:'+m.id;aiStart(key,m.subject,async()=>{BOXSEL=m.id;await mbox('drafts');boxOpen(m.id)});
  const r=await post('/api/box/refine',{history:d.hist,subject:d.subject,body:d.body,context:d.ctx||'',files:m.attachments||[],to_names:[...m.to,...m.cc].map(e=>nameOf(e)||e)});d.busy=false;
  if(!r.ok){d.hist.push({role:'assistant',content:'出错了：'+r.error})}
  else{d.hist.push({role:'assistant',content:r.result.reply});d.subject=r.result.subject;d.body=r.result.body}
  const here=view==='work'&&!WB.mid&&MBOX==='drafts'&&BOXSEL===m.id;if(here)boxActRender();aiEnd(key,r.ok,here)}
async function bxUpdate(){const m=boxCur();const d=BXD[m.id];if(!rcpDone('bx_to','bx_cc'))return;bxEdit();const ppl=k=>d[k].join()!==m[k].join()?d[k]:null;
  if(/【[^】]*】/.test(d.body)&&!await uiConfirm('正文里还有【】需要补充的地方，确定更新？'))return;
  const b=$('#bx_upd');if(b){b.disabled=true;b.textContent='正在更新……'}
  const r=await post('/api/box/update_draft',{id:m.id,subject:d.subject,body:d.body,keep_body:d.body===d.obody,to:ppl('to'),cc:ppl('cc'),drop:d.drop,add:d.add.map(f=>f.id)});
  if(!r.ok){toast('更新失败：'+r.error,6000);return boxActRender()}
  if(!('files' in r.result)&&(d.drop.length||d.add.length||ppl('to')||ppl('cc'))){toast('MindDesk 有更新，重启后才能改收件人和附件，这次只改了主题和正文',8000);d.osubj=d.subject;d.obody=d.body;return boxActRender()}
  d.osubj=d.subject;d.obody=d.body;Object.assign(m,{subject:d.subject,to:[...d.to],cc:[...d.cc],attachments:[...m.attachments.filter(n=>!d.drop.includes(n)),...d.add.map(f=>f.name)]});d.drop=[];d.add=[];delete BOXH[m.id];toast('已更新到草稿箱（没有发送）',4000);preCheck([m.id]);renderWorkList();boxRead();boxActRender()}
/* 已发送：追踪回复 / 提醒我跟进 / 写跟进邮件 */
const bxDay=n=>{const d=new Date();d.setDate(d.getDate()+n);return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
const bxMon=()=>{const d=new Date();d.setDate(d.getDate()+((8-d.getDay())%7||7));return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
function bxSentHtml(m){const w=m.wait,on=w&&w.status==='open';const ns=m.to.map(e=>nameOf(e)||e.split('@')[0]);
  const dl=(w&&w.deadline||'').slice(0,10);
  return `<div class="wbai-h">${ic('spark')}这封邮件还能做什么</div><div class="bxa">
   <div class="bxs"><div class="bxs-h">${ic('clock')}追踪回复${on?`<span class="tg ${w.replied>=w.total?'g':'a'}">${w.replied>=w.total?'都回复了':`已回复 ${w.replied}/${w.total}`}</span>`:''}</div>
    ${on?`<div class="bxpl">${w.people.map(p=>`<span class="bxp ${p.replied?'ok':''}">${p.replied?'✓ ':''}${esc(p.name)}</span>`).join('')}</div>
      <div class="bxrow"><label>截止</label><input type="date" value="${dl}" onchange="bxDeadline(${jsArg(w.key)},this.value)"><span class="sp"></span>
       <a class="lnk" onclick="go('waits')">在「跟进」里看 ›</a><a class="lnk" style="color:var(--sub)" onclick="bxUntrack(${jsArg(w.key)})">不再追踪</a></div>`
     :`<div class="bxd">${w?'之前取消过追踪。':''}收件人（${esc(ns.join('、'))}）回信后会自动打勾；到截止日还没回的，会提醒你催一下。</div>
      <div class="bxrow"><label>截止</label><input type="date" id="bx_dl" value="${bxDay(3)}"><span class="sp"></span><button class="btn sm pri" onclick="bxTrack()">${ic('check')}开始追踪回复</button></div>`}</div>
   <div class="bxs"><div class="bxs-h">${ic('alarm')}提醒我跟进</div>
    <div class="bxd">加一条待办「跟进：${esc(midCut(m.subject,24))}」，到时间提醒你。</div>
    <div class="bxrow">${[['明天',bxDay(1)],['后天',bxDay(2)],['下周一',bxMon()]].map(([n,v])=>`<button class="btn sm" onclick="bxRemind('${v}')">${n}</button>`).join('')}
      <input type="date" id="bx_rd" value="${bxDay(7)}" style="width:auto"><button class="btn sm" onclick="bxRemind($('#bx_rd').value)">添加</button></div></div>
   <div class="bxs"><div class="bxs-h">${ic('pen')}继续写</div>
    <div class="bxd">AI 按这封邮件的内容，给同样的收件人写一封跟进 / 催办邮件，在「写邮件」里打开，改好再放进草稿箱。</div>
    <div class="bxrow"><button class="btn sm" onclick="bxFollow('跟进')">${ic('spark')}写跟进邮件</button><button class="btn sm" onclick="bxFollow('催办')">${ic('spark')}写催办邮件</button><button class="btn sm" onclick="bxFollow('补充说明')">${ic('spark')}补充说明</button></div></div>
   </div>`}
async function bxTrack(){const m=boxCur();const v=($('#bx_dl')||{}).value;
  const r=await post('/api/box/track',{id:m.id,subject:m.subject,to:m.to,time:m.time,deadline:v?v+'T18:00':null});
  if(!r.ok)return toast('失败：'+r.error,5000);m.wait=r.result;toast(r.result.replied?`已开始追踪，已经有 ${r.result.replied} 人回复了`:'已开始追踪回复，在「跟进」里能看到',4000);boxActRender();waitsView();renderWorkList();load()}
async function bxUntrack(key){const m=boxCur();const r=await post('/api/wait/status',{msg_id:key,status:'closed'});if(!r.ok)return toast('没有改成：'+r.error,5000);m.wait.status='closed';toast('已不再追踪');boxActRender();waitsView();renderWorkList();load()}
async function bxDeadline(key,v){const m=boxCur();const r=await post('/api/wait/deadline',{msg_id:key,deadline:v?v+'T18:00':null});if(r.ok){m.wait.deadline=v?v+'T18:00':null;toast('截止日期已更新');waitsView()}}
async function bxRemind(day){const m=boxCur();if(!day)return toast('先选一个日期');
  const ns=m.to.map(e=>nameOf(e)).filter(Boolean);
  const r=await post('/api/todo/manual/add',{item:{title:'跟进：'+m.subject,deadline:day+'T10:00',people:ns.slice(0,8),tags:['跟进'],
    detail:`${fmtTime(m.time)} 发给 ${[...m.to].map(e=>nameOf(e)||e).join('、')} 的邮件《${m.subject}》`}});
  if(!r.ok)return toast('失败：'+r.error,5000);toast(`已加待办：${day.slice(5).replace('-','月')}日 10:00 提醒你跟进`,4000);load()}
async function bxFollow(kind){const m=boxCur();const h=BOXH[m.id];
  const txt=h?(()=>{const t=document.createElement('div');t.innerHTML=h.html;return (t.innerText||t.textContent||'').trim().slice(0,1500)})():'';
  await openNewMail();
  if(NM&&(NM.subject||NM.body||NM.to.length)&&!await uiConfirm('「写邮件」里还有一封没写完的邮件，换成这一封吗？（没写完的那封会被清掉）',{ok:'换成这封'}))return;
  NM=nmBlank();NM.to=[...m.to];NM.cc=[...m.cc];renderNewMail();
  nmAsk(`我在 ${fmtTime(m.time)} 发了一封邮件《${m.subject}》给上面的收件人，帮我写一封${kind}邮件（主题用「Re: ${m.subject}」），收件人和抄送保持不变。${txt?'原邮件正文：\n'+txt:''}`)}
async function boxOutlook(id){const r=await post('/api/open_message',{id});toast(r.ok?(MBOX==='drafts'?'已在 Outlook 里打开，改完或发出后点「刷新」':'已在 Outlook 里打开'):('打开失败：'+(r.error||'')),4000)}
/* 阅读栏里的「AI 建议这样处理」 */
const MPLAN={},MPB={};
async function loadMailPlan(mid,ai,force){MPB[mid]=true;const r=await post('/api/plan',{kind:'mail',id:mid,ai:!!ai,force:!!force});MPB[mid]=false;
  if(r.ok)MPLAN[mid]=r.result;else if(!MPLAN[mid])MPLAN[mid]={steps:[]};          /* 出错也要记下，不然会一直重试 */
  const el=$('#wbPlan');if(el&&WB.mid===mid)el.innerHTML=mailPlanHtml(mid);
  if(!ai&&r.ok&&r.result.ai_ready&&r.result.source!=='ai'&&(r.result.todo_id||['todo','forward'].includes(((MAILS||[]).find(m=>String(m.id)===mid)||{}).category)))loadMailPlan(mid,true)}
function mailPlanHtml(mid){const pl=MPLAN[mid];if(!pl){if(!MPB[mid])setTimeout(()=>loadMailPlan(mid),0);return ''}
  if(!pl.steps.length)return '';
  return `<div class="plan inchat"><div class="ph">${ic('spark')}建议这样处理${pl.source!=='ai'?'<small>（按规则）</small>':''}<span class="sp"></span>${MPB[mid]?'<span class="x">AI 正在想…</span>':pl.ai_ready?`<span class="x lnk" onclick="loadMailPlan(${jsArg(mid)},true,${pl.source==='ai'})">${pl.source==='ai'?'换个思路':'让 AI 细想'}</span>`:''}</div>
    ${pl.steps.map((st,i)=>`<div class="step ${st.who==='me'?'me':''} go" onclick="mailStep(${jsArg(mid)},${i})" title="${st.who==='me'?'这一步要你自己去系统里做':'点一下让 AI 去做这一步'}">${pl.steps.length>1?`<span class="n">${i+1}</span>`:''}<div class="t">${esc(st.text)}${st.who==='me'||st.note?`<small>${st.who==='me'?'要你自己做':''}${st.who==='me'&&st.note?' · ':''}${esc(st.note||'')}</small>`:''}</div>
      ${st.action&&st.action!=='none'&&st.who!=='me'?`<button class="btn sm" onclick="event.stopPropagation();mailStep(${jsArg(mid)},${i})">${esc(st.label||STEP_LBL[st.action]||'去做')}</button>`:''}</div>`).join('')}
    ${(pl.related||[]).length?`<div class="rel">${pl.related.map(m=>`<span class="rchip" onclick="if(WB.mv==='ai')wbMv('');openWork(${jsArg(m.id)},'reply')" title="${esc(m.subject)}">${ic('mail')}${esc(midCut(m.subject,22))}${(m.attachments||[]).length?' · '+ic('clip'):''}</span>`).join('')}</div>`:''}</div>`}
/* 点一条建议：写邮件类的直接让 AI 按这一步起草（右边能看到草稿），其它照动作做；要你自己做的给个提示 */
async function mailStep(mid,i){const pl=MPLAN[mid];const st=pl&&pl.steps[i];if(!st)return;
  if(st.who==='me'||!st.action||st.action==='none')return toast('这一步要你自己去做（比如在 CRM / OA 里操作），做完回来点「完成」',4000);
  const subj=(CP&&CP.info&&CP.info.subject)||'';
  if(['reply','reply_all','forward'].includes(st.action)){if(!CP||!CP.info)return;
    if(WB.tab!==st.action)await wbTab(st.action);
    if((CP.draft.body||'').trim()&&!CP.pristine&&!await uiConfirm('右边已经有一份草稿了，让 AI 按这一步重写吗？（重写后可以点「撤销 AI 修改」）',{ok:'重写'}))return;
    return cpSend(`按这一步来写${st.action==='forward'?'转发':'回复'}：${st.text}${st.note?'（'+st.note+'）':''}`,`${st.label||STEP_LBL[st.action]}：${st.text}`)}
  if(st.action==='compose'){await openNewMail();
    if(NM&&(NM.subject||NM.body||NM.to.length)&&!await uiConfirm('「写邮件」里还有一封没写完的邮件，换成这一封吗？',{ok:'换成这封'}))return;
    NM=nmBlank();renderNewMail();return nmAsk(`关于邮件《${subj}》，按这一步写一封新邮件：${st.text}${st.note?'（'+st.note+'）':''}`)}
  return mailAct(mid,st.action,st.query||'')}
async function mailAct(mid,act,query){const pl=MPLAN[mid]||{};
  if(['reply','reply_all','forward','split'].includes(act))return wbTab(act);
  if(act==='done'){if(pl.todo_id){await post('/api/todo',{id:pl.todo_id,status:'done'});toast('已完成');await load()}else{await post('/api/msg/mark_handled',{ids:[mid]});toast('已标为不需要回复');await loadMails()}return renderWorkList()}
  if(act==='search'){omFind(query);return}
  if(act==='compose')return openNewMail();
  if(act==='open_mail')return}
function wbItems(){
  if(WB.list==='mail')return mailItems();
  const seen=new Set(),out=[];
  for(const t of [...D.alerts,...D.forwards,...D.mine,...D.approves]){const mid=String(t.forward_msg||t.msg_id||'');if(!mid||seen.has(mid))continue;seen.add(mid);
    out.push({mid,todo:t.id,title:t.title,sender:t.sender_name||t.sender||'',time:t.last_time,due:dueWord(t),dueCls:t.due_cls,kind:t.kind,tag:t.kind_label||'',tagCls:'c-'+t.kind})}
  return out}
function wbListHtml(){if(WB.list==='mail')return mailListHtml();const qq=WB.q.toLowerCase();const l=wbItems().filter(x=>!qq||(x.title+x.sender).toLowerCase().includes(qq));
  return `<div class="wbl-h"><button class="btn sm ghost" onclick="wbClose()" title="返回">${ic('undo')}返回</button><span class="sp"></span>
      <span class="fchip ${WB.list==='todo'?'on':''}" onclick="WB.list='todo';renderWorkList()">待处理</span><span class="fchip ${WB.list==='mail'?'on':''}" onclick="WB.list='mail';(MAILS?Promise.resolve():loadMails()).then(renderWorkList)">邮件</span></div>
    <div style="padding:0 12px 8px">${searchBox('wb_q',WB.q,'搜索','WB.q=this.value;renderWorkList();keepFocus(\'wb_q\')')}</div>
    <div class="wbl-c">${l.length?l.map(x=>`<div class="wbi ${x.mid===WB.mid?'on':''} ${x.done?'done':''}" onclick="openWork(${jsArg(x.mid)},${jsArg(x.kind==='forward'?'split':'reply')})">
        ${av(x.sender)}<div class="wbi-b"><div class="wbi-t">${esc(x.title)}</div><div class="wbi-m">${esc(shortName(x.sender))} · ${fmtTime(x.time)}</div>
        <div class="wbi-g">${x.due?`<span class="due ${esc(x.dueCls||'')}">${esc(x.due)}</span>`:''}${x.tag?`<span class="chip ${esc(x.tagCls)}">${esc(x.tag)}</span>`:''}${aiTag(aiMailSt(x.mid))}</div></div>
        ${x.todo?`<div class="wbi-q"><button class="ibtn" title="完成" onclick="event.stopPropagation();wbQuick(${jsArg(x.todo)},'done',${jsArg(x.mid)})">${ic('check')}</button><button class="ibtn" title="推迟到明天 9 点" onclick="event.stopPropagation();wbQuick(${jsArg(x.todo)},'tomorrow',${jsArg(x.mid)})">${ic('alarm')}</button></div>`:''}</div>`).join(''):'<div class="empty" style="padding:30px 10px">没有内容</div>'}</div>`}
async function wbQuick(todo,act,mid){
  if(mid===WB.mid&&act==='done')return wbDone();
  const r=act==='done'?await post('/api/todo',{id:todo,status:'done'}):await post('/api/todo/snooze',{id:todo,when:act});
  if(!r.ok)return toast(r.error||'失败');toast(act==='done'?'已完成':'已推迟到明天 9 点');await load();renderWorkList();if(mid===WB.mid)wbStep(1)}
/* 邮件页左边的列表可以收成一条头像，把宽度让给原文和草稿；记住上次的选择，收件箱 / 已发送 / 草稿箱 / 待处理共用 */
let WB_SLIM=(()=>{try{return localStorage.getItem('wbSlim')==='1'}catch(e){return false}})();
function wbSlimBtn(el){document.body.classList.toggle('wbslim',WB_SLIM);const h=el.firstElementChild,tx=WB_SLIM?'展开邮件列表':'收起邮件列表';if(!h)return;
  h.insertAdjacentHTML('beforeend',`<button type="button" class="ibtn wbl-tg" title="${tx}" aria-label="${tx}" aria-expanded="${!WB_SLIM}" onclick="wbSlim()">${ic('back')}</button>`);
  if(WB_SLIM)el.querySelectorAll('.wbi').forEach(x=>{x.title=((x.querySelector('.mi1 b')||{}).textContent||'')+'\n'+((x.querySelector('.wbi-t')||{}).textContent||'')})}
function wbSlim(){WB_SLIM=!WB_SLIM;try{localStorage.setItem('wbSlim',WB_SLIM?'1':'')}catch(e){}renderWorkList();const b=document.querySelector('.wbl-tg');if(b)b.focus()}
function renderWorkList(){const el=$('#wbList');if(!el)return;const c=el.querySelector('.wbl-c');const top=c?c.scrollTop:0;el.innerHTML=wbListHtml();wbSlimBtn(el);const c2=el.querySelector('.wbl-c');if(c){if(c.querySelector('.wbwait'))el._top=el._top||0;else el._top=top}if(c2){c2.scrollTop=c2.querySelector('.wbwait')?0:(c&&c.querySelector('.wbwait')?el._top:top);const on=c2.querySelector('.wbi.on');if(on&&!top)on.scrollIntoView({block:'nearest'})}}
function wbRefreshList(){load().then(renderWorkList)}
function wbMailHtml(){
  if(!CP)return `<div class="wbwait"><div class="spinner"></div>正在读取邮件……</div>`;
  if(CP.error)return `<div class="wbm-h">${wbBack()}</div><div class="wbwait" style="color:var(--redInk)">${esc(CP.error)}</div>`;
  const i=CP.info;const ai=WB.tab==='split'&&FP&&FP.items&&!FP.unsplit;
  const full=WB.bodyFull??((i.body||'').length<600);   // 短邮件默认展开原文；手动切换过就记住
  const cur=wbCur()||{};
  const aiLine=(i.summary||cur.due)?`<div class="wbm-ai">${ic('spark')}<span>${esc(i.summary||'')}</span>${cur.due?`<span class="due ${esc(cur.dueCls||'')}">${esc(cur.due)}</span>`:''}</div>`:'';
  return `<div class="wbm-sc"><div class="wbm-h">${wbBack()}<div class="wbm-s">${esc(i.subject)}</div>
      <div class="wbm-f">${av(i.sender)}<div style="min-width:0"><b title="${esc(i.sender_email||'')}">${esc(shortName(i.sender))}</b><div style="color:var(--sub);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${fmtTime(i.time)}${(()=>{const all=[...(i.orig_to||[]),...(i.orig_cc||[])];return all.length?` · <span title="${esc(all.map(e=>nameOf(e)||e).join('、'))}">发给 ${all.length} 人</span>`:''})()}</div></div>
      <span class="sp"></span>${wbNav()}</div>${aiLine}<div id="wbDiff">${dfHtml(WB.mid)}</div></div>
    ${i.body_html?`<div class="wbm-b mhtml" id="wbBody">${i.body_html}</div>`:i.passed?'<div id="wbBody"></div>':`<div class="wbm-b full" id="wbBody">${esc(i.body)}</div>`}
    ${i.quote_html?`<div class="wbm-q ${i.passed||WB.quoteOpen?'on':''}"><a class="lnk" onclick="${i.passed?'':'WB.quoteOpen=!WB.quoteOpen;'}this.parentNode.classList.toggle('on')">${ic('mail')}<span class="qo">展开</span><span class="qc">收起</span>${i.passed?'对方转来的邮件':'历史邮件'}</a><div class="mhtml">${i.quote_html}</div></div>`:''}
    ${i.attachments.length?`<div class="wbm-a">${ic('clip')}<span>${i.attachments.map(esc).join('、')}</span></div>`:''}</div>
    <div class="wbai">${ai?fwdChatHtml():cpChatHtml()}</div>`}
/* 中栏上下怎么分：'' 自动（短邮件把空间让给 AI），'mail' 原文占满、AI 收成一行，'ai' 对话占满、原文只留标题 */
WB.mv=(()=>{try{return localStorage.getItem('wbMv')||''}catch(e){return ''}})();
function mvSw(){return `<span class="mvsw">${[['mail','展开原文'],['','上下分'],['ai','展开对话']].map(([v,l])=>`<span data-v="${v}" onclick="wbMv('${v}')">${l}</span>`).join('')}</span>`}
function wbMv(v){WB.mv=v;try{localStorage.setItem('wbMv',v)}catch(e){}const el=$('#wbMail');if(el)el.dataset.mv=v;
  if(v!=='mail'){const c=$('#cp_chat')||$('#fw_chat');if(c)c.scrollTop=c.scrollHeight}}
function wbActHtml(){
  if(!CP||CP.error)return '';
  const tabs=WB_TABS.map(([k,t])=>`<span class="wtab ${WB.tab===k?'on':''}" onclick="wbTab('${k}')">${k==='split'?ic('send','i" style="width:14px;height:14px'):''}${t}</span>`).join('');
  const split=WB.tab==='split';
  const rs=split?(FP&&FP.restored&&!FP.done?`<span class="wrs" title="已恢复 ${fmtTime(FP.restored)} 的修改"><span class="wrs-t">已恢复修改 · </span><a class="lnk" onclick="resetForward()">恢复默认</a></span>`:'')
    :(CP.restored?`<span class="wrs" title="已恢复 ${fmtTime(CP.restored)} 的草稿"><span class="wrs-t">已恢复草稿 · </span><a class="lnk" onclick="resetCompose()">重新开始</a></span>`:'');
  return `<div class="wtabw"><div class="wtabs">${tabs}<span class="sp"></span>${rs}</div></div>
    <div class="wbody${!split&&CP.busy?' busy':''}">${split?fwdBodyHtml():cpFormHtml()}</div>
    <div class="wf">${split?fwdFootHtml():cpFootHtml()}</div>`}
function wbCur(){return wbItems().find(x=>x.mid===WB.mid)}
function wbNav(){const l=wbItems(),i=l.findIndex(x=>x.mid===WB.mid),cur=l[i];
  const ct=cur&&cur.todo&&findTodoAny(cur.todo);
  return `<div class="wnav">${ct?starBtn(ct):''}${cur&&cur.todo?`<button class="btn sm" onclick="wbDone()" title="标记这条待办已完成，跳到下一封">${ic('check')}完成</button>`:`<button class="btn sm" onclick="mkTodo(${jsArg(CP.id)})" title="这封要你处理：加到待办，以后同一个人的同类邮件也会算待办">${ic('plus')}加入待办</button>`}
    <button class="ibtn" title="在 Outlook 打开" onclick="openMsg(${jsArg(CP.id)})">${ic('open')}</button>
    <button class="ibtn" title="上一封（⌥↑）" ${i>0?'':'disabled'} onclick="wbStep(-1)">${ic('up')}</button>
    <button class="ibtn" title="下一封（⌥↓）" ${i>=0&&i<l.length-1?'':'disabled'} onclick="wbStep(1)">${ic('down')}</button></div>`}
function wbStep(d){const l=wbItems(),i=l.findIndex(x=>x.mid===WB.mid),n=l[i+d];if(n)openWork(n.mid,n.kind==='forward'?'split':'reply')}
async function wbDone(silent){const cur=wbCur();const l=wbItems(),i=l.findIndex(x=>x.mid===WB.mid),n=l[i+1]||l[i-1];
  if(cur&&cur.todo){const r=await post('/api/todo',{id:cur.todo,status:'done'});if(!r.ok)return toast(r.error||'失败');if(!silent)toast('已完成');await load()}
  if(n&&n.mid!==WB.mid)openWork(n.mid,n.kind==='forward'?'split':'reply');else wbClose()}
document.addEventListener('keydown',e=>{if(view!=='work'||!WB.mid||$('.mask.on'))return;
  if((e.metaKey||e.ctrlKey)&&e.key==='Enter'){e.preventDefault();if(WB.tab==='split'){if(FP&&FP.items&&!FP.done&&!FP.unsplit)createForward()}else if(CP&&CP.info)cpSave();return}
  if(e.altKey&&(e.key==='ArrowDown'||e.key==='ArrowUp')){e.preventDefault();wbStep(e.key==='ArrowDown'?1:-1);return}
  if(e.key==='Escape'&&!/INPUT|TEXTAREA|SELECT/.test((document.activeElement||{}).tagName||''))wbClose()});
let WORK_MID='';
function renderWork(){if(FP_BG||view!=='work'||!WB.mid)return;if(WORK_MID!==WB.mid){WORK_MID=WB.mid;ASKS.forEach(askClear)}keepAsk(drawWork)}
function drawWork(){
  const wbEl=$('#v-work .wb');if(wbEl&&!$('#wbAct'))$('#v-work').innerHTML='';if(wbEl&&$('#wbAct'))wbEl.classList.toggle('mailmode',WB.list==='mail');
  if(!$('#v-work .wb'))$('#v-work').innerHTML=`<div class="wb ${WB.list==='mail'?'mailmode':''}"><div class="wbcol wblist" id="wbList"></div><div class="wbcol wbmail" id="wbMail"></div><div class="wbcol wbact" id="wbAct"></div></div>`;
  if(!$('#wbList').innerHTML)renderWorkList();
  const bodyTop=($('#wbBody')||{}).scrollTop||0,actTop=($('#wbAct .wbody')||{}).scrollTop||0,scTop=($('#wbMail .wbm-sc')||{}).scrollTop||0;
  $('#wbMail').innerHTML=wbMailHtml();$('#wbMail').dataset.mv=WB.mv||'';$('#wbAct').innerHTML=wbActHtml();
  const bb=$('#wbBody');if(bb)bb.scrollTop=bodyTop;const sc=$('#wbMail .wbm-sc');if(sc)sc.scrollTop=scTop;const ab=$('#wbAct .wbody');if(ab)ab.scrollTop=actTop;
  if(!CP||!CP.info)return;
  if(WB.tab==='split')fwdAfter();else cpAfter();
  if(WB.tab==='split'&&FP&&FP.items&&!FP.unsplit){const fc=$('#fw_chat');if(fc)fc.scrollTop=fc.scrollHeight}}

/* 正文里要求对方回复 / 反馈 / 提交，或写了截止时间：默认追踪回复（和后台判断规则一致） */
function autoTrack(body){const t=String(body||'');if(/(无需|不用|不必)(回复|反馈)|仅供参考|知悉即可/.test(t))return false;
  return /(请|烦请|麻烦|务必|尽快|及时|辛苦)[^。！!\n]{0,12}(反馈|回复|回传|确认|提交|上报|报送|填写|告知|提供|补充|核对|回执)|请于|截止|盼复|收到请回复|能否|可否|[？?]/.test(t)}
const CATS=[['todo','需要我处理'],['forward','需要转发'],['meeting','会议/培训'],['fyi','仅供知悉'],['low','低优先级']];
async function markAllHandled(ids){ids=ids.split(',').filter(Boolean);
  if(!await uiConfirm(`把这 ${ids.length} 封邮件标为不需要回复？它们会移到「已处理」，对应的待办会一起完成。完成后 8 秒内可以撤销。`))return;
  const r=await post('/api/msg/mark_handled',{ids});if(!r.ok)return toast('失败：'+r.error);toastUndo(`已标为不需要回复：${r.n} 封`,r.undo,8000);await loadMails();load()}
/* 没识别成待办的邮件，手动加进待办；可以撤销（同时忘掉刚学到的规律） */
async function mkTodo(id){const r=await post('/api/msg/category',{msg_id:id,category:'todo'});if(!r.ok)return toast('没加上：'+r.error,5000);
  const {old,opened,learned}=r.result,td=()=>findTodoAny(opened);await loadMails();await load();const t=td();
  const msg=`已加入待办${t&&t.deadline?'，截止 '+fmtTime(t.deadline):''}${learned?'。以后这个人的同类邮件也会算待办':''}`,el=$('#toast');
  el.innerHTML=`<span>${esc(msg)}</span><button class="tu">撤销</button>`;el.classList.add('show','act');clearTimeout(el._h);
  el.querySelector('.tu').onclick=async()=>{clearTimeout(el._h);el.classList.remove('show','act');
    const u=await post('/api/msg/category',{msg_id:id,category:old||'fyi',learn:false,unlearn:true});toast(u.ok?'已撤销':'没撤销成功：'+(u.error||''),4000);await loadMails();load()};
  el._h=setTimeout(()=>el.classList.remove('show','act'),8000)}
async function setCat(id,cat){const r=await post('/api/msg/category',{msg_id:id,category:cat});if(!r.ok)return toast('失败：'+r.error,5000);
  toast(`已改为「${(CATS.find(c=>c[0]===cat)||[])[1]}」，以后这个发件人的同类邮件会照这样分`,4500);await loadMails();load()}
/* ---------- 待办：所有要我处理的事，一个页面，顶部筛选 ---------- */
let TF='all';
function todosAll(){const rank={over:0,today:1,soon:2,later:3};
  const arr=[...D.alerts,...D.forwards,...D.mine,...D.approves];
  return arr.sort((a,b)=>(rank[a.due_cls]??4)-(rank[b.due_cls]??4)||String(a.deadline||'9').localeCompare(String(b.deadline||'9'))||String(b.last_time).localeCompare(String(a.last_time)))}
/* ---------- 待办页：列表 + 右侧详情 ---------- */
const TD={status:'open',type:'all',group:(()=>{try{return localStorage.getItem('tdGroup')||'due'}catch(e){return 'due'}})(),sel:null,plans:{},planBusy:{},susp:false};
const TD_GROUPS=[['due','按截止时间','最急的在上面'],['team','按团队','每个分组一段'],['age','按放了多久','最久没动的在上面'],['none','不分组，按收到时间','']];
const nowIso=()=>{const n=new Date();return `${n.getFullYear()}-${pad(n.getMonth()+1)}-${pad(n.getDate())}T${pad(n.getHours())}:${pad(n.getMinutes())}:${pad(n.getSeconds())}`};
const isSnz=t=>t.snooze_until&&t.snooze_until>nowIso();
const md=d=>`${d.getMonth()+1}/${d.getDate()} 周${WD[d.getDay()]}`;
function tdPools(){const all=todosAll();const seen=new Set(all.map(t=>t.id));(D.snoozed||[]).forEach(t=>{if(!seen.has(t.id))all.push(t)});
  return {open:all.filter(t=>!isSnz(t)&&boxOk(t)),snoozed:all.filter(t=>isSnz(t)&&boxOk(t)),done:DONE||[]}}
function tdDayDiff(iso){const d=new Date(iso),n=new Date();return Math.round((new Date(d.toDateString())-new Date(n.toDateString()))/86400000)}
function tdDueBucket(t){if(!t.deadline)return 'none';if(t.deadline<nowIso())return 'over';const k=tdDayDiff(t.deadline);return k<=0?'today':k===1?'tomorrow':k<=warnDays()?'week':'later'}
/* 卡片上的到期文案：逾期直接说逾期，其它是「明天 到期」「周三 12/10 到期」（和待办页同一套说法） */
function dueWord(t){const x=tdDueText(t);return !x?'':/逾期|已过点/.test(x)?x:x+' 到期'}
function tdDueText(t){if(!t.deadline)return '';if(isSnz(t)&&!t.moved)return '';const d=new Date(t.deadline);const k=tdDayDiff(t.deadline);
  if(t.deadline<nowIso())return k===0?'今天已过点':`逾期 ${-k} 天`;
  const hm=(d.getHours()===18||d.getHours()===0)&&d.getMinutes()===0?'':` ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return (k===0?'今天':k===1?'明天':k===2?'后天':k<=7?`周${WD[d.getDay()]} ${d.getMonth()+1}/${d.getDate()}`:`${d.getMonth()+1}/${d.getDate()}`)+hm}
function tdGroups(arr){const st=arr.filter(t=>t.star&&t.status!=='done');if(!st.length||TD.type==='star'||st.length===arr.length)return tdGroups0(arr);   // 标了重点的单独放最上面一组
  return [{k:'star',label:'重点',items:[...st].sort((a,b)=>String(a.deadline||'9').localeCompare(String(b.deadline||'9')))},...tdGroups0(arr.filter(t=>!st.includes(t)))]}
function tdGroups0(arr){const g=TD.group;
  if(g==='none')return [{k:'all',label:'',items:[...arr].sort((a,b)=>String(b.last_time).localeCompare(String(a.last_time)))}];
  if(g==='team'){const m=new Map();arr.forEach(t=>{const ts=(t.tags||[]).filter(x=>(D.groups||[]).includes(x));const tt=ts.length?ts:(t.teams||[]);const k=tt.length>2?'多个团队':tt[0]||'';if(!m.has(k))m.set(k,[]);m.get(k).push(t)});
    const ks=[...m.keys()].sort((a,b)=>(a?0:1)-(b?0:1)||(a==='多个团队'?1:0)-(b==='多个团队'?1:0)||(D.groups||[]).indexOf(a)-(D.groups||[]).indexOf(b));
    return ks.map(k=>({k,label:k||'没归到团队',items:m.get(k)}))}
  if(g==='age'){const b=[[14,'放了两周以上'],[7,'放了 7–13 天'],[3,'放了 3–6 天'],[0,'3 天以内']];
    return b.map(([n,l],i)=>({k:'a'+n,label:l,red:n>=14,items:arr.filter(t=>t.age>=n&&(i===0||t.age<b[i-1][0])).sort((x,y)=>y.age-x.age)})).filter(x=>x.items.length)}
  const n=new Date(),tm=new Date(n.getTime()+86400000);
  const B=[['over','已逾期',true,''],['today','今天',true,md(n)],['tomorrow','明天',false,md(tm)],['week',`${warnDays()} 天内`,false,''],['later','更晚',false,''],['none','没有截止时间',false,'']];
  return B.map(([k,l,red,sub])=>({k,label:l,sub,red,items:arr.filter(t=>tdDueBucket(t)===k).sort((a,b)=>String(a.deadline||'').localeCompare(String(b.deadline||''))||String(b.last_time).localeCompare(String(a.last_time)))})).filter(x=>x.items.length)}
const TD_TYPES=[['all','全部'],['star','重点'],['todo','需要我处理'],['forward','需要转发'],['approve','审批提醒']];
function tdSync(){const m={todo:'todo',mine:'todo',forward:'forward',approve:'approve'};if(TF==='done'||TF==='waits'){TD.status=TF;TF='all'}
  else if(TF==='suspected'){TD.susp=true;TF='all'}else if(m[TF]){TD.type=m[TF];TF='all'}else if(TF!=='all'){TF='all'}
  if(TSEL){TD.sel=TSEL;TSEL=null;const p=tdPools();if(p.snoozed.some(t=>t.id===TD.sel))TD.status='snoozed';else if(p.open.some(t=>t.id===TD.sel))TD.status='open'}}
function todosView(){tdSync();const P=tdPools();
  if(TD.status==='done'&&!DONE){loadDone().then(()=>{if(view==='todos')render()})}
  const FU=TD.status==='waits',base=(P[TD.status]||[]).filter(match);
  const tk=(t,k)=>k==='star'?t.star:t.kind===k,tc=k=>k==='all'?base.length:base.filter(t=>tk(t,k)).length;
  const arr=TD.type==='all'?base:base.filter(t=>tk(t,TD.type));
  if(TD.sel&&![...P.open,...P.snoozed,...P.done,...D.suspected].some(t=>t.id===TD.sel))TD.sel=null;
  if(!TD.sel&&arr.length&&TD.status!=='done'&&!FU)TD.sel=(tdGroups(arr)[0]||{items:[arr[0]]}).items[0].id;
  const gname=(TD_GROUPS.find(g=>g[0]===TD.group)||TD_GROUPS[0])[1];
  const sus=D.suspected.filter(match);
  const banner=sus.length&&(TD.status==='open'||FU)?`<div class="abar"><span class="ic" style="background:var(--greenSoft);color:var(--greenInk)">${ic('check')}</span><div class="t">这 ${sus.length} 件你可能已经办完了<br><small>${sus.slice(0,3).map(t=>esc(t.title)).join(' · ')}${sus.length>3?' …':''}</small></div>
    <button class="btn sm" onclick="TD.susp=!TD.susp;render()">${TD.susp?'收起':'逐个看'}</button><button class="btn sm pri" onclick="confirmAll()">都标为完成</button></div>
    ${TD.susp?`<div class="panel" style="margin-bottom:10px">${sus.slice(0,50).map(t=>`<div class="tr"><div class="bd"><div class="l1"><span class="tt">${esc(t.title)}</span></div><div class="l2">${esc(t.suspect_reason||'')}</div></div><div class="ra" style="opacity:1"><button class="btn sm pri" onclick="setS(this,${jsArg(t.id)},'done')">确认完成</button><button class="btn sm" onclick="setS(this,${jsArg(t.id)},'open')">还没完成</button></div></div>`).join('')}${sus.length>50?`<div class="l2" style="padding:10px 14px">先显示 50 件，确认后会接着显示后面的</div>`:''}</div>`:''}`:'';
  let tip=true;try{tip=!localStorage.getItem('tdBulkTip')}catch(e){}
  const many=tip&&TD.status==='open'&&!SEL.on&&P.open.length>=20?`<div class="abar"><span class="ic amber">${ic('list')}</span><div class="t">有 ${P.open.length} 件待办，以前的可能早就办完了<br><small>可以一次标为完成，邮件不会删除，也能撤销</small></div>
    <button class="btn sm pri" onclick="tdBulkMenu(this)">批量完成 ▾</button><button class="btn sm ghost" onclick="try{localStorage.setItem('tdBulkTip','1')}catch(e){};render()">不用了</button></div>`:'';
  const seg=[['open','进行中',P.open.length],['waits',LABEL.waits,(D.waits_open||0)+sus.length],['snoozed','已推迟',P.snoozed.length],['done','已完成',D.done_total||0]].map(([k,l,n])=>`<span class="${TD.status===k?'on':''}" onclick="TD.status='${k}';TD.sel=null;render()">${l}<em>${n}</em></span>`).join('');
  const types=TD_TYPES.filter(([k])=>k==='all'||tc(k)||TD.type===k).map(([k,l])=>`<span class="tchip ${TD.type===k?'on':''}" onclick="TD.type='${k}';render()">${k==='star'?ic('star'):''}${l}<em>${tc(k)}</em></span>`).join('');
  let body='';
  if(FU)body=waitsBody();
  else if(TD.status==='done')body=`<div style="padding:4px 16px 12px">${doneBody()}</div>`;
  else if(!arr.length)body=emptyBox(q?'没有匹配的结果':TD.status==='snoozed'?'没有推迟中的待办':'这一类没有待办');
  else body=tdGroups(arr).map(g=>`${g.label?`<div class="g2 ${g.red?'r':''}">${esc(g.label)}<em>${g.sub?esc(g.sub)+' · ':''}${g.items.length}</em>${g.k==='none'&&D.ai_enabled&&TD.group==='due'?'':''}</div>`:''}${g.items.map(tdRow).join('')}`).join('');
  return `<div class="tdbox ${TD.status==='done'||FU?'nodtl':''}"><div style="min-width:0">${TD.status==='open'?qaddBar():''}${many}${banner}
    <div class="panel tdl"><div class="ttool"><div class="seg">${seg}</div><span class="sp"></span>${TD.status==='done'||FU?'':boxSel()}
      ${TD.status==='open'?rvBtn():''}${TD.status==='done'||FU?'':`<button class="btn sm ghost" onclick="tdGroupMenu(this)">${esc(gname)} ▾</button>`}
      ${arr.length&&TD.status!=='done'?`${SEL.on?`<button class="btn sm pri" onclick="selMode(false)">${ic('list')}退出多选</button>`:`<button class="btn sm ghost" onclick="tdBulkMenu(this)">${ic('check')}批量完成 ▾</button>`}`:''}</div>
      ${TD.status==='done'||FU?'':`<div class="ttool" style="padding:0 16px 10px;gap:18px">${types}</div>`}
      ${body}</div></div>
    ${TD.status==='done'||FU?'':`<div class="panel dtl" id="tdDtl">${tdDetail()}</div>`}</div>`}
/* 批量完成：现在这一页看得到的，按「全部 / 一周前收到的 / 已逾期的」一次标完，或者自己勾 */
function tdNow(){const b=(tdPools()[TD.status]||[]).filter(match);return TD.type==='all'?b:b.filter(t=>TD.type==='star'?t.star:t.kind===TD.type)}
const TD_BULK={all:['全部完成',()=>true],old:['一周前收到的',t=>!t.manual&&t.age>=7],over:['已逾期的',t=>tdDueBucket(t)==='over']};
function tdBulkMenu(btn){const a=tdNow(),p=popNew('pop gmenu2');
  p.innerHTML=Object.entries(TD_BULK).map(([k,[l,f]])=>{const n=a.filter(f).length;return n?`<div class="o" onclick="closePop();tdBulk('${k}')">${l}<small>${n} 件</small></div>`:''}).join('')+`<div class="sepl"></div><div class="o" onclick="closePop();selMode(true)">自己勾选…</div>`;
  popShow(p,btn)}
async function tdBulk(k){const l=tdNow().filter(TD_BULK[k][1]),me=l.filter(t=>t.manual).length,st=l.filter(t=>t.star).length;if(!l.length)return;
  if(!await uiConfirm(`把${k==='all'?'':TD_BULK[k][0]} ${l.length} 件待办标为完成？${me||st?`\n其中${[me?`你自己添加的 ${me} 件`:'',st?`标了重点的 ${st} 件`:''].filter(Boolean).join('、')}。`:'\n'}邮件不会删除。完成后可以撤销，也可以在「已完成」里恢复。`,{ok:'标为完成',danger:false}))return;
  await bulkDone(l.map(t=>t.id))}
async function bulkDone(ids){const r=await post('/api/todo/bulk',{ids});if(!r.ok){toast(r.error==='not found'?'MindDesk 有更新，重启后才能用':'没有完成：'+(r.error||''),5000);return false}
  toastUndo(`已完成 ${r.n} 项`,r.undo,15000);DONE=null;await load();return true}
function tdGroupMenu(btn){const p=popNew('pop gmenu2');
  p.innerHTML=`<div class="h">分组</div>`+TD_GROUPS.map(([k,l,s],i)=>`${i===3?'<div class="sepl"></div>':''}<div class="o ${TD.group===k?'on':''}" onclick="TD.group='${k}';try{localStorage.setItem('tdGroup','${k}')}catch(e){};closePop();render()">${TD.group===k?ic('check'):'<span style="width:14px"></span>'}${l}${s?`<small>${s}</small>`:''}</div>`).join('');
  popShow(p,btn)}
function tdSrc(t){if(t.manual)return `${t.promise?'你在邮件里答应的':'手动添加'} · ${fmtTime(t.created)} 记`;
  return `${av(t.sender)}<span>${esc(shortName(t.sender))}</span><span>· 邮件${t.count>1?` ${t.count} 封`:''} · ${t.status!=='done'&&t.age>=3?`<b class="${t.age>=7?'agew':''}">已等 ${t.age} 天</b>`:fmtTime(t.last_time)}</span>`}
function tdTeams(t){const ts=[...new Set([...(t.tags||[]),...((t.tags||[]).some(x=>(D.groups||[]).includes(x))?[]:(t.teams||[]))])];return ts.slice(0,2).map(x=>`<span class="tg pv2">${esc(x)}</span>`).join('')+(ts.length>2?`<span class="tg" title="${esc(ts.slice(2).join('、'))}">+${ts.length-2}</span>`:'')}   // 行里最多显示 2 个团队，其余收成 +N
function tdKindTag(t){const w=t.kind==='forward'?'转发':t.kind==='approve'?'审批':'';if(!w||(w==='转发'?/^转[发达]/:/^待?审批/).test(t.title||''))return '';   // 标题已经以「转发」开头就不重复标
  return `<span class="kt ${t.kind==='forward'?'f':'a'}">${w}</span>`}
/* 星标重点：点一下标上、再点取消。标了的排在最前，首页「今日工作建议」也先排它 */
function starBtn(t){return `<button class="ibtn star ${t.star?'on':''}" title="${t.star?'取消重点':'标为重点'}" aria-pressed="${!!t.star}" onclick="event.stopPropagation();tdStar(${jsArg(t.id)},${!t.star})">${ic('star')}</button>`}
async function tdStar(id,on){const t=findTodoAny(id);if(t)t.star=on;render();
  const r=await post('/api/todo/manual/update',{id,fields:{star:on}});if(!r.ok){if(t)t.star=!on;render();return toast('没改成：'+(r.error||''),5000)}
  toast(on?'已标为重点，排到最前面':'已取消重点');load()}
function tdRow(t){const done=t.status==='done';const due=tdDueText(t);const b=tdDueBucket(t);
  const check=SEL.on&&!done?`<label class="selbox"><input type="checkbox" ${SEL.ids.has(t.id)?'checked':''} onclick="event.stopPropagation()" onchange="selToggle(${jsArg(t.id)},this.checked)"></label>`
    :`<button class="chk ${done?'done':''}" title="${done?'恢复为待办':'标记完成'}" onclick="event.stopPropagation();setS(this,${jsArg(t.id)},'${done?'open':'done'}')">${ic('check')}</button>`;
  const dp=t.dupe&&!done;
  const hint=dp?`和「${esc(t.dupe.title)}」可能是同一件事（${esc(t.dupe.why)}）`:esc(t.hint||'');
  const ha=t.hint_action||{};
  const pri=done?'':dp?`<button class="btn sm soft" onclick="event.stopPropagation();tdMerge(${jsArg(t.id)})">合并</button>`
    :ha.label&&ha.action!=='none'?`<button class="btn sm soft" onclick="event.stopPropagation();tdAct(${jsArg(t.id)},${jsArg(ha.action)})">${ha.action==='done'?ic('check'):ic('spark')}${esc(ha.label)}</button>`:'';
  const dueChip=due?`<span class="due ${b==='over'||b==='today'?'r':b==='tomorrow'?'':'g'}">${due}</span>`:'';
  return `<div class="tr ${TD.sel===t.id?'on':''} ${done?'dn':''}" data-id="${esc(t.id)}" onclick="tdPick(this.dataset.id)">${check}<div class="bd">
    <div class="l1">${tdKindTag(t)}${(t.msgs||[]).length?`<span class="tt lk" title="打开这封邮件" onclick="tdOpenMail(event,this)">${esc(t.title)}</span>`:`<span class="tt">${esc(t.title)}</span>`}${dp?'<span class="tg a">可能重复</span>':''}${isSnz(t)?`<span class="tg">${ic('alarm')}推迟到 ${fmtTime(t.snooze_until)}</span>`:''}${done&&due?dueChip:''}</div>
    <div class="l2">${tdSrc(t)}${boxTag(t.box)}${tdTeams(t)}</div>
    ${hint&&!done?`<div class="ai">${ic('spark')}<span>${hint}</span></div>`:''}
  </div>${done?'':`<div class="ra">${starBtn(t)}<span class="rd">${dueChip}</span></div><div class="rh"><span class="rb">${pri}</span><span class="rs">${t.status==='open'?`<button class="btn sm ghost" title="推迟" onclick="event.stopPropagation();snoozeMenu(this,${jsArg(t.id)})">${ic('alarm')}</button>`:''}</span></div>`}</div>`}
/* 点标题直接去邮件页处理这一封（要转发的打开拆分分发）；点这一行的其它地方是在右边看详情。多选时不跳 */
function tdOpenMail(e,el){if(SEL.on)return;e.stopPropagation();const t=findTodoAny(el.closest('.tr').dataset.id);if(t)openWork(t.forward_msg||t.msg_id,t.kind==='forward'?'split':'reply')}
function tdPick(id){if(SEL.on)return;TD.sel=id;tdFollow(true);document.querySelectorAll('.tdl .tr').forEach(r=>r.classList.toggle('on',r.dataset.id===id));tdDrawDetail()}
function tdCur(){const P=tdPools();return [...P.open,...P.snoozed,...D.suspected,...P.done].find(t=>t.id===TD.sel)}
/* 右边的详情跟着列表走：往下翻也一直看得到，比窗口高的先看上半截、继续翻再露出下半截，不另外出滚动条 */
let TDT=14,TDY=0;
function tdFollow(top){const el=$('#tdDtl');if(!el)return;const min=Math.min(14,innerHeight-el.offsetHeight-14);TDT=top===true?14:Math.max(min,Math.min(14,TDT-(scrollY-TDY)));TDY=scrollY;el.style.top=TDT+'px'}
addEventListener('scroll',()=>{if(view==='todos')tdFollow()},{passive:true});
function tdDrawDetail(){const el=$('#tdDtl');if(el)el.innerHTML=tdDetail()}
function tdDetail(){const t=tdCur();if(!t)return `<div class="empty" style="padding:60px 20px">${ic('list')}点一条待办，在这里看详情和 AI 建议</div>`;
  const pl=TD.plans[t.id];if(!pl&&!TD.planBusy[t.id])tdLoadPlan(t.id);
  const done=t.status==='done';const provs=D.groups||[];
  const tagTeams=(t.tags||[]).filter(x=>provs.includes(x));const teamsOn=tagTeams.length?tagTeams:(t.teams||[]);
  const dl=t.raw_deadline||'';
  const rep=t.repeat||{};
  return `<div class="hd"><div style="display:flex;gap:8px;align-items:center">
      <button class="chk ${done?'done':''}" onclick="setS(this,${jsArg(t.id)},'${done?'open':'done'}')" title="${done?'恢复为待办':'标记完成'}">${ic('check')}</button>
      <span style="font-size:12px;color:var(--sub)">${t.kind==='forward'?'需要转发':t.kind==='approve'?'审批提醒':'待办'} · ${t.promise?'你在邮件里答应的':t.manual?'手动添加':'来自邮件'}</span><span class="sp"></span>
      ${t.manual?`<button class="btn sm ghost" title="删除" onclick="delTodo(${jsArg(t.id)})">删除</button>`:''}</div>
    <textarea class="dtt" rows="1" onblur="tdSave(${jsArg(t.id)},{title:this.value.trim()},this.dataset.v)" data-v="${esc(t.title)}" oninput="this.style.height='auto';this.style.height=this.scrollHeight+'px'" onkeydown="if(event.key==='Enter'){event.preventDefault();this.blur()}">${esc(t.title)}</textarea></div>
  <div class="props">
    <span class="k">截止</span><span class="v"><input type="date" class="fin" value="${esc(dl.slice(0,10))}" onchange="tdSetDue(${jsArg(t.id)},this.value)">
      ${[['today','今天'],['tomorrow','明天'],['fri','本周五']].map(([k,l])=>`<span class="tg ck2" onclick="tdQuickDue(${jsArg(t.id)},'${k}')">${l}</span>`).join('')}${dl?`<span class="lnk" onclick="tdSetDue(${jsArg(t.id)},'')">清除</span>`:''}</span>
    ${t.has_event||!done?`<span class="k">日历</span><span class="v">${t.has_event?`<span class="ph">${ic('cal','i" style="width:13px;height:13px;vertical-align:-2px')} 已加入日历</span>`:canCal(t)?`<button class="btn sm" onclick="toCal(${jsArg(t.id)},this)">${ic('cal')}加入日历</button>`:`<span class="ph">${dl?'截止时间已过，改时间后可以加入':'设了截止时间就可以加入'}</span>`}</span>`:''}
    ${t.manual?`<span class="k">重复</span><span class="v"><select class="fin" onchange="tdSetRepeat(${jsArg(t.id)},this.value)">${[['','不重复'],['daily','每天'],['workday','每个工作日'],['weekly','每周'],['monthly','每月这一天'],['monthend','每月底']].map(([k,l])=>`<option value="${k}" ${(rep.type||'')===k?'selected':''}>${l}</option>`).join('')}</select></span>`:''}
    <span class="k">团队</span><span class="v">${provs.map(p=>`<span class="tg ck2 ${teamsOn.includes(p)?'on':''}" onclick="tdTeam(${jsArg(t.id)},${jsArg(p)})">${esc(p)}</span>`).join('')||'<span class="ph">还没有团队，去「联系人」里建</span>'}</span>
    <span class="k">相关的人</span><span class="v"><input class="fin" style="flex:1" placeholder="用顿号隔开" value="${esc((t.people||[]).join('、'))}" onblur="tdSave(${jsArg(t.id)},{people:this.value.split(/[、,，;；\\s]+/).filter(Boolean)},${jsArg((t.people||[]).join('、'))},this.value)"></span>
  </div>
  ${t.dupe&&!done?`<div class="sec"><div class="dupe">${ic('alert')}<div class="t">可能和「${esc(t.dupe.title)}」重复<small>${esc(t.dupe.why)}${t.dupe.manual?' · 那条是手动添加的':''}</small></div><button class="btn sm pri" onclick="tdMerge(${jsArg(t.id)})">合并</button><button class="btn sm ghost" onclick="tdNotDupe(${jsArg(t.id)},${jsArg(t.dupe.id)})">不是</button></div></div>`:''}
  ${done?'':`<div class="sec">${tdPlanHtml(t)}</div>`}
  <div class="sec"><div class="sh">备注</div><textarea class="fin note" placeholder="写点什么……背景、要交给谁、注意事项" onblur="tdSave(${jsArg(t.id)},{detail:this.value},${jsArg(t.note||'')},this.value)">${esc(t.note||'')}</textarea></div>
  ${(t.msgs||[]).length?`<div class="sec"><div class="sh">相关邮件 ${t.msgs.length} 封<span class="sp"></span>${(t.evidence||[]).length?`<span class="lnk" onclick="this.closest('.sec').querySelector('.why').classList.toggle('on')">识别依据</span>`:''}</div>
    ${(t.evidence||[]).length?`<div class="why"><b>为什么识别为「${esc(t.kind_label)}」（${t.engine==='ai'?'AI':'规则'}）</b><ul>${t.evidence.map(e=>`<li>${esc(e)}</li>`).join('')}</ul></div>`:''}
    ${t.msgs.slice(0,5).map(m=>`<div class="thr">${av(m.sender)}<div class="bd lk" onclick="openWork(${jsArg(m.id)},'reply')"><div>${esc(m.subject)}</div><small>${esc(shortName(m.sender))} · ${fmtTime(m.time)}</small></div><span class="lnk" onclick="openWork(${jsArg(m.id)},'reply')">打开</span></div>`).join('')}</div>`:''}
  <div class="sec"><div class="sh">记录</div><div class="log">${tdLog(t)}</div></div>
  ${done?'':`<div class="dfoot"><button class="btn sm pri" onclick="setS(this,${jsArg(t.id)},'done')">${ic('check')}完成</button>
    ${isSnz(t)?`<button class="btn sm" onclick="doSnooze(${jsArg(t.id)},'cancel')">取消推迟</button>`:`<button class="btn sm" onclick="snoozeMenu(this,${jsArg(t.id)})">${ic('alarm')}推迟</button>`}<span class="sp"></span>
    ${!t.manual&&t.kind!=='approve'?`<button class="btn sm ghost" onclick="tdNothing(${jsArg(t.id)})">不需要处理</button>`:''}${t.kind==='forward'?`<button class="btn sm ghost" onclick="dismissFwd(${jsArg(t.id)})">不是转发</button>`:''}</div>`}`}
function tdLog(t){const L=[];if(t.manual)L.push([t.created,t.promise?'从你发出的邮件里记下来':'你手动添加']);else{const f=(t.msgs||[]).slice(-1)[0];if(f)L.push([f.time,`从${shortName(f.sender)}的邮件里识别出来`])}
  (t.log||[]).forEach(x=>L.push([x.time,x.text]));if(t.snooze_until)L.push(['',`推迟到 ${fmtTime(t.snooze_until)}`]);(t.handled||[]).forEach(h=>L.push([h.time,h.label+((h.groups||[]).length?' '+h.groups.join('、'):'')]));
  return L.map(([tm,x])=>`${tm?fmtTime(tm)+'　':''}${esc(x)}`).join('<br>')||'—'}
function tdPlanHtml(t){const pl=TD.plans[t.id];const busy=TD.planBusy[t.id];
  if(!pl)return `<div class="plan"><div class="ph">${ic('spark')}AI 建议这样做</div><div class="step"><div class="spinner sm"></div><div class="t" style="color:var(--sub)">正在想……</div></div></div>`;
  const steps=pl.steps.map((s,i)=>`<div class="step ${s.who==='me'?'me':''}">${pl.steps.length>1?`<span class="n">${i+1}</span>`:''}<div class="t">${esc(s.text)}${s.who==='me'||s.note?`<small>${s.who==='me'?'要你自己做':''}${s.who==='me'&&s.note?' · ':''}${esc(s.note||'')}</small>`:''}</div>
    ${s.action&&s.action!=='none'&&s.who!=='me'?`<button class="btn sm ${i===0||s.action===pl.primary.action?'soft':''}" onclick="tdAct(${jsArg(t.id)},${jsArg(s.action)},${jsArg(s.query||'')})">${esc(s.label||STEP_LBL[s.action]||'去做')}</button>`:''}</div>`).join('');
  const rel=(pl.related||[]).length?`<div class="rel"><div class="sh">可能用得上的邮件</div>${pl.related.map(m=>`<div class="thr"><span class="fi">${ic('mail')}</span><div class="bd"><div>${esc(m.subject)}</div><small>${esc(m.sender)} · ${fmtTime(m.time)}${(m.attachments||[]).length?' · '+esc(m.attachments.map(a=>midCut(a,18)).join('、')):''}</small></div><span class="lnk" onclick="openWork(${jsArg(m.id)},'reply')">打开</span></div>`).join('')}</div>`:'';
  return `<div class="plan"><div class="ph">${ic('spark')}AI 建议这样做${pl.source!=='ai'?'<small>（按规则）</small>':''}<span class="sp"></span>
    ${busy?'<span class="x">AI 正在想…</span>':pl.ai_ready?`<span class="x lnk" onclick="tdLoadPlan(${jsArg(t.id)},true,${pl.source==='ai'})">${pl.source==='ai'?'换个思路':'让 AI 细想'}</span>`:''}
</div>${steps}${rel}</div>`}
const STEP_LBL={reply:'起草回复',reply_all:'回复全部',forward:'起草转发',split:'拆分分发',compose:'写邮件',search:'找邮件',done:'标为完成',open_mail:'看原邮件'};
async function tdLoadPlan(id,ai,force){TD.planBusy[id]=!!ai;if(ai)tdDrawDetail();
  const r=await post('/api/plan',{kind:'todo',id,ai:!!ai,force:!!force});TD.planBusy[id]=false;
  if(r.ok){TD.plans[id]=r.result;if(r.result.error&&ai)toast('AI 没想出来：'+r.result.error,5000)}else if(!TD.plans[id])TD.plans[id]={hint:'',primary:{},steps:[],related:[]};
  if(view==='todos'&&TD.sel===id)tdDrawDetail();
  if(ai&&r.ok&&r.result.source==='ai')tdPatchHint(id,r.result);
  if(!ai&&r.ok&&r.result.ai_ready&&r.result.source!=='ai'&&!TD.planBusy[id])tdLoadPlan(id,true,false)}
// AI 想好以后只改那一行的灰字提示和按钮，不整页重画（不打断你正在输入的东西）
function tdPatchHint(id,p){const t=findTodoAny(id);if(t){t.hint=p.hint;t.hint_action=p.primary;t.hint_src='ai'}
  const row=document.querySelector(`.tdl .tr[data-id="${CSS.escape(id)}"]`);if(!row||!t||t.dupe)return;
  const a=row.querySelector('.ai span');if(a)a.textContent=p.hint;
  const b=row.querySelector('.ra .btn.soft');if(b&&p.primary&&p.primary.label){b.innerHTML=(p.primary.action==='done'?ic('check'):ic('spark'))+esc(p.primary.label);b.setAttribute('onclick',`event.stopPropagation();tdAct(${jsArg(id)},${jsArg(p.primary.action)})`)}}
async function tdAct(id,act,query){const t=findTodoAny(id)||tdCur();if(!t)return;const mid=t.forward_msg||t.msg_id;
  const hasMail=!!(t.msgs||[]).length;
  if(act==='done'){await post('/api/todo',{id,status:'done'});toast('已完成：'+t.title);DONE=null;return load()}
  if(act==='split'&&hasMail)return openWork(mid,'split');
  if(['reply','reply_all','forward','open_mail','split'].includes(act)&&hasMail)return openWork(t.msg_id,act==='open_mail'||act==='split'?'reply':act);
  if(act==='search'){const v=query||t.title.replace(/^(转达|转发|待审批)[:：-]?/,'').slice(0,12);omFind(v);return}
  // 没有邮件的（手动添加）：写一封新邮件，主题先用待办标题
  await openNewMail();if(NM&&!NM.subject&&!NM.body){NM.subject=t.title.replace(/^(转达|转发|待审批)[:：-]?/,'');renderNewMail()}}
async function tdSave(id,fields,old,nv){const k=Object.keys(fields)[0];if(old!==undefined&&(nv!==undefined?nv:fields[k])===old)return;if(k==='title'&&!fields.title)return render();
  const r=await post('/api/todo/manual/update',{id,fields});if(!r.ok)return toast('保存失败：'+(r.error||''),5000);toast('已保存',1200);delete TD.plans[id];load()}
function tdDateAt(k){const d=new Date();if(k==='tomorrow')d.setDate(d.getDate()+1);if(k==='fri'){const w=d.getDay();d.setDate(d.getDate()+((5-w+7)%7||(w===5?0:7)))}return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`}
function tdQuickDue(id,k){tdSetDue(id,tdDateAt(k))}
function tdSetDue(id,v){const t=findTodoAny(id)||tdCur();const hm=(t&&t.raw_deadline||'').slice(11,16)||'18:00';tdSave(id,{deadline:v?`${v}T${hm}`:null})}
function tdSetRepeat(id,v){const t=findTodoAny(id)||tdCur();const dl=t&&t.raw_deadline?new Date(t.raw_deadline):new Date();
  const r=!v?null:v==='weekly'?{type:v,day:(dl.getDay()+6)%7}:v==='monthly'?{type:v,day:dl.getDate()}:{type:v};tdSave(id,{repeat:r})}
function tdTeam(id,p){const t=findTodoAny(id)||tdCur();const provs=D.groups||[];const tagT=(t.tags||[]).filter(x=>provs.includes(x));
  let on=tagT.length?tagT:[...(t.teams||[])];on=on.includes(p)?on.filter(x=>x!==p):[...on,p];
  tdSave(id,{tags:[...(t.tags||[]).filter(x=>!provs.includes(x)),...on]})}
async function tdMerge(id){const t=findTodoAny(id)||tdCur();if(!t||!t.dupe)return;const o=findTodoAny(t.dupe.id);
  // 留下来电邮件的那条（能直接回复、有原文），手动添加的备注并进去
  const keep=t.manual&&o&&!o.manual?o:(!t.manual?t:o||t),drop=keep===t?(o||{id:t.dupe.id}):t;
  if(!await uiConfirm(`把「${drop.title||t.dupe.title}」并进「${keep.title}」？\n备注、相关邮件会合到一起，被并掉的那条标为完成。`,{ok:'合并'}))return;
  const r=await post('/api/todo/merge',{keep:keep.id,drop:drop.id});if(!r.ok)return toast('合并失败：'+(r.error||''),5000);TD.sel=keep.id;toast('已合并');DONE=null;load()}
async function tdNotDupe(a,b){await post('/api/todo/not_dupe',{a,b});toast('好的，不再提示');load()}
async function tdNothing(id){const r=await post('/api/todo/bulk',{ids:[id]});if(!r.ok)return toast(r.error,6000);toastUndo('已标为不需要处理',r.undo,8000);DONE=null;load()}
/* ---------- 跟进：谁回了、谁没回、一键催办、合并交回的表 ----------
   只有一份数据 WT。改了任何一件都走 waitDo：存好、重新读、把正在显示它的地方（首页 / 待办页 / 联系人页）一起更新，列表不清空所以页面不会跳 */
let WT=null,WT_T=0,WT_ALL=false,WT_BUSY=false,WT_BAD=false;
const waitsOpen=()=>(WT||[]).filter(w=>w.status==='open'&&w.waiting>0);
function waitsFresh(){if(!WT_BUSY&&Date.now()-WT_T>60000)setTimeout(waitsView,0)}
async function waitsView(){WT_BUSY=true;const r=await getJ('/api/waits'+(WT_ALL?'?closed=1':''));WT_BUSY=false;WT_T=Date.now();WT_BAD=!r;if(r)WT=r.result||[];
  if(view==='home'){const el=document.querySelector('#v-home .fucard');if(el){el.outerHTML=waitsCard();homeFit()}}
  else if(view==='todos'&&TD.status==='waits')render();
  else if(view==='contacts'&&CT&&CT.team)renderTeam()}
async function waitDo(p,b,msg,undo){const r=await post('/api/wait/'+p,b);if(!r.ok)return toast('没有成功：'+(r.error),5000);
  await waitsView();load();if(msg)undo?toastGo(msg,undo,6000,'撤销'):toast(msg)}
function waitOpenMail(id){const w=(WT||[]).find(x=>x.msg_id===id);if(!w||w.kind==='new')return;w.kind==='sent'?openMsg(w.sent_id):openWork(w.msg_id,'reply')}
/* 待办页「跟进」这一栏的内容 */
function waitsBody(){waitsFresh();if(!WT)return WT_BAD?emptyBox(OFFLINE):'<div class="wbwait"><div class="spinner"></div>正在读取……</div>';
  const fmtD=s=>s?`${+s.slice(5,7)}月${+s.slice(8,10)}日`:'';
  const card=w=>{const left=w.waiting;const files=w.people.filter(p=>p.replied_at&&p.files.some(f=>/\.(xlsx|xlsm|xls|et|csv)$/i.test(f))).length;
    const done=!w.left,mg=w.merged,look=mg?[...mg.warnings,...(mg.notes||[])]:[];
    return `<div class="wrow ${w.status!=='open'?'closed':''}">
      <div class="wr-top"><span class="wr-ring ${done?'ok':''}" title="${w.total-w.left}/${w.total} ${w.need?'已交':'已回复'}">${w.total-w.left}/${w.total}</span>
        <div style="min-width:0;flex:1"><div class="wr-t" onclick="waitOpenMail(${jsArg(w.msg_id)})" title="${w.kind==='sent'?'你从 Outlook 发出的邮件，点击在 Outlook 打开':'打开原邮件'}">${esc(w.subject)}</div>
          <div class="wr-m">${fmtTime(w.created)} 发出 · <label class="wr-dl ${w.overdue?'over':''}" title="点击修改截止日期">截止 ${w.deadline?fmtD(w.deadline):'未设'}<input type="date" value="${(w.deadline||'').slice(0,10)}" onchange="waitDl(${jsArg(w.msg_id)},this.value)"></label>${w.overdue?' · <span style="color:var(--redInk)">已过截止</span>':''}${w.unsent?` · <span style="color:var(--orangeInk)">${w.unsent} 封草稿还没发出</span>`:''}${w.reason?` · ${esc(w.reason)}`:''}</div></div>
        <div class="wr-a">${w.status!=='open'?`<button class="btn sm ghost" onclick="waitStatus(${jsArg(w.msg_id)},'open')">恢复追踪</button>`:`
          ${left?`<button class="btn sm" onclick="waitRemind(${jsArg(w.msg_id)},this)">${ic('pen')}催${left>1?` ${left} 人`:'一下'}</button>`:''}
          ${files&&!mg?`<button class="btn sm" onclick="waitMerge(${jsArg(w.msg_id)},this)" ${w.collect&&left?'title="收齐了会自动合并；现在也可以先把已经交的合起来"':''}>${ic('list')}${w.collect&&left?`先合并已交的 ${files} 份`:'合并交回的表'}</button>`:''}
          ${mg?`<button class="btn sm pri" onclick="waitOpen(${jsArg(w.msg_id)})">${ic('open')}打开总表</button><button class="btn sm" onclick="waitPass(${jsArg(w.msg_id)},this)">${ic('send')}发出去</button>`:''}
          <button class="btn sm ghost" title="${done?'办完了，从这里收起来':'不需要等这件事的回复'}" onclick="waitStatus(${jsArg(w.msg_id)},${done?"'closed'":"'ignored'"})">${done?'办完了':'忽略'}</button>`}</div></div>
      <div class="wr-ps">${w.people.map(p=>`<span class="wpc ${p.replied_at||p.covered?'ok':(p.ignored?'ign':p.bounced?'bad':(p.sent?'':'unsent'))}" title="${esc(p.email)}${p.replied_at?' · '+fmtTime(p.replied_at)+' 回复'+(p.by?'（'+p.by+'）':'')+(p.files.length?'，附件：'+p.files.join('、'):''):(p.covered?' · 这一份别人已经交了':p.ignored?' · 不用等他':p.bounced?' · 邮件没有送到，检查一下邮箱':p.said_at?' · '+fmtTime(p.said_at)+' 回了信，还没交表':(p.sent?(p.reminded_at?' · 已催办 '+fmtTime(p.reminded_at):' · 未回复'):' · 草稿还没发出'))}"
          ${(p.replied_at||p.said_msg)&&!/^hand/.test(p.reply_msg||'')?`onclick="openWork(${jsArg(p.reply_msg||p.said_msg||'')},'reply')"`:''}>${p.replied_at||p.covered?ic('check'):''}${p.label?`<b>${esc(p.label)}</b>`:''}${esc(p.name||'')}${p.files.length?ic('clip'):''}${p.replied_at&&p.by&&p.by!=='你传的'?`<em>${esc(p.by)}代交</em>`:p.times>1?`<em>交了 ${p.times} 次</em>`:p.replied_at||p.covered||p.ignored?'':p.bounced?'<em>没送到</em>':p.said_at?'<em>回了信，没交表</em>':''}
          ${!p.replied_at&&!p.covered&&w.status==='open'?`<span class="wpc-a">${p.ignored?`<i onclick="waitIgnore(${jsArg(w.msg_id)},${jsArg(p.email)},false)">恢复</i>`:`<i title="对方电话或当面回复了" onclick="event.stopPropagation();waitMark(${jsArg(w.msg_id)},${jsArg(p.email)},true)">${w.need?'不用交了':'已回复'}</i>${w.collect?`<i title="他用微信或当面给了你表，替他传上来" onclick="event.stopPropagation();waitHand(${jsArg(w.msg_id)},${jsArg(p.email)})">替他交</i>`:''}<i onclick="waitIgnore(${jsArg(w.msg_id)},${jsArg(p.email)},true)">不用等</i>`}</span>`:''}</span>`).join('')}</div>
      ${mg?`<div class="wr-note">${mg.way==='fill'?`已填回总表：${mg.got.length} 份，${mg.filled} 格${mg.added?`，新加 ${mg.added} 行`:''}`:`已合并 ${mg.got.length} 份`} · ${fmtTime(mg.time)}${mg.missing.length?` · <b>还缺 ${esc(mg.missing.join('、'))}</b>`:''} · <a class="lnk" onclick="waitMerge(${jsArg(w.msg_id)},this)">重新合并</a>
        ${look.length?`<details ${look.length<4?'open':''}><summary>有 ${look.length} 处要你看一眼</summary>${look.map(t=>`<div>${esc(t)}</div>`).join('')}</details>`:''}</div>`:w.merge_err?`<div class="wr-note" style="color:var(--redInk)">没有自动合成：${esc(w.merge_err)}</div>`:w.collect&&left?`<div class="wr-note">收齐了会自动${w.need?'填回总表':'合并'}，并提醒你</div>`:''}
    </div>`};
  return `<div class="tipline wr-tip"><span>你发出的邮件里要求对方回复的，会自动出现在这里</span><button class="btn sm" onclick="waitNew()">${ic('list')}发表格让大家填</button><label><input type="checkbox" ${WT_ALL?'checked':''} onchange="WT_ALL=this.checked;waitsView()">显示已忽略的</label></div>
    <div class="pb" style="padding-top:0">${WT.length?WT.map(card).join(''):emptyBox('没有在等回复的事')}</div>`}
function waitIgnore(id,email,on){return waitDo('ignore_person',{msg_id:id,email,on})}
function waitDl(id,v){return waitDo('deadline',{msg_id:id,deadline:v?v+'T18:00:00':null})}
function waitMark(id,email,on){return waitDo('mark',{msg_id:id,email,replied:on})}
function waitStatus(id,s){return s==='ignored'?waitDo('status',{msg_id:id,status:s},'已忽略，不再提醒这件事',()=>waitStatus(id,'open')):s==='closed'?waitDo('status',{msg_id:id,status:s},'已收起来，在「显示已忽略的」里还能找到',()=>waitStatus(id,'open')):waitDo('status',{msg_id:id,status:s},'已恢复')}
async function waitRemind(id,b){b.disabled=true;const r=await post('/api/wait/remind',{msg_id:id});b.disabled=false;
  if(!r.ok)return toast('失败：'+r.error,6000);
  // 先在「写邮件」里打开，看过、改过再存草稿或发送；没写完的那封邮件会先问一下
  await openNewMail();
  if(NM&&(NM.subject||NM.body||NM.to.length)&&!NM.remind_of&&!await uiConfirm('「写邮件」里还有一封没写完的邮件，换成这封催办吗？（没写完的那封会被清掉）',{ok:'换成催办'})){return}
  NM=Object.assign(nmBlank(),{to:r.result.to,subject:r.result.subject,body:r.result.body,track:false,remind_of:id,
    hist:[{role:'assistant',content:`已按还没回复的 ${r.result.to.length} 个人写好催办，你看一下：可以直接改，或者告诉我怎么改（比如「语气客气一点」「加上截止时间周三」）。确认后点「放进草稿箱」或「发送」。`}]});
  nmSaveSoon();renderNewMail()}
async function waitMerge(id,b){b.disabled=true;b.textContent='正在合并……';const r=await post('/api/wait/merge',{msg_id:id});b.disabled=false;
  if(!r.ok)return toast('合并失败：'+r.error,7000);toast(`已合并 ${r.result.got.length} 份${r.result.missing.length?'，还缺 '+r.result.missing.join('、'):''}`,5000);waitsView()}
/* 对方在微信或当面给的表，替他传上来 */
function waitHand(id,email){const i=document.createElement('input');i.type='file';i.accept='.xlsx,.xlsm,.xls,.et,.csv';i.onchange=async()=>{const f=i.files[0];if(!f)return;const data=await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(fr.result);fr.readAsDataURL(f)});
  waitDo('hand',{msg_id:id,email,name:f.name,data},'已算他交了')};i.click()}
/* 拆一张总表发给大家填 */
async function waitNew(){await openNewMail();if(!NM)return;if(NM.subject||NM.body||NM.to.length||(NM.pieces||[]).length)return nmMode('each');nmMode('each');NM.track=true;NM.body='{称呼}，你好：\n附件里是你负责的部分，请填好空着的格子，直接回复这封邮件把表带上。\n谢谢！';renderNewMail();nmSaveSoon()}
/* 合并好的总表当附件写一封：是别人发来的总表，就默认回给他 */
async function waitPass(id,b){b.disabled=true;const r=await post('/api/wait/file',{msg_id:id});b.disabled=false;if(!r.ok)return toast(r.error,5000);await openNewMail();
  if(NM&&(NM.subject||NM.body||NM.to.length||NM.files.length)&&!await uiConfirm('「写邮件」里还有一封没写完的邮件，换成这封吗？（没写完的那封会被清掉）',{ok:'换成这封'}))return;
  const x=r.result;NM=Object.assign(nmBlank(),{to:x.to,subject:x.subject+'（汇总）',body:(x.to.map(e=>nameOf(e)).filter(Boolean).join('、')||'各位')+'，你好：\n《'+x.subject+'》各方已经填好，汇总见附件，请查收。\n谢谢！',files:[x.file],track:false});nmSaveSoon();renderNewMail()}
async function waitOpen(id){const r=await post('/api/wait/open',{msg_id:id});if(!r.ok)toast(r.error)}

/* ---------- 写邮件：一句话让 AI 起草；一封发给所有人，或每人 / 每组一封（总表可以按对象拆开） ---------- */
let NM=null,NMT=null,nmSaveH=null;
function nmBlank(){return {mode:'one',to:[],cc:[],targets:[],pieces:[],subject:'',body:'',files:[],split_file:null,split:null,track:undefined,deadline:null,leader_cc:false,hist:[],busy:false,saved:null}}
/* 每一封写到一半的都单独存着：平时写的一封，定期进展的每一期各一封 */
const nmKey=()=>NM&&NM.regular?'new:reg:'+NM.regular.run:'new:draft';
function nmFlush(drop){clearTimeout(nmSaveH);if(NM&&(drop||!NM.saved))post('/api/edit/put',{key:nmKey(),data:drop?null:nmSnap()})}
/* stay：就要回到这一封。不写就是平时写的那封，正在改的定期进展先存好收起来 */
async function openNewMail(stay){await loadDir();await loadPeople();if(NM&&NM.saved&&view!=='compose'&&NM!==stay)NM=null;if(NM&&NM.regular&&NM!==stay){nmFlush();NM=null}
  if(!NMT){const r=await getJ('/api/newmail/targets');if(!r)return toast(OFFLINE);NMT=r.result||[]}
  if(!NM){NM=nmBlank();const e=await post('/api/edit/get',{key:'new:draft'});const d=e.ok&&e.result&&e.result.data;
    if(d&&e.result.saved_as){post('/api/edit/put',{key:'new:draft',data:null});toast(`上一封《${d.subject}》${fmtTime(e.result.saved_as)} 已存进草稿箱，这里给你开一封新的`,5000)}
    else if(d&&(d.subject||d.body||[d.to,d.cc,d.targets,d.files,d.pieces,d.hist].some(x=>(x||[]).length))){Object.assign(NM,d,{busy:false,aiBusy:false,hist:histFix(d.hist)});NM.restored=e.result.time}}
  if(view!=='compose'){NAV.push(view);try{history.pushState({v:'compose'},'')}catch(e){}}
  view='compose';render();toTop()}
function nmSnap(){const {busy,aiBusy,saved,restored,...d}=NM;return d}
function nmSaveSoon(){clearTimeout(nmSaveH);nmSaveH=setTimeout(()=>nmFlush(),600)}
function nmSync(){if(!NM||!$('#nm_body'))return;NM.subject=$('#nm_subj').value;NM.body=$('#nm_body').value}
function nmNext(){nmFlush(true);NM=nmBlank();renderNewMail();toTop()}
async function nmReset(){if(!await uiConfirm('清空这封邮件，重新写？'))return;nmFlush(true);NM=nmBlank();renderNewMail()}
function nmTrack(){return NM.track??autoTrack(NM.body)}
const nmJob=nm=>{aiStart('nm',nm.subject||'新邮件',()=>openNewMail(nm===NM?nm:undefined));return ok=>aiEnd('nm',ok!==false,NM!==nm||view==='compose')};
function renderNewMail(){if(view==='compose')aiSeen('nm');if(!NM)return view==='compose'?openNewMail():undefined;keepAsk(drawNewMail)}
function drawNewMail(){const box=$('#v-compose');const each=NM.mode==='each';
  const groups=NMT.filter(t=>t.kind==='group'),people=NMT.filter(t=>t.kind==='person');
  const chat=NM.hist.map(h=>`<div class="bub ${h.role==='user'?'me':'ai'}">${esc(h.content)}${bubFiles(h)}${bubRefs(h)}</div>`+ruleBtn(h)).join('')+(NM.busy?'<div class="bub ai typing"><i></i><i></i><i></i></div>':'');
  const quick=NM.regular?['精简一些，突出重点','把要大家配合的事放到最前面','语气正式一点']:['给各分组的对接人发通知，周五前反馈数据','改成每个分组单独一封','语气正式一点','再抄送各分组设好的抄送人'];
  const sp=NM.split||{};
  const fileRow=f=>`<span class="nmf">${ic('clip')}${esc(f.name)}<em>${(f.size/1024/1024).toFixed(f.size>1048576?1:2)} MB</em>
      <b onclick="nmRmFile(${jsArg(f.id)})" title="移除">×</b></span>`;
  box.innerHTML=`<div class="nmw">
   <div class="wbcol nm-ai"><div class="wbai-h">${ic('spark')}AI 助理<span class="sp"></span>${NM.hist.length?'<a class="lnk" onclick="NM.hist=[];renderNewMail();nmSaveSoon()">清空对话</a>':''}</div>
     <div class="wbai-c" id="nm_chat">${chat||'<div class="wbai-tip">说一句话，比如「给华东组、华南组的对接人发通知，周五前把预算表填好回传」，收件人、主题、正文会自动填好。<br>有材料就点左下角的回形针加附件（表格、PDF、Word、截图），AI 会读里面的内容来写</div>'}</div>
     <div class="quick" style="padding:0 12px 8px;flex-wrap:wrap">${quick.map((q,k)=>`<span onclick="nmAsk(${jsArg(q)})">${esc(q)}</span>`).join('')}</div>
     ${(()=>{const fs=nmNew();return fs.length?`<div class="afl" style="padding:8px 12px 10px">${fs.map(f=>`<span class="afc" title="${esc(f.name)}：AI 会读里面的内容来写">${ic(/\.(png|jpe?g|heic|gif|webp)$/i.test(f.name)?'image':'clip')}<span>${esc(f.name)}</span><b onclick="nmRmFile(${jsArg(f.id)})" title="移除">×</b></span>`).join('')}</div>`:''})()}
     <div class="din" style="padding:10px 12px 12px"><label class="btn ghost attb" style="cursor:pointer" title="添加附件给 AI 看：表格、PDF、Word、截图都行（也可以把文件拖到右边，或直接粘贴）。附件也会随邮件一起发出">${ic('clip')}<input type="file" multiple style="display:none" onchange="nmUpload(this)"></label><textarea id="nm_ask" placeholder="${D.ai_enabled?'说说要发给谁、写什么，回车发送':'AI 模式未开启，可以直接在右边手动写'}" ${D.ai_enabled?'':'disabled'} onkeydown="if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();nmAsk()}"></textarea><button class="btn pri" onclick="nmAsk()" ${D.ai_enabled&&!NM.busy?'':'disabled'}>发送</button></div></div>
   <div class="wbcol nm-ed"><div class="wtabs"><span class="wtab ${!each?'on':''}" onclick="nmMode('one')" title="一封邮件发给所有收件人">群发</span><span class="wtab ${each?'on':''}" onclick="nmMode('each')" title="每个对象单独一封，表格按对象拆开，只带自己那份">${ic('send','i" style="width:14px;height:14px')}拆分分发</span><span class="sp"></span>
       ${NM.restored?`<span class="wrs">已恢复 ${fmtTime(NM.restored)} 的草稿 · </span>`:''}${NM.regular?'<a class="lnk wrs" onclick="rgReset()">恢复成刚写好的</a>':'<a class="lnk wrs" onclick="nmReset()">清空重写</a>'}</div>
     <div class="wbody">${NM.regular?rgBar(NM.regular):''}
      ${boxes().length?`<div class="f"><label for="nm_box">发件邮箱</label><select class="sel" id="nm_box" onchange="NM.box=this.value;NM.saved=null;nmSaveSoon()">${boxes().filter(b=>b.on).map(b=>`<option value="${b.key}" ${b.key===NM.box||!boxBy(NM.box)&&b.main?'selected':''}>${esc(b.account)}</option>`).join('')}</select></div>`:''}
      ${each?nmEachHtml():`${whoBox(NM)}<div class="f"><label>收件人</label>${rcpHtml('nm_to')}
          ${groups.length?`<div class="tchs" style="margin-top:6px"><span class="tch-h">按分组添加</span>${groups.map(t=>`<span class="tch" onclick="nmAddGroup(${jsArg(t.name)})" title="${esc((t.names||[]).join('、'))}">+ ${esc(t.name)}</span>`).join('')}</div>`:''}</div>
        <div class="f"><label>抄送</label>${rcpHtml('nm_cc')}<span id="nm_ldr">${leaderBtnHtml(leadersFor(NM.to,[...NM.to,...NM.cc]),'nmAddLeadersOne()')}</span></div>`}
      ${each?'':`      <div class="f"><label>主题</label><input id="nm_subj" value="${esc(NM.subject)}" placeholder="主题"></div>
      <div class="f"><label style="display:flex;align-items:center;gap:8px">附件<span class="sp"></span><span style="color:var(--sub);font-size:12px;font-weight:400">也可以把文件拖进来或直接粘贴</span><label class="btn sm" style="cursor:pointer">${ic('clip')}添加附件<input type="file" multiple style="display:none" onchange="nmUpload(this)"></label></label>
        <div class="nmfs">${NM.files.filter(f=>f.id!==NM.split_file).length?NM.files.filter(f=>f.id!==NM.split_file).map(fileRow).join(''):'<span style="color:var(--sub);font-size:12px">没有附件</span>'}</div></div>
      <div class="f"><label style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">正文${each?'<span style="color:var(--sub);font-weight:400">（{称呼} 会换成每个对象的姓名）</span>':''}<span class="sp"></span>
        ${tplPick('nmTpl')}</label>
        <div id="nm_body"></div></div>
`}
      <div class="f" style="display:flex;gap:18px;align-items:center;flex-wrap:wrap"><label style="display:flex;gap:6px;align-items:center;margin:0;color:var(--ink2)"><input type="checkbox" ${nmTrack()?'checked':''} onchange="NM.track=this.checked;nmSaveSoon();renderNewMail()">${each&&NM.split_file?'要他们填好交回：谁交了自动打勾，收齐自动填回总表':'追踪对方回复'}${NM.track===undefined&&nmTrack()?'<span style="color:var(--sub);font-size:12px">（正文要求对方回复，已自动勾上）</span>':''}</label>
        ${nmTrack()?`<label style="display:flex;gap:6px;align-items:center;margin:0;color:var(--ink2)">截止 <input type="date" value="${(NM.deadline||'').slice(0,10)}" onchange="NM.deadline=this.value?this.value+'T18:00':null;nmSaveSoon()" style="width:auto;height:30px"></label>`:''}</div>
      ${NM.saved?`<div class="note ok" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><span>已存入草稿箱 ${NM.saved.length} 封：${esc(NM.saved.map(x=>x.target||x.to.map(e=>nameOf(e)||e).join('、')).join('；'))}</span><span class="sp"></span>${D.allow_send?`<button class="btn sm pri" onclick="nmSend()">${ic('send')}发送…</button>`:''}<button class="btn sm" onclick="nmNext()">${ic('pen')}写下一封</button><span style="flex-basis:100%;color:var(--sub);font-size:12px">${D.allow_send?'不急着发的话，以后':''}在「邮件 → 草稿箱」或 Outlook 里都能找到它</span></div>${NM.saved.filter(x=>x.lost_say).slice(0,3).map(x=>`<div class="warn">${esc(x.lost_say)}。请回到那封邮件，点「转发」再发，附件和表格会原样带上</div>`).join('')}`:''}
     </div>
     <div class="wf">${each?'<span class="fn">每份一封，只带自己的数据</span>':''}<span class="sp"></span><button class="btn ${D.allow_send?'':'pri'}" onclick="nmSave()">${ic('mail')}${each?`生成 ${(NM.pieces||[]).filter(p=>p.on!==false).length} 封草稿`:(NM.saved?'更新草稿箱':'放进草稿箱')}</button>${D.allow_send?`<button class="btn pri" onclick="nmSend()" title="发出前会再让你确认一次">${ic('send')}发送邮件…</button>`:''}</div>
   </div></div>`;
  RCP.nm_to={get:()=>NM.to,set:l=>{NM.to=l},changed:()=>{NM.saved=null;nmSaveSoon();nmUpdLdr()},ph:'输入姓名或邮箱搜索'};
  RCP.nm_cc={get:()=>NM.cc,set:l=>{NM.cc=l},changed:()=>{NM.saved=null;nmSaveSoon();nmUpdLdr()},ph:'可空'};
  (NM.pieces||[]).forEach((p,i)=>{RCP['nmp'+i]={get:()=>p.to,set:l=>{p.to=l},changed:()=>{NM.saved=null;nmSaveSoon();renderNewMail()},ph:'输入姓名或邮箱'};
    RCP['nmc'+i]={get:()=>p.cc||[],set:l=>{p.cc=l},changed:()=>{NM.saved=null;nmSaveSoon()},ph:'可空'}});
  mountRecips(box);mountRich('nm_body',NM.body,{look:NM.look});{const p=(NM.pieces||[])[NM.pi];if(p)mountRich('nmp_body',nmPB(p),{look:NM.look,min:200})}const ch=$('#nm_chat');if(ch)ch.scrollTop=ch.scrollHeight;
  box.oninput=e=>{if(e.target.id==='nmp_body'){const x=NM.pieces[NM.pi];x.body=e.target.value;x.edited=true;NM.saved=null;nmSaveSoon()}if(e.target.id==='nm_body'||e.target.id==='nm_subj'){nmSync();NM.saved=null;nmSaveSoon()}}}
function nmMode(m){nmSync();NM.mode=m;NM.pieces=NM.pieces||[];
  if(m==='each'&&!NM.pieces.length){const g=NMT.filter(t=>t.kind==='group'&&t.to.length&&t.to.every(e=>NM.to.includes(e)));const covered=new Set(g.flatMap(t=>t.to));
    NM.pieces=[...g.map(t=>nmPieceFromTarget(t.name)),...NM.to.filter(e=>!covered.has(e)).map(e=>{const p=NMT.find(x=>x.kind==='person'&&x.to.includes(e));return p?nmPieceFromTarget(p.name):Object.assign(nmPieceFromTarget(nameOf(e)||e),{to:[e]})})]}
  if(m==='each'&&NM.body&&!NM.body.includes('{称呼}'))NM.body=NM.body.replace(/^[^\n]{0,30}你好[：:，,]?/,'{称呼}，你好：');NM.saved=null;renderNewMail();nmSaveSoon()}
function nmAddGroup(n){const t=NMT.find(x=>x.name===n);if(!t||!t.to.length)return toast(`「${n}」还没有收件人，先到联系人里设置`);nmSync();
  t.to.forEach(e=>{if(!NM.to.includes(e))NM.to.push(e)});NM.saved=null;renderNewMail();nmSaveSoon()}
function nmTpl(i){const t=(D.templates||[])[i];if(!t)return;nmSync();const call=NM.mode==='each'?'{称呼}':(NM.to.map(e=>nameOf(e)).filter(Boolean).join('、')||'各位');
  NM.body=t.text.replace(/\{称呼\}/g,call)+(NM.body?'\n\n'+NM.body:'');renderNewMail();nmSaveSoon()}
/* 拆分分发：先放表（可选）、选按哪一列拆，每个值一份；也可以手动添加分组 / 个人 / 自定义的份 */
/* 花括号换成这一份自己的：{称呼} 是人名，{拆分的那一列} 是这份的名字 */
function nmTok(t,p){const h=((NM.split||{}).headers||[]).find(h=>h.col==NM.split.col);return String(t||'').replace(/\{称呼\}/g,(p.names||[]).join('、')||p.name).replace(/\{([^{}\n]{1,20})\}/g,(m,k)=>h&&h.name===k||/^(名称|份名|对象|分组|部门)$/.test(k)?p.name:m)}
const nmFill=p=>nmTok(NM.body,p),nmPS=p=>p.subject!=null?p.subject:nmTok(NM.subject,p);
function nmPB(p){return p.body!=null?p.body:nmFill(p)}
function nmEachHtml(){const sp=NM.split||{},ps=NM.pieces||[];const f=NM.files.find(x=>x.id===NM.split_file);
  if(NM.pi==null||NM.pi>=ps.length)NM.pi=0;const p=ps[NM.pi];
  const common=NM.files.filter(x=>x.id!==NM.split_file);
  const bar=`<div class="tbar">
      ${f?`<span class="tb">${ic('list')}${esc(f.name)}<b style="cursor:pointer;margin-left:4px" onclick="nmRmFile(${jsArg(f.id)})" title="移除这张表">×</b></span>
        ${(sp.sheets||[]).length>1?`<select class="sel tbsel" onchange="nmAnalyze(this.value)">${sp.sheets.map(x=>`<option ${x.sheet===sp.sheet?'selected':''}>${esc(x.sheet)}</option>`).join('')}</select>`:''}
        <span class="tb plain">按</span><select class="sel tbsel" onchange="nmAnalyze(${jsArg(sp.sheet||'')},this.value)">${(sp.headers||[]).map(h=>`<option value="${h.col}" ${h.col==sp.col?'selected':''}>${esc(h.name)}</option>`).join('')}</select><span class="tb plain">拆</span>`
       :`<label class="tb" style="cursor:pointer">${ic('list')}上传要拆分的表<input type="file" accept=".xlsx,.xlsm,.xls,.et,.csv" style="display:none" onchange="nmUpload(this,true)"></label>`}
      <span class="sp"></span>
      <button class="btn sm" onclick="nmAddMenu(this)">+ 添加一份</button></div>
    ${(sp.notes||[]).length?`<div class="note" style="margin-top:8px">${sp.notes.slice(0,3).map(esc).join('<br>')}</div>`:''}${nmAlso(sp)}${whoBox(NM)}`;
  if(!ps.length)return bar+`<div class="empty" style="margin-top:14px">上传表格后，按所选的列自动列出每一份；也可以点「+ 添加一份」，手动添加分组、联系人里的人或任意名称。</div>`;
  const chips=`<div class="tgts">${ps.map((x,i)=>`<div class="tgt ${i===NM.pi?'on':''} ${x.on===false?'skip':''}" onclick="nmSync();NM.pi=${i};renderNewMail()" title="${esc((x.values||[x.name]).join('、'))}">
      <input type="checkbox" ${x.on!==false?'checked':''} onclick="event.stopPropagation();NM.pieces[${i}].on=this.checked;NM.saved=null;renderNewMail();nmSaveSoon()">
      <b>${esc(x.name)}</b><span>${!x.to.length?`<em style="color:var(--orangeInk);font-style:normal">${whoMe(NM,x.name)?'你自己':whoSure(NM,x.name)?'待确认':'没有收件人'}</em>`:(x.rows!=null?x.rows+' 行':(x.names||[]).join('、'))}</span></div>`).join('')}</div>`;
  const lk=nmLeaks(p),gen=nmGeneric(),nOn=ps.filter(x=>x.on!==false).length;
  const form=`
     <div class="f"><label>收件人</label>${rcpHtml('nmp'+NM.pi)}</div>
     <div class="f"><label>抄送</label>${rcpHtml('nmc'+NM.pi)}${(p.leaders||[]).some(e=>!(p.cc||[]).includes(e))?`<button class="btn sm" style="margin-top:6px" onclick="nmAddLeaders()">${ic('book')}+ 抄送：${esc((p.leaders||[]).filter(e=>!(p.cc||[]).includes(e)).map(e=>nameOf(e)||e).join('、'))}</button>`:''}</div>
     <div class="f"><label>主题</label><input id="nmp_subj" value="${esc(nmPS(p))}" placeholder="主题" oninput="NM.pieces[NM.pi].subject=this.value;NM.saved=null;nmSaveSoon()"></div>
     <div class="f"><label style="display:flex;align-items:center;gap:8px">附件<span class="sp"></span><label class="btn sm ghost" style="cursor:pointer">${ic('clip')}添加共同附件<input type="file" multiple style="display:none" onchange="nmUpload(this)"></label></label>
       <div class="files">${f?`<label class="file"><input type="checkbox" checked disabled>${ic('list')}<span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(f.name.replace(/\.(xlsx|xlsm|xls|et|csv)$/i,''))}-${esc(p.name)}.xlsx</span><span class="how">${p.rows!=null?`从总表拆出 ${p.rows} 行，只附这一份`:'只附这一份的数据'}</span>
           <span style="display:flex;gap:4px;margin-left:8px;flex:none"><button class="btn sm" onclick="event.preventDefault();nmPreview()">预览</button></span></label>`:''}
         ${common.map(c=>`<label class="file">${ic('clip')}<span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(c.name)}</span><span class="how">共同附件，每封都带</span><b style="cursor:pointer;color:var(--sub);margin-left:8px" onclick="event.preventDefault();nmRmFile(${jsArg(c.id)})">×</b></label>`).join('')}
         ${!f&&!common.length?'<div style="font-size:12px;color:var(--sub)">没有附件</div>':''}</div></div>
     <div class="f"><label style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">正文<span class="sp"></span>
        ${f&&D.ai_enabled&&nOn>1?`<button class="btn sm soft" onclick="nmAIAll()" ${NM.aiBusy?'disabled':''} title="一次写好所有勾选的，每封只用它自己的数据">${ic('spark')}${NM.aiBusy?'AI 正在写…':`AI 按每份数据写正文（全部 ${nOn} 份）`}</button>`:''}
        <button class="btn sm" onclick="nmAIOne()" ${D.ai_enabled&&f&&!NM.aiBusy?'':'disabled'} title="${f?'按这一份的数据重写正文':'需要先上传要拆分的表'}">${ic('spark')}AI 改写正文</button>
        <button class="btn sm ghost" onclick="nmApplyAll()">套用到全部</button></label>
        <div id="nmp_body"></div>
        ${gen.includes(p)?`<div class="warn" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><span>这份还是通用底稿，没有按${esc(p.name)}自己的数据写${gen.length>1?`（这样的共 ${gen.length} 份：${esc(gen.map(x=>x.name).slice(0,8).join('、'))}${gen.length>8?' 等':''}）`:''}</span><button class="btn sm" onclick="nmAIBodies('',nmGeneric())" ${NM.aiBusy?'disabled':''}>${ic('spark')}${NM.aiBusy?'AI 正在写…':gen.length>1?`一次写好这 ${gen.length} 份`:'按它的数据写'}</button></div>`:''}
        ${lk.length?`<div class="warn">正文里提到了其他份：${lk.map(esc).join('、')}，每一份只能看到自己的信息，请检查</div>`:''}</div>
     <div class="f"><label>每封都抄送</label>${rcpHtml('nm_cc')}</div>`;
  return bar+chips+`<div style="margin-top:14px">${form}</div>`}
function nmLeaks(p){const t=nmPB(p);return (NM.pieces||[]).filter(o=>o!==p&&o.name.length>=2&&t.includes(o.name)).map(o=>o.name)}
function nmUpdLdr(){const el=$('#nm_ldr');if(el&&NM)el.innerHTML=leaderBtnHtml(leadersFor(NM.to,[...NM.to,...NM.cc]),'nmAddLeadersOne()')}
function nmAddLeadersOne(){nmSync();const ls=leadersFor(NM.to,[...NM.to,...NM.cc]);if(!ls.length)return;NM.cc=[...NM.cc,...ls.map(c=>c.email)];NM.saved=null;renderNewMail();nmSaveSoon();toast('已抄送：'+ls.map(c=>c.name).join('、'))}
function nmAddLeaders(){const p=NM.pieces[NM.pi];p.cc=[...new Set([...(p.cc||[]),...(p.leaders||[])])];NM.saved=null;renderNewMail();nmSaveSoon()}
async function nmApplyAll(){const src=NM.pieces[NM.pi];const b=nmPB(src);
  if(NM.split_file&&/\d/.test(b)&&!await uiConfirm(`正文里如果有「${src.name}」自己的数字，也会一起写给其他份。\n想让每封按各自的数据写，请用旁边的「AI 按每份数据写正文」。`,{title:'把这段正文用到全部？',ok:'仍然套用'}))return;const g=(src.names||[]).join('、')||src.name;
  src.body=b;src.edited=true;NM.pieces.forEach(x=>{if(x!==src){x.edited=true;const gx=(x.names||[]).join('、')||x.name;x.body=b.split(g).join(gx).split(src.name).join(x.name)}});
  NM.saved=null;toast('已套用到全部（称呼和名称已自动替换），请逐个检查');renderNewMail();nmSaveSoon()}
/* 还在用通用底稿的份：勾选了、表里有数据、没按自己的数据写过，也没说要每封都一样 */
function nmGeneric(){if(NM.track&&/填(好|写|报|完|一下)|回传|交回|补充完整/.test(NM.body||''))return [];     // 发出去让大家填的，每封写一样的本来就对
  return NM.split_file&&D.ai_enabled&&!NM.uniform?(NM.pieces||[]).filter(p=>p.on!==false&&p.body==null&&p.rows):[]}
async function nmAIAll(){const l=await skipEdited(NM.pieces.filter(p=>p.on!==false),p=>p.name);if(l.length)await nmAIBodies('',l)}
async function nmAIOne(){const nm=NM,p=NM.pieces[NM.pi],off=nmJob(nm);NM.aiBusy=true;renderNewMail();
  const r=await post('/api/newmail/ai_bodies',{file:NM.split_file,sheet:NM.split&&NM.split.sheet,col:NM.split&&NM.split.col,vals:NM.split&&NM.split.vals,subject:p.subject||NM.subject,body:nmPB(p),
    pieces:[{name:p.name,values:p.values,names:p.names,to:p.to,like:p.like||''}]});
  nm.aiBusy=false;off(r.ok);if(NM!==nm)return;if(!r.ok){toast('失败：'+r.error,6000);return renderNewMail()}
  if(r.result.bodies[p.name]!=null){p.body=r.result.bodies[p.name];p.edited=false}else toast('没写成：'+((r.result.why||{})[p.name]||'AI 没有返回正文'),6000);NM.saved=null;renderNewMail();nmSaveSoon()}
async function nmPreview(){const p=NM.pieces[NM.pi];$('#pvMask').classList.add('on');
  $('#pvModal').innerHTML=`<div class="mh"><h3>${esc(p.name)}</h3><button class="x" onclick="$('#pvMask').classList.remove('on')">×</button></div><div class="wbwait"><div class="spinner"></div>正在拆分……</div>`;
  const r=await post('/api/newmail/piece_preview',{file:NM.split_file,sheet:NM.split&&NM.split.sheet,col:NM.split&&NM.split.col,vals:NM.split&&NM.split.vals,piece:{name:p.name,values:p.values}});
  if(!r.ok){$('#pvModal').querySelector('.wbwait').textContent='预览失败：'+r.error;return}
  PV={...r.result,si:0,prov:p.name,mid:null,noOpen:true};renderPreview()}
function nmPieceFromTarget(name,extra){const t=NMT.find(x=>x.name===name);return Object.assign({name,values:[name],rows:null,to:t?[...t.to]:[],names:t?[...(t.names||[])]:[],cc:[],leaders:t?[...(t.cc||[])]:[],on:true,body:null},extra||{})}
function nmAddMenu(btn){const p=popNew();p.style.maxHeight='320px';p.style.overflow='auto';
  const have=new Set(NM.pieces.map(x=>x.name));
  p.innerHTML=`<div data-k="__custom">自定义名称…</div>`+NMT.filter(t=>!have.has(t.name)).map(t=>`<div data-k="${esc(t.name)}">${t.kind==='group'?'分组：':''}${esc(t.name)}</div>`).join('');
  p.onclick=async e=>{const k=e.target.dataset.k;if(!k)return;closePop();
    if(k==='__custom'){const n=(await uiPrompt('这一份叫什么（比如客户名、区域名）？')||'').trim();if(!n)return;NM.pieces.push(nmPieceFromTarget(n))}else NM.pieces.push(nmPieceFromTarget(k));
    NM.saved=null;renderNewMail();nmSaveSoon()};
  document.body.appendChild(p);p.style.top=(r.bottom+window.scrollY+4)+'px';p.style.left=Math.max(8,r.right-220)+'px';p.style.minWidth='220px';
  setTimeout(()=>document.addEventListener('click',closePop,{once:true}),0)}
/* 按每份自己的数据写正文。which：要写的份，不给就是全部勾选的。返回一句结果 */
async function nmAIBodies(instruction,which){nmSync();const on=which||(NM.pieces||[]).filter(p=>p.on!==false);if(!on.length||!NM.split_file)return '';
  const me=NM,off=nmJob(me);NM.aiBusy=true;renderNewMail();toast(`AI 正在按每份数据分别写正文（${on.length} 封）……`,3000);
  const said=instruction||NM.hist.filter(h=>h.role==='user').slice(-6).map(h=>h.content).join('；');
  const r=await post('/api/newmail/ai_bodies',{file:NM.split_file,sheet:NM.split&&NM.split.sheet,col:NM.split&&NM.split.col,vals:NM.split&&NM.split.vals,subject:NM.subject,body:NM.body,instruction:said,
    pieces:on.map(p=>({name:p.name,values:p.values,names:p.names,to:p.to,body:p.body||'',like:p.like||''}))});
  me.aiBusy=false;off(r.ok);if(NM!==me)return '';if(!r.ok){toast('失败：'+r.error,6000);renderNewMail();return '正文没写成：'+r.error+'。现在是通用底稿，可以点「AI 按每份数据写正文」再试。'}
  let n=0;NM.pieces.forEach(p=>{const b=r.result.bodies[p.name];if(b!=null){p.body=b;p.edited=false;n++;p.open=true;p.leak=r.result.leaks[p.name]||[]}});
  const bad=r.result.failed||[];NM.saved=null;renderNewMail();nmSaveSoon();
  const msg=`${n} 封正文已按各自的数据写好，请逐封看一下。`+(bad.length?`没写成：${bad.join('、')}，这几封还是通用底稿。原因：${(r.result.why||{})[bad[0]]||'AI 没有返回正文'}`:'');toast(msg,4000);return msg}
/* 同一个文件里的其他工作表怎么拆。没写归谁的，后台按学到的对应关系认；对应好几位、没找到的，在这里定 */
function nmAlso(sp){const al=sp.also||[];if(!al.length)return '';const who=((sp.headers||[]).find(h=>h.col==sp.col)||{}).name||'归谁',q=x=>x.map(a=>`「${esc(a.sheet)}」`).join('');
  const by=how=>al.filter(a=>a.how===how),same=by('same'),none=by('none'),ask=new Map();al.forEach(a=>Object.entries(a.ask||{}).forEach(([v,p])=>{if(!ask.has(v)||p.length)ask.set(v,p)}));
  Object.keys(sp.vals||{}).forEach(v=>{if(!ask.has(v))ask.set(v,[])});const left=[...ask.keys()].filter(v=>!(sp.vals||{})[v]).length;
  const names=(NM.pieces||[]).map(p=>[(p.values||[])[0]||p.name,p.name]);
  return `<details class="nmalso" ${left||sp.alsoOpen?'open':''} ontoggle="if(NM.split)NM.split.alsoOpen=this.open"><summary>${left?`有 ${left} 个说不准归谁，先不发`:`另外 ${al.length-none.length} 张表也一起拆`}</summary><div>
    ${same.length?`<p>${q(same)}：里面写着${esc(who)}，直接拆</p>`:''}${by('via').map(a=>`<p>「${esc(a.sheet)}」：没写${esc(who)}，按「${esc(a.by)}」对应的人拆</p>`).join('')}${none.length?`<p>${q(none)}：找不到归谁，不附</p>`:''}
    ${ask.size?`<div class="nmask">${[...ask].map(([v,p])=>`<label><b>${esc(v)}</b><select class="sel" onchange="nmOwner(${jsArg(v)},this.value)"><option value="">${p.length?`对应 ${esc(p.join('、'))}，先不发`:'没找到归谁，先不发'}</option>${names.map(([k,n])=>`<option value="${esc(k)}" ${(sp.vals||{})[v]===k?'selected':''}>归 ${esc(n)}</option>`).join('')}</select></label>`).join('')}</div>`:''}</div></details>`}
function nmOwner(v,who){const sp=NM.split;sp.vals=Object.assign({},sp.vals);if(who)sp.vals[v]=who;else delete sp.vals[v];sp.alsoOpen=true;NM.saved=null;renderNewMail();nmSaveSoon()}
async function nmAnalyze(sheet,col){const nm=NM,r=await post('/api/newmail/analyze',{file:NM.split_file,sheet:sheet||null,col:col||null});
  if(NM!==nm)return;if(!r.ok)return toast('读取表格失败：'+r.error,6000);const a=r.result;
  NM.split={sheet:a.sheet,col:a.col,sheets:a.sheets,headers:a.headers,also:a.also||[],vals:{},notes:a.more?[`这一列有很多不同的值，只列出了前 200 个`]:[]};
  // 对应同一个收件对象的值合成一份（比如「市场部」「市场一部」都归市场）；汇总 / 合计行不发
  const keep=new Map();const old=new Map((NM.pieces||[]).map(p=>[p.name,p]));
  const sq=new Map();                                                        // 「李 四」和「李四」是同一个人
  a.values.filter(v=>!v.summary).forEach(v=>{const q=v.value.replace(/\s+/g,'');if(!sq.has(q))sq.set(q,/\s/.test(v.value)&&/^[一-龥]+$/.test(q)?q:v.value);const key=v.match?v.match.name:sq.get(q);
    if(!keep.has(key)){const o=old.get(key);keep.set(key,o?Object.assign(o,{values:[],rows:0}):{name:key,values:[],rows:0,to:v.match?[...v.match.to]:[],names:v.match?[...v.match.names]:[],cc:[],leaders:v.match?[...v.match.cc]:[],on:true,body:null})}
    const p=keep.get(key);p.values.push(v.value);p.rows+=v.rows});
  NM.pieces=[...keep.values()];
  if(NM.pick){const h=nmFind(NM.pick.names).hit;if(h.size)NM.pieces.forEach(p=>{if(!old.has(p.name))p.on=NM.pick.how==='only'?h.has(p):!h.has(p)})}   // 换一列、换一张表后，之前点名的范围仍然算数
  NM.saved=null;renderNewMail();nmSaveSoon()}
/* 一次写全部正文前：手动改过的先问要不要一起重写。「写邮件」和「邮件转发」共用 */
async function skipEdited(list,nm){const e=list.filter(x=>x.edited);if(!e.length)return list;
  return await uiDialog({title:`有 ${e.length} 份你手动改过`,msg:`${e.map(nm).join('、')} 的正文是你自己改过的，要让 AI 一起重写吗？`,ok:'一起重写',cancel:'保留我改的'})?list:list.filter(x=>!x.edited)}
/* ---------- 拆分后勾选发给谁：「写邮件」和「邮件转发」共用，不要各写一套 ----------
   list：所有份；info(p) 返回 {name, keys:[份名和表里的值], people:[收件人姓名], to:[邮箱]} */
function pickFind(list,names,info){const hit=new Set(),miss=[],many=[];const t=s=>String(s).trim().toLowerCase();const cut=s=>t(s).replace(/(.{2,}?)(省|市|区|自治区)$/,'$1');
  (names||[]).forEach(n=>{
    let f=list.filter(p=>info(p).keys.some(k=>t(k)===t(n)));
    if(!f.length)f=list.filter(p=>info(p).keys.some(k=>cut(k)===cut(n)));
    if(!f.length)f=list.filter(p=>info(p).people.some(k=>t(k)===t(n)));
    if(!f.length&&cut(n).length>1){f=list.filter(p=>info(p).keys.some(k=>t(k).includes(cut(n))));if(f.length>1){many.push(n);return}}
    f.length?f.forEach(p=>hit.add(p)):miss.push(n)});
  return {hit,miss,many}}
/* 按 AI 给的范围真正去勾选，返回一句实际结果（程序数出来的，不是 AI 自己说的）。can(p)=false 的份不能勾 */
function pickApply(list,k,info,can){if(!k||!list.length)return '';can=can||(()=>true);const {hit,miss,many}=pickFind(list,k.names,info);
  if(k.how!=='all'&&!hit.size){if(k.how==='only')list.forEach(p=>p.on=false);return '\n'+(many.length?`「${many.join('」「')}」对应好几份，请在右边自己勾选。`:`没找到：${miss.join('、')}。`)+(k.how==='only'?'\n为免发错，先一份都没勾。':'\n勾选没有变。')}
  list.forEach(p=>{const h=hit.has(p);if(k.how==='all')p.on=true;else if(k.how==='only')p.on=h;else if(k.how==='except')p.on=!h;else if(h)p.on=k.how==='add';if(!can(p))p.on=false});
  const on=list.filter(p=>p.on!==false),nr=on.filter(p=>!info(p).to.length),no=[...hit].filter(p=>!can(p)&&k.how!=='except'&&k.how!=='remove'),nm=l=>l.map(p=>info(p).name).join('、');
  return `\n已勾选 ${on.length} 份${on.length&&on.length<=8?'：'+nm(on):''}${on.length<list.length?`，其余 ${list.length-on.length} 份不发`:''}。`
    +(miss.length?`\n没找到：${miss.join('、')}。`:'')+(many.length?`\n「${many.join('」「')}」对应好几份，请在右边自己勾选。`:'')
    +(no.length?`\n没有可发的内容，勾不上：${nm(no)}。`:'')+(nr.length?`\n还没有收件人：${nr.length<=8?nm(nr):nr.length+' 份'}。`:'')}
const nmInfo=p=>({name:p.name,keys:[p.name,...(p.values||[])],people:p.names||[],to:p.to||[]});
function nmFind(names){return pickFind(NM.pieces||[],names,nmInfo)}
function nmPick(k){if(!k||!(NM.pieces||[]).length)return '';const msg=pickApply(NM.pieces,k,nmInfo);
  NM.pick=k.how==='only'||k.how==='except'?k:null;
  const cur=NM.pieces[NM.pi];NM.pieces=[...NM.pieces.filter(p=>p.on!==false),...NM.pieces.filter(p=>p.on===false)];   // 要发的排前面
  NM.pi=cur&&cur.on!==false?NM.pieces.indexOf(cur):0;NM.saved=null;return msg}
async function nmUpload(inp,asSplit){nmSync();const fs=[...inp.files];inp.value='';for(const f of fs){if(f.size>25*1048576){toast(`${f.name} 超过 25MB，Outlook 很难发出去`,5000);continue}
    toast(`正在添加 ${f.name}……`,1500);const data=await new Promise(r=>{const fr=new FileReader();fr.onload=()=>r(fr.result);fr.readAsDataURL(f)});
    const nm=NM,r=await post('/api/newmail/upload',{name:f.name,data});if(!NM||NM!==nm)return;if(!r.ok){toast('添加失败：'+r.error,5000);continue}
    if(asSplit){if(NM.split_file)NM.files=NM.files.filter(x=>x.id!==NM.split_file);NM.files.push(r.result);NM.split_file=r.result.id;NM.saved=null;return nmAnalyze()}
    NM.files.push(r.result)}
  NM.saved=null;renderNewMail();nmSaveSoon()}
function nmRmFile(id){NM.files=NM.files.filter(f=>f.id!==id);if(NM.split_file===id){NM.split_file=null;NM.split=null;NM.pieces=(NM.pieces||[]).map(p=>Object.assign(p,{rows:null}))}NM.saved=null;renderNewMail();nmSaveSoon()}
/* 还没跟着哪句话发出去的附件：放在输入框上面；发出去以后显示在那句话下面 */
/* AI 照着哪封写的，点开能看原文 */
const bubRefs=m=>(m.refs||[]).length?`<div class="brefs">参考了 ${m.refs.map(r=>`<a class="lnk" onclick="refPeek(${jsArg(r.id)})" title="看这封">${esc(r.sender==='他自己'?'我':r.sender)} ${esc((r.time||'').slice(5,10).replace('-','/'))} 发的《${esc(r.subject.slice(0,30))}》${r.n>1?`（分 ${r.n} 封）`:''}</a>`).join('、')}</div>`:'';
async function refPeek(id){const m=$('#pvMask');m.classList.add('on');const x=`<button class="x" onclick="$('#pvMask').classList.remove('on')">×</button>`;
  $('#pvModal').innerHTML=`<div class="mh"><h3>以前的邮件</h3>${x}</div><div class="wbwait"><div class="spinner"></div></div>`;const r=await post('/api/mail/look',{id});
  if(!r.ok)return $('#pvModal').querySelector('.wbwait').textContent='读不到：'+r.error;
  $('#pvModal').innerHTML=`<div class="mh"><h3>${esc(r.result.subject)}</h3>${x}</div><div class="refb"><div class="refh">${esc(r.result.sender)} · ${fmtTime(r.result.time)}${r.result.to.length?` · 发给 ${esc(r.result.to.slice(0,8).join('、'))}${r.result.to.length>8?` 等 ${r.result.to.length} 人`:''}`:''}</div><div class="mprev">${r.result.html}</div></div>`}
const bubFiles=m=>(m.files||[]).length?`<div class="afcs">${m.files.map(f=>`<span class="afc" title="${esc(f.name)}">${ic(f.kind==='图片'||/\.(png|jpe?g|heic|gif|webp)$/i.test(f.name)?'image':'clip')}<span>${esc(f.name)}</span></span>`).join('')}</div>`:'';
function nmNew(){const had=new Set(NM.hist.flatMap(m=>(m.files||[]).map(f=>f.id)));return (NM.files||[]).filter(f=>!had.has(f.id))}
async function nmAsk(text){nmSync();text=(text||($('#nm_ask')||{}).value||'').trim();if(!text||NM.busy)return;
  askClear('nm_ask');{const fs=nmNew().map(f=>({id:f.id,name:f.name}));NM.hist.push({role:'user',content:text,...(fs.length?{files:fs}:{})})}NM.busy=true;let bad=false;renderNewMail();
  const {hist,busy,saved,restored,split,...draft}=NM;if(NM.split){draft.split_col_name=((NM.split.headers||[]).find(h=>h.col==NM.split.col)||{}).name}
  const tbl=NM.split_file||((NM.files||[]).find(f=>f.table)||{}).id;if(tbl&&!draft.split_file)draft.split_file=tbl;   // 让 AI 看到附件里的表
  const nm=NM,off=nmJob(nm);try{await nmTurn(nm,tbl,await post('/api/newmail/turn',{history:NM.hist,draft}),()=>{bad=true})}finally{nm.busy=false;off(!bad)}}
/* nm 是让 AI 写的那一封；等的时候它可能已经被清空或换掉，那这次的结果就不要了 */
async function nmTurn(nm,tbl,r,fail){if(NM!==nm)return;nm.busy=false;
  if(!r.ok){fail();NM.hist.push({role:'assistant',content:'出错了：'+r.error});return renderNewMail()}
  if(r.result.answer){NM.hist.push({role:'assistant',content:r.result.say,rule:r.result.rule});renderNewMail();nmSaveSoon();   // 只是问问题：草稿不动
    const f=r.result.forward;if(f&&view==='compose'){const j=AIJ.get('nm');if(j)j.quiet=true;toast('这是转发收到的邮件，换到「转发」里写，原来的附件和表格会带上',5000);return openPass(f)}
    return}
  const x=r.result;Object.assign(NM,{mode:x.draft.mode,to:x.draft.to,cc:x.draft.cc,targets:x.draft.targets,subject:x.draft.subject,body:x.draft.body,look:x.draft.look||null,saved:null});
  NM.unres=(x.unresolved||[]).filter(u=>x.draft.mode==='one'||u.as==='cc');if(x.draft.who)NM.who=x.draft.who;const rf=x.draft.refs;
  if(NM.mode==='each'&&!NM.split_file&&!tbl&&x.draft.who){const have=new Map((NM.pieces||[]).map(p=>[p.name,p]));NM.pieces=x.draft.who.map((w,i)=>{const n=w.name||w.to.map(e=>nameOf(e)||e.split('@')[0]).slice(0,2).join('、')||`第 ${i+1} 份`;return have.get(n)||Object.assign(nmPieceFromTarget(n),{names:w.to.map(e=>nameOf(e)).filter(Boolean)})})}
  if(NM.mode==='each'&&!NM.split_file&&!x.draft.who&&(x.draft.targets||[]).length){const have=new Map((NM.pieces||[]).map(p=>[p.name,p]));NM.pieces=x.draft.targets.map(n=>have.get(n)||nmPieceFromTarget(n))}
  if(NM.mode==='each'&&!NM.split_file&&tbl){NM.split_file=tbl;await nmAnalyze();if(NM!==nm)return}       // 群发里放的表，改成拆分分发时用来拆
  if(NM.split_file&&x.draft.split_col&&NM.split){const h=(NM.split.headers||[]).find(h=>h.name===x.draft.split_col)||(NM.split.headers||[]).find(h=>h.name.includes(x.draft.split_col));
    if(h&&h.col!=NM.split.col){NM.hist.push({role:'assistant',content:x.say});renderNewMail();await nmAnalyze(NM.split.sheet,h.col);if(NM!==nm)return;NM.hist.pop()}}
  if(NM.mode==='each'&&x.draft.who)x.say+=nmWho(x.draft.who);
  if(NM.split_file&&NM.mode==='each')x.say+=nmPick(x.draft.pick);
  if(NM.split_file&&NM.mode==='each'){NM.uniform=!!x.draft.uniform;
    if(NM.uniform){if(x.draft.rewrite)NM.pieces.forEach(p=>p.body=null)}                 // 要求每封一样：都用底稿
    else{const on=NM.pieces.filter(p=>p.on!==false),w=x.draft.rewrite?on:on.filter(p=>p.body==null);      // 只补还没写的，已写好或手动改过的不动
      if(w.length){const h={role:'assistant',content:x.say+`\n正在按每份数据分别写正文（${w.length} 封）……`};NM.hist.push(h);renderNewMail();
        const done=await nmAIBodies('',w);if(NM!==nm)return;NM.hist=NM.hist.filter(z=>z!==h);if(done)x.say+='\n'+done}}}
  if(x.draft.track!==undefined&&NM.track===undefined)NM.track=x.draft.track||undefined;if(x.draft.deadline)NM.deadline=x.draft.deadline;
  NM.hist.push({role:'assistant',content:x.say,...(x.rule?{rule:x.rule}:{}),...(rf&&rf.length?{refs:rf}:{})});renderNewMail();nmSaveSoon()}
/* 照以前那次发：每份的收件人、抄送按当时真实发的填。先对份名，对不上再看收件人是不是同一拨人 */
function nmWho(who){const ps=NM.pieces||[],left=new Set(ps),done=[];
  const put=(p,w)=>{p.to=[...w.to];p.cc=[...w.cc];p.like=w.id;const n=w.to.map(e=>nameOf(e)).filter(Boolean);if(n.length)p.names=n;left.delete(p);done.push(p.name)};
  who.forEach(w=>{if(!w.name)return;const h=[...pickFind([...left],[w.name],nmInfo).hit];if(h.length===1)put(h[0],w)});
  who.forEach(w=>{if(done.length===who.length)return;const h=[...left].filter(p=>p.to.length&&p.to.some(e=>w.to.includes(e)));if(h.length===1&&!ps.some(p=>p.like===w.id))put(h[0],w)});
  return done.length?`\n${done.length} 份的收件人和抄送照那次填好了。`:'\n那次的几份和这次对不上，收件人请自己核对。'}
async function _nmSave(going){nmSync();if(NM.aiBusy||NM.busy){toast('AI 还在写，写完再生成草稿');return false}
  if(NM.mode==='each'){const on=(NM.pieces||[]).filter(p=>p.on!==false);if(!on.length)return toast('分发列表是空的：上传表格或点「+ 添加一份」');
    const miss=on.filter(p=>!p.to.length);if(miss.length)return whoLook(),toast(`这些份还没有收件人：${miss.map(p=>p.name).join('、')}`,5000)}if(NM.mode==='one'&&!NM.to.length)return toast('请填写收件人');
  if(NM.mode!=='each'){if(!NM.subject.trim())return toast('请填写主题');if(!NM.body.trim())return toast('正文是空的')}
  else{const on=NM.pieces.filter(p=>p.on!==false);const ns=on.filter(p=>!String(nmPS(p)).trim());if(ns.length)return toast(`这些份还没有主题：${ns.map(p=>p.name).join('、')}`,5000);
    const g=nmGeneric();if(g.length){if(await uiDialog({title:`有 ${g.length} 份还没按自己的数据写`,msg:`${g.map(p=>p.name).join('、')} 的正文还是通用底稿，先不生成草稿。\n如果就是想每封都写一样的，点正文旁边的「套用到全部」。`,ok:'让 AI 现在写好',cancel:'取消'}))await nmAIBodies('',g);return false}
    const nb=on.filter(p=>!nmPB(p).trim());if(nb.length)return toast(`这些份的正文是空的：${nb.map(p=>p.name).join('、')}`,5000)}
  if((NM.mode==='each'?NM.pieces.filter(p=>p.on!==false).map(nmPB):[NM.body]).some(b=>/【[^】]*】/.test(b))&&!await uiConfirm('正文里还有【】需要补充的地方，确定继续？'))return false;
  const {hist,busy,saved,restored,split,remind_of,...draft}=NM;draft.track=nmTrack();draft.box=(boxBy(NM.box)||{}).on?NM.box:'';
  if(NM.mode==='each'){draft.pieces=NM.pieces.map(p=>({name:p.name,values:p.values,to:p.to,cc:p.cc||[],names:p.names,body:nmPB(p),subject:nmPS(p),on:p.on!==false}));
    draft.split=NM.split?{sheet:NM.split.sheet,col:NM.split.col,vals:NM.split.vals}:null}
  const nm=NM,r=await post('/api/newmail/save',{draft});if(!r.ok){toast('失败：'+r.error,6000);return false}
  if(NM!==nm)return false;NM.saved=r.result;if(NM.remind_of){post('/api/wait/reminded',{msg_id:NM.remind_of,to:NM.to,draft_ids:r.result.map(x=>x.draft_id)});WT_T=0}
  toast(`已存入草稿箱 ${r.result.length} 封${draft.track?'，已加入「跟进」':''}`,4500);nmFlush(true);delete BOX.drafts;renderNewMail();load();if(!(going&&D.allow_send))preCheck(r.result.map(x=>x.draft_id));return true}
async function _nmSend(){if(!NM.saved){const ok=await _nmSave(true);if(!ok)return}
  const r=await sendDrafts(NM.saved.map(x=>x.draft_id));if(r&&r.sentIds&&r.sentIds.length){toast(`已发送 ${r.sentIds.length} 封`);nmFlush(true);NM=null;goBack()}}

/* ---------- 网页内弹窗（代替浏览器自带的 confirm / prompt） ---------- */
/* 点了弹窗外面的空白才算要关：在框里拖着选字、松手时鼠标到了外面不算，不然选着选着整个框就没了 */
let MASK_DOWN=null;document.addEventListener('pointerdown',e=>{MASK_DOWN=e.target},true);
const maskHit=(e,m)=>e.target===m&&MASK_DOWN===m;
function uiDialog({title='',msg='',input=false,def='',ph='',ok='确定',cancel='取消',danger=false}){
  return new Promise(res=>{const m=document.createElement('div');m.className='mask on uidlg';m.style.zIndex='var(--z-dialog)';
    m.innerHTML=`<div class="modal" style="width:min(440px,100%)"><div class="dlg-b">${title?`<h3>${esc(title)}</h3>`:''}${msg?`<div class="dlg-m">${esc(msg)}</div>`:''}
      ${input?`<input class="dlg-i" value="${esc(def)}" placeholder="${esc(ph)}">`:''}</div>
      <div class="dlg-f"><span class="sp"></span>${cancel?`<button class="btn" data-a="0">${esc(cancel)}</button>`:''}<button class="btn ${danger?'danger':'pri'}" data-a="1">${esc(ok)}</button></div></div>`;
    const done=v=>{m.remove();document.removeEventListener('keydown',key,true);res(v)};
    const val=()=>input?(m.querySelector('.dlg-i').value||'').trim():true;
    const key=e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();done(input?null:false)}else if(e.key==='Enter'&&!e.isComposing&&(input||e.target.tagName!=='TEXTAREA')){e.preventDefault();e.stopPropagation();const b=e.target.closest&&e.target.closest('[data-a]');done(b&&b.dataset.a==='0'?(input?null:false):val())}};   // 回车 = 当前聚焦的按钮（危险操作默认在「取消」上）
    m.addEventListener('click',e=>{const a=e.target.closest('[data-a]');if(a)done(a.dataset.a==='1'?val():(input?null:false));else if(maskHit(e,m))done(input?null:false)});
    document.addEventListener('keydown',key,true);document.body.appendChild(m);
    setTimeout(()=>{const i=m.querySelector('.dlg-i');if(i){i.focus();i.select()}else (m.querySelector(danger?'[data-a="0"]':'[data-a="1"]')||m.querySelector('[data-a="1"]')).focus()},30)})}
function uiConfirm(msg,o){o=o||{};const t=String(msg);const danger=/删除|放弃|清空|无法撤回/.test(t);
  const parts=t.split('\n');const split=!o.title&&parts.length>1&&parts[0].length<40;   // 没给标题时才把第一行当标题；给了标题，内容一个字都不能少
  return uiDialog({title:o.title||(split?parts[0]:''),msg:split?parts.slice(1).join('\n').trim():t.trim(),ok:o.ok||'确定',danger:o.danger??danger})}
function uiPrompt(msg,def,ph){return uiDialog({title:String(msg).replace(/[：:]\s*$/,''),input:true,def:def||'',ph:ph||''})}
async function delContact(i){const c=CT.list[i];if(!await uiConfirm('删除「'+(c.name||c.email)+'」？\n只是从联系人里删除，不会影响邮件。'))return;ctDirty();CT.list.splice(i,1);renderContacts()}
/* ---------- 联系人 ---------- */
let CT=null,CT_SAVED='';
/* ---------- 联系人：团队（名字自己起，可以按地区命名） ---------- */
function teamMembers(n){return CT.list.filter(c=>(c.groups||[]).includes(n))}
function teamTree(){waitsFresh();const ws=waitsOpen();
  const late=n=>ws.filter(w=>w.people.some(p=>p.team===n&&!p.replied_at&&!p.ignored)).length;
  const freq=[...(CT.sugg||[])].slice(0,0);
  return `<div class="panel tree"><div class="h">团队<span class="sp"></span><a class="lnk" onclick="teamNew()">＋ 新建</a></div>
    ${CT.groups.map(g=>{const n=late(g.name);return `<div class="it ${CT.team===g.name?'on':''}" onclick="CT.team=${jsArg(g.name)};renderTeam()"><span class="tav">${esc(g.name.slice(0,1))}</span>${esc(g.name)}${n?`<em title="在等他们回复">${n}</em>`:''}</div>`}).join('')||'<div class="it" style="color:var(--sub)">还没有团队</div>'}
    <div class="h" style="margin-top:6px">联系人</div>
    <div class="it" onclick="CT.team=null;CT.gf='';renderContacts()">${ic('book')}所有联系人<em>${CT.list.length}</em></div></div>`}
async function teamNew(){const n=((await uiPrompt('新团队的名字（部门、项目、客户、地区都行）：'))||'').trim();if(!n)return;if(CT.groups.some(g=>g.name===n))return toast('已经有这个团队了');
  if(!await CTS.flush())return toast('上次的修改还没存上'+SAVE_NO()+'，存上以后再点',4000);const r=await post('/api/directory',{contacts:ctData().list,new_groups:[n]});if(!r.ok)return toast('新建失败：'+(r.error||''));CT.team=n;toast('已新建团队「'+n+'」，点「管理成员」把人加进来');contactsView();load()}
function renderTeam(){const box=$('#v-contacts');const g=CT.groups.find(x=>x.name===CT.team);if(!g){CT.team=null;return renderContacts()}
  const n=g.name,mem=teamMembers(n);const nm=e=>{const c=CT.list.find(x=>x.email===e);return c&&c.name?c.name:e};
  const ws=waitsOpen().map(w=>({w,ps:w.people.filter(p=>p.team===n&&!p.replied_at&&!p.ignored)})).filter(x=>x.ps.length);
  const tds=todosAll().filter(t=>[...(t.tags||[]),...(t.teams||[])].includes(n));
  const names=new Set(mem.map(c=>c.name).filter(Boolean));const keys=[n,...(g.aliases||[])];
  const ms=(MAILS||[]).filter(m=>names.has(cnName(m.sender))||keys.some(k=>m.subject.includes(k))).slice(0,8);
  const files=[];ms.forEach(m=>(m.attachments||[]).forEach(a=>{if(files.length<6&&!files.some(f=>f.a===a))files.push({a,m})}));
  const ago=iso=>{const d=Math.round((Date.now()-new Date(iso))/86400000);return d<=0?'今天':`已等 ${d} 天`};
  box.innerHTML=`<div class="tmpage">${teamTree()}<div style="min-width:0">
    <div class="panel"><div class="phead"><div class="big">${esc(n.slice(0,1))}</div><div style="min-width:0"><h2>${esc(n)}</h2>
      <div class="sub">${mem.length} 个成员${(g.to||[]).length?` · 转发发给 ${esc(g.to.map(nm).join('、'))}`:''}${(g.cc||[]).length?` · 抄送 ${esc(g.cc.map(nm).join('、'))}`:''}</div></div><span class="sp"></span>
      <button class="btn sm" onclick="teamMail(${jsArg(n)})">${ic('pen')}给团队写邮件</button><button class="btn sm ghost" onclick="CT.team=null;CT.gf=${jsArg(n)};CT.gEdit=${CT.groups.indexOf(g)};renderContacts()">管理成员</button></div>
      <div class="mems">${mem.map(c=>`<span class="pch" title="${esc(c.email)}">${av(c.name)}${esc(c.name||c.email)}${c.title?`<small>${esc(c.title)}</small>`:''}</span>`).join('')||'<span class="tipline">还没有成员，点「管理成员」把人加进来</span>'}</div>
      <div class="ledger"><div><div class="lh2">${ic('clock')}等对方<span class="n">${ws.length}</span></div>
          ${ws.map(({w,ps})=>`<div class="li"><div class="r"><span class="t">${esc(w.subject)}</span>${waitActs(w)}</div><small>等${esc(ps.map(p=>p.name).join('、'))} · ${ago(w.created)}${w.overdue?' · 已过截止':''}</small></div>`).join('')||'<div class="li"><small>没有在等他们回复的事</small></div>'}</div>
        <div><div class="lh2">${ic('list')}我要做<span class="n">${tds.length}</span></div>
          ${tds.map(t=>`<div class="li" style="cursor:pointer" onclick="openTodoById(${jsArg(t.id)})"><div class="r"><span class="t">${esc(t.title)}</span>${tdDueText(t)?`<span class="due ${['over','today'].includes(tdDueBucket(t))?'r':''}">${tdDueText(t)}</span>`:''}</div><small>${esc(t.hint||'')}</small></div>`).join('')||'<div class="li"><small>没有和这个团队有关的待办</small></div>'}</div></div></div>
    <div class="panel"><div class="ph">${ic('mail')}<h2>最近往来</h2><span class="n">${ms.length} 封</span></div>
      ${ms.map(m=>`<div class="ml" style="margin:0;padding:8px 18px;border-radius:0" onclick="openWork(${jsArg(m.id)},'reply')">${av(m.sender)}<div class="bd"><div class="s">${esc(m.subject)}</div><div class="c">${esc(shortName(m.sender))} · ${fmtTime(m.time)} · ${esc(m.cat_label)}</div></div></div>`).join('')||'<div class="pb"><div class="empty">最近没有往来邮件</div></div>'}</div></div>
    <div><div class="panel"><div class="ph">${ic('clip')}<h2>相关资料</h2></div>
      ${files.map(({a,m})=>`<div class="fl" onclick="openWork(${jsArg(m.id)},'reply')"><span class="ft" style="background:${/xls|csv/i.test(a)?'#15803d':/doc/i.test(a)?'#2563eb':/ppt/i.test(a)?'#c2410c':/pdf/i.test(a)?'#dc2626':'#64748b'}">${esc((a.split('.').pop()||'').slice(0,4).toUpperCase())}</span><div class="bd"><div>${esc(a)}</div><small>${esc(shortName(m.sender))} · ${fmtTime(m.time)}</small></div></div>`).join('')||'<div class="pb"><div class="empty">最近的往来邮件里没有附件</div></div>'}</div></div></div>`}
async function teamMail(n){await openNewMail();if(NM&&typeof nmAddGroup==='function'){try{nmAddGroup(n)}catch(e){}}}
async function contactsView(){const box=$('#v-contacts');box.dataset.loaded='1';if(CT&&!await CTS.flush()){renderContacts();return toast('上次的修改还没存上'+SAVE_NO()+'，正在重试',4000)}
  if(!CT)box.innerHTML='<div class="wbwait"><div class="spinner"></div>正在读取联系人……</div>';
  const r=await getJ('/api/directory');if(!r){box.innerHTML=emptyBox(OFFLINE);box.dataset.loaded='';return}CT={ccDefault:r.relay_cc_default!==false,list:r.contacts.map(x=>({...x,_mail:x.email})),groups:(r.groups||[]).map(g=>({...g,was:g.name,aliases:[...(g.aliases||[])]})),gf:'',gEdit:null,provs:r.group_names,others:r.other_groups||[],sugg:r.suggestions,q:'',sq:'',team:(CT&&CT.team!==undefined)?CT.team:((r.groups||[])[0]||{}).name||null};DIR=r.contacts;renderContacts()}
function provCell(c,i){const sel=c.groups||[];
  const chips=sel.map(p=>`<span class="pv ${CT.provs.includes(p)?'on':''}" style="cursor:default">${esc(p)}<b style="cursor:pointer;margin-left:2px;font-weight:400" title="移除" onclick="rmProv(${i},${jsArg(p)})">×</b></span>`).join('');
  const opt=l=>l.filter(p=>!sel.includes(p)).map(p=>`<option value="${esc(p)}">${esc(p)}</option>`).join('');
  return `<div class="ctc">${chips}<select class="padd" onchange="if(this.value){addProv(${i},this.value)}"><option value="">+ 分组</option><option value="__new">新建分组（部门、客户、团队…）</option><optgroup label="我的分组">${opt(CT.provs)}</optgroup>${CT.others.length?`<optgroup label="其他">${opt(CT.others)}</optgroup>`:''}</select></div>`}
const titlesOf=c=>String(c.title||'').split(/[、,，;；\n]/).map(x=>x.trim()).filter(Boolean);
function titleCell(c,i){const l=titlesOf(c);return `<div class="ctc">${l.map(t=>`<span class="pv on" style="cursor:default">${esc(t)}<b style="cursor:pointer;margin-left:2px;font-weight:400" title="移除" onclick="rmTitle(${i},${jsArg(t)})">×</b></span>`).join('')}<input class="ci tadd ${l.length?'':'first'}" list="ct_titles" aria-label="添加岗位" placeholder="${l.length?'+ 岗位':'填写岗位'}" onkeydown="if(event.key==='Enter'&&!event.isComposing)this.blur()" onchange="addTitle(${i},this.value)"></div>`}
function addTitle(i,v){const c=CT.list[i],add=titlesOf({title:v});if(!add.length)return;c.title=[...new Set([...titlesOf(c),...add])].join('、');ctDirty();renderContacts()}
function rmTitle(i,t){const c=CT.list[i];const back=ctBack('已移除岗位「'+t+'」');c.title=titlesOf(c).filter(x=>x!==t).join('、');ctDirty();renderContacts();back()}
function rmAlso(i,k){const c=CT.list[i],back=ctBack(`已移除「${c.aliases[k]}」`);c.aliases=c.aliases.filter((_,j)=>j!==k);ctDirty();renderContacts();back()}
async function addProv(i,p){if(p==='__new'){p=(await uiPrompt('新分组的名称（比如部门、团队、客户名）：')||'').trim();if(!p)return renderContacts();if(!CT.provs.includes(p)){CT.provs.push(p);CT.groups.push({name:p,aliases:[]})}}ctDirty();const c=CT.list[i];c.groups=c.groups||[];if(!c.groups.includes(p))c.groups.push(p);renderContacts()}
function rmProv(i,p){const c=CT.list[i],back=ctBack(`已把 ${c.name||c.email} 移出「${p}」`);c.groups=(c.groups||[]).filter(x=>x!==p);ctDirty();renderContacts();back()}
// 中文输入法打拼音时不刷新（否则拼音会被打断），选好字后再搜索
function searchBox(id,val,ph,fn){return `<label class="search sm">${ic('search')}<input id="${id}" value="${esc(val)}" placeholder="${ph}" oninput="if(event.isComposing)return;${fn}"></label>`}
// 选好字（输入法结束）后补发一次输入事件，让搜索生效
document.addEventListener('compositionend',e=>{const t=e.target;if(t&&t.tagName==='INPUT'&&(t.closest('.search')||t.id==='q'))setTimeout(()=>t.dispatchEvent(new Event('input',{bubbles:true})),0)});
function keepFocus(id){const e=$('#'+id);if(e){e.focus();e.setSelectionRange(e.value.length,e.value.length)}}
/* 联系人改了就自动保存。邮箱没写对或和别人重复的，这个人先按原来的邮箱存，免得把人弄丢 */
const CTS=autoSaver(()=>ctSave(),k=>{const e=$('#ct_st');CT_ST=k;if(e){e.innerHTML=ctStat();e.className=ctCls()}});
let CT_ST='',CT_BAD=[];
const ctDirty=()=>CTS.touch(),ctStat=()=>CT_ST==='saving'?'正在保存…':CT_ST==='bad'?'没有存上，正在重试'+esc(SAVE_NO()):CT_BAD.length?`「${esc(CT_BAD[0].name||CT_BAD[0].email)}」的邮箱${CT_BAD[0].dup?'和别人重复':'格式不对'}，这一项先没存`:CT_SAVED?'已保存 ✓ '+fmtTime(CT_SAVED):'改了会自动保存',
  ctCls=()=>CT_ST==='bad'||(CT_ST!=='saving'&&CT_BAD.length)?'bad':'';
function ctData(){const seen=new Set(),bad=[],ok=[],low=e=>String(e||'').trim().toLowerCase();
  const good=c=>!low(c.email)?!c._mail:/^[\w.+-]+@[\w-]+(\.[\w-]+)+$/.test(low(c.email));
  CT.list.forEach(c=>{if(good(c)&&low(c.email)===low(c._mail)&&c._mail)seen.add(low(c._mail))});      // 没改过邮箱的先占住
  CT.list.forEach(c=>{const e=low(c.email),dup=!!e&&e!==low(c._mail)&&seen.has(e);let use=c.email;
    if(!good(c)||dup){bad.push({name:c.name,email:c.email,dup});use=c._mail||'';if(!use&&!c.name)return}
    else if(e)seen.add(e);
    c.id=c.id||'c'+Math.random().toString(36).slice(2,12);const {_mail,...x}=c;ok.push([c,{...x,email:use}])});
  return {bad,ok,list:ok.map(x=>x[1])}}
async function ctSave(){if(!CT)return true;const gs=CT.groups.map(g=>[g,g.name]);const d=ctData(),r=await post('/api/directory',{contacts:d.list,groups:CT.groups});SAVE_WHY=r.ok?'':r.error;if(!r.ok)return false;gs.forEach(([g,n])=>{g.was=n});
  d.ok.forEach(([c,x])=>c._mail=x.email);CT_BAD=d.bad;CT_SAVED=new Date().toISOString();DIR=null;PEOPLE=null;
  CT.groups.forEach(g=>{const m=teamMembers(g.name);g.to=m.filter(c=>rel(c)==='to').map(c=>c._mail).filter(Boolean);g.cc=m.filter(c=>rel(c)==='cc').map(c=>c._mail).filter(Boolean)});load();return true}
/* 误点了能撤回 */
function ctBack(msg){const l=JSON.parse(JSON.stringify(CT.list)),me=CT;return()=>toastBack(msg,()=>{if(CT!==me)return;const now=new Map(CT.list.map(c=>[c.id,c._mail]));CT.list=l;l.forEach(c=>{if(now.has(c.id))c._mail=now.get(c.id)});ctDirty();renderContacts()})}
function groupBar(){const cnt=g=>CT.list.filter(c=>(c.groups||[]).includes(g)).length;
  return `<div class="gbar"><span class="gbar-h">分组</span>
    <span class="pv ${CT.gf===''?'on':''}" onclick="CT.gf='';CT.gEdit=null;renderContacts()">全部 <span style="opacity:.6">${CT.list.length}</span></span>
    ${CT.groups.map((g,k)=>`<span class="pv ${CT.gf===g.name?'on':''}" onclick="CT.gf=${jsArg(g.name)};CT.gEdit=${k};renderContacts()" title="${esc((g.aliases||[]).length?'别名：'+g.aliases.join('、'):'')}">${esc(g.name)} <span style="opacity:.6">${cnt(g.name)}</span></span>`).join('')}
    <a class="lnk" onclick="newGroup()">+ 新建分组</a></div>`}
function groupEditor(){const e=CT.gEdit!=null?CT.groups[CT.gEdit]:null;if(!e)return '';
  const mem=CT.list.filter(c=>(c.groups||[]).includes(e.name));const to=mem.filter(c=>(c.relay||(c.forward?'to':''))==='to').length,cc=mem.filter(c=>c.relay==='cc').length;
  return `<div class="gedit">
    <div class="ge-f"><label>分组名称</label><input type="text" id="g_name" value="${esc(e.name)}" onchange="saveGroupEdit()"></div>
    <div class="ge-f" style="flex:1"><label>别名 <span>表格里写成这些也算这个分组</span></label>
      <div class="ge-tags">${(e.aliases||[]).map((a,i)=>`<span class="ge-tag">${esc(a)}<b onclick="rmAlias(${i})" title="删除">×</b></span>`).join('')}
        <input id="g_alias" placeholder="输入后回车添加" onkeydown="if(event.key==='Enter'&&!event.isComposing){event.preventDefault();this.blur();keepFocus('g_alias')}" onchange="addAlias(this.value)"></div></div>
    <div class="ge-f ge-info"><label>对接人</label><div>${to} 人收件${cc?`，${cc} 人抄送`:''}</div></div>
    <div class="ge-f ge-info"><label aria-hidden="true">&nbsp;</label><button class="btn sm ghost" onclick="delGroup()">删除分组</button></div></div>`}
function addAlias(v){v=(v||'').trim();const g=CT.groups[CT.gEdit];if(!v||!g)return;const add=v.split(/[、,，;；\s]+/).map(x=>x.trim()).filter(x=>x&&x!==g.name&&!(g.aliases||[]).includes(x));
  if(!add.length)return;g.aliases=[...(g.aliases||[]),...add];ctDirty();renderContacts()}
function rmAlias(i){const g=CT.groups[CT.gEdit];g.aliases.splice(i,1);ctDirty();renderContacts()}
async function newGroup(){const n=(await uiPrompt('分组名称（地区、部门、团队、客户……）：')||'').trim();if(!n)return;if(CT.groups.some(g=>g.name===n))return toast('已经有这个分组');
  CT.groups.push({name:n,aliases:[]});if(!CT.provs.includes(n))CT.provs.push(n);CT.gf=n;CT.gEdit=CT.groups.length-1;ctDirty();renderContacts()}
function saveGroupEdit(){const g=CT.groups[CT.gEdit];const n=$('#g_name').value.trim();if(!n)return toast('名称不能为空');
  if(n!==g.name){if(CT.groups.some(x=>x!==g&&x.name===n))return toast('已经有这个分组');CT.list.forEach(c=>{c.groups=(c.groups||[]).map(p=>p===g.name?n:p)});CT.provs=CT.provs.map(p=>p===g.name?n:p);g.name=n;CT.gf=n}
  ctDirty();renderContacts()}
async function delGroup(){const g=CT.groups[CT.gEdit];const n=CT.list.filter(c=>(c.groups||[]).includes(g.name)).length;
  if(!await uiConfirm(`删除分组「${g.name}」？${n?`其中 ${n} 人会从这个分组移出（人不会被删除）。`:''}`))return;
  CT.list.forEach(c=>{c.groups=(c.groups||[]).filter(p=>p!==g.name)});CT.groups.splice(CT.gEdit,1);CT.provs=CT.provs.filter(p=>p!==g.name);CT.gf='';CT.gEdit=null;ctDirty();renderContacts()}
function renderContacts(){if(CT.team)return renderTeam();const box=$('#v-contacts');setTimeout(()=>{const v=$('#v-contacts');if(v&&!v._bound){v._bound=1;v.addEventListener('change',e=>{if(e.target.id!=='ct_q'&&e.target.id!=='sg_q')ctDirty()})}},0);const q=CT.q.toLowerCase(),sq=CT.sq.toLowerCase();
  const hitQ=c=>!q||(c.name+c.email+(c.title||'')+(c.groups||[]).join('')+(c.note||'')).toLowerCase().includes(q);
  const inG=c=>!CT.gf||(c.groups||[]).includes(CT.gf);
  // 在某个分组里搜索：分组里的人排前面，也把不在这个分组的人一起列出来（旁边有「加入分组」），方便给分组加人
  const rows=CT.list.map((c,i)=>({c,i})).filter(({c})=>hitQ(c)&&(inG(c)||(q&&CT.gf))).sort((a,b)=>inG(b.c)-inG(a.c));
  const outside=rows.filter(({c})=>!inG(c)).length;
  // 搜索时到后台找所有往来过的人（不只是上面列出的 40 位常联系人）；结果没回来前先用本地的
  const pool=sq&&CT.sres&&CT.sres.q===CT.sq?CT.sres.list:CT.sugg;
  const sugg=pool.map((x,k)=>({x,k})).filter(({x})=>!sq||(x.name+x.email).toLowerCase().includes(sq));
  const known=sq&&!sugg.length?CT.list.filter(c=>(c.name+c.email).toLowerCase().includes(sq)):[];
  box.innerHTML=`${CT.groups.length?`<div style="margin-bottom:10px"><a class="lnk" onclick="CT.team=${jsArg((CT.groups[0]||{}).name||'')};renderContacts()">‹ 回到团队</a></div>`:''}<div class="panel"><div class="ph ct-h">${groupBar()}<span class="sp"></span>
    ${searchBox('ct_q',CT.q,'搜索联系人',"CT.q=this.value;renderContacts();keepFocus('ct_q')")}
    <label class="ct-sw" title="转发、拆分分发时，自动带上每个分组里设为「抄送」的人">自动带上抄送人<label class="sw"><input type="checkbox" ${CT.ccDefault?'checked':''} onchange="setCcDefault(this.checked)"><i></i></label></label>
    <button class="btn sm" onclick="ctDirty();CT.list.unshift({name:'',title:'',groups:CT.gf?[CT.gf]:[],email:'',phone:'',note:'',forward:false});renderContacts()">${ic('book')}新增联系人</button>
    <span id="ct_st" role="status" class="${ctCls()}">${ctStat()}</span></div>
    ${groupEditor()}
    ${outside?`<div class="ct-out">${ic('search')}「${esc(CT.gf)}」里没有的 ${outside} 人也一并列出来了，点右边「加入分组」就能加进这个分组</div>`:''}
    ${rows.length?`<datalist id="ct_titles">${[...new Set(CT.list.flatMap(titlesOf))].map(t=>`<option value="${esc(t)}">`).join('')}</datalist><div class="ct-tbl"><table>
      <colgroup><col style="width:88px"><col style="width:214px"><col style="width:214px"><col style="width:210px"><col style="width:110px"><col style="width:110px"><col style="width:120px"><col style="width:${CT.gf&&q?172:72}px"></colgroup>
      <tr class="ct-th"><td>姓名</td><td title="可以填多个；只在某个分组担任的，写成「华东区域总」">岗位（可多个）</td><td>分组</td><td>邮箱</td><td>电话</td><td>备注</td><td title="给这个分组转发邮件时，他是收件、抄送，还是不参与">转发时</td><td class="ct-op"></td></tr>
      ${rows.map(({c,i})=>`<tr>
        <td><input class="ci" value="${esc(c.name)}" placeholder="姓名" onchange="CT.list[${i}].name=this.value">${(c.aliases||[]).length?`<div class="ctals" title="表格里写成这些，也认得是这个人"><span>也叫</span>${c.aliases.map((a,k)=>`<span>${esc(a)}<b title="移除" onclick="rmAlso(${i},${k})">×</b></span>`).join('')}</div>`:''}</td>
        <td>${titleCell(c,i)}</td>
        <td>${provCell(c,i)}</td>
        <td><input class="ci" value="${esc(c.email)}" placeholder="邮箱" onchange="CT.list[${i}].email=this.value.trim()"></td>
        <td><input class="ci" value="${esc(c.phone||'')}" onchange="CT.list[${i}].phone=this.value"></td>
        <td><input class="ci" value="${esc(c.note||'')}" onchange="CT.list[${i}].note=this.value"></td>
        <td><select class="rsel ${rel(c)}" onchange="CT.list[${i}].relay=this.value;CT.list[${i}].forward=this.value==='to';this.className='rsel '+this.value;ctDirty()" title="${(c.groups||[]).some(p=>CT.provs.includes(p))?'转发给 '+(c.groups||[]).filter(p=>CT.provs.includes(p)).join('、')+' 时生效':'他还没有加入你的分组（按人名拆分时仍然可以直接发给他）'}">
          <option value="" ${rel(c)===''?'selected':''}>不参与</option><option value="to" ${rel(c)==='to'?'selected':''}>收件</option><option value="cc" ${rel(c)==='cc'?'selected':''}>抄送</option></select></td>
        <td class="ct-op">${!inG(c)?`<button class="btn sm pri" onclick="joinGroup(${i})">${ic('plus')}加入分组</button> `:''}<button class="btn sm ghost" onclick="delContact(${i})">删除</button></td></tr>`).join('')}
    </table></div>`:`<div class="ct-empty">${emptyBox(q?'联系人里没有匹配的联系人，可以在下面「从邮件里发现的常联系人」里找，或点「新增联系人」':CT.gf?'这个分组还没有人：在右上角搜索框里输入姓名，就能把联系人里的人加进来':'联系人还是空的：点「新增联系人」，或从下面的常联系人里加入')}</div>`}</div>
    <div class="panel"><div class="ph ct-sg">${ic('inbox')}<h2>从邮件里发现的常联系人</h2><span class="n">${CT.sugg.length} 人，还不在联系人里</span><span class="sp"></span>
      <button class="btn sm" style="${D.has_outlook||D.mail_kind==='demo'?'':'display:none'}" onclick="importOutlook(this)">${ic('book')}从 Outlook 联系人导入</button>
      ${CT.sugg.some(x=>x.count>=3)?`<button class="btn sm" onclick="addSuggAll(3)">全部加入（往来 3 封以上，${CT.sugg.filter(x=>x.count>=3).length} 人）</button>`:''}
      ${searchBox('sg_q',CT.sq,'搜索所有往来过的人',"CT.sq=this.value;renderContacts();keepFocus('sg_q');sgSearch()")}</div><div class="pb">
      ${sugg.length?sugg.map(({x,k})=>`<div class="mini" style="cursor:default;align-items:center">${av(x.name)}<div style="flex:1;min-width:0"><div class="s">${esc(x.name)} <span style="color:var(--sub);font-weight:400">&lt;${esc(x.email)}&gt;</span></div><div class="m">往来 ${x.count} 封 · 最近 ${fmtTime(x.last)}${x.groups.length?' · 可能负责 '+x.groups.join('、'):''}</div></div>
        <button class="btn sm" onclick="addPerson(${jsArg(x.email)})">加入</button></div>`).join(''):(known.length?emptyBox(`${known.map(c=>c.name||c.email).join('、')} 已经在联系人里了，在上面的联系人列表里搜索就能找到`):emptyBox(CT.sq?(CT.sres&&CT.sres.q===CT.sq?'邮件里没有和这个人的往来，可以点「从 Outlook 联系人导入」或「新增联系人」':'正在查找……'):'没有新的常联系人'))}</div></div>`;
}
function joinGroup(i){const c=CT.list[i],g=CT.gf;if(!c||!g)return;c.groups=[...new Set([...(c.groups||[]),g])];
  if(!rel(c)){c.relay='to';c.forward=true}   // 加进分组默认做收件人，这样给分组发邮件 / 转发时就有人收
  ctDirty();renderContacts();toast(`已把 ${c.name||c.email} 加进「${g}」`)}
function rel(c){return c.relay!==undefined?c.relay:(c.forward?'to':'')}
async function addSuggAll(min){const add=CT.sugg.filter(x=>x.count>=min);if(!add.length)return;
  if(!await uiConfirm(`把往来 ${min} 封以上的 ${add.length} 人加入联系人？`))return;
  CT.list.unshift(...add.map(x=>({name:x.name,title:'',groups:x.groups||[],email:x.email,phone:'',note:'',forward:false})));
  CT.sugg=CT.sugg.filter(x=>x.count<min);ctDirty();renderContacts();toast(`已加入 ${add.length} 人，可以接着补上岗位和分组`,5000)}
async function importOutlook(b){b.disabled=true;const r=await getJ('/api/directory/outlook')||{ok:false,error:OFFLINE};b.disabled=false;
  if(!r.ok)return toast(r.error,6000);const have=new Set(CT.list.map(c=>(c.email||'').toLowerCase()));
  const add=r.result.filter(x=>!have.has(x.email));if(!add.length)return toast(`Outlook 联系人里没有新的人（共 ${r.result.length} 人，都已在联系人里）`,5000);
  CT.list.unshift(...add.map(x=>({name:x.name,title:x.title||'',groups:[],email:x.email,phone:'',note:x.department||'',forward:false})));
  ctDirty();renderContacts();toast(`从 Outlook 导入了 ${add.length} 人`,5000)}
let SG_T=null;
function sgSearch(){clearTimeout(SG_T);const q=CT.sq.trim();if(!q){CT.sres=null;return}
  SG_T=setTimeout(async()=>{const r=await getJ('/api/people?q='+encodeURIComponent(q));if(!r||!r.ok||!CT||CT.sq.trim()!==q)return;
    CT.sres={q:CT.sq,list:r.result};const a=document.activeElement;renderContacts();if(a&&a.id==='sg_q')keepFocus('sg_q')},250)}
function addPerson(email){const x=(CT.sres&&CT.sres.list||[]).find(p=>p.email===email)||CT.sugg.find(p=>p.email===email);if(!x)return;
  CT.sugg=CT.sugg.filter(p=>p.email!==email);if(CT.sres)CT.sres.list=CT.sres.list.filter(p=>p.email!==email);
  ctDirty();CT.list.unshift({name:x.name,title:'',groups:CT.gf?[CT.gf]:(x.groups||[]),email:x.email,phone:'',note:'',forward:false});renderContacts();
  toast(`已加入${CT.gf?'「'+CT.gf+'」':'联系人'}，可以接着补上岗位`)}

/* ---------- 简单的 Markdown 显示（标题、列表、表格、加粗、出处编号） ---------- */
function mdHtml(src,cite){const L=String(src||'').replace(/\r/g,'').split('\n');let h='',list=false,tb=null;
  const inl=s=>{let x=esc(s).replace(/\*\*(.+?)\*\*/g,'<b>$1</b>');if(cite)x=x.replace(/\[(\d+)\]/g,(m,n)=>`<span class="cite" onclick="${cite}(${n})">${n}</span>`);return x};
  const endL=()=>{if(list){h+='</ul>';list=false}};const endT=()=>{if(tb){h+='<table>'+tb.map((r,i)=>`<tr>${r.map(c=>i?`<td>${inl(c)}</td>`:`<th>${inl(c)}</th>`).join('')}</tr>`).join('')+'</table>';tb=null}};
  for(const raw of L){const l=raw.trim();
    if(/^\|.*\|$/.test(l)){endL();const cells=l.slice(1,-1).split('|').map(c=>c.trim());if(cells.every(c=>/^:?-{2,}:?$/.test(c)))continue;(tb=tb||[]).push(cells);continue}endT();
    let m;if(m=l.match(/^(#{1,4})\s+(.*)/)){endL();const n=Math.min(m[1].length+1,5);h+=`<h${n}>${inl(m[2])}</h${n}>`;continue}
    if(m=l.match(/^(?:[-*•]|\d+[.、])\s+(.*)/)){if(!list){h+='<ul>';list=true}h+=`<li>${inl(m[1])}</li>`;continue}
    endL();if(l)h+=`<p>${inl(l)}</p>`}
  endL();endT();return h}
const mdPlain=s=>String(s||'').replace(/^#{1,4}\s+/gm,'').replace(/\*\*(.+?)\*\*/g,'$1').replace(/^\|?\s*:?-{2,}.*$/gm,'').replace(/^\|(.*)\|$/gm,(m,x)=>x.split('|').map(c=>c.trim()).join('　')).replace(/\n{3,}/g,'\n\n').trim();
const fileColor=e=>/xls|csv/.test(e)?'#15803d':/doc/.test(e)?'#2563eb':/ppt/.test(e)?'#c2410c':/pdf/.test(e)?'#dc2626':e==='note'?'#0f766e':e==='minutes'?'#7c3aed':'#64748b';
const fileTag=e=>e==='note'?'要点':e==='minutes'?'纪要':(e||'?').slice(0,4).toUpperCase();

/* ---------- 资料 ---------- */
let KB={items:null,src:'all',team:'',type:'',q:'',ask:{q:'',busy:false,res:null}};
async function kbView(){aiSeen('kb');const box=$('#v-kb');if(!KB.items){waiting(box,'kb','正在整理资料……');const r=await getJ('/api/kb');if(!r){box.innerHTML=emptyBox(OFFLINE);return}KB.items=r.result;KB.lib=r.library}renderKB()}
function kbFiltered(skip){const qq=KB.q.toLowerCase();return KB.items.filter(x=>(skip==='src'||KB.src==='all'||x.src===KB.src)&&(skip==='team'||!KB.team||(x.teams||[]).includes(KB.team))&&(skip==='type'||!KB.type||x.type===KB.type)&&(!qq||(x.name+x.subject+x.who+(x.snippet||'')).toLowerCase().includes(qq)))}
function renderKB(){const box=$('#v-kb');if(!box||view!=='kb')return;
  const cnt=(skip,f)=>kbFiltered(skip).filter(f).length;
  const it=(on,label,n,click)=>`<div class="it ${on?'on':''} ${n?'':'zero'}" onclick="${click}">${esc(label)}<em>${n}</em></div>`;
  const srcs=[['all','全部'],['minutes','邮件里的纪要'],['mail','邮件附件'],['meeting','会议要点'],['report','存下的报告']];
  const types=[...new Set(KB.items.map(x=>x.type))].sort((a,b)=>a==='其他'?1:b==='其他'?-1:0);
  const arr=kbFiltered();const show=arr.slice(0,120);
  const A=KB.ask;
  box.innerHTML=`<div class="kb"><div class="panel tree">
      <div class="h">来源</div>${srcs.map(([k,l])=>it(KB.src===k,l,cnt('src',x=>k==='all'||x.src===k),`KB.src='${k}';renderKB()`)).join('')}
      <div class="h">团队</div>${it(!KB.team,'全部',cnt('team',()=>1),`KB.team='';renderKB()`)}${(D.groups||[]).map(p=>it(KB.team===p,p,cnt('team',x=>(x.teams||[]).includes(p)),`KB.team=${jsArg(p)};renderKB()`)).join('')}
      <div class="h">类型</div>${it(!KB.type,'全部',cnt('type',()=>1),`KB.type='';renderKB()`)}${types.map(t=>it(KB.type===t,t,cnt('type',x=>x.type===t),`KB.type=${jsArg(t)};renderKB()`)).join('')}</div>
    <div class="panel" style="min-width:0"><div class="ph">${ic('folder')}<h2>资料</h2><span class="n" title="邮件附件、邮件里的会议纪要、会议要点、存下的报告会自动进来">${arr.length} 份</span><span class="sp"></span>
      ${searchBox('kb_q',KB.q,'搜文件名、主题、发件人',"KB.q=this.value;renderKB();keepFocus('kb_q')")}</div>
      ${show.map(x=>`<div class="fl" onclick="kbOpenItem(${jsArg(x.id)})"><span class="ft" style="background:${fileColor(x.ext)}">${esc(fileTag(x.ext))}</span><div class="bd"><div>${esc(x.name)}</div>
        <small>${x.src==='mail'?`邮件附件 · ${esc(x.who)} · ${fmtTime(x.time)} · 《${esc(midCut(x.subject,26))}》`:x.src==='minutes'?`邮件纪要 · ${esc(x.who)} · ${fmtTime(x.time)}${x.snippet?' · '+esc(midCut(x.snippet.replace(/\s+/g,' '),40)):''}`:x.src==='meeting'?`会议要点 · ${fmtTime(x.time)}`:`报告 · ${fmtTime(x.time)}`}</small></div>
        ${x.type!=='其他'?`<span class="tg">${esc(x.type)}</span>`:''}${(x.teams||[]).slice(0,2).map(t=>`<span class="tg pv2">${esc(t)}</span>`).join('')}
        ${x.src==='mail'?`<span class="fla"><button class="ibtn" title="用默认程序打开" onclick="event.stopPropagation();kbFile('open',${jsArg(x.msg_id)},${jsArg(x.name)})">${ic('open')}</button><button class="ibtn" title="看原邮件" onclick="event.stopPropagation();kbMail(${jsArg(x.msg_id)},${x.in_db!==false})">${ic('mail')}</button></span>`:x.src==='minutes'?`<span class="fla"><button class="ibtn" title="看原邮件" onclick="event.stopPropagation();kbMail(${jsArg(x.msg_id)},${x.in_db!==false})">${ic('mail')}</button></span>`:''}</div>`).join('')||`<div class="pb">${emptyBox('没有符合条件的资料')}</div>`}
      ${arr.length>show.length?`<div class="pb tipline">还有 ${arr.length-show.length} 份，搜一下或者缩小筛选范围</div>`:''}</div>
    <div class="panel kbask"><div class="ph">${ic('spark')}<h2>问资料</h2><span class="sp"></span>${A.res?`<a class="lnk" onclick="KB.ask={q:'',busy:false,res:null};renderKB()">清空</a>`:''}</div>
      <div class="pb"><textarea id="kb_ask" class="fin note" placeholder="比如：这周各团队的预算加起来是多少？上次和供应商定的交付日期是哪天？" onkeydown="if((event.metaKey||event.ctrlKey)&&event.key==='Enter')kbAsk()">${esc(A.q)}</textarea>
        <div style="display:flex;align-items:center;gap:8px;margin-top:8px"><span class="tipline">${kbLibLine()}</span><span class="sp" style="flex:1"></span><button class="btn sm pri" ${A.busy||!D.ai_enabled?'disabled':''} onclick="kbAsk()">${A.busy?'正在查……':'问一下'}</button></div>
        ${D.ai_enabled?'':'<div class="tipline" style="margin-top:6px">问资料需要先在「设置」里开启 AI</div>'}
        ${A.busy?`<div class="ans"><div class="spinner sm"></div> 正在翻资料，表格附件要从 Outlook 读出来，大约 20~60 秒……</div>`:''}
        ${A.res?`<div class="ans"><div class="md">${mdHtml(A.res.answer,'kbCite')}</div>
          ${A.res.sources.length?`<div class="srcs">${A.res.sources.map(s=>`<div class="src" onclick="kbCite(${s.n})"><span class="cite">${s.n}</span>${esc(s.title)}${s.kind==='mail'?` · ${esc(s.who||'')} ${fmtTime(s.time)}`:''}${(s.files||[]).length?` · 读了 ${esc(s.files.join('、'))}`:''}</div>`).join('')}</div>`:''}
          <div style="display:flex;gap:6px;margin-top:10px"><button class="btn sm" onclick="kbToReport()">${ic('pen')}拿去写报告</button><button class="btn sm ghost" onclick="navigator.clipboard.writeText(mdPlain(KB.ask.res.answer));toast('已复制')">复制</button></div></div>`:''}</div></div></div>`}
/* 资料库规模：问资料是在这里面找 */
function kbLibLine(){const L=KB.lib;if(!L||!L.cards)return'会读邮件正文、会议纪要、会议要点，和相关的表格附件';
  const t=`资料库 ${L.cards} 封邮件${L.sent?`（其中你发出的 ${L.sent} 封）`:''}，最早到 ${+L.first.slice(5,7)}月${+L.first.slice(8,10)}日${L.first.slice(0,4)!==String(new Date().getFullYear())?'（'+L.first.slice(0,4)+'年）':''}`;
  return esc(L.running&&L.msg?`${t} · ${L.msg}`:L.pending?`${t} · 还有 ${L.pending} 封等 AI 在后台整理`:L.later?`${t} · 更早的邮件先收了标题和开头，问到时会读全文`:t)}
async function kbAsk(){const t=$('#kb_ask');const q=(t?t.value:KB.ask.q).trim();if(!q)return toast('先写下要问什么');const A=KB.ask={q,busy:true,res:null};renderKB();aiStart('kb','问资料：'+q,()=>go('kb'));
  const r=await post('/api/kb/ask',{q});A.busy=false;if(!r.ok){toast('没问成：'+(r.error||''),6000)}else A.res=r.result;renderKB();aiEnd('kb',r.ok,view==='kb')}
function kbCite(n){const s=((KB.ask.res||{}).sources||[]).find(x=>x.n===n);if(!s)return;if(s.kind==='mail')kbMail(s.msg_id,s.in_db!==false);else kbDoc(s.kind,s.key)}
/* 原邮件还在本地记录里就在看板打开，已清理掉的（较早的纪要）在 Outlook 里打开 */
function kbMail(mid,inDb){$('#pvMask').classList.remove('on');if(inDb)openWork(mid,'reply');else openMsg(mid)}
function kbToReport(){const a=KB.ask.res;if(!a)return;RP.tab='other';RP.ask=`根据下面的资料写一份简短汇报：\n问题：${KB.ask.q}\n回答：${mdPlain(a.answer)}`;go('summary')}
function kbOpenItem(id){const x=KB.items.find(i=>i.id===id);if(!x)return;if(x.src==='mail'){if(/^(xlsx|xlsm|xls|et|csv|txt|md)$/.test(x.ext))return kbFile('preview',x.msg_id,x.name);return kbFile('open',x.msg_id,x.name)}kbDoc(x.src,x.key)}
async function kbFile(act,mid,name){if(act==='preview'){$('#pvMask').classList.add('on');$('#pvModal').innerHTML=`<div class="mh"><h3>${esc(name)}</h3><button class="x" onclick="$('#pvMask').classList.remove('on')">×</button></div><div class="wbwait"><div class="spinner"></div>正在从 Outlook 读取附件……</div>`}
  else toast('正在从 Outlook 读取附件……',2000);
  const r=await post('/api/kb/'+act,{msg_id:mid,name});
  if(!r.ok){if(act==='preview')$('#pvModal').querySelector('.wbwait').textContent='读取失败：'+r.error;else toast('打开失败：'+r.error,6000);return}
  if(act!=='preview')return toast('已用默认程序打开');
  if(r.result.text!=null){$('#pvModal').innerHTML=`<div class="mh"><h3>${esc(name)}</h3><span class="sp"></span><button class="x" onclick="$('#pvMask').classList.remove('on')">×</button></div><pre style="flex:1;overflow:auto;margin:12px 22px;white-space:pre-wrap">${esc(r.result.text)}</pre>`;return}
  if(r.result.unsupported){$('#pvMask').classList.remove('on');return kbFile('open',mid,name)}
  PV={...r.result,si:0,mid,kb:true};renderPreview()}
async function kbDoc(kind,key){const r=await post('/api/kb/doc',{kind,key});if(!r.ok)return toast(r.error);const d=r.result;$('#pvMask').classList.add('on');
  $('#pvModal').innerHTML=`<div class="mh"><div><h3>${esc(d.title)}</h3><div style="font-size:12px;color:var(--sub);margin-top:3px">${d.who?esc(d.who)+' · ':''}${fmtTime(d.time)}</div></div><span class="sp"></span>
    ${kind==='minutes'?`<button class="btn sm" onclick="kbMail(${jsArg(d.msg_id)},${d.in_db!==false})">${ic('mail')}看原邮件</button>`:''}
    ${kind==='report'?`<button class="btn sm" onclick="$('#pvMask').classList.remove('on');rpOpenSaved(${jsArg(key)})">${ic('pen')}在报告里打开</button>`:''}<button class="x" onclick="$('#pvMask').classList.remove('on')">×</button></div>
    <div class="md doc" style="flex:1;overflow:auto;padding:6px 26px 20px">${kind==='report'?mdHtml(d.text):`<pre style="white-space:pre-wrap;font:inherit">${esc(d.text)}</pre>`}</div>`}

/* ---------- 报告 ---------- */
const RP_TABS=[['daily','每日总结','sun','每天自动生成'],['week','周报','text','根据这周的待办和邮件写'],['meeting','会议纪要','video','从会议要点整理'],['teams','各团队汇总','users','各团队的情况合成一张表'],['other','其他文稿','pen','汇报、通知、方案'],['saved','存下的报告','folder','']];
let RP={tab:'week',days:7,offset:0,src:{},inc:{},org:'team',ask:'',drafts:{},busy:{},edit:false,saved:null};
function reportView(){const box=$('#v-summary');box.dataset.loaded='1';
  const tabs=RP_TABS.map(([k,l,icn,sub])=>`<div class="sc ${RP.tab===k?'on':''}" onclick="rpTab('${k}')"><div class="ic">${ic(icn)}</div><b>${l}${k==='saved'&&RP.saved?` <em>${RP.saved.length}</em>`:''}</b>${sub?`<small>${sub}</small>`:''}</div>`).join('');
  box.innerHTML=`<div class="scen">${tabs}</div><div id="rpBody"></div>`;
  if(RP.tab==='daily')return summaryView();
  if(RP.tab==='saved')return rpSavedView();
  rpMaker()}
function rpTab(k){RP.tab=k;RP.edit=false;SUMDATE='';reportView()}
const rpKey=()=>`${RP.tab}|${RP.days}|${RP.offset}`;
async function rpMaker(){aiSeen('rp:'+RP.tab);const el=$('#rpBody');const k=rpKey();
  if(!RP.src[k]){waiting(el,'mk-'+RP.tab,'正在整理这段时间的内容……');const r=await getJ(`/api/report/sources?days=${RP.days}&offset=${RP.offset}`);if(!r)return el.innerHTML=emptyBox(OFFLINE);RP.src[k]=r.result;
    const def={meeting:['meetings'],teams:['mails','files','waits'],other:['done','mails']}[RP.tab];RP.inc[k]=new Set(r.result.items.filter(x=>x.n&&(def?def.includes(x.k):x.on)).map(x=>x.k))}
  rpDraw()}
function rpDraw(){const el=$('#rpBody');if(!el)return;el.dataset.k='mk-'+RP.tab;const k=rpKey(),S=RP.src[k],inc=RP.inc[k];const dr=RP.drafts[RP.tab];const busy=RP.busy[RP.tab];
  const per=[['7|0','最近 7 天'],['7|7','再往前 7 天'],['30|0','最近 30 天']];
  const name=(RP_TABS.find(t=>t[0]===RP.tab)||[])[1];
  el.innerHTML=`<div class="mk"><div class="panel"><div class="ph"><h2>根据这些内容写</h2><span class="n">${esc(S.period)}</span><span class="sp"></span>
      <select class="sel" onchange="const [d,o]=this.value.split('|');RP.days=+d;RP.offset=+o;rpMaker()">${per.map(([v,l])=>`<option value="${v}" ${v===RP.days+'|'+RP.offset?'selected':''}>${l}</option>`).join('')}</select></div>
    ${S.items.map(x=>`<label class="mi ${x.n?'':'zero'}"><input type="checkbox" ${inc.has(x.k)?'checked':''} ${x.n?'':'disabled'} onchange="this.checked?RP.inc[rpKey()].add('${x.k}'):RP.inc[rpKey()].delete('${x.k}')"><div>${esc(x.label)}${x.sub?`<small>${esc(x.sub)}</small>`:''}</div></label>`).join('')}
    <div class="mi" style="display:block"><div class="tipline" style="margin-bottom:6px">按什么组织</div><div class="seg">${[['team','按团队'],['item','按事项'],['free','让 AI 定']].map(([v,l])=>`<span class="${RP.org===v?'on':''}" onclick="RP.org='${v}';rpDraw()">${l}</span>`).join('')}</div></div>
    <div class="mi" style="display:block"><div class="tipline" style="margin-bottom:6px">还有什么要求${RP.tab==='other'?'（写什么、给谁看）':'（可以不填）'}</div><textarea id="rp_ask" class="fin note" placeholder="${RP.tab==='other'?'比如：给领导写一段本季度各团队的进展，300 字以内':'比如：控制在一页以内；重点写落后的项目'}" oninput="RP.ask=this.value">${esc(RP.ask)}</textarea></div>
    <div class="ob"><span class="tipline">${D.ai_enabled?'':'需要先在「设置」里开启 AI'}</span><span class="sp"></span><button class="btn pri" ${busy||!D.ai_enabled?'disabled':''} onclick="rpWrite()">${ic('spark')}${busy?'正在写……':dr?'重新生成':'生成'+name}</button></div></div>
    <div class="panel"><div class="ph"><h2>${dr?esc(dr.title):name+'初稿'}</h2>${dr?`<span class="n">${fmtTime(dr.time)}${dr.model?' · '+esc(dr.model):''}${dr.savedKey?' · 已存到资料':''}</span>`:''}<span class="sp"></span>
      ${dr?`<div class="seg"><span class="${RP.edit?'':'on'}" onclick="rpSync();RP.edit=false;rpDraw()">看效果</span><span class="${RP.edit?'on':''}" onclick="RP.edit=true;rpDraw()">直接改</span></div>`:''}</div>
      ${busy?`<div class="wbwait"><div class="spinner"></div>AI 正在读这段时间的内容并起草，大约 30~90 秒……</div>`
        :dr?(RP.edit?`<textarea id="rp_text" class="rptext" oninput="RP.drafts[RP.tab].text=this.value;RP.drafts[RP.tab].dirty=true">${esc(dr.text)}</textarea>`:`<div class="md doc">${mdHtml(dr.text)}</div>`)
        :`<div class="pb">${emptyBox('在左边勾好内容，点「生成」。写好以后可以直接改，再存到资料或者写成邮件')}</div>`}
      ${dr&&!busy?`<div class="ob"><button class="btn sm" onclick="rpCopy()">复制</button><button class="btn sm" onclick="rpSave()">${ic('folder')}${dr.savedKey?'更新资料里的这份':'存到资料'}</button><span class="sp"></span><button class="btn sm pri" onclick="rpMail()">${ic('mail')}写成邮件…</button></div>`:''}</div></div>`}
function rpSync(){const t=$('#rp_text');if(t&&RP.drafts[RP.tab])RP.drafts[RP.tab].text=t.value}
async function rpWrite(){const k=rpKey(),tab=RP.tab;if(tab==='other'&&!RP.ask.trim())return toast('先在「还有什么要求」里写一下要写什么');
  RP.busy[tab]=true;rpDraw();aiStart('rp:'+tab,(RP_TABS.find(t=>t[0]===tab)||[])[1]||'报告',()=>{RP.tab=tab;go('summary')});const r=await post('/api/report/write',{kind:tab,days:RP.days,offset:RP.offset,include:[...RP.inc[k]],org:RP.org,ask:RP.ask});RP.busy[tab]=false;
  if(!r.ok){toast('没写成：'+(r.error||''),6000)}else{const old=RP.drafts[tab];RP.drafts[tab]={...r.result,savedKey:null};if(old&&old.dirty)toast('已重新生成，之前手改的内容被替换了',4000)}
  const here=view==='summary'&&RP.tab===tab;if(here){RP.edit=false;rpDraw()}aiEnd('rp:'+tab,r.ok,here)}
function rpCopy(){rpSync();navigator.clipboard.writeText(RP.drafts[RP.tab].text).then(()=>toast('已复制（Markdown 格式）'))}
async function rpSave(){rpSync();const d=RP.drafts[RP.tab];const m=d.text.match(/^#\s*(.+)/m);const r=await post('/api/report/save',{kind:RP.tab,title:m?m[1].trim():d.title,text:d.text,key:d.savedKey});
  if(!r.ok)return toast('存失败：'+r.error);d.savedKey=r.result.key;d.dirty=false;KB.items=null;RP.saved=null;toast('已存到资料');rpDraw()}
async function rpMail(){rpSync();const d=RP.drafts[RP.tab];const m=d.text.match(/^#\s*(.+)/m);const subject=m?m[1].trim():d.title;const body=mdPlain(d.text.replace(/^#\s*.+\n?/,''));
  await openNewMail();if(!NM)return;if((NM.subject||NM.body)&&!await uiConfirm('「写邮件」里还有一封没写完的，要用这份报告替换掉吗？',{ok:'替换'}))return;
  NM.subject=subject;NM.body=body;NM.saved=null;renderNewMail();nmSaveSoon();toast('已放进新邮件，填好收件人再放进草稿箱或发送')}
async function rpSavedView(){const el=$('#rpBody');if(!RP.saved){waiting(el,'saved');const r=await getJ('/api/reports');RP.saved=r?r.result:[]}
  el.innerHTML=`<div class="panel">${RP.saved.length?RP.saved.map(x=>`<div class="fl" onclick="rpOpenSaved(${jsArg(x.key)})"><span class="ft" style="background:#2563eb">${esc((x.kind_label||'报告').slice(0,2))}</span><div class="bd"><div>${esc(x.title)}</div><small>${esc(x.kind_label||'')} · ${fmtTime(x.time)} · ${esc(x.text.replace(/[#*|]/g,'').slice(0,60))}</small></div>
    <span class="fla" style="opacity:1"><button class="btn sm ghost" onclick="event.stopPropagation();rpDel(${jsArg(x.key)})">删除</button></span></div>`).join(''):`<div class="pb">${emptyBox('还没有存下的报告。写好周报或文稿后点「存到资料」')}</div>`}</div>`;
  const b=document.querySelector('.scen .sc.on b em');if(b)b.textContent=RP.saved.length}
async function rpOpenSaved(key){const r=await post('/api/report/get',{key});if(!r.ok||!r.result)return toast('找不到这份报告');const x=r.result;const tab=RP_TABS.some(t=>t[0]===x.kind)?x.kind:'other';
  RP.tab=tab;RP.drafts[tab]={text:x.text,title:x.title,time:x.time,model:'',savedKey:key};RP.edit=false;if(view!=='summary')go('summary');else reportView()}
async function rpDel(key){const x=(RP.saved||[]).find(r=>r.key===key);if(!await uiConfirm(`删除「${x?x.title:'这份报告'}」？\n只删 MindDesk 里存的这一份，删除后无法恢复。`,{ok:'删除',danger:true}))return;
  await post('/api/report/delete',{key});RP.saved=null;KB.items=null;rpSavedView()}

/* ---------- 每日总结 ---------- */
let SUMDATE='';
async function summaryView(busy){
  $('#v-summary').dataset.loaded='1';const box=$('#rpBody')||$('#v-summary');busy=busy||SUM_BUSY;if(!busy)aiSeen('sum');box.dataset.k='daily';
  if(busy){box.innerHTML=`<div class="panel"><div class="empty" style="padding:80px 0">${ic('spark')}${D.ai_enabled?'AI 正在阅读今天的邮件和待办，撰写总结……（约 30~60 秒）':'正在生成总结……'}</div></div>`;return}
  if(SUMDATE)return summaryDetail(SUMDATE);
  if(!box.innerHTML.trim())box.innerHTML='<div class="wbwait"><div class="spinner"></div>正在读取……</div>';
  const list=await getJ('/api/summaries');if(!list){box.innerHTML=emptyBox(OFFLINE);box.dataset.loaded='';return}
  const today=new Date();const tk=`${today.getFullYear()}-${pad(today.getMonth()+1)}-${pad(today.getDate())}`;
  const hasToday=list.some(x=>x.date===tk);
  const card=x=>{if(x.type==='week')return weekCard(x);const d=new Date(x.date+'T12:00:00');const s=x.stats||{};
    return `<div class="item" style="cursor:pointer;padding:16px 18px" onclick="SUMDATE=${jsArg(x.date)};summaryView()">
      <div style="width:58px;text-align:center;flex:none"><div style="font-size:26px;font-weight:700;line-height:1">${d.getDate()}</div><div style="font-size:12px;color:var(--sub);margin-top:4px">${d.getMonth()+1}月 周${WD[d.getDay()]}</div></div>
      <div class="body"><div class="tt" style="cursor:pointer">${esc(x.headline||'（无总览）')}</div>
        ${x.focus&&x.focus.length?`<div class="meta">${x.focus.map((f,i)=>`<span>${i+1}. ${esc(f)}</span>`).join('')}</div>`:''}
        <div class="meta">${s.overdue?`<span class="due over">逾期 ${s.overdue}</span>`:''}${s.today?`<span class="due today">今天到期 ${s.today}</span>`:''}<span>待转发 ${s.forward||0}</span><span>未完成 ${s.open||0}</span>
          <span>${x.model?esc(x.model):'规则生成'} · ${fmtTime(x.time)}</span>${x.sent?'<span style="color:var(--greenInk)">已发到邮箱</span>':''}${x.draft_id?'<span style="color:var(--greenInk)">已在草稿箱</span>':''}</div></div>
      <div class="right"><span class="btn sm ghost">查看详情 ›</span></div></div>`};
  box.innerHTML=`<div class="panel"><div class="ph"><span class="n">共 ${list.length} 天 · 每天 ${esc((D.briefing_time||'09:00'))} 自动生成</span><span class="sp"></span>
     <button class="btn sm" onclick="genWeek()">${ic('cal')}生成本周总结</button><button class="btn sm pri" onclick="genSummary()">${ic('spark')}${hasToday?'重新生成今天的':'生成今天的总结'}</button></div>
     <div class="pb">${list.length?list.map(card).join(''):emptyBox('还没有总结，点右上角生成今天的')}</div></div>`;
}
async function summaryDetail(date){
  const box=$('#rpBody')||$('#v-summary');
  const r=await getJ('/api/summary?date='+encodeURIComponent(date))||{};
  if(!r.time){SUMDATE='';return summaryView()}
  const today=new Date();const isToday=date===`${today.getFullYear()}-${pad(today.getMonth()+1)}-${pad(today.getDate())}`;
  box.innerHTML=`<div class="panel"><div class="ph"><button class="btn sm ghost" onclick="SUMDATE='';summaryView()">‹ 返回列表</button><h2 style="margin-left:6px">${date.slice(5).replace('-','月')}日</h2>
    <span class="n">生成于 ${fmtTime(r.time)}${r.model?' · '+esc(r.model):' · 规则生成'}${r.sent?' · 已发到邮箱':''}</span><span class="sp"></span>
    ${isToday?`<button class="btn sm" onclick="genSummary()">${ic('refresh')}重新生成</button><button class="btn sm" onclick="summaryDraft(this)">${ic('mail')}存到草稿箱</button>`:''}
    <button class="btn sm pri" onclick="summarySend(this,'${date}')" ${D.mail_ready?'':'disabled title="请先在设置里配置发信邮箱"'}>${ic('send')}发到我的邮箱</button></div>
    ${r.error?`<div class="note" style="margin:0 18px 12px">AI 生成失败，已用规则生成：${esc(r.error)}</div>`:''}${r.send_error?`<div class="note" style="margin:0 18px 12px">发送到邮箱失败：${esc(r.send_error)}</div>`:''}</div>
    <div id="sumBody" style="margin-top:-6px">${r.html||''}</div>`;
  box.querySelectorAll('[data-mid]').forEach(a=>a.onclick=()=>openMsg(a.dataset.mid));
}
let SUM_BUSY=false;
async function genSummary(){if(SUM_BUSY)return;SUM_BUSY=true;summaryView(true);aiStart('sum','今天的总结',()=>{RP.tab='daily';go('summary')});
  const r=await post('/api/summary');SUM_BUSY=false;if(!r.ok)toast('失败：'+r.error,6000);const here=view==='summary'&&RP.tab==='daily';aiEnd('sum',r.ok,here);if(!here)return;
  const t=new Date();SUMDATE=`${t.getFullYear()}-${pad(t.getMonth()+1)}-${pad(t.getDate())}`;summaryView()}
async function summaryDraft(b){b.disabled=true;const r=await post('/api/summary/draft');b.disabled=false;toast(r.ok?'每日总结已存入草稿箱（收件人是你自己）':('失败：'+r.error),5000)}
async function summarySend(b,date){if(!await uiConfirm(`用发信邮箱把这份总结发到 ${D.my_email||'你的邮箱'}？`))return;b.disabled=true;const r=await post('/api/summary/send',{date});b.disabled=false;
  toast(r.ok?('已发送到 '+r.result.to):('发送失败：'+r.error),6000);if(r.ok)summaryDetail(date)}

/* ---------- 附件快速预览 ---------- */
function fileBtns(name,prov){const x=/\.(xlsx|xlsm|xls|et|csv)$/i.test(name);
  return `<span style="display:flex;gap:4px;margin-left:8px;flex:none">${x?`<button class="btn sm" onclick="event.preventDefault();event.stopPropagation();previewFile(${jsArg(name)},${jsArg(prov||null)})">预览</button>`:''}<button class="btn sm ghost" onclick="event.preventDefault();event.stopPropagation();openFileExt(${jsArg(name)},${jsArg(prov||null)})">打开</button></span>`}
let PV=null;
/* 草稿里的附件：表格点开就能看 */
const isTable=n=>/\.(xlsx|xlsm|xls|et|csv)$/i.test(n);
const inText=f=>/^正文里的表格（.*\.xlsx$/.test(f);      // 和 bodytable.is_piece 一致：放在正文下面的表，不是附件
const attLinks=(files,mid,g)=>files.map(f=>isTable(f)&&mid?`<a class="lnk" title="看表格内容" onclick="event.stopPropagation();previewFile(${jsArg(f)},${jsArg(g||null)},{mid:${jsArg(mid)},draft:true})">${inText(f)?'正文下面的表格':esc(f)}</a>`:inText(f)?'正文下面的表格':esc(f)).join('、');
/* 自动处理没做成、没发出去：写清原因、在哪张表的哪几行，点一下就看那几行 */
function autoNote(n,mid,did){if(!n)return '';const w=n.where||[],cut=t=>t.replace(/[。；]+$/,''),ms=Object.entries(n.missed||{});
  const miss=ms.length?`<div class="whyno">${ic('info')}<div><b>还有 ${ms.length} 份没写草稿</b>${ms.map(([g,t])=>`<div class="whyat">${esc(g)}：<span>${esc(cut(t))}</span></div>`).join('')}<div class="whydo"><span>表里有他们的数据。</span> ${view==='work'&&FP&&String(FP.msg_id)===String(mid)?`<a class="lnk" onclick="fwdRedoNow()">重新拆分，把这几份勾上再生成</a>`:`<a class="lnk" onclick="openWork(${jsArg(mid)},'split')">打开这封邮件，点「重新拆分」补上</a>`}</div></div></div>`:'';
  if(!n.text)return miss;
  return `<div class="whyno">${ic('info')}<div><b>${n.fail?'没有自动做成':did?'有几份没有自动发':'没有自动发'}</b>：<span>${esc(cut(n.text))}</span>
    ${w.map(x=>`<div class="whyat"><span>《${esc(x.file)}》</span><span>工作表「${esc(x.sheet)}」</span>${(x.rows||[]).length?`<span>第 ${x.rows.slice(0,5).join('、')}${x.rows.length>5?' 等':''} 行</span>`:''}：<span>${esc(x.text)}</span>${isTable(x.file)?` <a class="lnk" onclick="previewFile(${jsArg(x.file)},null,${esc(JSON.stringify({mid,sheet:x.sheet,rows:x.rows||[],text:x.text,value:ownVal(x)}))})">${(x.rows||[]).length?'看这几行':'看这张表'}</a>`:''}${ownSel(mid,ownVal(x),x.to||'',x.file)}</div>`).join('')}
    ${view==='work'?'':askFixHtml(mid)}<div class="whydo">${n.next?esc(n.next):n.fail?'打开这封邮件，可以手动拆分或换一列来拆':'草稿已经写好，看过没问题就点「发送」'+(ms.length||!w.length?'':'，以后同样的情况就不用再看')}</div></div></div>`+miss}
/* 表里的某个写法归谁：哪儿看到疑问就在哪儿改。选完马上重拆，草稿里的附件跟着换，以后同类的表都这样 */
const ownVal=w=>w.value||((/列写着「(.+?)」/.exec(w.text||'')||[])[1]||'');
const ownNames=mid=>{const t=FP&&String(FP.msg_id)===String(mid)&&FP.targets||D.groups||[];return [...t].sort((a,b)=>D.groups.includes(b)-D.groups.includes(a))};
function ownSel(mid,v,to,file){return v?`<label class="ownsel">${to===undefined?'改成归':'归'} <select class="sel" aria-label="${esc(v)} 归谁" onchange="ownPick(${jsArg(mid)},${jsArg(v)},this,${jsArg(file||null)})">${to?'':`<option value="" selected disabled>${to===''?'没发给谁':'选一个'}</option>`}${ownNames(mid).map(p=>`<option value="${esc(p)}" ${p===to?'selected':''}>${esc(p)}</option>`).join('')}<option value="忽略">不发给谁</option></select></label>`:''}
let OWN_BUSY=false;
async function ownPick(mid,v,el,file){const g=el.value;if(!g)return;const same=FP&&String(FP.msg_id)===String(mid)&&view==='work';
  if(same&&FP.items&&!FP.done){setVal(file||((FP.owners||[]).find(o=>o.value===v)||{}).file,v,g);return resplit()}      // 草稿还没写：和「拆分检查」里改一样
  if(OWN_BUSY){renderOwn(mid);return toast('上一个还在改，稍等一下')}
  el.disabled=true;if(!await ownSet(mid,v,g)){el.disabled=false;el.selectedIndex=0}}
const renderOwn=mid=>{if(FP&&String(FP.msg_id)===String(mid)&&view==='work')renderWork()};
async function ownSet(mid,v,g,back){OWN_BUSY=true;toast('正在重新拆分，换上新附件…',20000);
  const r=await post('/api/forward/owner',back?{msg_id:mid,value:v,back}:{msg_id:mid,value:v,group:g});OWN_BUSY=false;
  if(!r.ok){toast('没有改成：'+r.error,9000);return null}
  const x=r.result,l=a=>a.join('、'),say=back?'已撤销':x.now?`「${v}」${x.n} 行已算到${x.now}`:`「${v}」${x.n} 行不发给谁`;
  const more=[x.changed.length?`${l(x.changed)}的草稿已换上新附件`:'',...oldSay(x),x.made.length?`补写了${l(x.made)}的草稿`:'',x.sent.length?`${l(x.sent)}已经发出，那封没有变`:'',x.empty.length?`${l(x.empty)}那封已经没有数据，请到草稿箱删掉`:'',
    ...Object.entries(x.fail).map(([k,w])=>`${k}的草稿没有换成，先别发这一封，可以再选一次重试：${w}`),...Object.entries(x.none).map(([k,w])=>`${k}没有写草稿：${w}`),back?'':'以后同类的表都这样'].filter(Boolean).join('；');
  if(PV&&PV.mark&&PV.mark.value===v&&String(PV.mid)===String(mid)&&$('#pvMask').classList.contains('on')){PV.mark.ok=back?'':say+'；'+more;PV.mark.to=x.now;renderPreview()}
  if(FP&&String(FP.msg_id)===String(mid)){const chat=FP.chat;FPS.delete(mid);if(view==='work'){await loadSplit(mid);if(FP&&String(FP.msg_id)===String(mid)&&FP.items){FP.chat=chat;renderWork()}}}
  if(view==='rules'){RU.hist={};await ruLoadHist(true)}
  back?toast(`${say}。${more}`,6000):toastBack(`${say}。${more}`,()=>ownSet(mid,v,'',x.back),12000);return x}
/* 这封里和对象名字写法不一样的，各归了谁 */
const OWN_BY={you:'你定的',ai:'AI 判断的，没经你确认',name:'按联系人里的别名',none:'认不出'};
function ownHtml(l){if(!l||!l.length)return '';const no=l.filter(o=>!o.to&&o.by!=='you'),mid=FP.msg_id;
  return `<details class="ownall" ${FP.ownOpen?'open':''} ontoggle="if(FP)FP.ownOpen=this.open"><summary>${no.length?`有 ${no.length} 个写法没发给任何人：${esc(no.slice(0,3).map(o=>o.value).join('、'))}${no.length>3?' 等':''}`:`表里 ${l.length} 个写法各归了谁`}</summary>
    ${l.map(o=>`<div class="ownr"><b>${esc(o.value)}</b><span>${o.n} 行</span>${ownSel(mid,o.value,o.to,o.file)}<span>${o.to||o.by!=='name'?OWN_BY[o.by]:'不在你的对象里'}</span>${o.rows.length?`<a class="lnk" onclick="previewFile(${jsArg(o.file)},null,${esc(JSON.stringify({mid,sheet:o.sheet,rows:o.rows,text:`写着「${o.value}」`,value:o.value,to:o.to}))})">看这几行</a>`:''}</div>`).join('')}</details>`}
async function previewFile(name,prov,at={}){const mid=at.mid||FP.msg_id;$('#pvMask').classList.add('on');
  $('#pvModal').innerHTML=`<div class="mh"><h3>${esc(name)}</h3><button class="x" onclick="$('#pvMask').classList.remove('on')">×</button></div><div style="padding:60px;text-align:center;color:var(--sub)">正在读取……</div>`;
  const r=await post('/api/file/preview',{msg_id:mid,name,group:prov,draft:!!at.draft,rows:at.rows||[]});
  if(!r.ok){$('#pvModal').querySelector('div:last-child').textContent='预览失败：'+r.error;return}
  const si=Math.max(0,r.result.sheets.findIndex(s=>s.name===at.sheet));PV={...r.result,si,prov,mid,draft:!!at.draft,mark:(at.rows||[]).length?{si,rows:new Set(at.rows),list:at.rows,text:at.text||'',value:at.value||'',to:at.to}:null};renderPreview();
  const m=$('#pvModal tr.pvhit');if(m)m.scrollIntoView({block:'center'})}
function renderPreview(){const sh=PV.sheets[PV.si];
  const tabs=PV.sheets.map((x,i)=>`<span class="fchip ${i===PV.si?'on':''}" onclick="PV.si=${i};renderPreview()">${esc(x.name)} <span style="opacity:.7">${x.total} 行</span></span>`).join('');
  let table=emptyBox('这个工作表没有内容');
  const mk=PV.mark&&PV.mark.si===PV.si?PV.mark.rows:null;
  if(sh&&sh.rows.length){const all=PV.showHidden||!!mk;const hc=new Set(sh.hcols||[]);
    const rows=sh.rows.filter(r=>all||!r.h);const cidx=sh.rows[0].c.map((_,i)=>i).filter(i=>all||!hc.has(i));
    const cell=(r,i)=>`<td${r.h||hc.has(i)?' style="color:var(--sub);background:var(--panel2)"':''}>${esc(r.c[i]||'')}</td>`;
    table=rows.length?`<table class="pvt"><thead><tr><th>#</th>${cidx.map(i=>`<th>${esc(rows[0].c[i]||'')}</th>`).join('')}</tr></thead><tbody>${rows.slice(1).map(r=>`<tr${mk&&mk.has(r.r)?' class="pvhit"':''}><td class="rn">${r.r}${r.h?' 隐':''}</td>${cidx.map(i=>cell(r,i)).join('')}</tr>`).join('')}</tbody></table>`:emptyBox('这个工作表的内容都被隐藏了')}
  const nh=sh?(sh.hidden_rows||0):0,nc=sh?(sh.hcols||[]).length:0;
  const hidBar=(nh||nc)?`<label style="font-size:12px;color:var(--sub);display:flex;align-items:center;gap:6px;margin:10px 22px 0"><input type="checkbox" ${PV.showHidden?'checked':''} onchange="PV.showHidden=this.checked;renderPreview()">显示发件人隐藏的 ${nh?nh+' 行':''}${nh&&nc?'、':''}${nc?nc+' 列':''}（Excel 里默认看不到，灰色标出）</label>`:'';
  const nl=sh?[sh.lost?`上面 ${sh.lost} 行`:'',sh.lost_cols?`左边 ${sh.lost_cols} 列`:''].filter(Boolean).join('、'):'';
  const lost=nl?`<div class="whyno" style="margin:10px 22px 0">${ic('info')}<div>这个工作表存的冻结位置不对，用 Excel、WPS 打开时${nl}看不到，也滚不出来。打开后点「视图」→「取消冻结窗格」，再滚到最上面就有了。</div></div>`:'';
  $('#pvModal').innerHTML=`<div class="mh"><div><h3>${esc(PV.name)}</h3><div style="font-size:12px;color:var(--sub);margin-top:3px">${PV.prov?`拆分给 ${esc(PV.prov)} 的文件 · `:''}共 ${PV.sheets.length} 个工作表${sh&&sh.truncated?` · 只显示前 ${sh.rows.length} 行`:''}</div></div>
     <span class="sp"></span>${PV.noOpen?'':`<button class="btn sm" onclick="openFileExt(${jsArg(PV.name)},${jsArg(PV.prov||null)},PV)">${ic('open')}用 WPS / Excel 打开</button>`}<button class="x" onclick="$('#pvMask').classList.remove('on')">×</button></div>
    ${PV.sheets.length>1?`<div style="padding:10px 22px 0;display:flex;gap:6px;flex-wrap:wrap">${tabs}</div>`:''}${mk&&PV.mark.text?`<div class="whyno" style="margin:10px 22px 0">${ic('info')}<div>标黄的第 ${PV.mark.list.join('、')} 行：${esc(PV.mark.text)}${PV.mark.ok?`<div class="ownok">${esc(PV.mark.ok)}</div>`:''}${PV.mark.value?ownSel(PV.mid,PV.mark.value,PV.mark.to,PV.name):''}</div></div>`:''}${lost}${hidBar}
    <div style="flex:1;overflow:auto;margin:12px 22px 18px;border:1px solid var(--line);border-radius:10px">${table}</div>`}
async function openFileExt(name,prov,pv){if(PV&&PV.kb)return kbFile('open',PV.mid,name);const r=await post('/api/file/open',{msg_id:pv?pv.mid:FP.msg_id,name,group:prov,draft:!!(pv&&pv.draft)});if(!r.ok)toast(r.error);else toast('已用默认程序打开')}

function hsBadges(list,compact){if(!list||!list.length)return '';
  return `<div class="hsrow">${list.map(h=>{const st=h.sent?'sent':(h.draft?'draft':'');
    const txt=h.label+(h.groups&&h.groups.length&&!compact?' '+h.groups.join('、'):'')+(h.sent?'':(h.draft?' · 草稿':''));
    return `<span class="hs ${st}" title="${h.groups&&h.groups.length?esc(h.groups.join('、'))+' · ':''}${h.outlook?'在 Outlook 里处理的':''}${h.sent?'已发送':'草稿在草稿箱，尚未发送'}">${h.sent?ic('check'):''}${esc(txt)}</span>`}).join('')}</div>`}

/* ---------- 胶囊式收件人选择器 ---------- */
let PEOPLE=null;const RCP={},RCP_ASKED=new Set();
async function loadPeople(){if(PEOPLE)return PEOPLE;RCP_ASKED.clear();const r=await getJ('/api/directory?all=1')||{};if(r.contacts)DIR=r.contacts;
  const seen=new Set();PEOPLE=[];
  (r.contacts||[]).forEach(c=>{if(c.email&&!seen.has(c.email)){seen.add(c.email);PEOPLE.push({name:c.name,email:c.email,title:c.title||'',provs:c.groups||[],src:'dir',count:999})}});
  (r.suggestions||[]).forEach(c=>{if(!seen.has(c.email)){seen.add(c.email);PEOPLE.push({name:c.name,email:c.email,title:'',provs:[],src:'mail',count:c.count})}});
  return PEOPLE}
const mailRe=/^[\w.+-]+@[\w-]+(\.[\w-]+)+$/;
function personOf(e){const k=String(e).toLowerCase();return (PEOPLE||[]).find(p=>p.email.toLowerCase()===k)||(CP&&CP.info.participants.find(p=>p.email===e))||null}
function rcpHtml(key,ph){return `<div class="rcp" data-key="${key}" onclick="this.querySelector('input').focus()"></div>`}
function mountRecips(root){(root||document).querySelectorAll('.rcp').forEach(el=>{const key=el.dataset.key;const def=RCP[key];if(!def)return;drawRcp(el,def)})}
function drawRcp(el,def){const list=def.get(),more=def.more||[];
  el.innerHTML=list.map((e,i)=>{const p=personOf(e)||more.find(p=>p.email===e);return `<span class="cp ${p?'':'ext'}" title="${esc(e)}${list.length>1||rcpKin(el.dataset.key)?'\n按住可以拖动':''}">${av(p?p.name:e)}${esc(p&&p.name?p.name:e)}${p&&p.name?`<em>${esc(p.title||'')}</em>`:''}${def.ext&&isExt(e)?'<i class="auext">外部</i>':''}<b onclick="event.stopPropagation();rcpRemove('${el.dataset.key}',${i})">×</b></span>`}).join('')
    +`<input ${def.label?`aria-label="${esc(def.label)}"`:''} autocomplete="off" placeholder="${list.length?'':esc(def.ph||'输入姓名或邮箱搜索')}"><div class="dd"></div>`;
  const inp=el.querySelector('input'),dd=el.querySelector('.dd');let hl=0,opts=[];
  /* 名单里只有最近的人：没几个对得上时，再去更早的邮件里找，找到就补进名单 */
  const older=q=>{clearTimeout(el._t);if(q.length<2||mailRe.test(q)||opts.length>2||RCP_ASKED.has(q))return;el._t=setTimeout(async()=>{RCP_ASKED.add(q);const r=await getJ('/api/people?q='+encodeURIComponent(q));
    const add=(r&&r.result||[]).filter(x=>!(PEOPLE||[]).some(p=>p.email===x.email));if(!add.length||!PEOPLE)return;add.forEach(x=>PEOPLE.push({name:x.name,email:x.email,title:'',provs:[],src:'mail',count:x.count}));
    if(document.activeElement===inp&&inp.value.trim().toLowerCase()===q)show()},250)};
  const all=()=>(PEOPLE||[]).concat([...(CP&&CP.info.participants||[]),...more].filter(p=>!(PEOPLE||[]).some(x=>x.email===p.email)).map(p=>({...p,title:p.title||'',provs:[],src:'mail',count:p.count||0})));
  const show=()=>{const q=inp.value.trim().toLowerCase();const cur=def.get();
    let pool=all();
    pool=pool.filter(p=>!cur.includes(p.email));
    if(q)opts=pool.filter(p=>(p.name+p.email+p.title+(p.provs||[]).join('')).toLowerCase().includes(q)).sort((a,b)=>(b.name.toLowerCase().startsWith(q)?1:0)-(a.name.toLowerCase().startsWith(q)?1:0)||b.count-a.count).slice(0,12);
    else opts=pool.sort((a,b)=>b.count-a.count).slice(0,12);
    const isMail=mailRe.test(inp.value.trim());
    hl=Math.min(hl,Math.max(opts.length-1,0));
    dd.innerHTML=(q?'':'<div class="gh">常用联系人</div>')+opts.map((p,i)=>`<div class="op ${i===hl?'hl':''}" data-i="${i}">${av(p.name)}<div class="opt"><div><b>${esc(p.name)}</b><span>${esc([p.title,(p.provs||[]).join('、')].filter(Boolean).join(' · ')||(p.src==='mail'?'邮件往来 '+p.count+' 封':''))}</span></div><small title="${esc(p.email)}">${esc(p.email)}</small></div></div>`).join('')
      +(isMail&&!opts.some(o=>o.email===inp.value.trim().toLowerCase())?`<div class="op" data-mail="1">${ic('mail')}<span>使用 ${esc(inp.value.trim())}</span></div>`:'')
      +(!opts.length&&!isMail?'<div class="gh">没有找到，可以直接输入完整邮箱</div>':'');
    dd.classList.add('on');if(q)older(q);
    /* 只亮一个：鼠标移到哪，键盘就从哪接着选 */
    dd.querySelectorAll('.op').forEach(o=>o.onmousemove=()=>{if(o.classList.contains('hl'))return;dd.querySelectorAll('.op.hl').forEach(x=>x.classList.remove('hl'));o.classList.add('hl');if(o.dataset.i)hl=+o.dataset.i});
    dd.querySelectorAll('.op').forEach(o=>o.onmousedown=ev=>{ev.preventDefault();if(o.dataset.mail)add(inp.value.trim().toLowerCase());else add(opts[+o.dataset.i].email)})};
  const seen=()=>{const o=dd.querySelector('.op.hl');if(o)o.scrollIntoView({block:'nearest'})};
  const add=e=>{let l=def.get();if(e&&!l.includes(e)){if(def.one)l=[];l.push(e);def.set(l)}const key=el.dataset.key;drawRcp(el,def);const ni=el.querySelector('input');ni.focus();def.changed&&def.changed()};
  /* 打了字没点选就去保存：写的是完整邮箱、或者只对得上一个人的姓名，直接算上；剩下认不出的原样还回来 */
  el.rcpTake=()=>{const v=inp.value.trim();if(!v)return '';const ps=all(),l=def.get(),one=t=>{t=t.trim();if(mailRe.test(t))return t.toLowerCase();const h=[...new Set(ps.filter(p=>p.name===t).map(p=>p.email))];return h.length===1?h[0]:''};
    const bad=[],got=one(v)?[one(v)]:v.split(/[,，;；、]+/).filter(t=>t.trim()).flatMap(t=>{if(one(t))return [one(t)];const w=t.trim().split(/\s+/).map(one);if(w.every(Boolean))return w;bad.push(t.trim());return []});
    const n=[...new Set([...l,...got])];def.set(def.one?n.slice(-1):n);drawRcp(el,def);el.querySelector('input').value=bad.join('、');return bad.join('、')};
  inp.onfocus=show;inp.oninput=ev=>{hl=0;if(ev.isComposing)return dd.classList.remove('on');show()};   // 拼音还没选字时先不弹名单，免得和输入法的候选框叠在一起
  inp.addEventListener('compositionend',()=>{hl=0;show()});inp.onblur=()=>setTimeout(()=>dd.classList.remove('on'),120);
  inp.onkeydown=ev=>{if(ev.isComposing)return;
    if(ev.key==='ArrowDown'){hl=Math.min(hl+1,opts.length-1);show();seen();ev.preventDefault()}
    else if(ev.key==='ArrowUp'){hl=Math.max(hl-1,0);show();seen();ev.preventDefault()}
    else if(ev.key==='Enter'||ev.key===','||ev.key==='，'||ev.key===';'){const v=inp.value.trim().toLowerCase();ev.preventDefault();
      if(mailRe.test(v))add(v);else if(opts[hl])add(opts[hl].email)}
    else if(ev.key==='Backspace'&&!inp.value){const l=def.get();if(l.length){l.pop();def.set(l);drawRcp(el,def);el.querySelector('input').focus();def.changed&&def.changed()}}}}
/* 保存前把还没点选的字收进来；有认不出的就停下来说明 */
function rcpDone(...keys){for(const k of keys){const el=document.querySelector(`.rcp[data-key="${k}"]`),bad=el&&el.rcpTake?el.rcpTake():'';
  if(bad){toast(`认不出「${bad}」。从名单里选，或者写完整邮箱`,5000);el.querySelector('input').focus();return false}}return true}
/* 按住人名拖：在一栏里换先后，或者在同一封的收件人、抄送之间挪。所有选人框共用 */
const rcpKin=k=>{const m=/^(nm)([pc])(\d+)$/.exec(k)||/^(.+_)(to|cc)$/.exec(k);return !m?'':m[1]+(m[3]||'')};      // 同一封的收件人和抄送是一家：cp_to/cp_cc、nmp0/nmc0
function rcpMove(from,to,e,before){const a=RCP[from],b=RCP[to];if(!a||!b)return false;const src=[...a.get()],i=src.indexOf(e);if(i<0||before===e)return false;src.splice(i,1);
  const dst=(from===to?src:[...b.get()]).filter(x=>x!==e),j=before==null?-1:dst.indexOf(before);dst.splice(j<0?dst.length:j,0,e);
  if(from===to&&dst.join()===a.get().join())return false;if(from!==to)a.set(src);b.set(dst);
  document.querySelectorAll('.rcp').forEach(el=>{const k=el.dataset.key;if(k===from||k===to)drawRcp(el,RCP[k])});new Set([a.changed,b.changed]).forEach(f=>f&&f());return true}
document.addEventListener('pointerdown',ev=>{const cp=ev.target.closest&&ev.target.closest('.rcp .cp');if(!cp||ev.button||ev.pointerType==='touch'||ev.target.closest('b'))return;
  const box=cp.closest('.rcp'),key=box.dataset.key,def=RCP[key];if(!def)return;const e=def.get()[[...box.querySelectorAll('.cp')].indexOf(cp)],kin=rcpKin(key),x0=ev.clientX,y0=ev.clientY;if(!e||!kin&&def.get().length<2)return;
  let ghost=null,at=null,r=null;
  const clean=()=>document.querySelectorAll('.rcp.drop,.rcp .cp.pre,.rcp .cp.post').forEach(n=>n.classList.remove('drop','pre','post'));
  const move=m=>{if(!ghost){if(Math.hypot(m.clientX-x0,m.clientY-y0)<5)return;if(!cp.isConnected)return end();r=cp.getBoundingClientRect();if(box.contains(document.activeElement))document.activeElement.blur();
      ghost=cp.cloneNode(true);ghost.className+=' cpghost';ghost.style.width=r.width+'px';document.body.append(ghost);cp.classList.add('lift');document.body.classList.add('rcpdrag')}
    m.preventDefault();ghost.style.transform=`translate(${r.left+m.clientX-x0}px,${r.top+m.clientY-y0}px)`;clean();at=null;
    const under=document.elementFromPoint(m.clientX,m.clientY),b=under&&under.closest('.rcp'),k=b&&b.dataset.key;if(!b||!RCP[k]||k!==key&&(!kin||rcpKin(k)!==kin))return;
    const cs=[...b.querySelectorAll('.cp')],i=cs.findIndex(c=>{const q=c.getBoundingClientRect();return m.clientY<q.top||m.clientY<=q.bottom&&m.clientX<q.left+q.width/2});
    at={key:k,before:i<0?null:RCP[k].get()[i]};b.classList.add('drop');if(i>=0)cs[i].classList.add('pre');else if(cs.length)cs[cs.length-1].classList.add('post')};
  const end=()=>{document.removeEventListener('pointermove',move);document.removeEventListener('pointerup',up);document.removeEventListener('pointercancel',end);document.removeEventListener('keydown',esc_,true);clean();if(ghost)ghost.remove();cp.classList.remove('lift');document.body.classList.remove('rcpdrag')};
  const up=()=>{const go=ghost&&at;if(ghost){const eat=c=>{c.stopPropagation();c.preventDefault()};document.addEventListener('click',eat,{capture:true,once:true});setTimeout(()=>document.removeEventListener('click',eat,true))}      // 松手那一下不算点击，免得又弹出名单
    end();if(go)rcpMove(key,go.key,e,go.before)};
  const esc_=k=>{if(k.key==='Escape'&&ghost){k.stopPropagation();k.preventDefault();end()}};
  document.addEventListener('pointermove',move);document.addEventListener('pointerup',up);document.addEventListener('pointercancel',end);document.addEventListener('keydown',esc_,true)});
function rcpRemove(key,i){const def=RCP[key];const l=def.get();l.splice(i,1);def.set(l);const el=document.querySelector(`.rcp[data-key="${key}"]`);if(el)drawRcp(el,def);def.changed&&def.changed()}

/* ---------- 表里写着、联系人里没有的人：自动去找，确认一次就填好并存进联系人 ----------
   「写邮件」（分别发、发一封）和「拆分分发」共用，不要各写一套。x 是 NM 或 FP，用 x.items 区分 */
const WHO=new WeakMap();
const whoS=x=>{if(!WHO.has(x))WHO.set(x,{rows:new Map(),busy:'',keep:true,why:[],all:false});return WHO.get(x)};
const whoSure=(x,v)=>{const r=whoS(x).rows.get(v);return !!(r&&r.to.length)},whoMe=(x,v)=>{const r=whoS(x).rows.get(v);return !!(r&&r.me)};
/* 还缺收件人的：[{value 表里怎么写, by 哪一列, rows 几行, …}] */
function whoList(x){if(!x)return [];
  if(!x.items){const un=(x.unres||[]).map(u=>({value:u.name,by:'姓名',as:u.as}));if(x.mode!=='each')return un;
    const sp=x.split||{},h=(sp.headers||[]).find(h=>h.col==sp.col);return (x.pieces||[]).filter(p=>!p.to.length&&(p.on!==false||whoMe(x,p.name))).map(p=>({value:p.name,by:x.split_file&&h?h.name:'姓名',rows:p.rows,p})).concat(un.filter(u=>!(x.pieces||[]).some(p=>p.name===u.value)))}
  const out=[],shs=(x.checks||[]).flatMap(c=>c.sheets.filter(s=>!s.hidden&&s.mode==='split').map(s=>[c.file,s])),by=(shs.find(([,s])=>s.col_name)||[,{}])[1].col_name||'';
  x.items.forEach(it=>{const n=it.files.reduce((a,f)=>a+(f.rows||0),0);if(!it.to.length&&n&&((x.new_objects||[]).includes(it.group)||it.skip))out.push({value:it.group,by,rows:n,it})});
  shs.forEach(([file,s])=>{const two=Object.assign({},s.via&&s.via.clash,s.via&&s.via.multi),vm=(x.splitOpts[file]||{}).value_map||{};
    Object.entries(s.unknown||{}).forEach(([v,n])=>{if(v in vm||two[v])return;const o=out.find(o=>o.value===v);if(o){o.rows+=n;o.unk&&o.unk.push([file,s])}else out.push({value:v,by:s.col_name||'',rows:n,unk:[[file,s]]})})});
  return out}
/* 整张表的人都不认识时，不自己拆，先问你要不要按写着人名的那一列拆 */
const whoCol=x=>x.items.some(i=>i.files.some(f=>f.rows))?null:(x.checks||[]).flatMap(c=>c.sheets.filter(s=>s.people&&s.mode==='drop'&&!s.col&&!(((x.splitOpts[c.file]||{}).sheets||{})[s.sheet]||{}).mode).map(s=>[c.file,s]))[0]||null;
async function whoCut(){const x=FP,opts=JSON.parse(JSON.stringify(x.splitOpts||{})),one=whoCol(x)[1].people.name;
  (x.checks||[]).forEach(c=>c.sheets.forEach(s=>{if(s.people&&s.people.name===one&&s.mode==='drop'){const f=opts[c.file]=opts[c.file]||{};f.sheets=f.sheets||{};f.sheets[s.sheet]={mode:'split',col:s.people.col,own:true}}}));
  const b=$('#whoBox .btn');if(b){b.disabled=true;b.textContent='正在拆…'}await resplit(opts,true);if(FP&&FP.msg_id===x.msg_id)renderForward()}
/* 去找。先看本机的来往邮件，马上有结果；还差的再问邮箱 */
async function whoFind(x,l){const S=whoS(x);S.busy='正在从来往邮件里找…';const ask=l.slice(0,60).map(o=>({value:o.value,by:o.by}));
  const put=(r,again)=>r.rows.forEach(w=>{const o=S.rows.get(w.value);if(again&&o&&(o.hand||o.to.length))return;const pick={};w.parts.forEach(p=>{if(p.sure)pick[p.name]=p.sure});S.rows.set(w.value,{...w,pick,to:w.me?[]:[...new Set(Object.values(pick))]})});
  const blank=()=>ask.forEach(a=>{if(!S.rows.has(a.value))S.rows.set(a.value,{value:a.value,person:false,parts:[],pick:{},to:[]})});
  let r=await post('/api/people/match',{names:ask});S.busy='';
  if(!r.ok){S.why=['没找成：'+r.error];blank();return whoDraw(x)}
  put(r.result);blank();if(!x.items)(x.pieces||[]).forEach(p=>{if(whoMe(x,p.name))p.on=false});
  const left=new Set(r.result.left);if(!left.size)return whoDraw(x,true);
  S.busy=`还差 ${left.size} 个，正在问邮箱…`;whoDraw(x,true);
  r=await post('/api/people/match',{names:ask.filter(a=>(S.rows.get(a.value).parts||[]).some(p=>left.has(p.name))),deep:true});S.busy='';
  if(r.ok){put(r.result,true);S.why=r.result.why||[];S.more=r.result.more}else S.why=['邮箱里没找成：'+r.error];whoDraw(x,true)}
function whoAgain(){const x=whoX(),S=whoS(x);whoList(x).forEach(o=>{const r=S.rows.get(o.value);if(r&&!r.to.length)S.rows.delete(o.value)});S.why=[];S.more=false;whoDraw(x)}
const whoX=()=>$('#whoBox')&&$('#whoBox').dataset.for==='fp'?FP:NM;
function whoBox(x){return `<div id="whoBox" data-for="${x.items?'fp':'nm'}">${whoHtml(x)}</div>`}
/* 只重画这一块。你正在里面打字时先等等，免得把字弄没 */
function whoDraw(x,chips){if(whoX()!==x)return;const el=$('#whoBox');if(!el)return;const a=document.activeElement;
  if(el.contains(a)&&a.value){el.addEventListener('focusout',()=>setTimeout(()=>whoDraw(x),200),{once:true});return}
  if(chips&&!x.items&&x.mode==='each'&&!el.contains(a)&&!/^(INPUT|TEXTAREA)$/.test((a||{}).tagName)&&!(a||{}).isContentEditable){nmSync();return renderNewMail()}
  el.innerHTML=whoHtml(x);mountRecips(el)}
const whoSrc=f=>f.src==='book'?`联系人里的「${f.name}」`:f.src==='company'?'公司地址簿里的':f.src==='outlook'?'Outlook 联系人里的':f.count?`来往过 ${f.count} 封，最近 ${f.last.slice(0,10)}`:'以前邮件的收件人里见过';
function whoHtml(x){const S=whoS(x),l=whoList(x),fresh=l.filter(o=>!S.rows.has(o.value));if(fresh.length&&!S.busy)whoFind(x,fresh);
  const show=l.filter(o=>{const r=S.rows.get(o.value);return r&&(!o.unk||r.person)}),me=show.filter(o=>S.rows.get(o.value).me),todo=show.filter(o=>!S.rows.get(o.value).me);
  const mine=me.length?`<div class="whome">「${esc(me[0].value)}」是你自己，这一份不用发，已经去掉勾选</div>`:'';
  if(x.items&&!l.length){const p=whoCol(x);if(p)return `<div class="who"><div class="whoh"><b>「${esc(p[1].people.name)}」这一列写着 ${p[1].people.n} 个人，联系人里认得的太少，还没有拆</b><span>按这一列拆，每人只拿到自己的数据；不认识的，会帮你找他们的邮箱</span></div>
    <div class="whof"><span class="sp"></span><button type="button" class="btn sm pri" onclick="whoCut()">按「${esc(p[1].people.name)}」拆成 ${p[1].people.n} 份</button></div></div>`}
  if(!todo.length)return S.busy&&fresh.some(o=>!o.unk)?`<div class="who"><div class="whoh"><b>有 ${fresh.length} 个不在联系人里</b><span>${esc(S.busy)}</span></div></div>`:mine;
  const got=todo.filter(o=>S.rows.get(o.value).to.length).length,few=S.all?todo:todo.slice(0,12);
  const rows=few.map((o,i)=>{const r=S.rows.get(o.value),more=r.parts.flatMap(p=>p.found);
    RCP['who'+i]={get:()=>r.to,set:t=>{r.to=t;r.hand=true;const one=r.parts.length===1;if(one)r.pick=t.length===1?{[r.parts[0].name]:t[0]}:{};
      else{for(const k in r.pick)if(!t.includes(r.pick[k]))delete r.pick[k];const no=r.parts.filter(p=>!r.pick[p.name]),e=t.filter(m=>!Object.values(r.pick).includes(m));if(no.length===1&&e.length===1)r.pick[no[0].name]=e[0]}},
      changed:()=>whoFoot(x),more,ph:r.person?'输入姓名或邮箱':'选收件人',label:o.value+' 的收件人',ext:true};
    const note=r.parts.map(p=>{const w=r.parts.length>1?`<b>${esc(p.name)}</b> `:'',on=p.found.find(f=>r.to.includes(f.email));
      if(on)return `<span>${w}<span class="whoe">${esc(on.email)}</span> <span>${esc(whoSrc(on))}</span></span>`;if(r.to.length&&r.parts.length===1)return '';
      if(p.found.length)return `<span>${w}<span>${p.found[0].exact?(p.found.length>1?`有 ${p.found.length} 个同名的，选一个：`:'找到一个，邮箱不是你们公司的，看一眼对不对：'):'没有完全一样的，可能是：'}</span></span>`+p.found.map(f=>`<button type="button" class="whop" onclick="whoPick(${jsArg(o.value)},${jsArg(p.name)},${jsArg(f.email)})" title="${esc(f.email)}"><b>${esc(f.name)}</b> ${esc(f.email)}${f.title?`<em>${esc(f.title)}</em>`:''}<em>${esc(whoSrc(f))}</em>${f.outside?'<i class="auext">外部</i>':''}</button>`).join('');
      return S.busy?`<span>${w}<span>正在找…</span></span>`:r.person?`<span>${w}<span>来往邮件和邮箱里都没找到，写上邮箱就行</span></span>`:''}).join('');
    return `<div class="whor"><div class="whov"><b>${esc(o.value)}</b>${o.rows?`<span>${o.rows} 行</span>`:o.as==='cc'?'<span>抄送</span>':''}</div><div class="whoc">${rcpHtml('who'+i)}${note?`<div class="whon">${note}</div>`:''}</div></div>`}).join('');
  return `<div class="who"><div class="whoh"><b>有 ${todo.length} 个不在联系人里</b><span>${S.busy?esc(S.busy):got===todo.length?'都找到了，看一眼对不对':got?`找到 ${got} 个，其余的选一下或写上邮箱`:'选一下或写上邮箱'}</span></div>
    ${mine}${rows}${todo.length>few.length?`<a class="lnk" onclick="whoS(whoX()).all=true;whoDraw(whoX())">显示其余 ${todo.length-few.length} 个</a>`:''}
    ${S.why.length||S.more?`<div class="whow">${S.why.map(w=>`<span>${esc(w)}</span>`).join('')}${S.more?'<span>时间不够，有几个还没查完</span>':''} <a class="lnk" onclick="whoAgain()">再找一次</a></div>`:''}
    <div class="whof" id="whoFt">${whoFt(x)}</div></div>`}
function whoFt(x){const S=whoS(x),n=whoList(x).filter(o=>{const r=S.rows.get(o.value);return r&&r.to.length&&(!o.unk||r.person)}).length;
  return `<label><input type="checkbox" ${S.keep?'checked':''} onchange="whoS(whoX()).keep=this.checked">同时存进联系人，下次自动认出来</label><span class="sp"></span><button type="button" class="btn sm pri" onclick="whoDone()" ${n&&!S.saving?'':'disabled'}>${ic('check')}${S.saving?'正在填…':n?`确认这 ${n} 个`:'确认'}</button>`}
function whoFoot(x){const f=$('#whoFt');if(f)f.innerHTML=whoFt(x);if(!x.items)nmSaveSoon()}
function whoPick(v,n,e){const x=whoX(),r=whoS(x).rows.get(v);if(!r)return;const was=r.pick[n];r.hand=true;r.to=r.parts.length===1?[e]:[...new Set([...r.to.filter(m=>m!==was),e])];r.pick[n]=e;whoDraw(x)}
function whoLook(){const b=$('#whoBox .who');if(b)b.scrollIntoView({block:'center'})}
async function whoDone(){const x=whoX(),S=whoS(x);if(S.saving)return;const l=whoList(x).filter(o=>S.rows.get(o.value));
  if(!rcpDone(...[...document.querySelectorAll('#whoBox .rcp')].map(e=>e.dataset.key)))return;
  const go=l.filter(o=>{const r=S.rows.get(o.value);return r.to.length&&(!o.unk||r.person)});if(!go.length)return toast('先选好收件人，或者写上邮箱');
  if(!x.items)nmSync();else syncForm();S.saving=true;whoFoot(x);
  const items=go.flatMap(o=>{const r=S.rows.get(o.value),of=e=>r.parts.flatMap(p=>p.found).find(f=>f.email===e)||personOf(e)||{};
    return r.person?r.parts.filter(p=>r.pick[p.name]).map(p=>({value:p.name,email:r.pick[p.name],name:of(r.pick[p.name]).name||'',title:of(r.pick[p.name]).title||'',person:true,of:o.value})):r.to.map(e=>({value:o.value,email:e,name:of(e).name||'',person:false,of:o.value}))});
  let saved=[],skipped=[],bad='';
  if(S.keep&&items.length){const r=await post('/api/people/keep',{items});if(r.ok){saved=r.result.saved;skipped=r.result.skipped;PEOPLE=null;DIR=null;await loadPeople();if(saved.length){const t=await getJ('/api/newmail/targets');if(t&&t.ok)NMT=t.result}}else bad=r.error}
  const names=o=>{const r=S.rows.get(o.value);return r.person?r.parts.map(p=>p.name):r.to.map(e=>nameOf(e)).filter(Boolean)};let done=true;
  if(!x.items){{go.filter(o=>!o.p).forEach(o=>{const to=S.rows.get(o.value).to,k=o.as==='cc'?'cc':'to';to.forEach(e=>{if(!x.to.includes(e)&&!x.cc.includes(e))x[k].push(e)})});x.unres=(x.unres||[]).filter(u=>!go.some(o=>!o.p&&o.value===u.name))}
    go.filter(o=>o.p).forEach(o=>{o.p.to=[...S.rows.get(o.value).to];o.p.names=names(o)});
    S.saving=false;x.saved=null;if(NM===x){renderNewMail();nmSaveSoon()}}
  else done=await whoSplit(x,S,go,new Set(saved.filter(s=>s.as!=='group').map(s=>s.value)));
  const k=new Set(saved.map(s=>s.email)).size;if(!done)return;
  toast((go.every(o=>!o.as)?`已填好 ${go.length} 份的收件人`:`已填好 ${go.length} 个收件人`)+(k?`，${k} 人存进了联系人`:'')+(bad?`。没存进联系人：${bad}`:skipped.length?`。没存进联系人：${skipped.slice(0,2).map(s=>`${s.value}（${s.why}）`).join('、')}${skipped.length>2?` 等 ${skipped.length} 个`:''}`:''),bad||skipped.length?8000:4000)}
/* 拆分分发：原来认不出、没有单独成份的，要按新的收件人重新拆一次 */
async function whoSplit(x,S,go,ok){const put=()=>{go.forEach(o=>{const it=FP.items.find(i=>i.group===o.value),to=S.rows.get(o.value).to;if(it&&!it.to.length){it.to=[...to];it.skip='';it.role_note=''}if(it&&it.to.length&&!it.skip)it.on=true})};
  const unk=go.filter(o=>o.unk);S.saving=false;
  if(unk.length){const opts=JSON.parse(JSON.stringify(x.splitOpts||{}));
    unk.filter(o=>{const r=S.rows.get(o.value);return r.parts.length>1||!ok.has(r.parts[0].name)}).forEach(o=>o.unk.forEach(([file,s])=>{const f=opts[file]=opts[file]||{};f.sheets=f.sheets||{};f.sheets[s.sheet]=Object.assign(f.sheets[s.sheet]||{},{mode:'split',col:(f.sheets[s.sheet]||{}).col||s.col,own:true})}));
    if(FP===x)put();await resplit(opts,true);if(!FP||FP.msg_id!==x.msg_id)return false;if(FP===x){toast('重新拆分没有成功，收件人还没填上',6000);renderForward();return false}WHO.set(FP,S)}
  if(!FP||FP.msg_id!==x.msg_id)return false;put();const k=FP.items.findIndex(i=>i.on);if(k>=0&&FP.items[FI]&&!FP.items[FI].on)FI=k;renderForward();saveFwdSoon();return true}

/* ---------- 转发窗口里的智能助理 ---------- */
function fwdChatHtml(){const ch=FP.chat||[];const ai=FP.ai_ready;
  const nm=(FP.items||[]).filter(x=>!x.skip).map(x=>x.group);const quick=['这次不抄送',nm[1]?'去掉'+nm[1]:'',  '正文语气正式一点',nm[0]?nm[0]+'不带附件':''].filter(Boolean);
  return `<div class="wbai-h">${ic('spark')}<span class="wbai-t">AI 助理 · 拆分分发</span><span class="sp"></span>${mvSw()}</div>
    <div id="fw_chat" class="wbai-c">
      ${ch.length?ch.map(h=>`<div class="bub ${h.role==='user'?'me':'ai'}" style="font-size:13px">${esc(h.content)}</div>`+ruleBtn(h,FP.msg_id)).join(''):`<div class="wbai-tip">说一句话告诉我怎么改，比如「去掉某一份」「改成按负责人那一列拆」「把某某算到某组里」</div>`}
      ${FP.chatBusy?'<div class="bub ai typing"><i></i><i></i><i></i></div>':''}</div>
    ${ch.length?'':`<div class="quick" style="padding:0 12px 8px">${quick.map(q=>`<span onclick="fwdChat(${jsArg(q)})">${esc(q)}</span>`).join('')}</div>`}
    <div class="din" style="padding:10px 12px 12px"><textarea id="fw_ask" placeholder="${ai?'说说要怎么改，回车发送':'开启 AI 模式后可用'}" ${ai?'':'disabled'} onkeydown="if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();fwdChat()}"></textarea><button class="btn pri" onclick="fwdChat()" ${ai&&!FP.chatBusy?'':'disabled'}>发送</button></div>
  `}
async function fwdChat(text,more){syncForm();text=(text||($('#fw_ask')||{}).value||'').trim();if(!text||FP.chatBusy)return;
  askClear('fw_ask');FP.chat=FP.chat||[];if(!more)FP.chat.push({role:'user',content:text});FP.chatBusy=true;renderForward();
  const snap=fwdSnapshot();snap.drafted=!!FP.done;snap.owned=!!more;snap.files={};FP.items.forEach(x=>snap.files[x.group]=x.files.map(f=>f.name));snap.whole_files=FP.whole.files.map(f=>f.name);delete snap.chat;
  snap.checks=(FP.checks||[]).map(c=>({file:c.file,sheets:c.sheets.map(sh=>({sheet:sh.sheet,hidden:sh.hidden,mode:sh.mode,col_name:sh.col_name,headers:sh.headers,unknown:sh.unknown,said:sh.said,other:sh.other}))}));
  const J=fpJob(),off=fpBusy(J);let x=null;
  const r=await post('/api/forward/chat',{msg_id:J.mid,history:more?[...FP.chat,{role:'user',content:text}]:FP.chat,snapshot:snap});
  fpIn(J,()=>{FP.chatBusy=false;if(!r.ok){FP.chat.push({role:'assistant',content:'出错了：'+r.error});renderForward();return}x=r.result;
    if(FP.done&&!(x.owner||[]).length&&(x.leader_cc!=null||x.split||x.pick||x.rewrite||x.mode==='whole'||(x.ops||[]).length)){fwdRedo(x.seed);      // 草稿已经在草稿箱里了：从草稿现在的内容接着改，改完写回原来那几封
      if(FP.redo)x.say=(x.say||'已按你的要求修改').replace(/。$/,'')+`。看过右边没问题，点「更新草稿」，直接改在草稿箱里原来的 ${FP.redo} 封上`}
    if(x.leader_cc===true||x.leader_cc===false)setLeaderCc(x.leader_cc,true)});
  if(x)await fwdApply(J,x,text);if(x&&x.rule)fpIn(J,()=>{const h=(FP.chat||[])[(FP.chat||[]).length-1];if(h&&h.role==='assistant'){h.rule=x.rule;renderForward()}});off(r.ok)}
async function fwdApply(J,x,text){
  if((x.owner||[]).length){const said=[];let done=false;fpIn(J,()=>{done=!!FP.done;if(!done)x.owner.forEach(o=>(FP.owners||[]).filter(w=>w.value===o.value).forEach(w=>setVal(w.file,o.value,o.group)))});
    if(done)for(const o of x.owner){const r=await ownSet(J.mid,o.value,o.group);said.push(r?`「${o.value}」${r.n} 行${r.now?'已算到'+r.now:'不发给谁'}`+(r.changed.length?`，${r.changed.join('、')}的草稿已换上新附件`:'')+oldSay(r).map(x=>'。'+x).join('')+(r.sent.length?`，${r.sent.join('、')}已经发出，那封没有变`:'')+Object.entries(r.fail).map(([k,w])=>`，${k}的草稿没有换成，先别发这一封：${w}`).join(''):`「${o.value}」没有改成，原因见下方提示`)}
    else{await resplit(null,true,false,J);x.owner.forEach(o=>said.push(`「${o.value}」${o.group==='忽略'?'不发给谁':'已算到'+o.group}`))}
    const put=()=>{FP.chatBusy=false;FP.chat=FP.chat||[];FP.chat.push({role:'assistant',content:said.join('；')+'。以后同类的表都这样'});renderForward();if(!FP.done)saveFwdSoon()};
    const here=FP&&String(FP.msg_id)===String(J.mid)&&FP.items;here?put():fpIn(J,put);
    return here&&x.rest?fwdChat(x.rest,true):null}      // 一句话里还说了别的：接着办
  const pick=()=>{if(!x.pick)return '';const m=pickApply(FP.items,x.pick,p=>({name:p.group,keys:[p.group],people:p.to_names||[],to:p.to||[]}),p=>!p.skip);
    if(!(FP.items[FI]||{}).on){const k=FP.items.findIndex(i=>i.on);if(k>=0)FI=k}return m};
  if(x.split){fpIn(J,()=>{FP.chat.push({role:'assistant',content:(x.say||'好的')+'（正在重新拆分，稍等…）'})});await aiSplit(text,J);
    return fpIn(J,()=>{const pk=pick();
      FP.chat.push({role:'assistant',content:'拆分结果：'+(FP.items.filter(i=>!i.skip&&i.files.some(f=>f.rows)).map(i=>`${i.group} ${i.files.reduce((n,f)=>n+(f.rows||0),0)} 行`).join('、')||'没有拆出数据，请在上面点列名试试')+'。可以点附件旁的「预览」检查。'+pk});
      renderForward();saveFwdSoon()})}
  if(x.mode==='whole')return fpIn(J,()=>{const to=[...new Set(FP.items.filter(i=>i.on).flatMap(i=>i.to))];if(FP_BG){FP.goWhole=to;return}fwdSaveNow();wbToForward(to,'已按你的要求改成「转发」（不拆分），收件人已填好。')});
  const uniq=(a)=>[...new Set(a)];let say='',list=[],h=null;
  fpIn(J,()=>{(x.ops||[]).forEach(op=>{
    const tgt=op.group==='whole'?[FP.whole]:op.group==='all'?FP.items:FP.items.filter(i=>i.group===op.group||(op.group||'').startsWith(i.group));
    tgt.forEach(t=>{
      if(op.to_add)t.to=uniq([...t.to,...op.to_add]);if(op.to_remove)t.to=t.to.filter(e=>!op.to_remove.includes(e));
      if(op.cc_add)t.cc=uniq([...t.cc,...op.cc_add]);if(op.cc_remove)t.cc=t.cc.filter(e=>!op.cc_remove.includes(e));
      if(op.subject)t.subject=op.subject;if(op.body)t.body=op.body;
      (op.files_off||[]).forEach(n=>{for(const k in t.fileOn)if(k===n||k.includes(n)||n.includes(k))t.fileOn[k]=false});
      (op.files_on||[]).forEach(n=>{for(const k in t.fileOn)if(k===n||k.includes(n)||n.includes(k))t.fileOn[k]=true});
      if(t===FP.whole&&(op.to_add||op.to_remove))t.toEdited=true;
      if(t!==FP.whole&&op.group!=='all'){const idx=FP.items.indexOf(t);if(idx>=0)FI=idx}});});
    say=(x.say||'已按你的要求修改，请检查右边。')+pick();
    if(x.rewrite)list=FP.items.filter(i=>i.on&&!i.skip&&(!x.rewrite.names.length||x.rewrite.names.includes(i.group)));
    if(list.length){h={role:'assistant',content:say+`\n正在按各自的数据改写正文（${list.length} 份）……`};FP.chat.push(h);FP.chatBusy=true;renderForward()}});
  if(list.length){const bad=await aiRewriteAll(null,list,x.rewrite.how,J);
    say+=`\n${list.length-bad.length} 份正文已按各自的数据改写，请逐份看一下。`+(bad.length?`没写成：${bad.join('、')}。`:'')}
  fpIn(J,()=>{FP.chatBusy=false;FP.chat=FP.chat.filter(z=>z!==h);FP.chat.push({role:'assistant',content:say});renderForward();saveFwdSoon()})}

/* ---------- 转发：抄送各分组设好的抄送人 ---------- */
function setLeaderCc(on,silent){syncForm();FP.leaderOn=on;
  FP.items.forEach(it=>{const ls=it.leaders||[];if(on)it.cc=[...new Set([...it.cc,...ls])];else it.cc=it.cc.filter(e=>!ls.includes(e))});
  renderForward();saveFwdSoon();if(!silent)toast(on?'已加上各分组的抄送人':'这次不抄送')}
async function setCcDefault(on){const r=await post('/api/settings/relay_cc',{on});if(r.ok){CT.ccDefault=on;toast(on?'已设置：转发时自动带上抄送人':'已设置：转发时不自动抄送，需要时在转发窗口里打开')}else toast(r.error)}

/* ---------- 抄送收件人所在分组的抄送人 ---------- */
function leadersFor(emails,exclude){const dir=DIR||[];const provs=new Set();
  emails.forEach(e=>{const c=dir.find(x=>x.email===e);(c&&c.groups||[]).forEach(p=>provs.add(p))});
  return dir.filter(c=>rel(c)==='cc'&&c.email&&(c.groups||[]).some(p=>provs.has(p))&&!exclude.includes(c.email))}
function leaderBtnHtml(list,onclick){if(!list.length)return '';
  return `<button class="btn sm" style="margin-top:6px" onclick="${onclick}">${ic('book')}+ 抄送：${esc(list.map(c=>c.name).join('、'))}</button>`}
function updLdr(){const el=$('#cp_ldr');if(el&&CP){const d=CP.draft;el.innerHTML=leaderBtnHtml(leadersFor(d.to,[...d.to,...d.cc]),'cpAddLeaders()')}}
function cpAddLeaders(){syncCompose();const d=CP.draft;const ls=leadersFor(d.to,[...d.to,...d.cc]);d.cc=[...d.cc,...ls.map(c=>c.email)];CP.pristine=false;CP.saved=null;renderCompose();toast('已抄送：'+ls.map(c=>c.name).join('、'))}
function ffAddLeaders(){syncForm();const it=FP.items[FI];const ls=(it.leaders||[]).filter(e=>!it.cc.includes(e));it.cc=[...it.cc,...ls];renderForward();saveFwdSoon()}

/* ---------- 正文里的【】标红 ---------- */
function hlArea(id){const ta=document.getElementById(id);if(!ta)return;
  if(!ta.parentElement.classList.contains('hlwrap')){const w=document.createElement('div');w.className='hlwrap';ta.parentNode.insertBefore(w,ta);
    const bg=document.createElement('div');bg.className='hlbg';w.appendChild(bg);w.appendChild(ta);
    const cnt=document.createElement('div');cnt.className='hlcount';w.after(cnt)}
  const w=ta.parentElement,bg=w.querySelector('.hlbg'),cnt=w.nextElementSibling;
  const cs=getComputedStyle(ta);bg.style.fontSize=cs.fontSize;bg.style.lineHeight=cs.lineHeight;bg.style.padding=`${parseFloat(cs.paddingTop)+1}px ${parseFloat(cs.paddingRight)+1}px ${parseFloat(cs.paddingBottom)+1}px ${parseFloat(cs.paddingLeft)+1}px`;
  const draw=()=>{const v=ta.value;bg.innerHTML=esc(v).replace(/【[^】\n]*】/g,m=>`<mark>${m}</mark>`)+'\n';bg.scrollTop=ta.scrollTop;
    const n=(v.match(/【[^】\n]*】/g)||[]).length;cnt.innerHTML=n?`${ic('help','i" style="width:13px;height:13px')} 还有 <b>${n}</b> 处【】需要你补充`:'';cnt.style.display=n?'flex':'none'};
  ta.addEventListener('input',draw);ta.addEventListener('scroll',()=>{bg.scrollTop=ta.scrollTop});draw()}

/* ---------- 多选 / 推迟 / 模板 / 周报 ---------- */
const SEL={on:false,ids:new Set()};
function selMode(on){SEL.on=on;SEL.ids.clear();render();renderSelBar()}
function selToggle(id,on){on?SEL.ids.add(id):SEL.ids.delete(id);renderSelBar()}
function renderSelBar(){let b=$('#selbar');if(!b){b=document.createElement('div');b.id='selbar';b.className='selbar';document.body.appendChild(b)}
  document.body.classList.toggle('hassel',!!SEL.on);if(!SEL.on){b.style.display='none';return}b.style.display='flex';
  const all=tdNow(),full=all.length&&all.every(t=>SEL.ids.has(t.id));
  b.innerHTML=`<label class="selall"><input type="checkbox" ${full?'checked':''} onchange="selAll(this.checked)">全选</label><span>已选 <b>${SEL.ids.size}</b> 项</span><button class="btn sm pri" ${SEL.ids.size?'':'disabled'} onclick="selDo('done')">${ic('check')}标记完成</button>
   <button class="btn sm" ${SEL.ids.size?'':'disabled'} onclick="selDo('tomorrow')">${ic('alarm')}推迟到明天</button><button class="btn sm" ${SEL.ids.size?'':'disabled'} onclick="selDo('monday')">推迟到下周一</button>
   <button class="btn sm ghost" onclick="selMode(false)">退出多选</button>`}
function selAll(on){SEL.ids.clear();if(on)tdNow().forEach(t=>SEL.ids.add(t.id));render();renderSelBar()}
async function selDo(act){const ids=[...SEL.ids];if(!ids.length)return;
  if(act==='done'){if(await bulkDone(ids))selMode(false);return}
  let ok=0;const bad=[];
  for(const id of ids){const r=await post('/api/todo/snooze',{id,when:act});if(r.ok){ok++;SEL.ids.delete(id)}else bad.push(r.error)}
  const verb='已推迟';
  if(bad.length)toast(`${verb} ${ok} 项，${bad.length} 项没成功（${bad[0]}），没成功的仍保持选中`,6000);
  else toast(`${verb} ${ok} 项`);DONE=null;await load();renderSelBar()}
function snoozeMenu(btn,id){const p=popNew();
  p.innerHTML=[['tomorrow','明天 9:00'],['3d','3 天后'],['monday','下周一 9:00']].map(([k,l])=>`<div onclick="doSnooze(${jsArg(id)},'${k}')">${l}</div>`).join('');
  popShow(p,btn)}
/* 按钮下面的小菜单：先 popNew 建好、填内容，再 popShow 摆到按钮旁边，点别处就关 */
function popNew(c='pop'){closePop();const p=document.createElement('div');p.id='pop';p.className=c;return p}
function popShow(p,btn){const r=btn.getBoundingClientRect();document.body.appendChild(p);p.style.top=(r.bottom+window.scrollY+4)+'px';p.style.left=Math.max(8,r.right-p.offsetWidth)+'px';setTimeout(()=>document.addEventListener('click',closePop,{once:true}),0)}
function closePop(){const p=$('#pop');if(p)p.remove()}
function moreMenu(btn,tid,mid,fmid,keys){const p=popNew();
  const L={open:'在 Outlook 打开原邮件',edit:'编辑（截止时间、备注）',del:'删除',unsnooze:'取消推迟',cal:'加入日历',snooze:'推迟…',fwd:'转发给同事',files:'查看拆分文件',notfwd:'不是转发',nothing:'不需要处理'};
  p.innerHTML=keys.split(',').map(k=>`<div data-k="${k}">${L[k]}</div>`).join('');
  p.onclick=e=>{const k=e.target.dataset.k;closePop();if(k==='open')openMsg(mid);else if(k==='unsnooze')doSnooze(tid,'cancel');else if(k==='snooze')setTimeout(()=>snoozeMenu(btn,tid),0);else if(k==='fwd')openForward(mid);else if(k==='files')reveal(fmid);else if(k==='notfwd')dismissFwd(tid);else if(k==='nothing')setCat(mid,'fyi');else if(k==='edit')openTodoEdit(tid);else if(k==='del')delTodo(tid);else if(k==='cal')toCal(tid)};
  popShow(p,btn)}
/* 单条加入日历：没开自动同步、或者当时没写进去的，自己点 */
const canCal=t=>t.status!=='done'&&!t.has_event&&t.raw_deadline&&new Date(t.raw_deadline)>new Date();
async function toCal(id,b){if(b){b.disabled=true;b.textContent='写入中…'}const r=await post('/api/todo/calendar',{id});
  if(!r.ok){toast(r.error,6000);if(b&&b.isConnected)tdDrawDetail();return}toast('已加入日历');load()}
async function doSnooze(id,when){closePop();const r=await post('/api/todo/snooze',{id,when});if(!r.ok)return toast(r.error);
  toast(when==='cancel'?'已取消推迟':`已推迟到 ${fmtTime(r.until)}，到时间会自动回到待办`);load()}
function tplAdd(box,list){const b=$(box),o=b.querySelector('.tpl0');if(o)o.remove();(list||[{name:'',text:'{称呼}好：\n\n谢谢！'}]).forEach(t=>b.insertAdjacentHTML('beforeend',tplHtml(t)));modelDirty();if(!list)b.lastElementChild.querySelector('.tn').focus()}
async function tplAi(btn){btn.disabled=true;const h=btn.innerHTML;btn.innerHTML='<span class="spinner sm"></span>AI 正在写，大约半分钟';const r=await post('/api/scene/templates',{});if(!btn.isConnected)return;btn.disabled=false;btn.innerHTML=h;
  if(!r.ok)return toast(r.error,6000);tplAdd('#tplsSc',r.result);toast(`写好了 ${r.result.length} 个，可以直接改`,6000)}
function tplHtml(t){return `<div class="tpl"><input type="text" class="tn" aria-label="模板名称" placeholder="名称" value="${esc(t.name)}"><textarea class="tx" rows="2" aria-label="模板内容" placeholder="内容">${esc(t.text)}</textarea><button type="button" class="btn sm ghost" onclick="this.closest('.tpl').remove();modelDirty()">删除</button></div>`}
async function useTpl(i){const t=(D.templates||[])[i];if(!t)return;syncCompose();
  const names=CP.draft.to.map(e=>(personOf(e)||{}).name).filter(Boolean);const call=names.length?names.join('、'):'各位';
  const txt=t.text.replace(/\{称呼\}/g,call);
  if(CP.draft.body.trim()&&!await uiConfirm('用模板替换当前正文？'))return;CP.draft.body=txt;CP.pristine=false;CP.saved=null;renderCompose()}
function weekCard(x){const s=x.stats||{};
  return `<div class="item" style="cursor:pointer;padding:16px 18px;border-color:color-mix(in srgb,var(--teal) 45%,var(--line))" onclick="SUMDATE=${jsArg(x.date)};summaryView()">
    <div style="width:58px;text-align:center;flex:none"><span class="chip" style="background:var(--tealSoft);color:var(--teal);margin:0">周报</span><div style="font-size:11px;color:var(--sub);margin-top:6px">${esc(x.period||'')}</div></div>
    <div class="body"><div class="tt" style="cursor:pointer">${esc(x.headline||'（无总览）')}</div>
      <div class="meta"><span>完成 ${s.done||0}</span><span>回复/转发 ${(s.replied||0)+(s.forwarded||0)}</span><span>拆分分发 ${s.relayed||0}</span><span>未完成 ${s.open||0}</span><span>${x.model?esc(x.model):'规则生成'} · ${fmtTime(x.time)}</span></div></div>
    <div class="right"><span class="btn sm ghost">查看详情 ›</span></div></div>`}
async function genWeek(){summaryView(true);const r=await post('/api/summary/week');if(!r.ok)toast('失败：'+r.error,6000);
  const t=new Date();t.setDate(t.getDate()-6);SUMDATE=`W-${t.getFullYear()}-${pad(t.getMonth()+1)}-${pad(t.getDate())}`;summaryView()}

/* ---------- 拆分检查：每张表怎么处理、未识别的值归谁、行数核对 ---------- */
function sheetLine(file,sh){
  if(sh.hidden)return `<tr><td>${esc(sh.sheet)}</td><td colspan="3" style="color:var(--sub)">隐藏表，已自动删除（常含不该给别人看的数据）</td></tr>`;
  const o=((FP.splitOpts[file]||{}).sheets||{})[sh.sheet]||{};const mode=o.mode||sh.mode;const col=o.col||sh.col;
  const mineN=Object.values(sh.mine||{}).reduce((a,b)=>a+b,0),oth=Object.values(sh.other||{}).reduce((a,b)=>a+b,0),unk=Object.values(sh.unknown||{}).reduce((a,b)=>a+b,0);
  const sum=mineN+oth+(sh.ignored||0)+(sh.summary||0)+unk+(sh.blank||0)+(sh.nolabel||0);const okSum=sum===sh.total;
  const stat=mode==='split'&&col?`${Object.entries(sh.mine).filter(([,n],i,a)=>n||!(FP.new_objects||[]).length).map(([p,n])=>`<span style="color:${n?'var(--ink)':'var(--sub)'}">${esc(p)} ${n}</span>`).join(' · ')}
      <div style="font-size:11px;color:var(--sub);margin-top:2px">共 ${sh.total} 行 = 要分发的 ${mineN}${oth?` + 不在这次名单里的 ${oth}`:''}${sh.ignored?` + 忽略 ${sh.ignored}`:''}${sh.summary?` + 汇总/小计行 ${sh.summary}`:''}${sh.blank?` + 拆分列空白 ${sh.blank}`:''}${sh.nolabel?` + <span style="color:var(--orangeInk)" title="拆分列空着、只有数字的行，多半是没写「合计」的汇总行，不会发给任何人">没写归属的数字行 ${sh.nolabel}</span>`:''}${unk?` + <b style="color:var(--redInk)">未识别 ${unk}</b>`:''} ${okSum?'<span style="color:var(--greenInk)">✓ 对得上</span>':'<b style="color:var(--redInk)">✗ 对不上，请检查</b>'}</div>
      ${sh.via?`<div style="font-size:11px;color:var(--sub)">这张表没写${esc(sh.via.who||'归谁')}，按「${esc(sh.via.by)}」对应的人来拆，对应关系来自${(sh.via.from||[]).map(x=>`「${esc(x)}」`).join('')}</div>`:''}
      ${sh.merged?`<div style="font-size:11px;color:var(--sub)">拆分列有合并单元格，${sh.merged} 行按合并区域归属</div>`:''}
      ${(sh.filled||o.fill_down===false)?`<label style="font-size:11px;color:var(--sub);display:flex;align-items:center;gap:4px;margin-top:2px"><input type="checkbox" ${(o.fill_down??sh.fill_down)!==false?'checked':''} onchange="setSheet(${jsArg(file)},${jsArg(sh.sheet)},{fill_down:this.checked})">拆分列空着的行按同组上一行归属${sh.filled?`（${sh.filled} 行）`:''}</label>`:''}
      ${sh.uncomputed?`<div style="font-size:11px;color:var(--orangeInk)">${sh.uncomputed} 个公式没有计算结果，拆出来会是空格子（用 Excel 打开原件保存一次再拆）</div>`:''}`
    :mode==='all'?'<span style="color:var(--orangeInk)">整表发给每一份（请确认里面没有别人的数据）</span>':`<span style="color:${sh.col?'var(--sub)':'var(--red)'}">${sh.col?'不附这张表':'没找到能对上分组或人名的列，默认不附——请选择按哪一列拆，或整表发送'}</span>`;
  return `<tr><td style="white-space:nowrap">${esc(sh.sheet)}</td>
    <td><select class="sel" onchange="setSheet(${jsArg(file)},${jsArg(sh.sheet)},{mode:this.value})"><option value="split" ${mode==='split'?'selected':''}>按列拆分</option><option value="all" ${mode==='all'?'selected':''}>整表发给每一份</option><option value="drop" ${mode==='drop'?'selected':''}>不附这张表</option></select></td>
    <td>${mode==='split'?`<select class="sel" onchange="setSheet(${jsArg(file)},${jsArg(sh.sheet)},{col:+this.value,mode:'split'})"><option value="">选择按哪一列拆…</option>${(sh.headers||[]).map(h=>`<option value="${h.col}" ${h.col==col?'selected':''}>${esc(h.name)}${h.col==sh.auto_col?'（自动识别）':''}</option>`).join('')}</select>`:''}</td>
    </tr><tr><td colspan="3" style="font-size:12px;padding-top:0;text-align:left;white-space:normal">${stat}</td></tr>`}
function checkPanel(){if(!FP||!(FP.checks||[]).length)return '';
  const files=FP.checks;const unkAll=files.flatMap(c=>Object.entries(c.unknown||{}).map(([v,n])=>({file:c.file,v,n})));
  const pending=files.flatMap(c=>c.sheets).filter(sh=>!sh.hidden&&((sh.mode==='drop'&&!sh.col)||Object.keys(sh.unknown||{}).length)).length;
  const head=`<div style="display:flex;align-items:center;gap:8px;cursor:pointer" onclick="FP.chkOpen=!FP.chkOpen;renderForward()">${ic('list')}<b>拆分检查</b>
    <span style="font-size:12px;color:${pending||unkAll.length?'var(--red)':'var(--green)'}">${files.length} 个文件 · ${files.reduce((a,c)=>a+c.sheets.length,0)} 张表 · ${pending?`${pending} 张表需要你确认`:'全部识别 ✓'}</span>
    <span class="sp"></span>${FP.splitDirty?`<button class="btn sm pri" onclick="event.stopPropagation();resplit()">${ic('refresh')}按以上设置重新拆分</button>`:''}<span class="lnk">${FP.chkOpen?'收起':'展开'}</span></div>`;
  const vm=f=>((FP.splitOpts[f]||{}).value_map||{});
  const an=anomalyList(),two={};files.forEach(c=>c.sheets.forEach(sh=>{if(sh.via)Object.assign(two,sh.via.clash,sh.via.multi)}));
  return `<div class="why" style="margin-top:8px">
    ${FP.notes.length?`<div style="font-size:12px;color:var(--sub);margin-bottom:6px">${FP.notes.map(esc).join('<br>')}</div>`:''}
    ${an.length?`<div class="note" style="margin:0 0 8px"><b>原表本身的数据异常（不是拆分造成的，建议向发件人确认）</b>${an.map(a=>`<div>· ${esc(a.group)}：「${esc(a.sheet)}」${esc(a.issue)} ${a.cells} 处${a.rows.length?`（第 ${a.rows.join('、')} 行${a.rows.length>=8?'等':''}）`:''}</div>`).join('')}</div>`:''}
    ${files.map(c=>`<div style="margin-top:10px"><div style="font-weight:600;margin-bottom:4px">${ic('clip')} ${esc(c.file)}</div>
      <table class="pvt" style="width:100%"><tbody>${c.sheets.map(sh=>sheetLine(c.file,sh)).join('')}</tbody></table></div>`).join('')}
    ${unkAll.length?`<div style="margin-top:12px"><div style="display:flex;align-items:center;gap:8px"><b style="color:var(--redInk)">认不出来归谁的值（这些行暂时不会发给任何人）</b><span class="sp"></span>
       <button class="btn sm" onclick="aiMap()" ${FP.ai_ready?'':'disabled title="请先开启 AI 模式"'}>${ic('spark')}AI 帮我判断</button></div>
      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:8px">${unkAll.map(u=>`<label class="file" style="padding:5px 8px">${esc(u.v)} <span style="color:var(--sub)">${u.n} 行${two[u.v]?`，对应 ${esc(two[u.v].join('、'))}`:''}</span>
        <select class="sel" onchange="setVal(${jsArg(u.file)},${jsArg(u.v)},this.value)"><option value="">未处理</option>${(FP.targets||D.groups).map(p=>`<option value="${esc(p)}" ${vm(u.file)[u.v]===p?'selected':''}>归 ${esc(p)}</option>`).join('')}<option value="忽略" ${vm(u.file)[u.v]==='忽略'?'selected':''}>忽略（不发）</option></select></label>`).join('')}</div></div>`:''}
    ${ownHtml((FP.owners||[]).filter(o=>!files.some(c=>(c.unknown||{})[o.value])))}
    <div style="font-size:11px;color:var(--sub);margin-top:10px">修改后点「按以上设置重新拆分」，再用附件旁的「预览」逐个检查拆出来的文件。</div></div>`}
function setSheet(file,sheet,o){const f=FP.splitOpts[file]=FP.splitOpts[file]||{};f.sheets=f.sheets||{};f.sheets[sheet]=Object.assign(f.sheets[sheet]||{},o);FP.splitDirty=true;renderForward()}
function setVal(file,v,p){const f=FP.splitOpts[file]=FP.splitOpts[file]||{};f.value_map=f.value_map||{};if(p)f.value_map[v]=p;else delete f.value_map[v];if(FP.splitOpts.__ai__)delete FP.splitOpts.__ai__.map[v];FP.splitDirty=true;renderForward()}
async function aiMap(){const vals=[...new Set(FP.checks.flatMap(c=>Object.keys(c.unknown||{})))];if(!vals.length)return;toast('AI 正在判断…',2000);
  const J=fpJob(),r=await post('/api/forward/ai_map',{values:vals,options:FP.targets||null});
  fpIn(J,()=>{if(!r.ok)return toast('失败：'+r.error,6000);
    FP.checks.forEach(c=>Object.keys(c.unknown||{}).forEach(v=>{const p=r.result[v];if(p){const f=FP.splitOpts[c.file]=FP.splitOpts[c.file]||{};f.value_map=f.value_map||{};f.value_map[v]=p}}));
    FP.splitDirty=true;renderForward();toast('AI 已给出建议（判断不了的保持「未处理」），确认后点「按以上设置重新拆分」',6000)})}
async function resplit(opts,silent,fresh,J){J=J||fpJob();let snap=null,use=null;const was={};
  fpIn(J,()=>{if(opts)FP.splitOpts=opts;use=FP.splitOpts;syncForm();snap=fwdSnapshot();if(fresh)snap.items={};FP.items.forEach(x=>was[x.group]=x.files.map(f=>f.name).join('|'));
    if(!silent&&!FP_BG){const pb=$('#wbAct .wf .pri');if(pb)pb.disabled=true;toast('正在按新设置重新拆分…',2500)}});
  if(!snap)return;
  const r=await post('/api/forward/preview',{msg_id:J.mid,split_opts:use});
  fpIn(J,()=>{if(!r.ok){toast('失败：'+r.error,6000);if(!silent)renderForward();return}
    const keep={msg_id:J.mid,sid:J.sid,title:FP.title,chat:FP.chat,chatBusy:FP.chatBusy,leaderOn:FP.leaderOn,restored:FP.restored,opts0:FP.opts0,last:FP.last,redo:FP.redo,seed:FP.seed,chkOpen:FP.chkOpen||(!fresh&&r.result.needs_review),ftOpen:true};
    r.result.items.forEach(x=>{if(was[x.group]!==x.files.map(f=>f.name).join('|'))delete snap.items[x.group]});
    FP=r.result;FP.mode='split';FP.splitOpts=FP.split_opts||{};Object.assign(FP,keep);fwdCheckSplit();
    fpInit();
    const chat=FP.chat;applyFwdEdit({...snap,chat:[]},FP.restored);FP.chat=chat;FP.items.forEach(it=>{it.files.forEach(f=>{if(!(f.name in (snap.items[it.group]||{fileOn:{}}).fileOn))it.fileOn[f.name]=!f.warn})});
    if(FP.redo&&FP.seed){const s=FP.seed;FP.seed=Object.fromEntries(Object.entries(s).filter(([g])=>!snap.items[g]));fwdSeed(false);FP.seed=s}
    FP.splitDirty=false;if(!silent){renderForward();saveFwdSoon();if(FP.items[FI]&&!FP.items[FI].on){const k=FP.items.findIndex(x=>x.on);if(k>=0){FI=k;renderForward()}}toast('已更新，请用「预览」检查每一份的附件')}})}

/* ---------- 转发窗口顶部：一行工具条 ---------- */
function anomalyList(){return (FP.checks||[]).flatMap(c=>c.sheets.flatMap(sh=>(sh.anomalies||[]).map(a=>({...a,file:c.file,sheet:sh.sheet}))))}
function topBar(){
  const files=FP.checks||[];const unk=files.reduce((n,c)=>n+Object.keys(c.unknown||{}).length,0);
  const pending=files.flatMap(c=>c.sheets).filter(sh=>!sh.hidden&&((sh.mode==='drop'&&!sh.col)||Object.keys(sh.unknown||{}).length)).length;
  const an=anomalyList();
  const chk=files.length?`<span class="tb ${pending||unk?'bad':'good'} ${FP.chkOpen?'on':''}" onclick="FP.chkOpen=!FP.chkOpen;FP.infoOpen=false;renderForward()">${ic('list')}拆分检查：${pending?`${pending} 张表待确认`:'全部识别 ✓'}${FP.splitDirty?' · 设置已改':''}</span>`:'';
  const ab=an.length?`<span class="tb warn" onclick="FP.chkOpen=true;FP.infoOpen=false;renderForward()" title="原文件本身的数据就有这些问题，不是拆分造成的">${ic('help')}原表有 ${an.reduce((n,a)=>n+a.cells,0)} 处数据异常</span>`:'';
  const ls=[...new Set(FP.items.flatMap(x=>x.leaders||[]))];
  const ld=ls.length?`<label class="tb" title="${esc(FP.items.filter(x=>(x.leaders||[]).length).map(x=>x.group+'：'+x.leaders.map(e=>(personOf(e)||{}).name||e).join('、')).join('；'))}"><span class="sw" style="transform:scale(.8);margin:-4px -4px"><input type="checkbox" ${FP.leaderOn?'checked':''} onchange="setLeaderCc(this.checked)"><i></i></span>带上抄送人</label>`:'';
  return `<div class="tbar">${chk}${ab}${ld}<span class="sp"></span><span class="tb plain ${FP.infoOpen?'on':''}" onclick="FP.infoOpen=!FP.infoOpen;FP.chkOpen=false;renderForward()">${ic('help')}说明</span>
    ${FP.splitDirty?`<button class="btn sm pri" onclick="resplit()">${ic('refresh')}重新拆分</button>`:''}</div>`}
function infoPanel(){return `<div class="why" style="margin-top:8px"><b>拆分分发：</b>${esc(FP.recommend_why)} 不想拆分的话，用上面的 <a class="lnk" onclick="wbToForward(FP.unsplitTo||[...new Set(FP.items.filter(i=>i.on).flatMap(i=>i.to))])">转发</a>。
  ${FP.is_forward&&FP.evidence.length?`<div style="margin-top:4px;color:var(--sub)">识别为待转发的依据（${FP.engine==='ai'?'AI':'规则'}）：${FP.evidence.map(esc).join('；')}</div>`:''}</div>`}
/* ---------- 渲染 ---------- */
function header(){
  const n=new Date(),h=n.getHours();const g=h<6?'夜深了':h<11?'早上好':h<13?'中午好':h<18?'下午好':'晚上好';
  const name=(D.my_name||'').slice(-2);
  // 首页：问候语后面跟日期（同一行，灰色小字）；其它页只显示页面名称。标题下面不再放概况句
  const dateTxt=`${n.getMonth()+1}月${n.getDate()}日 周${WD[n.getDay()]}`;
  if(view==='home')$('#hello').innerHTML=`${esc(g+(name?'，'+name:''))}<span class="hdate">${dateTxt}</span>`;
  else $('#hello').innerHTML=esc(view==='todos'?(TF==='soon'?soonLabel():(LABEL[TF]||LABEL.all)):(TITLES[view]||{mail:'邮件',work:'邮件',agenda:'日程',settings:'设置',summary:'报告',kb:'资料',contacts:'联系人',about:'关于',rules:'自动化'}[view]||(boardOf(view)||{}).name||''))+webOpenBtn();
  const TOP=['home','todos','agenda','mail','work','contacts','kb','summary','rules','about','settings'];const bb=$('#backbtn');if(bb)bb.style.display=NAV.length&&!TOP.includes(view)&&!isBoard(view)?'grid':'none';
  $('#subhello').textContent='';
}
function renderScan(){
  const sc=D.scan;const b=$('#btnScan');
  b.disabled=sc.running;b.classList.toggle('spin',!!sc.running);
  const bar=$('#scanBar');bar.style.width=(sc.running?(sc.pct||3):0)+'%';bar.parentElement.style.opacity=sc.running?1:0;
  const t=$('#scanText');t.textContent=sc.last_error?(/新版 Outlook/.test(sc.last_error)?'读不到邮件：Outlook 切到了新版，悬停看怎么改':'没同步成：'+(x=>x.length>46?x.slice(0,45)+'…':x)(String(sc.last_error))):sc.running?sc.msg:(D.last_scan?'上次 '+fmtTime(D.last_scan):'尚未扫描');
  t.style.color=sc.last_error?'var(--redInk)':'';t.title=sc.last_error?'同步出错：'+sc.last_error:t.textContent;
  const tip=sc.last_error?('同步出错：'+sc.last_error):sc.running?('正在同步：'+sc.msg):(D.last_scan?'上次同步 '+fmtTime(D.last_scan)+'，点一下立即同步':'尚未同步，点一下立即同步');
  b.dataset.tip=tip;b.title=tip;
}
function render(){
  if(!D)return;
  const ae=document.activeElement,qaF=ae&&ae.id==='qa_in'?[ae.selectionStart,ae.selectionEnd]:null;
  try{document.body.dataset.view===view?stay(()=>keepInner(_render)):_render()}finally{if(qaF){const i=$('#qa_in');if(i){i.focus();try{i.setSelectionRange(qaF[0],qaF[1])}catch(e){}}}}
}
function _render(){
  document.body.dataset.view=view;document.body.toggleAttribute('data-plug',isPlug(view));
  document.body.classList.toggle('work',view==='work');applySide();document.body.classList.toggle('nofab',view==='work'||view==='compose');
  renderNav();header();renderScan();renderAI();
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('on'));
  if(view==='home'){$('#v-home').classList.add('on');if(!(HL&&HL.drag))homeDraw()}
  else if(view==='mail'){if(MBOX!=='inbox')return showBox();if(enterMail())return;$('#v-mail').innerHTML=`<div class="wbwait"><div class="spinner"></div>正在读取邮件……</div>`;$('#v-mail').classList.add('on');if(!MAILS)loadMails().then(()=>{if(view==='mail')render()})}
  else if(view==='settings'){$('#v-settings').classList.add('on')}
  else if(view==='rules'){$('#v-rules').classList.add('on');rulesDraw()}
  else if(view==='about'){const va=$('#v-about');if(!va.innerHTML)va.innerHTML=aboutView();va.classList.add('on');faqFill($('#abFaq'))}
  else if(view==='contacts'){$('#v-contacts').classList.add('on');if(!$('#v-contacts').dataset.loaded)contactsView()}
  else if(view==='summary'){$('#v-summary').classList.add('on');if(!$('#v-summary').dataset.loaded)reportView()}
  else if(view==='kb'){$('#v-kb').classList.add('on');if(!$('#v-kb').innerHTML.trim()||!KB.items)kbView();else renderKB()}
  else if(view==='todos'){$('#v-list').dataset.k='todos';$('#v-list').innerHTML=todosView();$('#v-list').classList.add('on');$('#tdDtl')&&($('#tdDtl').style.top=TDT+'px')}
  else if(view==='compose'){$('#v-compose').classList.add('on');renderNewMail()}
  else if(view==='agenda'){$('#v-agenda').innerHTML=agendaView();$('#v-agenda').classList.add('on')}
  else if(isBoard(view)&&!boardOf(view)){view='home';try{history.replaceState({v:view},'',vurl(view))}catch(e){}return _render()}   // 看板关掉或删掉了
  else if(isPlug(view)){$('#v-plug').classList.add('on');PLUG[view].view()}
  else if(isBoard(view)){$('#v-board').classList.add('on');boardPage()}
  else if(view==='work'){if(!WB.mid&&MBOX!=='inbox')return showBox();if(!WB.mid){view='home';return _render()}$('#v-work').classList.add('on');renderWorkList();renderWork()}
  else{view='home';return _render()}
}

/* ---------- 手动待办：一句话添加 / 详细添加 / 从文字提取 / 编辑 ---------- */
let QA={text:'',pv:null,busy:false},QAH=null,QSEQ=0;
const WDN='一二三四五六日';
function dlShort(iso){if(!iso)return'';const d=new Date(iso);const n=new Date();const days=Math.round((new Date(d.toDateString())-new Date(n.toDateString()))/86400000);
  const day=days===0?'今天':days===1?'明天':days===2?'后天':`${d.getMonth()+1}月${d.getDate()}日 周${WD[d.getDay()]}`;
  const tm=(d.getHours()===18&&d.getMinutes()===0)?'':` ${pad(d.getHours())}:${pad(d.getMinutes())}`;return day+tm}
function metaTags(x,withDl){return [
    withDl&&x.deadline?`<span class="tg dl">${ic('clock')}${esc(dlShort(x.deadline))}</span>`:'',
    x.priority===1?`<span class="tg imp">重要</span>`:'',
    x.repeat_label||x.repeat?`<span class="tg rp">${ic('refresh')}${esc(x.repeat_label||repLabel(x.repeat))}</span>`:'',
    ...(x.tags||[]).map(g=>`<span class="tg pv2">${esc(g)}</span>`),
    ...(x.people||[]).map(g=>`<span class="tg">${ic('user')}${esc(g)}</span>`)].join('')}
function repLabel(r){if(!r)return'';return r.type==='weekly'?'每周'+WDN[(r.day||0)%7]:r.type==='monthly'?`每月 ${r.day||1} 号`:({daily:'每天',workday:'每个工作日',monthend:'每月底'})[r.type]||''}
function qaPvHtml(){const x=QA.pv;if(!QA.text.trim())return '';
  if(!x)return '<span>识别中…</span>';
  return `<span>将添加</span><b>${esc(x.title)}</b>${metaTags(x,true)}${x.deadline?'':'<span>（没有截止时间）</span>'}<span>· 回车添加</span>`}
function qaddBar(){return `<div class="qadd">${ic('plus')}<input id="qa_in" value="${esc(QA.text)}" autocomplete="off" placeholder="添加待办，比如「周五前催张三交报价」「每周一上午10点汇总各组进度」，回车添加" oninput="qaInput(this)" onkeydown="qaKey(event)">
  <button class="btn sm ghost" onclick="openExtract()" title="把聊天记录、会议纪要粘贴进来，自动拆出几件待办">${ic('text')}从文字提取</button>
  <button class="btn sm ghost" onclick="openTodoEdit(null,{title:QA.text})" title="填写截止时间、重复、备注">详细添加</button>
  <button class="btn sm pri" onclick="qaAdd()" ${QA.busy?'disabled':''}>添加</button></div>
  <div class="qa-pv" id="qa_pv">${qaPvHtml()}</div>`}
function qaInput(el){if(el.isComposing)return;QA.text=el.value;QA.pv=null;const pv=$('#qa_pv');if(pv)pv.innerHTML=qaPvHtml();
  clearTimeout(QAH);if(!QA.text.trim())return;const seq=++QSEQ;
  QAH=setTimeout(async()=>{const r=await post('/api/todo/manual/parse',{text:QA.text});if(seq!==QSEQ||!r.ok)return;QA.pv=r.result;const p=$('#qa_pv');if(p)p.innerHTML=qaPvHtml()},220)}
function qaKey(e){if(e.isComposing)return;if(e.key==='Enter'){e.preventDefault();qaAdd()}else if(e.key==='Escape'){e.target.value='';qaInput(e.target)}}
async function qaAdd(){const text=QA.text.trim();if(!text){const i=$('#qa_in');if(i)i.focus();return}if(QA.busy)return;QA.busy=true;
  const r=await post('/api/todo/manual/add',{text});QA.busy=false;
  if(!r.ok)return toast('添加失败：'+(r.error||''),5000);
  const t=r.result[0];QA={text:'',pv:null,busy:false};QSEQ++;
  toast(`已添加：${t.title}${t.raw_deadline?'（'+dlShort(t.raw_deadline)+'）':''}`);await load();const i=$('#qa_in');if(i)i.focus()}

function manualItem(t,snz){
  const cls=[t.due_cls||'','k-manual',snz&&!t.moved?'snz':''].join(' ');
  const due=dueTag(t,snz);
  const check=checkBtn(t);
  const more=['edit',...(canCal(t)?['cal']:[]),...(snz?['unsnooze']:[]),'del'];
  const pp=(t.people||[]).filter(Boolean);
  const actions=t.status==='done'?'':`<button class="btn sm soft" title="让 AI 按这条待办写一封邮件${pp.length?'给 '+esc(pp.join('、')):''}，看过再放进草稿箱" onclick="todoMail(${jsArg(t.id)})">${ic('spark')}AI 写邮件</button>
     <button class="btn sm" onclick="openTodoEdit(${jsArg(t.id)})">${ic('pen')}编辑</button>
     ${t.status==='open'?`<button class="btn sm" onclick="snoozeMenu(this,${jsArg(t.id)})">${ic('alarm')}推迟</button>`:''}
     <button class="btn sm ghost more" title="更多" onclick="moreMenu(this,${jsArg(t.id)},'','',${jsArg(more.join(','))})">···</button>`;
  return `<div class="item ${cls}">${check}<div class="body">
    <div class="ttr"><div class="tt"><span class="chip kd mn" title="你自己添加的待办">手动</span><span style="cursor:pointer" title="点击编辑" onclick="openTodoEdit(${jsArg(t.id)})">${esc(t.title)}</span></div>
      ${due?`<div class="duew" title="${esc(t.deadline_fmt||'')}">${due}</div>`:''}</div>
    ${snzTag(t,snz)}
    ${t.note?`<div class="snip">${esc(t.note)}</div>`:''}
    <div class="ib"><div class="im">${metaTags(t,false)}${t.meeting?`<span class="tg">${ic('video')}会议</span>`:''}<span>记于 ${fmtTime(t.created)}</span>${t.status!=='done'&&t.age>=3?`<span class="agep ${t.age>=14?'red':t.age>=7?'amber':''}">已放 ${t.age} 天</span>`:''}${t.has_event?`<span title="已加入日历">${ic('cal','i" style="width:13px;height:13px')}</span>`:''}</div>
      ${actions?`<div class="ia">${actions}</div>`:''}</div>
  </div></div>`}
/* 手动待办 → 写邮件：把标题、备注（含建议里的依据和下一步）和相关人交给写邮件的 AI，收件人由它从联系人里找 */
async function todoMail(id){const t=findTodoAny(id);if(!t)return toast('找不到这条待办，刷新一下再试');
  await openNewMail();
  if(NM&&(NM.subject||NM.body||NM.to.length)&&!await uiConfirm('「写邮件」里还有一封没写完的邮件，换成这一封吗？（没写完的那封会被清掉）',{ok:'换成这封'}))return;
  NM=nmBlank();renderNewMail();
  const pp=(t.people||[]).filter(Boolean),tags=(t.tags||[]).filter(Boolean);
  return nmAsk(`按这条待办写一封邮件：${t.title}${t.note?'\n'+t.note:''}${pp.length?'\n收件人：'+pp.join('、'):''}${tags.length?'\n涉及：'+tags.join('、'):''}`)}
async function delTodo(id){const t=findTodoAny(id);if(!await uiConfirm(`删除「${t?t.title:'这条待办'}」？\n删除后无法恢复。做完了的事建议点左边的圆圈标记完成。`,{ok:'删除',danger:true}))return;
  const r=await post('/api/todo/manual/delete',{id});if(!r.ok)return toast(r.error||'删除失败',5000);toast('已删除');closeTE();DONE=null;load()}
function findTodoAny(id){return [...(D.open_all||[]),...D.alerts,...D.forwards,...D.mine,...D.approves,...D.suspected,...(D.snoozed||[]),...(DONE||[])].find(x=>x.id===id)}

/* 编辑窗口（新建和修改共用） */
let TE=null;
function openTodoEdit(id,pre){closePop();const t=id?findTodoAny(id):null;if(id&&!t)return toast('找不到这条待办，刷新一下再试');
  pre=pre||{};const dl=t?t.raw_deadline:(pre.deadline||null);
  TE={id:id||null,manual:t?!!t.manual:true,title:t?t.title:(pre.title||''),
    date:dl?dl.slice(0,10):'',time:dl?dl.slice(11,16):'',priority:(t||pre).priority||2,
    repeat:t?(t.repeat||null):(pre.repeat||null),tags:[...((t||pre).tags||[])],people:((t||pre).people||[]).join('、'),
    note:t?(t.note||''):(pre.detail||''),source:t?'':(pre.source||''),
    msg_id:t&&!t.manual?t.msg_id:'',status:t?t.status:'open'};
  if(!t&&TE.title&&!pre.deadline){post('/api/todo/manual/parse',{text:TE.title}).then(r=>{if(!r.ok||!TE||TE.id)return;const x=r.result;teSync();
    Object.assign(TE,{title:x.title,date:x.deadline?x.deadline.slice(0,10):'',time:x.deadline?x.deadline.slice(11,16):'',priority:x.priority,repeat:x.repeat,tags:x.tags,people:(x.people||[]).join('、')});renderTE()})}
  $('#teMask').classList.add('on');renderTE();setTimeout(()=>{const i=$('#te_title');if(i){i.focus();i.setSelectionRange(i.value.length,i.value.length)}},30)}
function closeTE(){$('#teMask').classList.remove('on');TE=null}
function teSync(){if(!TE||!$('#te_title'))return;TE.title=$('#te_title').value;TE.date=$('#te_date').value;TE.time=$('#te_time').value;
  TE.people=$('#te_people').value;TE.note=$('#te_note').value;
  if(TE.manual){const ty=$('#te_rep').value;if(!ty)TE.repeat=null;else{TE.repeat={type:ty,time:TE.time||'18:00'};
    if(ty==='weekly')TE.repeat.day=+(($('#te_rwd')||{}).value||0);if(ty==='monthly')TE.repeat.day=+(($('#te_rmd')||{}).value||1)}}}
function teQuick(k){teSync();const d=new Date();const f=x=>`${x.getFullYear()}-${pad(x.getMonth()+1)}-${pad(x.getDate())}`;
  if(k==='none'){TE.date='';TE.time=''}else{if(k==='tomorrow')d.setDate(d.getDate()+1);
    if(k==='fri')d.setDate(d.getDate()+((4-((d.getDay()+6)%7)+7)%7));
    if(k==='mon')d.setDate(d.getDate()+(7-((d.getDay()+6)%7)));
    if(k==='monthend')d.setMonth(d.getMonth()+1,0);
    TE.date=f(d);if(!TE.time)TE.time='18:00'}renderTE()}
function teRep(ty){teSync();if(!ty){TE.repeat=null;return renderTE()}const d=TE.date?new Date(TE.date+'T12:00'):new Date();
  TE.repeat={type:ty,time:TE.time||'18:00'};if(ty==='weekly')TE.repeat.day=(d.getDay()+6)%7;if(ty==='monthly')TE.repeat.day=d.getDate();renderTE()}
function teTag(p){teSync();TE.tags.includes(p)?TE.tags=TE.tags.filter(x=>x!==p):TE.tags.push(p);renderTE()}
function renderTE(){if(!TE)return;const m=$('#teModal');const r=TE.repeat||{};const mm=m.querySelector('.mmain'),top=mm?mm.scrollTop:0;
  setTimeout(()=>{const x=m.querySelector('.mmain');if(x)x.scrollTop=top},0);
  const provs=D.groups||[];const tags=[...new Set([...provs,...TE.tags])];
  m.innerHTML=`<div class="mh"><h3>${TE.id?'编辑待办':'添加待办'}</h3>${TE.id&&!TE.manual?'<span class="chip kd">来自邮件</span>':''}<button class="x" onclick="closeTE()">×</button></div>
  <div class="mmain">
    ${TE.source?`<div class="te-src">原文：${esc(TE.source)}</div>`:''}
    <div class="f"><label>要做什么</label><input id="te_title" value="${esc(TE.title)}" placeholder="比如：催张三交下季度预算表"></div>
    <div class="te-row"><div class="f"><label>截止日期</label><input type="date" id="te_date" value="${esc(TE.date)}"></div>
      <div class="f"><label>时间</label><input type="time" id="te_time" value="${esc(TE.time)}"></div></div>
    <div class="te-qk" style="margin:-6px 0 14px">${[['today','今天'],['tomorrow','明天'],['fri','本周五'],['mon','下周一'],['monthend','月底'],['none','不设截止']].map(([k,l])=>`<span class="fchip" onclick="teQuick('${k}')">${l}</span>`).join('')}</div>
    <div class="te-row">
      ${TE.manual?`<div class="f"><label>重复</label><div style="display:flex;gap:6px"><select id="te_rep" onchange="teRep(this.value)">
        ${[['','不重复'],['daily','每天'],['workday','每个工作日'],['weekly','每周'],['monthly','每月几号'],['monthend','每月底']].map(([k,l])=>`<option value="${k}" ${(r.type||'')===k?'selected':''}>${l}</option>`).join('')}</select>
        ${r.type==='weekly'?`<select id="te_rwd" style="width:90px">${[...WDN].map((w,i)=>`<option value="${i}" ${(r.day||0)===i?'selected':''}>周${w}</option>`).join('')}</select>`:''}
        ${r.type==='monthly'?`<input id="te_rmd" type="number" min="1" max="31" value="${r.day||1}" style="width:80px">`:''}</div></div>`:'<div></div>'}
      <div class="f"><label>优先级</label><div style="display:flex;gap:6px;height:36px;align-items:center">
        <span class="pv ${TE.priority!==1?'on':''}" onclick="teSync();TE.priority=2;renderTE()">普通</span><span class="pv ${TE.priority===1?'on':''}" onclick="teSync();TE.priority=1;renderTE()">重要</span></div></div></div>
    ${TE.repeat?`<div class="tipline" style="margin:-6px 0 14px">做完一次会自动生成下一次${TE.date?'':'；不填截止日期时从最近的一次开始'}</div>`:''}
    <div class="f"><label>标签（分组）</label><div style="display:flex;gap:6px;flex-wrap:wrap">${tags.map(p=>`<span class="pv ${TE.tags.includes(p)?'on':''}" onclick="teTag(${jsArg(p)})">${esc(p)}</span>`).join('')||'<span class="tipline">联系人里还没有分组</span>'}</div></div>
    <div class="f"><label>相关的人（用顿号隔开）</label><input id="te_people" value="${esc(TE.people)}" placeholder="比如：张三、李四"></div>

    <div class="f" style="margin:0"><label>备注</label><textarea id="te_note" placeholder="背景、要交给谁、注意事项">${esc(TE.note)}</textarea></div>
  </div>
  <div class="mf">${TE.id&&TE.manual?`<button class="btn" style="color:var(--redInk)" onclick="delTodo(${jsArg(TE.id)})">删除</button>`:''}
    ${TE.msg_id?`<button class="btn" onclick="openMsg(${jsArg(TE.msg_id)})">${ic('open')}在 Outlook 打开原邮件</button>`:''}
    <span class="sp"></span><button class="btn" onclick="closeTE()">取消</button><button class="btn pri" id="te_save" onclick="saveTE()">${TE.id?'保存':'添加'}</button></div>`}
async function saveTE(){teSync();const x=TE;if(!x.title.trim())return toast('先写一下要做什么');
  const fields={title:x.title.trim(),deadline:x.date?`${x.date}T${x.time||'18:00'}`:null,priority:x.priority,tags:x.tags,
    people:x.people.split(/[、,，;；\s]+/).map(s=>s.trim()).filter(Boolean),detail:x.note};
  if(x.manual){fields.repeat=x.repeat;if(fields.repeat&&x.time)fields.repeat.time=x.time}
  if(x.source&&!x.id)fields.source=x.source;
  const b=$('#te_save');b.disabled=true;
  const r=x.id?await post('/api/todo/manual/update',{id:x.id,fields}):await post('/api/todo/manual/add',{item:fields});
  b.disabled=false;if(!r.ok)return toast('保存失败：'+(r.error||''),5000);
  toast(x.id?'已保存':'已添加');if(!x.id){QA={text:'',pv:null,busy:false}}closeTE();DONE=null;load()}

/* 从文字提取：粘贴聊天记录 / 会议纪要，拆出几件待办，勾选后添加 */
let EX=null;
function openExtract(){EX={text:'',items:null,busy:false,engine:''};$('#exMask').classList.add('on');renderEX();setTimeout(()=>{const t=$('#ex_text');if(t)t.focus()},30)}
function closeEX(){$('#exMask').classList.remove('on');EX=null}
function exSync(){if(!EX)return;const t=$('#ex_text');if(t)EX.text=t.value;
  document.querySelectorAll('#exModal .ex-it').forEach(r=>{const it=EX.items[+r.dataset.i];it.on=r.querySelector('input[type=checkbox]').checked;it.title=r.querySelector('.ex-t').value;
    const d=r.querySelector('.ex-d').value;it.deadline=d?(d+'T'+((it.deadline||'').slice(11,16)||'18:00')):null})}
function renderEX(){if(!EX)return;const m=$('#exModal');const n=(EX.items||[]).filter(x=>x.on).length;
  m.innerHTML=`<div class="mh"><h3>${EX.meeting?'从会议纪要提取待办':'从文字提取待办'}</h3><span class="tipline">${D.ai_enabled?'用 AI 找出需要你做的事':'AI 模式没开，按行用规则提取，开了 AI 会更准'}</span><button class="x" onclick="closeEX()">×</button></div>
  <div class="mmain">
    ${EX.items?'':`<div class="f" style="margin:0"><label>把微信聊天、会议纪要、自己的笔记粘贴到这里</label><textarea id="ex_text" style="min-height:260px" placeholder="比如：\n1. 下周三前把预算表再核一遍\n2. 周五提交促销申请\n3. 张三明天会把表发过来">${esc(EX.text)}</textarea></div>`}
    ${EX.items?(EX.items.length?`<div class="tipline" style="margin-bottom:10px">找到 ${EX.items.length} 件事${EX.engine==='ai'?'（AI）':'（规则）'}，取消勾选不需要的，标题和日期可以直接改</div>`
      +EX.items.map((x,i)=>`<div class="ex-it ${x.on?'':'off'}" data-i="${i}"><input type="checkbox" ${x.on?'checked':''} onchange="exSync();renderEX()">
        <div class="exb"><div class="exr"><input type="text" class="ex-t" value="${esc(x.title)}"><input type="date" class="ex-d" value="${esc((x.deadline||'').slice(0,10))}"></div>
        ${x.detail||x.repeat||(x.tags||[]).length||(x.people||[]).length||x.priority===1?`<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">${metaTags(x,false)}${x.detail?`<span class="ex-src">${esc(x.detail)}</span>`:''}</div>`:''}
        ${x.source?`<div class="ex-src">原文：${esc(x.source)}</div>`:''}</div></div>`).join('')
      :emptyBox('没找到需要你做的事，可以回去改一下内容再试')):''}
  </div>
  <div class="mf">${EX.items?`<button class="btn" onclick="exSync();EX.items=null;renderEX()">${ic('back')}重新粘贴</button>`:''}<span class="sp"></span><button class="btn" onclick="closeEX()">取消</button>
    ${EX.items?`<button class="btn pri" onclick="exAdd()" ${n?'':'disabled'}>添加选中的 ${n} 件</button>`
      :`<button class="btn pri" onclick="exRun()" ${EX.busy?'disabled':''}>${EX.busy?'<span class="spinner" style="width:13px;height:13px;border-width:2px"></span>正在提取…':ic('spark')+'提取待办'}</button>`}</div>`}
async function exRun(){exSync();if(!EX.text.trim())return toast('先粘贴内容');EX.busy=true;renderEX();
  const r=await post('/api/todo/manual/extract',{text:EX.text});if(!EX)return;EX.busy=false;
  if(!r.ok){renderEX();return toast('提取失败：'+(r.error||''),5000)}EX.items=r.result.items.map(x=>({...x,on:true}));EX.engine=r.result.engine;renderEX()}
async function exAdd(){exSync();const items=EX.items.filter(x=>x.on&&x.title.trim()).map(({on,...x})=>x);if(!items.length)return;
  const r=await post('/api/todo/manual/add',{items});if(!r.ok)return toast('添加失败：'+(r.error||''),5000);toast(`已添加 ${r.result.length} 件待办`);closeEX();await load();if(MT)renderMT()}
document.addEventListener('keydown',e=>{if(e.key!=='Escape'||document.querySelector('.uidlg'))return;if(HL&&!BE){if(!HL.drag)hlCancel()}else if(BE){closeBE()}else if(TE){closeTE()}else if(EX&&!EX.busy){closeEX()}else if(PK){closePeek()}else if(MT){closeMT()}});

/* ---------- 日程和会议 ---------- */
/* 周末打开日程：右边时间表默认就是下周（这周基本过完了） */
const agWk0=()=>[0,6].includes(new Date().getDay())?1:0;
let AG=null,AG_BUSY=false,AG_WK=agWk0();
/* 首页「日程和截止」用自己的一份（昨天 ~ 未来 7 天），不改日程页正在看的那一周 */
let HAG=null,HAG_BUSY=false;
async function loadHomeAgenda(refresh){if(HAG_BUSY)return;HAG_BUSY=true;const d=await getJ(`/api/agenda?back=1&ahead=7${refresh?'&refresh=1':''}`);HAG_BUSY=false;
  agFresh(d);HAG=d||{items:[],error:OFFLINE};HAG._t=Date.now();if(view==='home')render()}
const agFind=key=>[...(AG&&AG.items||[]),...(HAG&&HAG.items||[]),...OM_EV].find(x=>x.key===key);
function agWeek(){const t=new Date();const f=new Date(t.getFullYear(),t.getMonth(),t.getDate()-((t.getDay()+6)%7)+7*AG_WK);const l=new Date(f.getFullYear(),f.getMonth(),f.getDate()+6);return {f,l}}
/* 日程页一次读两周：右边周历是这一周，左边时间线从今天（或这周一）排到下周日 */
function agSpan(){const {f}=agWeek(),t=new Date(),tk=dkey(t);
  const e1=new Date(f.getFullYear(),f.getMonth(),f.getDate()+13),e2=new Date(t.getFullYear(),t.getMonth(),t.getDate()+13),end=e1>e2?e1:e2;
  return {f,end,from:AG_WK<0||AG_WK>1?dkey(f):tk,to:dkey(end)}}
/* 点时间线上的日期：右边周历翻到那一周 */
function agWeekOf(k){const t=new Date(),m0=new Date(t.getFullYear(),t.getMonth(),t.getDate()-((t.getDay()+6)%7)),d=new Date(k+'T12:00');
  const w=Math.floor((d-m0)/(7*864e5));if(w===AG_WK)return;AG_WK=Math.max(-8,Math.min(8,w));AG=null;render()}
/* 先拿来用的是很久以前读的日历（比如隔了一夜）：后台正在重读，过几秒换成新的 */
let AG_RE=0;
function agFresh(d){if(d&&!d.error&&Date.now()-new Date(d.time)>18e5&&Date.now()-AG_RE>6e4){AG_RE=Date.now();setTimeout(()=>{if(view==='agenda')loadAgenda();else loadHomeAgenda()},9000)}}
async function loadAgenda(refresh){if(AG_BUSY)return;AG_BUSY=true;const {f,end}=agSpan(),wk=AG_WK,t0=new Date(dkey(new Date())+'T12:00');
  const dd=d=>Math.round((new Date(dkey(d)+'T12:00')-t0)/864e5);
  const d=await getJ(`/api/agenda?back=${Math.max(0,-dd(f))}&ahead=${Math.max(0,dd(end))}${refresh?'&refresh=1':''}`);AG_BUSY=false;
  if(wk!==AG_WK){AG=null;return loadAgenda()}     // 读的过程中翻了周：这份数据不是现在要的
  agFresh(d);AG=d||{items:[],error:OFFLINE};AG.wk=wk;AG._t=Date.now();if(view==='home'||view==='agenda')render()}
const dkey=d=>`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
/* 一个日程占哪几天：跨天的全天事件（比如出差 3 天）每一天都算；普通会议只算开始那天 */
function evDays(m){const k0=m.start.slice(0,10);if(!m.all_day||!m.end)return [k0];const out=[];const d=new Date(k0+'T12:00'),e=new Date(m.end);
  while(out.length<62){out.push(dkey(d));d.setDate(d.getDate()+1);if(d>=e)break}return out}
function mtState(m){const now=new Date();const s=new Date(m.start),e=new Date(m.end);
  return m.canceled?'cx':e<now?'past':(s<=now&&now<=e)?'now':''}
function mtMeta(m){return [m.canceled?'<span class="tg imp">已取消</span>':'',mtState(m)==='now'?'<span class="tg dl">进行中</span>':'',
  m.mine?'<span>我组织</span>':m.organizer_name?`<span>${esc(m.organizer_name)} 组织</span>`:'',
  m.attendees.length?`<span>${m.attendees.length} 人</span>`:'',m.location?`<span>${esc(m.location)}</span>`:(m.join_url?'<span>线上</span>':''),
  m.recurring?`<span class="mi2">${ic('refresh')}重复</span>`:'',m.has_notes?`<span class="mi2">${ic('pen')}有纪要${m.todo_count?` · ${m.todo_count} 件待办`:''}</span>`:''].join('')}
/* 入会：快开始（30 分钟内）或进行中才用醒目按钮；今天晚些的会是浅按钮；以后的会只给一个小链接 */
function joinBtn(m,sm){if(!m.join_url||m.canceled||mtState(m)==='past')return '';const open=`event.stopPropagation();window.open(${jsArg(m.join_url)},'_blank')`;
  const st=mtState(m),mins=(new Date(m.start)-new Date())/6e4,today=m.start.slice(0,10)===dkey(new Date());
  if(st==='now'||mins<=30)return `<button class="btn sm pri" title="打开会议链接" onclick="${open}">${ic('video')}入会</button>`;
  if(today)return `<button class="btn sm ghost" title="打开会议链接" onclick="${open}">${ic('video')}入会</button>`;
  return `<a class="lnk" style="font-size:12px;white-space:nowrap" title="打开会议链接" onclick="${open}">会议链接</a>`}
/* 今天：时间轴（实色=会议，绿色=你放进日历的安排，虚线=建议）。建议只在点「放进日历」后才写进 Outlook。 */
const SG={busy:{},min:{},skip:(()=>{try{const o=JSON.parse(localStorage.getItem('sgSkip')||'{}');return o.d===dkey(new Date())?new Set(o.ids):new Set()}catch(e){return new Set()}})()};
function sgSkipSave(){try{localStorage.setItem('sgSkip',JSON.stringify({d:dkey(new Date()),ids:[...SG.skip]}))}catch(e){}}
const hm=d=>`${pad(d.getHours())}:${pad(d.getMinutes())}`;
function estMin(t){const s=t.title||'';
  if(t.kind==='approve')return 15;if(t.kind==='forward')return 20;
  if(/汇总|报告|周报|方案|核算|预测|整理|统计|分析|规划|计划|材料|PPT|梳理/i.test(s))return 60;
  if(/回复|确认|反馈|告知|回传|催/.test(s))return 20;return 30}
function todayData(){const now=new Date(),tk=dkey(now);
  const items=(AG&&AG.items||[]).filter(m=>evDays(m).includes(tk)&&!m.canceled);
  const meets=items.filter(m=>!m.all_day);
  const busy=meets.map(m=>[new Date(m.start),new Date(m.end)]);
  const at=h=>{const d=new Date(now);d.setHours(Math.floor(h),Math.round((h%1)*60),0,0);return d};
  busy.push([at(12),at(13.5)]);                                     // 午休不排建议
  let t0=new Date(Math.ceil(now.getTime()/(15*6e4))*15*6e4);if(t0<at(9))t0=at(9);const end=at(18);
  busy.sort((a,b)=>a[0]-b[0]);const gaps=[];let cur=t0;
  for(const [s,e] of busy){if(e<=cur)continue;if(s>cur)gaps.push([cur,s<end?s:end]);if(e>cur)cur=e;if(cur>=end)break}
  if(cur<end)gaps.push([cur,end]);
  const free=gaps.filter(g=>g[1]-g[0]>=20*6e4);
  const freeMin=Math.round(free.reduce((a,g)=>a+(g[1]-g[0]),0)/6e4);
  // 候选：今天的重点 → 逾期 / 今天到期 → 快到期；已经放进今天日历的、你说「不用」的不再建议
  const planned=new Set(items.filter(m=>m.planned).map(m=>m.subject));
  const all=todosAll(),byId=Object.fromEntries(all.map(t=>[t.id,t]));
  const cand=[];const add=t=>{if(t&&!cand.includes(t)&&!SG.skip.has(t.id)&&!(t.block&&t.block.start.slice(0,10)===tk)&&!planned.has(sgTitle(t)))cand.push(t)};
  ((D.tips&&D.tips.top)||[]).forEach(x=>add(byId[x.id]));
  all.filter(t=>t.due_cls==='over'||t.due_cls==='today').forEach(add);all.filter(t=>t.due_cls==='soon').forEach(add);
  const g2=free.map(g=>[new Date(g[0]),g[1]]),sugs=[];
  for(const t of cand){if(sugs.length>=3)break;const mins=SG.min[t.id]||estMin(t);
    const g=g2.find(g=>g[1]-g[0]>=mins*6e4);if(!g)continue;
    const s=new Date(g[0]),e=new Date(s.getTime()+mins*6e4);sugs.push({t,s,e,mins});g[0]=new Date(e.getTime()+5*6e4)}
  return {now,tk,items,meets,sugs,freeMin,allDay:items.filter(m=>m.all_day)}}
function sgTitle(t){return (t.title||'').replace(/^(转达(省区)?|回复|转发)[:：]\s*/,'').slice(0,40)}
function sgRows(td,full){if(!td.sugs.length)return '';
  const opts=m=>[15,20,30,45,60,90,120].map(v=>`<option value="${v}" ${v===m?'selected':''}>${v<60?v+' 分钟':v/60+' 小时'}</option>`).join('');
  return `<div class="sgl">${td.sugs.map(x=>`<div class="sgr"><span class="sgt">${hm(x.s)}</span>
    <div class="sgb" onclick="mtTodo(${jsArg(x.t.id)})"><div class="tt">${esc(sgTitle(x.t))}</div>${full?`<div class="mm">${x.t.due_cls==='over'?'已逾期':x.t.due_cls==='today'?'今天到期':x.t.due_cls==='soon'?'快到期':'今天的重点'}${x.t.who?' · '+esc(x.t.who):''}</div>`:''}</div>
    ${full?`<select class="sgm" onchange="SG.min[${jsArg(x.t.id)}]=+this.value;render()" title="预计要多久">${opts(x.mins)}</select>`:''}
    <button class="btn sm" ${SG.busy[x.t.id]?'disabled':''} onclick="sgAdd(${jsArg(x.t.id)})">${SG.busy[x.t.id]?'写入中…':'放进日历'}</button>
    ${full?`<button class="btn sm ghost" title="今天不建议这件" onclick="sgSkip(${jsArg(x.t.id)})">不用</button>`:''}</div>`).join('')}</div>`}
function adoptBar(td){if(!td.sugs.length)return '';
  return `<div class="adopt">虚线是建议，点了才写进日历<span class="sp"></span><button class="btn sm pri" onclick="sgAddAll()" ${Object.values(SG.busy).some(Boolean)?'disabled':''}>${td.sugs.length>1?`放进日历（${td.sugs.length} 段）`:'放进日历'}</button></div>`}
async function sgAdd(id,quiet){const td=todayData();const x=td.sugs.find(s=>s.t.id===id);if(!x)return;
  SG.busy[id]=true;render();
  const r=await post('/api/agenda/block',{title:sgTitle(x.t),start:`${td.tk}T${hm(x.s)}`,minutes:x.mins,todo_id:id});SG.busy[id]=false;
  if(!r.ok){render();return toast('没放进去：'+(r.error||'Outlook 没有响应'))}
  x.t.block=r.result;if(!quiet)toast(`已放进 Outlook 日历：${hm(x.s)} ${sgTitle(x.t)}`);
  if(AG){AG.items.push({key:'tmp-'+r.result.event_id,event_id:r.result.event_id,subject:sgTitle(x.t),start:`${td.tk}T${hm(x.s)}:00`,end:`${td.tk}T${hm(x.e)}:00`,planned:true,all_day:false,attendees:[],canceled:false})}
  render();if(!quiet)setTimeout(()=>loadAgenda(true),1500);return true}
async function sgAddAll(){const td=todayData();let n=0;for(const x of td.sugs){if(await sgAdd(x.t.id,true))n++}
  toast(`已放进 Outlook 日历 ${n} 段时间`);setTimeout(()=>loadAgenda(true),1500)}
function sgSkip(id){SG.skip.add(id);sgSkipSave();render()}
async function tlPlanned(key){const m=(AG&&AG.items||[]).find(x=>x.key===key);if(!m)return;
  const t=todosAll().find(t=>t.block&&String(t.block.event_id)===String(m.event_id));
  const s=new Date(m.start),e=new Date(m.end);
  if(!await uiConfirm(`「${m.subject}」${hm(s)}–${hm(e)} 是你放进日历的时间。\n要取消这段安排吗？（Outlook 里会改名为「[已删除] …」，不会真的删除）`,{ok:'取消这段安排',cancel:t?'先不改':'关闭'}))return;
  const r=await post('/api/agenda/unblock',{event_id:m.event_id,title:m.subject});if(!r.ok)return toast('没改成：'+(r.error||''));
  if(t)delete t.block;AG.items=AG.items.filter(x=>x.key!==key);render();toast('已取消这段安排');setTimeout(()=>loadAgenda(true),1500)}
function freeLabel(td){const h=td.now.getHours();if(h>=18)return '已经过了下班时间';const m=td.freeMin;
  return m<20?(td.meets.some(x=>!x.planned&&mtState(x)!=='past')?'今天基本排满了':'离下班不到 20 分钟'):m<60?`还有 ${m} 分钟空着`:`还有 ${Math.floor(m/60)} 小时${m%60>=15?' '+(m%60)+' 分':''}空着`}
/* 日历没连上是正常情况，不当成出错；临时没读到的给「重试」，原因悬停可看 */
function calTip(a,retry,m){return !a.error?'':a.nocal?`<div class="caltip" style="margin:${m}">连上日历后，这里会显示会议<button class="btn sm" onclick="openSetup()">去设置</button></div>`
  :`<div class="caltip" style="margin:${m}" title="${esc(a.error)}">日历暂时没读到${a.items.length?'，下面是上次的内容':''}<button class="btn sm" onclick="this.disabled=true;${retry}">重试</button></div>`}
function agendaPanel(){if(HAG&&Date.now()-HAG._t>300000&&!HAG_BUSY)setTimeout(()=>loadHomeAgenda(),0);
  const head=`<div class="ph">${ic('cal')}<h2>日程</h2><span class="sp"></span><a class="lnk" onclick="go('agenda')">打开日程 ›</a></div>`;
  if(!HAG){if(!HAG_BUSY)setTimeout(()=>loadHomeAgenda(),0);return `<div class="panel">${head}<div class="pb"><div class="tipline">正在读取 Outlook 日历……</div></div></div>`}
  const now=new Date(),tk=dkey(now);
  const meets=HAG.items.filter(m=>!m.canceled&&!m.planned);const md={};meets.forEach(m=>evDays(m).forEach(k=>{md[k]=1}));
  const dues=[...D.alerts,...D.forwards,...D.mine,...D.approves].filter(t=>t.deadline);const dd={};dues.forEach(t=>{(dd[t.deadline.slice(0,10)]=dd[t.deadline.slice(0,10)]||[]).push(t)});
  const st=new Date(now.getFullYear(),now.getMonth(),now.getDate()-((now.getDay()+6)%7));
  let cal='一二三四五六日'.split('').map(w=>`<i>${w}</i>`).join('');
  for(let i=0;i<14;i++){const d=new Date(st.getFullYear(),st.getMonth(),st.getDate()+i),k=dkey(d);
    cal+=`<span class="${k===tk?'td':''} ${k<tk?'past':''}" title="${esc([...(dd[k]||[]).map(t=>'截止：'+t.title)].join('\n'))}" onclick="go('agenda')"><b>${d.getDate()}</b><em>${md[k]?'<u class="m"></u>':''}${dd[k]?'<u class="d"></u>':''}</em></span>`}
  const today=meets.filter(m=>evDays(m).includes(tk)).sort((a,b)=>a.start.localeCompare(b.start));
  const leftN=today.filter(m=>mtState(m)!=='past').length;
  const tRow=m=>{const s=new Date(m.start),e=new Date(m.end),st=mtState(m),mins=Math.round((e-s)/6e4);
    return `<div class="dr ${st==='past'?'past':''}" onclick="openMeeting(${jsArg(m.key)})"><div class="dt">${m.all_day?'全天':hm(s)}<small>${m.all_day?'':mins>=60?(mins/60)+'小时':mins+'分钟'}</small></div>
      <div class="db"><div class="dn">${esc(m.subject)}</div><div class="dm">${esc(m.organizer_name||'')}${m.attendees.length?` · ${m.attendees.length} 人`:''}</div></div>
      ${/btn sm pri/.test(joinBtn(m))?joinBtn(m):`<button class="btn sm ghost" onclick="event.stopPropagation();openMeeting(${jsArg(m.key)},'${st==='past'||st==='now'?'notes':'prep'}')">${st==='past'||st==='now'?ic('pen')+(m.has_notes?'看要点':'记要点'):ic('spark')+'会前准备'}</button>`}</div>`};
  const wd=k=>{const d=new Date(k+'T12:00');return `${d.getMonth()+1}/${d.getDate()} 周${'日一二三四五六'[d.getDay()]}`};
  const end=dkey(new Date(now.getFullYear(),now.getMonth(),now.getDate()+7));
  // 截止的事在左边「截止预警」里已经有了，这里只列会议；日历格子上的橙点仍然标出哪天有截止
  const next=meets.filter(m=>{const k=m.start.slice(0,10);return k>tk&&k<=end}).map(m=>({k:m.start.slice(0,10),s:m.start,m})).sort((a,b)=>a.s.localeCompare(b.s)).slice(0,6);
  const nRow=x=>`<div class="dr" onclick="openMeeting(${jsArg(x.m.key)})"><div class="dt">${x.m.all_day?'全天':hm(new Date(x.m.start))}<small>${wd(x.k)}</small></div>
      <div class="db"><div class="dn">${esc(x.m.subject)}</div><div class="dm">${esc(x.m.organizer_name||'')}${x.m.attendees.length?` · ${x.m.attendees.length} 人`:''}${x.m.join_url?' · 线上':''}</div></div>
      <button class="btn sm soft" onclick="event.stopPropagation();openMeeting(${jsArg(x.m.key)},'prep')">${ic('spark')}会前准备</button></div>`;
  return `<div class="panel hcal">${head}
    ${calTip(HAG,'loadHomeAgenda(true)','0 16px 10px')}
    <div class="hcg">${cal}</div><div class="hcl"><u class="m"></u>会议<u class="d"></u>待办截止</div>
    <div class="hsec"><div class="hst">今天<span>${today.length?`${today.length} 个会 · ${leftN?`还有 ${leftN} 个`:'已结束'}`:'没有会'}</span></div>${today.map(tRow).join('')}</div>
    <div class="hsec"><div class="hst">接下来</div>${next.map(nRow).join('')||`<div class="tipline">${HAG.nocal?'连上日历后显示':'接下来 7 天没有会议'}</div>`}</div></div>`}
/* 周历：一周 7 列 × 小时格，会议是色块，绿色是你放进日历的安排，虚线是今天的建议（点「放进日历」才写进 Outlook） */
function agLanes(evs){evs.sort((a,b)=>a.s-b.s||b.e-a.e);let cl=[],end=0;const out=[];
  const flush=()=>{const n=Math.max(...cl.map(x=>x.lane))+1;cl.forEach(x=>x.n=n);cl=[]};
  for(const x of evs){if(cl.length&&x.s>=end)flush();const used=new Set(cl.filter(y=>y.e>x.s).map(y=>y.lane));let k=0;while(used.has(k))k++;x.lane=k;cl.push(x);out.push(x);end=Math.max(end,x.e)}
  if(cl.length)flush();return out}
function agWeekHtml(byDay,dues){const {f}=agWeek(),now=new Date(),tk=dkey(now);
  const days=[...Array(7)].map((_,i)=>new Date(f.getFullYear(),f.getMonth(),f.getDate()+i));const keys=days.map(dkey);
  const td=keys.includes(tk)?todayData():null;
  let h0=8,h1=19;keys.forEach(k=>(byDay[k]||[]).filter(m=>!m.all_day&&!m.canceled).forEach(m=>{const s=new Date(m.start),e=new Date(m.end);h0=Math.min(h0,s.getHours());h1=Math.max(h1,Math.min(24,e.getHours()+(e.getMinutes()?1:0)))}));
  const HH=46,H=(h1-h0)*HH,y=d=>Math.min(H,Math.max(0,((d.getHours()+d.getMinutes()/60)-h0)*HH));
  const top=keys.map(k=>{const ad=(byDay[k]||[]).filter(m=>m.all_day),ds=dues[k]||[];
    return `<div class="wkad">${ad.map(m=>`<div class="mce ${m.canceled?'cx':''}" title="${esc(m.subject)}" onclick="openMeeting(${jsArg(m.key)})"><i>全天</i>${esc(m.subject)}</div>`).join('')}
      ${ds.slice(0,3).map(t=>`<div class="mce du ${esc(t.due_cls||'')}" title="截止：${esc(t.title)}" onclick="mtTodo(${jsArg(t.id)})"><i>截止</i>${esc(t.title)}</div>`).join('')}${ds.length>3?`<div class="mcm" onclick="agJump('${k}')">还有 ${ds.length-3} 件到期</div>`:''}</div>`}).join('');
  const hrs=[...Array(h1-h0+1)].map((_,i)=>`<div class="wkh" style="top:${i*HH}px"><span>${pad(h0+i)}:00</span></div>`).join('');
  const cols=keys.map((k,i)=>{const evs=agLanes((byDay[k]||[]).filter(m=>!m.all_day).map(m=>({m,s:new Date(m.start),e:new Date(m.end)})));
    if(td&&k===tk)td.sugs.forEach(x=>evs.push({sug:x,s:x.s,e:x.e,lane:0,n:1}));
    const blocks=evs.map(x=>{const t=y(x.s),h=Math.max(18,y(x.e)-t-2),L=x.n>1?`left:calc(${x.lane/x.n*100}% + 2px);width:calc(${100/x.n}% - 4px)`:'left:2px;right:2px';
      if(x.sug)return `<div class="blk s ${h<30?'sm':''}" style="top:${t}px;height:${h}px;${L}" onclick="mtTodo(${jsArg(x.sug.t.id)})" title="建议：${esc(sgTitle(x.sug.t))} ${hm(x.s)}–${hm(x.e)}"><b>建议：${esc(sgTitle(x.sug.t))}</b>${h>=30?`<small>${hm(x.s)}–${hm(x.e)}</small>`:''}</div>`;
      const m=x.m,st=mtState(m);
      return `<div class="blk ${m.planned?'p':'m'} ${st==='past'||m.canceled?'past':''} ${m.canceled?'cx':''} ${h<30?'sm':''}" style="top:${t}px;height:${h}px;${L}" title="${esc(m.subject)} ${hm(x.s)}–${hm(x.e)}${m.organizer_name?' · '+esc(m.organizer_name):''}"
        onclick="${m.planned?`tlPlanned(${jsArg(m.key)})`:`openMeeting(${jsArg(m.key)})`}"><b>${esc(m.subject)}</b>${h>=30?`<small>${hm(x.s)}–${hm(x.e)}${m.location?' · '+esc(m.location):''}</small>`:''}</div>`}).join('');
    const nowl=k===tk&&now.getHours()>=h0&&now.getHours()<h1?`<div class="tlpast" style="height:${y(now)}px"></div><div class="nowl" style="top:${y(now)}px"></div>`:'';
    return `<div class="wkc ${k===tk?'td':''} ${k<tk?'pastd':''} ${i>=5?'we':''}" style="height:${H}px">${nowl}${blocks}</div>`}).join('');
  const lab=`${f.getMonth()+1}月${f.getDate()}日 – ${days[6].getMonth()+1}月${days[6].getDate()}日`;
  return `<div class="mhd"><button class="btn sm ghost" ${AG_WK<=-8?'disabled':''} onclick="AG_WK--;AG=null;render()">‹</button><b>${lab}</b>
      <button class="btn sm ghost" ${AG_WK>=8?'disabled':''} onclick="AG_WK++;AG=null;render()">›</button>${AG_WK!==agWk0()?`<a class="lnk" onclick="AG_WK=agWk0();AG=null;render()">${agWk0()?'回到下周':'回到本周'}</a>`:''}
      <span class="sp"></span>${td?`<span class="tipline">今天${freeLabel(td)}</span>`:''}</div>
    ${td?adoptBar(td).replace('class="adopt"','class="adopt" style="margin:0 0 10px"'):''}
    <div class="wk"><div class="wkhd"><div></div>${days.map((d,i)=>`<div class="${keys[i]===tk?'td':''} ${i>=5?'we':''}">周${WD[d.getDay()]}<b>${d.getDate()}</b></div>`).join('')}</div>
      <div class="wkhd wkadr"><div class="wkl">全天</div>${top}</div>
      <div class="wkbody"><div class="wkhrs" style="height:${H}px">${hrs}</div>${cols}</div></div>
    ${td&&td.sugs.length?`<div class="group" style="margin-top:14px">今天建议的安排 · ${td.sugs.length}</div>${sgRows(td,true)}`:''}`}
function agJump(k){const e=document.getElementById('agd-'+k);if(e)e.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth',block:'start'})}
/* 日程页：左边时间线（一天一行），右边周历（时间表） */
function agendaView(){if(!AG||AG.wk!==AG_WK){if(!AG_BUSY)setTimeout(()=>loadAgenda(),0);return `<div class="wbwait"><div class="spinner"></div>正在读取 Outlook 日历……</div>`}
  const byDay={};AG.items.filter(m=>!q||(m.subject+(m.organizer_name||'')+m.attendees.map(a=>a.cn||a.name).join(' ')).toLowerCase().includes(q.toLowerCase())).forEach(m=>evDays(m).forEach(k=>{(byDay[k]=byDay[k]||[]).push(m)}));
  const dues={};[...D.alerts,...D.forwards,...D.mine,...D.approves].filter(t=>t.deadline).forEach(t=>{const k=t.deadline.slice(0,10);(dues[k]=dues[k]||[]).push(t)});
  const tk=dkey(new Date()),mk=dkey(new Date(Date.now()+864e5)),{f,from,to}=agSpan(),wk0=dkey(f),wk1=dkey(new Date(f.getFullYear(),f.getMonth(),f.getDate()+6));
  const keys=[...new Set([...Object.keys(byDay),...Object.keys(dues),...(tk>=from&&tk<=to?[tk]:[])])].filter(k=>k>=from&&k<=to).sort();
  const over=D.alerts.filter(t=>t.due_cls==='over');
  const rows=keys.map((k,i)=>{const d=new Date(k+'T12:00'),rel=k===tk?'今天':k===mk?'明天':'';const ms=(byDay[k]||[]).sort((a,b)=>a.start.localeCompare(b.start)),ds=dues[k]||[];
    return `<div class="agday ${k===tk?'td':''} ${k>=wk0&&k<=wk1?'inwk':''}" id="agd-${k}"><div class="agdn" title="${k>=wk0&&k<=wk1?'':'在右边周历里看这一周'}" onclick="agWeekOf('${k}')"><b>${pad(d.getDate())}</b><span>${rel||'周'+WD[d.getDay()]}</span>${d.getDate()===1||i===0?`<small>${d.getMonth()+1}月</small>`:''}</div>
      <div class="agdi">${ms.map(agItem).join('')}${ds.map(agDue).join('')}${!ms.length&&!ds.length?'<div class="tipline" style="padding:8px 0">今天没有会议和到期的事</div>':''}</div></div>`}).join('');
  const lab=`${+from.slice(5,7)}月${+from.slice(8)}日 – ${+to.slice(5,7)}月${+to.slice(8)}日`;
  const left=`<div class="panel agtl"><div class="ph">${ic('list')}<h2>时间线</h2><span class="tipline">${lab}</span><span class="sp"></span>
      <button class="btn sm ghost" title="重新读取 Outlook 日历${AG.time?`（上次 ${fmtTime(AG.time)}）`:''}" onclick="loadAgenda(true)" ${AG_BUSY?'disabled':''}>${ic('refresh')}</button></div>
    <div class="agtlb">${calTip(AG,'loadAgenda(true)','0 0 10px')}
      ${over.length?`<div class="agi d urg" onclick="openTodos('alert')"><div class="agt">逾期</div><div class="agb"><div class="agn">${over.length} 件已经过了截止时间</div><div class="agm">点这里去处理</div></div></div>`:''}
      ${rows||emptyBox(q?'没有匹配的会议':'这两周没有会议和到期的事')}</div></div>`;
  const legend=`<span class="aghelp" tabindex="0">?<span class="tipbox"><i class="lg m"></i>会议（来自 Outlook）<br><i class="lg p"></i>你放进日历的安排<br><i class="lg s"></i>建议，点「放进日历」才写进 Outlook</span></span>`;
  const right=`<div class="panel agwk"><div class="pb" style="padding-top:14px">${agWeekHtml(byDay,dues).replace('<span class="sp"></span>',legend+'<span class="sp"></span>')}</div></div>`;
  return `<div class="agone">${left}${right}</div>`}
/* 议程列表的一行：左边 3px 色条（会议 / 自己排的 / 截止），按钮悬停才出现 */
function agItem(m){const st=mtState(m),s=new Date(m.start),e=new Date(m.end);
  const meta=[m.organizer_name?(m.mine?'我组织':esc(m.organizer_name)):'',m.attendees.length?m.attendees.length+' 人':'',m.location?esc(m.location):m.join_url?'线上':'',m.recurring?'重复':'',m.has_notes?'有纪要':''].filter(Boolean).join(' · ');
  const past=st==='past',jb=joinBtn(m),nt=m.has_notes?'看纪要':'记纪要';
  /* 只待在标题这一栏里、占第二行：不能盖住标题和「入会」 */
  const more=m.planned?'':`<div class="aga" onclick="event.stopPropagation()">${past?'':`<button class="btn sm ghost" title="会前准备" onclick="openMeeting(${jsArg(m.key)},'prep')">${ic('spark')}会前准备</button>`}<button class="btn sm ghost" title="${nt}" onclick="openMeeting(${jsArg(m.key)},'notes')">${ic('pen')}${nt}</button></div>`;
  return `<div class="agi ${m.planned?'p':'m'} ${st} ${m.canceled?'cx':''}" data-k="${esc(m.key)}" onclick="${m.planned?`tlPlanned(${jsArg(m.key)})`:`openMeeting(${jsArg(m.key)})`}">
    <div class="agt">${m.all_day?'全天':hm(s)}${m.all_day?'':`<small>${hm(e)}</small>`}</div>
    <div class="agb"><div class="agn" title="${esc(m.subject)}">${esc(m.subject)}${st==='now'?'<span class="due r" style="margin-left:8px">进行中</span>':''}${m.canceled?'<span class="due" style="margin-left:8px">已取消</span>':''}</div><div class="agm">${m.planned?'你放进日历的安排':meta||'&nbsp;'}</div>${more}</div>
    ${jb?`<div class="aga keep" onclick="event.stopPropagation()">${jb}</div>`:''}
    </div>`}
function agDue(t){const hh=t.deadline.slice(11,16);const urgent=t.due_cls==='over'||t.due_cls==='today';
  return `<div class="agi d ${urgent?'urg':''}" onclick="mtTodo(${jsArg(t.id)})"><div class="agt">截止${hh==='18:00'||hh==='00:00'?'':`<small>${hh}</small>`}</div>
    <div class="agb"><div class="agn">${esc(t.title)}</div><div class="agm">${esc(t.kind_label||'待办')}${t.who?' · '+esc(t.who):''}</div></div></div>`}
function mtTodo(id){const t=findTodoAny(id);if(!t)return toast('找不到这条待办，可能已经完成');
  if(t.manual)return openTodoEdit(id);   // 编辑窗口叠在会议上面，关掉就回到会议
  const mid=t.kind==='forward'?(t.forward_msg||t.msg_id):t.msg_id;
  openPeek({id:mid,subject:t.subject||t.title,sender:t.sender,time:t.time,todo:t,mode:t.kind==='forward'?'split':'reply'})}
/* 会议里点开相关邮件 / 待办：叠一层预览，看完关掉就回到会议，不用跳去邮件页 */
let PK=null;
function mtMail(id){const R=(MT&&MT.prep&&MT.prep.related)||{};const x=(R.mails||[]).find(y=>String(y.id)===String(id))||{id};openPeek({...x,mode:'reply'})}
async function openPeek(o){if(!o||!o.id)return toast('这条没有对应的邮件');PK={...o,html:null,err:''};$('#pkMask').classList.add('on');renderPeek();
  const r=await getJ('/api/box/msg?id='+encodeURIComponent(o.id));if(!PK||PK.id!==o.id)return;
  if(r&&r.ok)PK.html=r.result;else PK.err=(r&&r.error)||OFFLINE;renderPeek()}
function closePeek(){$('#pkMask').classList.remove('on');PK=null}
function peekGo(){if(!PK)return;const {id,mode}=PK;closePeek();if(MT)closeMT();openWork(id,mode||'reply')}
function renderPeek(){const el=$('#pkModal');if(!el||!PK)return;const t=PK.todo,h=PK.html;
  const meta=[PK.sender?esc(shortName(PK.sender)):'',PK.time?fmtTime(PK.time):''].filter(Boolean).join(' · ');
  const body=PK.err?`<div class="wbwait" style="color:var(--redInk)">读取失败：${esc(PK.err)}</div>`
    :!h?`<div class="wbwait"><div class="spinner"></div>正在读取正文……</div>`
    :`${h.saved?'<div class="tipline" style="margin-bottom:8px">邮箱里读不到这封了，下面是之前存下来的文字</div>':''}${mailHtml(h)}`;
  el.innerHTML=`<div class="mh" style="align-items:flex-start"><div style="min-width:0;flex:1">
      ${MT?'<a class="lnk" style="font-size:12.5px" onclick="closePeek()">‹ 返回会议</a>':''}
      <h3 style="overflow-wrap:anywhere;margin-top:6px">${esc(PK.subject||'（无主题）')}</h3>
      ${meta?`<div class="mt-m" style="margin-top:4px">${meta}</div>`:''}</div><button class="x" onclick="closePeek()">×</button></div>
    ${t?`<div class="pkt">${ic('check')}<span>待办：<b>${esc(t.title)}</b></span>${t.due?`<span class="m">${esc(t.due)}</span>`:''}</div>`:''}
    <div class="mmain" style="flex:1">${body}</div>
    <div class="pkf"><button class="btn sm ghost" onclick="openMsg(${jsArg(PK.id)})">${ic('mail')}在 Outlook 里打开</button><span class="sp" style="flex:1"></span>
      <button class="btn sm" onclick="closePeek()">${MT?'返回会议':'关闭'}</button>
      ${PK.old?'':'<button class="btn sm pri" onclick="peekGo()">去邮件页处理</button>'}</div>`}

/* 会议窗口：会前准备 / 会议纪要 */
let MT=null,MTH=null;
async function openMeeting(key,tab){const m=agFind(key);if(!m)return toast('找不到这次会议，刷新一下日程再试');
  if(MT){mtSaveNow();$('#mtMask').classList.remove('on')}
  MT={key,m,tab:tab||(mtState(m)==='past'||m.has_notes?'notes':'prep'),prep:null,prepBusy:false,notes:null,saved:'',showDesc:false};
  $('#mtMask').classList.add('on');renderMT();
  post('/api/meeting/notes',{key}).then(r=>{if(!MT||MT.key!==key)return;MT.notes=r.ok?r.result.notes:'';MT.raw=r.ok&&r.result.raw;MT.saved=r.ok?r.result.time:'';if(MT.tab==='notes')renderMT()});
  if(MT.tab==='prep')mtPrep()}
function closeMT(){mtSaveNow();$('#mtMask').classList.remove('on');MT=null;
  if(view==='agenda'&&AG)loadAgenda();else if(view==='home')loadHomeAgenda()}
async function mtPrep(force){if(!MT||MT.prepBusy)return;MT.prepBusy=true;renderMT();const key=MT.key;
  const r=await post('/api/meeting/prep',{key,force:!!force});if(!MT||MT.key!==key)return;MT.prepBusy=false;
  if(!r.ok){MT.prepErr=r.error||'失败';return renderMT()}MT.prep=r.result;MT.prepErr='';renderMT()}
function mtTab(t){mtSync();MT.tab=t;if(t==='prep'&&!MT.prep&&!MT.prepBusy)mtPrep();renderMT()}
function mtSync(){const t=$('#mt_notes');if(MT&&t)MT.notes=t.value}
function mtSaveSoon(){mtSync();clearTimeout(MTH);const s=$('#mt_saved');if(s)s.textContent='正在保存…';MTH=setTimeout(mtSaveNow,700)}
async function mtSaveNow(){clearTimeout(MTH);if(!MT||MT.notes===null)return;mtSync();const {key,m,notes}=MT;
  const r=await post('/api/meeting/notes',{key,notes,subject:m.subject,start:m.start});if(MT&&MT.key===key&&r.ok){MT.saved=r.time;const s=$('#mt_saved');if(s)s.textContent='已保存 '+fmtTime(r.time)}}
function mtRefLink(x){return x.email_id?`<a class="lnk reflk" onclick="mtMail(${jsArg(x.email_id)})">邮件</a>`:x.todo_id?`<a class="lnk reflk" onclick="mtTodo(${jsArg(x.todo_id)})">待办</a>`:''}
function prepHtml(){const P=MT.prep;
  if(MT.prepBusy&&!P)return `<div class="wbwait"><div class="spinner"></div>正在整理会前准备：查参会人最近的邮件、相关待办、上次纪要……${D.ai_enabled?'（AI 大约需要半分钟）':''}</div>`;
  if(MT.prepErr&&!P)return `<div class="note">整理失败：${esc(MT.prepErr)}</div><button class="btn sm" onclick="mtPrep(true)">重试</button>`;
  if(!P)return '';const c=P.prep||{},R=P.related||{};const li=a=>a&&a.length?`<ul>${a.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:'';
  const sec=(icon,title,sub,body,cls)=>body?`<div class="psec ${cls||''}"><div class="psh">${ic(icon)}<b>${title}</b>${sub?`<small>${sub}</small>`:''}</div>${body}</div>`:'';
  const refs=[
    R.waits&&R.waits.length?R.waits.map(w=>`<div class="rl" onclick="closeMT();go('waits')">${ic('clock')}<span class="s">${esc(w.subject)}</span><span class="m">${esc(w.people.join('、'))} 还没回</span></div>`).join(''):'',
    R.todos&&R.todos.length?R.todos.map(t=>`<div class="rl" onclick="mtTodo(${jsArg(t.id)})">${ic('check')}<span class="s">${esc(t.title)}</span><span class="m">${esc(t.due||'待办')}</span></div>`).join(''):'',
    R.mails&&R.mails.length?R.mails.map(x=>`<div class="rl" onclick="mtMail(${jsArg(x.id)})">${ic('mail')}<span class="s">${esc(x.subject)}</span><span class="m">${esc(shortName(x.sender))} · ${fmtTime(x.time)}</span></div>`).join(''):''].join('');
  return `<div class="pp">
    ${c.purpose?`<div class="ppur">${ic('spark')}<div><small>这个会要干嘛</small>${esc(c.purpose)}</div></div>`:''}
    <div class="pgrid">
      ${sec('check','开会前要做','进会议室前把这些弄好',li(c.prepare))}
      ${sec('send','会上要说','可以同步的进展、要提出来的事',(c.updates||[]).length?`<ul>${c.updates.map(x=>`<li>${esc(x.text)} ${mtRefLink(x)}</li>`).join('')}</ul>`:'')}
      ${sec('alert','可能被问到','提前想好怎么答',li(c.asks))}
      ${sec('pen','会上顺便定下来','散会前确认',li(c.after))}
    </div>
    ${refs?sec('mail','相关的邮件和待办','点开就能看',`<div class="prefs">${refs}</div>`,'wide'):''}
    ${R.last?sec('clock',`上次（${esc(R.last.start.slice(5,10).replace('-','/'))}）的纪要`,'',`<div class="snip" style="-webkit-line-clamp:8;white-space:pre-wrap">${esc(R.last.notes)}</div>`,'wide'):''}
    <div class="tipline" style="margin-top:12px">${P.model?'由 '+esc(P.model)+' 整理':'规则整理（开启 AI 模式后会更有用）'} · ${fmtTime(P.time)}</div></div>`}
function notesHtml(){if(MT.notes===null)return `<div class="wbwait"><div class="spinner"></div>正在读取……</div>`;
  const todos=(D.open_all||[]).filter(t=>t.meeting===MT.key);
  return `<div class="tipline" style="margin-bottom:8px">随手记，或者把会议软件导出的转写稿整份粘贴进来，点「整理成纪要」。自动保存；跟进邮件只放进草稿箱，由你确认后发送。</div>
    <textarea class="mnotes" id="mt_notes" maxlength="100000" ${MT.tidy?'readonly':''} oninput="mtSaveSoon()" placeholder="比如：\n- 预算下调 10%，张三周三前重新报\n- 我负责周五前汇总各组进度\n- 下次会议讨论新品发布">${esc(MT.notes)}</textarea>
    <div style="display:flex;gap:8px;margin-top:10px;align-items:center;flex-wrap:wrap"><span class="tipline" id="mt_saved">${MT.saved?'已保存 '+fmtTime(MT.saved):''}</span>${MT.raw?`<a class="lnk" style="font-size:12px" onclick="mtRaw()">换回整理前的原文</a>`:''}<span class="sp"></span>
      ${D.ai_enabled?`<button class="btn sm" onclick="mtTidy()" ${MT.tidy?'disabled':''}>${MT.tidy?'<span class="spinner" style="width:12px;height:12px;border-width:2px"></span>正在整理，内容长要一两分钟…':ic('text')+'整理成纪要'}</button>`:''}
      <button class="btn sm" onclick="mtFollow(this)">${ic('mail')}生成跟进邮件</button>
      <button class="btn sm pri" onclick="mtExtract(this)">${ic('spark')}提取待办</button></div>
    ${todos.length?`<div class="group" style="margin-top:16px">这次会议产生的待办 · ${todos.length}</div>${todos.map(item).join('')}`:''}`}
function renderMT(){if(!MT)return;const m=MT.m,el=$('#mtModal');if(!el)return;const top=(el.querySelector('.mmain')||{}).scrollTop||0;
  const ppl=m.attendees.slice(0,30).map(a=>`<span class="tg" title="${esc(a.email)}">${esc(a.cn||a.name)}</span>`).join('')+(m.attendees.length>30?`<span class="tg">等 ${m.attendees.length} 人</span>`:'');
  const d=new Date(m.start);
  el.innerHTML=`<div class="mh" style="align-items:flex-start"><div style="min-width:0;flex:1"><h3 style="overflow-wrap:anywhere">${esc(m.subject)}</h3>
      <div class="mt-m" style="margin-top:6px"><span><b style="color:var(--ink)">${d.getMonth()+1}月${d.getDate()}日 周${WD[d.getDay()]} ${m.all_day?'全天':m.start.slice(11,16)+'-'+m.end.slice(11,16)}</b></span>${mtMeta(m)}</div></div>
      ${joinBtn(m)}<button class="x" onclick="closeMT()">×</button></div>
    <div class="mtabs"><span class="mtab ${MT.tab==='prep'?'on':''}" onclick="mtTab('prep')">会前准备</span><span class="mtab ${MT.tab==='notes'?'on':''}" onclick="mtTab('notes')">会议纪要</span><span class="sp"></span>
      ${MT.tab==='prep'&&MT.prep?`<button class="btn sm ghost" style="margin:6px 0" onclick="mtPrep(true)" ${MT.prepBusy?'disabled':''}>${MT.prepBusy?'<span class="spinner" style="width:12px;height:12px;border-width:2px"></span>正在重新整理':ic('refresh')+'重新整理'}</button>`:''}</div>
    <div class="mmain" style="flex:1">${MT.tab==='prep'?prepHtml():notesHtml()}
      ${m.attendees.length?`<div class="psec wide"><div class="psh">${ic('users')}<b>参会人</b><small>${m.attendees.length} 人</small></div><div class="ppl">${ppl}</div></div>`:''}
      ${m.content?`<div class="psec wide"><div class="psh">${ic('text')}<b>会议说明</b><span class="sp" style="flex:1"></span><a class="lnk" style="font-size:12px" onclick="MT.showDesc=!MT.showDesc;renderMT()">${MT.showDesc?'收起':'展开'}</a></div>${MT.showDesc?`<div style="white-space:pre-wrap;font-size:13px;color:var(--ink2);line-height:1.7">${esc(m.content)}</div>`:''}</div>`:''}
    </div>`;
  const mm=el.querySelector('.mmain');if(mm)mm.scrollTop=top}
/* 转写稿或随手记的 → 纪要；原文另外存着，随时换回来。整理时关掉窗口也照样做完 */
async function mtTidy(){mtSync();const {key,notes}=MT;if((notes||'').trim().length<20)return toast('先把转写稿粘贴进来，或随手记几句');await mtSaveNow();if(!MT||MT.key!==key)return;MT.tidy=true;renderMT();
  const r=await post('/api/meeting/tidy',{key,notes});if(!MT||MT.key!==key)return toast(r.ok?'会议纪要整理好了':'纪要没有整理成：'+r.error,8000);
  MT.tidy=false;if(r.ok){MT.notes=r.result.notes;MT.saved=r.result.time;MT.raw=true}renderMT();r.ok?toastBack('纪要整理好了，数字和人名请核对一遍',()=>mtRaw(),12000):toast('没有整理成：'+r.error,9000)}
async function mtRaw(){if(!MT)return;const key=MT.key,r=await post('/api/meeting/raw',{key});if(!MT||MT.key!==key)return;if(!r.ok||!r.result)return toast('原文读不到：'+(r.error||'文件已经不在'),6000);
  const t=$('#mt_notes'),cur=t?t.value:MT.notes;const put=x=>{MT.notes=x;const e=$('#mt_notes');if(e)e.value=x;mtSaveSoon()};put(r.result);toastBack('已换回原文',()=>{if(MT&&MT.key===key)put(cur)},9000)}
async function mtExtract(b){mtSync();if(!(MT.notes||'').trim())return toast('先写一下会议纪要');await mtSaveNow();b.disabled=true;const o=b.innerHTML;b.innerHTML='<span class="spinner" style="width:12px;height:12px;border-width:2px"></span>正在提取…';
  const r=await post('/api/meeting/extract',{key:MT.key,notes:MT.notes});b.disabled=false;b.innerHTML=o;if(!r.ok)return toast('提取失败：'+(r.error||''),5000);
  EX={text:MT.notes,items:r.result.items.map(x=>({...x,on:true})),engine:r.result.engine,busy:false,meeting:MT.key};$('#exMask').classList.add('on');renderEX()}
async function mtFollow(b){mtSync();if(!(MT.notes||'').trim())return toast('先写一下会议纪要');await mtSaveNow();b.disabled=true;const o=b.innerHTML;b.innerHTML='<span class="spinner" style="width:12px;height:12px;border-width:2px"></span>正在整理…';
  const r=await post('/api/meeting/followup',{key:MT.key,notes:MT.notes});b.disabled=false;b.innerHTML=o;if(!r.ok)return toast('生成失败：'+(r.error||''),5000);
  if(NM&&((NM.body||'').trim()||(NM.subject||'').trim())&&!await uiConfirm('「写邮件」里还有一封没写完的邮件，用会议跟进邮件替换它？',{ok:'替换'}))return;
  NM=nmBlank();Object.assign(NM,{to:r.result.to,subject:r.result.subject,body:r.result.body});nmSaveSoon();closeMT();await openNewMail();toast('已带入「写邮件」：检查收件人和正文后放进草稿箱或发送')}

/* ---------- 动作 ---------- */
async function setS(btn,id,s){DONE=null;const it=btn.closest('.item')||document.querySelector(`.tdl .tr[data-id="${CSS.escape(id)}"]`);if(it&&s!=='open')it.classList.add('gone');
  if(view==='todos'&&TD.sel===id){const l=[...document.querySelectorAll('.tdl .tr[data-id]')].map(e=>e.dataset.id),i=l.indexOf(id);TD.sel=l[i+1]||l[i-1]||null}   // 正看着的这条办完了，接着看下一条
  const t=findTodoAny(id),prev=t?t.status:'open';
  const r=await post('/api/todo',{id,status:s});if(!r.ok)toast(r.error||'失败');
  else if(s==='done'){if(t&&t.repeat)toast('已完成，已生成下一次');else toastUndo(`已完成：${t?t.title:''}`,{todos:[{id,prev}]})}
  setTimeout(load,280)}
async function confirmAll(){const r=await post('/api/todo/confirm_all');if(!r.ok)return toast(r.error||'失败',5000);toastUndo(`已确认完成 ${r.n} 项`,r.undo);DONE=null;load()}
async function grp(k){const r=await post('/api/todo/complete_group',{kind:k});if(!r.ok)return toast(r.error||'失败',5000);toastUndo(`已完成 ${r.n} 项`,r.undo);DONE=null;load()}
async function openMsg(id){toast('正在 Outlook 中打开…',1500);const r=await post('/api/open_message',{id});if(!r.ok)toast('打开失败：'+r.error)}
async function reveal(mid){await post('/api/reveal',{msg_id:mid})}
$('#btnScan').onclick=async()=>{const r=await post('/api/scan');if(!r.ok)toast(r.error);poll()};

$('#ask').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}});
/* ---------- 顶部输入框：找东西 / 加待办 / 问助理 ----------
   上面两个按钮是「拿这句话去做什么」，下面是找到的东西。查找在后台做（/api/find），待办、邮件、联系人、资料、日程一次查完 */
let OM={text:'',pv:null,hi:0,seq:0,res:null,of:'',busy:false,more:false},OMH=null,OM_EV=[];
function setQ(v){q=v;const c=$('#qclear');c.style.display=q?'':'none';c.innerHTML=q?`筛选：${esc(q)}　×`:'';if(view==='settings')go('home');else render()}
const oic=(n,c)=>`<span class="oic o-${c}">${ic(n)}</span>`;
const OM_G={todo:['待办','check','amber'],mail:['邮件','mail','blue'],person:['联系人','user','teal'],file:['资料','folder','gray'],event:['日程','cal','brand'],page:['功能和设置','gear','gray']};
/* 页面和设置也能搜到：[名字, 打开, 别的叫法] */
const OM_PAGES=[['工作台',()=>go('home'),'首页 今天'],['待办',()=>go('todos'),'任务 已完成'],['跟进',()=>go('waits'),'催办 谁没回 收表 发表格'],['日程',()=>go('agenda'),'日历 会议'],['邮件',()=>go('mail'),'收件箱 草稿 已发送'],['写邮件',()=>openNewMail(),'新邮件 拆分表格 群发'],['联系人',()=>go('contacts'),'分组 对接人 同事 邮箱'],['资料',()=>go('kb'),'附件 文件 纪要'],['报告',()=>go('summary'),'每日总结 周报 日报'],['自动化',()=>go('rules'),'规则 自动转发 自动发送'],
  ['设置：基本',()=>goSet('基本'),'名字 岗位 签名 邮箱'],['设置：收信与提醒',()=>goSet('收信与提醒'),'同步 通知 间隔'],['设置：定时总结',()=>goSet('定时总结'),'每日总结 每周总结 晨报'],['设置：场景与分类',()=>goSet('场景与分类'),'标签 关键词'],['设置：大模型',()=>goSet('大模型'),'AI 模型 接口 密钥'],['设置：AI 记忆',()=>goSet('AI 记忆'),'习惯'],['设置：安全',()=>goSet('安全'),'允许发送 权限'],['设置：版本更新',()=>goSet('版本更新'),'升级 新版本'],['设置：运行与存储',()=>goSet('运行与存储'),'重启 退出 诊断 卡 备份'],['常见问题',()=>goSet('常见问题'),'帮助 怎么用']];
const omAsks=t=>/[?？]$|^(什么|怎么|为什么|谁|哪|多少|几|有没有|能不能|是不是)|(吗|呢|什么|怎么办|怎么样|多少|是谁|哪些|哪个)$/.test(t);
/* 找到的字标出来：整词优先，差几个字的标对上的部分 */
function omMark(s){s=String(s||'');const R=OM.res;if(!R||!s)return esc(s);const lo=s.toLowerCase(),on=new Array(s.length).fill(false);
  const put=w=>{let i=-1,ok=false;while(w&&(i=lo.indexOf(w,i+1))>=0){on.fill(true,i,i+w.length);ok=true}return ok};
  const all=R.terms.map(put);if(all.includes(false))(R.pairs||[]).forEach(put);
  let h='',o=false;for(let i=0;i<s.length;i++){if(on[i]!==o){h+=on[i]?'<mark>':'</mark>';o=on[i]}h+=esc(s[i])}return h+(o?'</mark>':'')}
function omItems(){const t=OM.text.trim();if(!t)return [];const pv=OM.pv,lo=t.toLowerCase();
  const it=[{k:'add',act:'加为待办',sub:pv&&pv.deadline?dlShort(pv.deadline)+' 截止':'',ico:oic('plus','teal'),key:'回车'},{k:'ask',act:'问 AI 助理',sub:D&&D.ai_enabled?'':'需要先开启 AI',ico:oic('spark','brand'),key:KEY+'+回车'}];
  const pages=lo.length<2?[]:OM_PAGES.filter(p=>p[0].toLowerCase().includes(lo)||p[2].toLowerCase().split(' ').some(w=>w.length>1&&(w.includes(lo)||lo.includes(w)&&lo.length<=w.length+4))).slice(0,3);
  (OM.res?OM.res.groups:[]).forEach(g=>{const few=OM.more?g.items:g.items.slice(0,g.k==='mail'?5:3);few.forEach(x=>it.push({...x,grp:g.k,rest:x===few[few.length-1]?g.items.length-few.length:0}))});
  pages.forEach(p=>it.push({k:'page',grp:'page',title:p[0],sub:p[2].split(' ').join('、'),run:p[1]}));
  if(view==='mail'||view==='todos'&&TD.status!=='waits')it.push({k:'filter',grp:'filter'});
  return it}
function omRow(x){const [,icon,color]=OM_G[x.k]||['','search','gray'],when=x.time?fmtTime(x.time):'';
  if(x.k==='filter')return `${oic('search','gray')}<span class="ot">只在当前列表里筛选「${esc(OM.text.trim())}」</span>`;
  const sub=x.k==='todo'?[x.done?'已完成':x.due?dlShort(x.due)+' 截止':'没有截止时间',x.who]:x.k==='mail'?[(x.sent?'我发给 ':'')+(x.sent?x.who:shortName(x.who)),when,x.n>1?`来往 ${x.n} 封`:'']:x.k==='person'?[x.who,x.email]:x.k==='file'?[x.type,x.who,when]:x.k==='event'?[when]:[x.sub];
  return `${oic(x.k==='mail'&&x.sent?'send':icon,x.done?'gray':color)}<span class="ot"><span class="ol">${omMark(x.title)}</span>${sub.filter(Boolean).length||x.why?`<small>${sub.filter(Boolean).map(esc).join(' · ')}${x.why?` · <i>${omMark(x.why)}</i>`:''}</small>`:''}</span>`}
function omHelp(){return `<div class="omhelp"><div>${oic('search','blue')}<span><b>找东西</b><small>写几个字就行：<i>报价</i>、<i>李工 合同</i>。邮件、待办、联系人、资料、日程、设置一起找</small></span></div>
  <div>${oic('plus','teal')}<span><b>加待办</b><small>写一句话按回车：<i>周五下午三点前交方案</i></small></span></div>
  <div>${oic('spark','brand')}<span><b>问 AI 助理</b><small>直接问，按 ${KEY}+回车：<i>今天先做什么</i></small></span></div></div>`}
function drawOm(){const box=$('#omdd'),t=OM.text.trim(),its=omItems(),R=OM.res;$('#omni').classList.toggle('open',document.activeElement===$('#om')&&!OM.shut);
  if(!t){box.innerHTML=omHelp();return}
  if(OM.hi>=its.length)OM.hi=omAsks(t)?1:0;const top=box.querySelector('.omres'),y=top?top.scrollTop:0;
  const at=i=>`class="${its[i].act?'oma':'omi'} ${i===OM.hi?'hl':''}" data-i="${i}" onmousedown="event.preventDefault();omRun(${i})" onmousemove="omHi(${i})"`;
  let last='',h='';its.forEach((x,i)=>{if(x.act)return;if(x.grp!==last)h+=x.grp==='filter'?'<div class="omsep"></div>':`<div class="omh">${OM_G[x.grp][0]}</div>`;last=x.grp;
    h+=`<div ${at(i)}>${omRow(x)}</div>`;if(x.rest>0&&!OM.more)h+=`<a class="omm" onmousedown="event.preventDefault();OM.more=true;drawOm()">还有 ${x.rest} 条${OM_G[x.grp][0]}</a>`});
  const found=R&&R.groups.length,note=!R?(OM.busy?'<div class="omnote"><span class="spinner"></span>正在找…</div>':''):R.err?`<div class="omnote">没有查成：${esc(R.err)}</div>`:!found?h?'':'<div class="omnote">没有找到相关的邮件、待办、联系人或资料。换个词试试，或者让 AI 助理帮你找</div>':R.loose?'<div class="omnote">没有完全对得上的，下面是比较接近的</div>':'';
  box.innerHTML=`<div class="omacts">${[0,1].map(i=>`<div ${at(i)}>${its[i].ico}<span class="ot"><b>${its[i].act}</b>${its[i].sub?`<small>${esc(its[i].sub)}</small>`:''}</span><span class="kbd">${its[i].key}</span></div>`).join('')}</div>${note||h?`<div class="omres">${note}${h}</div>`:''}`;
  const el=box.querySelector('.omres');if(el)el.scrollTop=y}
function omHi(i,see){if(OM.hi===i)return;OM.hi=i;document.querySelectorAll('#omdd [data-i]').forEach(e=>{const on=+e.dataset.i===i;e.classList.toggle('hl',on);if(on&&see)e.scrollIntoView({block:'nearest'})})}
/* 换了要找的字：先等手停一下，再去查；回来晚了的旧结果不要 */
function omType(v){OM.text=v;OM.pv=null;OM.more=false;OM.shut=false;const t=v.trim(),seq=++OM.seq;OM.hi=omAsks(t)?1:0;clearTimeout(OMH);if(!t){OM.res=null;OM.busy=false;return drawOm()}
  OM.busy=true;drawOm();
  OMH=setTimeout(()=>{post('/api/find',{q:t}).then(r=>{if(seq!==OM.seq)return;OM.busy=false;OM.res=r.ok?r.result:{terms:[],groups:[],err:r.error};if(OM.hi>1)OM.hi=omAsks(t)?1:0;drawOm()});
    post('/api/todo/manual/parse',{text:v}).then(r=>{if(seq!==OM.seq||!r.ok)return;OM.pv=r.result;drawOm()})},150)}
/* 别处的「搜相关」也走这里 */
function omFind(v){omShow();$('#om').value=v;omType(v)}
/* 邮件页没有顶栏：搜索框临时浮在上面，用完放回去 */
function omShow(){const o=$('#omni');if(!o.offsetParent&&!o.classList.contains('float')){document.body.appendChild(o);o.classList.add('float')}$('#om').focus();drawOm()}
function omBack(){const o=$('#omni');if(!o.classList.contains('float')||document.activeElement===$('#om'))return;o.classList.remove('float');$('#btnNew').before(o)}
async function omRun(i,meta){const its=omItems();const x=meta?its.find(y=>y.k==='ask'):its[i];if(!x)return;const t=OM.text.trim();
  const clear=()=>{clearTimeout(OMH);OM={text:'',pv:null,hi:0,seq:OM.seq+1,res:null};$('#om').value='';$('#om').blur();drawOm();omBack()};
  if(x.k==='add'){if(OM.adding)return;OM.adding=true;const r=await post('/api/todo/manual/add',{text:t});OM.adding=false;
    if(!r.ok)return toast('添加失败：'+(r.error||''),5000);const tt=r.result[0];clear();
    toastGo(`已添加待办：${tt.title}${tt.raw_deadline?'（'+dlShort(tt.raw_deadline)+'）':''}`,async()=>{const d=await post('/api/todo/manual/delete',{id:tt.id});toast(d.ok?'已撤销':d.error||'没有撤销成功');load()},6000,'撤销');load()}
  else if(x.k==='ask'){clear();openAssistant();$('#ask').value=t;send()}
  else if(x.k==='todo'){clear();if(x.done){TD.status='done';TD.sel=x.id;TF='all';if(!DONE)await loadDone();go('todos')}else openTodoById(x.id)}
  else if(x.k==='mail'){clear();x.live?openWork(x.id,'reply'):openPeek({id:x.id,subject:x.title,sender:x.sent?'我发给 '+x.who:x.who,time:x.time,old:true})}
  else if(x.k==='file'){clear();if(!KB.items||!KB.items.some(y=>y.id===x.id)){const r=await getJ('/api/kb');if(r)KB.items=r.result}kbOpenItem(x.id)}
  else if(x.k==='person'){clear();go('contacts');for(let n=0;n<40&&!(CT&&$('#v-contacts').dataset.loaded&&!$('#v-contacts .spinner'));n++)await new Promise(r=>setTimeout(r,100));if(CT){CT.team=null;CT.q=x.title;renderContacts()}}
  else if(x.k==='event'){clear();const r=await getJ('/api/agenda?back=7&ahead=35');OM_EV=(r&&r.items)||[];openMeeting(x.id)}
  else if(x.k==='page'){clear();x.run()}
  else if(x.k==='filter'){clear();setQ(t)}}
function openTodoById(id){TF='all';TSEL=id;go('todos')}
var TSEL=null;
$('#om').addEventListener('input',e=>{if(e.isComposing)return;omType(e.target.value)});
$('#om').addEventListener('keydown',e=>{if(e.isComposing)return;const n=omItems().length;
  if(e.key==='ArrowDown'&&n){e.preventDefault();omHi((OM.hi+1)%n,true)}
  else if(e.key==='ArrowUp'&&n){e.preventDefault();omHi((OM.hi-1+n)%n,true)}
  else if(e.key==='Enter'){e.preventDefault();if(OM.text.trim())omRun(OM.hi,e.metaKey||e.ctrlKey)}
  else if(e.key==='Escape'){e.target.value='';omType('');e.target.blur();drawOm();omBack()}});
$('#om').addEventListener('focus',()=>{OM.shut=false;drawOm()});$('#om').addEventListener('blur',()=>setTimeout(()=>{drawOm();omBack()},120));
document.addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();omShow();$('#om').select()}});
let pollH=null,lastPct=-1;
/* 扫描进度：上一次请求回来后再等 1.5 秒发下一次，不会叠在一起；进度有变化才重新读数据（最多每 6 秒一次） */
let lastRefresh=0;
function poll(){if(pollH)return;pollH=true;const tick=async()=>{const s=await getJ('/api/scan_status');
  if(s){if(D){D.scan=s;renderScan()}
    if(!s.running){pollH=null;await loadMails();load();return}
    if(s.pct!==lastPct&&Date.now()-lastRefresh>6000&&!document.hidden){lastPct=s.pct;lastRefresh=Date.now();await loadMails();await load()}}   // 边读边显示（工作台 / 写邮件页只刷新侧栏，不打断输入）
  setTimeout(tick,1500)};tick()}
window.go=go;
(async()=>{await loadMails();if(!await load())return;if(view==='settings')settingsView();if(D.scan.running)poll()})();
// 后台自动同步开始后，页面也要跟上进度，否则会一直停在旧的扫描提示上
// 页面在后台时不刷新；切回来时如果超过 1 分钟没刷新，马上刷新一次
let lastAuto=Date.now();
async function autoRefresh(){if(document.hidden)return;if(D&&D.scan.running){poll();return}
  if(view!=='settings'){lastAuto=Date.now();await loadMails();await load();if(D&&D.scan.running)poll()}}
setInterval(autoRefresh,60000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&Date.now()-lastAuto>60000)autoRefresh()});
/* 侧边栏收起 / 展开（记住选择） */
/* 外观：跟随系统 → 浅色 → 深色，点一下切一个，记在本机 */
const THEMES={auto:['auto','跟随系统'],light:['sun','浅色'],dark:['moon','深色']},THEME_NEXT={auto:'light',light:'dark',dark:'auto'};
function curTheme(){try{const t=localStorage.getItem('theme');return THEMES[t]?t:'auto'}catch(e){return 'auto'}}
function applyTheme(t){if(t==='auto')delete document.documentElement.dataset.theme;else document.documentElement.dataset.theme=t;
  const b=$('#themeBtn');if(b){const [icon,name]=THEMES[t];b.innerHTML=ic(icon);b.title=b.dataset.tip=`外观：${name}（点击切换为${THEMES[THEME_NEXT[t]][1]}）`}}
function cycleTheme(){const t=THEME_NEXT[curTheme()];try{localStorage.setItem('theme',t)}catch(e){}applyTheme(t);toast(`外观：${THEMES[t][1]}`,1500)}
applyTheme(curTheme());
/* 侧边栏收起/展开：所有页面共用一份记录，进邮件页不再自动收起 */
function sideOn(){try{return localStorage.getItem('sideCollapsed')==='1'}catch(e){return false}}
function applySide(){const on=sideOn();document.body.classList.toggle('collapsed',on);
  const t=$('#sidetog');if(t){const tx=on?'展开侧边栏':'收起侧边栏';t.dataset.tip=t.title=tx;t.setAttribute('aria-label',tx);t.querySelector('span').textContent=tx}}
function toggleSide(){const on=!document.body.classList.contains('collapsed');
  try{localStorage.setItem('sideCollapsed',on?'1':'');localStorage.removeItem('sideWork')}catch(e){}applySide()}
applySide();

/* ---------- 键盘可用：凡是能点的 div / span / 无链接的 a，都能用 Tab 选中、回车或空格触发 ---------- */
(function(){
  const NATIVE=/^(BUTTON|INPUT|SELECT|TEXTAREA|LABEL|OPTION|SUMMARY)$/;
  const fix=root=>{(root.querySelectorAll?root:document).querySelectorAll('[onclick]').forEach(el=>{
    if(NATIVE.test(el.tagName)||(el.tagName==='A'&&el.hasAttribute('href'))||el.hasAttribute('tabindex'))return;
    if(el.closest('[aria-hidden="true"]')||/^\s*event\.stopPropagation\(\);?\s*$/.test(el.getAttribute('onclick')))return;     // 只拦冒泡的容器不是按钮
    el.tabIndex=0;if(!el.getAttribute('role'))el.setAttribute('role','button')})};
  let q=false;new MutationObserver(()=>{if(q)return;q=true;requestAnimationFrame(()=>{q=false;fix(document)})}).observe(document.body,{childList:true,subtree:true});
  fix(document);
  document.addEventListener('keydown',e=>{const el=e.target;if(!(el instanceof HTMLElement)||e.altKey||e.ctrlKey||e.metaKey)return;
    if((e.key==='Enter'||e.key===' ')&&el.getAttribute('role')==='button'&&el.hasAttribute('onclick')&&!NATIVE.test(el.tagName)){e.preventDefault();el.click()}});
})();

/* 所有 AI 对话输入框（助理、写邮件、回复、草稿、转发）共用：随内容自动变高，最多占所在面板的 45%；
   拖输入区上沿可以自己定高度，拖对话区标题可以调原文和对话各占多少。都会记住，双击恢复默认 */
function dinFit(a){if(!a)return;const box=a.closest('.drawer,.wbai,.wbcol'),max=Math.max(120,Math.round((box&&box.clientHeight||innerHeight)*.45));a.style.maxHeight=max+'px';
  if(!a.value){a.style.height=a.style.overflowY='';return}a.style.height='auto';const n=a.scrollHeight+2;a.style.height=Math.min(n,max)+'px';a.style.overflowY=n>max?'auto':'hidden'}
document.addEventListener('input',e=>{const a=e.target;if(a&&a.tagName==='TEXTAREA'&&a.closest&&a.closest('.din'))dinFit(a)});
const SIZES={din:['--din','dinH'],mv:['--mv','wbSplit']};
function sizeSet(k,v){const [css,key]=SIZES[k],st=document.documentElement.style;if(v)st.setProperty(css,v);else st.removeProperty(css);try{v?localStorage.setItem(key,v):localStorage.removeItem(key)}catch(e){}}
for(const k in SIZES)try{const v=localStorage.getItem(SIZES[k][1]);if(/^\d{1,3}(px|%)$/.test(v||''))sizeSet(k,v)}catch(e){}
const gripOf=e=>{const t=e.target;if(!t.classList)return null;if(t.classList.contains('din')&&e.clientY-t.getBoundingClientRect().top<12)return 'din';return t.classList.contains('wbai-h')&&t.closest('#wbMail')&&innerWidth>1080?'mv':null};
document.addEventListener('pointerdown',e=>{const k=gripOf(e);if(!k||e.button)return;e.preventDefault();const el=e.target,y0=e.clientY;el.setPointerCapture(e.pointerId);
  const ta=k==='din'?el.querySelector('textarea'):null,box=ta?ta.closest('.drawer,.wbai,.wbcol'):$('#wbMail'),r=box.getBoundingClientRect(),h0=ta?ta.offsetHeight:0,off=y0-el.getBoundingClientRect().top;let on=false;
  const mv=x=>{if(!on&&Math.abs(x.clientY-y0)<4)return;on=true;
    if(ta){sizeSet('din',Math.round(Math.max(44,Math.min(r.height*.45,h0+y0-x.clientY)))+'px');dinFit(ta)}
    else{if(WB.mv)wbMv('');sizeSet('mv',Math.round(Math.max(15,Math.min(75,(x.clientY-off-r.top)/r.height*100)))+'%')}};
  const up=()=>{el.removeEventListener('pointermove',mv);el.removeEventListener('pointerup',up);el.removeEventListener('pointercancel',up)};
  el.addEventListener('pointermove',mv);el.addEventListener('pointerup',up);el.addEventListener('pointercancel',up)});
document.addEventListener('dblclick',e=>{const k=gripOf(e);if(k)sizeSet(k,'')});

/* ---------- 图表：折线 / 柱状 / 条形 / 占比，自己用 SVG 画，不引外部库 ----------
   数据由后台 charts.py 整理成 {kind,x,series:[{name,unit,v}],note}；chHtml 放占位，chInit 按实际宽高画，大小一变自动重画。
   单位不同或差距太大的几组数不挤在一个坐标里，拆成几张小图上下排。 */
const CHK={'':'自动',table:'表格',line:'折线',column:'柱状',bar:'条形',share:'占比',trend:'每天变化'};
const CHD=new Map();let CHN=0;
const chHtml=(c,o={})=>{const k='c'+(++CHN);if(CHD.size>80)[...CHD.keys()].slice(0,40).forEach(x=>{if(!document.querySelector(`.cht[data-k="${x}"]`))CHD.delete(x)});CHD.set(k,{c,o});return `<div class="cht ${o.cls||''}" data-k="${k}"></div>`};
const chNum=(v,u='')=>v==null?'—':(Math.abs(v)>=1e8?(v/1e8).toLocaleString('zh-CN',{maximumFractionDigits:2})+' 亿':Math.abs(v)>=1e5?(v/1e4).toLocaleString('zh-CN',{maximumFractionDigits:1})+' 万':(+v).toLocaleString('zh-CN',{maximumFractionDigits:2}))+(u&&u!=='%'?' '+u:u);
const chW=t=>[...String(t)].reduce((n,c)=>n+(c.charCodeAt(0)>255?12:6.8),0),chCut=(t,w)=>{t=String(t);if(chW(t)<=w)return t;while(t.length>1&&chW(t)+8>w)t=t.slice(0,-1);return t+'…'};
/* 横轴文字：同一年的日期不重复写年份 */
function chX(xs){const m=xs.map(x=>/^(\d{4})[-/.年](\d{1,2})(?:[-/.月](\d{1,2})日?|月)?(?:[ T].*)?$/.exec(x));if(!xs.length||m.some(x=>!x))return xs.map(String);
  const one=new Set(m.map(x=>x[1])).size===1;return m.map(x=>x[3]?(one?'':x[1].slice(2)+'/')+(+x[2])+'/'+(+x[3]):one?+x[2]+'月':x[1].slice(2)+'/'+(+x[2]))}
function chTicks(lo,hi,n){if(hi===lo){hi+=Math.abs(hi)||1;if(lo>0)lo=0}const s=(hi-lo)/n,p=10**Math.floor(Math.log10(s)),st=[1,2,2.5,5,10].map(k=>k*p).find(k=>k>=s-1e-12),a=Math.floor(lo/st+1e-9)*st,t=[];for(let v=a;;v+=st){t.push(+v.toPrecision(12));if(v>=hi-1e-9*st||t.length>12)break}return t}
/* 几组数能不能放进同一个坐标 */
function chSplit(c){if(c.series.length<2||c.kind==='share')return false;const a=c.series.map(s=>Math.max(...s.v.filter(v=>v!=null).map(Math.abs),0)).filter(Boolean);
  return new Set(c.series.map(s=>s.unit||'')).size>1||(a.length>1&&Math.max(...a)/Math.min(...a)>20)}
function chInit(root){(root||document).querySelectorAll('.cht').forEach(e=>{if(e._d)return;chDraw(e);CHRO.observe(e)})}
const CHRO=new ResizeObserver(es=>es.forEach(({target:e})=>{const k=e.clientWidth+'x'+(e.closest('.wc.fix')?e.clientHeight:0);if(e.isConnected&&e._d&&e._d!==k)chDraw(e)}));
function chDraw(el){const d=CHD.get(el.dataset.k),W=el.clientWidth;if(!d||!W)return;const {c,o}=d,fix=!!el.closest('.wc.fix');el._d=W+'x'+(fix?el.clientHeight:0);
  const n=c.series.length;if(!c.x.length||!n||!c.series.some(s=>s.v.some(v=>v!=null))){el.innerHTML=`<div class="tipline">${esc(c.note||'还没有可以画的数字')}</div>`;return}
  const split=chSplit(c),many=n>1&&!split;
  const lg=many?`<div class="cht-lg">${c.series.map((s,i)=>`<span><i class="${c.kind==='line'?'ln':''}" style="--c:var(--c${i+1})"></i>${esc(s.name)}</span>`).join('')}</div>`:'',note=c.note?`<div class="cht-n">${esc(c.note)}</div>`:'';
  if(c.kind==='bar'){el.innerHTML=lg+chBars(c,split)+note;return}if(c.kind==='share'){el.innerHTML=chShare(c,W)+note;return}
  const free=fix?Math.max(90,el.clientHeight-(lg?26:0)-(note?22:0)):0,auto=o.h||Math.round(Math.max(150,Math.min(W*.42,o.max||230)));
  const parts=split?c.series.map(s=>[[s],0]):[[c.series,0]],H=split?Math.max(84,free?free/n-24:Math.min(auto,120)):free||auto;
  el.innerHTML=lg+parts.map(([ss],k)=>(split?`<div class="cht-h">${esc(ss[0].name)}${c.kind==='line'?`<b>${chNum(ss[0].v.filter(v=>v!=null).pop(),ss[0].unit)}</b>`:''}</div>`:'')+`<div class="cht-p" tabindex="0" role="img" aria-label="${esc(chSay(c,ss))}" data-p="${k}"></div>`).join('')+note;
  el.querySelectorAll('.cht-p').forEach((p,k)=>chPlot(p,c,parts[k][0],W,Math.round(H),split))}
const chSay=(c,ss)=>`${CHK[c.kind]}图，${c.x[0]} 到 ${c.x[c.x.length-1]}。`+ss.map(s=>{const v=s.v.filter(x=>x!=null);return `${s.name}：从 ${chNum(v[0],s.unit)} 到 ${chNum(v[v.length-1],s.unit)}，最高 ${chNum(Math.max(...v),s.unit)}，最低 ${chNum(Math.min(...v),s.unit)}`}).join('；');
function chPlot(p,c,ss,W,H,split){const line=c.kind==='line',u=ss[0].unit||'',all=ss.flatMap(s=>s.v).filter(v=>v!=null);let lo=Math.min(...all),hi=Math.max(...all);
  if(!line||(lo>=0&&lo<hi*.6))lo=Math.min(0,lo);if(!line)hi=Math.max(0,hi);
  const tk=chTicks(lo,hi,H<120?2:4),y0=tk[0],y1=tk[tk.length-1],tl=tk.map(t=>chNum(t,u==='%'?'%':'')),L=Math.ceil(Math.max(...tl.map(chW)))+10,T=18,B=20,ph=H-T-B,n=c.x.length;
  const lab=chX(c.x),end=line&&ss.length===1&&!split?chNum(ss[0].v.filter(v=>v!=null).pop(),u):'',R=Math.max(12,line?Math.min(chW(lab[n-1])/2,40):4),pw=W-L-R,Y=v=>T+ph*(1-(v-y0)/(y1-y0||1));
  const ds=line&&n>1&&c.x.every(x=>/^\d{4}-\d{2}-\d{2}$/.test(x))?c.x.map(x=>+new Date(x)):null,bw=pw/n;             // 完整日期按真实间隔摆，缺的几天不会被压没
  const X=line?(ds?ds.map(t=>L+pw*(t-ds[0])/((ds[n-1]-ds[0])||1)):c.x.map((_,i)=>n>1?L+pw*i/(n-1):L+pw/2)):c.x.map((_,i)=>L+bw*(i+.5));
  let g=tk.map((t,i)=>`<line class="${t===0?'ax':'gr'}" x1="${L}" x2="${W-R}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}"/><text x="${L-8}" y="${(Y(t)+4).toFixed(1)}" text-anchor="end">${tl[i]}</text>`).join('');
  const need=Math.max(...lab.map(chW))+14;let last=-1e9;const put=[];                                                  // 横轴放得下几个就写几个，最后一个一定写
  if(line||need<=bw||n>14){lab.forEach((t,i)=>{if(X[i]-last>=need&&(i===n-1||X[n-1]-X[i]>=need)){put.push(i);last=X[i]}});g+=put.map(i=>`<text x="${X[i].toFixed(1)}" y="${H-4}" text-anchor="middle">${esc(lab[i])}</text>`).join('')}
  else g+=lab.map((t,i)=>`<text x="${X[i].toFixed(1)}" y="${H-4}" text-anchor="middle">${esc(chCut(t,bw-6))}</text>`).join('');
  if(line)ss.forEach((s,k)=>{const col=`var(--c${k+1})`;let d='',seg=[],segs=[];s.v.forEach((v,i)=>{if(v==null){if(seg.length)segs.push(seg);seg=[]}else seg.push([X[i],Y(v)])});if(seg.length)segs.push(seg);
      segs.forEach(q=>{const t='M'+q.map(a=>a.map(z=>z.toFixed(1)).join(' ')).join('L');if(ss.length===1&&q.length>1)g+=`<path d="${t}L${q[q.length-1][0].toFixed(1)} ${Y(Math.max(y0,0))}L${q[0][0].toFixed(1)} ${Y(Math.max(y0,0))}Z" fill="${col}" opacity=".1"/>`;d+=t;if(q.length===1&&n>1)g+=`<circle cx="${q[0][0]}" cy="${q[0][1]}" r="3" fill="${col}"/>`});
      g+=`<path class="cl" d="${d}" stroke="${col}"/>`;const e=segs[segs.length-1].slice(-1)[0];g+=`<circle class="ce" cx="${e[0].toFixed(1)}" cy="${e[1].toFixed(1)}" r="4" fill="${col}"/>`;
      if(end)g+=`<text class="ev" x="${Math.min(e[0]+4,W-2).toFixed(1)}" y="${Math.max(12,e[1]-9).toFixed(1)}" text-anchor="end">${end}</text>`});
  else{const m=ss.length,w=Math.max(2,Math.min(24,(bw*.72-(m-1)*2)/m));c.x.forEach((_,i)=>ss.forEach((s,k)=>{const v=s.v[i];if(v==null)return;const x=X[i]-(m*w+(m-1)*2)/2+k*(w+2),a=Y(0),b=Y(v),r=Math.min(4,w/2,Math.abs(a-b)),q=v<0?-1:1;
      g+=`<path d="M${x.toFixed(1)} ${a.toFixed(1)}V${(b+q*r).toFixed(1)}Q${x.toFixed(1)} ${b.toFixed(1)} ${(x+r).toFixed(1)} ${b.toFixed(1)}H${(x+w-r).toFixed(1)}Q${(x+w).toFixed(1)} ${b.toFixed(1)} ${(x+w).toFixed(1)} ${(b+q*r).toFixed(1)}V${a.toFixed(1)}Z" fill="var(--c${k+1})"/>`;
      if(m===1&&chW(chNum(v,u==='%'?'%':''))+4<=bw)g+=`<text class="ev" x="${X[i].toFixed(1)}" y="${(v<0?b+14:b-5).toFixed(1)}" text-anchor="middle">${chNum(v,u==='%'?'%':'')}</text>`}))}
  p.innerHTML=`<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true">${g}<g class="hv"></g></svg><div class="cht-t"></div>`;
  const hv=p.querySelector('.hv'),tip=p.querySelector('.cht-t');let cur=-1;
  const show=i=>{cur=i;if(i<0){hv.innerHTML='';tip.classList.remove('on');return}
    hv.innerHTML=line?`<line x1="${X[i]}" x2="${X[i]}" y1="${T}" y2="${T+ph}"/>`+ss.map((s,k)=>s.v[i]==null?'':`<circle class="ce" cx="${X[i]}" cy="${Y(s.v[i])}" r="4.5" fill="var(--c${k+1})"/>`).join(''):`<rect x="${L+bw*i}" y="${T}" width="${bw}" height="${ph}"/>`;
    tip.innerHTML=`<b>${esc(c.x[i])}</b>${ss.map((s,k)=>`<div><i style="--c:var(--c${k+1})"></i><span>${esc(s.name)}</span><em>${s.v[i]==null?'—':(+s.v[i]).toLocaleString('zh-CN',{maximumFractionDigits:2})+esc(s.unit||'')}</em></div>`).join('')}`;tip.classList.add('on');
    const w=tip.offsetWidth;tip.style.left=Math.max(0,Math.min(W-w,X[i]+w+14>W?X[i]-w-12:X[i]+12))+'px'};
  const at=e=>{const x=e.clientX-p.getBoundingClientRect().left;let b=0;X.forEach((v,i)=>{if(Math.abs(v-x)<Math.abs(X[b]-x))b=i});show(b)};
  p.onpointermove=p.onpointerdown=at;p.onpointerleave=()=>show(-1);p.onblur=()=>show(-1);p.onkeydown=e=>{const s={ArrowLeft:-1,ArrowRight:1}[e.key];if(s){e.preventDefault();show(Math.max(0,Math.min(n-1,(cur<0?n-(s>0?1:0):cur)+s)))}}}
/* 条形图按第一组数从高到低排；数值直接写在条的末端 */
function chBars(c,split){const ix=c.x.map((_,i)=>i).sort((a,b)=>(c.series[0].v[b]??-Infinity)-(c.series[0].v[a]??-Infinity));
  const block=(ss,off)=>{const all=ss.flatMap(s=>s.v).filter(v=>v!=null),hi=Math.max(0,...all),lo=Math.min(0,...all),r=hi-lo||1;
    return `<div class="hbs">${ix.map(i=>`<div class="hb"><span title="${esc(c.x[i])}">${esc(c.x[i])}</span><div>${ss.map((s,k)=>{const v=s.v[i],p=v==null?0:Math.abs(v)/r;return `<p><i style="margin-left:calc((100% - 72px)*${((v<0?v-lo:-lo)/r||0).toFixed(4)});width:calc((100% - 72px)*${p.toFixed(4)});--c:var(--c${k+1})"></i><em>${chNum(v,s.unit)}</em></p>`}).join('')}</div></div>`).join('')}</div>`};
  return split?c.series.map(s=>`<div class="cht-h">${esc(s.name)}</div>${block([s])}`).join(''):block(c.series)}
function chShare(c,W){const v=c.series[0].v,sum=v.reduce((a,b)=>a+b,0),R=54,r=36;let a=-Math.PI/2;const pt=(q,t)=>`${(60+q*Math.cos(t)).toFixed(2)} ${(60+q*Math.sin(t)).toFixed(2)}`,col=i=>c.x[i]==='其他'?'var(--cx)':`var(--c${i+1})`;
  const arcs=v.map((x,i)=>{if(v.length===1)return `<circle cx="60" cy="60" r="45" fill="none" stroke="${col(i)}" stroke-width="18"/>`;const b=a+x/sum*2*Math.PI,big=b-a>Math.PI?1:0,d=`M${pt(R,a)}A${R} ${R} 0 ${big} 1 ${pt(R,b)}L${pt(r,b)}A${r} ${r} 0 ${big} 0 ${pt(r,a)}Z`;a=b;return `<path d="${d}" fill="${col(i)}"><title>${esc(c.x[i])} ${chNum(x)}</title></path>`}).join('');
  return `<div class="shr"><svg viewBox="0 0 120 120" role="img" aria-label="${esc(c.series[0].name+'占比：'+c.x.map((x,i)=>x+' '+Math.round(v[i]/sum*100)+'%').join('，'))}">${arcs}<text x="60" y="58" text-anchor="middle" class="sv">${chNum(sum)}</text><text x="60" y="73" text-anchor="middle">${esc(chCut(c.series[0].name,62))}</text></svg>
    <div>${c.x.map((x,i)=>`<p><i style="--c:${col(i)}"></i><span title="${esc(x)}">${esc(x)}</span><em>${chNum(v[i])}</em><b>${(v[i]/sum*100).toFixed(v[i]/sum<.1?1:0)}%</b></p>`).join('')}</div></div>`}
/* 指标旁边的小趋势线 */
function chSpark(h,name){const v=h&&h.v[name];if(!v)return '';const q=v.map((x,i)=>[i,x]).filter(a=>a[1]!=null);if(q.length<2)return '';const n=v.length-1,a=q.map(x=>x[1]),lo=Math.min(...a),hi=Math.max(...a),P=q.map(([i,x])=>[(i/n*70+3).toFixed(1),(hi===lo?11:19-(x-lo)/(hi-lo)*16).toFixed(1)]);
  return `<svg class="spk" viewBox="0 0 76 22" role="img" aria-label="最近 ${q.length} 次：从 ${chNum(a[0])} 到 ${chNum(a[a.length-1])}"><title>${esc(chX(h.x)[q[0][0]])} 到 ${esc(chX(h.x)[q[q.length-1][0]])}：${chNum(a[0])} → ${chNum(a[a.length-1])}</title><path d="M${P.map(p=>p.join(' ')).join('L')}"/><circle cx="${P[P.length-1][0]}" cy="${P[P.length-1][1]}" r="2.5"/></svg>`}
/* 换图按钮：编辑弹窗和页面共用 */
const chSeg=(ks,cur,fn)=>ks&&ks.length>2?`<div class="seg chs" role="group" aria-label="画成什么图">${ks.map(k=>`<button type="button" class="${k===cur?'on':''}" aria-pressed="${k===cur}" onclick="${fn}('${k}')">${CHK[k]}</button>`).join('')}</div>`:'';

/* ---------- 数据与应用：工作台卡片、单独的页面、设置里的添加和编辑 ----------
   类型：metrics 手动指标 / table 表格或文件 / sync 自动同步 / web 网页，其他类型由插件提供。数据由后台 boards.py 读好，这里只负责显示。 */
const BD_DESC={metrics:'自己填几个数字：当前值和目标，自动算达成率',table:'上传 Excel、HTML、PDF 或图片，表格可以画成折线、柱状、占比图',sync:'定时从接口、MCP、共享文件取数据',web:'把 BI、在线表格等网页放进来，一键打开'};
const VIA={url:'接口地址',mcp:'MCP',file:'共享文件',local:'读取本机'};
const bdKind=b=>plugOf(b)?(b.via==='upload'?'table':'sync'):b.type,bdVia=b=>b.via||(plugOf(b)?'local':'url');
const bdNum=v=>v==null?'—':(+v).toLocaleString('zh-CN',{maximumFractionDigits:2});
function bdMetrics(ms,hist){return `<div class="bdm">${ms.map(m=>`<div class="bdm-i"><div class="bdm-t"><span title="${esc(m.name)}">${esc(m.name)}</span>${chSpark(hist,m.name)}<b>${bdNum(m.actual)}<small>${esc(m.unit||'')}</small></b></div>
  ${m.rate!=null?`<i class="cpbar ${m.rate>=1?'ok':''}"><em style="width:${Math.max(0,Math.min(100,Math.round(m.rate*100)))}%"></em></i>`:''}
  ${m.target!=null?`<div class="bdm-s"><span>目标 ${bdNum(m.target)}${esc(m.unit||'')}</span>${m.rate!=null?`<span>达成 ${Math.round(m.rate*100)}%</span>`:''}</div>`:''}</div>`).join('')}</div>`}
function bdTable(d){return `<div class="bdt"><table><thead><tr>${d.headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${d.rows.map(r=>`<tr>${r.map(c=>`<td class="${/^[-+]?[\d,.]+%?$/.test(c)?'num':''}">${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`}
const bdAsOf=d=>d.as_of?'更新于 '+esc(d.as_of.slice(5,16).replace('T',' ')):'';
function boardCard(b){if(plugOf(b))return plugOf(b).card();
  const ms=b.metrics||[],more=b.chart?0:ms.length?ms.length-4:(b.total||0)-(b.rows||[]).length;
  const body=b.error?`<div class="tipline">${esc(b.error)}</div>`:b.chart?chHtml(b.chart):ms.length?bdMetrics(ms.slice(0,4),b.hist):(b.rows||[]).length?bdTable(b):b.doc?`<div class="tipline">${esc(b.file)}，点「查看」打开</div>`:'<div class="tipline">还没有数据</div>';
  return `<div class="panel bdcard"><div class="ph">${ic('chart')}<h2>${esc(b.name)}</h2><span class="n">${bdAsOf(b)}</span><span class="sp"></span>${b.type==='metrics'?'':`<a class="lnk" style="color:var(--sub)" title="选显示哪些列、哪些行，画成什么图" onclick="boardEdit('${b.id}','show')">选内容</a>`}<a class="lnk" onclick="NAV=[];go('${boardView(b)}')">${more>0?`还有 ${more} 项`:'查看'} ›</a></div><div class="pb">${body}</div></div>`}
/* 网页看板：标题旁边放一个「在新窗口打开」，不单独占一行 */
function webOpenBtn(){const b=boardOf(view),u=!b?'':b.type==='web'?b.url:b.doc?bdFile(b):plugOf(b)&&plugOf(b).openUrl?plugOf(b).openUrl():'';
  return (b&&b.doc?`<button class="hopen" onclick="boardReup('${b.id}')" title="换成新的文件，设置不变">${ic('refresh')}更新文件</button>`:'')+(u?`<a class="hopen" href="${esc(u)}" target="_blank" rel="noopener noreferrer" title="在新窗口打开（页面空白或登录不了时用这个）">${ic('open')}新窗口打开</a>`:'')}
let BD_SEQ=0;
async function boardPage(){const el=$('#v-board'),b=boardOf(view);if(!b)return;
  if(b.type==='web'){const k=b.id+'|'+b.url;if(el.dataset.k===k)return;el.dataset.k=k;
    const url=b.url,frame=()=>{el.innerHTML=`<div class="cpframe bdweb"><iframe src="${esc(url)}" title="${esc(b.name)}" referrerpolicy="no-referrer" sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads"></iframe></div>`};
    frame();const r=await getJ('/api/board?id='+b.id);   // 网站明确不允许嵌入时才提示，平时不占地方
    if(r&&r.result.blocked&&el.dataset.k===k)el.innerHTML=`<div class="panel"><div class="empty">${ic('open')}<div>这个网站不允许嵌入到别的页面</div><a class="btn sm pri" style="text-decoration:none" href="${esc(url)}" target="_blank" rel="noopener noreferrer">在新窗口打开</a></div></div>`;return}
  if(b.doc){const k=b.id+'|'+b.up;if(el.dataset.k===k)return;el.dataset.k=k;   // 上传的网页放在沙盒里，读不到 MindDesk 的数据
    el.innerHTML=b.doc==='image'?`<div class="panel"><div class="pb" style="text-align:center"><img src="${bdFile(b)}" alt="${esc(b.file)}" style="max-width:100%;border-radius:8px"></div></div>`
      :`<div class="cpframe bdweb"><iframe src="${bdFile(b)}" title="${esc(b.name)}" ${b.doc==='html'?'sandbox="allow-scripts allow-popups allow-forms allow-downloads"':''}></iframe></div>`;return}
  if(el.dataset.k!==b.id){el.dataset.k=b.id;el.innerHTML='<div class="wbwait"><div class="spinner"></div>正在读取……</div>'}
  const n=++BD_SEQ,r=await getJ('/api/board?id='+b.id);if(n!==BD_SEQ||el.dataset.k!==b.id)return;
  if(!r){el.innerHTML=emptyBox(OFFLINE);return}
  const d=r.result;
  el.innerHTML=`<div class="panel"><div class="ph">${ic('chart')}<h2>${esc(d.name)}</h2><span class="n">${bdAsOf(d)}</span><span class="sp"></span>${chSeg(d.kinds,d.chart_kind||'','bdChart')}${d.type==='sync'?`<button class="btn sm" onclick="boardSync(this,'${d.id}')">${ic('refresh')}立即同步</button>`:d.up?`<button class="btn sm" onclick="boardReup('${d.id}')">${ic('refresh')}更新文件</button>`:''}<button class="btn sm" onclick="boardEdit('${d.id}')">${ic('pen')}${d.type==='metrics'?'更新数字':'编辑'}</button></div>
    <div class="pb">${d.error?`<div class="tipline">${esc(d.error)}</div>`:`${d.stale?`<div class="note" style="margin:0 0 12px">最近一次同步没成功（${esc(d.stale)}），下面是上一次的数据</div>`:''}${d.chart?chHtml(d.chart,{max:320}):''}${(d.metrics||[]).length?bdMetrics(d.metrics,d.hist):''}${bdHist(d)}${(d.rows||[]).length?bdTable(d):d.type==='table'?'<div class="tipline">表格里还没有数据</div>':''}${d.more?'<div class="tipline" style="margin-top:8px">行数较多，只显示前 200 行</div>':''}${d.more_cols?'<div class="tipline" style="margin-top:8px">列数较多，只显示前 60 列</div>':''}`}</div></div>`;chInit(el)}
async function bdChart(k){const b=boardOf(view),r=await post('/api/boards/chart',{id:b.id,chart:k});if(!r.ok)return toast(r.error,5000);await load();boardPage()}
/* 指标的历史：每个指标一张折线，下面是每天填的数，填错的可以删掉 */
function bdHist(d){const h=d.hist;if(!h||d.chart)return d.type==='metrics'?'<div class="tipline" style="margin-top:18px">每次更新数字都会记下当天的值，有两天以上就能看到折线图。以前的数字也可以补：点「更新数字」，把日期改成那一天。</div>':'';
  const ms=(d.metrics||[]).filter(m=>(h.v[m.name]||[]).filter(v=>v!=null).length>1).slice(0,12);
  return `<div class="bdhd">变化趋势</div><div class="bdhc" style="margin-top:8px">${ms.map(m=>`<div><div class="cht-h"><span>${esc(m.name)}</span></div>${chHtml({kind:'line',x:h.x,series:[{name:m.name,unit:m.unit,v:h.v[m.name]}]},{h:150})}</div>`).join('')}</div>`
    +(d.type!=='metrics'?'':`<div class="bdhd">每天的记录</div><div class="bdt"><table><thead><tr><th>日期</th>${d.metrics.slice(0,12).map(m=>`<th>${esc(m.name)}</th>`).join('')}<th></th></tr></thead><tbody>${h.x.map((x,i)=>[x,i]).reverse().slice(0,60).map(([x,i])=>`<tr><td class="num">${x}</td>${d.metrics.slice(0,12).map(m=>`<td class="num">${bdNum((h.v[m.name]||[])[i])}</td>`).join('')}<td><button class="btn sm ghost" onclick="bdForget('${d.id}','${x}')">删除</button></td></tr>`).join('')}</tbody></table></div>`)}
async function bdForget(id,day){if(!await uiConfirm(`删除 ${day} 的记录？\n只影响趋势图，现在的数字不变。`,{ok:'删除'}))return;const r=await post('/api/boards/forget',{id,day});if(!r.ok)return toast(r.error,5000);toast('已删除');await load();boardPage()}

const bdFile=b=>`/api/boards/file?id=${encodeURIComponent(b.id)}&v=${esc(b.up)}`;
const BD_ACC='.xlsx,.xlsm,.xls,.et,.csv,.json,.html,.htm,.pdf,.png,.jpg,.jpeg,.gif,.webp';
function readB64(f){return new Promise((ok,no)=>{const r=new FileReader();r.onload=()=>ok(r.result);r.onerror=()=>no(new Error('读不了这个文件'));r.readAsDataURL(f)})}
function boardReup(id){const i=document.createElement('input');i.type='file';i.accept=BD_ACC;i.onchange=()=>boardReupFile(id,i.files[0]);i.click()}
async function boardReupFile(id,f){if(!f)return;if(f.size>20*1048576)return toast('文件超过 20MB，请换一份小一点的',5000);toast('正在更新…');
  const r=await post('/api/boards/reupload',{id,name:f.name,data:await readB64(f)});if(!r.ok)return toast('没有更新：'+r.error,6000);
  toast('已换成 '+f.name);plugReset();await load();if(isPlug(view))PLUG[view].view();else if(isBoard(view)){header();boardPage()}}
async function boardSync(b,id){b.disabled=true;const r=await post('/api/boards/sync',{id});b.disabled=false;toast(!r.ok?r.error:r.error?'没有同步成功：'+r.error:'已同步',5000);
  if(isPlug(view)){await load();plugReset();PLUG[view].view()}else if(isBoard(view))boardPage()}
const plugReset=()=>Object.values(PLUG).forEach(p=>p.reset&&p.reset());
/* 设置页的看板列表：开关立即生效 */
const hsw=(k,c)=>`<label class="sw"><input type="checkbox" ${(c.home||{})[k]!==false?'checked':''} oninput="event.stopPropagation()" onchange="event.stopPropagation();homeToggle(this,'${k}')"><i></i></label>`;
async function homeToggle(el,key){el.disabled=true;const r=await post('/api/home',{key,on:el.checked});el.disabled=false;if(!r.ok){el.checked=!el.checked;return toast(r.error,5000)}load()}
async function boardMove(id,step){const r=await post('/api/boards/move',{id,step});if(!r.ok)return toast(r.error,5000);await load();boardSettings()}
let BDS=null;
async function boardSettings(){const r=await getJ('/api/boards'),el=$('#bdList');if(!el)return;
  if(!r){el.innerHTML='<div class="tipline">后台还是旧版本，重启 MindDesk 后就可以添加</div>';return}
  BDS=r;const tg=(b,k,l)=>`<label class="bdl-s"><span class="sw"><input type="checkbox" ${b[k]!==false?'checked':''} aria-label="${esc(b.name)}：${l}" oninput="event.stopPropagation()" onchange="event.stopPropagation();boardToggle(this,'${b.id}','${k}')"><i></i></span>${l}</label>`;
  el.innerHTML=(r.boards.map((b,i)=>`<div class="bdl ${b.enabled===false?'off':''}"><div class="bdl-n">${ic((plugOf(b)||{}).icon||'chart')}<div><b>${esc(b.name)}</b><span title="${esc(b.path||b.url||'')}">${{metrics:`手动指标，${(b.items||[]).length} 项`,table:b.up?'上传的文件：'+esc(b.file):'本机文件：'+esc((b.path||'').split('/').pop()),web:'网页：'+esc(b.url||''),sync:'自动同步：'+esc(VIA[bdVia(b)])}[b.type]||(!plugOf(b)?'需要的插件没有安装，暂时不显示':b.via==='upload'?'上传的数据：'+esc(b.file):'自动同步：'+esc(VIA[bdVia(b)]))}</span></div></div>
     ${tg(b,'enabled','启用')}${b.type==='web'?'':(b.nodata?'<span class="tipline" title="这个文件里没有读到表格或数字，可以在左侧导航打开看">只能打开看，没有可放进卡片的数据</span>':tg(b,'home','工作台显示'))+(b.nodata&&b.nodata.ai?'':tg(b,'ai','AI 可参考'))}
     <span class="bdl-a"><button class="btn sm ghost" title="上移" aria-label="上移 ${esc(b.name)}" ${i?'':'disabled'} onclick="boardMove('${b.id}',-1)">${ic('up')}</button><button class="btn sm ghost" title="下移" aria-label="下移 ${esc(b.name)}" ${i<r.boards.length-1?'':'disabled'} onclick="boardMove('${b.id}',1)">${ic('down')}</button><button class="btn sm ghost" onclick="boardEdit('${b.id}')">编辑</button><button class="btn sm ghost" onclick="boardDel('${b.id}')">删除</button></span></div>`).join('')
    ||`<div class="empty">${ic('chart')}<div>还没有添加</div><div class="tipline">可以上传文件、手动填指标、自动同步外部数据，或放一个网页</div></div>`)
    +(r.boards.length?'<div class="hint" style="margin:10px 0 0">打开「AI 可参考」且 AI 模式开启时，这些内容会发给你选的大模型；网页里的内容 AI 读不到。</div>':'')}
async function boardToggle(el,id,key){el.disabled=true;const r=await post('/api/boards/toggle',{id,key,on:el.checked});el.disabled=false;
  if(!r.ok){el.checked=!el.checked;return toast(r.error,5000)}await load();boardSettings()}
async function boardDel(id){const b=BDS.boards.find(x=>x.id===id);if(!b||!await uiConfirm(`删除「${b.name}」？\n只删除这里的设置，原来的文件和数据不受影响。`))return;
  const r=await post('/api/boards/delete',{id});if(!r.ok)return toast(r.error,5000);toast('已删除');await load();boardSettings()}

/* ---------- 设置：AI 记忆 ---------- */
let MEM=null;
async function memSettings(r){if(!$('#memBox'))return;MEM=r||await getJ('/api/memory');const el=$('#memBox');if(!el)return;if(!MEM||!MEM.items){el.innerHTML='<div class="tipline">重启 MindDesk 后可用</div>';return}
  const m=MEM,aiOn=(D.ai||{}).enabled,sw=(k,l,h)=>`<div class="row"><label>${l}</label><div><label class="sw"><input type="checkbox" ${m[k]?'checked':''} aria-label="${l}" onchange="memOp({op:'switch',${k}:this.checked})"><i></i></label> <span class="tipline">${h}</span></div></div>`;
  el.innerHTML=sw('on','使用记忆','写邮件、转发、总结和回答问题时，带上相关的几条')+sw('auto','自动学习','从你对 AI 提的要求和你改过的草稿里总结，不从别人发来的邮件里学')+
   `<div class="memadd"><input type="text" id="mem_t" aria-label="要记住的内容" maxlength="200" placeholder="告诉 AI 要记住什么，比如：写给领导的邮件先说结论，不写客套话" onkeydown="if(event.key==='Enter'&&!event.isComposing)memAdd()">
     <select class="sel" id="mem_k" aria-label="类型">${Object.entries(m.kinds).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select><button class="btn pri" onclick="memAdd()">记住</button></div>
   <div class="memlist">${m.items.map(x=>`<div class="memi ${x.on?'':'off'}"><span class="memk">${esc(m.kinds[x.kind])}</span><div class="memt"><span>${esc(x.text)}</span><small>${x.source==='user'?'你写的':'自动学到'}${x.uses?`，用过 ${x.uses} 次`:''}${x.on?'':'，已停用'}</small></div>
     <button class="btn sm ghost" onclick="memOp({op:'update',id:'${x.id}',on:${!x.on}})">${x.on?'停用':'启用'}</button><button class="btn sm ghost" onclick="memEdit('${x.id}')">编辑</button><button class="btn sm ghost" onclick="memDel('${x.id}')">删除</button></div>`).join('')||`<div class="empty">还没有记忆。可以在上面写一条，或者对 AI 助理说「记住……」</div>`}</div>
   ${m.rules.length?`<div class="tipline" style="margin:10px 0">从你的操作里学到的邮件分类（${m.rules.length} 条）在 <a class="lnk" onclick="go('rules')">自动化</a> 里查看和管理。</div>`:''}
   ${(m.sent_to||[]).length?`<details class="memrules"><summary>这类邮件上次转给了谁（${m.sent_to.length} 条）</summary>${m.sent_to.map(x=>`<div class="memi"><span class="memk">转发</span><div class="memt"><span>${esc(x.example)}</span><small>转给 ${esc(x.to.map(e=>nameOf(e)||e).join('、'))}</small></div><button class="btn sm ghost" onclick="post('/api/flow/forget',{key:${jsArg(x.key)}}).then(r=>memSettings(r.memory))">删除</button></div>`).join('')}</details>`:''}
   <div class="memfoot"><button class="btn sm" ${aiOn&&m.signals&&m.on?'':'disabled'} onclick="memLearn(this)">${ic('spark')}现在整理</button><span class="tipline">${!aiOn?'打开 AI 模式后才能自动学习。':m.signals?`攒了 ${m.signals} 条线索，每天自动整理一次。`:'还没有新的线索。'}${m.learned_at?'上次整理：'+fmtTime(m.learned_at)+'。':''}用到的记忆会随请求发给你选的大模型。</span><span class="sp"></span>${m.items.length||m.signals?'<button class="btn sm ghost" onclick="memClear()">全部清空</button>':''}</div>`}
async function memOp(b,ok){const r=await post('/api/memory',b);if(!r.ok){toast(r.error,5000);memSettings();return null}if(ok)toast(ok);memSettings(r.memory);return r}
async function memAdd(){const t=$('#mem_t').value.trim();if(!t)return $('#mem_t').focus();if(await memOp({op:'add',text:t,kind:$('#mem_k').value},'已记住'))$('#mem_t').focus()}
function memEdit(id){const x=MEM.items.find(i=>i.id===id),b=[...document.querySelectorAll('#memBox .memi')].find(e=>e.querySelector(`[onclick="memEdit('${id}')"]`));if(!x||!b)return;
  b.innerHTML=`<input type="text" maxlength="200" aria-label="修改记忆" value="${esc(x.text)}" style="flex:1;min-width:0"><select class="sel" aria-label="类型">${Object.entries(MEM.kinds).map(([k,v])=>`<option value="${k}" ${k===x.kind?'selected':''}>${v}</option>`).join('')}</select><button class="btn sm pri">保存</button><button class="btn sm ghost" onclick="memSettings(MEM)">取消</button>`;
  const i=b.querySelector('input'),go=()=>memOp({op:'update',id,text:i.value,kind:b.querySelector('select').value},'已修改');b.querySelector('.pri').onclick=go;i.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)go()};i.focus()}
async function memDel(id){const x=MEM.items.find(i=>i.id===id);if(!x||!await uiConfirm(`删除这条记忆？\n${x.text}`))return;memOp({op:'delete',id},'已删除')}
async function memClear(){if(await uiConfirm('清空全部记忆和还没整理的线索？\n清空后不能恢复；邮件分类规律不受影响。'))memOp({op:'clear'},'已清空')}
async function memLearn(b){b.disabled=true;b.textContent='正在整理…';const r=await memOp({op:'learn'});if(r)toast(r.result?`新学到 ${r.result} 条`:'整理完了，这次没有值得长期记住的')}

/* ---------- 设置：版本更新 ---------- */
let UPD=null;
async function updSettings(r){if(!$('#updBox'))return;UPD=r||await getJ('/api/update');const el=$('#updBox'),u=UPD;if(!el)return;if(!u||!u.version){el.innerHTML='<div class="tipline">重启 MindDesk 后可用</div>';return}
  const i=u.info,j=u.job||{},run=j.state==='run'||j.state==='done'&&!u.ready;if(j.state==='run')updWatch();
  el.innerHTML=`<div class="row"><label>当前版本</label><div class="updv"><b>${esc(u.version)}</b>${u.ready?`<span class="updn">${esc(u.ready)} 已装好，重启后生效</span><button class="btn pri sm" onclick="restartNow()">重启</button>`:i?(i.new?`<span class="updn">有新版本 ${esc(i.latest)}</span>`:'<span class="tipline">已是最新版本</span>'):''}<button class="btn sm" ${u.repo?'':'disabled'} onclick="updCheck(this)">${ic('refresh')}检查更新</button></div></div>
   ${i&&i.new&&!u.ready?`<div class="updbox"><div><b>${esc(i.latest)}</b> <span class="tipline">${esc(i.date)}</span></div>${(i.items||[]).length?updItems(i):`<pre>${esc((i.notes||'作者没有写更新说明').replace(/\*\*|`|^#+\s*/gm,''))}</pre>`}<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${run?`<button class="btn pri sm" id="updGo" disabled>正在更新…</button>`:`<button class="btn pri sm" onclick="updInstall(this)">更新到 ${esc(i.latest)}</button>`}<a class="lnk" href="${esc(i.url)}" target="_blank" rel="noopener">在网页上查看</a></div>${j.state==='fail'?`<div class="tipline" style="color:var(--red);margin-top:8px">上次没有更新成功：${esc(j.error)}</div>`:run?`<div class="updpg"><i id="updBar" style="width:${j.pct||0}%"></i></div><div class="updpt"><b id="updTxt">${esc(j.text)}</b><span class="tipline">可以离开这个页面，装好后会自动重启</span></div>`:''}</div>`:''}
   ${updLog(u.log||[])}
   <div class="row"><label>自动检查更新</label><div><label class="sw"><input type="checkbox" ${u.auto?'checked':''} aria-label="自动检查新版本" onchange="updSave({auto:this.checked})"><i></i></label> <span class="tipline">有新版本时，左侧「设置」会亮小红点；要你点了才会安装</span></div></div>
   <div class="row"><label for="upd_repo">更新地址</label><div style="display:flex;gap:8px"><input type="text" id="upd_repo" value="${esc(u.repo?'https://github.com/'+u.repo:'')}" placeholder="https://github.com/用户名/仓库名" style="flex:1;min-width:0"><button class="btn" onclick="updSave({repo:$('#upd_repo').value},'更新地址已保存')">保存</button></div></div>
   <div class="hint">${u.repo?'':'还没有更新地址，填好后才能检查。'}更新只替换程序文件，邮件、待办、记忆和设置不动；旧程序会先备份。只填你信任的地址。</div>`}
/* 这一版更新了什么：只列要点，以前的版本收起来 */
/* 一版的说明：只列主要更新，小的改进和修复合成最后一条 */
function updItems(v){return `<ul class="updl">${[...(v.items||[]).slice(0,5),...(v.minor&&v.minor.length?['优化使用体验，修复已知问题']:[])].map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`}
function updLog(l){if(!l.length)return '';const ul=updItems;
  return `<div class="row" style="align-items:start"><label>这一版更新了</label><div style="min-width:0;display:block">${ul(l[0])}${l.length>1?`<details class="memrules"><summary>以前的版本</summary>${l.slice(1).map(v=>`<div class="updh"><b>${esc(v.version)}</b> <span class="tipline">${esc(v.date)}</span></div>${ul(v)}`).join('')}</details>`:''}</div></div>`}
async function updSave(b,ok){const r=await post('/api/update/save',b);if(!r.ok)return toast(r.error,5000);if(ok)toast(ok);updSettings(r.update)}
async function updCheck(b){b.disabled=true;b.textContent='正在检查…';const r=await post('/api/update/check',{});if(!r.ok)toast(r.error,5000);else if(D){const i=r.update.info;D.update=i&&i.new?i.latest:null;renderNav()}updSettings(r.ok?r.update:UPD)}
async function updInstall(b){const i=UPD.info;if(!await uiConfirm(`更新到 ${i.latest}？\n来源：github.com/${i.repo}\n旧程序会先备份，更新后自动重启。`))return;
  b.disabled=true;const r=await post('/api/update/install',{tag:i.tag});if(!r.ok){toast('没有更新：'+r.error,8000);return updSettings()}
  updSettings(r.update);updWatch()}
/* 更新在后台进行：盯着进度，装好后等它重启。刷新页面、切走再回来都接得上 */
let UPW=false;
function updShow(t,p){const a=$('#updTxt'),b=$('#updBar');if(a)a.textContent=t;if(b&&p!=null)b.style.width=p+'%'}
async function updWatch(){if(UPW)return;UPW=true;const boot=D&&D.boot;
  try{while(true){await new Promise(s=>setTimeout(s,1000));const u=await getJ('/api/update'),j=u&&u.job||{};
    if(u&&j.state==='run'){updShow(j.text,j.pct);continue}
    if(j.state==='fail'){toast('没有更新：'+j.error,8000);UPW=false;return updSettings(u)}
    updShow('已装好，正在重启',100);
    const w=await waitBk(boot);if(w===true)return;UPW=false;await updSettings();
    return toast(w==='cancelled'?'新版本已装好，点「重启」就能生效':'还没重启成功，请双击「启动MindDesk」',8000)}}finally{UPW=false}}

/* 添加 / 编辑看板的弹窗 */
let BE=null;const bdToday=()=>{const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`};
async function boardEdit(id,at){const r=await getJ('/api/boards');if(!r)return toast('后台还是旧版本，请重启 MindDesk 后再试',5000);BDS=r;
  const b=id&&r.boards.find(x=>x.id===id);if(id&&!b)return toast('这一项已经被删除了');
  BE=b?JSON.parse(JSON.stringify(b)):{type:'metrics',name:'',enabled:true,home:true,ai:true};
  if(BE.type==='metrics'&&!(BE.items||[]).length)BE.items=[{},{},{}];
  $('#bdMask').classList.add('on');drawBE();const i=$('#bd_name');if(i&&!at)i.focus();await bePeek();if(at&&$('#bdShow'))$('#bdShow').scrollIntoView({block:'center'})}
/* 卡片显示什么：列和行都从这份数据里选，程序不预设任何行业的内容 */
async function bePeek(){const be=BE;if(!be||plugOf(be)||!['table','sync'].includes(be.type)||!(be.id||be.up))return;
  const r=await post('/api/boards/peek',{id:be.id,up:be.up,name:be.name,sheet:be.sheet,chart:be.chart});if(BE!==be)return;syncBE();be.pk=r.ok?r.result:{sets:[],err:D.stale?'重启后台后可以在这里选':r.error};if(r.ok)be.show=r.result.show;drawBE()}
const beSet=()=>BE.pk.sets.find(s=>s.name===BE.show.set)||BE.pk.sets[0];
function beShow(fn){syncBE();fn(BE.show);BE.show.by='me';BE.why='';drawBE();bePrev()}
/* 改了内容或图的种类，预览跟着变 */
let BEP=0;
async function bePrev(){const be=BE,n=++BEP;if(!be||!be.pk||!be.pk.sets||!be.pk.sets.length)return;await new Promise(r=>setTimeout(r,150));if(n!==BEP||BE!==be)return;
  const r=await post('/api/boards/peek',{id:be.id,up:be.up,name:be.name,sheet:be.sheet,chart:be.chart||'',...(be.show&&be.show.by?{show:be.show}:{})});if(BE!==be||n!==BEP||!r.ok)return;syncBE();be.pk.card=r.result.card;be.pk.kinds=r.result.kinds;if(be.chart&&!r.result.kinds.includes(be.chart)){be.chart='';return bePrev()}drawBE()}
function beChart(k){syncBE();BE.chart=k;drawBE();bePrev()}
function bePickSet(n){const s=BE.pk.sets.find(x=>x.name===n);beShow(w=>{w.set=n;w.rows=[];w.cols=s.headers.slice(0,4).map(h=>({h:h.h,label:h.label,fmt:''}))})}
async function beSuggest(){syncBE();const be=BE;be.sgBusy=true;drawBE();const r=await post('/api/boards/suggest',{id:be.id,up:be.up,name:be.name,sheet:be.sheet});if(BE!==be)return;syncBE();be.sgBusy=false;
  if(!r.ok)toast(r.error,6000);else{const {why,chart,...w}=r.result;be.show=w;be.why=why;be.chart=chart||''}drawBE();bePrev()}
function beShowHtml(){const b=BE,pk=b.pk,w=b.show;if(!pk)return (b.id||b.up)&&['table','sync'].includes(b.type)&&!plugOf(b)?'<div class="bdshow" id="bdShow"><div class="tipline">正在读取这份数据……</div></div>':'';
  if(pk.err)return `<div class="bdshow" id="bdShow"><b>卡片显示什么</b><div class="tipline">${esc(pk.err)}</div></div>`;
  if(!pk.sets.length||!w)return pk.metrics?'':`<div class="bdshow" id="bdShow"><b>卡片显示什么</b><div class="tipline">这个文件里没有读到表格或数字，只能在左侧导航打开看，不会在工作台放空卡片。</div></div>`;
  const s=beSet(),left=s.headers.filter(h=>!w.cols.some(c=>c.h===h.h)),rest=s.names.filter(n=>!w.rows.includes(n));
  return `<div class="bdshow" id="bdShow"><div class="bdshow-h"><b>卡片显示什么</b><span class="sp"></span><button type="button" class="btn sm soft" onclick="beSuggest()" ${D.ai_enabled&&!b.sgBusy?'':'disabled'} title="${D.ai_enabled?'会把列名、名称和两行样例发给你选的大模型':'先在设置里开启 AI 模式'}">${ic('spark')}${b.sgBusy?'AI 正在挑…':'让 AI 按我的岗位推荐'}</button></div>
    ${b.why?`<div class="tipline">推荐理由：${esc(b.why)}</div>`:pk.metrics&&!w.by?'<div class="tipline">这份数据认得出「完成」和「目标」，卡片默认显示达成率。下面改过以后，改成显示你选的列。</div>':''}
    ${pk.sets.length>1?`<div class="bdsr"><span>用哪组数据</span><select class="sel" aria-label="用哪组数据" onchange="bePickSet(this.value)">${pk.sets.map(x=>`<option value="${esc(x.name)}" ${x===s?'selected':''}>${esc(x.name)}（${x.n} 行：${esc(x.names.slice(0,3).join('、'))}…）</option>`).join('')}</select></div>`:''}
    <div class="bdsr"><span>显示的列</span><div class="bdsc">${w.cols.map((c,i)=>`<span class="bdsi" title="原来的列名：${esc(c.h)}"><input type="text" aria-label="${esc(c.h)} 的显示名" value="${esc(c.label||c.h)}" maxlength="16" onchange="beShow(w=>w.cols[${i}].label=this.value)"><button type="button" aria-label="去掉 ${esc(c.label||c.h)}" onclick="beShow(w=>w.cols.splice(${i},1))" ${w.cols.length>1?'':'disabled'}>×</button></span>`).join('')}
      ${left.length&&w.cols.length<6?`<select class="sel" aria-label="加一列" onchange="const h=this.value;beShow(w=>w.cols.push({h,label:(beSet().headers.find(x=>x.h===h)||{}).label||'',fmt:''}))"><option value="">+ 加一列</option>${left.map(h=>`<option value="${esc(h.h)}">${esc(h.label?h.label+'（'+h.h+'）':h.h)}</option>`).join('')}</select>`:''}</div></div>
    <div class="bdsr"><span>显示的行</span><div class="bdsc">${w.rows.map((n,i)=>`<span class="bdsi"><em>${esc(n)}</em><button type="button" aria-label="去掉 ${esc(n)}" onclick="beShow(w=>w.rows.splice(${i},1))">×</button></span>`).join('')||'<span class="tipline">没有指定，按顺序显示前几行</span>'}
      ${rest.length&&w.rows.length<12?`<select class="sel" aria-label="加一行" onchange="const n=this.value;beShow(w=>w.rows.push(n))"><option value="">+ 加一行</option>${rest.map(n=>`<option value="${esc(n)}">${esc(n)}</option>`).join('')}</select>`:''}</div></div>
    ${(pk.kinds||[]).length>2?`<div class="bdsr"><span>画成什么</span>${chSeg(pk.kinds,b.chart||'','beChart')}</div>`:''}
    ${pk.card?`<div class="bdprev" inert aria-label="预览">${boardCard({...pk.card,id:'0',type:'table',name:b.name||'预览'})}</div>`:''}</div>`}
function closeBE(){$('#bdMask').classList.remove('on');BE=null}
function syncBE(){BE.name=$('#bd_name').value;const g=s=>$(s)?$(s).value:'';
  if($('#bd_day'))BE.day=$('#bd_day').value;if(BE.type==='metrics')BE.items=[...document.querySelectorAll('.bdi')].map(r=>{const v=[...r.querySelectorAll('input')].map(i=>i.value);return {name:v[0],actual:v[1],target:v[2],unit:v[3]}});
  if(BE.type==='table'){if($('#bd_path'))BE.path=g('#bd_path');if($('#bd_sheet'))BE.sheet=g('#bd_sheet')}
  if(BE.type==='web')BE.url=g('#bd_url');
  if(bdKind(BE)==='sync'){const t=(k,i)=>{if($(i))BE[k]=$(i).value};t('url','#bd_url');t('server','#bd_server');t('token','#bd_token');t('every','#bd_every');t('path','#bd_path');t('tool','#bd_tool');t('args','#bd_args');
    if($('#bd_share'))BE.share={dir:g('#bd_share'),managers:[...document.querySelectorAll('.bdmg input:checked')].map(x=>x.value)}}
  if($('#bd_home'))BE.home=$('#bd_home').checked;if($('#bd_ai'))BE.ai=$('#bd_ai').checked}
function beType(t){syncBE();BE.type=t;if(t==='metrics'&&!(BE.items||[]).length)BE.items=[{},{},{}];if(t==='sync'&&!BE.via)BE.via='url';drawBE()}
const beSrc=b=>b.tsrc||(b.up||!b.path?'up':'path');
function beSrcSet(v){syncBE();BE.tsrc=v;drawBE()}
async function beUpload(f){if(!f||!BE)return;if(f.size>20*1048576)return toast('文件超过 20MB，请换一份小一点的',5000);syncBE();const be=BE;be.upBusy=true;drawBE();
  let r;try{r=await post('/api/boards/upload',{name:f.name,data:await readB64(f)})}catch(e){r={ok:false,error:e.message}}
  if(BE!==be)return;syncBE();be.upBusy=false;if(r.ok){Object.assign(be,r.result);if(!be.name.trim())be.name=f.name.replace(/\.[^.]+$/,'').slice(0,12)}else toast(r.error,6000);if(r.ok){be.pk=null;be.show=null;be.why=''}drawBE();if(r.ok)bePeek()}
function beVia(v){syncBE();BE.via=v;if(v==='local'&&!BE.name.trim())BE.name=BDS.local||'';drawBE()}
async function beTools(btn){syncBE();btn.disabled=true;btn.textContent='正在读取…';const be=BE,r=await post('/api/boards/tools',{id:BE.id,server:BE.server,token:BE.token});if(BE!==be)return;syncBE();
  if(!r.ok){BE.tools=null;drawBE();return toast(r.error,6000)}BE.tools=r.tools;if(!r.tools.some(t=>t.name===BE.tool))BE.tool=(r.tools.find(t=>!t.writes)||{}).name||'';drawBE()}
function beRow(i){syncBE();if(i==null)BE.items.push({});else BE.items.splice(i,1);drawBE();if(i==null){const r=document.querySelectorAll('.bdi');r[r.length-1].querySelector('input').focus()}}
function drawBE(){const b=BE,v=x=>esc(x??'');
  const form={metrics:()=>`<div class="bdi-h"><span>指标名称</span><span>当前值</span><span>目标（选填）</span><span>单位</span><span></span></div>
     ${b.items.map((x,i)=>`<div class="bdi"><input type="text" aria-label="指标名称" value="${v(x.name)}" placeholder="${['比如：本月签约客户','比如：课程完成进度','比如：活动报名人数'][i]||''}" maxlength="30"><input type="text" aria-label="当前值" inputmode="decimal" value="${v(x.actual)}"><input type="text" aria-label="目标" inputmode="decimal" value="${v(x.target)}"><input type="text" aria-label="单位" value="${v(x.unit)}" maxlength="8"><button class="btn sm ghost" title="删掉这一行" aria-label="删掉这一行" onclick="beRow(${i})">×</button></div>`).join('')}
     <button class="btn sm" onclick="beRow()" ${b.items.length>=50?'disabled':''}>${ic('plus')}加一行</button>${b.id&&D.home_v?`<div class="row" style="margin-top:12px"><label for="bd_day">哪天的数字</label><div><input type="date" id="bd_day" value="${v(b.day||bdToday())}" max="${bdToday()}" style="width:auto" onchange="syncBE();drawBE()"> <span class="tipline">${b.day&&b.day!==bdToday()?'只补进历史，现在的数字不变':'每天记一次，用来画趋势；以前的也可以补'}</span></div></div>`:''}`,
   table:()=>{const up=beSrc(b)==='up',isT=!b.file||/\.(xlsx|xlsm|xls|et)$/i.test(b.file);
     const pick=plugOf(b)?'':`<div class="row"><label>文件来源</label><div class="howc" style="margin:0">${[['up','上传文件'],['path','跟随本机文件']].map(([k,l])=>`<button type="button" class="btn sm ${(k==='up')===up?'pri':''}" aria-pressed="${(k==='up')===up}" onclick="beSrcSet('${k}')">${l}</button>`).join('')}</div></div>`;
     const sheet=`<div class="row"><label for="bd_sheet">工作表（选填）</label><input type="text" id="bd_sheet" value="${v(b.sheet)}" placeholder="不填就读第一张"></div>
     <div class="hint">表头里同时有「完成」或「实际」，以及「目标」或「任务」这样的列，会自动算达成率。</div>`;
     if(up)return `${pick}<label class="bdup" ondragover="event.preventDefault();this.classList.add('on')" ondragleave="this.classList.remove('on')" ondrop="event.preventDefault();this.classList.remove('on');beUpload(event.dataTransfer.files[0])">
       <input type="file" accept="${BD_ACC}" aria-label="选择文件" onchange="beUpload(this.files[0])" ${b.upBusy?'disabled':''}>${b.upBusy?'<div class="spinner sm"></div><b>正在上传…</b>':`${ic(b.up?'clip':'plus')}<b>${b.up?v(b.file):'选择文件，或拖到这里'}</b><span>${b.up?'点一下可以换一个':'Excel、CSV、HTML、PDF、图片或 JSON，20MB 以内'}</span>`}</label>
       <div class="hint">文件只存在这台电脑上。内容变了，在它的页面点「更新文件」换成新的。</div>${isT&&!plugOf(b)?sheet:''}`;
     return `${pick}<div class="row"><label for="bd_path">文件位置</label><input type="text" id="bd_path" value="${v(b.path)}" placeholder="/Users/你的用户名/Documents/销售汇总.xlsx"></div>
     <div class="hint">${IS_MAC?'在访达里选中文件，按 ⌥⌘C 复制路径，粘贴到这里。':'在文件资源管理器里右键点文件，选「复制文件地址」，粘贴到这里。'}支持 xlsx、xls、csv，只读取、不改原文件；原文件一更新，这里就跟着变。</div>${sheet}`},
   web:()=>`<div class="row"><label for="bd_url">网址</label><input type="text" id="bd_url" value="${v(b.url)}" placeholder="https://"></div><div class="hint">有些网站不允许嵌入，可以在它的页面点「在新窗口打开」。需要登录的，在打开的页面里登录。</div>`,
   sync:()=>{const via=bdVia(b),sh=b.share||{},args=typeof b.args==='string'?b.args:b.args&&Object.keys(b.args).length?JSON.stringify(b.args):'';
     const tok=`<div class="row"><label for="bd_token">访问令牌（选填）</label><input type="password" id="bd_token" autocomplete="off" value="${v(b.token)}" placeholder="${b.has_token?'已填写，不改就留空':'对方给你的 token'}"></div>`,
       ev=`<div class="row"><label for="bd_every">多久同步一次</label><select class="sel" id="bd_every">${[[15,'15 分钟'],[60,'1 小时'],[240,'4 小时'],[1440,'每天']].map(([n,l])=>`<option value="${n}" ${+(b.every||60)===n?'selected':''}>${l}</option>`).join('')}</select></div>`;
     const others=(BDS.managers||[]).filter(m=>m!==BDS.me),tl=b.tools,cur=tl&&tl.find(t=>t.name===b.tool);
     return `<div class="row"><label>数据来源</label><div class="howc" style="margin:0">${Object.entries(VIA).filter(([k])=>k!=='local'||BDS.local||via==='local').map(([k,l])=>`<button type="button" class="btn sm ${via===k?'pri':''}" aria-pressed="${via===k}" onclick="beVia('${k}')">${k==='local'&&BDS.local?'本机'+esc(BDS.local):l}</button>`).join('')}</div></div>`
      +({url:()=>`<div class="row"><label for="bd_url">接口地址</label><input type="text" id="bd_url" value="${v(b.url)}" placeholder="https://"></div><div class="hint">返回 JSON、CSV 或 xlsx 都可以，会自动整理成表格。</div>${tok}${ev}`,
        mcp:()=>`<div class="row"><label for="bd_server">MCP 服务</label><input type="text" id="bd_server" value="${v(b.server)}" placeholder="https://…/mcp，或本机启动命令"></div><div class="hint">启动命令会在你的电脑上运行，只填你信任的服务。</div>${tok}
          <div class="row"><label for="bd_tool">查询工具</label><div style="display:flex;gap:8px;min-width:0">${tl?`<select class="sel" id="bd_tool" style="flex:1;min-width:0" onchange="syncBE();drawBE()">${tl.map(t=>`<option value="${v(t.name)}" ${t.name===b.tool?'selected':''} ${t.writes?'disabled':''}>${v(t.name)}${t.writes?'（会修改数据，不能选）':''}</option>`).join('')}</select>`:b.tool?`<input type="text" id="bd_tool" value="${v(b.tool)}" readonly style="flex:1;min-width:0">`:''}<button type="button" class="btn sm" onclick="beTools(this)">${tl?'重新读取':'读取工具列表'}</button></div></div>
          <div class="hint">${cur?`${v(cur.desc)}${cur.params.length?`<br>可填参数：${cur.params.map(p=>v(p)+(cur.need.includes(p)?'（必填）':'')).join('、')}`:''}`:'会按设定的间隔自动调用，请选只查询、不修改数据的工具。'}</div>
          <div class="row"><label for="bd_args">查询参数（选填）</label><input type="text" id="bd_args" value="${v(args)}" placeholder='${v('{"region": "华东"}')}'></div>${ev}`,
        file:()=>`<div class="row"><label for="bd_path">文件位置</label><input type="text" id="bd_path" value="${v(b.path)}" placeholder="/Users/你的用户名/共享文件夹/数据.json"></div><div class="hint">同事导出到网盘或共享文件夹的 .json 数据包，文件一更新这里就跟着变。</div>`,
        local:()=>`<div class="hint">${(plugOf(b)||Object.values(PLUG)[0]||{}).localTip||'直接读取这台电脑上的数据，只读，不改原数据。'}</div>
          ${others.length?`<div class="row" style="align-items:start"><label>分享给同事</label><div class="bdmg">${others.map(m=>`<label><input type="checkbox" value="${v(m)}" ${(sh.managers||[]).includes(m)?'checked':''}>${v(m)}</label>`).join('')}</div></div>
          <div class="row"><label for="bd_share">分享文件夹</label><input type="text" id="bd_share" value="${v(sh.dir)}" placeholder="网盘或共享文件夹的位置，不分享就留空"></div>
          <div class="hint">${(plugOf(b)||Object.values(PLUG)[0]||{}).shareTip||''}文件夹里的人都能打开这些文件，请按人设好权限；取消勾选后，已导出的文件要自己删除。</div>`:''}`}[via])()}}[bdKind(b)]();
  $('#bdModal').innerHTML=`<div class="mh"><h3>${b.id?'编辑「'+esc(b.name)+'」':'添加数据或网页'}</h3><button class="x" onclick="closeBE()" aria-label="关闭">×</button></div>
   <div class="mmain form">${b.id?'':`<div class="bdty">${BDS.types.map(t=>`<button type="button" class="${bdKind(b)===t.id?'on':''}" aria-pressed="${bdKind(b)===t.id}" onclick="beType('${t.id}')"><b>${esc(t.name)}</b><span>${BD_DESC[t.id]||''}</span></button>`).join('')}</div>`}
    <div class="row"><label for="bd_name">名称</label><input type="text" id="bd_name" value="${v(b.name)}" maxlength="12" placeholder="显示在左侧导航，最多 12 个字"></div>
    ${form}
    ${beShowHtml()}
    ${b.type==='web'?'':`<div class="bdopt"><div class="row"><label>工作台显示</label>${sw('bd_home',b.home!==false)}</div>
    <div class="row"><label>AI 可参考</label><div>${sw('bd_ai',b.ai!==false)} <span class="tipline">AI 模式开启时，内容会发给你选的大模型</span></div></div></div>`}</div>
   <div class="mf"><span class="sp"></span><button class="btn" onclick="closeBE()">取消</button><button class="btn pri" id="bd_ok" onclick="saveBE()">${ic('check')}保存</button></div>`;chInit($('#bdModal'))}
async function saveBE(){syncBE();const k=$('#bd_ok');k.disabled=true;const {tools,tsrc,upBusy,pk,why,sgBusy,nodata,...body}=BE;if(body.show&&!body.show.by)delete body.show;if(bdKind(BE)==='table'){if(beSrc(BE)==='up')delete body.path;else delete body.up}
  const r=await post('/api/boards/save',body);k.disabled=false;
  if(!r.ok)return toast(r.error,5000);const add=!BE.id;closeBE();$('#v-board').dataset.k='';plugReset();await load();toast(add?'已添加，在左侧导航可以打开':'已保存');
  if(!body.show&&body.ai!==false&&body.home!==false&&D.ai_enabled&&pk&&!pk.metrics&&pk.sets.length&&(pk.sets.length>1||pk.sets[0].headers.length>4))   // 列多的数据，后台让 AI 先挑一版，不满意随时改
    post('/api/boards/suggest',{id:r.id,apply:true}).then(x=>{if(x.ok){load();toastGo(`「${body.name}」的卡片内容 AI 先帮你挑好了`,()=>boardEdit(r.id,'show'))}});
  if(view==='settings')boardSettings()}

/* ---------- 自动化：「当 谁 发来 什么邮件 → 就 做什么」，你设的和自动学到的在一个列表里 ---------- */
let RU=null;
const RU_ACTS=[['split','拆分给各人'],['forward_to','整封转发给某人'],['changes','告诉我和上期比有什么变化'],['star','加进待办，标为重点'],['todo','加进待办'],['fyi','不提醒（归到仅供知悉）'],['low','归到低优先级']];
const RU_TIP='附件是一张总表，就按表里的内容拆开；别人已经拆好的，就按文件名里的人名或分组，各发各的';
/* 会不会自动发，一眼能看到：自动发送 / 先存草稿 / 不能自动发（写明原因） */
const RU_HOLD='按上面的收件人直接发出。AI 拿不准、外面的人发来的、表里有疑问的，仍先放草稿箱';
const RU_OFF={to:'改过收件人，要重新打开',cond:'改过条件，要重新打开',mail:'改过邮件内容，要重新打开'};
const ruMode=x=>x.need_ai?'<span class="chip c-wait">要开启 AI 才能用</span>':!['split','forward_to','to_group'].includes(x.action)||x.mails===false?'':x.send?'<span class="chip c-ok">自动发送</span>':x.block?`<span class="chip c-mode">只存草稿</span><span>${esc(x.block)}</span>`:RU_OFF[x.send_off]?`<span class="chip c-wait">自动发送已关</span><span>${RU_OFF[x.send_off]}</span>`:'<span class="chip c-mode">先存草稿</span><span>可以改成自动发送</span>';
function ruWho(x){return x.who||x.sender?`<b>${esc(x.who||x.sender)}</b> 发来`:'任何人发来'}
const ruCase=c=>[c.from?`<b>${esc(c.from_name||nameOf(c.from)||c.from)}</b> 发来`:'',c.when?esc(c.when):''].filter(Boolean).join('，');
function ruLine(x){return x.topic?`<b>${esc(x.example)}</b>${x.who||x.sender?`，只看 ${esc(x.who||x.sender)} 发来的`:''}`:`<span class="auw">当</span>${ruWho(x)}主题含「<b>${esc(x.kw||x.example)}</b>」的邮件 <span class="auw">就</span><b>${esc(x.label)}</b>`}
function ruLabel(x){return RU.actions[x.action].replace('{to}',(x.to||[]).map(e=>nameOf(e)||e).join('、'))}
function ruCur(){const u=RU;if(!u)return null;const sg=u.suggest.map(x=>({...x,sg:true,id:'sg:'+x.sid,label:ruLabel(x),on:true}));return [...sg,...u.items].find(x=>x.id===u.sel)||null}
async function rulesDraw(r){const v=$('#v-rules');if(!v)return;if(!$('#ruTop'))v.innerHTML='<div id="ruTop"></div><div id="ruBody"></div>';const el=$('#ruBody'),keep=RU&&RU.sel,hist=(RU&&RU.hist)||{};if(r)RU=r;
  else{if(!RU)el.innerHTML='<div class="wbwait"><div class="spinner"></div>正在读取……</div>';await loadPeople();const [x]=await Promise.all([post('/api/rules',{op:'get'}),rgGet()]);if(!x.ok){el.innerHTML=`<div class="wbwait">${esc(x.error||'重启 MindDesk 后可用')}</div>`;return}RU=x.rules}
  if(!$('#ruTop').firstChild||RN&&RN.form&&$('#rn_form')&&!$('#rn_form').firstChild)rnDraw();      // 填的内容比列表先准备好：列表读到了再画
  if(view!=='rules')return;const u=RU;u.hist=hist;u.sel=RG.want||keep;RG.want=null;
  const all=[...(RG.items||[]).map(x=>({id:RG_ID+x.id})),...u.suggest.map(x=>({...x,id:'sg:'+x.sid})),...u.items];if(!all.some(x=>x.id===u.sel))u.sel=(all[0]||{}).id;if(RN&&RN.edit&&RN.edit!==u.sel){RN=rnLoad('')||rnBlank();rnDraw()}
  const src={learned:'自动学到',edit:'你改过分类',user:''};
  const meta=x=>[x.src!=='user'?src[x.src]:'',x.last?`上次运行 ${fmtTime(x.last.time)}`:'',x.runs?`共 ${x.runs} 次`:'',x.on?'':'已暂停'].filter(Boolean).join(' · ');
  const wait=x=>x.wait?`<span class="chip c-wait">${x.wait} 封等你发送</span>`:'';
  const row=(x,sg)=>`<div class="aui ${x.on===false?'off':''} ${u.sel===x.id?'on':''}" onclick="ruSel('${x.id}')"><div class="aut">
      <div class="aun"><b title="主题里有">${esc(x.kw||x.example)}</b>${wait(x)}</div>
      <div class="aum"><span>${x.who||x.sender?esc(x.who||x.sender):x.topic?'看懂内容再处理':'任何人'}</span><i>›</i><span>${esc((sg?ruLabel(x):x.label).split('，')[0])}</span></div>
      ${!sg&&ruMode(x)?`<div class="aumd">${ruMode(x)}</div>`:''}
      ${sg?`<small>${x.ai?'AI：':''}${esc(x.why)}</small>`:meta(x)?`<small>${esc(meta(x))}</small>`:''}</div>
      ${sg?`<button class="btn sm pri" onclick="event.stopPropagation();ruOp({op:'accept',sid:'${x.sid}'},'已设好，以后自动处理')">设为自动</button><button class="btn sm ghost" onclick="event.stopPropagation();ruOp({op:'ignore',sid:'${x.sid}'})">忽略</button>`
        :`<label class="sw" onclick="event.stopPropagation()" title="${x.on?'暂停':'打开'}"><input type="checkbox" ${x.on?'checked':''} aria-label="开关这条自动化" onchange="ruOp({op:'update',id:'${x.id}',on:this.checked},this.checked?'已打开':'已暂停')"><i></i></label>`}</div>`;
  el.innerHTML=`<div class="aubox"><div style="min-width:0">${rgList()}
   ${u.suggest.length?`<div class="panel ausg"><div class="ph"><h2>${ic('spark')}从你的邮件里发现的规律</h2><span class="n">${u.suggest.some(x=>x.ai)?'AI 已帮你挑过':'按你最近怎么处理统计'}</span></div>${u.suggest.map(x=>row({...x,id:'sg:'+x.sid},true)).join('')}</div>`:''}
   <div class="panel aulist"><div class="ph"><h2>我的自动化</h2><span class="n">${u.items.length||''}</span></div>${u.items.length?u.items.map(x=>row(x)).join(''):`<div class="auempty">还没有自动化。在最上面跟 AI 说一句，或者等它从你的邮件里发现规律。</div>`}</div></div>
   <div class="panel audtl" id="auDtl"></div></div>`;ruPaint();ruLoadHist()}
/* 每次具体怎么做：一行步骤（邮件到了 → 拆好 → 放进草稿箱 → 你确认后发送），下面一张小表写拆给谁、收件人、抄送、附件 */
function ruFlow(x,h,pend){const p=h.plan||{groups:[]},nm=a=>a.length?esc(a.join('、')):'<em>—</em>';
  const draftAct=['split','forward_to','to_group'].includes(x.action),who=x.who||x.sender?esc(x.who||x.sender):'任何人';
  const step=(n,t,sub,cls='')=>`<div class="aup ${cls}"><i>${n}</i><div><b>${t}</b>${sub?`<span>${sub}</span>`:''}</div></div>`;
  const ppl=(n,e)=>n.length?n.map((t,i)=>esc(t)+((e||[])[i]&&isExt(e[i])?'<i class="auext">外部</i>':'')).join('、'):'<em>—</em>';
  /* 点收件人、抄送那一格就能改 */
  const cell=(i,f,g,h)=>x.sg?`<span>${h}</span>`:`<button type="button" class="aucell" onclick="ruRoute(${i},'${f}')" title="${f==='to'?'点一下改收件人':'点一下改抄送'}${g.own?'。现在和联系人里的分组不一样':''}">${h}${ic('pen')}</button>`;
  const steps=[x.topic?step(1,x.who||x.sender?`${who}的邮件到了`:'新邮件到了',x.about?`只管${esc(x.about)}`:x.cases.length===1&&x.cases[0].when?esc(x.cases[0].when):'不管谁发来的'):step(1,`${who}的邮件到了`,`主题里有「${esc(x.kw||x.example)}」`)];
  let table='';
  if(x.action==='split'){
    steps.push(step(2,p.groups.length?`拆成 ${p.groups.length} 份`:'按分组拆开','每份只带自己的数据'));
    const row=(g,i)=>RU.rt===i?ruRouteForm(x,g,i):`<div class="augr ${g.off?'off':''}"><b>${esc(g.name)}${x.send&&!g.off&&!ruSame(x,g)?'<i class="auown" title="这一份还没核对过收件人，先放草稿箱。关掉「自动发送」再打开，就能重新核对">要你确认</i>':''}</b>
      ${g.off?cell(i,'to',g,'<em>这份不发</em>')+'<span></span>':cell(i,'to',g,g.to.length?ppl(g.to,g.to_e):'<em class="bad">还没设</em>')+cell(i,'cc',g,ppl(g.cc,g.cc_e))}<span>${nm(g.files)}</span></div>`;
    table=p.groups.length?`<div class="augt"><div class="augh"><span>拆给</span><span>收件人</span><span>抄送</span><span>附件</span></div>${p.groups.map(row).join('')}</div>
      <div class="tipline">拆法按上一封「${esc(p.from.subject.trim().slice(0,30))}」。收件人和抄送默认用<a class="lnk" onclick="go('contacts')">联系人</a>里的分组${x.sg?'':'；点名字就能改，只改这条自动化'}</div>`
      :'<div class="tipline">这一类还没拆过。下一封到了，会按<a class="lnk" onclick="go(\'contacts\')">联系人</a>里的分组拆好，拆完这里能看到每份发给了谁</div>'}
  else if(x.topic){steps.push(step(2,'AI 看懂再决定',x.learn.length?`照着 ${x.learn.length} 封以前的邮件学`:'谁发来的、讲的是什么'));
    /* 按分组来的：情况写一行，下面列每个分组 */
    const more=c=>{const y=x.cases.find(z=>z.name===c)||{},l=[...(y.also||[]).map(k=>({star:'同时标为重点',reply:'同时给发件人写封回复'}[k])),y.ask?'特殊要求：'+y.ask:''].filter(Boolean);return l.length?`<div class="auask">${l.map(t=>`<span>${esc(t)}</span>`).join('')}</div>`:''};
    const head=(g,i)=>g.case&&g.case!==g.name&&(!i||p.groups[i-1].case!==g.case)?`<div class="augc"><b>${esc(g.case)}</b>${ruCase(g)?`<small>${ruCase(g)}</small>`:''}${more(g.case)}</div>`:'';
    table=`<div class="augt"><div class="augh"><span>什么情况</span><span>收件人</span><span>抄送</span><span>怎么处理</span></div>${p.groups.map((g,i)=>head(g,i)+(RU.rt===i?ruRouteForm(x,g,i):`<div class="augr ${g.off?'off':''}"><div><b>${esc(g.name)}${x.send&&!g.off&&(g.to_e||[]).length&&['forward','split','each'].includes(g.do)&&!ruSame(x,g)?'<i class="auown" title="这一份还没核对过收件人，先放草稿箱。关掉「自动发送」再打开，就能重新核对">要你确认</i>':''}</b>${g.case&&g.case!==g.name?'':(ruCase(g)?`<small>${ruCase(g)}</small>`:'')+more(g.case)}</div>
      ${g.off?cell(i,'to',g,'<em>这种不处理</em>')+'<span></span>':g.do==='reply'?'<span>写信来的人</span><span><em>—</em></span>':!['forward','split','each'].includes(g.do)?'<span><em>—</em></span><span><em>—</em></span>':cell(i,'to',g,g.to.length?ppl(g.to,g.to_e):'<em class="bad">还没设</em>')+cell(i,'cc',g,ppl(g.cc,g.cc_e))}<span>${nm(g.files)}</span></div>`)).join('')}</div>
      <div class="tipline">${x.only.length?'都对不上的邮件不动。':'按<a class="lnk" onclick="go(\'contacts\')">联系人</a>里的分组来。'}点名字就能改发给谁，按住名字拖动可以换先后</div>`}
  else if(x.action==='forward_to'){const g=p.groups[0]||{to:[],cc:[]};steps.push(step(2,x.quote?'带原邮件转发':'不带原邮件转发',x.quote?'附上完整原邮件和附件':'只发正文和附件'));
    table=`<div class="augt"><div class="augh"><span>转发</span><span>收件人</span><span>抄送</span><span></span></div>${RU.rt===0?ruRouteForm(x,{name:'整封',to:g.to,cc:g.cc},0,true):`<div class="augr"><b>整封</b>${cell(0,'to',g,g.to.length?ppl(g.to,x.to):'<em class="bad">还没设</em>')}${cell(0,'cc',g,ppl(g.cc,x.cc))}<span></span></div>`}</div>`}
  else steps.push(step(2,esc(x.label)));
  if(x.send)steps.push(step(3,'直接发出',x.topic?'拿不准的留在草稿箱':x.action==='split'?'拆得有疑问的留在草稿箱':'发完在「消息」里告诉你','hot'));
  else if(draftAct){steps.push(step(3,'放进草稿箱','在「消息」里提醒你'));
    steps.push(step(4,'你确认后发送',pend.length?`${pend.length} 封等你发送`:'不会自动发出去',pend.length?'hot':''))}
  if(draftAct&&!x.sg&&x.mails!==false){const why=x.topic?ruTo(x).length?'':x.block||'还没有收件人':!x.sender?'要指定发件人才能用':!ruTo(x).length?'先拆过一次、有了收件人才能用':'';
    table+=`<label class="ausend ${x.send?'on':''}"><span class="sw"><input type="checkbox" ${x.send?'checked':''} ${why&&!x.send?'disabled':''} aria-label="自动发送" onchange="ruSendOn(this)"><i></i></span><span><b>自动发送</b><small>${x.send?x.topic?RU_HOLD:'已打开，不用你确认，直接发出':why||(x.send_off?'你改过内容，已经关掉。打开时会再核对一次收件人':'现在先存草稿，等你确认。打开后直接发出')}</small></span></label>`}
  if(draftAct&&!x.sg)table+=ruMail(x);
  const tail=draftAct&&!pend.length&&!D.allow_send?`<div class="tipline">草稿也可以在邮箱的草稿箱里发。想在这里一键发送，先<a class="lnk" onclick="goSet('安全')">开启发送</a></div>`:'';
  return `<div class="auflow"><div class="aupipe">${steps.join('<span class="aua">›</span>')}</div>${table}${tail}</div>`}
/* 这条自动化写的邮件：带不带原邮件、用什么模板 */
const ruSlots=kind=>Object.entries(RU.slots||{}).filter(([k])=>!(kind==='split'?RU.slot_whole||[]:[...(RU.slot_split||[]),...(kind==='quote'?RU.slot_whole||[]:[])]).includes(k));      // 后台还没换新版时没有这两项
/* 框里直接放着现在会怎么写：没改过就是默认写法（存成空的，以后默认写法变好了也跟着变），改了一个字就是自己的 */
const TPL={},TPL_WORDS={};
const tplRows=t=>Math.min(12,Math.max(3,String(t).split('\n').reduce((n,l)=>n+1+Math.floor(l.length/34),0)));
const tplDef=kind=>(RU.write||{})[kind]||'';
/* 整封转发的邮件写什么，就三种，直接选。{原文} 不给人看：选了哪种就知道放不放，旁边能看到对方收到的样子 */
const TPL_ORIG='{原文}',TPL_WAYS=[['only','只放原文','原邮件写了什么就发什么，不加别的话'],['say','先说几句，再放原文','前面写你的话，后面跟着原文'],['quote','带上整封原邮件','像平时点「转发」，看得到谁发的、以前的往来']];
const tplHas=t=>/\{(原文|表格)\}/.test(t);
const tplWay=(kind,tpl)=>{const t=(tpl||'').trim();return kind!=='relay'?kind:t===TPL_ORIG?'only':!t||tplHas(t)?'say':'none'};      // none：以前改成了不放原文的
const tplHead=(way,t)=>{t=String(t).trim();const h=t.endsWith(TPL_ORIG)?t.slice(0,-TPL_ORIG.length).trim():t;return way==='say'&&!tplHas(h)?h:t};
const tplJoin=(way,v)=>{v=String(v).trim();return way==='say'&&!tplHas(v)?(v?v+'\n':'')+TPL_ORIG:v};
const TPL_NAME={称呼:'对方姓名',主题:'原邮件主题',发件人:'谁发来的',截止时间:'截止时间',分组:'分组名',要求:'要对方做什么',附件说明:'附件说明'};
const tplWho=l=>!l||!l.length?'对方姓名':l.length<=3&&l.every(nameOf)?l.map(nameOf).join('、'):'各位';
/* 对方看到的样子：会变的换成这一条真实的人和主题，原文画成一块 */
function tplSee(id){const c=TPL[id],s=c.see||{},v={称呼:tplWho(s.to),主题:s.subject||'原邮件主题',发件人:s.from||'原发件人',截止时间:'原文写的截止时间',分组:s.group||'分组名',要求:'原文要对方做的事',附件说明:'这一份的附件说明'};
  const box=(t,x)=>`<div class="tpvo"><b>${t}</b>${x}</div>`,main=box('原文','原邮件写的内容和表格，格式不变'),tab=box('原文里的表格','格式不变'),full=tplVal(id)||tplDef(c.kind);
  const text=esc(full.trim()).split(/(\{原文\}|\{表格\})/).map((x,i)=>i%2?x===TPL_ORIG?main:tab:x.trim()?`<p>${x.trim().replace(/\{([^{}\n]{1,12})\}/g,(m,k)=>v[k]?`<mark>${esc(v[k])}</mark>`:m)}</p>`:'').join('');
  return `<b class="tpvh">对方看到的样子</b><div class="tpv">${text}${c.way==='none'?tab:''}${c.way==='quote'?box('整封原邮件','发件人、收件人、时间、正文和以前的往来'):''}<div class="tpvf">${ic('clip')}${c.kind==='split'?'只有这一份的附件':'原邮件的附件'}</div></div>${/\{截止时间\}/.test(full)?'<small>原文没写截止时间的，那一行自动去掉</small>':''}`}
function ruTplForm(id,kind,tpl,o){const own=!!(tpl||'').trim(),way=tplWay(kind,tpl),v=tplHead(way,own?tpl:tplDef(kind));TPL[id]={kind,way,tpl:tpl||'',...o};
  setTimeout(()=>tplSeeDraw(id));
  const ways=way==='none'?[...TPL_WAYS,['none','只写自己的话','不放原文，只跟着原文里的表格']]:TPL_WAYS;
  return `<div class="rutpl">${kind==='split'?'':`<div class="tpw" role="radiogroup" aria-label="邮件写什么">${ways.map(([k,t,d])=>`<button type="button" role="radio" aria-checked="${k===way}" class="${k===way?'on':''}" onclick="tplWayTo('${id}','${k}')"><b>${t}</b><small>${d}</small></button>`).join('')}</div>`}
    <div class="tpg ${way==='only'?'one':''}">${way==='only'?'':`<div class="tpe"><div class="tpeh"><b>${kind==='split'?'写什么':way==='none'?'你的话':'前面说什么'}</b><span id="${id}_st" class="rutpls">${ruTplState(id,own)}</span></div>
      <textarea id="${id}" rows="${tplRows(v)}" maxlength="3000" aria-label="${kind==='split'?'邮件写什么':'前面说什么'}" oninput="ruTplIn('${id}')" ${o.done?`onchange="ruTplDone('${id}')"`:''}>${esc(v)}</textarea>
      ${D.ai_enabled?`<div class="rutpla"><input id="${id}_ai" maxlength="300" aria-label="想怎么写" placeholder="让 AI 写：比如客气一点，请对方周五前回复" onkeydown="if(event.key==='Enter'&&!event.isComposing)ruTplAi('${id}')"><button type="button" class="btn sm" id="${id}_go" onclick="ruTplAi('${id}')">${ic('spark')}让 AI 改</button></div>`:''}
      <details class="tpx"><summary>插入每封会自动换的内容，或用现有模板</summary><div class="rutplh">${ruSlots(kind).filter(([k])=>TPL_NAME[k]).map(([k,t])=>`<button type="button" class="btn sm" title="${esc(t)}" onclick="ruSlot('${id}',${jsArg(k)})">${TPL_NAME[k]}</button>`).join('')}
        ${(D.templates||[]).length?`<select class="sel" aria-label="用现有的草稿模板" onchange="if(this.value!=='')ruTplPut('${id}',D.templates[+this.value].text);this.value=''"><option value="">用现有的草稿模板…</option>${D.templates.map((t,i)=>`<option value="${i}">${esc(t.name)}</option>`).join('')}</select>`:''}</div><div class="tipline">像 {称呼} 这样的，每封会换成当时的内容，右边能看到换成什么</div></details></div>`}
    <div id="${id}_see" class="tps"></div></div>${o.tip?`<div class="tipline">${o.tip}</div>`:''}</div>`}
function tplSeeDraw(id){const e=$('#'+id+'_see');if(e&&TPL[id])e.innerHTML=tplSee(id)}
const ruTplState=(id,own)=>own?`<a class="lnk" onclick="ruTplReset('${id}')">恢复默认</a>`:'';
/* 现在的整份模板；和默认写法一样就是空的 */
const tplVal=id=>{const t=$('#'+id),c=TPL[id];if(!t)return c.tpl;const v=t.value.trim()||c.way==='say'?tplJoin(c.way,t.value):'';return v===tplDef(c.kind).trim()?'':v};
/* 换一种：写过的话留着，换回来还在 */
function tplWayTo(id,w){const c=TPL[id];if(w===c.way)return;const now=tplVal(id),said=now.replace(/\{(原文|表格)\}/g,'').trim(),key=c.key||id;if(said)TPL_WORDS[key]=said;const words=said||(c.way==='only'?TPL_WORDS[key]:'')||'';
  c.pick({quote:w==='quote',tpl:w==='only'?TPL_ORIG:w==='quote'?words:words?words+'\n'+TPL_ORIG:''})}
function ruTplIn(id){const v=tplVal(id);$('#'+id).rows=tplRows($('#'+id).value);$('#'+id+'_st').innerHTML=ruTplState(id,!!v);tplSeeDraw(id);if(TPL[id].input)TPL[id].input(v)}
function ruTplDone(id){if(TPL[id].done)TPL[id].done(tplVal(id))}
function ruTplPut(id,v){const t=$('#'+id),old=t.value;t.value=tplHead(TPL[id].way,v);ruTplIn(id);ruTplDone(id);return old}
function ruTplReset(id){const old=ruTplPut(id,tplDef(TPL[id].kind));if(!TPL[id].done)toastBack('已恢复默认写法',()=>{if($('#'+id))ruTplPut(id,old)})}
async function ruTplAi(id){const b=$('#'+id+'_go'),h=b.innerHTML,i=$('#'+id+'_ai'),t=$('#'+id),was=t.value,way=TPL[id].way;b.disabled=true;b.innerHTML='<span class="spinner sm"></span>正在写…';
  const r=await post('/api/rules',{op:'tpl',text:i.value,tpl:tplJoin(way,was),kind:TPL[id].kind,learn:TPL[id].learn?TPL[id].learn():[]});if($('#'+id)!==t)return;b.disabled=false;b.innerHTML=h;
  if(!r.ok)return toast(r.error,6000);if(t.value!==was)return toast('你刚才又改了内容，没有覆盖。要用 AI 的写法就再点一次',5000);
  ruTplPut(id,r.result.tpl);i.value='';if(!TPL[id].done)toastBack((r.result.say||'已改好')+(r.result.lost.length&&way==='say'?'。原文照样放在后面':''),()=>{if($('#'+id)===t)ruTplPut(id,was)},9000)}
function ruSlot(id,k){const t=$('#'+id),s=t.selectionStart,v='{'+k+'}';t.value=t.value.slice(0,s)+v+t.value.slice(t.selectionEnd);t.focus();t.selectionStart=t.selectionEnd=s+v.length;ruTplIn(id)}
/* 这条写的是哪种邮件：只有拆开的用 split；有整封转发的看带不带原邮件 */
const wrKind=(does,quote)=>does.some(d=>d==='forward'||d==='each')?quote?'quote':'relay':'split';
function ruMail(x){const does=x.topic?x.cases.length?x.cases.map(c=>c.do||'forward'):['each']:[x.action==='split'?'split':'forward'],kind=wrKind(does,x.quote),fw=kind!=='split';if(!does.some(d=>['forward','each','split'].includes(d)))return '';
  const h=RU.hist[x.id],g=((h&&h.plan&&h.plan.groups)||[]).find(y=>!y.off&&(y.to_e||[]).length)||{},m=(x.learn||[])[0]||(h&&h.mails||[])[0]||{};
  return `<div class="rumail"><b class="rumh">邮件写什么</b>${ruTplForm('ru_tpl',kind,x.tpl,{key:x.id,see:{to:x.action==='forward_to'?x.to:g.to_e,group:g.name,subject:m.subject,from:x.who},pick:v=>ruMailSave(v,{quote:!!x.quote,tpl:x.tpl||''}),done:v=>{const y=ruCur();if(y&&y.id===x.id&&v!==(y.tpl||''))ruMailSave({tpl:v},{tpl:y.tpl||''})},learn:()=>x.learn.map(l=>l.id),tip:tplMix(fw,does)})}</div>`}
const tplMix=(fw,does)=>fw&&does.includes('split')?'拆开发的那几份不放原文，里面有别人的数据，只写要对方做什么':'';
async function ruMailSave(b,back){const x=ruCur();if(!x)return;const id=x.id,r=await ruOp({op:'mail',id,...b});if(!r)return;if(r.result.send_off||!back)return ruSaved(r);toastBack('已保存',()=>ruOp({op:'mail',id,...back}))}
/* 在流程表里直接改某一份发给谁：和写邮件一样按姓名挑人，挑完就存，点别处收起；拆分的只对这条自动化生效，不动联系人里的分组 */
function ruRouteForm(x,g,i,whole){
  return `<div class="augr auedr"><b>${esc(g.name)}</b><div>${rcpHtml('rt_to')}</div><div>${rcpHtml('rt_cc')}</div>
    <span class="mut">${whole?'原邮件的附件':esc((g.files||[]).join('、')||'—')}</span>
    <div class="auedb">${whole?'':`<label class="ck"><input type="checkbox" id="rt_off" ${g.off?'checked':''} onchange="ruRtSave()">这份不发</label>`}${g.own?`<a class="lnk" onclick="ruRouteBase()">恢复联系人里的</a>`:''}
      <span class="sp"></span><span class="mut" id="rt_st">${x.send?'自动发送开着，改完就按这些人发':'改完自动保存'}</span><a class="lnk" onclick="ruRtClose()">收起</a></div></div>`}
const ruRow=()=>{const x=ruCur();return x.action==='forward_to'?{name:'整封',to_e:x.to||[],cc_e:x.cc||[]}:RU.hist[x.id].plan.groups[RU.rt]};
/* 这一份现在是什么样：连着改的时候，以最后一次交出去的为准（可能还在存） */
const RT_L={};
const ruNow=(x,g)=>RT_L[x.id+'|'+(g.key||g.name)]||{to:[...(g.to_e||[])],cc:[...(g.cc_e||[])],off:!!g.off,own:!!g.own||x.action==='forward_to'};
/* 详情重画：选人框要跟着重新装上 */
function ruPaint(){const el=$('#auDtl');if(!el)return;if(rgCur()){const n=($('#rg_note')||{}).value;el.innerHTML=rgDetail();rgFields('e');if(n)$('#rg_note').value=n;return}const x=ruCur();if($('#ruEd')&&x&&RN&&RN.edit===x.id)return;      // 正在改：历史读好了也不重画，免得打断输入
  if(x&&(!RU.ed||RU.ed.id!==x.id))RU.ed={id:x.id,to:[...(x.to||[])],cc:[...(x.cc||[])]};
  const on=(k,o,f,label,ph,changed)=>RCP[k]={get:()=>o()[f],set:l=>{o()[f]=l},label,ph,changed,ext:true};
  on('rt_to',()=>RU.rf,'to','收件人','输入姓名选人',ruRtSave);on('rt_cc',()=>RU.rf,'cc','抄送','不抄送',ruRtSave);
  on('au_to',()=>RU.ed,'to','转发给','输入姓名选人',ruDirty);on('au_cc',()=>RU.ed,'cc','抄送','不抄送',ruDirty);
  el.innerHTML=ruDetail();mountRecips(el);if($('#ruEd'))rnDraw()}
function ruRoute(i,f){RU.rt=i;if(i!=null){const c=ruNow(ruCur(),ruRow());RU.rf={to:[...c.to],cc:[...c.cc]}}ruPaint();const t=i!=null&&document.querySelector(`.rcp[data-key="rt_${f||'to'}"] input`);if(t)t.focus()}
function ruRouteBase(){const g=ruRow();RU.rf={to:[...g.base_to],cc:[...g.base_cc]};$('#rt_off').checked=false;mountRecips($('.auedr'));ruRtSave()}
const ruEq=(a,b)=>{const n=l=>[...new Set((l||[]).map(e=>String(e).trim().toLowerCase()))].join();return n(a)===n(b)};      // 顺序不一样也算改了
/* 一次改动存一次，按先后排队；每次都能撤销。收件人删空了先不存，等选了人再说 */
let RT_Q=Promise.resolve();
function ruRtSave(){const x=ruCur();if(!x||RU.rt==null)return;const g=ruRow(),whole=x.action==='forward_to',off=!!($('#rt_off')||{}).checked,to=[...RU.rf.to],cc=RU.rf.cc.filter(e=>!to.includes(e)),st=$('#rt_st');
  if(!off&&!to.length){if(st)st.innerHTML=`<span class="bad">${whole?'至少留一个收件人':'至少留一个收件人。这份不想发，就勾「这份不发」'}</span>`;return}
  const was=ruNow(x,g),lk=x.id+'|'+(g.key||g.name);if(!off&&!was.off&&ruEq(to,was.to)&&ruEq(cc,was.cc)&&!(was.own&&!whole&&ruEq(to,g.base_to)&&ruEq(cc,g.base_cc)))return;
  const now=RT_L[lk]={to,cc:[...cc],off,own:true};
  RT_Q=RT_Q.then(()=>ruRtPost(x.id,g,whole,now)).then(r=>{if(RT_L[lk]===now)delete RT_L[lk];if(!r)return;const s2=$('#rt_st');if(s2)s2.textContent='已保存';
    if(r.result.send_off)return ruSaved(r);toastBack(off?'已改成这份不发':'已保存',()=>{RT_Q=RT_Q.then(()=>ruRtPost(x.id,g,whole,was)).then(()=>{if(view==='rules'&&RU.sel===x.id){RU.rt=null;rulesDraw(RU)}})})}).catch(()=>{})}
async function ruRtPost(id,g,whole,v){const x=RU.items.find(y=>y.id===id);if(!x)return null;const keep=x.send&&!v.off?{to:v.to,cc:v.cc}:undefined,reset=!whole&&!v.off&&(v.own===false||ruEq(v.to,g.base_to)&&ruEq(v.cc,g.base_cc));
  const r=await post('/api/rules',{op:'route',id,group:whole?'整封':g.key||g.name,to:v.to,cc:v.cc,off:v.off,reset,keep});if(!r.ok){toast('没有保存：'+r.error,6000);return null}
  const nm=l=>l.map(e=>nameOf(e)||e);if(!whole)Object.assign(g,{to_e:v.off?g.to_e:v.to,cc_e:v.off?g.cc_e:v.cc,to:v.off?g.to:nm(v.to),cc:v.off?g.cc:nm(v.cc),off:v.off,own:!reset});
  RU.items=r.rules.items;const p=RU.hist[id]&&RU.hist[id].plan;if(whole&&p&&p.groups[0])Object.assign(p.groups[0],{to:nm(v.to),cc:nm(v.cc)});
  const s=TPL.ru_tpl&&TPL.ru_tpl.key===id&&TPL.ru_tpl.see;if(s&&!v.off&&(whole||s.group===g.name)){s.to=v.to;tplSeeDraw('ru_tpl')}return r}
/* 收起：还没点选的字先收进来；人删空了就回到原来的 */
function ruRtClose(){if(RU.rt==null)return true;const el=$('.auedr');if(el&&!($('#rt_off')||{}).checked){const n=RU.rf.to.length+RU.rf.cc.length;if(!rcpDone('rt_to','rt_cc'))return false;if(RU.rf.to.length+RU.rf.cc.length!==n)ruRtSave();if(!RU.rf.to.length)toast('收件人没有改，至少要留一个')}
  RU.rt=null;RT_Q.then(()=>{if(view==='rules'&&RU.rt==null)rulesDraw(RU)});return true}
document.addEventListener('click',e=>{if(view!=='rules'||!RU||RU.rt==null||!e.target.isConnected||e.target.closest('.auedr,.aucell,#toast,.mask,#nav'))return;ruRtClose()});
/* 改了条件或邮件内容，自动发送会先停：存完说一声，点一下就能接着自动发 */
const ruSaved=r=>r.result.send_off?toastGo('已保存。内容变了，自动发送先停了',async()=>{const id=r.result.id;if(view!=='rules'||RU.sel!==id)return;await ruLoadHist();const x=ruCur();if(x&&ruTo(x).length)ruSendGo(x)},10000,'重新打开'):toast(r.result.send?'已保存，自动发送还开着':'已保存');
function ruSel(id){if(RU.sel!==id)RU.edOn=false;RU.sel=id;if(RN&&RN.edit&&RN.edit!==id){RN=rnLoad('')||rnBlank();RN_PAST=RN_LIKE=null;rnDraw()}RU.rt=null;document.querySelectorAll('#v-rules .aui').forEach(e=>e.classList.toggle('on',e.getAttribute('onclick')===`ruSel('${id}')`));ruPaint();ruLoadHist()}
function ruDetail(){const x=ruCur();if(x&&x.topic&&RN&&RN.edit===x.id)return '<div id="ruEd"></div>';if(!x)return `<div class="auempty">${ic('zap')}<br>点一条自动化，在这里看它管哪些邮件、做了什么、有哪些草稿等你发</div>`;
  const acts=RU_ACTS.some(a=>a[0]===x.action)?RU_ACTS:[...RU_ACTS,[x.action,x.label]];
  const h=RU.hist[x.id],st=h&&h.stats,wait='<div class="wbwait"><div class="spinner sm"></div></div>';
  const who=e=>esc(nameOf(e)||e),cut=(t,n)=>t.length>n?t.slice(0,n)+'…':t;
  const draft=(d,mid)=>`<div class="aud ${d.sent||d.off?'sent':''}" data-d="${esc(d.id)}"><div class="aud1"><b>${esc(d.groups.join('、')||d.kind||'草稿')}</b>
      <span>发给 ${d.to.map(who).join('、')||'（未填）'}${d.cc.length?`，抄送 ${d.cc.map(who).join('、')}`:''}</span></div>
      ${d.files.length?`<div class="att">${ic('clip')}<span>${attLinks(d.files,mid,d.groups[0])}</span></div>`:''}
      ${!d.sent&&!d.off&&d.note&&(d.note.left||{})[d.groups[0]]&&d.note.left[d.groups[0]]!==d.note.text?`<div class="whyat">没有自动发：${esc(d.note.left[d.groups[0]])}</div>`:''}
      <div class="aud2">${d.sent?'<span class="chip c-ok">已发送</span>':d.off?`<span class="chip">不发了</span>${offHtml(d,'btn sm ghost')}`:`<a class="lnk" onclick="ruPeek(this)">预览正文</a>${D.allow_send?`<a class="lnk" onclick="ruSend(['${esc(d.id)}'])">发送</a>`:''}<a class="lnk" onclick="offDrop([${jsArg(d.id)}],this)">不发了</a>`}</div>
      <div class="audb" hidden></div></div>`;
  const stat=st?!st.n&&x.topic?'<div class="ausub" style="padding-top:12px">还没有处理过这类邮件。想知道会怎么处理，点「编辑」里的「拿以前的邮件试一下」</div>':`<div class="aust">
      <span>这一类来过 <b>${st.n}</b></span><span>你处理过 <b>${st.handled}</b></span>
      <span>自动处理 <b>${x.sg?'—':st.auto}</b></span><span>已发出 <b>${st.sent}</b></span></div>
      <div class="ausub">${[st.first?`最早一封 ${fmtTime(st.first)}`:'',!x.sg&&st.created?`设于 ${fmtTime(st.created)}`:'',st.last?`上次自动处理 ${fmtTime(st.last.time)}`:''].filter(Boolean).join(' · ')}</div>`:wait;
  const pend=h?h.pending:[];
  return `<div class="hd"><div class="aut">${ruLine({...x,label:x.sg?ruLabel(x):x.label})}</div><button class="btn sm auhdb" onclick="ruOpenEdit()" ${x.topic?'':`aria-expanded="${!!RU.edOn}"`}>${RU.edOn&&!x.topic?'收起':ic('pen')+'编辑'}</button>${x.sg?'':`<button class="btn sm auhdb del" onclick="ruDel('${x.id}')">删除</button>`}${x.sg?`<div class="tipline" style="margin-top:4px">${x.ai?'AI：':''}${esc(x.why)}</div>`:''}</div>
   ${x.topic?'':`<div class="auedit" ${RU.edOn?'':'hidden'}><div class="aufm">
    ${x.sg?'':D.ai_enabled?`<div class="auai auai-e"><div class="auai-in">${ic('spark')}<input id="au_ai" placeholder="跟 AI 说怎么改，比如：华东加抄送小李，华南这份不发" onkeydown="if(event.key==='Enter')ruAiEdit('${x.id}')">
      <button class="btn sm pri" id="au_aib" onclick="ruAiEdit('${x.id}')">让 AI 改</button></div><div id="au_air"></div></div>`:''}
    <div class="f"><label>发件人</label><div class="auro">${x.who||x.sender?`${esc(x.who||'')} <span>${esc(x.sender||'')}</span>`:'任何人'}</div></div>
    <div class="f"><label>主题里有</label><div><input id="au_kw" value="${esc(x.kw||x.example)}" oninput="ruDirty();ruKwPeek(${jsArg(x.sender||'')})"><div class="tipline" id="au_kwp">主题里有这几个字就算这一类</div></div></div>
    ${!x.sg&&x.sender&&['split','forward_to','star','changes'].includes(x.action)?`<div class="f"><label></label><label class="ck auaim"><input type="checkbox" ${x.ai_match!==false?'checked':''} onchange="ruOp({op:'ai_match',id:'${x.id}',on:this.checked},this.checked?'已打开 AI 判断':'已改成只按关键词')">
      <span>关键词没对上时，让 AI 判断${esc(x.who||'这个人')}的邮件是不是这一类（AI 认出来的只写草稿，不自动发出）${D.ai_enabled?'':'（开启 AI 后生效）'}</span></label></div>`:''}
    <div class="f"><label>怎么处理</label><div><select id="au_act" onchange="ruDirty()">${acts.map(([k,l])=>`<option value="${k}" ${k===x.action?'selected':''}>${l}</option>`).join('')}</select><div class="tipline" id="au_tip" ${x.action==='split'?'':'hidden'}>${RU_TIP}</div></div></div>
    <div id="au_tow" style="${x.action==='forward_to'?'':'display:none'}"><div class="f"><label>转发给</label><div oninput="ruDirty()">${rcpHtml('au_to')}</div></div>
      <div class="f"><label>抄送</label><div oninput="ruDirty()">${rcpHtml('au_cc')}</div></div></div>
    ${x.sg?'':`<div class="aubtn"><button class="btn pri" id="au_save" disabled onclick="ruEdit('${x.id}')">保存修改</button><button class="btn ghost" onclick="ruOpenEdit()">取消</button></div>`}
   </div></div>`}
   ${x.topic&&rnLoad(x.id)?`<div class="rnhalf"><span>上次改了一半，还没保存</span><a class="lnk" onclick="rnEdit(${jsArg(x.id)})">接着改</a><a class="lnk" onclick="rnForget(${jsArg(x.id)})">不要了</a></div>`:''}
   ${pend.length?`<div class="ausec autop"><div class="auhh">等你发送<em>${pend.length} 封草稿</em><span class="sp"></span>${D.allow_send?`<button class="btn sm pri" onclick='ruSend(${esc(JSON.stringify(pend.map(d=>d.id)))})'>${ic('send')}一键发送</button>`:`<a class="lnk" onclick="goSet('安全')">开启发送</a>`}</div>
     <div class="auhl">${[...new Set(pend.map(d=>d.mid))].map(mid=>{const ds=pend.filter(d=>d.mid===mid);return `<div class="audm"><a class="lnk" onclick="openWork(${jsArg(mid)},'split')">${esc(cut(ds[0].subject,40))}</a> · <span>${fmtTime(ds[0].mtime)}</span>${ds.length>1?`<span class="sp"></span><button class="btn sm" onclick="offDrop(${esc(JSON.stringify(ds.map(d=>d.id)))},this)">这 ${ds.length} 封都不发了</button>`:''}</div>${autoNote(ds[0].note,mid,h.mails.some(m=>m.id===mid&&m.drafts.some(d=>d.sent)))}${ds.map(d=>draft(d,mid)).join('')}`}).join('')}</div></div>`:''}
   ${h?ruFlow(x,h,pend):wait}
   ${x.topic&&x.learn.length?`<details class="aukn"><summary>AI 照着 ${x.learn.length} 封以前的邮件学的，点开看学到了什么</summary>${knowHtml(x.facts||[],x.found||[],x.learn.map(l=>`<div class="aukl"><span>${esc(l.subject)}</span><small>${esc((l.did||[]).join('；')||'没有处理记录')}</small></div>`).join(''))}</details>`:''}
   ${h?dfRule(h,x):''}
   ${stat}
   ${x.sg?`<div class="aubtn" style="padding:4px 18px 12px"><button class="btn pri" onclick="ruAcceptEdit('${x.sid}')">设为自动</button><button class="btn ghost" onclick="ruOp({op:'ignore',sid:'${x.sid}'})">忽略</button></div>`:''}
   <div class="audtlb">
   <div class="ausec"><div class="auhh">这一类以前的邮件${h?`<em>${h.mails.length}</em>`:''}</div>
   <div class="auhl">${!h?wait:h.mails.length?h.mails.map(m=>`<div class="auh">
      <div class="auh0" onclick="this.parentNode.classList.toggle('open')"><div class="auh1"><span class="auhd">${fmtTime(m.time)}</span><span class="auhs">${esc(m.subject)}</span>${m.ai?'<span class="chip c-auto" title="主题里没有关键词，AI 认出是这一类">AI 认出</span>':m.auto?'<span class="chip c-auto">自动</span>':''}</div>
      <div class="auh2">${m.did?`<span>${esc(m.did)}</span>`:`<span class="mut">没有在 MindDesk 里处理</span>${['split','forward_to'].includes(x.action)?`<a class="lnk" onclick="event.stopPropagation();openWork(${jsArg(m.id)},'split')">${x.action==='split'?'去拆分发送':'去转发'} ›</a>`:''}`}${m.state?`<span class="chip ${m.state==='已发送'?'c-ok':''}">${m.state}</span>`:''}</div></div>
      ${m.note&&m.note.fail&&!m.drafts.length?`<div style="padding:0 0 10px">${autoNote(m.note,m.id)}</div>`:''}
      <div class="auhx">${m.drafts.map(d=>draft(d,m.id)).join('')}<a class="lnk" onclick="openWork(${jsArg(m.id)},${jsArg(m.drafts.some(d=>d.kind==='拆分')?'split':'reply')})">打开这封邮件 →</a></div></div>`).join('')
      :'<div class="auempty" style="padding:20px">'+(x.topic?'从现在起，新来的邮件符合哪种情况会列在这里':'最近还没有这一类的邮件。改一下「主题里有」试试')+'</div>'}</div></div>
   </div>`}
/* 改「主题里有」时实时看最近哪些邮件会算进这一类 */
let RU_KW=0;
function ruKwPeek(sender){clearTimeout(RU_KW);RU_KW=setTimeout(async()=>{const kw=($('#au_kw')||{}).value||'',el=$('#au_kwp');if(!el)return;
  const r=await post('/api/rules',{op:'preview',sender,keyword:kw.trim()});if(!r.ok||!$('#au_kwp'))return;const p=r.result;
  el.innerHTML=p.n?`最近有 <b>${p.n}</b> 封算这一类：${p.mails.slice(0,3).map(m=>`「${esc(m.subject.slice(0,24))}」`).join('')}${p.n>3?' 等':''}`:'<span class="bad">最近没有符合的邮件，换几个字试试</span>'},400)}
/* 跟 AI 说一句话改这条：先列出要改哪些，你点「应用」才生效 */
async function ruAiEdit(id){const t=($('#au_ai')||{}).value.trim(),b=$('#au_aib'),out=$('#au_air');if(!t)return toast('说一句要怎么改');
  b.disabled=true;b.textContent='AI 在想…';const r=await post('/api/rules',{op:'ai_edit',id,text:t});b.disabled=false;b.textContent='让 AI 改';
  if(!r.ok)return toast(r.error,6000);const x=r.result;if(!x.changes.length)return void(out.innerHTML=`<div class="auai-r"><div class="bad">${esc(x.unsure)}</div></div>`);
  const a=await post('/api/rules',{op:'apply',id,changes:x.apply||{}});if(!a.ok)return toast(a.error,6000);const nid=a.result.id;
  RU.sel=nid;RU.edOn=false;RU.hist={};await rulesDraw(a.rules);if((x.apply||{}).send!=null)return ruSendSet(x.apply.send);if(a.result.send_off)return ruSaved(a);
  toastBack('已改好：'+x.changes.join('；').slice(0,90)+(x.unsure?`。${x.unsure}`:''),()=>ruUndo(a.result.undo,nid),12000)}
async function ruUndo(undo,id){const r=await post('/api/rules',{op:'restore',undo,id});if(!r.ok)return toast(r.error,5000);RU.sel=r.result.id;RU.hist={};RU.rt=null;rulesDraw(r.rules);toast('已撤销')}
/* 点「编辑」：就在标题下面展开，再点收起。没存的改动不保留 */
function ruOpenEdit(){const x=ruCur();if(!x)return;if(x.topic)return rnEdit(x.id);RU.edOn=!RU.edOn;RU.ed=null;ruPaint();
  if(RU.edOn){const k=$('#au_ai')||$('#au_kw');if(k)k.focus({preventScroll:true})}}
async function ruLoadHist(force){const x=ruCur();if(!x||(RU.hist[x.id]&&!force))return;const id=x.id;
  const r=await post('/api/rules',x.sg?{op:'history',sender:x.sender,keyword:x.kw||x.key,action:x.action,to:x.to||[]}:{op:'history',id});RU.hist[id]=r.ok?r.result:{mails:[],pending:[],stats:null};
  if(RU.sel===id&&$('#auDtl')){const ed=$('#auDtl .auedit'),open=ed&&!ed.hidden,had=['au_ai','au_kw','au_act'].map(k=>[k,($('#'+k)||{}).value]),dirty=$('#au_save')&&!$('#au_save').disabled;ruPaint();
    if(open&&$('#auDtl .auedit')){had.forEach(([k,v])=>{const e=$('#'+k);if(e&&v!=null)e.value=v});if(dirty)ruDirty()}}}
async function ruPeek(a){const el=a.closest('.aud').querySelector('.audb');if(!el.hidden){el.hidden=true;a.textContent='预览正文';return}
  el.hidden=false;a.textContent='收起';el.textContent='正在读取……';const r=await post('/api/box/draft_text',{id:a.closest('.aud').dataset.d});r.ok&&r.result.body?el.innerHTML=rtHtml(r.result.body):el.textContent=r.ok?'（正文是空的）':'读不到：'+r.error}
/* 不发了：点了就生效，过十几秒（留着撤销）才真的从草稿箱删掉，进邮箱的「已删除邮件」 */
const OFF_WAIT=12000;
const offRedraw=async()=>{await load();if(view==='rules')await ruLoadHist(true)};
const whyList=o=>Object.entries(o||{}).map(([k,w])=>`${k}：${w}`).join('；');
const offHtml=(d,cls)=>d.erased?'<span class="offwhy">草稿已删，在「已删除邮件」里能找回</span>':`${d.why?`<span class="offwhy">还没删掉：${esc(d.why)}，会自动再试</span>`:''}<button type="button" class="${cls}" onclick="offBack([${jsArg(d.id)}])">恢复</button>`;
async function offPost(ids,back,check){const r=await post('/api/draft/drop',{ids,back:!!back,check:!!check});if(r.ok)return r.result;toast(r.error==='not found'?'MindDesk 有更新，重启后才能用':r.error,7000);return null}
function offMark(ids,o){if(FP&&FP.done){FP.done.forEach(x=>{if(ids.includes(x.id))Object.assign(x,o)});if(view==='work')renderForwardDone()}}
async function offDrop(ids,b){if(b){if(b.dataset.busy)return;b.dataset.busy=b.textContent;b.textContent='正在取消…'}const x=await offPost(ids);if(!x){if(b){b.textContent=b.dataset.busy;delete b.dataset.busy}return}
  bxGone(x.off);offMark(x.off,{off:true});await offRedraw();const sent=x.sent.length?`${x.sent.join('、')}已经发出，来不及取消。`:'';if(!x.off.length)return toast(sent,7000);
  toastBack(`${sent}${x.off.length} 封不发了${x.todo?'，待办也标为完成':''}，草稿会从草稿箱删掉`,()=>offBack(x.off),OFF_WAIT);offCheck(x.off,offRedraw)}
/* 真的删掉了没有：删掉了页面跟着变，没删成说清楚原因 */
function offCheck(ids,then,n=0){setTimeout(async()=>{const x=await offPost(ids,false,true);if(!x)return;const wait=Object.values(x).some(w=>!w);if(wait&&n<5)return offCheck(ids,then,n+1);
  const why=[...new Set(Object.values(x).filter(Boolean))];offMark(ids.filter(i=>!(i in x)),{erased:true});ids.forEach(i=>x[i]&&offMark([i],{why:x[i]}));if(then)await then();
  if(why.length)toast(`有 ${Object.keys(x).length} 封草稿还没从草稿箱删掉：${why.join('；')}。MindDesk 会自动再试`,9000)},n?4000:18000)}
async function offBack(ids){const x=await offPost(ids,true);if(!x)return;offMark(x.back,{off:false});await offRedraw();if(MBOX==='drafts'&&view==='work'&&!WB.mid)mbox('drafts',true);const bad=whyList(x.left);toast((x.back.length?`已恢复 ${x.back.length} 封，等你发送${x.todo?'，待办也重新打开了':''}`:'没有恢复')+(bad?`。${bad}`:''),bad?9000:3500)}
async function ruSend(ids){await loadDir();const ok=await sendDrafts(ids);if(ok)await ruLoadHist(true)}
function ruDirty(){const a=$('#au_act');if(a)$('#au_tip').hidden=a.value!=='split';if(a)$('#au_tow').style.display=a.value==='forward_to'?'':'none';const b=$('#au_save');if(b)b.disabled=false}
async function ruEdit(id){const x=ruCur(),action=$('#au_act').value,keyword=$('#au_kw').value.trim(),fw=action==='forward_to';if(fw&&!rcpDone('au_to','au_cc'))return;
  const {to,cc}=RU.ed,b=$('#au_save'),same=action===x.action&&keyword===(x.kw||x.example);
  b.disabled=true;const r=await post('/api/rules',{op:'edit',id,keyword,action,to,cc,keep:x.send&&same&&fw?{to,cc:cc.filter(e=>!to.includes(e))}:undefined});if(!r.ok){b.disabled=false;return toast(r.error,5000)}
  RU.sel=r.result.id;RU.edOn=false;RU.hist={};rulesDraw(r.rules);ruSaved(r)}
async function ruAcceptEdit(sid){if($('#au_act').value==='forward_to'&&!rcpDone('au_to','au_cc'))return;const {to,cc}=RU.ed,x=ruCur();
  const r=await post('/api/rules',{op:'add',action:$('#au_act').value,sender:x.sender,keyword:$('#au_kw').value.trim(),to:to.length?to:x.to,cc});if(!r.ok)return toast(r.error,5000);
  toast('已设好，以后自动处理');RU.edOn=false;RU.sel=r.result.id;RU.hist={};rulesDraw(r.rules)}
async function ruOp(b,ok){const r=await post('/api/rules',b);if(!r.ok){toast(r.error,5000);return null}if(ok)toast(ok);if(b.op==='update'&&b.delete)RU.sel=null;rulesDraw(r.rules);return r}
/* 直接发出：点一次、核对过收件人就开通；两个总开关没开的，在同一个确认框里说清楚、一起打开 */
const ruTo=x=>x.action==='forward_to'?((x.to||[]).length?[{name:'',to_e:x.to,cc_e:x.cc||[]}]:[]):(((RU.hist[x.id]||{}).plan||{}).groups||[]).filter(g=>!g.off&&(g.to_e||[]).length&&(!g.do||['forward','split','each'].includes(g.do)));
const ruSame=(x,g)=>{const k=(x.send_to||{})[g.key||g.name],n=a=>[...new Set((a||[]).map(e=>String(e).trim().toLowerCase()))].sort().join();return !!k&&n(k.to)===n(g.to_e)&&n(k.cc)===n(g.cc_e)};
/* 真正打开、关掉了，开关才跟着变：先拨回原样，成功后整页重画 */
async function ruSendOn(el){const x=ruCur();if(!x)return;const on=el.checked;el.checked=!!x.send;
  if(!on)return ruOp({op:'send',id:x.id,on:false},'已关闭，以后先放进草稿箱');
  /* 收件人就列在上面的表里，点一下直接生效，不再弹窗；只有两个总开关还没开过时说明一次 */
  if(await ruAllow())await ruSendGo(x)}
async function ruAllow(){if(D.allow_send&&D.auto_send)return true;
  if(!await uiConfirm('第一次用，要先允许 MindDesk 自动发邮件。以后打开别的自动化不再问。\n\n· 按这一页列出的收件人发，发出后收不回来\n· 有疑问的不发，留着等你看\n· 想全部停掉：设置 → 安全',{title:'允许自动发送？',ok:'允许并打开'}))return false;
  for(const [need,p,b] of [[!D.allow_send,'/api/safety',{on:false}],[!D.auto_send,'/api/auto_send',{on:true}]])if(need){const r=await post(p,b);if(!r.ok){toast(r.error==='not found'?'MindDesk 有更新，重启后才能用':'没有打开：'+r.error,5000);return false}}CFG=null;await load();return true}
/* 在别处说了要不要自动发送（表单里选的、跟 AI 说的）：等收件人读好，再照着开或关 */
async function ruSendSet(on){let x=ruCur();if(!x)return;if(!on)return x.send?ruOp({op:'send',id:x.id,on:false},'已关闭，以后先放进草稿箱'):0;
  if(!await ruAllow())return toast('没有打开自动发送，先放草稿箱');await ruLoadHist(true);x=ruCur();if(x)await ruSendGo(x)}
async function ruSendGo(x){const seen={};ruTo(x).forEach(g=>seen[g.key||g.name]={to:g.to_e,cc:g.cc_e||[]});const r=await ruOp({op:'send',id:x.id,on:true,seen});
  if(r)toastBack('自动发送已打开，下一封开始直接发出',()=>ruOp({op:'send',id:x.id,on:false},'已关闭，以后先放进草稿箱'));else if(view==='rules')rulesDraw();
  if(!D.auto_send)await load()}
async function ruDel(id){const x=RU.items.find(r=>r.id===id);if(!x)return;const r=await ruOp({op:'update',id,delete:true});if(r)toastBack(`已删除「${(x.kw||x.example||'').slice(0,20)}」`,()=>ruUndo(r.result.undo,id),12000)}
/* ---------- 新建在最上面，修改就在右边详情里展开。说一句话、或者挑几封以前的邮件，AI 整理成「什么情况 → 给谁、怎么处理」，拿以前的邮件试过再保存 ----------
   写的每个字都随手存在本机：关页面、切走、保存失败都不会丢，存好了或点「清空」才没有。修改某一条时单独存一份，不影响正在写的新的。 */
const RN_DO=[['split','把表拆开，各人只收自己那份'],['each','整封转给讲到的那个分组'],['forward','整封转给指定的人'],['reply','给发件人写回复'],['star','加进待办，标为重点'],['todo','加进待办'],['fyi','不提醒'],['low','归到低优先级']];
const rnBlank=()=>({text:'',learn:[],form:null,ai:null,edit:''});
let RN=null,RN_PAST=null;
const rnKey=id=>'ruDraft'+(id?':'+id:'');
function rnLoad(id){try{const x=JSON.parse(localStorage.getItem(rnKey(id))||'null');if(x&&typeof x.text==='string')return rnNorm({...rnBlank(),...x,found:rnFound(x.found),edit:id||''})}catch(e){}return null}
const rnSnap=()=>JSON.stringify([RN.text.trim(),RN.learn.map(x=>x.id),RN.form]);
const rnDirty=()=>RN.edit?rnSnap()!==RN.orig:!!(RN.text||RN.form||RN.learn.length);
function rnKeep(){try{const k=rnKey(RN.edit);rnDirty()?localStorage.setItem(k,JSON.stringify(RN)):localStorage.removeItem(k)}catch(e){}
  const t=$('#rn_saved');if(t)t.textContent=rnDirty()?'写的内容会一直留着':''}
function rnDrop(){try{localStorage.removeItem(rnKey(RN.edit))}catch(e){}}
/* groups：拆给哪些分组。null 是全部（以后新加的也算），[] 是一个都没选 */
const rnCase=(c={})=>({name:'',when:'',do:'forward',...c,from:c.from?[].concat(c.from):[],to:c.to||[],cc:c.cc||[],ask:c.ask||'',also:c.also||[],groups:c.groups&&c.groups.length?c.groups:null});
/* 老的写法：一种情况都没列，只写了管哪类事，就是讲到哪个分组给哪个。换成看得见、能改的一种情况 */
function rnNorm(n){const f=n.form;if(f&&f.mode==='cases'&&!f.cases.length&&!f.none){f.cases=[rnCase({name:f.about||'按分组转发',when:f.about?`讲${f.about}的`:'',do:'each'})];f.about=''}return n}
const rnForm=(o={})=>({mode:'cases',about:'',cases:[],s:[],k:'',a:'split',to:[],cc:[],quote:false,tpl:'',send:false,...o});
function rnDraw(){if(!RN)RN=rnLoad('')||rnBlank();const top=$('#ruTop');if(!top)return;const n=RN,ai=D.ai_enabled,ed=n.edit&&RU&&RU.items.find(x=>x.id===n.edit);let el=top;if(!n.edit&&RG.open&&RG.items)return rgCard(top);
  if(n.edit){top.innerHTML=`<button type="button" class="panel rnslim" onclick="rnNew()">${ic('plus')}<b>新建自动化</b><span>说一句话，或者挑几封以前的邮件让 AI 照着学</span></button>`;el=$('#ruEd');if(!el)return}
  el.innerHTML=`<div class="${n.edit?'':'panel '}runew"><div class="rnh">${ic(n.edit?'pen':'spark')}<b>${n.edit?`修改：${esc(ed?ed.example:'')}`:'让 AI 替你自动处理邮件'}</b>${n.edit?'':rgSeg()}<span class="sp"></span><small id="rn_saved"></small>
      ${n.edit?`<a class="lnk" onclick="rnQuit()">取消</a>`:n.form||n.text||n.learn.length?`<a class="lnk" onclick="rnClear()">清空</a>`:''}</div>
    ${ai?`<textarea id="rn_t" rows="3" maxlength="2000" aria-label="跟 AI 说想怎么自动处理" placeholder="${n.edit?'说一句要怎么改，比如：报价的再抄送李工，其他地区的不用管了':'想到什么说什么。比如：小王发来的，讲报价的转给李工，讲到别的部门就转给那个部门的人；财务发来的都给老张'}" oninput="RN.text=this.value;rnKeep();rnAir()" onkeydown="if((event.metaKey||event.ctrlKey)&&event.key==='Enter')rnAi()">${esc(n.text)}</textarea>
      ${n.learn.length?`<div class="rnl"><span>照着这 ${n.learn.length} 封学</span>${n.learn.map((x,i)=>`<span class="rnx" title="${esc(x.did.join('；'))}">${esc(x.subject.slice(0,22))}<button onclick="rnUnlearn(${i})" aria-label="去掉这封">×</button></span>`).join('')}</div><div id="rn_know"></div><div id="rn_like"></div>`:''}
      <div class="rnb"><button class="btn sm ${RN_PAST?'on':''}" onclick="rnPast()">${ic('search')}找以前的邮件让它学</button>${n.form?'':`<a class="lnk" onclick="rnSelf()">自己填</a>`}<span class="sp"></span><button class="btn pri" id="rn_go" onclick="rnAi()">${ic('spark')}${n.edit||n.form?'让 AI 改':'让 AI 整理'}</button></div>`
      :`<div class="rnoff">开启 AI 后，说一句话就能设好，它还会参考你以前怎么处理。<a class="lnk" onclick="goSet('大模型')">去开启</a>${n.form?'':`<a class="lnk" onclick="rnSelf()">自己填</a>`}</div>`}
    <div id="rn_past"></div><div id="rn_air"></div><div id="rn_try"></div><div id="rn_form"></div></div>`;rnKeep();if(!n.learn.length)RN_LIKE=null;else if(!RN_LIKE||RN_LIKE.of!==n.edit)rnLike();else rnLikeDraw();rnPastDraw();rnAir();rnFormDraw();rnKnow()}
/* 从挑的几封里看出了什么：数得出来的马上列，讲什么、习惯怎么写这些等 AI 整理完补上 */
/* 每条都写明是几封里的几封，鼠标停上去能看到原话；不对的点 × 去掉（del 是去掉的函数名） */
const knowFrom=f=>!f.n?'没有核对过出处':f.n>=f.of?f.of>1?`${f.kind==='do'?'你处理过的 ':''}${f.of} 封都有`:`来自「${f.subject}」`:f.n===1?`只有 1 封：「${f.subject}」`:`${f.of} 封里有 ${f.n} 封`;
const knowHtml=(facts,found,tail='',del='')=>facts.length||found.length?`<div class="rnkn"><b>${ic('spark')}从这些邮件里学到的</b><ul>${facts.map(t=>`<li>${esc(t)}</li>`).join('')}${found.map((f,i)=>`<li class="ai"><i>AI</i>${esc(f.text)}<small title="${f.quote?esc('原话：'+f.quote):''}">${esc(knowFrom(f))}</small>${del?`<button type="button" onclick="${del}(${i})" aria-label="不对，去掉这条" title="不对，去掉这条">×</button>`:''}</li>`).join('')}</ul>${found.length?'<small class="rnkn0">这些是给你核对 AI 看懂没有的，不会写进邮件；真正照着做的是下面的设置</small>':''}${tail}</div>`:'';
function rnUnfind(i){const n=RN,old=[...n.found];n.found.splice(i,1);n.foundOf=n.learn.map(x=>x.id).join();rnKeep();rnKnow();toastBack('已去掉这条',()=>{if(RN!==n)return;n.found=old;rnKeep();rnKnow()})}
let RN_KN={k:'',facts:[]};
async function rnKnow(){const el=$('#rn_know');if(!el||!RN)return;const n=RN,k=n.learn.map(x=>x.id).join(),draw=()=>{const e=$('#rn_know');if(e&&RN===n)e.innerHTML=knowHtml(RN_KN.k===k?RN_KN.facts:[],n.foundOf===undefined||n.foundOf===k?n.found||[]:[],D.ai_enabled&&!(n.found||[]).length?`<small>${n.form?'点「让 AI 改」':'点「让 AI 整理」'}，AI 会看内容，再补上讲的是什么、你习惯怎么处理</small>`:'','rnUnfind')};
  draw();if(RN_KN.k===k)return;const r=await post('/api/rules',{op:'facts',ids:n.learn.map(x=>x.id)});if(!r.ok)return;RN_KN={k,facts:r.result};if(RN===n&&n.learn.map(x=>x.id).join()===k)draw()}
async function rnClear(){const old=JSON.stringify(RN);rnDrop();RN=rnBlank();rnDraw();toastBack('已清空',()=>{RN=JSON.parse(old);rnKeep();rnDraw()})}
/* 换成写新的那一份；正在改的那条如果改了一半，会留着，回到那条能接着改 */
function rnBack(){RN=rnLoad('')||rnBlank();RN_PAST=RN_LIKE=null;ruPaint();rnDraw()}
function rnNew(){rnBack();$('#ruTop').scrollIntoView({block:'start'});const t=$('#rn_t');if(t)t.focus({preventScroll:true})}
function rnQuit(){const old=rnDirty()&&JSON.stringify(RN),id=RN.edit;rnDrop();rnBack();if(old)toastBack('没有保存，还是原来的样子',()=>{if(view!=='rules'||!RU.items.some(x=>x.id===id))return;RN=JSON.parse(old);RU.sel=id;rnKeep();rulesDraw(RU)})}
function rnForget(id){try{localStorage.removeItem(rnKey(id))}catch(e){}ruPaint()}
/* 对话框里说了「以后这类都自动转给谁」：原话和这封邮件带到新建自动化，AI 马上整理好，看过再保存 */
const ruleBtn=(h,mid)=>h.rule?`<div class="acts2"><button class="btn sm pri" onclick="rnFromChat(${jsArg(h.rule)},${jsArg(String(mid||''))})">${ic('zap')}设成自动化</button></div>`:'';
async function rnFromChat(text,mid){const r=mid?await post('/api/rules',{op:'past_one',id:mid}):null,was=RN&&!RN.edit?RN:rnLoad(''),old=was&&(was.text||was.form||was.learn.length)&&was.text!==text?JSON.stringify(was):'';
  RN={...rnBlank(),text};RN_PAST=RN_LIKE=null;RG.open=false;if(RU)ruPaint();if(r&&r.ok)rnTake([r.result]);rnKeep();const el=$('#ruTop');if(el)el.innerHTML='';go('rules');rnDraw();const n=RN;
  if(old)toastBack('原来没写完的那条先换下来了',()=>{if(RN!==n)return;RN=JSON.parse(old);rnKeep();rnDraw()});
  for(let i=0;i<100&&!RU;i++)await new Promise(z=>setTimeout(z,100));if(RN===n&&D.ai_enabled&&$('#rn_go'))rnAi()}
/* 从一封邮件过来：这件事以后都这样处理 */
async function rnFromMail(mid){const r=await post('/api/rules',{op:'past_one',id:mid});if(!r.ok)return toast(r.error,5000);const x=r.result;if(!RN||RN.edit){RN=rnLoad('')||rnBlank();if(RU)ruPaint()}RN_PAST=null;RN_LIKE=null;
  if(!RN.learn.some(y=>y.id===x.id))rnTake([x]);rnKeep();const el=$('#ruTop');if(el)el.innerHTML='';go('rules');rnDraw()}      // 这一页之前打开过的话，要重新画一遍才看得到刚加的例子
function rnSelf(){RN.form=rnForm({cases:[rnCase()]});rnDraw()}
function rnEdit(id){const x=RU.items.find(r=>r.id===id);if(!x)return;
  const base=rnNorm({...rnBlank(),edit:id,learn:x.learn||[],found:[...(x.found||[])],...((x.found||[]).some(f=>f.n)?{foundOf:(x.learn||[]).map(l=>l.id).join()}:{}),form:rnForm({about:x.about,quote:x.quote,tpl:x.tpl,send:!!x.send,cases:x.cases.map(c=>rnCase(c))})});RN=base;const orig=rnSnap();RN={...(rnLoad(id)||base),orig};
  RN_PAST=RN_LIKE=null;RU.sel=id;ruPaint();rnDraw();const t=$('#rn_t');if(t)t.focus({preventScroll:true});const d=$('#auDtl');if(d&&d.getBoundingClientRect().top<0)d.scrollIntoView({block:'start'})}
/* 搜以前的邮件：内容是什么、当时怎么处理的，点「拿来学」就作为例子 */
function rnPast(){RN_PAST=RN_PAST?null:{q:'',list:null,open:{}};rnDraw();if(RN_PAST){const i=$('#rn_q');if(i)i.focus();rnFind()}}
let RN_T=0;
function rnPastDraw(){const el=$('#rn_past');if(!el)return;if(!RN_PAST){el.innerHTML='';return}
  if(!$('#rn_q'))el.innerHTML=`<div class="rnp"><input id="rn_q" value="${esc(RN_PAST.q)}" aria-label="搜以前的邮件" placeholder="搜主题、内容、谁发来的、发给了谁" oninput="RN_PAST.q=this.value;clearTimeout(RN_T);RN_T=setTimeout(rnFind,300)"><div class="rnpt">一件事一行：收到的那封，和你后来怎么处理的。可以多选</div><div class="rnpl" id="rn_pl"></div></div>`;
  const l=RN_PAST.list,has=id=>RN.learn.some(x=>x.id===id);
  $('#rn_pl').innerHTML=!l?'<div class="wbwait"><div class="spinner sm"></div></div>':!l.length?'<div class="auempty" style="padding:16px">'+(RN_PAST.q.trim()?'没找到，换个词试试':'搜一下，找出想让它学的邮件')+'</div>':l.map((x,i)=>`<div class="rnpi"><div class="rnp1" onclick="rnOpen(${i})"><div class="rnps"><b>${esc(x.subject)}</b><span>${x.mine?'<i class="rnme">我主动发的</i>':esc(x.sender)} · ${fmtTime(x.time)}</span></div>
      <div class="rnpd ${x.did.length?'':'mut'}">${x.did.length?esc(x.did.join('；')):'没有处理记录，学它讲的是什么，怎么处理听你的'}</div></div><button class="btn sm ${has(x.id)?'':'pri'}" onclick="rnLearn(${i})">${has(x.id)?'已选':'拿来学'}</button>
      ${RN_PAST.open[x.id]?`<div class="rnpb">${esc(RN_PAST.open[x.id])}</div>`:''}</div>`).join('')}
async function rnFind(){if(!RN_PAST)return;const {q}=RN_PAST;const r=await post('/api/rules',{op:'past',q});if(!RN_PAST||RN_PAST.q!==q)return;if(!r.ok){RN_PAST.list=[];rnPastDraw();return toast(r.error,5000)}RN_PAST.list=r.result;rnPastDraw()}
async function rnOpen(i){const x=RN_PAST.list[i],o=RN_PAST.open;if(!x)return;if(o[x.id]){delete o[x.id];return rnPastDraw()}o[x.id]='正在读取……';rnPastDraw();
  const r=await post('/api/rules',{op:'past_one',id:x.id});if(!RN_PAST)return;if(r.ok&&r.result.did.length)x.did=r.result.did;o[x.id]=r.ok?(r.result.body.trim()||r.result.gist||'（正文是空的）')+(r.result.files.length?'\n\n附件：'+r.result.files.join('、'):'')+r.result.sent.map(s=>'\n\n── 你为这封发给 '+(s.to.map(e=>nameOf(e)||e).join('、')||'（没读到收件人）')+'：\n'+s.body.trim()).join(''):'读不到：'+r.error;rnPastDraw()}
function rnLearn(i){const x=RN_PAST.list[i],at=RN.learn.findIndex(y=>y.id===x.id);if(at>=0)RN.learn.splice(at,1);else if(!rnTake([x]))return;
  const t=$('#rn_pl').scrollTop;rnDraw();$('#rn_pl').scrollTop=t;rnLike()}
/* 以前存在本机的草稿里，学到的只有一句话 */
const rnFound=l=>(l||[]).map(f=>typeof f==='string'?{text:f}:f).filter(f=>f&&f.text&&!/署名|签名|落款|联系方式/.test(f.text));
const RN_MOST=12;
function rnTake(l){const room=RN_MOST-RN.learn.length;if(room<1){toast(`最多挑 ${RN_MOST} 封`);return 0}l=l.filter(x=>!RN.learn.some(y=>y.id===x.id)).slice(0,room);RN.learn.push(...l.map(x=>({id:x.id,subject:x.subject,sender:x.sender,did:x.did})));return l.length}
function rnUnlearn(i){RN.learn.splice(i,1);rnDraw();rnLike()}
/* AI 的话只对应它看到的那段文字和那几封例子：改过之后就不再显示，免得拿旧的提醒吓人 */
const rnSaid=()=>JSON.stringify([RN.text.trim(),RN.learn.map(x=>x.id).sort()]);
const rnStale=()=>!!RN.ai&&RN.ai.of!==rnSaid()&&!!(RN.ai.of||RN.ai.say);
/* 挑了一封，自动找出以前同一类事的其他几封：默认都勾上，去掉不是的，一次加进来 */
let RN_LIKE=null;
async function rnLike(){const ids=RN.learn.map(x=>x.id),k=ids.join();if(!ids.length){RN_LIKE=null;return}if(RN_LIKE&&RN_LIKE.of!==RN.edit)RN_LIKE=null;const r=await post('/api/rules',{op:'alike',ids});if(!RN||RN.learn.map(x=>x.id).join()!==k)return;
  const off=new Set(RN_LIKE?RN_LIKE.list.filter(x=>!x.on).map(x=>x.id):[]);RN_LIKE={list:r.ok?r.result.map(x=>({...x,on:!off.has(x.id)})):[],more:RN_LIKE&&RN_LIKE.more,of:RN.edit};rnLikeDraw()}
function rnLikeDraw(){const el=$('#rn_like');if(!el)return;const l=RN_LIKE?RN_LIKE.list.filter(x=>!RN.learn.some(y=>y.id===x.id)):[];if(!l.length){el.innerHTML='';return}
  const n=l.filter(x=>x.on).length,room=RN_MOST-RN.learn.length,few=RN_LIKE.more?l:l.slice(0,5);
  el.innerHTML=`<div class="rnk"><div class="rnkh"><b>以前还有 ${l.length} 封像是同一类事</b><span class="sp"></span><button class="btn sm pri" ${n&&room>0?'':'disabled'} onclick="rnLikeAll()">一起学${n?`这 ${Math.min(n,room)} 封`:''}</button></div>
    ${few.map(x=>`<label class="rnki"><input type="checkbox" ${x.on?'checked':''} onchange="RN_LIKE.list.find(y=>y.id===${jsArg(x.id)}).on=this.checked;rnLikeDraw()"><span class="rnkt"><b>${esc(x.subject)}</b><small>${x.mine?'我主动发的':esc(x.sender)} · ${fmtTime(x.time)} · ${esc(x.why)}</small></span><span class="rnkd" title="${esc(x.did.join('；'))}">${esc(x.did.join('；'))}</span></label>`).join('')}
    ${l.length>few.length?`<a class="lnk rnkm" onclick="RN_LIKE.more=1;rnLikeDraw()">再看 ${l.length-few.length} 封</a>`:''}</div>`}
function rnLikeAll(){rnTake(RN_LIKE.list.filter(x=>x.on));rnDraw();rnLike()}
const rnOut=()=>{const f=RN.form;return f.cases.filter(c=>c.name.trim()||c.when.trim()||c.from.length||c.to.length).map((c,i)=>({name:c.name.trim()||c.when.trim().slice(0,12)||`情况 ${i+1}`,when:c.when.trim(),from:c.from[0]||'',do:c.do,...(rnBy(c)?{groups:c.groups||[]}:{to:c.to,cc:c.cc}),...(rnWr(c)?{ask:c.ask.trim(),also:c.also.filter(k=>k!==c.do)}:{}),off:c.off}))};
/* 要写邮件的几种做法 */
const rnWr=c=>['split','each','forward','reply'].includes(c.do);
const rnBy=c=>c.do==='split'||c.do==='each';
/* 点选拆给哪些分组 */
function rnG(i,n){const c=RN.form.cases[i],all=(RU.groups||[]).map(g=>g.name),l=c.groups||all;const next=l.includes(n)?l.filter(x=>x!==n):all.filter(x=>x===n||l.includes(x));rnC(i,'groups',next.length===all.length?null:next);rnFormDraw()}
function rnGAll(i,on){rnC(i,'groups',on?null:[]);rnFormDraw()}
const rnGHtml=(c,i)=>{const gs=(RU&&RU.groups)||[],on=g=>!c.groups||c.groups.includes(g.name);
  return gs.length?`<div class="rngs">${gs.map(g=>`<button type="button" class="rng ${on(g)?'on':''} ${g.to.length?'':'no'}" aria-pressed="${on(g)}" onclick="rnG(${i},${jsArg(g.name)})"><b>${esc(g.name)}</b><small>${g.to.length?esc(g.to.map(e=>nameOf(e)||e).slice(0,3).join('、'))+(g.to.length>3?` 等 ${g.to.length} 人`:''):'还没有人'}</small></button>`).join('')}</div>
    <div class="tipline">${c.groups&&!c.groups.length?'<span class="bad">至少选一个</span> · ':''}<a class="lnk" onclick="rnGAll(${i},${!!c.groups})">${c.groups?'全选':'全不选'}</a>${c.do==='split'?'　按附件里的表拆；没有表可拆的，会提醒你自己处理':'　讲到哪个，就转给哪个'}</div>`
   :`<div class="tipline"><span class="bad">联系人里还没有分组</span>，先<a class="lnk" onclick="go('contacts')">去建分组</a></div>`};
async function rnAi(fresh){const n=RN;if(!n.text.trim()&&!n.learn.length)return $('#rn_t').focus();const b=$('#rn_go'),h=b.innerHTML;b.disabled=true;
  $('#rn_air').innerHTML='<div class="auai-r"><div><span class="spinner sm"></span>AI 正在看你的联系人，和你以前怎么处理的…</div></div>';
  const of=rnSaid(),f=fresh?null:n.form,was=n.form?JSON.stringify(n):'',before=!n.edit&&n.ai&&(n.ai.text||n.ai.say)||'',base=f?(f.mode==='cases'?{by:'cases',about:f.about,cases:rnOut(),with_original:f.quote}:{by:'subject',sender:f.s[0]||'',keyword:f.k,action:f.a,to:f.to,cc:f.cc,with_original:f.quote}):null;
  const r=await post('/api/rules',{op:'ai',text:n.text,learn:n.learn.map(x=>x.id),base,before,timed:!!RG.items&&!n.edit&&!n.form});if($('#rn_go')){$('#rn_go').disabled=false}
  if(RN===n&&r.ok&&r.result.timed){RF={...rgBlank(),text:n.text};RG.open=true;RN=rnBlank();rnKeep();rgKeep();rnDraw();return rgAi()}      // 说的是到点写一封，不是收到邮件怎么处理
  if(RN!==n)return;if(!r.ok){n.ai={...(before?{text:before}:{}),err:r.error,of};rnKeep();return rnAir()}
  if(r.result.only_send!=null){const on=r.result.only_send,had=!!n.form.send;n.form.send=on;n.ai={of,text:n.text.trim(),say:on?'写好以后自动发送':'写好以后先放草稿箱',missing:[],found:[],diff:had===on?[]:[rnSendT(on)],topic:true};rnKeep();rnDraw();const s=$('#rn_send');if(s)s.scrollIntoView({block:'center'});return}
  const x=r.result;n.ai={of,text:n.text.trim(),say:x.say,unsure:x.unsure,missing:x.missing,n:x.n,example:x.example,topic:x.topic,learned:x.learned,found:x.found||[],diff:[]};const ks=n.learn.map(x=>x.id).join();if(n.learn.length&&n.ai.found.length&&n.foundOf!==ks){n.found=n.ai.found;n.foundOf=ks}      // 例子没变就不换：你去掉过的不会又冒出来
  const send=x.send==null?!!(f&&f.send):x.send;n.form=x.topic?rnForm({send,none:!x.only.length,about:x.about,cases:x.only.map(c=>rnCase(c)),quote:x.quote,tpl:x.tpl||(f?f.tpl:'')}):rnForm({send,mode:'subject',s:x.sender?[x.sender]:[],k:x.keyword,a:x.action,to:x.to,cc:x.cc,quote:x.quote,tpl:x.tpl||(f?f.tpl:'')});n.ai.diff=was?rnDiff(JSON.parse(was).form,n.form):[];rnDraw();if(x.topic&&!n.ai.missing.length)rnTry(true);
  if(was)toastBack('已更新下面的内容',()=>{if(RN!==n)return;RN={...JSON.parse(was),text:n.text,learn:n.learn};rnKeep();rnDraw()})}
const rnSendT=on=>`写好以后：改成${on?'自动发送':'先放草稿箱'}`;
/* AI 改完以后，和改之前比一比：哪一处变了，一条一句。没让它改的地方变了，一眼就看得到 */
function rnDiff(a,b){if(!a||a.mode!==b.mode||a.mode!=='cases')return [];const out=[],nm=l=>l.map(e=>nameOf(e)||e).join('、'),all=((RU&&RU.groups)||[]).map(g=>g.name),lab=k=>(RN_DO.find(d=>d[0]===k)||['',k])[1];
  const two=(t,x,y)=>{const p=y.filter(e=>!x.includes(e)),m=x.filter(e=>!y.includes(e));if(p.length)out.push(`${t}加了${nm(p)}`);if(m.length)out.push(`${t}去掉了${nm(m)}`)};
  const left=[...a.cases];b.cases.forEach((c,i)=>{let j=left.findIndex(o=>o.name===c.name);if(j<0&&a.cases.length===b.cases.length)j=left.indexOf(a.cases[i]);if(j<0){out.push(`新加了「${c.name}」`);return}const o=left.splice(j,1)[0],t=b.cases.length>1?`「${c.name}」`:'';
    if(o.when!==c.when)out.push(`${t}什么邮件：改成「${c.when||'不限'}」`);two(`${t}谁发来的`,o.from,c.from);if(o.do!==c.do)out.push(`${t}怎么处理：改成「${lab(c.do)}」`);
    if(rnBy(c))two(`${t}${c.do==='split'?'拆给':'转给'}`,rnBy(o)?o.groups||all:c.groups||all,c.groups||all);if(c.do==='forward'){two(`${t}收件人`,o.to,c.to);two(`${t}抄送`,o.cc,c.cc)}
    if(rnWr(c)&&(o.ask||'')!==c.ask)out.push(c.ask?`${t}特殊要求：改成「${c.ask}」`:`${t}去掉了特殊要求`);['star','reply'].forEach(k=>{const w={star:'标为重点',reply:'给发件人写回复'}[k];if(c.also.includes(k)&&!(o.also||[]).includes(k))out.push(`${t}同时${w}`);if(!c.also.includes(k)&&(o.also||[]).includes(k))out.push(`${t}不再${w}`)})});
  left.forEach(o=>out.push(`去掉了「${o.name}」`));if((a.tpl||'')!==(b.tpl||'')&&b.tpl===TPL_ORIG)out.push('邮件写什么：只放原文');else if(!!a.quote!==!!b.quote)out.push(b.quote?'带上原邮件':'不带原邮件');if(!!a.send!==!!b.send)out.push(rnSendT(b.send));return out}
/* AI 的理解，和它认不出的人：点一下就补好，不用重写 */
function rnAir(){const el=$('#rn_air'),a=RN.ai;if(!el)return;if(!a){el.innerHTML='';return}
  const where=w=>{const [n,k]=String(w).split('|');return n==='s'?'发件人':n==='to'?'转发给':n==='cc'?'抄送':`「${n}」${k==='cc'?'的抄送':k==='from'?'的发件人':'发给'}`};
  const old=rnStale();
  el.innerHTML=`<div class="auai-r">${old?RN.form?`<div class="mut">上面改过了，点「让 AI 改」更新下面的内容。${RN.edit?'':`要换成另一件事，就<a class="lnk" onclick="rnAi(1)">重新整理</a>`}</div>`:'':`${a.err?`<div class="bad">${esc(a.err)}</div><div class="mut">你写的还在，改一下或者再点一次</div>`:''}${a.say?`<div><b>AI 的理解：</b>${esc(a.say)}</div>`:''}${(a.diff||[]).length?`<div class="rndf"><b>这次改了：</b>${a.diff.map(d=>`<span>${esc(d)}</span>`).join('')}</div>`:''}${a.unsure?`<div class="rnw">${esc(a.unsure)}</div>`:''}
    ${!a.topic&&a.say?`<div class="${a.n?'':'bad'}">${a.n?`最近有 ${a.n} 封符合，最近一封「${esc((a.example||'').slice(0,36))}」`:'最近没有符合的邮件，看看发件人和主题对不对'}</div>`:''}`}
    ${(a.missing||[]).map((m,i)=>`<div class="rnm"><span>${esc(where(m.as))}：没认出「<b>${esc(m.name)}</b>」${m.cands.length?'，是哪位？':'，在下面选人，或者写邮箱'}</span>${m.cands.map((c,j)=>`<button class="btn sm" onclick="rnWho(${i},${j})" title="${esc(c.email)}">${esc(c.name)}${c.title?` <small>${esc(c.title)}</small>`:''}</button>`).join('')}</div>`).join('')}</div>`}
function rnWho(i,j){const m=RN.ai.missing[i],c=m.cands[j],f=RN.form,[n,k]=String(m.as).split('|');if(!PEOPLE.some(p=>p.email===c.email))PEOPLE.push({name:c.name,email:c.email,title:c.title||'',provs:[],src:'mail',count:1});
  const put=l=>{if(!l.includes(c.email))l.push(c.email)};if(n==='s')f.s=[c.email];else if(f.mode==='subject')put(f[n]);else{const x=f.cases.find(x=>x.name===n);if(x){if(k==='from')x.from=[c.email];else put(k==='cc'?x.cc:x.to)}}
  RN.ai.missing.splice(i,1);rnDraw()}
function rnSet(k,v){RN.form[k]=v;rnTried();rnKeep()}
function rnC(i,k,v){RN.form.cases[i][k]=v;rnTried();rnKeep()}
/* 少用的几项收在一起；填过的就一直开着，不会漏看 */
const RN_MORE={},rnMoreOn=c=>c.from.length||c.ask||c.also.length?RN_MORE[c.name]!==false:!!RN_MORE[c.name];
const rnMoreT=c=>{const on=[c.from.length&&'限定了谁发来的',rnWr(c)&&c.ask&&'有特殊要求',rnWr(c)&&c.also.length&&'同时还做别的'].filter(Boolean);return on.length?`更多设置<small>${on.join('、')}</small>`:`更多设置<small>${rnWr(c)?'限定谁发来的、特殊要求、标为重点':'限定谁发来的'}</small>`};
const rnSee=f=>{const c=f.cases.find(y=>rnWr(y)&&y.do!=='reply')||{},gs=(RU&&RU.groups)||[],g=rnBy(c)?gs.find(y=>!c.groups||c.groups.includes(y.name)):gs.find(y=>y.name===c.name),m=RN.learn[0]||{};return {to:f.mode==='subject'?f.to:c.to&&c.to.length?c.to:g&&g.to,group:g&&g.name,subject:m.subject,from:nameOf((f.mode==='subject'?f.s:c.from||[])[0]||'')}};
function rnFormDraw(){const el=$('#rn_form'),f=RN.form;if(!el)return;if(!f||!RU){el.innerHTML='';return}const gs=RU.groups||[],known=n=>gs.find(g=>g.name===n.trim());
  const seg=f.mode==='cases'?`<a class="lnk" onclick="rnSet('mode','subject');rnFormDraw()">改成按主题里的字来认</a>`:`<a class="lnk" onclick="rnSet('mode','cases');rnFormDraw()">改成让 AI 看懂内容来认</a>`;
  const kase=(c,i)=>{const g=known(c.name),fw=c.do==='forward';return `<div class="rnc"><div class="rnc0"><input list="rn_gs" value="${esc(c.name)}" aria-label="情况的名字" placeholder="起个名字，或选一个分组" oninput="rnC(${i},'name',this.value)" onchange="rnFormDraw()"><button class="ibtn" onclick="rnDelCase(${i})" aria-label="删掉这种情况" title="删掉这种情况">×</button></div>
      <div class="rncg"><label>什么邮件</label><textarea rows="${c.when.length>40?2:1}" placeholder="${g||rnBy(c)?'不写就是：和这些分组有关的':'比如：讲报价、问价格的'}" oninput="rnC(${i},'when',this.value)">${esc(c.when)}</textarea>
      <label>怎么处理</label><select onchange="rnC(${i},'do',this.value);rnFormDraw()">${RN_DO.map(([k,l])=>`<option value="${k}" ${c.do===k?'selected':''}>${l}</option>`).join('')}</select>
      ${rnBy(c)?`<label>${c.do==='split'?'拆给':'转给'}</label><div>${rnGHtml(c,i)}</div>`:''}
      ${fw?`<label>发给</label><div>${rcpHtml(`rn_${i}_to`)}</div><label>抄送</label><div>${rcpHtml(`rn_${i}_cc`)}</div>`:''}
</div><details class="rncm" ${rnMoreOn(c)?'open':''} ontoggle="RN_MORE[${jsArg(c.name)}]=this.open"><summary>${rnMoreT(c)}</summary><div class="rncg"><label>谁发来的</label><div>${rcpHtml(`rn_${i}_from`)}</div>
      ${rnWr(c)?`<label>特殊要求</label><div><textarea rows="${c.ask.length>40?2:1}" maxlength="300" aria-label="特殊要求" placeholder="${RN_ASK[c.do]||RN_ASK.each}" oninput="rnC(${i},'ask',this.value)">${esc(c.ask)}</textarea></div>
      <label>同时</label><div class="rnal"><label class="ck"><input type="checkbox" ${c.also.includes('star')?'checked':''} onchange="rnAlso(${i},'star',this.checked)">标为重点</label>${c.do==='reply'?'':`<label class="ck"><input type="checkbox" ${c.also.includes('reply')?'checked':''} onchange="rnAlso(${i},'reply',this.checked)">给发件人写封回复</label>`}</div>`:''}</div></details></div>`};
  const fw=f.mode==='cases'?f.cases.some(c=>c.do==='forward'||c.do==='each'):f.a==='forward_to',wr=fw||f.mode==='subject'&&f.a==='split'||f.mode==='cases'&&f.cases.some(c=>c.do==='split'),does=f.mode==='cases'?f.cases.map(c=>c.do):[f.a==='split'?'split':'forward'],kind=wrKind(does,f.quote);
  el.innerHTML=`<div class="rnf aunew">
    ${f.mode==='cases'?`${f.cases.length?`<div class="rncs">${f.cases.map(kase).join('')}</div>`:'<div class="rnall">还没有写什么邮件要处理。点「加一种情况」，或者在上面跟 AI 说</div>'}
      <datalist id="rn_gs">${gs.map(g=>`<option value="${esc(g.name)}">`).join('')}</datalist>
      <div class="rnadd"><button class="btn sm" onclick="RN.form.cases.push(rnCase());rnTried();rnKeep();rnFormDraw()">${ic('plus')}加一种情况</button>${f.about?`<label>只管这类事<input value="${esc(f.about)}" placeholder="不限" oninput="rnSet('about',this.value)"></label>`:''}<span class="sp"></span>${seg}</div>`
    :`<div class="rncg"><label>谁发来的</label><div>${rcpHtml('rn_s')}</div><label>主题里有</label><input value="${esc(f.k)}" placeholder="比如：周报数据（日期、编号不用写）" oninput="rnSet('k',this.value)">
      <label>怎么处理</label><div><select onchange="rnSet('a',this.value);rnFormDraw()">${RU_ACTS.map(([k,l])=>`<option value="${k}" ${f.a===k?'selected':''}>${l}</option>`).join('')}</select>${f.a==='split'?`<div class="tipline">${RU_TIP}</div>`:''}</div>
      ${fw?`<label>转发给</label><div>${rcpHtml('rn_to')}</div><label>抄送</label><div>${rcpHtml('rn_cc')}</div>`:''}</div><div class="rnadd">${seg}</div>`}
    ${wr?`<div class="rnw2"><b class="rumh">邮件写什么</b>${ruTplForm('rn_tpl',kind,f.tpl,{key:RN.edit||'new',see:rnSee(f),pick:rnWay,input:v=>rnSet('tpl',v),learn:()=>RN.learn.map(x=>x.id),tip:tplMix(fw,does)})}</div>`:''}
    ${wr?rnSendHtml(f):''}
    <div class="rnb"><button class="btn pri" id="rn_save" onclick="rnSave()">${RN.edit?'保存修改':'保存'}</button>${f.mode==='cases'?`<button class="btn" id="rn_tryb" onclick="rnTry()">拿以前的邮件试一下</button>`:''}<span class="tipline">${!wr&&f.mode==='cases'&&f.cases.some(c=>c.do==='reply')?'写好的回复先放草稿箱，你看过再发':''}</span></div></div>`;
  const on=(k,o,p,label,ph,x={})=>RCP[k]={get:()=>o[p],set:l=>{const more=l.length>o[p].length,a=RN.ai&&RN.ai.missing||[],w=o.name===undefined?p:p==='to'?o.name:`${o.name}|${p}`,j=more?a.findIndex(m=>m.as===w):-1;o[p]=l;if(j>=0){a.splice(j,1);rnAir()}rnKeep()},label,ph,ext:p!=='from'&&p!=='s',...x};
  f.cases.forEach((c,i)=>{const g=known(c.name);on(`rn_${i}_from`,c,'from','谁发来的','不限',{one:true});on(`rn_${i}_to`,c,'to','发给',g&&g.to.length?`不写就发给：${g.to.map(e=>nameOf(e)||e).slice(0,3).join('、')}`:'输入姓名选人');on(`rn_${i}_cc`,c,'cc','抄送','不抄送')});
  on('rn_s',f,'s','谁发来的','不限',{one:true});on('rn_to',f,'to','转发给','输入姓名选人');on('rn_cc',f,'cc','抄送','不抄送');mountRecips(el)}
/* 写好以后怎么办：先放草稿箱，还是直接发出。保存时一起生效 */
const rnSendHtml=f=>{const no=f.mode==='subject'&&!f.s.length,on=!!f.send&&!no,re=f.mode==='cases'&&f.cases.some(c=>c.do==='reply'||c.also.includes('reply'));
  return `<div class="rnsend" id="rn_send"><b>写好以后</b><div class="seg" role="group" aria-label="写好以后">${[[false,'先放草稿箱'],[true,'自动发送']].map(([v,t])=>`<button type="button" class="${on===v?'on':''}" aria-pressed="${on===v}" ${v&&no?'disabled':''} onclick="rnKeepSend(${v})">${t}</button>`).join('')}</div>
    <small>${no?'按主题里的字来认时，写了「谁发来的」才能自动发送':on?(f.mode==='cases'?RU_HOLD:'按核对过的收件人直接发出，拆得有疑问的仍先放草稿箱')+(re?'。给发件人的回复也要你看过再发':''):'你确认后再发'}</small></div>`};
function rnKeepSend(v){RN.form.send=v;rnKeep();rnFormDraw()}
const RN_ASK={split:'选填，例外都写这里。比如：没有数据的不用发；金额超过 10 万的先别写，提醒我',each:'选填，例外都写这里。比如：不带附件只发正文；语气客气点，请对方周五前回',forward:'选填，例外都写这里。比如：提到合同的多抄送李工；金额超过 10 万的先别写，提醒我',reply:'选填，回什么、例外都写这里。比如：说收到了，三天内给答复'};
function rnAlso(i,k,on){const c=RN.form.cases[i];rnC(i,'also',on?[...c.also,k]:c.also.filter(x=>x!==k))}
function rnWay(v){rnSet('quote',v.quote);rnSet('tpl',v.tpl);rnFormDraw()}
const rnTaken=()=>rcpDone(...[...document.querySelectorAll('#rn_form .rcp')].map(e=>e.dataset.key));
function rnDelCase(i){const f=RN.form,old=JSON.stringify(f.cases);f.cases.splice(i,1);f.none=!f.cases.length;rnTried();rnKeep();rnFormDraw();toastBack('已去掉这种情况',()=>{if(RN.form!==f)return;f.cases=JSON.parse(old);f.none=false;rnKeep();rnFormDraw()})}
/* 试一下：先拿挑来学的那几封，再看最近收到的。每封写清楚给谁、带什么。改过内容，上一次的结果就不算数了 */
let RN_TN=0;
function rnTried(){RN_TN++;const el=$('#rn_try');if(el)el.innerHTML=''}
async function rnTry(auto){if(!auto&&!rnTaken())return;const f=RN.form,b=$('#rn_tryb'),only=rnOut();if(!only.length)return auto?0:toast('先写一种情况：什么邮件、怎么处理');rnTried();const no=RN_TN;if(b)b.disabled=true;
  $('#rn_try').innerHTML=`<div class="auai-r"><div><span class="spinner sm"></span>正在拿${RN.learn.length?'你挑的和':''}最近的邮件试一遍，不会写草稿…</div></div>`;
  const r=await post('/api/rules',{op:'try',about:f.about,only,quote:!!f.quote,tpl:f.tpl||'',learn:RN.learn.map(x=>x.id)}),bb=$('#rn_tryb');if(bb)bb.disabled=false;if(no!==RN_TN||!$('#rn_try'))return;
  $('#rn_try').innerHTML=r.ok?rnTryHtml(r.result):`<div class="auai-r"><div class="bad">没试成：${esc(r.error)}</div></div>`;if(!auto)$('#rn_try').scrollIntoView({block:'center'})}
/* 同一类的没认出来：让 AI 把条件写宽一点 */
function rnWiden(){const l=(RN_TRY||{mails:[]}).mails.filter(m=>!m.hit&&(m.near||m.example)).map(m=>`「${m.subject.slice(0,40)}」`);if(!l.length)return;RN.text=`${l.slice(0,4).join('、')}这几封也算这一类，把「什么邮件」写宽一点，别的不变`;$('#rn_t').value=RN.text;rnKeep();rnAi()}
let RN_TRY=null;
function rnTryHtml(x){RN_TRY=x;const near=x.mails.filter(m=>m.near).length;x={...x};const ex=x.mails.filter(m=>m.example),ok=ex.filter(m=>m.hit).length,more=x.mails.filter(m=>!m.example&&!m.near),lost=x.mails.filter(m=>m.near);
  const go=m=>m.go.map(g=>{const l=`<b>${esc(g.name)}</b><i>›</i><span>${g.to.length?esc(g.to.join('、'))+((g.cc||[]).length?`，抄送 ${esc(g.cc.join('、'))}`:''):esc(g.how)}</span>${g.files.length?`<small>${ic('clip')}${esc(g.files.join('、'))}</small>`:''}`;
    return g.body?`<details class="rntl"><summary class="rntg">${l}<em class="rnsee">看内容</em></summary><div class="rntx"><b>${esc(g.subject)}</b>\n${esc(g.body)}</div></details>`:`<div class="rntg">${l}</div>`}).join('');
  const one=m=>`<details class="rntm ${m.hit?'':'miss'}" ${m.hit&&m===(ex.find(e=>e.hit&&(e.go.length||e.note))||more[0])?'open':''}><summary><em>${m.hit?ic('check'):'×'}</em><span class="rnts">${esc(m.subject)}</span><small>${esc(m.sender)} · ${fmtTime(m.time)}</small><b>${m.hit?m.go.length?m.go[0].to.length?`${m.go.length} 封`:esc(m.go[0].how):m.hold?'先不写，提醒你':'不写草稿':'没认出来'}</b></summary>
    <div class="rntb">${go(m)}${m.note?`<div class="rnw">${esc(m.note)}</div>`:''}${m.hit?'':'<div class="mut">它也该算的话，把「什么邮件」写宽一点；本来就不是这类，就从上面去掉它</div>'}</div></details>`;
  return `<div class="rnt"><div class="rnth"><b>${ex.length?`你挑的 ${ex.length} 封，认出 ${ok} 封`:more.length?`最近 ${x.seen} 封里，有 ${more.length} 封会处理`:`最近 ${x.seen} 封里没有这类邮件`}</b><small>${ex.length?more.length?`最近 ${x.seen} 封里还有 ${more.length} 封会处理`:`最近 ${x.seen} 封里没有这类`:more.length?'':'可以在上面挑一封以前的来试'}</small></div>${[...ex,...lost,...more].map(one).join('')}${D.ai_enabled&&(near||ok<ex.length)?`<div class="rntf"><span>${near?`有 ${near} 封主题是同一类，却没认出来`:'有挑的没认出来'}，可能是条件写窄了</span><button type="button" class="btn sm" onclick="rnWiden()">${ic('spark')}让 AI 写宽一点</button></div>`:''}</div>`}
async function rnSave(){if(!rnTaken())return;const n=RN,f=n.form,b=$('#rn_save');if((n.ai&&n.ai.missing||[]).length&&!f.cases.length&&!f.to.length)return toast('还有没认出的人，先选一下',5000);
  const c=f.mode==='cases',body={action:c?'to_group':f.a,quote:!!f.quote,tpl:f.tpl||'',learn:n.learn.map(x=>x.id),found:n.learn.length&&(n.foundOf===undefined||n.foundOf===n.learn.map(x=>x.id).join())?n.found||[]:[],...(c?{sender:'',keyword:'',about:f.about,only:rnOut(),to:[],cc:[]}:{sender:f.s[0]||'',keyword:f.k.trim(),to:f.a==='forward_to'?f.to:[],cc:f.a==='forward_to'?f.cc:[]})};
  if(c&&!body.only.length)return toast('先写一种情况：什么邮件、怎么处理');if(c&&f.cases.some(x=>rnBy(x)&&x.groups&&!x.groups.length))return toast('选一下给哪些分组');
  b.disabled=true;const r=await post('/api/rules',n.edit?{op:'edit',id:n.edit,...body}:{op:'add',...body});if($('#rn_save'))$('#rn_save').disabled=false;
  if(!r.ok){n.ai={...(n.ai||{}),of:rnSaid(),...(rnStale()?{say:'',unsure:''}:{}),err:'没有保存：'+r.error};rnKeep();rnAir();$('#rn_air').scrollIntoView({block:'nearest'});return toast(r.error,6000)}
  rnDrop();RN=n.edit?(rnLoad('')||rnBlank()):rnBlank();RN_PAST=null;rnDraw();toast('已保存，以后新邮件到了就这样处理');RU.sel=r.result.id;RU.hist={};await rulesDraw(r.rules);const d=$('#auDtl');if(d&&!n.edit)d.scrollIntoView({block:'nearest'});
  const y=ruCur();if(y&&['split','forward_to','to_group'].includes(y.action)&&y.mails!==false&&(f.send||y.send))await ruSendSet(!!f.send&&(c||!!f.s.length))}

/* ---------- 消息：替你做了什么、要提醒你什么，都留一条 ---------- */
let NT=null;
async function ntOpen(){if($('#ntDr'))return ntClose();const d=document.createElement('div');d.id='ntDr';d.className='ntdr';d.setAttribute('role','dialog');d.setAttribute('aria-label','消息');
  d.innerHTML='<div class="wbwait"><div class="spinner"></div></div>';document.body.appendChild(d);const nr=($('#nav')||document.body).getBoundingClientRect();if(innerWidth>860)d.style.left=Math.round(nr.right+12)+'px';setTimeout(()=>document.addEventListener('click',ntOut,true),0);
  const r=await post('/api/notices',{op:'get'});if(!$('#ntDr'))return;if(!r.ok){d.innerHTML=`<div class="wbwait">${esc(r.error||'重启 MindDesk 后可用')}</div>`;return}
  NT={...r.result,f:(NT&&NT.f)||'all'};ntDraw()}
function ntOut(e){const d=$('#ntDr');if(!d)return document.removeEventListener('click',ntOut,true);if(d.contains(e.target)||e.target.closest('[data-nav="notices"]')||e.target.closest('.mask'))return;ntClose()}
function ntClose(){const d=$('#ntDr');if(d)d.remove();document.removeEventListener('click',ntOut,true)}
function ntDraw(){const d=$('#ntDr');if(!d||!NT)return;const f=NT.f,l=NT.items.filter(n=>f==='all'||n.kind===f),un=k=>NT.items.filter(n=>!n.read&&(k==='all'||n.kind===k)).length;
  const kic={confirm:'send',remind:'alarm',system:'info'};
  d.innerHTML=`<div class="nth"><b>消息</b><span class="sp"></span>${un('all')?`<a class="lnk" onclick="ntRead()">全部已读</a>`:''}<button class="ibtn" onclick="ntClose()" aria-label="关闭" title="关闭">×</button></div>
    <div class="ntf">${[['all','全部'],...Object.entries(NT.kinds)].map(([k,v])=>`<span class="fchip ${f===k?'on':''}" onclick="NT.f='${k}';ntDraw()">${v}${un(k)?`<em>${un(k)}</em>`:''}</span>`).join('')}</div>
    <div class="ntl">${l.length?l.map(n=>`<div class="nti ${n.read?'':'new'} ${Object.keys(n.go||{}).length?'lk':''}" onclick="ntGo('${n.id}')"><span class="ntk k-${n.kind}">${ic(kic[n.kind]||'info')}</span><div class="ntb"><div class="ntt">${esc(n.text)}</div><small>${esc(NT.kinds[n.kind]||'')} · ${fmtTime(n.time)}</small></div></div>`).join('')
      :`<div class="empty" style="padding:50px 10px">${f==='all'?'还没有消息。自动拆好的草稿、快到期的提醒、新版本这些都会记在这里':'这一类没有消息'}</div>`}</div>
    <div class="ntfoot">只保留最近 30 天 · <a class="lnk" onclick="ntClose();go('rules')">自动化</a></div>`}
function ntGo(id){const n=NT.items.find(x=>x.id===id);if(!n)return;
  if(!n.read){n.read=true;D.notices=Math.max(0,(D.notices||1)-1);post('/api/notices',{op:'read',ids:[id]});renderNav()}
  const g=n.go||{};if(!Object.keys(g).length)return ntDraw();ntClose();
  if(g.waits)go('waits');else if(g.diff)dfGo(String(g.mid));else if(g.mid)openWork(g.mid,g.tab||'reply');else if(g.todo){TSEL=g.todo;NAV=[];go('todos')}else if(g.set)goSet(g.set);else if(g.reg)rgShow(g.reg);else if(g.view){NAV=[];go(g.view)}}
async function ntRead(){const r=await post('/api/notices',{op:'read'});if(!r.ok)return toast(r.error);NT={...r.result,f:NT.f};D.notices=0;renderNav();ntDraw()}
