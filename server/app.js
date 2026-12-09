// The ohmyjob page. Every server or model string goes in through textContent, never innerHTML:
// job pages are untrusted text.
"use strict";

const $ = (id) => document.getElementById(id);
let runStatus = "idle";
let stopping = false; // from the Stop click until the next status event (disconnect takes seconds)
let tasks = new Map(); // task id -> {kind, state}
let cards = new Map(); // card id -> element

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    const data = await r.json().catch(() => ({}));
    alert(data.error || `${path}: ${r.status}`);
  }
  return r.ok;
}

function setStatus(s) {
  runStatus = s;
  $("status").textContent = stopping ? "stopping…" : s;
  $("status").dataset.s = s;
  const live = s === "running" || s === "asking" || s === "waiting";
  $("send").disabled = $("reply").disabled = $("finish").disabled = stopping || s !== "waiting";
  $("stop").disabled = stopping || !live;
  for (const b of document.querySelectorAll("#commands button")) b.disabled = live || stopping;
}

function renderProgress() {
  const kinds = new Map();
  for (const t of tasks.values()) {
    const c = kinds.get(t.kind) || { started: 0, done: 0, failed: 0, stopped: 0 };
    if (t.state === "started") c.started++;
    else c[t.state]++;
    kinds.set(t.kind, c);
  }
  $("progress").textContent = [...kinds].map(([k, c]) => `${k}: ${c.started} running, ${c.done} done, ${c.failed} failed, ${c.stopped} stopped`).join(" | ");
}

function add(node) {
  const feed = $("feed");
  feed.appendChild(node);
  node.scrollIntoView({ block: "nearest" });
}

function askCard(ev) {
  const box = el("div", undefined, "card");
  const inputs = [];
  ev.questions.forEach((q, i) => {
    const fs = el("fieldset");
    fs.appendChild(el("legend", q.header ? `${q.header}: ${q.question}` : q.question));
    const type = q.multiSelect ? "checkbox" : "radio";
    const name = `q-${ev.id}-${i}`;
    const row = (label, value) => {
      const l = el("label");
      const inp = document.createElement("input");
      inp.type = type;
      inp.name = name;
      inp.value = value;
      l.append(inp, " ", label);
      fs.append(l, document.createElement("br"));
      return inp;
    };
    const opts = (q.options || []).map((o) => row(o.description ? `${o.label} (${o.description})` : o.label, o.label));
    const other = document.createElement("input");
    other.type = "text";
    other.setAttribute("aria-label", `Other answer for: ${q.question}`);
    other.placeholder = "Other";
    fs.append("Other: ", other);
    inputs.push({ q, opts, other });
    box.appendChild(fs);
  });
  const send = el("button", "Answer");
  send.type = "button";
  send.onclick = () => {
    const answers = {};
    for (const { q, opts, other } of inputs) {
      const picked = opts.filter((o) => o.checked).map((o) => o.value);
      if (other.value.trim()) picked.push(other.value.trim());
      answers[q.question] = picked.join(", ");
    }
    post("/api/answer", { id: ev.id, answers });
  };
  box.appendChild(send);
  return box;
}

function approveCard(ev) {
  const box = el("div", undefined, "card");
  box.appendChild(el("strong", `Allow ${ev.tool}?`));
  box.appendChild(el("pre", JSON.stringify(ev.input, null, 2)));
  for (const [label, allow] of [["Allow", true], ["Deny", false]]) {
    const b = el("button", label);
    b.type = "button";
    b.onclick = () => post("/api/answer", { id: ev.id, allow });
    box.appendChild(b);
    box.append(" ");
  }
  return box;
}

function handle(ev) {
  switch (ev.type) {
    case "reset":
      $("feed").replaceChildren();
      $("banner").replaceChildren();
      tasks = new Map();
      cards = new Map();
      renderProgress();
      break;
    case "status":
      stopping = false;
      setStatus(ev.status);
      if (ev.status === "done") {
        // the run is over: a task that never got a terminal event will not get one
        for (const t of tasks.values()) if (t.state === "started") t.state = "stopped";
        renderProgress();
      }
      break;
    case "say": add(sayBlock(ev.text)); break;
    case "you": add(el("div", ev.text, "you")); break;
    case "detail": add(el("div", ev.text, "detail")); break;
    case "report": add(el("div", ev.text, "report")); break;
    case "error": $("banner").appendChild(el("div", ev.text, "error")); break;
    case "cost": if (ev.usd != null) $("cost").textContent = `cost: $${ev.usd.toFixed(4)}`; break;
    case "task": {
      const old = tasks.get(ev.id);
      tasks.set(ev.id, { kind: ev.kind || (old && old.kind) || "task", state: ev.state });
      renderProgress();
      break;
    }
    case "ask":
    case "approve": {
      const card = ev.type === "ask" ? askCard(ev) : approveCard(ev);
      cards.set(ev.id, card);
      add(card);
      break;
    }
    case "card_resolved": {
      const card = cards.get(ev.id);
      if (card) card.remove();
      cards.delete(ev.id);
      break;
    }
  }
}

