"use strict";
const desk=(()=>{
  const el=id=>document.getElementById(id);
  const desktop=matchMedia("(min-width:960px) and (min-height:540px) and (min-aspect-ratio:4/3)");
  const enabled=()=>desktop.matches;
  const buttons=new Map();
  const chart=el("chart"),ctx=chart.getContext("2d");
  const panel=el("inspector"),graph=el("graph");
  const names={decode:"Decode",sample:"Sample",probe:"Quality",hands:"Hands",arms:"Arms",pose:"Pose",detect:"DINO",barcode:"ZXing",
    visual:"Marqo",ocr_cpu:"OCR",ocr:"OCR",ocr_det:"Text det.",ocr_rec:"Text rec.",crop:"Crops"};
  const label=k=>names[k]||k;
  let trace, data, zoomLevel, center, focus, hitAreas, activeView, markers, index, details;
  function reset(){
    trace?.controller?.abort();
    trace={offset:0,blocks:[],pending:[],markers:[],busy:false};
    ctx.clearRect(0,0,chart.width,chart.height);
    chart.onclick=chart.onpointermove=null;
    chart.title="";
    el("timeReadout").textContent="Select a stage to expand its slots";
    activeView=null;details=null;focus=null;index=0;zoomLevel=1;center=.5;hitAreas=[];
    buttons.clear();graph.replaceChildren();panel.replaceChildren();
    showPanel(false);
  }
  function add(parent,tag,text,cls){
    const node=document.createElement(tag);
    if(text!=null) node.textContent=text;
    if(cls)node.className=cls;
    parent.append(node);
    return node;
  }
  function showPanel(on){
    document.querySelector("main").classList.toggle("inspect",on);
    el("pipelineTab").classList.toggle("chosen",!on);
    el("inspectTab").classList.toggle("chosen",on);
    panel.hidden=!on;
  }
  el("pipelineTab").onclick=()=>showPanel(false);
  el("inspectTab").onclick=()=>select(index);
  function view(p,points){
    activeView=p;markers=points;details=null;
    if(!panel.hidden)select(Math.min(index,Math.max(0,p.boxes.length-1)));
  }
  function hit(e){
    if(!enabled()||!activeView||e.detail===0)return false;
    const canvas=el("frame").querySelector("canvas"),r=canvas.getBoundingClientRect();
    const scale=Math.min(r.width/canvas.width,r.height/canvas.height);
    const x=(e.clientX-r.left-r.width/2)/scale+canvas.width/2;
    const y=(e.clientY-r.top-r.height/2)/scale+canvas.height/2;
    const size=Math.max(canvas.width,canvas.height)/22;
    let i=markers.findIndex(([a,b])=>x>=a&&x<=a+size&&y>=b&&y<=b+size);
    if(i<0){
      let area=Infinity;
      activeView.boxes.forEach(({box:[l,t,r,b]},j)=>{
        if(x>=l*canvas.width&&x<=r*canvas.width&&y>=t*canvas.height&&y<=b*canvas.height&&(r-l)*(b-t)<area){
          i=j;area=(r-l)*(b-t);
        }
      });
    }
    if(i<0)return false;
    select(i);return true;
  }
  async function select(i){
    if(!enabled())return;
    showPanel(true);
    panel.replaceChildren();
    const p=activeView;
    if(!p?.boxes.length){add(panel,"p","Select a preview with detected products.");return;}
    index=i;
    [...el("labels").children].forEach((node,j)=>node.classList.toggle("current",i===j));
    const menu=add(panel,"select");
    menu.setAttribute("aria-label","Inspect object");
    p.boxes.forEach((item,j)=>menu.add(new Option((j+1)+" · "+item.name,j)));
    menu.selectedIndex=i;
    menu.onchange=()=>select(menu.selectedIndex);
    const item=p.boxes[i];
    add(panel,"h2",item.name);
    add(panel,"p",(item.sku||"No SKU")+" · Z "+item.z+(item.hidden?" · Occluded":""));
    let rows;
    try{
      rows=details||await api("trace?run="+encodeURIComponent(data.run)+"&image="+p.image);
    }catch{rows=[];}
    if(activeView!==p||!menu.isConnected)return;
    details=rows;
    const d=rows[i];
    if(!d||!d.views){add(panel,"p","No saved recognition evidence for this view.");return;}
    add(panel,"p",[d.state||"Provisional",d.confidence&&d.confidence+" confidence",d.visibility,d.track!=null&&"Track "+d.track].filter(Boolean).join(" · "));
    const views=add(panel,"div",null,"objectViews");
    for(const v of d.views){
      const b=add(views,"button");
      if(v.image){
        const img=add(b,"img");img.src=url(v.image);img.alt="Observed product";
        b.onclick=()=>zoom(img.src);
      }else b.disabled=true;
      b.append((v.at??0).toFixed(2)+" s"+(v.score==null?"":" · "+v.score.toFixed(2)));
      b.title="Frame time and detector score";
    }
    const selected=d.candidates.find(c=>c.code===item.sku);
    const method=selected?.source|| (selected?.score!=null?"Visual ranking":selected&&d.barcode.length?"Barcode":"");
    add(panel,"h3","Decision evidence");
    add(panel,"p",[d.reason,method,selected?.reused_embedding&&"Reused embedding",d.gap!=null&&"Gap "+d.gap.toFixed(3)].filter(Boolean).join(" · ")||"No recorded rationale");
    add(panel,"p","Barcode · "+(d.barcode.join(", ")||"No read"));
    add(panel,"h3","Visual candidates · raw score");
    if(!d.candidates.length)add(panel,"p","No candidate list retained.");
    d.candidates.forEach((c,j)=>{
      const row=add(panel,"div",null,"candidate"+(c===selected?" picked":""));
      const info=add(row,"div",(c===selected?"✓ ":"")+(j+1)+". "+(c.meta||[]).filter(Boolean).join(" "));
      add(info,"small",[c.code,c.words?.join(", "),c.conflict&&"Size conflict",c.size_match&&"Size match",c.bonus&&"OCR "+c.bonus.toFixed(2),c.history_bonus&&"History +"+c.history_bonus].filter(Boolean).join(" · "));
      add(row,"b",c.score==null?"Barcode":c.score.toFixed(3));
    });
    add(panel,"h3","Recognized text");
    add(panel,"p",d.text.filter(Boolean).join(" · ")||"No OCR text retained");
    panel.scrollTop=0;
  }
  function choose(key){
    focus=focus===key?null:key;
    showPanel(false);nodes();draw();
  }
  function nodes(previous){
    const stages=data.stages,keys=Object.keys(stages);
    const signature=JSON.stringify([keys,data.concurrent]);
    if(graph.dataset.keys!==signature||!graph.children.length){
      graph.dataset.keys=signature;
      buttons.clear();graph.replaceChildren();
      const arrow=()=>add(graph,"i",null,"arrow");
      const node=(parent,k)=>{
        const b=add(parent,"button",label(k));
        b.dataset.key=k;add(b,"small");b.onclick=()=>choose(k);
        buttons.set(k,b);
      };
      add(graph,"div","RTSP","join");
      const front=["decode","probe","sample","hands","arms","pose","detect"];
      for(const k of keys.filter(k=>front.includes(k))){
        arrow();node(graph,k);
      }
      arrow();add(graph,"div","Tracks","join");
      const readers=keys.filter(k=>!front.includes(k));
      const parallel=data.concurrent;
      const group=parallel?.length?add(graph,"div",null,"fork"):null;
      if(!parallel){
        const legacy=add(graph,"div",null,"fork legacy");
        legacy.title="Reader stages · concurrency configuration unavailable for this recording";
        for(const k of readers)node(legacy,k);
      }else{
        for(const k of readers){
          if(parallel.includes(k.startsWith("ocr")||k==="crop"?"ocr":k))node(group,k);
          else {arrow();node(graph,k);}
        }
      }
      arrow();add(graph,"div","Fusion","join");arrow();add(graph,"div","Inventory","join");
    }
    for(const [k,b] of buttons){
      const s=stages[k];
      if(s===previous?.stages[k])continue;
      const last=previous?.stages[k]?.slots;
      if(data.running && last && data.run===previous.run && s.slots.some((job,i)=>newInput(job,last[i])))pulse(b);
      const n=s.slots.filter(j=>j?.busy).length;
      b.classList.toggle("busy",n>0);b.classList.toggle("focused",k===focus);
      text(b.querySelector("small"),n+"/"+s.slots.length+" · "+s.waiting+" Q");
      b.title=label(k)+" · "+s.count+" done · "+s.failures+" failed · Click to expand slots";
      el("stage-"+k)?.classList.toggle("focused",k===focus);
    }
  }
  function append(spans){
    // Completion order can differ from start order across slots. Bound both
    // ends of each block instead of assuming every span is sorted by start.
    for(const span of spans){
      let block=trace.blocks.at(-1);
      if(!block||block.jobs.length===128){
        block={start:span.start,end:span.end,jobs:[]};
        trace.blocks.push(block);
      }
      block.start=Math.min(span.start,block.start);
      block.end=Math.max(span.end,block.end);
      block.jobs.push(span);
    }
  }
  function range(){
    const total=Math.max(1,data.elapsed*1000),width=total/zoomLevel;
    const start=Math.max(0,Math.min(total-width,center*total-width/2));
    return {total,start,width};
  }
  function draw(){
    if(!data||!enabled())return;
    const w=chart.clientWidth,h=chart.clientHeight,dpr=devicePixelRatio;
    if(!w||!h)return;
    if(chart.width!==Math.round(w*dpr)||chart.height!==Math.round(h*dpr)){
      chart.width=Math.round(w*dpr);chart.height=Math.round(h*dpr);
    }
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.clearRect(0,0,w,h);
    const left=58,{total,start,width}=range(),x=t=>left+(t-start)*(w-left-4)/width;
    const rows=[];
    for(const [key,s] of Object.entries(data.stages)){
      if(focus===key)s.slots.forEach((_,slot)=>rows.push({key,slot}));
      else rows.push({key});
    }
    const step=(h-16)/Math.max(1,rows.length);
    const lanes=new Map();
    hitAreas=rows.map(({key,slot},i)=>{
      if(!lanes.has(key))lanes.set(key,[]);
      lanes.get(key)[slot??0]=i;
      return new Array(w);
    });
    ctx.font=Math.min(11,Math.max(8,step-1))+"px system-ui";ctx.textBaseline="middle";
    rows.forEach(({key,slot},i)=>{
      ctx.fillStyle=focus===key?"#67ddff":"#bdd1e3";
      ctx.fillText(label(key)+(slot==null?"":" "+(slot+1)),0,(i+.5)*step,left-3);
      ctx.fillStyle="#1e3044";ctx.fillRect(left,i*step+1,w-left-4,step-2);
    });
    ctx.font="10px monospace";
    for(let i=0;i<=4;i++){
      const t=start+i*width/4;
      ctx.fillStyle="#34485c";ctx.fillRect(x(t),0,1,h-16);
      ctx.fillStyle="#a1b5c9";ctx.textAlign=i===4?"right":i===0?"left":"center";
      ctx.fillText((t/1000).toFixed(width<10000?2:1)+"s",x(t),h-6);
    }
    ctx.textAlign="left";
    for(const marker of trace.markers){
      if(marker.at<start||marker.at>start+width)continue;
      ctx.fillStyle=marker.kind==="phase"?"#ffbb6c":"#a1b5c9";
      ctx.fillRect(x(marker.at),0,1,h-16);
    }
    // Index visible requests by screen column. Later requests cover earlier
    // ones in collapsed rows, just as they do in the expanded slot view.
    const right=start+width;
    function plot(r){
      if(r.start==null||r.start>right||(r.end??total)<start)return;
      const row=lanes.get(r.stage)?.[focus===r.stage?r.slot:0];
      if(row==null)return;
      const a=Math.floor(x(Math.max(start,r.start)));
      const b=Math.max(a+1,Math.ceil(x(Math.min(right,r.end??total))));
      if(b===a+1)hitAreas[row][a]=r;
      else hitAreas[row].fill(r,a,b);
    }
    for(const block of trace.blocks){
      if(block.end>=start&&block.start<=right)for(const job of block.jobs)plot(job);
    }
    for(const job of trace.pending)plot(job);
    // Batch contiguous pixels of the same color into one draw operation.
    hitAreas.forEach((pixels,row)=>{
      const normal=focus&&focus!==rows[row].key?"#466982":row%2?"#65efbf":"#67ddff";
      let color,from;
      for(let i=left;i<=w;i++){
        const r=pixels[i];
        const next=!r?null:r.result==="failed"?"#ff887c":r.end==null?"#fff":normal;
        if(color===next)continue;
        if(color){
          ctx.fillStyle=color;
          ctx.fillRect(from,row*step+step*.19,i-from,step*.62);
        }
        color=next;from=i;
      }
    });
    function requestAt(row,offset){
      const pixels=hitAreas[row],i=Math.floor(offset);
      return pixels?.[i]||pixels?.[i-1]||pixels?.[i+1];
    }
    chart.onpointermove=e=>{
      const row=Math.floor(e.offsetY/step);
      const found=requestAt(row,e.offsetX);
      const msg=found?label(found.stage)+(found.frames?" · "+found.frames+" frames":" #"+(found.slot+1))+" · "+((found.end??total)-found.start).toFixed(1)+" ms · wait "+(found.start-found.queued).toFixed(1)+" ms · "+(found.result||"active"):"Amber · door closed   /   Click a row for slots";
      if(chart.title!==msg)el("timeReadout").textContent=chart.title=msg;
    };
    chart.onclick=e=>{
      const row=Math.floor(e.offsetY/step);
      const found=requestAt(row,e.offsetX);
      if(found?.image)zoom(url(found.image));
      else if(rows[row])choose(rows[row].key);
    };
  }
  function scale(factor,pos=.5){
    if(!data)return;
    const {start,width,total}=range();
    zoomLevel=Math.max(1,Math.min(128,zoomLevel*factor));
    center=(start+width*pos)/total+(.5-pos)/zoomLevel;
    draw();
  }
  el("in").onclick=()=>scale(2);
  el("out").onclick=()=>scale(.5);
  el("fit").onclick=()=>scale(0);
  chart.onwheel=e=>{e.preventDefault();scale(e.deltaY<0?2:.5,Math.max(0,(e.offsetX-58)/(chart.clientWidth-58)));};
  new ResizeObserver(draw).observe(chart);
  // The live stream only invalidates history. Coalesce revisions and let a
  // single low-priority reader catch up without blocking the next live paint.
  function idle(fn){
    if(window.requestIdleCallback)window.requestIdleCallback(fn,{timeout:500});
    else setTimeout(fn,16);
  }
  function revision(s){
    return [s.trace_revision,s.running,s.phase].join("/");
  }
  function schedule(t,delay){
    if(t!==trace||t.busy||!data?.run||!enabled()||document.hidden)return;
    t.busy=true;
    setTimeout(()=>idle(()=>readPage(t)),delay);
  }
  async function readPage(t){
    if(t!==trace||!enabled()||document.hidden){t.busy=false;return;}
    const requested=revision(data);
    const query=new URLSearchParams({run:data.run,generation:data.generation,offset:t.offset});
    t.controller=new AbortController();
    const timeout=setTimeout(()=>t.controller.abort(),10000);
    try{
      const page=await api("trace?"+query,{priority:"low",signal:t.controller.signal});
      idle(()=>{
        if(t!==trace)return;
        t.busy=false;
        append(page.spans);
        t.offset=page.offset;
        if(page.more){
          schedule(t,0);
          return;
        }
        t.loaded=requested;
        t.markers=page.markers;
        t.pending=page.pending;
        if(data.run.startsWith("session-")&&data.phase==="Draining"){
          t.markers.push({kind:"phase",at:(data.elapsed-data.post_close)*1000});
        }
        draw();
        if(requested!==revision(data))schedule(t,data.running?750:0);
      });
    }catch{
      t.busy=false;
      schedule(t,2000);
    }finally{
      clearTimeout(timeout);
    }
  }
  function update(s,previous){
    data=s;
    if(!enabled())return;
    if(!previous||!buttons.size||Object.keys(s.stages).some(k=>s.stages[k]!==previous.stages[k]))nodes(previous);
    if(s.run&&trace.loaded!==revision(s))schedule(trace,s.running?750:0);
  }
  desktop.addEventListener("change",()=>follow());
  reset();
  return {reset,enabled,hit,view,select,update};
})();
