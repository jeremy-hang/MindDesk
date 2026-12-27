/* 场景与分类：选岗位、改分类叫法、加自己的分类、导入导出场景包 */
let SC=null,SCN=null,SCF=null;   // SCF：正在填的「新建场景」，或者 AI 的推荐
/* 叫法跟着设置走：侧栏、筛选、改分类菜单用的都是这一份 */
function applyLabels(l){if(!l)return;LABEL.todo=l.todo;LABEL.forward=l.forward;CATS.forEach(c=>c[1]=l[c[0]]||c[1]);TITLES.mine=l.todo;TITLES.forwards=l.forward}
async function sceneSettings(r){if(!$('#scBox'))return;if(!r){r=await post('/api/scene',{});if(!r.ok){$('#scBox').innerHTML='<div class="tipline">重启 MindDesk 后可用</div>';return}}
  SC=r;SCN=JSON.parse(JSON.stringify({name:r.scene.name||'',for:r.scene.for||'',tags:r.scene.tags||[],labels:r.scene.labels||{},words:r.scene.words||{}}));SCN0=JSON.stringify(SCN);sceneDraw()}
let SCN0='';   // 读进来时的样子：和它不一样才需要保存
const scWords=w=>[...new Set((Array.isArray(w)?w:String(w||'').split(/[、,，;；\n]+/)).map(x=>x.trim()).filter(Boolean))];
/* 跟着设置一起自动保存；没改过分类就什么都不做 */
async function sceneSave(){if(!SC)return {ok:true};if(JSON.stringify(SCN)===SCN0)return {ok:true};const now=JSON.stringify(SCN),r=await post('/api/scene/edit',SCN);
  if(r.ok){SC=r;SCN0=now}return r}
