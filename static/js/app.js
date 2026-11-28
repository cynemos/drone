// CYNEPROD UI helpers: active nav, file links outside htmx, drop zones, HUD clock.
(function () {
  // Uploaded files must open as real files, never through hx-boost (which would swap a PDF into the page).
  document.addEventListener("htmx:beforeRequest", (e) => {
    const path = (e.detail.pathInfo && e.detail.pathInfo.requestPath) || "";
    if (e.detail.boosted && path.startsWith("/media/")) {
      e.preventDefault();
      window.open(path, "_blank", "noopener");
    }
  });

  function activeNav() {
    const here = location.pathname;
    let best = null, len = 0;
    document.querySelectorAll(".nav a").forEach((a) => {
      a.classList.remove("active");
      const p = new URL(a.href).pathname;
      const hit = a.hasAttribute("data-exact") ? here === p : here.startsWith(p);
      if (hit && p.length > len) { best = a; len = p.length; }
    });
    best && best.classList.add("active");
    document.body.classList.remove("nav-open");
  }

  function dropzones(root) {
    root.querySelectorAll("input[type=file]:not([data-dz])").forEach((input) => {
      input.dataset.dz = "1";
      const zone = document.createElement("label");
      zone.className = "dropzone";
      zone.innerHTML = '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v4h16v-4"/></svg>' +
        '<b>Dépose ' + (input.multiple ? "tes fichiers" : "le fichier") + " ici</b><span>ou clique pour choisir" +
        (input.accept && input.accept.includes("pdf") ? " · PDF" : "") + "</span><em class=\"dz-files\"></em>";
      input.parentNode.insertBefore(zone, input);
      zone.appendChild(input);
      const show = () => {
        const names = [...input.files].map((f) => f.name);
        zone.querySelector(".dz-files").textContent = names.join(" · ");
        zone.classList.toggle("has-file", names.length > 0);
      };
      input.addEventListener("change", show);
      ["dragenter", "dragover"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add("over"); }));
      ["dragleave", "drop"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove("over"); }));
      zone.addEventListener("drop", (e) => {
        if (!e.dataTransfer.files.length) return;
        input.files = e.dataTransfer.files;
        show();
        if (input.dataset.autosubmit !== undefined) input.form.requestSubmit();
      });
      if (input.dataset.autosubmit !== undefined) input.addEventListener("change", () => input.files.length && input.form.requestSubmit());
    });
  }

  function clock() {
    const l = document.getElementById("clock-local"), u = document.getElementById("clock-utc");
    if (!l) return;
    const d = new Date(), z = (n) => String(n).padStart(2, "0");
    l.textContent = `${z(d.getHours())}:${z(d.getMinutes())}`;
    u.textContent = `${z(d.getUTCHours())}:${z(d.getUTCMinutes())}`;
  }

  function init(root) { activeNav(); dropzones(root || document); clock(); }
  document.addEventListener("DOMContentLoaded", () => init(document));
  document.addEventListener("htmx:afterSettle", (e) => init(e.target));
  setInterval(clock, 15000);
})();
