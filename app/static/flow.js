// The live flow: every few seconds it asks the server for the agent's latest steps and plays each new
// step on the diagram: the tool lights up, says what it got and did, and a label carries the result
// along the arrow to the next tool. It only shows; the agent saves everything in the database itself.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.getElementById("flowSvg");
  const DEFS = JSON.parse(document.getElementById("toolDefs").textContent);
  const KIND = { ai: "AI", rule: "Rule", person: "Person decides", agent: "Agent" };
  const $ = (id) => document.getElementById(id);

  // Where each tool sits, and the arrows between them.
  const POS = {
    mail_reader: [100, 100], company_intel: [345, 100], student_reader: [590, 100], profile_reader: [835, 100], readiness_audit: [1080, 100],
    jd_reader: [100, 280], eligibility: [345, 280], matcher: [590, 280], shortlist: [835, 280], whatsapp: [1080, 280],
    drive_reminder: [100, 460], follow_up: [345, 460], prep_coach: [590, 460], mock_interview: [835, 460], reply_reader: [1080, 460],
    report_builder: [100, 640], offer_verifier: [345, 640], outcome_recorder: [590, 640], practice_checker: [835, 640], mentor_alert: [1080, 640],
  };
  const EDGES = {
    "mail_reader>jd_reader": "M100 100V280", "jd_reader>company_intel": "M100 280H222V100H345",
    "company_intel>eligibility": "M345 100V280",
    "student_reader>profile_reader": "M590 100H835", "profile_reader>matcher": "M835 100V190H590V280",
    "eligibility>matcher": "M345 280H590",
    "matcher>shortlist": "M590 280H835", "shortlist>whatsapp": "M835 280H1080",
    "whatsapp>reply_reader": "M1080 280V460", "reply_reader>whatsapp": "M1080 460V280",
    "reply_reader>mock_interview": "M1080 460H835", "reply_reader>practice_checker": "M1080 460V540H835V640",
    "practice_checker>prep_coach": "M835 640H712V460H590",
    "drive_reminder>whatsapp": "M100 460V350H1000V280", "follow_up>whatsapp": "M345 460V362H1020V280",
    "prep_coach>whatsapp": "M590 460V378H1060V280", "mock_interview>whatsapp": "M835 460V394H1100V280",
    "follow_up>mentor_alert": "M345 460V570H1080V640", "mentor_alert>whatsapp": "M1080 640H1212V280H1080",
    "outcome_recorder>offer_verifier": "M590 640H345", "offer_verifier>report_builder": "M345 640H100",
    "outcome_recorder>whatsapp": "M590 640V588H1150V280",
  };
  const DASHED = new Set(["reply_reader>whatsapp", "mentor_alert>whatsapp", "outcome_recorder>whatsapp"]);
  const DIAMOND = "follow_up";

  const el = (tag, attrs = {}, text) => {
    const e = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
    if (text != null) e.textContent = text;
    return e;
  };
  const lines = (s, n = 26) => {
    const out = [];
    let cur = "";
    for (const w of String(s).split(/\s+/)) {
      if ((cur + " " + w).trim().length > n) { out.push(cur.trim()); cur = w; } else cur += " " + w;
      if (out.length === 2) break;
    }
    if (out.length < 2 && cur.trim()) out.push(cur.trim());
    if (out.length === 2 && String(s).length > out.join(" ").length + 1) out[1] = out[1].replace(/.{0,2}$/, "…");
    return out;
  };

  // ---------- drawing ----------
  function draw() {
    for (const [k, d] of Object.entries(EDGES)) {
      svg.append(el("path", { d, id: "e-" + k, class: "edge" + (DASHED.has(k) ? " dashed" : "") }));
    }
    svg.append(el("text", { x: 700, y: 562, class: "edge-label" }, "no reply after reminders"));
    for (const [id, [x, y]] of Object.entries(POS)) {
      const t = DEFS[id], g = el("g", { id: "n-" + id, class: "node idle k-" + t.kind });
      if (id === DIAMOND) g.append(el("polygon", { points: `${x - 90},${y} ${x},${y - 58} ${x + 90},${y} ${x},${y + 58}`, class: "shape" }));
      else g.append(el("rect", { x: x - 95, y: y - 40, width: 190, height: 80, rx: 14, class: "shape" }));
      g.append(el("text", { x, y: y - 3, class: "name" }, t.name));
      g.append(el("text", { x, y: y + 19, class: "kind" }, KIND[t.kind]));
      g.append(el("text", { x: x - 92, y: y - (id === DIAMOND ? 64 : 50), class: "badge" }, ""));
      g.append(el("g", { class: "result" }));
      svg.append(g);
    }
    const pk = el("g", { id: "packet", opacity: 0 });
    pk.append(el("rect", { y: -15, height: 30, rx: 15 }));
    pk.append(el("text", { y: 5 }));
    svg.append(pk);
  }

  function setNode(id, state, badge, result) {
    const g = $("n-" + id);
    if (!g) return;
    g.setAttribute("class", `node ${state} k-${DEFS[id].kind}`);
    g.querySelector(".badge").textContent = badge || "";
    if (result != null) {
      const box = g.querySelector(".result"), [x, y] = POS[id], ls = lines(result);
      box.replaceChildren(el("rect", { x: x - 100, y: y + (id === DIAMOND ? 64 : 48), width: 200, height: 14 + ls.length * 18, rx: 8 }));
      ls.forEach((l, i) => box.append(el("text", { x, y: y + (id === DIAMOND ? 82 : 66) + i * 18 }, l)));
    }
  }

  function resetNodes() {
    for (const id of Object.keys(POS)) {
      setNode(id, "idle", "");
      $("n-" + id).querySelector(".result").replaceChildren();
    }
    last = null;
  }

  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Speed is the viewer's choice; Pause holds the current step on screen, Next step moves one at a time.
  const pace = () => Number($("speed").value);
  const sleep = (ms) => new Promise((r) => setTimeout(r, reduced ? 0 : ms * pace()));
  let paused = false, wake = null;
  const gate = () => (paused ? new Promise((r) => { wake = r; }) : Promise.resolve());

  function travel(from, to, label) {
    const p = $("e-" + from + ">" + to);
    if (!p || reduced) return Promise.resolve();
    const pk = $("packet"), txt = String(label).slice(0, 28), w = Math.max(90, txt.length * 7.6 + 24);
    pk.querySelector("text").textContent = txt;
    pk.querySelector("rect").setAttribute("width", w);
    pk.querySelector("rect").setAttribute("x", -w / 2);
    pk.setAttribute("opacity", 1);
    const L = p.getTotalLength(), t0 = performance.now(), dur = 1500 * pace();
    return new Promise((done) => {
      const frame = (now) => {
        const q = Math.min(1, (now - t0) / dur), e = q < 0.5 ? 2 * q * q : 1 - (-2 * q + 2) ** 2 / 2;
        const pt = p.getPointAtLength(e * L);
        pk.setAttribute("transform", `translate(${pt.x},${pt.y})`);
        if (q < 1) requestAnimationFrame(frame); else { pk.setAttribute("opacity", 0); done(); }
      };
      requestAnimationFrame(frame);
    });
  }

  // ---------- telling ----------
  function nextTool(run, i) {
    const later = run.steps.slice(i + 1).find((s) => s.type === "call" || s.type === "wait");
    if (later) return DEFS[later.tool].name;
    const st = run.steps[i];
    return st.type === "done" ? "Nothing: this run is finished" : (DEFS[st.tool]?.next || []).map((n) => DEFS[n].name).join(" or ") || "–";
  }

  function tell(run, st, i) {
    $("nWho").textContent = `${run.who}${run.subject ? " · " + run.subject : ""} · ${run.trigger}`;
    const t = DEFS[st.tool] || DEFS.agent;
    const say = { see: "The agent sees", think: "The agent decides", block: "Safety", wait: "Waiting for a person", done: "Run finished" }[st.type];
    $("nSay").textContent = st.type === "call" ? `${t.name}: ${st.output || st.text}` : `${say}: ${st.text}`;
    $("tName").textContent = t.name;
    $("tKind").textContent = KIND[t.kind];
    $("tDoes").textContent = t.does;
    $("tGot").textContent = st.text;
    $("tGave").textContent = st.output || (st.type === "call" ? "–" : say);
    $("tNext").textContent = nextTool(run, i);
    $("tWait").innerHTML = st.type === "wait" && run.status === "waiting"
      ? $(run.review ? "reviewTpl" : "decideTpl").innerHTML.replaceAll("__RUN__", run.id)
      : "";
  }

  // ---------- tasks by kind ----------
  const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  let groups = [];
  function drawGroups(current) {
    $("groups").innerHTML = groups.map((g) => `
      <article class="card task${g.tools.includes(current) ? " hot" : ""}${g.key === "blocked" && g.count ? " alert" : ""}">
        <header><h3>${esc(g.label)}</h3><b class="count">${g.count}</b></header>
        <p class="muted small">${esc(g.about)}</p>
        <ul>${g.items.map((it) => `<li class="lv-${esc(it.level)}"><b>${esc(it.who)}</b> ${esc(it.text.length > 110 ? it.text.slice(0, 110) + "…" : it.text)}</li>`).join("") || "<li class=\"muted\">Nothing yet today</li>"}</ul>
      </article>`).join("");
  }

  // ---------- the queue ----------
  const seen = new Set(), queue = [];
  let playing = false, last = null, first = true;

  async function play() {
    if (playing) return;
    playing = true;
    while (queue.length) {
      await gate();
      const { run, st, i } = queue.shift();
      $("qCount").textContent = queue.length ? `${queue.length} more steps to show` : "Up to date";
      if (!last || last.run !== run.id) resetNodes();
      tell(run, st, i);
      drawGroups(st.type === "block" ? "__blocked__" : st.tool);
      if (st.type === "call" || st.type === "wait") {
        if (last && last.run === run.id) await travel(last.tool, st.tool, st.output || st.text);
        setNode(st.tool, "work", st.type === "wait" ? "Waiting for staff" : "Working");
        await sleep(2200);
        const level = st.level === "error" ? "fail" : st.type === "wait" ? "wait" : "done";
        setNode(st.tool, level, { fail: "Failed", wait: "Waiting for staff", done: "Done" }[level], st.output || st.text);
        last = { run: run.id, tool: st.tool };
      } else {
        await sleep(st.type === "think" ? 2600 : 1400);
      }
      await sleep(1200);
    }
    playing = false;
    $("qCount").textContent = "Up to date";
  }

  async function poll() {
    try {
      const res = await fetch("/panel/feed", { credentials: "same-origin" });
      if (!res.ok) return;
      const { runs, stats, groups: g } = await res.json();
      groups = g.map((x) => (x.key === "blocked" ? { ...x, tools: ["__blocked__"] } : x));
      if (!playing) drawGroups(null);
      Object.entries(stats).forEach(([k, v]) => { const d = document.querySelector(`[data-stat="${k}"]`); if (d) d.textContent = v; });
      runs.forEach((run, r) => run.steps.forEach((st, i) => {
        const key = `${run.id}:${i}`;
        if (seen.has(key)) return;
        seen.add(key);
        // On first load, replay only the latest run; older ones are already in Activity and Logs.
        if (!first || r === runs.length - 1) queue.push({ run, st, i });
      }));
      first = false;
      play();
    } catch {
      /* offline for a moment */
    }
  }

  // ---------- imports ----------
  const msg = $("importMsg");
  const show = (text, ok) => { msg.textContent = text; msg.className = "import-msg " + (ok ? "ok" : "bad"); };
  const fresh = () => { queue.length = 0; poll(); }; // drop older steps still waiting, so the new work plays first

  document.querySelectorAll("[data-show]").forEach((chip) => chip.addEventListener("click", () => {
    document.querySelectorAll("[data-show]").forEach((c) => {
      const on = c === chip;
      c.classList.toggle("on", on);
      c.setAttribute("aria-pressed", on);
      document.querySelectorAll(`[data-import="${c.dataset.show}"]`).forEach((f) => { f.hidden = !on; });
    });
    msg.textContent = "";
  }));

  document.querySelectorAll("[data-import]").forEach((form) => form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = form.querySelector("button");
    btn.disabled = true;
    msg.className = "import-msg";
    msg.textContent = "Checking…";
    try {
      const res = await fetch(form.getAttribute("action"), { method: "POST", body: new FormData(form), credentials: "same-origin" });
      const out = await res.json();
      if (out.ok) { show(`Saved. ${out.summary}. Watch the agent below.`, true); form.reset(); fresh(); }
      else show("Not imported: " + (out.problems || [out.detail]).flat().map((p) => p.msg || p).join(" · "), false);
    } catch {
      show("Could not reach the server. Try again.", false);
    }
    btn.disabled = false;
  }));

  document.querySelectorAll("[data-demo]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      const res = await fetch(`/panel/demo/${b.dataset.demo}`, { method: "POST", credentials: "same-origin" });
      const out = await res.json();
      if (b.dataset.demo === "load") show(out.loaded ? "Sample students, practice bank and three sample mails loaded. The agent read the inbox: check each job (box on the right, or Agent activity)." : "Sample data is already loaded.", true);
      else show(`${out.day}: ${out.checks} daily checks${out.results ? `, results for ${out.results} students` : ""}. Watch below.`, true);
      fresh();
    } catch {
      show("Could not reach the server.", false);
    }
    b.disabled = false;
  }));

  $("pauseB").addEventListener("click", () => {
    paused = !paused;
    $("pauseB").textContent = paused ? "Play" : "Pause";
    if (!paused && wake) wake();
  });
  $("nextB").addEventListener("click", () => {
    if (!paused) { paused = true; $("pauseB").textContent = "Play"; return; }
    if (wake) wake();
  });

  draw();
  poll();
  setInterval(poll, 4000);
})();
