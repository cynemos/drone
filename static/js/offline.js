// Offline queue: POSTs made without network inside [data-offline] (pre-flight checklist, flight entry,
// task updates) are stored on the device and replayed when the connection is back.
(function () {
  const KEY = "cyneprod-offline-queue";
  const load = () => JSON.parse(localStorage.getItem(KEY) || "[]");
  const save = (q) => { localStorage.setItem(KEY, JSON.stringify(q)); badge(); };
  const cookie = (n) => (document.cookie.match("(^|;)\\s*" + n + "=([^;]+)") || [])[2] || "";

  function toast(msg, kind) {
    const box = document.querySelector(".flashes");
    if (!box) return;
    const d = document.createElement("div");
    d.className = "flash " + (kind || "info");
    d.textContent = msg;
    box.appendChild(d);
    setTimeout(() => d.remove(), 6000);
  }

  function badge() {
    const n = load().length;
    let b = document.getElementById("offline-badge");
    if (!b) {
      const bar = document.querySelector(".top-actions");
      if (!bar) return;
      b = document.createElement("span");
      b.id = "offline-badge";
      b.className = "pill warn";
      bar.prepend(b);
    }
    b.textContent = navigator.onLine ? `${n} saisie(s) à envoyer` : `Hors ligne${n ? " · " + n + " en attente" : ""}`;
    b.style.display = n || !navigator.onLine ? "" : "none";
  }

  function enqueue(path, params) {
    const q = load();
    q.push({ path, body: new URLSearchParams(params).toString(), at: new Date().toISOString() });
    save(q);
    toast("Hors ligne : saisie gardée sur l'appareil, envoi automatique au retour du réseau.", "warning");
  }

  async function flush() {
    if (!navigator.onLine) return badge();
    let q = load();
    if (!q.length) return badge();
    const left = [];
    for (const item of q) {
      try {
        const res = await fetch(item.path, {
          method: "POST", body: item.body, credentials: "same-origin",
          headers: { "Content-Type": "application/x-www-form-urlencoded", "X-CSRFToken": decodeURIComponent(cookie("csrftoken")) },
        });
        if (!res.ok && res.status >= 500) left.push(item);
      } catch (e) { left.push(item); }
    }
    save(left);
    const sent = q.length - left.length;
    if (sent) toast(`${sent} saisie(s) hors ligne envoyée(s).`, "success");
  }

  // htmx requests (boosted forms, checklist toggles)
  document.addEventListener("htmx:beforeRequest", (evt) => {
    const cfg = evt.detail.requestConfig || {};
    if (navigator.onLine || (cfg.verb || "").toLowerCase() !== "post") return;
    if (!evt.detail.elt.closest("[data-offline]")) return;
    evt.preventDefault();
    const params = cfg.formData ? [...cfg.formData.entries()].filter(([, v]) => typeof v === "string") : [];
    enqueue(cfg.path, params);
    const li = evt.detail.elt.closest("li, tr");
    if (li) li.classList.add("queued");
  });

  // plain form submits (non-htmx)
  document.addEventListener("submit", (evt) => {
    const form = evt.target;
    if (navigator.onLine || !form.closest("[data-offline]") || (form.method || "").toLowerCase() !== "post") return;
    evt.preventDefault();
    evt.stopImmediatePropagation();
    const fd = new FormData(form);
    enqueue(form.action || location.pathname, [...fd.entries()].filter(([, v]) => typeof v === "string"));
    form.reset();
  }, true);

  // "Préparer hors ligne": warm the cache with the pages needed on site
  document.addEventListener("click", async (evt) => {
    const btn = evt.target.closest("[data-precache]");
    if (!btn) return;
    evt.preventDefault();
    const urls = btn.dataset.precache.split(" ").filter(Boolean);
    let ok = 0;
    for (const u of urls) { try { if ((await fetch(u, { credentials: "same-origin" })).ok) ok++; } catch (e) { /* offline */ } }
    toast(`${ok}/${urls.length} page(s) disponibles hors ligne sur cet appareil.`, ok === urls.length ? "success" : "warning");
  });

  // live post-production stopwatch
  setInterval(() => document.querySelectorAll(".chrono[data-start]").forEach((el) => {
    const s = Math.max(0, Math.floor((Date.now() - Date.parse(el.dataset.start)) / 1000));
    el.textContent = `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }), 1000);

  // "Installer l'appli": Android / desktop Chrome offer a native prompt; iOS needs Share > Add to Home Screen.
  let installEvent = null;
  const standalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const showInstall = () => document.querySelectorAll(".install-app").forEach((el) => { el.hidden = standalone() || !(installEvent || ios); });
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e; showInstall(); });
  window.addEventListener("appinstalled", () => { installEvent = null; showInstall(); toast("Appli installée sur l'appareil.", "success"); });
  document.addEventListener("click", async (evt) => {
    const link = evt.target.closest(".install-app");
    if (!link || !installEvent) return;  // iOS: the link opens the help section with the steps
    evt.preventDefault();
    installEvent.prompt();
    await installEvent.userChoice;
    installEvent = null;
    showInstall();
  });
  document.addEventListener("htmx:afterSettle", showInstall);

  window.addEventListener("online", flush);
  window.addEventListener("offline", badge);
  document.addEventListener("DOMContentLoaded", () => {
    flush();
    showInstall();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
})();
