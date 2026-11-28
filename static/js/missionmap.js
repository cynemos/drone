// Mission map: IGN Plan + DGAC/IGN "restrictions UAS" layer, point + radius.
// Editable mode (form): click to place the point, fills #id_latitude / #id_longitude.
(function () {
  const WMTS = (layer, fmt) =>
    `https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=${layer}&STYLE=normal` +
    `&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&FORMAT=${fmt}`;

  function init(el) {
    if (el.dataset.ready || !window.L) return;
    el.dataset.ready = "1";
    const editable = el.dataset.editable === "1";
    const latIn = document.getElementById("id_latitude");
    const lonIn = document.getElementById("id_longitude");
    const radIn = document.getElementById("id_radius_m");
    let lat = parseFloat(el.dataset.lat || (latIn && latIn.value.replace(",", ".")));
    let lon = parseFloat(el.dataset.lon || (lonIn && lonIn.value.replace(",", ".")));
    const radius = () => parseInt((radIn && radIn.value) || el.dataset.radius || 100, 10);
    const has = !isNaN(lat) && !isNaN(lon);

    const map = L.map(el).setView(has ? [lat, lon] : [46.6, 2.4], has ? 15 : 6);
    const plan = L.tileLayer(WMTS("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png"), {
      maxZoom: 19, attribution: "© IGN Géoplateforme" }).addTo(map);
    const ortho = L.tileLayer(WMTS("ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg"), { maxZoom: 19, attribution: "© IGN" });
    const drones = L.tileLayer(WMTS("TRANSPORTS.DRONES.RESTRICTIONS", "image/png"), {
      maxZoom: 19, opacity: 0.65, attribution: "Restrictions UAS © DGAC / IGN" }).addTo(map);
    L.control.layers({ "Plan IGN": plan, "Photos aériennes": ortho }, { "Restrictions drones (DGAC)": drones }).addTo(map);

    let marker = null, circle = null;
    function place(la, lo, pan) {
      if (marker) { marker.setLatLng([la, lo]); circle.setLatLng([la, lo]).setRadius(radius()); }
      else {
        marker = L.marker([la, lo]).addTo(map);
        circle = L.circle([la, lo], { radius: radius(), color: "#0ea5e9", weight: 2, fillOpacity: 0.12 }).addTo(map);
      }
      if (pan) map.setView([la, lo], Math.max(map.getZoom(), 15));
    }
    if (has) place(lat, lon, false);

    if (editable) {
      map.on("click", (e) => {
        latIn.value = e.latlng.lat.toFixed(6);
        lonIn.value = e.latlng.lng.toFixed(6);
        place(e.latlng.lat, e.latlng.lng, false);
      });
      radIn && radIn.addEventListener("input", () => circle && circle.setRadius(radius()));
      const btn = document.getElementById("geocode-btn");
      btn && btn.addEventListener("click", async () => {
        const q = [document.getElementById("id_address").value, document.getElementById("id_commune").value].join(" ").trim();
        if (!q) return;
        btn.textContent = "Recherche…";
        try {
          const r = await fetch("https://data.geopf.fr/geocodage/search?limit=1&q=" + encodeURIComponent(q));
          const f = (await r.json()).features[0];
          if (f) {
            const [lo, la] = f.geometry.coordinates;
            latIn.value = la.toFixed(6); lonIn.value = lo.toFixed(6);
            const com = document.getElementById("id_commune");
            if (com && !com.value) com.value = f.properties.city || "";
            place(la, lo, true);
          } else alert("Adresse introuvable");
        } finally { btn.textContent = "Localiser l'adresse"; }
      });
    }
    setTimeout(() => map.invalidateSize(), 50);
  }

  // Flight track from an imported log: [lat, lon] or [lat, lon, height m, speed km/h] points.
  function initTrack(el) {
    if (el.dataset.ready || !window.L) return;
    const data = document.getElementById("track-data");
    const pts = data ? JSON.parse(data.textContent) : [];
    if (pts.length < 2) return;
    el.dataset.ready = "1";
    const map = L.map(el);
    const plan = L.tileLayer(WMTS("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png"), {
      maxZoom: 19, attribution: "© IGN Géoplateforme" });
    const ortho = L.tileLayer(WMTS("ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg"), { maxZoom: 19, attribution: "© IGN" }).addTo(map);
    L.control.layers({ "Photos aériennes": ortho, "Plan IGN": plan }).addTo(map);
    const top = Math.max(1, ...pts.map((p) => p[2] || 0));
    const color = (h) => {  // cyan (low) to orange (high)
      const t = Math.min(1, (h || 0) / top);
      return `rgb(${Math.round(34 + t * 215)},${Math.round(211 - t * 96)},${Math.round(238 - t * 216)})`;
    };
    const ll = pts.map((p) => [p[0], p[1]]);
    if (pts[0].length > 2) {
      for (let i = 1; i < pts.length; i++) {
        L.polyline([ll[i - 1], ll[i]], { color: color(pts[i][2]), weight: 4, opacity: 0.95 })
          .bindTooltip(`${pts[i][2]} m · ${pts[i][3]} km/h`, { sticky: true }).addTo(map);
      }
    } else {
      L.polyline(ll, { color: "#22d3ee", weight: 4 }).addTo(map);
    }
    L.circleMarker(ll[0], { radius: 7, color: "#fff", weight: 2, fillColor: "#22c55e", fillOpacity: 1 })
      .bindTooltip("Départ").addTo(map);
    L.circleMarker(ll[ll.length - 1], { radius: 6, color: "#fff", weight: 2, fillColor: "#ef4444", fillOpacity: 1 })
      .bindTooltip("Fin").addTo(map);
    map.fitBounds(L.latLngBounds(ll).pad(0.2), { maxZoom: 18 });
    setTimeout(() => map.invalidateSize(), 50);
  }

  const run = () => {
    document.querySelectorAll(".missionmap").forEach(init);
    document.querySelectorAll(".trackmap").forEach(initTrack);
  };
  document.addEventListener("DOMContentLoaded", run);
  document.addEventListener("htmx:afterSettle", run);
  window.addEventListener("load", run);
})();
