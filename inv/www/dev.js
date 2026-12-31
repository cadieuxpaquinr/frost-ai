const $ = s => document.querySelector(s);
const labels = {decode:"Decoding",sample:"Sampling",ocr:"OCR",arms:"Arms",pose:"Pose",probe:"Blur & light",hands:"Hands", detect:"Grounding DINO", barcode:"ZXing",visual:"Marqo L",ocr_cpu:"OCR · CPU",crop:"OCR crops",ocr_det:"Text detection",ocr_rec:"Text recognition"};
let state, currentPreview, revision, starting=false, uploading=false;
const thumbnails=new Map();
const url=key=>thumbnails.get(key)||"/api/image/"+key;

function message(value) {
  text($("#notice"),value);
  $("#notice").hidden=!value;
}
async function api(path,options) {
  const response=await fetch("/api/"+path,options);
  const data=await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed");
  return data;
}
function zoom(src) {
  $("dialog img").src=src;
  $("dialog").showModal();
}
$("#inset").onclick=()=>zoom($("#inset img").src);
$("#frame").onclick=e=>{
  if(!desk.hit(e)) zoom($("canvas").toDataURL());
};
function preview(p) {
  // A final overlay can reuse the provisional JPEG. SSE preserves the
  // preview object until the next overlay arrives.
  if (!p || currentPreview===p) return;
  currentPreview=p;
  const image=new Image();
  image.onload=()=>{
    if (currentPreview!==p) return;
    const canvas=$("canvas");
    canvas.width=image.naturalWidth;
    canvas.height=image.naturalHeight;
    const ctx=canvas.getContext("2d"),w=canvas.width,h=canvas.height;
    ctx.drawImage(image,0,0);
    const unit=Math.max(w,h)/22;
    ctx.font="bold "+unit*.68+"px sans-serif";
    ctx.textAlign="center";
    ctx.textBaseline="middle";
    const markers=[];
    $("#labels").replaceChildren(...p.boxes.map((item,i)=>{
      const [l,t,r,b]=item.box;
      const color=item.hidden?"#ffbb6c":"#67ddff";
      ctx.strokeStyle=color;
      ctx.lineWidth=unit/12;
      ctx.setLineDash(item.hidden?[unit*.25,unit*.15]:[]);
      ctx.strokeRect(l*w,t*h,(r-l)*w,(b-t)*h);
      const x=Math.max(0,Math.min(w-unit,l*w));
      let y=Math.max(0,Math.min(h-unit,t*h));
      while (markers.some(([a,b])=>Math.abs(x-a)<unit && Math.abs(y-b)<unit) && y+2*unit<h) y+=unit;
      markers.push([x,y,color,i+1]);
      const li=document.createElement("li"),badge=document.createElement("b"),line=document.createElement("div"),sku=document.createElement("span");
      badge.textContent=i+1;
      sku.textContent=item.sku||"Unidentified";
      line.append(sku,(item.hidden?"Hidden · ":"")+item.name);
      li.classList.toggle("hidden",item.hidden);
      li.append(badge,line);
      li.onclick=()=>desk.select(i);
      if(desk.enabled()){
        li.tabIndex=0;
        li.onkeydown=e=>{if(e.key==="Enter") desk.select(i);};
      }
      return li;
    }));
    for (const [x,y,color,n] of markers) {
      ctx.fillStyle=color;
      ctx.fillRect(x,y,unit,unit);
      ctx.fillStyle="#071521";
      ctx.fillText(n,x+unit/2,y+unit/2);
    }
    desk.view(p,markers);
    text($("#caption"),p.name+" · "+(p.final?"Final":"Preview"));
    canvas.hidden=false;
    $("#frame span").hidden=true;
    $("#frame").disabled=false;
  };
  image.onerror=()=>{if (currentPreview===p) currentPreview=null;};
  image.src=url(p.image);
}
function choosePreview() {
  const key=$("#history").value;
  preview(state.clips.find(c=>c.image===key)||state.preview);
}
$("#history").onchange=choosePreview;
function text(node,value){
  const next=String(value);
  if(node.textContent!==next)node.textContent=next;
}
const reducedMotion=matchMedia("(prefers-reduced-motion: reduce)");
function newInput(job,last){
  return job && (job.id!==last?.id || job.image!==last?.image);
}
function pulse(button){
  // Keep busy tied to actual occupancy. The overlay also catches short jobs
  // whose start and finish arrived together, without forcing a layout read.
  if(reducedMotion.matches)return;
  if(!button.flash){
    const overlay=document.createElement("i");
    overlay.className="activityFlash";
    button.append(overlay);
    button.flash=overlay.animate([{opacity:1},{opacity:0}],{duration:180,easing:"ease-out"});
  }else{
    button.flash.currentTime=0;
    button.flash.play();
  }
}
function tiles(parent,jobs,slots,previous) {
  const empty=!slots&&!jobs.length;
  if(empty){
    if(parent.childElementCount||!parent.textContent)text(parent,"–");
    return;
  }
  if(!parent.childElementCount)parent.textContent="";
  while(parent.childElementCount>jobs.length)parent.lastElementChild.remove();
  jobs.forEach((job,i)=>{
    const key=slots?job?.image:job;
    const name=(slots?"Slot ":"Queued ")+(i+1);
    let btn=parent.children[i];
    if(!btn){
      btn=document.createElement("button");
      btn.type="button";
      btn.innerHTML='<img alt="" hidden><span></span>';
      btn.lastChild.textContent=i+1;
      btn.onclick=()=>zoom(btn.firstChild.src);
      parent.append(btn);
    }
    if(previous && newInput(job,previous[i]))pulse(btn);
    const active=!!job?.busy;
    if(btn.active!==active){
      btn.active=active;
      btn.className=slots?(active?"busy":"last"):"";
      btn.title=name+(slots?(active?" · Active":" · Idle"):"");
      btn.setAttribute("aria-label",btn.title);
    }
    if(btn.imageKey===key && btn.initialized)return;
    btn.initialized=true;
    btn.imageKey=key;
    const img=btn.firstChild;
    btn.disabled=img.hidden=!key;
    if(key) img.src=url(key);
    else img.removeAttribute("src");
  });
}
function disabled() {
  const locked=!!(starting||state?.running);
  const servicesLocked=locked||uploading||!!server?.restarting;
  for(const el of document.querySelectorAll(".service")){
    if(el.disabled!==servicesLocked)el.disabled=servicesLocked;
  }
  if($("#full").disabled!==locked)$("#full").disabled=locked;
  const noVideo=locked||!$("#videos").value;
  if($("#run").disabled!==noVideo)$("#run").disabled=noVideo;
  if($("#upload").disabled!==uploading)$("#upload").disabled=uploading;
}
function camera(bytes){
  const button=$("#inset");
  button.disabled=!bytes;
  button.setAttribute("aria-label",bytes?"Enlarge live camera image":"no stream");
  if(bytes)button.firstChild.src="data:image/jpeg;base64,"+bytes;
  else button.firstChild.removeAttribute("src");
}
let clockTimer;
function syncClock(s){
  clearTimeout(clockTimer);
  const start=performance.now();
  function tick(){
    const drift=s.running?(performance.now()-start)/1000:0;
    const draining=s.phase==="Draining";
    text($("#post"),((s.post_close||0)+(draining?drift:0)).toFixed(2)+"s");
    const t=Math.floor(s.elapsed+drift);
    text($("#elapsed"),[Math.floor(t/3600),Math.floor(t/60)%60,t%60].map(n=>String(n).padStart(2,"0")).join(":"));
    if(s.running)clockTimer=setTimeout(tick,draining?50:200);
  }
  tick();
}
function render(s) {
  const previous=state;
  if (s.run!==state?.run || s.generation!==state?.generation) {
    desk.reset();
    $("#stages").replaceChildren();
    currentPreview=null;
    $("#frame").disabled=true;
    $("canvas").hidden=true;
    $("#frame span").hidden=false;
    $("#labels").replaceChildren();
    text($("#caption"),"Waiting for a frame");
    $("#history").selectedIndex=0;
    revision=null;
  }
  const source=$("#source");
  const signature=JSON.stringify(s.sources);
  if(source.dataset.signature!==signature){
    const pick=source.value;
    source.replaceChildren(new Option("Follow active inference","auto"),new Option("Dev replay","dev"),
      ...Object.entries(s.sources||{}).map(([key,name])=>new Option(name+" · "+key.slice(-5),key)));
    source.value=pick==="dev"||s.sources?.[pick]?pick:"auto";
    source.dataset.signature=signature;
  }
  if(s.camera!==previous?.camera||s.camera&&$("#inset").disabled)camera(s.camera);
  state=s;
  disabled();
  syncClock(s);
  if(s.server && (s.server!==previous?.server || s.running!==previous?.running))showServer(s.server);
  text($("#phase"),s.phase);
  $("#phase").classList.toggle("running",s.running);
  text($("#current"),s.name ? s.index+" / "+s.total+" · "+s.name : "");
  if(s.error) message(s.error);
  if(revision!==s.clips.length) {
    const pick=$("#history").value;
    $("#history").replaceChildren(new Option("Latest view",""),...s.clips.map(p=>new Option(p.name,p.image)));
    $("#history").value=pick;
    revision=s.clips.length;
  }
  choosePreview();
  if(previous?.lookups!==s.lookups||previous?.phase!==s.phase)lookupGraph(s);
  desk.update(s,previous);
  for(const el of [...$("#stages").children]) {
    if (!(el.id.slice(6) in s.stages)) el.remove();
  }
  for(const [key,stage] of Object.entries(s.stages)) {
    if(stage===previous?.stages[key])continue;
    let row=$("#stage-"+key);
    if (!row) {
      row=$("#stage").content.firstElementChild.cloneNode(true);
      row.id="stage-"+key;
      row.querySelector("h2").textContent=labels[key]||key;
      $("#stages").append(row);
    }
    const find=q=>row.querySelector(q);
    text(find(".rates strong"),stage.actual);
    text(find(".rates b"),stage.mean.toFixed(2));
    for(const [name,ms] of [["latest",stage.latest_ms],["average",stage.mean_ms],["p95",stage.p95_ms]]){
      const output=find("."+name);
      text(output,ms==null?"–":String(+ms.toFixed(ms>=100?0:ms>=10?1:2)));
      output.title=ms==null?"No completed requests":ms+" ms";
    }
    if(key==="decode"||key==="sample"){
      const decoding=key==="decode";
      const unit=decoding?"batch":"frame";
      row.title=decoding?"Decoder reads between sampled frames. Rates and P95 are per batch.":"Selected frames saved for analysis. Rates and P95 are per frame.";
      text(find(".slotsLabel"),stage.frames+" "+(decoding?"decoded":"saved"));
      if(decoding){
        find(".slotsLabel").title=stage.count+" batches";
        const backend=stage.slots[0]?.backend;
        text(find("h2"),backend?"Decoding · "+backend.toUpperCase():"Decoding");
      }
      text(find(".queueLabel"),"Total work");
      text(find(".queue"),(stage.work_ms/1000).toFixed(2)+" s");
      find(".rates").title="Live and mean "+(decoding?"batches":"frames")+" per second · P95 per "+unit;
      tiles(find(".slots"),stage.slots,true,s.running && previous?.run===s.run && previous.stages[key]?.slots);
      continue;
    }
    if (key==="probe") {
      const slot=stage.slots[0];
      text(find("h2"),slot?.backend?"Blur & light · "+slot.backend.toUpperCase():"Blur & light");
      const verdict=slot?.busy ? "Checking" : ({pass:"Passed",blur:"Blur",light:"Exposure"})[slot?.verdict] || "Waiting";
      text(find(".slotsLabel"),stage.count+" checked · "+verdict);
      text(find(".queueLabel"),"Rejected");
      const counts=stage.verdicts || {};
      text(find(".queue"),(counts.blur||0)+" blur · "+(counts.light||0)+" light");
      tiles(find(".slots"),stage.slots,true,s.running && previous?.run===s.run && previous.stages[key]?.slots);
      continue;
    }
    text(find(".slotsLabel"),"Slots "+stage.slots.filter(x=>x?.busy).length+"/"+stage.slots.length+" · "+stage.count+" done");
    text(find(".queueLabel"),"Queued "+stage.waiting);
    tiles(find(".slots"),stage.slots,true,s.running && previous?.run===s.run && previous.stages[key]?.slots);
    tiles(find(".queue"),stage.queue,false);
  }
}
async function videos(selected) {
  const list=await api("videos");
  $("#videos").replaceChildren(...list.map(name=>new Option(name,name)));
  if(selected) $("#videos").value=selected;
  disabled();
}
async function start(video) {
  starting=true;disabled();message("");
  try {
    await api("run",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({video})});
    $("#history").selectedIndex=0;
    $("#source").value="auto";
    follow();
  } catch(e) {message(e.message);}
  finally {starting=false;disabled();}
}
$("#full").onclick=()=>start(null);
$("#run").onclick=()=>start($("#videos").value);
$("#upload").onclick=()=>$("#file").click();
$("#file").onchange=async e=>{
  const file=e.target.files[0];
  if(!file) return;
  uploading=true;disabled();message("Uploading "+file.name+"…");
  try {
    const result=await api("upload",{method:"POST",headers:{"Content-Type":"application/octet-stream","X-Frost-Filename":encodeURIComponent(file.name)},body:file});
    await videos(result.video);
    message(result.video+" is ready to run.");
  } catch(e) {message(e.message);}
  finally {e.target.value="";uploading=false;disabled();}
};
let stream,frameRequest;
function follow(){
  stream?.close();
  clearTimeout(clockTimer);
  cancelAnimationFrame(frameRequest);
  frameRequest=null;
  if(document.hidden)return;
  const source=$("#source").value||"auto";
  let snapshot;
  stream=new EventSource("/api/updates?source="+encodeURIComponent(source));
  stream.onmessage=event=>{
    const patch=JSON.parse(event.data);
    if(patch.reset){
      snapshot={stages:{}};
      thumbnails.clear();
    }
    for(const [key,bytes] of Object.entries(patch.images||{})){
      thumbnails.set(key,"data:image/jpeg;base64,"+bytes);
      if(thumbnails.size>256)thumbnails.delete(thumbnails.keys().next().value);
    }
    delete patch.images;
    const stages={...snapshot.stages};
    for(const [key,value] of Object.entries(patch)){
      if(key.startsWith("stage."))stages[key.slice(6)]=value;
      else snapshot[key]=value;
    }
    snapshot.stages=stages;
    // Coalesce a backlog into a single paint when the browser catches up.
    if(!frameRequest)frameRequest=requestAnimationFrame(()=>{
      frameRequest=null;
      render({...snapshot});
    });
  };
  stream.onerror=()=>{
    clearTimeout(clockTimer);
    showServer(null);
    camera(null);
    text($("#phase"),"Reconnecting…");
  };
}
$("#source").onchange=follow;
document.addEventListener("visibilitychange",follow);
window.addEventListener("pagehide",()=>stream?.close());
window.addEventListener("pageshow",e=>{if(e.persisted)follow();});
videos().catch(e=>message(e.message));
follow();

