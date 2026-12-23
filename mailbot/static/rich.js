/* ---------- 正文编辑框：看到什么样，发出去就什么样 ----------
   存的是后台 markup.py 的那种文字写法（**加粗** ==标黄== %%标红%% ## 小标题 行首两个空格缩一级 | 表格 |），这里只管显示和编辑。
   mountRich(id, 文字, 提示)：把 <div id> 变成编辑框，之后和 textarea 一样用 .value 读写。 */
const RT_BUL=/^(?:[➢➤●○•■□◆◇✔❖❑▪►▶★☆\-–—·*]\s*|[（(]?(?:\d{1,2}|[一二三四五六七八九十]{1,3}|[a-zA-Z①-⑳])[.、)）．]\s*|[①-⑳]\s*)(?=\S)/;
const rtRow=l=>/^\s*\|.+\|\s*$/.test(l),rtCells=l=>l.trim().slice(1,-1).split('|').map(c=>c.trim());
function rtInline(t){const url=[];let h=esc(t).replace(/https?:\/\/[^\s<>"'，。；）】]+/g,m=>'\x00'+(url.push(m)-1)+'\x00');
  for(const [m,a,b] of [['\\*\\*','<b>','</b>'],['==','<mark>','</mark>'],['%%','<span class="rtr">','</span>']])h=h.replace(new RegExp(m+'(?=\\S)((?:(?!'+m+').)+?)(?<=\\S)'+m,'g'),(x,y)=>a+y+b);
  return h.replace(/\x00(\d+)\x00/g,(x,i)=>url[i])}
function rtHtml(text,look){const L=String(text||'').replace(/\r/g,'').split('\n'),s=look||{};let h='';
  const th=s.th_bg?`style="background:${esc(s.th_bg)};color:${esc(s.th_ink||'#222')}"`:'';
  for(let i=0;i<L.length;i++){let j=i;while(j<L.length&&rtRow(L[j]))j++;
    if(j-i>=2){const rows=L.slice(i,j).filter(l=>!/^\s*\|(\s*:?-{2,}:?\s*\|)+\s*$/.test(l)).map(rtCells),n=Math.max(...rows.map(r=>r.length));
      h+='<table>'+rows.map((r,k)=>'<tr>'+[...r,...Array(n-r.length).fill('')].map(c=>`<${k?'td':'th'} ${k?'':th}>${c.split(/<br\s*\/?>/).map(rtInline).join('<br>')}</${k?'td':'th'}>`).join('')+'</tr>').join('')+'</table>';i=j-1;continue}
    const l=L[i],lv=Math.min(Math.floor((l.length-l.trimStart().length-(l.match(/^\u3000*/)[0].length))/2),6),t=l.trim();
    if(!t){h+='<div><br></div>';continue}
    if(t.startsWith('## ')){h+=`<div class="rth" ${s.head_bg?`style="background:${esc(s.head_bg)};color:#222"`:''}>${rtInline(t.slice(3))}</div>`;continue}
    h+=`<div ${lv>0?`data-l="${lv}"`:''} class="${RT_BUL.test(t.replace(/^(\*\*|==|%%)+/,''))?'rtb':''}">${rtInline(lv>0?t:l)}</div>`}
  return h}
/* 编辑框里的内容 → 文字写法。只看标签自己写的样子，不看算出来的样式 */
function rtText(root){const out=[];let runs=[],pre='';
  const fl=()=>{const m=[];for(const r of runs){const p=m[m.length-1];if(p&&(p.f===r.f||!r.t.trim()))p.t+=r.t;else m.push({...r})}
    let s='';for(const {t,f} of m){const c=t.trim();if(!c){s+=t;continue}let w=c;for(const [k,b] of [['%%',4],['==',2],['**',1]])if(f&b)w=k+w+k;s+=t.slice(0,t.length-t.trimStart().length)+w+t.slice(t.trimEnd().length)}
    runs=[];return s.replace(/\u200b/g,'').replace(/\xa0/g,' ')};
  const line=force=>{const s=fl();if(s.trim()||force)out.push(s.trim()?pre+(pre?s.trim():s.trimEnd()):'');pre=''};
  const has=(n,f)=>{const t=n.tagName,s=n.style||{};if(t==='B'||t==='STRONG'||/^(bold|[6-9]00)/.test(s.fontWeight))f|=1;else if(/^(normal|[1-5]00)/.test(s.fontWeight))f&=~1;
    const bg=s.backgroundColor;if(t==='MARK'&&!bg||bg&&!/transparent|initial|rgba\(0, 0, 0, 0\)|^white$|255, 255, 255/.test(bg))f|=2;else if(bg)f&=~2;
    const c=s.color||(t==='FONT'?n.getAttribute('color'):'');if(n.classList.contains('rtr')&&!c||c&&/^red$|rgb\((1[7-9]\d|2\d\d), ?\d{1,2}, ?\d{1,2}\)|#(d0|c0|e0|f0|ff)0000/.test(c))f|=4;else if(c)f&=~4;return f};
  const BLK=/^(DIV|P|LI|H\d|UL|OL|BLOCKQUOTE|TABLE|TR|PRE)$/;
  const walk=(n,f)=>{for(const x of n.childNodes){
    if(x.nodeType===3){const t=x.data.replace(/[\n\t]/g,' ');if(t)runs.push({t,f});continue}if(x.nodeType!==1)continue;
    if(x.tagName==='BR'){if(runs.length||!(x.parentNode.childNodes.length===1&&BLK.test(x.parentNode.tagName)))line(true);continue}
    if(x.tagName==='TABLE'){if(runs.length)line();const save=pre;for(const r of x.rows)out.push('| '+[...r.cells].map(c=>{const o=out.length;pre='';walk(c,0);if(runs.length)line();const t=out.splice(o).map(y=>y.trim()).filter(Boolean).join('<br>');return t.replace(/\|/g,'／')}).join(' | ')+' |');pre=save;continue}
    if(BLK.test(x.tagName)){if(runs.length)line();const n0=out.length,k=x.classList.contains('rth')?'## ':'  '.repeat(+x.dataset.l||0);pre=k;walk(x,k==='## '?0:has(x,f));if(runs.length)line();else if(out.length===n0)out.push('');pre='';continue}
    walk(x,has(x,f))}};
  walk(root,0);if(runs.length)line();return out.join('\n').replace(/\s+$/,'')}
function mountRich(id,text,{look,ph='',min=220}={}){const el=document.getElementById(id);if(!el||el.isContentEditable)return el;
  const bar=document.createElement('div');bar.className='rtbar';bar.innerHTML=`<button type="button" data-c="bold" title="加粗" aria-label="加粗"><b>B</b></button><button type="button" data-c="hl" title="标黄" aria-label="标黄"><mark>A</mark></button><button type="button" data-c="red" title="标红" aria-label="标红"><span class="rtr">A</span></button><button type="button" data-c="in" title="往里缩一级" aria-label="往里缩一级">⇥</button><button type="button" data-c="out" title="往外退一级" aria-label="往外退一级">⇤</button><span class="rtn"></span>`;
  el.before(bar);Object.assign(el,{contentEditable:'true',spellcheck:false});el.className='rte';el.style.minHeight=min+'px';el.setAttribute('role','textbox');el.setAttribute('aria-multiline','true');el.setAttribute('aria-label','正文');el.dataset.ph=ph;
  const put=v=>{el.innerHTML=rtHtml(v,look)||'<div><br></div>'};put(text);let cache=null;
  Object.defineProperty(el,'value',{configurable:true,get:()=>cache??(cache=rtText(el)),set:v=>{put(v);cache=null;tell()}});
  const tell=()=>{const v=el.value,n=(v.match(/【[^】\n]*】/g)||[]).length;bar.querySelector('.rtn').innerHTML=n?`还有 <b>${n}</b> 处【】需要你补充`:'';el.classList.toggle('mt',!v.trim());rtMark(el)};
  const blocks=()=>{const s=getSelection();if(!s.rangeCount)return [];const r=s.getRangeAt(0);return [...el.children].filter(d=>d.tagName==='DIV'&&r.intersectsNode(d))};
  bar.addEventListener('mousedown',e=>e.preventDefault());                 // 点按钮不丢掉选中的字
  bar.addEventListener('click',e=>{const b=e.target.closest('[data-c]');if(!b)return;const c=b.dataset.c;if(document.activeElement!==el)el.focus();
    if(c==='in'||c==='out'){blocks().forEach(d=>{const v=Math.max(0,Math.min(6,(+d.dataset.l||0)+(c==='in'?1:-1)));v?d.dataset.l=v:delete d.dataset.l})}
    else{document.execCommand('styleWithCSS',false,true);if(c==='bold')document.execCommand('bold');
      else{const k=c==='hl'?'backColor':'foreColor',v=String(document.queryCommandValue(k)),on=c==='hl'?/255, ?2\d\d, ?\d{1,3}\)/.test(v)&&!/255, ?255, ?255/.test(v):/rgb\((1[7-9]\d|2\d\d), ?\d{1,2}, ?\d{1,2}\)/.test(v);document.execCommand(k,false,on?(c==='hl'?'transparent':getComputedStyle(el).color):c==='hl'?'#ffff00':'#d00000')}}
    el.dispatchEvent(new Event('input',{bubbles:true}))});
  el.addEventListener('input',()=>{cache=null;if(!el.firstChild)el.innerHTML='<div><br></div>';tell()});
  el.addEventListener('paste',e=>{const t=(e.clipboardData||window.clipboardData).getData('text/plain');if(!t)return;e.preventDefault();       // 从 Excel 粘过来的是表格，其余只要文字
    const rows=t.replace(/\r/g,'').replace(/\n+$/,'').split('\n').map(l=>l.split('\t'));
    if(rows.length>1&&rows.every(r=>r.length>1&&r.length===rows[0].length))document.execCommand('insertHTML',false,rtHtml(rows.map(r=>'| '+r.map(c=>c.replace(/\|/g,'／').trim()).join(' | ')+' |').join('\n'),look)+'<div><br></div>');else document.execCommand('insertText',false,t)});
  tell();return el}
/* 【】标出来。浏览器不支持就不标，不影响编辑 */
function rtMark(el){if(!window.CSS||!CSS.highlights||!window.Highlight)return;const rs=[],w=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
  while(w.nextNode()){const n=w.currentNode;for(const m of n.data.matchAll(/【[^】\n]*】/g)){const r=new Range();r.setStart(n,m.index);r.setEnd(n,m.index+m[0].length);rs.push(r)}}CSS.highlights.set('todo',new Highlight(...rs))}
