"use strict";
const $ = id => document.getElementById(id);
const dialog = document.querySelector("dialog");
const map = $("roads");
let state, edges=[], box=[0,0,1332,1318], drag;
const txt=(id,v)=>$(id).textContent=v??"—";
const get=async url=>{
  const res=await fetch(url,{cache:"no-store"});
  if(!res.ok) throw Error("Panel disconnected. Restart the launcher.");
  return res.json();
};
function view(){map.setAttribute("viewBox",box.join(" "))}
function zoom(k){
  const [x,y,w,h]=box;
  if(w*k<80||w*k>2400)return;
  const selected=edges.find(e=>e.id===$("segment").value);
  const [cx,cy]=k<1&&selected?selected.points[Math.floor(selected.points.length/2)]:[x+w/2,y+h/2];
  box=[cx-w*k/2,cy-h*k/2,w*k,h*k];view();
}
$("plus").onclick=()=>zoom(.75);
$("minus").onclick=()=>zoom(4/3);
$("reset").onclick=()=>{box=[0,0,1332,1318];view()};
map.onpointerdown=e=>{drag=[e.clientX,e.clientY,...box];map.setPointerCapture(e.pointerId)};
map.onpointermove=e=>{
  if(!drag)return;
  const [a,b,x,y,w,h]=drag,s=Math.max(w/map.clientWidth,h/map.clientHeight);
  box=[x+(a-e.clientX)*s,y+(b-e.clientY)*s,w,h];view();
};
map.onpointerup=e=>{
  if(drag&&Math.hypot(e.clientX-drag[0],e.clientY-drag[1])<5){
    const id=document.elementFromPoint(e.clientX,e.clientY)?.dataset.id;
    if(id){$("segment").value=id;paint()}
  }
  drag=null;
};
map.onpointercancel=()=>drag=null;
function paint(){
  if(!state||!edges.length)return;
  const id=$("segment").value, active=state.sumo||state.status==="Preview";
  let highlight;
  for(const edge of edges){
    const n=state.volumes[edge.id]||0;
    const selected=edge.id===id;
    edge.path.setAttribute("stroke",selected?"#fff":!active||!n?"#52758b":n>5?"#ff866d":n>2?"#ffcc64":"#40d7b2");
    edge.path.setAttribute("stroke-width",selected?15:5+edge.lanes*2);
    if(selected){
      highlight=edge.path;
      txt("road",edge.id+" · "+Math.round(edge.length)+" m");
      txt("volume",active?n+" vehicles":"SUMO offline");
    }
  }
  if(highlight&&map.lastChild!==highlight)map.append(highlight);
  txt("legend",active?"N ↑   ·   Green 1–2   /   Amber 3–5   /   Red 6+":"N ↑   ·   Road geometry only");
}
$("segment").onchange=paint;
get("/api/network").then(data=>{
  edges=data.edges;
  for(const points of data.buildings){
    const block=document.createElementNS(map.namespaceURI,"polygon");
    block.setAttribute("points",points.join(" "));
    block.setAttribute("fill","#24445a");
    map.append(block);
  }
  for(const edge of edges){
    const path=document.createElementNS(map.namespaceURI,"path");
    path.setAttribute("d","M"+edge.points.join(" L"));
    path.dataset.id=edge.id;
    edge.path=path;map.append(path);
    $("segment").add(new Option(edge.id,edge.id));
  }
  $("segment").value=document.body.dataset.edge;paint();
});
function plot(){
  const rows=state.rows, end=rows.at(-1)?.sec||0;
  const start=Math.max(0,end-Number($("period").value)+1);
  const series=rows.filter(r=>r.sec>=start);
  const pred=state.prediction;
  const max=Math.max(10,Math.ceil(Math.max(pred?.count||0,...series.map(r=>r.count))/10)*10);
  const x=t=>34+412*(t-start)/(end-start+15), y=n=>140-125*n/max;
  let html='<g font-size="11" fill="#536d7d">';
  for(let i=0;i<=4;i++){
    const n=max*i/4;
    html+='<path stroke="#e1ebee" d="M34 '+y(n)+'H450"/><text x="3" y="'+(y(n)+4)+'">'+n+'</text>';
  }
  if(series.length){
    const pts=series.map(r=>x(r.sec)+","+y(r.count)).join(" ");
    const here=x(end)+","+y(series.at(-1).count);
    html+='<polygon fill="#dcf6ef" points="34,140 '+pts+' '+x(end)+',140"/><polyline fill="none" stroke="#008577" stroke-width="2.5" points="'+pts+'"/>';
    html+='<circle fill="#008577" r="4" cx="'+x(end)+'" cy="'+y(series.at(-1).count)+'"/>';
    if(pred)html+='<polyline fill="none" stroke="#008577" stroke-dasharray="4 4" stroke-width="2.5" points="'+here+' 446,'+y(pred.count)+'"/><circle cx="446" cy="'+y(pred.count)+'" r="4" fill="#008577"/>';
    html+='<text x="34" y="159">'+start+'s</text><text x="430" y="159">+15s</text>';
    if(end-start>3)html+='<text x="'+(x(end)-16)+'" y="159">'+end+'s</text>';
  }
  $("plot").innerHTML=html+"</g>";
}
$("period").onchange=plot;
function render(){
  const s=state, r=s.rows.at(-1), pred=s.prediction;
  txt("status",s.status);txt("info",s.source+"   /   "+s.tracker+"   /   "+(r?.sec??0)+" s");
  txt("count",r?.count);txt("level",r?.level);$("level").className=r?.level||"";
  txt("density",r?r.density+"%":null);document.querySelector("progress").value=r?.density||0;
  txt("incoming",r?.incoming);txt("outgoing",r?.outgoing);
  txt("predict",pred?.count);txt("future",pred?.level||(s.busy?"Learning":"Unavailable"));$("future").className=pred?.level||"";
  txt("fps",r?r.fps+" FPS":"");txt("mode",s.frame?(s.busy?"Tracked":"Last frame"):"Offline");
  txt("sim",s.status==="Preview"?"Synthetic preview · No camera connected":s.sumo?"SUMO · "+(r?.speed?.toFixed(1)??"—")+" m/s · "+(r?.wait?.toFixed(1)??"—")+" s wait":"SUMO off");
  $("frame").hidden=!s.frame;$("empty").hidden=s.frame;
  txt("empty",s.busy?s.status+"…":"Start a session to view tracked vehicles.");
  txt("run",s.busy?"■  Stop session":"▶  Start session");$("run").classList.toggle("stop",s.busy);
  $("run").disabled=s.status==="Stopping";
  for(const a of document.querySelectorAll(".buttons a"))a.classList.toggle("disabled",!r);
  $("notice").hidden=!s.error;txt("notice",s.error);
  plot();paint();
}
async function poll(){
  try{state=await get("/api/state");render()}
  catch(e){$("notice").hidden=false;txt("notice",e.message)}
  setTimeout(poll,900);
}
async function preview(){
  if(state?.frame&&(!$("frame").src||state.busy||$("frame").dataset.phase!==state.status)){
    $("frame").dataset.phase=state.status;
    $("frame").src="/frame?t="+Date.now();
  }
  if(!state?.frame)$("frame").removeAttribute("src");
  setTimeout(preview,160);
}
async function post(url,data){
  const res=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json","X-Panel":document.body.dataset.token},body:JSON.stringify(data)});
  if(!res.ok)throw Error("Could not update the session. Check the input and try again.");
  state=await get("/api/state");render();
}
function inputs(){
  $("picker").hidden=$("source").value!=="file";
  $("go").disabled=!$("picker").hidden&&!$("video").value;
}
$("source").onchange=inputs;
$("close").onclick=()=>dialog.close();
$("run").onclick=async()=>{
  if(state?.busy)return post("/stop",{});
  const files=await get("/api/videos");
  $("video").replaceChildren(...files.map(v=>new Option(v,v)));
  if(!files.length)$("video").add(new Option("Add a file to videos/ and reopen",""));
  inputs();dialog.showModal();
};
$("settings").onsubmit=async e=>{
  e.preventDefault();dialog.close();
  await post("/start",{source:$("source").value,video:$("video").value,tracker:$("tracker").value,sumo:$("sumo").checked,sender:$("sender").checked});
};
function clock(){txt("clock","Tripoli  ·  "+new Date().toLocaleTimeString("en-GB",{timeZone:"Africa/Tripoli"}))}
clock();setInterval(clock,1000);poll();preview();
