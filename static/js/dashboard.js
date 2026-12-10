/** Graphiques du tableau de bord (Chart.js). Données injectées via json_script. */
(() => {
  "use strict";
  const el = document.getElementById("chart-data");
  if (!el || !window.Chart) return;
  const data = JSON.parse(el.textContent);
  Chart.defaults.color = "#c9c3e6";
  Chart.defaults.borderColor = "rgba(255,255,255,0.08)";
  Chart.defaults.font.family = "system-ui, -apple-system, Segoe UI, Roboto, sans-serif";

  new Chart(document.getElementById("donut"), {
    type: "doughnut",
    data: { labels: data.donut.labels, datasets: [{ data: data.donut.values, backgroundColor: data.donut.colors, borderWidth: 0 }] },
    options: { cutout: "62%", plugins: { legend: { position: "bottom" } } },
  });

  const mood = data.mood.points;
  const day = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
  new Chart(document.getElementById("mood"), {
    type: "line",
    data: {
      labels: mood.map((p) => day(p.date)),
      datasets: [
        {
          label: "Rêve",
          data: mood.map((p) => p.score),
          showLine: false,
          pointRadius: 6,
          pointHoverRadius: 8,
          pointBackgroundColor: mood.map((p) => p.color),
          pointBorderColor: "#120f2e",
        },
        {
          label: "Tendance",
          data: data.mood.trend,
          borderColor: "rgba(255,255,255,0.85)",
          borderWidth: 2,
          borderDash: [6, 4],
          tension: 0.35,
          pointRadius: 0,
          fill: false,
        },
      ],
    },
    options: {
      interaction: { mode: "index", intersect: false },
      scales: {
        y: {
          min: -100,
          max: 100,
          ticks: { stepSize: 50, callback: (v) => (v === 100 ? "☀ +100" : v === -100 ? "⛈ −100" : v) },
          grid: { color: (ctx) => (ctx.tick.value === 0 ? "rgba(255,255,255,0.35)" : "rgba(255,255,255,0.08)") },
        },
      },
      plugins: {
        legend: { position: "bottom" },
        tooltip: {
          callbacks: {
            title: (items) => mood[items[0].dataIndex].title,
            label: (item) =>
              item.datasetIndex === 0
                ? `${mood[item.dataIndex].emotion} · tonalité ${item.raw}`
                : `Tendance : ${item.raw}`,
          },
        },
      },
    },
  });

  new Chart(document.getElementById("radar"), {
    type: "radar",
    data: { labels: data.radar.labels, datasets: [{ label: "Intensité moyenne", data: data.radar.values, backgroundColor: "rgba(160,108,213,0.3)", borderColor: "#c8a2ff", pointBackgroundColor: "#c8a2ff" }] },
    options: { scales: { r: { beginAtZero: true, grid: { color: "rgba(255,255,255,0.1)" }, angleLines: { color: "rgba(255,255,255,0.1)" }, ticks: { display: false } } }, plugins: { legend: { display: false } } },
  });

  new Chart(document.getElementById("weekday"), {
    type: "bar",
    data: { labels: data.weekday.labels, datasets: [{ label: "Rêves", data: data.weekday.values, backgroundColor: "#7b61ff", borderRadius: 6 }] },
    options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }, plugins: { legend: { display: false } } },
  });
})();
