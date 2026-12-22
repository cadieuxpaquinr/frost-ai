"use strict";
function ask(title,detail,action,input) {
  return new Promise(resolve=>{
    const dialog=document.createElement("dialog");
    dialog.className="confirm";
    dialog.innerHTML='<form method="dialog"><h2></h2><p></p><input><div><button value="cancel" formnovalidate>Cancel</button><button class="primary" value="yes"></button></div></form>';
    dialog.querySelector("h2").textContent=title;
    dialog.querySelector("p").textContent=detail;
    dialog.querySelector(".primary").textContent=action;
    const field=dialog.querySelector("input");
    if(input){
      field.type=input;
      field.required=true;
      field.setAttribute("aria-label",title);
      field.autofocus=true;
      field.onkeydown=e=>{
        if(e.key==="Enter"){
          e.preventDefault();
          dialog.querySelector(".primary").click();
        }
      };
    } else field.remove();
    dialog.onclose=()=>{
      resolve(dialog.returnValue==="yes" ? (input?field.value.trim():true) : null);
      dialog.remove();
    };
    document.body.append(dialog);
    dialog.showModal();
  });
}

async function admin(data,retry=true){
  const response=await fetch("/api/admin",{method:"POST",headers:{
    "Content-Type":"application/json","X-Frost-Key":sessionStorage.getItem("access")||""
  },body:JSON.stringify(data)});
  const result=await response.json();
  if(response.status===403 && retry && !result.local_only){
    const key=await ask("Developer key","Use the key in .local-profiles/admin.key on the FROST host. Use this console only on the FROST host.","Unlock","password");
    if(key){
      sessionStorage.setItem("access",key);
      return admin(data,false);
    }
  }
  if(!response.ok) throw new Error(result.error);
  return result;
}