const SC_W={todo:'要我处理',forward:'要转给别人',meeting:'会议',approve:'审批',columns:'拆表认的表头'};
function sceneDraw(){const el=$('#scBox');if(!el)return;const s=SC.scene;
  const as=t=>`<select class="sel" aria-label="算哪一种" onchange="SCN.tags[${t}].as=this.value"><option value="">按内容判断</option>${Object.entries(SC.base).map(([k,v])=>`<option value="${k}" ${SCN.tags[t].as===k?'selected':''}>算「${esc(SCN.labels[k]||v)}」</option>`).join('')}</select>`;
  const cur=SC.packs.find(p=>p.id===s.id),own=cur&&cur.mine;
  el.innerHTML=`${SC.tip&&!SCF?`<div class="note sctip">${ic('spark')}<span>AI 已经开好了：点「AI 帮我识别」，让它读你的邮件，优化现在的分类和回复模板。</span><a class="lnk" onclick="sceneTipOff()">不用了</a></div>`:''}<div class="scp">${SC.packs.map(p=>`<button type="button" class="${p.id===s.id?'on':''}" aria-pressed="${p.id===s.id}" onclick="sceneUse(${jsArg(p.id)})"><b>${esc(p.name)}</b><span>${esc(p.for||(p.mine?'自己建的':''))}</span></button>`).join('')}
    <button type="button" class="new" onclick="sceneAiClick()" ${SC.ai===undefined?'disabled title="重启 MindDesk 后可用"':''}><b>${ic('spark')}AI 帮我识别</b><span>${SC.ai===false?'要先开启 AI 模式，点这里去开':'读最近的邮件，推荐场景和分类'}</span></button>
    <button type="button" class="new" ${SC.ai===undefined?'disabled title="重启 MindDesk 后可用"':''} onclick="SCF={name:'',for:'',copy:false};sceneDraw();$('#scNew').focus()"><b>${ic('plus')}新建场景</b><span>自己起名、自己定分类</span></button></div>
   ${sceneForm()}
   <div class="hint" style="grid-column:1;margin:2px 0 14px">换场景会换掉分类、识别词和这个场景的回复模板；通用模板、分组和联系人不变。改过的各自记着，换回来还在。</div>
   ${own?`<div class="sc-t sc-n"><input type="text" maxlength="20" aria-label="场景名称" placeholder="场景名称" value="${esc(SCN.name)}" oninput="SCN.name=this.value"><input type="text" maxlength="60" aria-label="适合什么工作" placeholder="适合什么工作，可以不填" value="${esc(SCN.for)}" oninput="SCN.for=this.value"><span></span><button class="btn sm ghost" onclick="sceneDel()">删除场景</button></div>`:''}
   <div class="sc-h"><b>${s.id?`「${esc(s.name)}」的分类`:'我的分类'}</b><span class="tipline">只是贴个标签；最后一栏选了「算…」的，才按你定的处理。不在任何分类里的邮件，照常按内容判断</span></div>
   ${SCN.tags.map((t,i)=>`<div class="sc-t"><input type="text" maxlength="12" aria-label="分类名称" placeholder="分类名称" value="${esc(t.name)}" oninput="SCN.tags[${i}].name=this.value"><input type="text" aria-label="包含的词" placeholder="包含的词，用顿号隔开" value="${esc((t.words||[]).join('、'))}" oninput="SCN.tags[${i}].words=this.value">${as(i)}<button class="btn sm ghost" aria-label="删除分类" onclick="SCN.tags.splice(${i},1);modelDirty();sceneDraw()">删除</button></div>`).join('')||'<div class="tipline" style="padding:6px 0">还没有自己的分类</div>'}
   <button class="btn sm" onclick="SCN.tags.push({name:'',words:[],as:''});sceneDraw();[...document.querySelectorAll('#scBox .sc-t')].pop().querySelector('input').focus()">${ic('plus')}加一个分类</button>`;
  $('#scMore').innerHTML=`<details class="memrules" ${($('#scMore details')||{}).open?'open':''}><summary>基本分类的叫法和识别词</summary>
    ${Object.entries(SC.base).map(([k,v])=>`<div class="row"><label>${esc(v)}</label><input type="text" maxlength="10" aria-label="${esc(v)}改叫什么" placeholder="${esc(v)}" value="${esc(SCN.labels[k]||'')}" oninput="SCN.labels.${k}=this.value"></div>`).join('')}
    ${Object.entries(SC_W).map(([k,v])=>`<div class="row"><label>识别词：${v}</label><input type="text" placeholder="没有就空着，用顿号隔开" value="${esc((SCN.words[k]||[]).join('、'))}" oninput="SCN.words.${k}=this.value"></div>`).join('')}</details>
   <div class="memfoot"><button class="btn sm ghost" onclick="sceneExport()">导出场景包</button><button class="btn sm ghost" onclick="$('#scFile').click()">导入场景包</button><input type="file" id="scFile" accept=".json" hidden onchange="event.stopPropagation();sceneImport(this)">
    <span class="tipline">导出的文件不含邮箱、联系人和记忆，可以放心发给别人</span><span class="sp"></span>${cur&&cur.changed?'<button class="btn sm ghost" onclick="sceneDel(true)">恢复成自带的</button>':''}${s.id?'<button class="btn sm ghost" onclick="sceneOff()">不用场景</button>':''}</div>`}
