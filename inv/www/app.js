const $ = selector => document.querySelector(selector);
const dialog = $("dialog");
let selected, revision;
let busy = false;

function route() {
  if (dialog.open) dialog.close();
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
    const button = row.querySelector("button");
    button.setAttribute("aria-label", "Remove " + item.name);
    button.onclick = () => {
      selected = {session: data.session, id: item.id};
      $("#details").textContent = "Remove “" + item.name + "” from your inventory?";
      dialog.showModal();
    };
    return row;
  });
  $("#items").replaceChildren(...rows);
}

async function sync(removal) {
  if (busy || (!removal && dialog.open)) return;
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
    if (!dialog.open && revision !== key) {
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
