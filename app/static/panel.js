// Keeps the panel live: every 10 seconds the page body is fetched again and swapped in,
// keeping open runs open and leaving the page alone while someone is typing.
(() => {
  const main = document.getElementById("live");
  if (document.getElementById("flowSvg")) return; // the flow page keeps itself live (flow.js)
  const busy = () => document.activeElement && ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName);
  setInterval(async () => {
    if (document.hidden || busy()) return;
    const open = new Set([...main.querySelectorAll("details[open]")].map((d) => d.id));
    try {
      const res = await fetch(location.href, { credentials: "same-origin" });
      if (!res.ok) return;
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      const stats = document.querySelector(".stats");
      if (stats) stats.replaceWith(doc.querySelector(".stats"));
      main.replaceChildren(...doc.getElementById("live").childNodes);
      open.forEach((id) => document.getElementById(id)?.setAttribute("open", ""));
    } catch {
      /* offline for a moment: try again next time */
    }
  }, 10000);
})();
