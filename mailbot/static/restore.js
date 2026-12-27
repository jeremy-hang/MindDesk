/* 设置 → 备份与恢复：挑一天，看清楚和现在差在哪，勾选要放回的。没勾的、之后新加的都不动 */
let RS=null;
async function restoreSettings(){const el=$('#rsBox');if(!el)return;const r=await post('/api/restore',{});if(!$('#rsBox'))return;
  if(!r.ok){el.innerHTML=`<div class="tipline">${r.error==='not found'?'重启 MindDesk 后可用':esc(r.error)}</div>`;return}
  RS={points:r.points,id:null,look:null};rsDraw()}
const rsName=p=>p.undo?`恢复前存的 ${fmtTime(p.time)}`:fmtTime(p.time);
function rsDraw(){const el=$('#rsBox');if(!el||!RS)return;
  if(!RS.points.length){el.innerHTML='<div class="tipline">还没有备份。每天会自动备份一次，明天就能在这里看到</div>';return}
  el.innerHTML=`<div class="tipline">误删、误改了东西，挑一个之前的时间，看看和现在差在哪，再勾选要放回的。没勾的和之后新加的都不动</div>
   <div class="rsd" role="group" aria-label="选一份备份">${RS.points.map(p=>`<button type="button" class="fchip ${RS.id===p.id?'on':''}" aria-pressed="${RS.id===p.id}" onclick="rsLook(${jsArg(p.id)})">${esc(rsName(p))}</button>`).join('')}</div>
   ${RS.id?rsLookHtml():''}`;rsBtn()}
async function rsLook(id){RS.id=id;RS.look=null;rsDraw();const mine=RS,r=await post('/api/restore',{op:'look',id});if(RS!==mine||RS.id!==id)return;RS.look=r.ok?r.result:{error:r.error};rsDraw()}
function rsLookHtml(){const x=RS.look;if(!x)return '<div class="wbwait" style="min-height:80px"><div class="spinner"></div>正在和现在对比……</div>';if(x.error)return `<div class="tipline" style="color:var(--redInk)">${esc(x.error)}</div>`;
  const bad=x.broken.length?`<div class="tipline" style="color:var(--redInk)">这份备份里的${x.broken.map(esc).join('、')}文件坏了，看不了。请换一天的</div>`:'';
  if(!x.todos.length&&!x.parts.length)return bad||'<div class="tipline">和现在一样，没有要放回的</div>';
  const row=(k,id,name,sub,on)=>`<label class="rsi"><input type="checkbox" data-${k}="${esc(id)}" ${on?'checked':''} onchange="rsBtn()"><span><b>${esc(name)}</b><small>${sub.filter(Boolean).map(esc).join(' · ')}</small></span></label>`;
  const G=[['gone','现在没有了'],['edit','标题或截止时间改过，放回那时的样子'],['open','那时已完成，改回已完成'],['done','现在已完成，放回待办']];
  return bad+G.map(([k,t])=>{const l=x.todos.filter(t=>t.kind===k);return l.length?`<details class="rsg" ${k==='done'?'':'open'}><summary>待办：${t}<em>${l.length} 件</em></summary>${l.map(t=>row('t',t.id,t.title,[t.status==='done'?'那时已完成':'那时的截止：'+t.deadline,...t.was],k==='gone'&&t.status!=='done')).join('')}</details>`:''}).join('')
   +(x.more?`<div class="tipline">还有 ${x.more} 件没有列出来</div>`:'')
   +(x.parts.length?`<details class="rsg" open><summary>设置和记录<em>整块换成那时的</em></summary>${x.parts.map(p=>row('p',p.id,p.name,[p.text])).join('')}</details>`:'')
   +`<div class="rsf"><button class="btn sm pri" id="rsGo" onclick="rsGo(this)">放回</button><span class="tipline">放回前会把现在的样子也存一份，放错了还能再放回来。收到的邮件和已经发出的都不受影响</span></div>`}
const rsPick=k=>[...document.querySelectorAll(`#rsBox input[data-${k}]:checked`)].map(e=>e.dataset[k]);
function rsBtn(){const b=$('#rsGo'),n=rsPick('t').length+rsPick('p').length;if(b){b.disabled=!n;b.textContent=n?`放回选中的 ${n} 项`:'放回'}}
async function rsGo(b){const todos=rsPick('t'),parts=rsPick('p');if(!todos.length&&!parts.length)return toast('先勾选要放回的内容');
  if(!await saveAll())return toast('有修改还没存上'+SAVE_NO()+'，存上以后再点',5000);
  const names=RS.look.parts.filter(p=>parts.includes(p.id)).map(p=>p.name);
  if(!await uiConfirm([todos.length&&`· ${todos.length} 件待办`,names.length&&`· ${names.join('、')}：整块换成那时的，之后在这几块里做的修改会换掉`].filter(Boolean).join('\n'),{title:'放回这些内容？',ok:'放回',danger:false}))return;
  b.disabled=true;const r=await post('/api/restore',{op:'go',id:RS.id,todos,parts});if(!r.ok){b.disabled=false;return toast(r.error,6000)}
  await uiDialog({title:'已放回',ok:'知道了',cancel:'',msg:[r.result.n&&`放回了 ${r.result.n} 件待办。`,names.length&&`${names.join('、')}已换成那时的。`,...r.result.tell,'放错了的话，在这里选「恢复前存的」那一份，可以再放回来。'].filter(Boolean).join('\n')});
  location.reload()}
/* 首页：AI 用不了的时候说清楚从什么时候起、为什么、要不要你动手 */
function aiDownHtml(){const x=D.ai_down;return x?`<div class="abar" role="status"><span class="ic amber">${ic('info')}</span><div class="t">AI 从${esc(fmtTime(x.since))} 起用不了：${esc(x.why)}<br><small>${x.fix?'改好以后，这段时间的新邮件会自动补做 AI 分类':'新邮件先按本地规则分类，恢复后会自动补做，不用管'}</small></div>${x.fix?`<button class="btn sm" onclick="goSet('大模型')">去设置</button>`:''}<button class="btn sm pri" onclick="aiRetry(this)">再试一次</button></div>`:''}
async function aiRetry(b){b.disabled=true;b.textContent='正在试…';const r=await post('/api/ai_retry',{});
  if(!r.ok){toast('还是不行：'+r.error,7000);return load()}
  const s=await post('/api/scan',{});toast('AI 恢复了，正在补做没做完的',5000);if(s.ok)poll();load()}
