const $ = (id) => document.getElementById(id);
let data = null, selected = null, es;

function connect() {
  es = new EventSource("/api/panel/stream");
  es.addEventListener("status", (e) => { data = JSON.parse(e.data); $("conn").textContent = "live"; $("conn").className = "chip on"; render(); });
  es.onerror = () => { $("conn").textContent = "reconnecting…"; $("conn").className = "chip off"; };
}
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const ago = (t) => (t ? Math.max(0, Math.round(Date.now() / 1000 - t)) + "s ago" : "never");

const LANES = [["waiting", "Waiting"], ["in_progress", "In progress"], ["drafted", "Reply drafted"], ["escalated", "Escalated to human"], ["failed", "Failed"]];
const laneOf = (j) => (j.outcome === "done" ? "drafted" : j.outcome === "escalated" ? "escalated" : j.state);

function render() {
  $("llm").textContent = "model: " + data.llm;
  $("workers").innerHTML = data.workers.map((w) => `
    <div class="worker" data-testid="worker-${esc(w.id)}">
      <div class="pulse ${w.state}"></div>
      <div><div class="name">${esc(w.id)}</div>
      <div class="meta">heartbeat ${ago(w.last_heartbeat)} · ${w.processed} done · ${w.restarts} restarts${w.current_job_id ? " · on #" + esc(w.current_job_id) : ""}</div></div>
      <span class="badge ${w.state}" data-testid="state-${esc(w.id)}">${w.state}</span></div>`).join("") || '<p class="muted">No workers yet…</p>';

  const lanes = Object.fromEntries(LANES.map(([k]) => [k, []]));
  data.jobs.forEach((j) => lanes[laneOf(j)]?.push(j));
  $("stats").innerHTML = LANES.map(([k, label]) => `<div class="stat"><b data-testid="count-${k}">${lanes[k].length}</b><span>${label}</span></div>`).join("");
  $("board").innerHTML = LANES.map(([k, label]) => `<div class="col" data-testid="col-${k}"><h3>${label}<span>${lanes[k].length}</span></h3>${lanes[k].map((j) => `
      <div class="mail ${selected === j.id ? "sel" : ""}" data-id="${j.id}" data-testid="mail-${j.id}">
        <div class="t">${esc(j.title)}</div>
        <div class="s">${esc(j.sender.replace(/<.*>/, "").trim() || j.sender)}</div>
        ${j.category ? `<span class="tag ${k === "escalated" ? "esc" : k === "failed" ? "fail" : ""}">${esc(j.category)}</span>${j.confidence != null ? Math.round(j.confidence * 100) + "%" : ""}` : ""}
        ${j.attempts ? `<span class="tag fail">retry ${j.attempts}</span>` : ""}
      </div>`).join("")}</div>`).join("");
  document.querySelectorAll(".mail").forEach((el) => (el.onclick = () => { selected = el.dataset.id; showDetail(); render(); }));

  $("feed").innerHTML = data.events.slice().reverse().map((e) =>
    `<li class="${e.level}"><time>${new Date(e.ts * 1000).toLocaleTimeString()}</time> ${esc(e.message)}</li>`).join("");
  if (selected) showDetail();
}

async function showDetail() {
  const e = await (await fetch("/api/emails/" + selected)).json();
  const conf = e.confidence != null ? Math.round(e.confidence * 100) : null;
  $("detail").className = "detail";
  $("detail").innerHTML = `
    <b>${esc(e.subject)}</b> <span class="muted">from ${esc(e.sender)}</span>
    <pre>${esc(e.body)}</pre>
    ${e.category ? `<div>Category: <span class="tag">${esc(e.category)}</span> Confidence ${conf}%</div><div class="bar"><i style="width:${conf}%"></i></div>` : '<p class="muted">Not processed yet.</p>'}
    ${e.sources.length ? `<div>Knowledge-base sources: ${e.sources.map((s) => `<span class="tag">${esc(s.source)} · ${esc(s.heading)} (${s.score})</span>`).join("")}</div>` : ""}
    ${e.state === "escalated" ? `<p><span class="tag esc">escalated</span> ${esc(e.escalation_reason)}</p>` : ""}
    ${e.draft ? `<div class="muted" style="margin-top:8px">Drafted reply</div><pre>${esc(e.draft)}</pre>` : ""}
    ${e.error ? `<p class="muted">Last problem: ${esc(e.error.split("\n")[0])}</p>` : ""}`;
}

const post = (url) => fetch(url, { method: "POST" }).then((r) => r.ok || r.json().then((j) => alert(j.detail)));
$("btn-inject").onclick = () => post("/api/demo/inject?count=5");
$("btn-hang").onclick = () => post("/api/demo/hang-next");
$("btn-kill").onclick = () => post("/api/demo/kill-worker");
setInterval(() => data && render(), 1000);   // keep heartbeat ages ticking between server events
connect();
