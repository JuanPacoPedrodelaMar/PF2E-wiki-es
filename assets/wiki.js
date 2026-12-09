(()=>{const root=document.currentScript.dataset.root||"";
const norm=s=>s.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
const menu=document.querySelector(".menu"),side=document.getElementById("side");
menu&&menu.addEventListener("click",()=>{const o=side.classList.toggle("open");menu.setAttribute("aria-expanded",o)});
let idx=null;const q=document.getElementById("q"),res=document.getElementById("results");
async function load(){if(idx)return idx;try{const r=await fetch(root+"search.json");idx=(await r.json()).map(e=>[norm(e[0]+" "+e[1]),e])}catch(e){idx=[]}return idx}
q&&q.addEventListener("focus",load);
q&&q.addEventListener("input",async()=>{const t=norm(q.value.trim());res.innerHTML="";if(t.length<2)return;
const words=t.split(/\s+/),hits=[];for(const [k,e] of await load()){if(words.every(w=>k.includes(w))){hits.push(e);if(hits.length>=40)break}}
res.innerHTML=hits.length?hits.map(e=>`<li><a href="${root}${e[3]}">${e[0]}<small>${e[2]}${e[1]!==e[0]?" · "+e[1]:""}</small></a></li>`).join(""):"<li>Sin resultados. Prueba con el nombre en inglés.</li>"});
const f=document.getElementById("filter"),g=document.getElementById("grp");
function filt(){const t=norm(f.value.trim()),gv=g?g.value:"";document.querySelectorAll("table.list tbody tr").forEach(r=>{
r.hidden=!(norm(r.textContent).includes(t)&&(!gv||r.dataset.g===gv))})}
f&&f.addEventListener("input",filt);g&&g.addEventListener("change",filt);})();
