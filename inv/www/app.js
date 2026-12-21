const $ = selector => document.querySelector(selector);
const dialog = $("dialog");
let selected, revision;
let busy = false;

function route() {
  document.querySelectorAll("dialog[open]").forEach(d => d.close());
  const inventory = location.hash === "#inventory";
  $("#home").hidden = inventory;
  $("#inventory").hidden = !inventory;
  document.title = inventory ? "Inventory · FROST" : "FROST";
  window.scrollTo(0, 0);
}

function icon(item) {
  const text = (item.name + " " + item.brand).toLowerCase();
  if (/olive|pickle/.test(text)) return "jar";
  if (/cream|milk|lait|crème/.test(text)) return "milk";
  if (/sauce|jar/.test(text)) return "sauce";
  if (/juice|lemonade|drink|soda/.test(text)) return "drink";
  return "box";
}

function render(data) {
  $("#upload").hidden = data.input !== "file";
  const failed = data.last_session?.state === "failed";
  $("#review").hidden = !failed && !data.needs_review;
  $("#review").textContent = failed ? "Last session failed. Inventory was unchanged." :
    "Some changes are provisional. Check them with another clear recording.";
  const count = data.items.length;
  $("#count").textContent = count;
  $("#summary").textContent = count === 1 ? "1 item" : count + " items";
  $("#empty").hidden = count !== 0;
  const rows = data.items.map(item => {
    const row = $("#row").content.firstElementChild.cloneNode(true);
    row.querySelector(".picture use").setAttribute("href", "#" + icon(item));
    row.querySelector("strong").textContent = item.name;
    row.querySelector("small").textContent = [item.brand, item.quantity].filter(Boolean).join(" · ");
    const identity = {session:data.session, id:item.id, revision:item.revision};
    row.querySelector(".inspect").onclick = () => details(item, identity);
    const edit = row.querySelector(".edit");
    edit.setAttribute("aria-label", "Rename " + item.name);
    edit.onclick = () => rename(item, identity);
    const button = row.querySelector(".cross");
    button.setAttribute("aria-label", "Remove " + item.name);
    button.onclick = () => {
      selected = identity;
      $("#details").textContent = "Remove “" + item.name + "” from your inventory?";
      dialog.showModal();
    };
    return row;
  });
  $("#items").replaceChildren(...rows);
}

async function sync(removal) {
  if (busy || (!removal && document.querySelector("dialog[open]"))) return;
  busy = true;
  $("#remove").disabled = $("#cancel").disabled = true;
  try {
    const response = await fetch(removal ? "/api/remove" : "/api/inventory", removal ? {
      method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(removal)
    } : {});
    if (response.status === 409) {
      dialog.close();
      $("#error").textContent = "Inventory changed. Please check the refreshed list.";
      revision = null;
      return;
    }
    if (!response.ok) throw Error();
    const data = await response.json();
    if (removal) dialog.close();
    const key = JSON.stringify(data);
    if (!document.querySelector("dialog[open]") && revision !== key) {
      render(data);
      revision = key;
    }
    $("#status").textContent = "Connected";
    $("#status").className = "online";
    $("#error").textContent = "";
  } catch {
    dialog.close();
    $("#status").textContent = "Offline";
    $("#status").className = "";
    $("#error").textContent = "Can't reach FROST. Check your connection and try again.";
  } finally {
    busy = false;
    $("#remove").disabled = $("#cancel").disabled = false;
    if (removal && revision === null) sync();
  }
}

$("#cancel").onclick = () => dialog.close();
$("#remove").onclick = () => sync(selected);
window.addEventListener("hashchange", () => { route(); sync(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) sync(); });
route();
sync();
setInterval(() => { if (!document.hidden) sync(); }, 5000);

const choose = $("#choose"), clip = $("#clip"), progress = $("#progress");
const uploadStatus = $("#upload-status");
choose.onclick = () => clip.click();

function finishUpload(message) {
  choose.disabled = false;
  progress.hidden = true;
  uploadStatus.textContent = message;
}

async function followSession(id) {
  try {
    const res = await fetch("/api/sessions/" + encodeURIComponent(id));
    if (!res.ok) throw Error();
    const job = await res.json();
    if (job.state === "queued" || job.state === "processing") {
      uploadStatus.textContent = job.position ? "Queue position " + job.position : "Processing video…";
      setTimeout(() => followSession(id), 1500);
      return;
    }
    finishUpload({complete:"Inventory updated.", review:"Changes applied for review.",
      failed:"Processing failed. Please try a new recording."}[job.state]);
    sync();
  } catch {
    finishUpload("Lost connection. Check your inventory before uploading again.");
  }
}

clip.onchange = () => {
  const file = clip.files[0];
  if (!file) return;
  clip.value = "";
  choose.disabled = true;
  progress.hidden = false;
  progress.value = 0;
  uploadStatus.textContent = "Uploading…";
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/upload");
  xhr.setRequestHeader("Content-Type", "application/octet-stream");
  xhr.setRequestHeader("X-Frost-Filename", encodeURIComponent(file.name));
  xhr.responseType = "json";
  xhr.upload.onprogress = e => {
    if (e.lengthComputable) progress.value = 100 * e.loaded / e.total;
  };
  xhr.onerror = () => finishUpload("Upload interrupted. Check your connection.");
  xhr.onload = () => {
    progress.hidden = true;
    if (xhr.status === 202) followSession(xhr.response.id);
    else finishUpload(xhr.response?.error || "Upload failed.");
  };
  xhr.send(file);
};

const panel = $("#panel"), content = $("#content"), notice = $("#notice");
$("#dismiss").onclick = () => panel.close();