let plotSignature;
function lookupGraph(s) {
  const data = s.lookups;
  const signature = JSON.stringify([data,s.running,s.phase]);
  if (plotSignature === signature) return;
  plotSignature = signature;
  const plot = $("#plot");
  text($("#plotEnd"),s.running ? "Now" : "End");
  if (!data) {
    plot.textContent = s.running || !s.run ? "Waiting for lookups" : "No lookup data for this run";
    $(".lookups").querySelectorAll("output, b").forEach(el => el.textContent = "–");
    text($("#scale"),"");
    text($("#interval"),"Per run");
    return;
  }
  const {totals, bins, width} = data;
  for (const [kind, stats] of Object.entries(totals)) {
    $("#" + kind + "Count").textContent = stats.count;
    if (kind !== "vector") $("#" + kind + "Hits").textContent = stats.hits;
  }
  text($("#inventoryTotal"),totals.barcode.count + totals.candidate.count);
  text($("#catalogTotal"),totals.catalog.count + totals.vector.count);
  const peak = Math.max(...bins.map(([a,b]) => a+b));
  text($("#scale"),"Peak " + peak);
  text($("#interval"),width + "s bars");
  if(!peak){text(plot,"No lookups yet");return;}
  if(!plot.childElementCount)plot.textContent="";
  while(plot.childElementCount>bins.length)plot.lastElementChild.remove();
  bins.forEach(([inventory,catalog],i)=>{
    let bar=plot.children[i];
    if(!bar){
      bar=document.createElement("div");
      bar.innerHTML="<span></span><span></span>";
      plot.append(bar);
    }
    bar.title = "From " + i*width + "s · Inventory " + inventory + " · Catalog " + catalog;
    bar.children[0].style.height=(100*inventory/peak)+"%";
    bar.children[1].style.height=(100*catalog/peak)+"%";
  });
}

