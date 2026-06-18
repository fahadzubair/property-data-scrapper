const $ = (id) => document.getElementById(id);
let pollTimer = null;

// ---------- formatting ----------
function fmtPrice(pkr) {
  if (pkr == null) return "—";
  if (pkr >= 1e7) return "PKR " + (pkr / 1e7).toFixed(2).replace(/\.?0+$/, "") + " Crore";
  if (pkr >= 1e5) return "PKR " + (pkr / 1e5).toFixed(2).replace(/\.?0+$/, "") + " Lakh";
  return "PKR " + Number(pkr).toLocaleString();
}
function fmtArea(marla, kanal) {
  if (marla == null) return "—";
  const m = Number(marla);
  if (kanal != null && kanal >= 1) return `${(+kanal).toFixed(2).replace(/\.?0+$/, "")} Kanal (${m} Marla)`;
  return `${m} Marla`;
}

// ---------- plots ----------
async function loadPlots() {
  const q = $("search").value.trim();
  const sort = $("sort").value;
  const limit = $("limit").value;
  const params = new URLSearchParams({ q, sort, limit });
  let data;
  try {
    data = await (await fetch("/api/plots?" + params)).json();
  } catch (e) {
    return;
  }
  renderPlots(data.rows || []);
  $("plots-total").textContent = `(${(data.total || 0).toLocaleString()} matching)`;
  $("db-count").textContent = `${(data.total || 0).toLocaleString()} plots in DB`;
}

function renderPlots(rows) {
  const grid = $("plots");
  $("empty").classList.toggle("hidden", rows.length > 0);
  grid.innerHTML = rows.map((r) => {
    const thumb = r.cover_photo_url
      ? `<div class="thumb" style="background-image:url('${r.cover_photo_url}')"></div>`
      : `<div class="thumb">no photo</div>`;
    const badge = r.product_tier && r.product_tier !== "regular"
      ? `<span class="badge ${r.product_tier}">${r.product_tier}</span>` : "";
    const loc = [r.block, r.phase, r.society].filter(Boolean).join(", ");
    const view = r.detail_url
      ? `<a class="view" href="${r.detail_url}" target="_blank" rel="noopener">View on Zameen ↗</a>` : "";
    return `<div class="card">
      ${thumb}
      <div class="body">
        ${badge}
        <div class="price">${fmtPrice(r.price_pkr)}</div>
        <div class="area">📐 ${fmtArea(r.area_marla, r.area_kanal)}</div>
        <div class="loc">📍 ${loc || r.location_full || "—"}</div>
        <div class="meta">
          <span class="agency" title="${r.agency_name || ""}">${r.agency_name || "—"}</span>
          ${view}
        </div>
      </div>
    </div>`;
  }).join("");
}

// ---------- run ----------
async function run() {
  const payload = {
    max_pages: parseInt($("max_pages").value || "5", 10),
    delay: parseFloat($("delay").value || "3"),
    location_slug: $("location_slug").value.trim() || "Lahore_DHA_Defence-9",
    category: $("category").value.trim() || "Plots",
    out_dir: $("out_dir").value.trim() || "data",
  };
  setStatus(true, "Starting…", false, true);
  $("run-btn").disabled = true;

  const res = await (await fetch("/api/run", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })).json();

  if (!res.started) {
    setStatus(true, res.message || "Could not start", true, false);
    $("run-btn").disabled = false;
    return;
  }
  poll();
}

function poll() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    const s = await (await fetch("/api/status")).json();
    const busy = s.state === "scraping" || s.state === "loading";
    setStatus(true, s.message || s.state, s.state === "error", busy);
    if (!busy) {
      clearInterval(pollTimer);
      $("run-btn").disabled = false;
      if (s.state === "done") loadPlots();
    }
  }, 1500);
}

function setStatus(show, msg, isErr, spinning) {
  const box = $("status");
  box.classList.toggle("hidden", !show);
  box.classList.toggle("err", !!isErr);
  box.classList.toggle("ok", show && !isErr && !spinning);
  $("spinner").classList.toggle("hidden", !spinning);
  $("status-msg").textContent = msg;
}

// ---------- wire up ----------
let searchDebounce;
window.addEventListener("DOMContentLoaded", () => {
  $("run-btn").onclick = run;
  $("sort").onchange = loadPlots;
  $("limit").onchange = loadPlots;
  $("search").oninput = () => { clearTimeout(searchDebounce); searchDebounce = setTimeout(loadPlots, 300); };
  loadPlots();
});