/* 新建场景的小表单 / AI 推荐的结果：都是先看、先改，点了才生效 */
function sceneForm(){if(!SCF)return '';const f=SCF;
  if(f.busy)return `<div class="scf" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="sc-h" style="margin:0"><div class="spinner sm"></div><b>AI 正在读最近的邮件</b><span class="tipline">大约半分钟，可以先去看别的</span></div></div>`;
  const inp=`<div class="sc-t sc-n"><input type="text" id="scNew" maxlength="20" aria-label="场景名称" placeholder="场景名称，比如「采购」" value="${esc(f.name)}" oninput="SCF.name=this.value"><input type="text" maxlength="60" aria-label="适合什么工作" placeholder="适合什么工作，可以不填" value="${esc(f.for)}" oninput="SCF.for=this.value"></div>`;
  const x=`<button class="btn sm ghost" onclick="SCF=null;sceneDraw()">取消</button>`;
  if(!f.tags)return `<div class="scf" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="sc-h"><b>新建场景</b></div>${inp}<label class="sc-c"><input type="checkbox" ${f.copy?'checked':''} onchange="SCF.copy=this.checked">把现在的分类、识别词和回复模板带过去</label><div class="sc-b"><button class="btn sm pri" onclick="sceneNew()">${ic('check')}建好并使用</button>${x}</div></div>`;
  const n=f.tags.filter(t=>t.on).length;
  return `<div class="scf" oninput="event.stopPropagation()" onchange="event.stopPropagation()"><div class="sc-h"><b>AI 的推荐</b><span class="tipline">看了最近 ${f.read} 个主题；后面的封数是用你真实的邮件核对出来的</span></div>${inp}
    ${f.tags.map((t,i)=>`<label class="sc-s"><input type="checkbox" ${t.on?'checked':''} onchange="SCF.tags[${i}].on=this.checked;sceneDraw()"><span class="bd"><b>${esc(t.name)}</b>${t.as?`<span class="tg">算「${esc(SCN.labels[t.as]||SC.base[t.as])}」</span>`:''}${t.dup?'<span class="tg">已有</span>':''}<span class="tipline">${t.n} 封</span>
      <small>${esc(t.why?t.why+' · ':'')}${esc(t.words.join('、'))}</small>${t.eg.length?`<small>比如：${t.eg.map(e=>`《${esc(midCut(e,30))}》`).join('')}</small>`:''}</span></label>`).join('')}
    ${(f.templates||[]).length?`<div class="sc-s sc-tp"><span class="bd"><b>配好的回复模板</b><span class="tipline">${f.templates.length} 个，之后在「草稿与模板」里能改</span><small>${esc(f.templates.map(t=>t.name).join('、'))}</small></span></div>`:''}
    <div class="sc-b"><button class="btn sm pri" ${n?'':'disabled'} onclick="sceneNew()">${ic('check')}建成新场景</button>${SC.scene.id||SCN.tags.length?`<button class="btn sm" ${n?'':'disabled'} onclick="sceneMerge()">加进现在的分类</button>`:''}<button class="btn sm ghost" onclick="sceneAi()">换一批</button>${x}</div></div>`}
const scPick=()=>SCF.tags.filter(t=>t.on).map(t=>({name:t.name,words:t.words,as:t.as}));
function sceneNew(){if(!SCF.name.trim()){toast('先给场景起个名字');$('#scNew').focus();return}
  const b={name:SCF.name.trim(),for:SCF.for.trim()};if(SCF.tags)Object.assign(b,{tags:scPick(),templates:SCF.templates||[]});else if(SCF.copy)Object.assign(b,{templates:(CFG.reply_templates||[]).filter(t=>t.sc),tags:SCN.tags,words:SCN.words,labels:SCN.labels});
  return sceneDo('/api/scene/new',b,`「${b.name}」建好了`)}
/* 同名的把词合在一起，不重复加 */
function sceneMerge(){const tags=JSON.parse(JSON.stringify(SCN.tags));
  scPick().forEach(t=>{const o=tags.find(x=>x.name.trim()===t.name);if(o)o.words=[...new Set([...scWords(o.words),...t.words])];else tags.push(t)});
  return sceneDo('/api/scene/edit',Object.assign({},SCN,{tags,add_templates:SCF.templates||[]}),'已加进现在的分类')}
/* 场景是手动选的、后来开了 AI：首页和这里各提示一次，让 AI 识别过或点了「不用了」就都不再出现 */
async function sceneTipOff(){const r=await post('/api/scene/tip',{});if(!r.ok)return toast(r.error,5000);D.scene_ai_tip=false;if(SC)SC.tip=false;if(view==='home')render();if($('#scBox')&&SC)sceneDraw()}
function sceneAiGo(){goSet('场景与分类');let n=0;const f=()=>{if(SC&&$('#scBox')&&SC.ai)sceneAi();else if(n++<40)setTimeout(f,150)};setTimeout(f,300)}
/* AI 开关或模型在同一页改了：这里跟着变，不用重新打开设置 */
async function sceneAiSync(){if(!SC)return;const r=await post('/api/scene',{});if(!r.ok||!SC)return;SC.ai=r.ai;SC.tip=r.tip;if($('#scBox'))sceneDraw()}
/* 还不能用时不变灰，点了说清楚差哪一步 */
const toModels=()=>setTo($('#models').closest('.panel'));   // 只切换，不重画：没保存的模型不能丢
async function sceneAiClick(){if(SC.ai)return sceneAi();const ms=((CFG||{}).ai||{}).models||[];
  if(!ms.length){toast('还没有添加大模型，先在这里添加',5000);return toModels()}
  const m=ms.find(x=>x.id===CFG.ai.active)||ms[0];
  if(!modelOk(m)||!m.api_key&&needKey(m.base_url)){toast('正在用的模型没有填完整：接口地址、模型名称'+(needKey(m.base_url)?'、API Key':'')+'都要有',6000);return toModels()}
  if(!CFG.ai.enabled&&!await aiAskOn())return;await sceneAiSync();if(SC.ai)sceneAi()}
