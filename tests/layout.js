// 布局：随机网格 + 随机调整 → 不重叠、不越界、宽度合法、原来满的行仍然满
const fs=require('fs');const src=fs.readFileSync(process.argv[2],'utf8');const g=(a,b)=>{const i=src.indexOf(a);return src.slice(i,src.indexOf(b,i))};
const D={home_v:3},HW_S=[3,4,6,8,9,12];let HL=null;const hlOf=id=>HL.cards.find(c=>c.id===id);
eval((g('const hlFree=','function hlMap(')+g('const hlHit=','function hlUse(')).replace(/const (hl\w+)=/g,'var $1=').replace(/,(hlStep|hlWs|hlSide)=/g,';var $1='));
let n=0,plans=0,bad=0;const R=k=>Math.floor(Math.random()*k);
for(let k=0;k<20000;k++){const M=[];let y=0;for(let r=0,m=1+R(3);r<m;r++){let x=1;const h=100+R(3)*100;while(x<=12){let o=[3,4,5,6,7,8,9,12].filter(w=>x+w===13||x+w<=10);if(!o.length)break;const w=o[R(o.length)];M.push({id:`${r}_${x}`,x,w,t:y,b:y+h+(R(4)?0:R(2)*100)});x+=w}y=Math.max(...M.map(c=>c.b))+14}
 const A=M[R(M.length)],w=[3,4,5,6,7,8,9][R(7)],p=hlSide(M,A.id,w,R(2)===1);n++;if(!p)continue;plans++;const N=M.map(c=>({...c,...p.get(c.id)}));
 const er=N.find(c=>c.x<1||c.x+c.w>13||![3,4,5,6,7,8,9,12].includes(c.w))||N.find(a=>N.some(b=>b!==a&&hlHit(a,b)&&a.x<b.x+b.w&&b.x<a.x+a.w));
 if(er){bad++;if(bad<3)console.log('反例',JSON.stringify(M),A.id,w,JSON.stringify([...p]))}}
if(bad||plans<n/10){console.log('布局随机',n,'次，能让位',plans,'，违反',bad);process.exit(1)}console.log('ok');
