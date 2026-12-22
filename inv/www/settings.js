"use strict";
const $=s=>document.querySelector(s);
let config, changes={}, pending=false;
const controls=new Map();
const choices={
  "user.server.input":["file","pull","push"], "user.capture.backend":["auto","ffmpeg","argus"],
  "development.log_level":["debug","dev","release"], "settings.inference":["local","triton"],
  "settings.device":["auto","cpu","cuda"],"settings.precision":["auto","fp16","fp32","int8"],
  "settings.sampling":["adaptive","fixed"],"settings.decoder":["auto","cpu","nvdec"],"settings.ocr_backend":["cpu","auto","triton"],
  "settings.reader":["mobile","server","v6-tiny","v6-small","v6-medium","v6-tiny-latin"]
};
function group(path){
  const groups=[
    ["user.web.","Inventory GUI"],["user.server.","Release server"],["user.capture.","Camera & capture"],
    ["user.","Storage & source"],["development.triton.","Triton models & connection"],
    ["development.","Development GUI & logs"],["settings.slots.","Queues & concurrency"]
  ];
  for(const [prefix,label] of groups) if(path.startsWith(prefix)) return label;
  const key=path.split(".").pop();
  if(!path.startsWith("settings.")) return "Advanced overrides";
  if(/streaming|queue|_crops|incremental/.test(key)) return "Queues & concurrency";
  if(/ocr|reader|background/.test(key)) return "Text recognition";
  if(/flow|tracking|reid|occlusion|stationary|reuse|confirmation/.test(key)) return "Tracking & visibility";
  if(/sample|sampling|decoder|probe|edge|detail|stable|blur|view/.test(key)) return "Frame selection & quality";
  if(/catalog|inventory|history|photo/.test(key)) return "Catalog & inventory";
  if(/device|precision|inference|preload|warm|memory|fallback/.test(key)) return "Inference & memory";
  return "Detection & interaction";
}
const describe=v=>typeof v==="object"?JSON.stringify(v):String(v);
function feedback(msg){$("#feedback").textContent=msg;}
function update(){
  const count=Object.keys(changes).length;
  $("#summary").textContent=config.profile+" · "+(count?count+" pending":controls.size+" settings");
  $("#save").disabled=pending||!count;
  $("#snapshot").disabled=pending;
  $("#load").disabled=pending||count>0||!$("#path").value.trim();
  $("#load").title=count?"Save pending changes first":"";
}
function field(path,example){
  const row=document.createElement("div");
  row.className="setting";
  const label=document.createElement("label"),small=document.createElement("small");
  const key=path.split(".").pop();
  label.textContent=key.replaceAll("_"," ").replace(/^./,s=>s.toUpperCase());
  small.textContent=path;
  label.append(small);
  const value=config.values[path],base=config.defaults[path];
  const options=typeof example==="boolean"?[true,false]:choices[path];
  const structured=typeof example==="object";
  const input=document.createElement(options?"select":structured?"textarea":"input");
  input.id=path;
  label.htmlFor=path;
  if(options){
    input.add(new Option(base==null?"Inherit":"Default · "+describe(base),""));
    for(const v of options) input.add(new Option(describe(v),describe(v)));
  }else{
    if(typeof example==="number"){input.type="number";input.step="any";}
    input.placeholder=base==null?"Inherit":describe(base);
    input.title="Example  "+describe(example);
  }
  input.value=value==null?"":describe(value);
  const reset=document.createElement("button");
  reset.textContent="Reset";
  reset.title="Remove the override for "+path;
  reset.disabled=value==null;
  reset.onclick=()=>{input.value="";input.oninput();};
  input.oninput=()=>{
    const text=input.value;
    if(text===(value==null?"":describe(value))) delete changes[path];
    else changes[path]=text===""?null:text;
    reset.disabled=!text;
    row.classList.toggle("modified",path in changes);
    feedback("");
    update();
  };
  row.append(label,input,reset);
  controls.set(path,{row,input});
  return row;
}
function filter(){
  const query=$("#filter").value.toLowerCase().trim().replaceAll(" ","_");
  let visible=false;
  for(const section of $("#settings").children){
    let count=0;
    for(const row of section.querySelectorAll(".setting")){
      row.hidden=!row.querySelector("small").textContent.includes(query)&&
        !section.querySelector("h2").textContent.toLowerCase().replaceAll(" ","_").includes(query);
      if(!row.hidden) count++;
    }
    section.hidden=!count;
    document.querySelector('[href="#'+section.id+'"]').hidden=!count;
    if(count) visible=true;
  }
  $("#empty").hidden=visible;
}
async function load(){
  config=await admin({action:"settings"});
  changes={};
  controls.clear();
  $("#settings").replaceChildren();
  $("#groups").replaceChildren();
  const groups=new Map();
  for(const [key,value] of Object.entries(config.fields)){
    const title=group(key);
    if(!groups.has(title)){
      const section=document.createElement("section"),h=document.createElement("h2"),a=document.createElement("a");
      section.className="panel";
      section.id="group-"+groups.size;
      a.href="#"+section.id;
      a.textContent=h.textContent=title;
      section.append(h);
      $("#groups").append(a);
      $("#settings").append(section);
      groups.set(title,section);
    }
    groups.get(title).append(field(key,value));
  }
  $("#exports").textContent="Edit commands, paths, camera URLs and access policy locally in config.yaml. Reset removes one override. "+
    (config.exports.length?"Environment takes priority. "+config.exports.join(", "):"");
  update();filter();
}
function typed(){
  const result={};
  for(const [path,text] of Object.entries(changes)){
    if(text===null||typeof config.fields[path]==="string"){result[path]=text;continue;}
    try{result[path]=JSON.parse(text);}
    catch{controls.get(path).input.focus();throw new Error("Check the value of "+path);}
  }
  return result;
}
async function save(extra={}){
  pending=true;update();
  try{
    const result=await admin({action:"edit",revision:config.revision,changes:typed(),...extra});
    if(extra.snapshot){
      feedback("Saved "+extra.snapshot+". Select it on the dashboard to activate.");
    }else{
      await load();
      feedback("Saved. Dev runs pick up changes on launch. Restart FROST for server changes."+(result.backup?" Backup in "+result.backup:""));
    }
  }catch(e){feedback(e.message);}
  finally{pending=false;update();}
}
$("#save").onclick=()=>save();
$("#snapshot").onclick=async()=>{
  const snapshot=await ask("New profile","Save these settings and pending changes as a separate profile. Use letters, numbers, dashes or underscores.","Create","text");
  if(snapshot) save({snapshot});
};
$("#load").onclick=async()=>{
  const target=$("#target").value,inventory=$("#path").value.trim();
  const detail=target==="user"?"After restart, the GUI will read and write this inventory. In release mode this also switches the attached pipeline.":"Each independent replay group starts from a fresh database copy. Reset development.inventory to start empty again.";
  if(await ask("Load "+inventory+"?",detail,"Load")) save({target,inventory});
};
$("#path").oninput=()=>{if(config)update();};
$("#filter").oninput=filter;
window.addEventListener("beforeunload",e=>{if(Object.keys(changes).length){e.preventDefault();e.returnValue=true;}});
load().catch(e=>feedback(e.message));