async function sceneAi(){D.scene_ai_tip=false;if(SC)SC.tip=false;const mine=SCF={busy:true};sceneDraw();const r=await post('/api/scene/suggest',{});if(SCF!==mine)return;   // 等的时候取消了、又开了别的
  if(!r.ok){SCF=null;sceneDraw();return toast(r.error,6000)}
  const x=r.result;x.tags.forEach(t=>t.on=true);SCF=x;sceneDraw();if(view!=='settings')toastGo('AI 推荐好了适合你的场景和分类',()=>goSet('场景与分类'))}
/* 新建、换、删、导入场景都走这里 */
async function sceneDo(path,body,ok){if(!await SETS.flush())return toast('上次的修改还没存上'+SAVE_NO()+'，存上以后再点',4000);if(SMISS.length)return toast('先把没填好的填完：'+SMISS[0][1],5000);   // 先存好没保存的，换场景重画页面时才不会丢
  const r=await post(path,body);if(!r.ok){toast(r.error,5000);return}
  SCF=null;sceneSettings(r);toast(ok+(r.tagged?`，最近的邮件里有 ${r.tagged} 封分到了新分类`:'，新邮件会按它来分'),5000);await load();if(typeof loadMails==='function')await loadMails();
  if(!SETS.dirty){CFG=null;await settingsView();const p=$('#scBox');if(p)setTo(p.closest('.panel'))}}
function sceneUse(id){const p=SC.packs.find(x=>x.id===id);if(id!==SC.scene.id)return sceneDo('/api/scene/use',{id},`已换成「${p.name}」`)}
async function sceneDel(back){const s=SC.scene;if(await uiConfirm(back?`把「${s.name}」恢复成自带的样子？\n你改过的分类、识别词和模板会去掉。`:`删除场景「${s.name}」？\n它的分类、识别词和回复模板会一起删掉，邮件、待办、联系人和通用模板不变。想留一份可以先导出。`,{ok:back?'恢复':'删除'}))sceneDo('/api/scene/delete',{id:s.id},back?'已恢复':'已删除')}
async function sceneOff(){if(await uiConfirm('先不用场景？\n邮件只按基本分类来分。场景都还在，随时可以点回来。',{ok:'先不用'}))sceneDo('/api/scene/off',{},'已停用场景')}
async function sceneExport(){const r=await post('/api/scene/export',{});if(!r.ok)return toast(r.error,5000);const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(r.pack,null,1)],{type:'application/json'}));a.download=`场景包-${r.pack.name||'我的场景'}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),4000)}
async function sceneImport(i){const f=i.files[0];i.value='';if(!f)return;if(f.size>500000)return toast('文件太大，不像是场景包');sceneDo('/api/scene/import',{text:await f.text()},'已导入并使用')}
/* 首次向导里的岗位选择 */
function suScene(){if(SCN_P===null){SCN_P=[];post('/api/scene',{}).then(r=>{if(r.ok&&SU){SCN_P=r.packs;renderSetup()}})}
  return (SCN_P||[]).length?`<div class="su-sub">最像哪种工作？<span style="font-weight:400;color:var(--sub);margin-left:6px">选填，帮你先配好分类和模板</span></div><div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">${SCN_P.map(p=>`<button type="button" class="pv ${SU.scene===p.id?'on':''}" aria-pressed="${SU.scene===p.id}" title="${esc(p.for)}" onclick="SU.scene=SU.scene===${jsArg(p.id)}?'':${jsArg(p.id)};renderSetup()">${esc(p.name)}</button>`).join('')}</div>`:''}
let SCN_P=null;
