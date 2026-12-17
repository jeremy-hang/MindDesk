/* 界面语言。原文写在各处代码里，这里在显示前按词库（lang/xx.txt）换成别的语言：只换整段完全一致的界面文字，
   邮件内容、正在输入的内容不动；词库里没有的显示原文。 */
let I18N=null;
const LANGS={zh:'中文',en:'English'};
const curLang=()=>{let l=null;try{l=localStorage.getItem('lang')}catch(e){}return LANGS[l]?l:/^zh/i.test(navigator.language||'zh')?'zh':'en'};
const i18nKey=s=>s.replace(/\d+(?:\.\d+)?/g,'#');
const trFill=(v,n,w)=>{let i=0,j=0;return v.replace(/[#*]/g,c=>c==='#'?n[i++]??'#':w[j++]??'*')};
const trOne=t=>{const k=i18nKey(t),n=t.match(/\d+(?:\.\d+)?/g)||[],v=I18N.get(k);if(v!==undefined)return trFill(v,n,[]);
  for(const [re,o] of I18N.any){const m=re.exec(t);if(m)return trFill(o,m.slice(1).filter(x=>/^\d/.test(x)),m.slice(1).filter(x=>!/^\d/.test(x)).map(x=>I18N.get(i18nKey(x))===undefined?x:trOne(x)))}return null};
function trText(s){if(!I18N||!/[\u4e00-\u9fff（）]/.test(s))return s;const t=s.trim(),v=trOne(t);if(v!==null)return s.replace(t,()=>v);
  return / · /.test(t)?s.replace(t,()=>t.split(' · ').map(x=>trOne(x.trim())??x).join(' · ')):s}                    // 「何总 · 今天 09:30」这种拼起来的，分段换
const I_SKIP='script,style,textarea,.mhtml,.wbm-b,.bub,[contenteditable],[data-raw]';
const I_ATTR=['placeholder','title','aria-label'];
function trNode(n){if(n.nodeType===3){const p=n.parentElement;if(!p||p.closest(I_SKIP))return;const v=trText(n.nodeValue);if(v!==n.nodeValue)n.nodeValue=v;return}
  if(n.nodeType!==1||n.matches('script,style'))return;
  for(const e of [n,...n.querySelectorAll('[placeholder],[title],[aria-label]')])for(const a of I_ATTR)if(e.hasAttribute(a)){const o=e.getAttribute(a),v=trText(o);if(v!==o)e.setAttribute(a,v)}
  const w=document.createTreeWalker(n,NodeFilter.SHOW_TEXT);let x;while(x=w.nextNode())trNode(x)}
function parseLang(text){const m=new Map();m.any=[];for(const l of text.split('\n')){if(/^# (界面|加)/.test(l))continue;const i=l.indexOf(' = ');if(i<1)continue;const k=l.slice(0,i).trim(),v=l.slice(i+3).trim();
  if(k.includes('*'))m.any.push([new RegExp('^'+k.replace(/[.+?^${}()|[\]\\]/g,'\\$&').replace(/\*/g,'([^\\d].*?)').replace(/#/g,'(\\d+(?:\\.\\d+)?)')+'$'),v]);else m.set(k,v)}return m}   // * 是任意文字（人名、主题）
async function startLang(){const l=curLang();document.documentElement.lang=l==='zh'?'zh-CN':l;if(l==='zh')return;
  try{const r=await fetch('/static/lang/'+l+'.txt');if(!r.ok)return;I18N=parseLang(await r.text())}catch(e){return}
  trNode(document.body);
  new MutationObserver(ms=>{for(const m of ms){if(m.type==='characterData')trNode(m.target);else if(m.type==='attributes')trNode(m.target);else m.addedNodes.forEach(trNode)}})
    .observe(document.body,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:I_ATTR})}
function setLang(l){try{localStorage.setItem('lang',l)}catch(e){}post('/api/lang',{lang:l}).then(()=>location.reload())}
startLang();
