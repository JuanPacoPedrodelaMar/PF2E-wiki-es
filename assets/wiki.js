(()=>{const root=document.currentScript.dataset.root||"";
const norm=s=>(s||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
/* tema */
const th=$(".theme");th&&th.addEventListener("click",()=>{const t=document.documentElement.dataset.theme==="light"?"dark":"light";document.documentElement.dataset.theme=t;try{localStorage.setItem("pf2e-wiki-theme",t)}catch(e){}});
/* menú lateral */
const side=$("#side"),scrim=$(".scrim"),q=$("#q"),res=$("#results"),btns=$$(".menu,.fab");
function setOpen(o){side.classList.toggle("open",o);scrim.hidden=!o;btns.forEach(b=>b.setAttribute("aria-expanded",o));if(o)setTimeout(()=>q&&q.focus(),220)}
btns.forEach(b=>b.addEventListener("click",()=>setOpen(!side.classList.contains("open"))));scrim&&scrim.addEventListener("click",()=>setOpen(false));
document.addEventListener("keydown",e=>{if(e.key==="Escape")setOpen(false);if(e.key==="/"&&!/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)){e.preventDefault();getComputedStyle($(".fab")).display!=="none"?setOpen(true):q.focus()}});
const here=location.pathname.split("/").slice(-2,-1)[0];$$(".nav a").forEach(a=>{if(a.getAttribute("href").split("/").slice(-2,-1)[0]===here)a.setAttribute("aria-current","page")});
/* índice de búsqueda y puntuación */
let IDX=null;async function load(){if(IDX)return IDX;const d=await (await fetch(root+"search.json")).json();
d.e.forEach(e=>{e.n1=norm(e[0]);e.n2=norm(e[1]);e.sn=norm(e[8])});IDX=d;return d}
function score(e,toks,full){let s=0;for(const n of [e.n1,e.n2]){let v=0;if(n===full)v=120;else if(n.startsWith(full))v=95;
else if(toks.every(t=>n.includes(t))){v=60;const w=n.split(/[\s\-'(),]+/);v+=toks.filter(t=>w.some(x=>x.startsWith(t))).length*8;v-=Math.floor(Math.min(n.length-full.length,40)/8)}
s=Math.max(s,v)}if(!s&&toks.every(t=>e.sn.includes(t)))s=25;if(!s)return 0;if(!e[7])s-=30;return s}
function search(d,query,f={}){const full=norm(query.trim()),toks=full.split(/\s+/).filter(Boolean),out=[];
for(const e of d.e){if(f.s!=null&&f.s!==""&&e[2]!=f.s)continue;if(f.r!=null&&f.r!==""&&e[5]!=f.r)continue;
if(f.t&&f.t.length&&!f.t.every(t=>e[4].includes(t)))continue;if(f.min!==""&&f.min!=null&&!(e[6]>=+f.min))continue;if(f.max!==""&&f.max!=null&&!(e[6]<=+f.max))continue;
const sc=toks.length?score(e,toks,full):(e[7]?1:0);if(sc>0||!toks.length)out.push([sc,e])}
out.sort((a,b)=>b[0]-a[0]||a[1][0].localeCompare(b[1][0],"es"));return out.map(x=>x[1])}
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
/* buscador lateral */
q&&q.addEventListener("focus",load);
q&&q.addEventListener("keydown",e=>{if(e.key==="Enter")location.href=root+"buscar/index.html?q="+encodeURIComponent(q.value)});
q&&q.addEventListener("input",async()=>{const v=q.value.trim();res.innerHTML="";if(norm(v).length<2)return;const d=await load(),hits=search(d,v).slice(0,10);
res.innerHTML=hits.map(e=>`<li><a href="${root}${e[3]}">${esc(e[0])}<small>${esc(d.s[e[2]])}${e[1]!==e[0]?" · "+esc(e[1]):""}${e[7]?"":" · por traducir"}</small></a></li>`).join("")+
`<li class="all"><a href="${root}buscar/index.html?q=${encodeURIComponent(v)}">Ver todos los resultados y filtros →</a></li>`});
/* selector de rasgos con el mismo aspecto que en las páginas */
function picker(sel){const wrap=document.createElement("div");wrap.className="tpick";const btn=document.createElement("button");btn.type="button";btn.className="tpick-btn";btn.textContent=sel.options[0].text;
const pop=document.createElement("div");pop.className="tpick-pop";pop.hidden=true;const fi=document.createElement("input");fi.type="search";fi.placeholder="Filtrar rasgos…";const grid=document.createElement("div");grid.className="tpick-grid";
[...sel.options].slice(1).forEach(o=>{const b=document.createElement("button");b.type="button";b.className="trait"+(o.value==="legacy"?" r-legacy":"");b.textContent=o.text;b.dataset.n=norm(o.text);
b.onclick=()=>{sel.value=o.value;sel.dispatchEvent(new Event("change"));pop.hidden=true};grid.appendChild(b)});
fi.oninput=()=>{const t=norm(fi.value);grid.querySelectorAll("button").forEach(b=>b.hidden=!b.dataset.n.includes(t))};
btn.onclick=()=>{pop.hidden=!pop.hidden;if(!pop.hidden){fi.value="";fi.oninput();fi.focus()}};
document.addEventListener("click",e=>{if(!wrap.contains(e.target))pop.hidden=true});pop.addEventListener("keydown",e=>{if(e.key==="Escape"){pop.hidden=true;btn.focus()}});
pop.append(fi,grid);wrap.append(btn,pop);sel.hidden=true;sel.after(wrap)}
/* chips de rasgos */
function chipper(sel,box,onChange){const chosen=new Map();picker(sel);sel.addEventListener("change",()=>{if(sel.value){chosen.set(sel.value,sel.options[sel.selectedIndex].text);sel.value="";draw()}});
function draw(){box.innerHTML="";chosen.forEach((l,v)=>{const b=document.createElement("button");b.className="chip trait"+(v==="legacy"?" r-legacy":"");b.textContent=l;b.title="Quitar filtro";b.onclick=()=>{chosen.delete(v);draw()};box.appendChild(b)});onChange()}
return ()=>[...chosen.keys()]}
/* buscadores de listas (ascendencias, dotes, clases…) */
$$(".finder").forEach(fd=>{const fq=fd.querySelector(".fq"),fr=fd.querySelector(".fr"),ft=fd.querySelector(".ft"),fg=fd.querySelector(".fg"),fk=fd.querySelector(".fk"),cnt=fd.querySelector(".fcount");
const items=[...fd.querySelectorAll("tr[data-n],.card[data-n]")];let traits=()=>[];
const run=()=>{const toks=norm(fq.value).split(/\s+/).filter(Boolean),r=fr?fr.value:"",g=fg?fg.value:"",k=fk?fk.value:"",tt=traits();let n=0;
items.forEach(it=>{const ts=it.dataset.t.split(" ");const ok=toks.every(t=>it.dataset.n.includes(t))&&(!r||it.dataset.r===r)&&(!g||it.dataset.g===g)&&(!k||it.dataset.k===k)&&tt.every(t=>ts.includes(t));it.hidden=!ok;if(ok)n++});
fd.querySelectorAll(".cardgroup,.pendgroup").forEach(sec=>sec.hidden=![...sec.querySelectorAll("[data-n]")].some(x=>!x.hidden));
cnt.textContent=(toks.length||r||g||k||tt.length)?`${n} de ${items.length} resultados`:""};
if(ft)traits=chipper(ft,fd.querySelector(".chips"),run);fq.addEventListener("input",run);[fr,fg,fk].forEach(x=>x&&x.addEventListener("change",run))});
/* filtros simples (rasgos, glosario) */
$$(".tfilter").forEach(f=>{const scope=f.closest("section")||f.closest("article");f.addEventListener("input",()=>{const t=norm(f.value.trim());scope.querySelectorAll("table.list tbody tr").forEach(r=>r.hidden=!norm(r.textContent).includes(t))})});
/* tablas ordenables */
$$("table.sortable").forEach(tb=>tb.querySelectorAll("th").forEach((th,i)=>th.addEventListener("click",()=>{const asc=th.getAttribute("aria-sort")!=="ascending";
tb.querySelectorAll("th").forEach(h=>h.removeAttribute("aria-sort"));th.setAttribute("aria-sort",asc?"ascending":"descending");
const body=tb.tBodies[0],rows=[...body.rows],val=r=>{const c=r.cells[i];return c.dataset.v!==undefined?+c.dataset.v:norm(c.textContent)};
rows.sort((a,b)=>{const x=val(a),y=val(b);return (x>y?1:x<y?-1:0)*(asc?1:-1)});rows.forEach(r=>body.appendChild(r))})));
/* pestañas activas */
const tabs=$$(".tabs a[href^='#']");if(tabs.length&&"IntersectionObserver"in window){const io=new IntersectionObserver(es=>es.forEach(en=>{if(en.isIntersecting)tabs.forEach(a=>a.classList.toggle("on",a.getAttribute("href")==="#"+en.target.id))}),{rootMargin:"-40% 0px -55% 0px"});tabs.forEach(a=>{const s=$(a.getAttribute("href"));s&&io.observe(s)})}
/* página de búsqueda general */
const gq=$("#gq");if(gq){const gs=$("#gs"),gr=$("#gr"),gt=$("#gt"),mn=$("#gmin"),mx=$("#gmax"),out=$("#gres"),cnt=$("#gcount"),more=$("#gmore");let shown=50,list=[],traits=()=>[];
load().then(d=>{d.s.forEach((s,i)=>gs.add(new Option(s,i)));d.t.map((t,i)=>[t,i]).sort((a,b)=>a[0].localeCompare(b[0],"es")).forEach(([t,i])=>gt.add(new Option(t,i)));
traits=chipper(gt,$("#gchips"),run);const p=new URLSearchParams(location.search);if(p.get("q"))gq.value=p.get("q");run()});
function run(){if(!IDX)return;const has=gq.value.trim()||gs.value||gr.value||traits().length||mn.value||mx.value;if(!has){out.innerHTML="";cnt.textContent="Escribe algo o elige un filtro.";more.hidden=true;return}
list=search(IDX,gq.value,{s:gs.value,r:gr.value,t:traits().map(Number),min:mn.value,max:mx.value});shown=50;draw()}
function draw(){const d=IDX;cnt.textContent=`${list.length} resultados`;out.innerHTML=list.slice(0,shown).map(e=>`<li class="${e[7]?"":"pend"}"><a href="${root}${e[3]}">${esc(e[0])}</a>
<div class="meta2">${esc(d.s[e[2]])}${e[6]!=null?" · nivel "+e[6]:""}${e[1]!==e[0]?" · <i>"+esc(e[1])+"</i>":""}${e[4].length?" · "+e[4].slice(0,6).map(i=>esc(d.t[i])).join(", "):""}</div>${e[8]?`<p${e[7]?"":' lang="en"'}>${esc(e[8])}</p>`:""}</li>`).join("");more.hidden=list.length<=shown}
let tm;const deb=()=>{clearTimeout(tm);tm=setTimeout(run,150)};[gq,mn,mx].forEach(x=>x.addEventListener("input",deb));[gs,gr].forEach(x=>x.addEventListener("change",run));more.onclick=()=>{shown+=50;draw()}}
})();