function showPanel(title) {
  $("#panel-title").textContent = title;
  content.replaceChildren();
  notice.textContent = "";
  if (!panel.open) panel.showModal();
  panel.scrollTop = 0;
  $("#dismiss").focus();
}

function element(tag, text, parent = content) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
}

function action(text, fn, style = "") {
  const b = element("button", text);
  b.className = style;
  b.onclick = fn;
  return b;
}

function details(item, key, fridge = false) {
  showPanel(fridge ? "Find in my fridge" : item.name);
  const time = fridge ? item.scene : item.photo;
  const subtitle = fridge ? item.name : [item.brand, item.quantity, item.sku].filter(Boolean).join(" · ");
  if (subtitle) element("small", subtitle);
  if (time) {
    const viewport = element("div", "");
    viewport.className = "viewport";
    const stage = element("button", "", viewport);
    stage.className = "stage";
    stage.setAttribute("aria-label", "Toggle image zoom");
    const img = element("img", "", stage);
    img.alt = fridge ? "Fridge with " + item.name : item.name;
    img.onload = () => {
      stage.style.maxWidth = (img.naturalWidth / img.naturalHeight * 52) + "dvh";
    };
    img.onerror = () => { viewport.textContent = "Picture unavailable. Refresh your inventory."; };
    img.src = "/api/photo/" + key.session + "/" + key.id + (fridge ? "/scene" : "/item");
    stage.onclick = () => stage.classList.toggle("zoom");
    if (fridge && item.box) {
      const [x,y,r,b] = item.box;
      const marker = element("span", "", stage);
      marker.className = "marker" + (item.location === "visible" ? "" : " estimated");
      const percent = n => n * 100 + "%";
      Object.assign(marker.style, {left:percent(x), top:percent(y), width:percent(r-x), height:percent(b-y)});
    }
    let caption = new Date(time * 1000).toLocaleString();
    if (fridge) {
      if (!item.box) caption = "Location unavailable · " + caption;
      else if (item.location !== "visible") caption = (item.location === "occluded" ? "Estimated location" : "Last known location") + " · " + caption;
    } else {
      caption = (item.partial ? "Partial view · " : "") + "Photo from " + caption;
    }
    element("small", caption);
  } else element("p", fridge ? "No fridge photo yet." : "No product photo yet.");
  if (!fridge && item.last_seen) element("small", "Last seen · " + new Date(item.last_seen * 1000).toLocaleString());
  action(fridge ? "Back to product" : "Find in my fridge", () => details(item, key, !fridge), "primary");
}

function rename(item, key) {
  showPanel("Rename item");
  element("small", item.name);
  for (const [mode, title] of [["code","Find by code"],["name","Find by name"],["custom","Custom"]]) {
    action(title, () => editor(item, key, mode, title));
  }
}

async function saveIdentity(key, fields) {
  const buttons = [...content.querySelectorAll("button")];
  buttons.forEach(b => b.disabled = true);
  try {
    const res = await fetch("/api/identify", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({...key, ...fields})});
    if (res.status === 409) {
      panel.close();
      revision = null;
      await sync();
      $("#error").textContent = "Inventory changed. Select the item again.";
      return;
    }
    if (!res.ok) throw Error();
    panel.close();
    revision = null;
    render(await res.json());
  } catch {
    notice.textContent = "Could not save. Check your connection and try again.";
  } finally {
    buttons.forEach(b => b.disabled = false);
  }
}

function editor(item, key, mode, title, draft = "") {
  showPanel(title);
  const custom = mode === "custom";
  const form = element("form", "");
  const input = element("input", "", form);
  input.required = true;
  input.placeholder = custom ? "e.g. Yesterday’s pasta" : mode === "name" ? "Product or brand" : "Barcode digits";
  input.setAttribute("aria-label", title);
  input.maxLength = 120;
  input.value = draft;
  if (mode === "code") {
    input.inputMode = "numeric";
    input.pattern = "[0-9]+";
  }
  input.focus();
  const submit = element("button", custom ? "Save" : "Search", form);
  submit.className = "primary";
  const results = element("div", "");
  action("Back", () => rename(item, key));
  form.onsubmit = async event => {
    event.preventDefault();
    const q = input.value.trim();
    if (!q || (mode === "name" && q.length < 2)) {
      notice.textContent = mode === "name" ? "Enter at least two characters." : "Enter a value.";
      return;
    }
    notice.textContent = "";
    if (custom) {
      const save = () => saveIdentity(key, {mode, name:q});
      if (!item.sku) return save();
      showPanel("Remove product identification?");
      element("p", "Changing “" + item.name + "” to “" + q + "” will remove its barcode, brand and quantity. Automatic identification will stay off for this item until you choose a product by code or name.");
      action("Cancel", () => editor(item, key, mode, title, q));
      action("Remove SKU", save, "danger");
      return;
    }
    results.textContent = "Searching…";
    submit.disabled = true;
    try {
      const res = await fetch("/api/products?" + new URLSearchParams({mode, q}));
      if (!res.ok) throw Error();
      const matches = await res.json();
      results.textContent = matches.length ? "Select a product to apply" : "No match found.";
      for (const {sku, meta} of matches) {
        const b = element("button", meta.filter(Boolean).join(" · "), results);
        b.className = "match";
        element("small", sku, b);
        b.onclick = () => saveIdentity(key, {mode:"catalog", sku});
      }
      if (!matches.length) element("button", "Custom", results).onclick = () => editor(item,key,"custom","Custom");
    } catch {
      results.textContent = "Search unavailable. Try again.";
    } finally {
      submit.disabled = false;
    }
  };
}
