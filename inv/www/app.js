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
