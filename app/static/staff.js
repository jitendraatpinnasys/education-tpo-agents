// Staff screens: send a form or a test-mode button to the server, say what happened in plain words,
// then reload the page so it shows the agent's new work.
(() => {
  const msg = document.getElementById("importMsg");
  const say = (text, ok) => {
    if (!msg) return;
    msg.textContent = text;
    msg.className = "import-msg " + (ok ? "ok" : "bad");
  };
  const reload = () => setTimeout(() => location.reload(), 1200);
  const post = async (url, body) => {
    const res = await fetch(url, { method: "POST", body, credentials: "same-origin" });
    return res.json();
  };

  document.querySelectorAll("form[data-import]").forEach((form) => form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = form.querySelector("button");
    btn.disabled = true;
    say("Working…", true);
    try {
      const out = await post(form.getAttribute("action"), new FormData(form));
      if (out.ok) { say(`Done. ${out.summary}.`, true); reload(); }
      else say("Not done: " + (out.problems || [out.detail]).flat().map((p) => p.msg || p).join(" · "), false);
    } catch {
      say("Could not reach the server. Try again.", false);
    }
    btn.disabled = false;
  }));

  document.querySelectorAll("[data-demo]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      const out = await post(`/panel/demo/${b.dataset.demo}`);
      if (b.dataset.demo === "load") say(out.loaded ? "Sample students, practice bank and three sample mails loaded." : "Sample data is already loaded.", true);
      else say(`Moved to ${out.day}: ${out.checks} daily checks${out.results ? `, results for ${out.results} students` : ""}.`, true);
      reload();
    } catch {
      say("Could not reach the server.", false);
    }
    b.disabled = false;
  }));
})();

document.querySelectorAll("[data-print]").forEach((b) => b.addEventListener("click", () => window.print()));