let source;
function connect() {
  source = new EventSource("/api/events");
  // a reconnect replays the whole run, so start from an empty feed
  source.onopen = () => handle({ type: "reset" });
  source.onmessage = (m) => handle(JSON.parse(m.data));
}

async function loadCommands() {
  const list = await (await fetch("/api/commands")).json();
  for (const c of list) {
    const box = el("div");
    const b = el("button", c.name);
    b.type = "button";
    box.appendChild(b);
    box.appendChild(el("small", c.description));
    let input = null;
    if (c.args) {
      input = document.createElement("input");
      input.type = "text";
      input.setAttribute("aria-label", `Arguments for ${c.name}`);
      input.placeholder = c.args;
      box.appendChild(input);
    }
    b.onclick = () => {
      $("tab-run").click();
      post("/api/runs", { command: c.name, args: input ? input.value : "" });
    };
    $("commands").appendChild(box);
  }
  setStatus(runStatus);
}

const JOB_COLUMNS = ["Company", "Job Title", "Status", "Match Score", "Date Found", "Job URL"];

// model text with ``` fences: fenced parts go in a <pre>, the rest stays a wrapped block (textContent only)
function sayBlock(text) {
  const box = el("div");
  let fenced = false;
  let buf = [];
  const flush = () => {
    const chunk = buf.join("\n");
    buf = [];
    if (chunk.trim()) box.appendChild(el(fenced ? "pre" : "div", chunk, fenced ? "code" : "say"));
  };
  for (const line of text.split("\n")) {
    if (/^\s*```[\w-]*\s*$/.test(line)) {
      flush();
      fenced = !fenced;
    } else {
      buf.push(line);
    }
  }
  flush();
  return box;
}

async function loadJobs() {
  let data;
  try {
    const r = await fetch("/api/jobs");
    data = await r.json();
    if (!r.ok) data = { headers: [], rows: [], error: data.error || `jobs: ${r.status}` };
  } catch (e) {
    data = { headers: [], rows: [], error: `jobs: ${e.message}` };
  }
  const shown = JOB_COLUMNS.filter((h) => data.headers.includes(h) || h === "Job URL");
  const head = document.createElement("tr");
  for (const h of shown) head.appendChild(el("th", h === "Job URL" ? "Link" : h));
  $("jobs-head").replaceChildren(head);
  const rows = [...data.rows].sort((a, b) => String(b["Date Found"] || "").localeCompare(String(a["Date Found"] || "")));
  $("jobs-body").replaceChildren(...rows.map((r) => {
    const tr = document.createElement("tr");
    for (const h of shown) {
      const value = r[h] == null ? "" : String(r[h]);
      const td = el("td");
      td.title = value;
      if (h === "Job URL" && /^https?:\/\//i.test(value)) {
        // tracker values come from job boards: only http(s) becomes a link
        const a = el("a", "open");
        a.href = value;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        td.appendChild(a);
      } else {
        td.textContent = value;
      }
      tr.appendChild(td);
    }
    return tr;
  }));
  $("jobs-note").textContent = data.error || `${data.rows.length} jobs`;
}

function showTab(name) {
  $("run").hidden = name !== "run";
  $("jobs").hidden = name !== "jobs";
  $("tab-run").setAttribute("aria-pressed", String(name === "run"));
  $("tab-jobs").setAttribute("aria-pressed", String(name === "jobs"));
  if (name === "jobs") loadJobs();
}

$("tab-run").onclick = () => showTab("run");
$("tab-jobs").onclick = () => showTab("jobs");
$("details").onchange = (e) => document.body.classList.toggle("details", e.target.checked);
$("send").onclick = async () => {
  const text = $("reply").value;
  if (text.trim() && (await post("/api/reply", { text }))) $("reply").value = "";
};
$("reply").onkeydown = (e) => { if (e.key === "Enter") $("send").click(); };
$("finish").onclick = () => post("/api/finish", {});
$("stop").onclick = async () => {
  if (!confirm("Stop the run? Background work ends too.")) return;
  stopping = true;
  setStatus(runStatus);
  if (!(await post("/api/stop", {}))) {
    stopping = false;
    setStatus(runStatus);
  }
};

setInterval(() => {
  const live = runStatus === "running" || runStatus === "asking" || runStatus === "waiting";
  if (live && !$("jobs").hidden) loadJobs();
}, 5000);

fetch("/api/state").then((r) => r.json()).then((s) => { $("workspace").textContent = s.workspace; });
loadCommands();
connect();
