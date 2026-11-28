// Quote / invoice editor: add lines (empty or from the price list), live totals HT / TTC.
(function () {
  const fmt = (n) => n.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";
  const num = (el) => parseFloat((el && el.value || "0").replace(",", ".")) || 0;

  function totals(editor) {
    let ht = 0, vat = 0;
    const withVat = editor.classList.contains("with-vat");
    editor.querySelectorAll("#line-rows .line-row").forEach((row) => {
      const del = row.querySelector('input[name$="-DELETE"]');
      const q = row.querySelector('input[name$="-quantity"]'), p = row.querySelector('input[name$="-unit_price"]');
      const r = row.querySelector('input[name$="-vat_rate"]');
      const t = Math.round(num(q) * num(p) * 100) / 100;
      const gone = !!(del && del.checked);
      row.classList.toggle("deleted", gone);
      row.querySelector(".line-total").textContent = fmt(t);
      if (!gone) { ht += t; if (withVat) vat += t * num(r) / 100; }
    });
    const out = editor.querySelector("#piece-total"), ttc = editor.querySelector("#piece-ttc");
    if (out) out.textContent = fmt(ht);
    if (ttc) ttc.textContent = fmt(ht + Math.round(vat * 100) / 100);
  }

  function addLine(editor, data) {
    const tbody = editor.querySelector("#line-rows"), tpl = editor.querySelector("#line-template");
    const total = editor.querySelector('input[name="lines-TOTAL_FORMS"]');
    const i = parseInt(total.value, 10);
    tbody.insertAdjacentHTML("beforeend", tpl.innerHTML.replace(/__prefix__/g, i));
    total.value = i + 1;
    const row = tbody.lastElementChild;
    const vat = row.querySelector('input[name$="-vat_rate"]');
    if (vat) vat.value = editor.dataset.defaultVat || "0";
    if (data) {
      row.querySelector('input[name$="-description"]').value = data.d;
      row.querySelector('select[name$="-unit"]').value = data.u;
      row.querySelector('input[name$="-unit_price"]').value = data.p;
      row.querySelector('input[name$="-quantity"]').value = "1";
    }
    (data ? row.querySelector('input[name$="-quantity"]') : row.querySelector("input")).focus();
    totals(editor);
  }

  function init() {
    const editor = document.querySelector(".piece-editor");
    if (!editor || editor.dataset.ready) return;
    editor.dataset.ready = "1";
    const services = JSON.parse((document.getElementById("services-data") || {}).textContent || "[]");
    editor.querySelector("#add-line").addEventListener("click", () => addLine(editor));
    const cat = editor.querySelector("#catalogue");
    if (cat) cat.addEventListener("change", () => {
      const s = services.find((x) => String(x.id) === cat.value);
      if (s) {
        // reuse the first empty line if any
        const empty = [...editor.querySelectorAll("#line-rows .line-row")].find((r) => !r.querySelector('input[name$="-description"]').value);
        if (empty) {
          empty.querySelector('input[name$="-description"]').value = s.d;
          empty.querySelector('select[name$="-unit"]').value = s.u;
          empty.querySelector('input[name$="-unit_price"]').value = s.p;
          totals(editor);
        } else addLine(editor, s);
      }
      cat.value = "";
    });
    editor.addEventListener("input", () => totals(editor));
    editor.addEventListener("change", () => totals(editor));
    totals(editor);
  }

  document.addEventListener("DOMContentLoaded", init);
  document.addEventListener("htmx:afterSettle", init);
})();
