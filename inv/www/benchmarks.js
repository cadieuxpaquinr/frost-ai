"use strict";
const get=id=>document.getElementById(id);
let runs,A,B,report;
const sig=r=>JSON.stringify(r.clips.map(c=>[c.scenario,c.name]));
const seconds=n=>n==null?"—":n.toFixed(2)+" s";
const percent=n=>n==null?"—":(n*100).toFixed(1)+"%";
const title=r=>new Date(r.stamp*1000).toLocaleString()+" · "+(r.meta.profile||r.reader)+" · "+(r.clips.length===1?r.clips[0].name:r.clips.length+" clips");
function add(parent,tag,text,cls){
  const node=document.createElement(tag);node.textContent=text??"";
  if(cls)node.className=cls;
  parent.append(node);
  return node;
}
function table(id,headers,rows){
  const host=get(id);host.replaceChildren();
  const grid=add(host,"table"),head=grid.createTHead().insertRow();
  for(const title of headers)add(head,"th",title);
  const body=grid.createTBody();
  for(const values of rows){
    const row=body.insertRow();
    for(const value of values)add(row,"td",value);
  }
  report.push(headers,...rows,[]);
}
function compare(){
  A=runs.find(r=>r.run===get("a").value);
  B=runs.find(r=>r.run===get("b").value);
  const legacy=r=>r.clips.some(c=>c.media==null);
  const oldTiming=legacy(A)||legacy(B);
  report=[["Run","ID","Reader","Profile"],...[[A,"A"],[B,"B"]].map(([r,id])=>[id,r.run,r.reader,r.meta.profile||"—"]),[],["Metric","A","B"]];
  get("repeat").disabled=!B.meta.profile;
  get("repeat").title=B.meta.profile?"Run with the saved pipeline settings":"No configuration snapshot";
  for(const [id,r] of [["a",A],["b",B]]){
    get(id).nextElementSibling.textContent=[r.run.slice(0,8),r.reader,r.meta.backend,r.meta.platform,r.meta.commit?.slice(0,8),...Object.values(r.meta.models||{}),!r.meta.profile&&"Legacy run · no saved configuration"].filter(Boolean).join(" · ");
  }
  get("metrics").replaceChildren();
  for(const [title,key,fmt] of [["Total elapsed","elapsed",seconds],["Post-close","post",seconds],["Precision","precision",percent],["Recall","recall",percent],["F1","f1",percent]]){
    const tile=add(get("metrics"),"section",null,"panel");
    add(tile,"small",title);
    add(tile,"strong",fmt(B[key]));
    add(tile,"small","A  "+fmt(A[key]));
    if(A[key]!=null&&B[key]!=null&&A[key]!==0&&!(key==="post"&&oldTiming)){
      const delta=B[key]/A[key]-1;
      const good=fmt===seconds?delta<0:delta>0;
      add(tile,"b",(delta>0?"+":"")+percent(delta),Math.abs(delta)<0.0005?"":good?"gain":"loss");
    }
    report.push([title,fmt(A[key]),fmt(B[key])]);
  }
  report.push([]);
  get("note").textContent=runs.length+" completed runs · "+B.graded+"/"+B.clips.length+" recordings graded"+
    (oldTiming?" · Missing source duration or legacy timing. Post-close values may exclude replay delays.":"")+
    (A===B?" · No other run with the same recording groups.":" · Matching recording groups only.")+
    (B.graded?" B matched "+B.matched+", missed "+B.missing+" and added "+B.extra+" extra units.":"");
  const mediaCells=c=>[seconds(c.media),seconds(c.capture),seconds(c.elapsed),seconds(c.post)];
  table("clips",["Video","Source A","Capture A","Total A","Post A","Source B","Capture B","Total B","Post B"],
    B.clips.map((c,i)=>[c.name,...mediaCells(A.clips[i]),...mediaCells(c)]));
  table("stagesTable",["Stage","Jobs A / B","P95 A","P95 B"],[...new Set([...Object.keys(A.stages),...Object.keys(B.stages)])].map(k=>{
    const a=A.stages[k],b=B.stages[k];
    return [k,(a?.count??"—")+" / "+(b?.count??"—"),a?.p95??"—",b?.p95??"—"];
  }));
  get("truth").replaceChildren();
  report.push(["Video","Expected","Actual A","Actual B","Missing B","Extra B"]);
  B.clips.forEach((clip,i)=>{
    const row=add(get("truth"),"label",null,"truthRow");
    add(row,"span",clip.name);
    const field=add(row,"input");field.value=clip.expected?.join(" ")||(clip.expected?"empty":"");
    field.placeholder="Ungraded";
    const actual=clip.skus?.join(" ")??"Unavailable";
    add(row,"small","B · "+(actual||"Empty")+(clip.missing?.length?" · Missing "+clip.missing.join(" "):"")+(clip.extra?.length?" · Extra "+clip.extra.join(" "):""));
    report.push([clip.name,field.value||"Ungraded",A.clips[i].skus?.join(" ")??"Unavailable",actual,clip.missing?.join(" ")??"—",clip.extra?.join(" ")??"—"]);
  });
}
function compatible(){
  const b=runs.find(r=>r.run===get("b").value);
  const list=runs.filter(r=>sig(r)===sig(b)&&r!==b);
  get("a").replaceChildren(...(list.length?list:[b]).map(r=>new Option(title(r),r.run)));
  compare();
}
async function load(){
  const response=await fetch("/api/benchmarks");
  if(!response.ok)throw new Error("Could not load benchmark history.");
  runs=await response.json();
  if(!runs.length){get("note").textContent="Complete a development replay to see it here.";return;}
  get("results").hidden=false;
  get("export").disabled=false;
  get("b").replaceChildren(...runs.map(r=>new Option(title(r),r.run)));
  if(B)get("b").value=B.run;
  compatible();
  if(A&&get("a").querySelector('option[value="'+A.run+'"]')) get("a").value=A.run;
}
get("a").onchange=compare;
get("b").onchange=compatible;
get("saveTruth").onclick=async()=>{
  const expected=[...document.querySelectorAll("#truth input")].map(field=>{
    const text=field.value.trim();
    return !text?null:text.toLowerCase()==="empty"?[]:text.split(/[\s,]+/);
  });
  try{
    const previous=A.run;
    await admin({action:"labels",run:B.run,expected});
    await load();
    get("a").value=previous;compare();
    get("saved").textContent="Labels saved. Scores updated.";
  }catch(e){get("saved").textContent=e.message;}
};
get("repeat").onclick=async()=>{
  if(!await ask("Repeat run B?","Reuse the saved pipeline settings with current local weights, gallery, input files and code. This starts an isolated dev replay.","Run"))return;
  try{
    await admin({action:"repeat",run:B.run});
    location.href="/";
  }catch(e){get("note").textContent=e.message;}
};
get("export").onchange=e=>{
  const format=e.target.value;
  if(!format)return;
  const csv=v=>'"'+String(v).replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';
  let content=JSON.stringify({A,B},null,2);
  if(format==="CSV")content=report.map(row=>row.map(csv).join(",")).join("\r\n");
  if(format==="Markdown")content=report.map((row,i)=>{
    if(!row.length)return "";
    const line="| "+row.map(v=>String(v).replaceAll("|","\\|")).join(" | ")+" |";
    return i&&report[i-1].length?line:line+"\n|"+"---|".repeat(row.length);
  }).join("\n");
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([content],{type:"text/plain"}));
  a.download="frost-comparison."+({Markdown:"md",JSON:"json",CSV:"csv"})[format];
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);e.target.value="";
};
load().catch(e=>get("note").textContent=e.message);
