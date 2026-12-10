/**
 * Avancement en temps réel via Server-Sent Events.
 * Le serveur pousse chaque étape dès qu'elle commence ; à la fin, la page se
 * recharge pour afficher le résultat. Si SSE échoue, le polling HTMX (5 s)
 * prend le relais automatiquement.
 */
(() => {
  "use strict";
  const box = document.getElementById("status");
  const url = box && box.dataset.eventsUrl;
  if (!url || !window.EventSource) return;

  const source = new EventSource(url);
  source.onmessage = (event) => {
    let data;
    try { data = JSON.parse(event.data); } catch { return; }
    if (data.final) {
      source.close();
      window.location.reload();
      return;
    }
    const current = document.getElementById("status");
    if (!current) return;
    const label = current.querySelector("[data-status-label]");
    const bar = current.querySelector("[data-status-progress]");
    if (label) label.textContent = data.label;
    if (bar) {
      bar.setAttribute("aria-valuenow", data.progress);
      bar.firstElementChild.style.width = `${data.progress}%`;
    }
    current.querySelectorAll("[data-step]").forEach((li) => {
      li.classList.toggle("text-light", data.progress >= Number(li.dataset.step));
    });
  };
  // En cas d'erreur, EventSource se reconnecte seul (directive "retry" du serveur).
  window.addEventListener("beforeunload", () => source.close());
})();
