const $ = s => document.querySelector(s);
const labels = {ocr:"OCR",arms:"Arms",pose:"Pose",probe:"Blur & light",hands:"Hands", detect:"Grounding DINO", barcode:"ZXing",visual:"Marqo L",ocr_cpu:"OCR · CPU",crop:"OCR crops",ocr_det:"Text detection",ocr_rec:"Text recognition"};
let state, currentImage, revision, starting=false, uploading=false;
const url = key => "/api/image/"+key;

function message(text) {
  $("#notice").textContent=text;
  $("#notice").hidden=!text;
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
$("#frame").onclick=e=>{
  if(!desk.hit(e)) zoom($("canvas").toDataURL());
};
function preview(p) {
  if (!p || currentImage===p.image) return;
  currentImage=p.image;
  const image=new Image();
  image.onload=()=>{
    if (currentImage!==p.image) return;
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
    $("#caption").textContent=p.name+" · "+(p.final?"Final":"Preview");
    canvas.hidden=false;
    $("#frame span").hidden=true;
    $("#frame").disabled=false;
  };
  image.onerror=()=>{if (currentImage===p.image) currentImage=null;};
  image.src=url(p.image);
}
function choosePreview() {
  const key=$("#history").value;
  preview(state.clips.find(c=>c.image===key)||state.preview);
}
$("#history").onchange=choosePreview;
function tiles(parent,jobs,slots) {
  const signature=JSON.stringify(jobs);
  if(parent.dataset.signature===signature) return;
  parent.dataset.signature=signature;
  parent.replaceChildren(...jobs.map((j,i)=>{
    const btn=document.createElement("button");
    const key=slots?j?.image:j;
    const name=(slots?"Slot ":"Queued ")+(i+1);
    btn.className=slots?(j?.busy?"busy":"last"):"";
    btn.title=name+(slots?(j?.busy?" · Active":" · Idle"):"");
    btn.setAttribute("aria-label",btn.title);
    if (key) {
      const img=new Image();
      img.src=url(key);
      img.alt="";
      btn.onclick=()=>zoom(img.src);
      const pos=document.createElement("span");
      pos.textContent=i+1;
      btn.append(img,pos);
    } else {
      btn.textContent=i+1;
      btn.disabled=true;
    }
    return btn;
  }));
}
function disabled() {
  const locked=starting||state?.running;
  $("#full").disabled=locked;
  $("#run").disabled=locked||!$("#videos").value;
  $("#upload").disabled=uploading;
}
function render(s) {
  if (s.run!==state?.run) {
    desk.reset();
    $("#stages").replaceChildren();
    currentImage=null;
    $("#frame").disabled=true;
    $("canvas").hidden=true;
    $("#frame span").hidden=false;
    $("#labels").replaceChildren();
    $("#caption").textContent="Waiting for a frame";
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
  state=s;
  disabled();
  $("#post").textContent=(s.post_close||0).toFixed(2)+"s";
  const t=Math.floor(s.elapsed);
  $("#elapsed").textContent=[Math.floor(t/3600),Math.floor(t/60)%60,t%60].map(n=>String(n).padStart(2,"0")).join(":");
  $("#phase").textContent=s.phase;
  $("#phase").className=s.running?"running":"";
  $("#current").textContent=s.name ? s.index+" / "+s.total+" · "+s.name : "";
  if(s.error) message(s.error);
  if(revision!==s.clips.length) {
    const pick=$("#history").value;
    $("#history").replaceChildren(new Option("Latest view",""),...s.clips.map(p=>new Option(p.name,p.image)));
    $("#history").value=pick;
    revision=s.clips.length;
  }
  choosePreview();
  lookupGraph(s);
  desk.update(s);
  for(const el of [...$("#stages").children]) {
    if (!(el.id.slice(6) in s.stages)) el.remove();
  }
  for(const [key,stage] of Object.entries(s.stages)) {
    let row=$("#stage-"+key);
    if (!row) {
      row=$("#stage").content.firstElementChild.cloneNode(true);
      row.id="stage-"+key;
      row.querySelector("h2").textContent=labels[key]||key;
      $("#stages").append(row);
    }
    const find=q=>row.querySelector(q);
    find(".rates strong").textContent=stage.actual;
    find(".rates b").textContent=stage.mean.toFixed(2);
    find(".rates output").textContent=stage.p95_ms==null?"–":stage.p95_ms+" ms";
    if (key==="probe") {
      const slot=stage.slots[0];
      const verdict=slot?.busy ? "Checking" : ({pass:"Passed",blur:"Blur",light:"Exposure"})[slot?.verdict] || "Waiting";
      find(".slotsLabel").textContent=stage.count+" checked · "+verdict;
      find(".queueLabel").textContent="Rejected";
      const counts=stage.verdicts || {};
      find(".queue").textContent=(counts.blur||0)+" blur · "+(counts.light||0)+" light";
      tiles(find(".slots"),stage.slots,true);
      continue;
    }
    find(".slotsLabel").textContent="Slots "+stage.slots.filter(x=>x?.busy).length+"/"+stage.slots.length+" · "+stage.count+" done";
    find(".queueLabel").textContent="Queued "+stage.waiting;
    tiles(find(".slots"),stage.slots,true);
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
    render(await api("status"));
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
async function poll() {
  try {
    if (!document.hidden && !starting) render(await api("status?source="+encodeURIComponent($("#source").value)));
  } catch {$("#phase").textContent="Disconnected";}
  setTimeout(poll,state?.running?300:1200);
}
videos().catch(e=>message(e.message));
poll();

let plotSignature;
function lookupGraph(s) {
  const data = s.lookups;
  const signature = JSON.stringify([data,s.running,s.phase]);
  if (plotSignature === signature) return;
  plotSignature = signature;
  const plot = $("#plot");
  $("#plotEnd").textContent = s.running ? "Now" : "End";
  if (!data) {
    plot.textContent = s.running || !s.run ? "Waiting for lookups" : "No lookup data for this run";
    $(".lookups").querySelectorAll("output, b").forEach(el => el.textContent = "–");
    $("#scale").textContent = "";
    $("#interval").textContent = "Per run";
    return;
  }
  const {totals, bins, width} = data;
  for (const [kind, stats] of Object.entries(totals)) {
    $("#" + kind + "Count").textContent = stats.count;
    if (kind !== "vector") $("#" + kind + "Hits").textContent = stats.hits;
  }
  $("#inventoryTotal").textContent = totals.barcode.count + totals.candidate.count;
  $("#catalogTotal").textContent = totals.catalog.count + totals.vector.count;
  const peak = Math.max(...bins.map(([a,b]) => a+b));
  $("#scale").textContent = "Peak " + peak;
  $("#interval").textContent = width + "s bars";
  plot.replaceChildren(...bins.map(([inventory,catalog], i) => {
    const bar = document.createElement("div");
    bar.title = "From " + i*width + "s · Inventory " + inventory + " · Catalog " + catalog;
    for (const value of [inventory,catalog]) {
      const part = document.createElement("span");
      part.style.height = (100 * value / (peak || 1)) + "%";
      bar.append(part);
    }
    return bar;
  }));
  if (!peak) plot.textContent = "No lookups yet";
}

let server, pendingBoot, editing=false;
async function refreshServer(){
  try{
    const data=await api("server");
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
      el.querySelector("small").textContent=busy?"Restarting":data[id];
      el.classList.toggle("online",!busy && ["Ready","Online"].includes(data[id]));
      el.disabled=!!data.restarting||state?.running||uploading;
    }
    $("#frost").title="Restart FROST · "+data.mode;
    if(data.error) message(data.error);
    else if(server?.restarting==="triton"&&!data.restarting) message("Triton is ready.");
    server=data;
  }catch{
    $("#frost small").textContent=pendingBoot?"Restarting":"Offline";
    $("#triton small").textContent="Unknown";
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
    refreshServer();
  }catch(e){message(e.message);}
};
refreshServer();
setInterval(()=>{if(!document.hidden) refreshServer();},2000);