let server, pendingBoot, editing=false;
function showServer(data){
  if(data){
    if(pendingBoot && pendingBoot!==data.boot) return location.reload();
    const profile=$("#profile");
    if(!editing && (server?.revision!==data.revision || String(server?.profiles)!==String(data.profiles))){
      const names=[...new Set([...data.profiles,data.profile])];
      profile.replaceChildren(...names.map(name=>new Option(name,name)));
      profile.value=data.profile;
      profile.title=data.override?"Overridden by FROST_PROFILE="+data.override:"Switch master profile";
    }
    profile.disabled=editing||!!data.restarting;
    for(const id of ["frost","triton"]){
      const el=$("#"+id),busy=data.restarting===id;
      text(el.querySelector("small"),busy?"Restarting":data[id]);
      el.classList.toggle("online",!busy && ["Ready","Online"].includes(data[id]));
      el.disabled=!!data.restarting||state?.running||uploading;
    }
    const a=data.azure;
    $("#azure").hidden=!a;
    if(a){
      $("#triton").disabled=true;
      profile.disabled=true;
      text($("#azure summary"),a.roles ? `AKS · ${a.profile} · CAD ${a.cad_per_hour.toFixed(2)}/h · ~$${a.cost} since broker start` : "AKS · offline");
      text($("#azure div"),Object.entries(a.roles||{}).map(([name,r])=>{
        const pods=r.ready.map(ip=>ip+(r.busy.includes(ip)?" busy":" idle")+(ip in a.gpu?` (${a.gpu[ip]}% GPU)`:""));
        return `${name} · ${pods.length}/${a.target[name]} ready/target · ${r.queued} waiting · oldest ${r.oldest.toFixed(2)}s · ${r.rps.toFixed(1)} req/s\n${pods.join(" · ")}`;
      }).join("\n"));
      for(const [label,row] of Object.entries(a.results||{})){
        const summary=row.detect ? `${row.detect} detector + ${row.visual} visual` : `${row.elapsed.toFixed(1)}s`;
        $("#azure div").append(`\n${label} · ${summary} · ~CAD ${row.cost.toFixed(4)}/suite`);
      }
      text($("#azure small"),"Targets (detect / visual / OCR)   "+(a.history||[]).map(x=>[x.target.detect,x.target.visual,x.target.ocr].join("/")).join(" → "));
    }
    $("#frost").title="Restart FROST · "+data.mode;
    if(data.error) message(data.error);
    else if(server?.restarting==="triton"&&!data.restarting) message("Triton is ready.");
    server=data;
  }else{
    text($("#frost small"),pendingBoot?"Restarting":"Offline");
    text($("#triton small"),"Unknown");
    document.querySelectorAll(".service").forEach(b=>b.classList.remove("online"));
  }
}
$("#profile").onchange=async e=>{
  const name=e.target.value;
  editing=true;
  try{
    if(!await ask("Switch to "+name+"?","Replace config.yaml with this profile. Unsaved local settings are backed up. The next dev replay uses the new profile. Restart FROST for server changes.","Switch"))return;
    await admin({action:"edit",select:name,revision:server.revision});
    message("Profile saved. Restart FROST to apply server changes.");
    location.reload();
  }catch(e){message(e.message);}
  finally{editing=false;$("#profile").value=server.profile;}
};
for(const id of ["frost","triton"]) $("#"+id).onclick=async()=>{
  const frost=id==="frost";
  if(!await ask(frost?"Restart FROST?":"Restart shared Triton?",frost?
    "The GUI and any attached release service will reconnect with the saved settings. If you changed ports, open the new address.":
    "This interrupts all clients of the local inference server. Confirm that other applications are idle.","Restart"))return;
  try{
    const result=await admin({action:"restart",target:id});
    if(frost) pendingBoot=result.boot;
    message("Restart requested.");
  }catch(e){message(e.message);}
};
