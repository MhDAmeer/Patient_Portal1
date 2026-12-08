(function () {
  "use strict";
  var dataEl = document.getElementById("chart-data");
  var canvas = document.getElementById("history-chart");
  if (!dataEl || !canvas || !window.Chart) return;
  var d = JSON.parse(dataEl.textContent);

  var datasets = [{
    label: d.label, data: d.values, borderColor: "#1d6fe0", backgroundColor: "rgba(29,111,224,.12)",
    fill: true, tension: 0.3, pointRadius: 4, pointBackgroundColor: "#1d6fe0"
  }];
  function band(name, value) {
    return { label: name, data: d.labels.map(function () { return value; }), borderColor: "#9db4d3", borderDash: [6, 6], pointRadius: 0, fill: false };
  }
  if (d.low !== null && d.low !== undefined) datasets.push(band("Reference low", d.low));
  if (d.high !== null && d.high !== undefined) datasets.push(band("Reference high", d.high));

  new Chart(canvas, {
    type: "line",
    data: { labels: d.labels, datasets: datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: "bottom" } },
      scales: { y: { title: { display: !!d.unit, text: d.unit } } }
    }
  });
})();
