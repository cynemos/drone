// Quote / invoice editor: add lines from the formset template, live totals.
(function () {
  const fmt = (n) => n.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";
  const num = (el) => parseFloat((el && el.value || "0").replace(",", ".")) || 0;

  function totals(editor) {
    let sum = 0;
    editor.querySelectorAll(".line-row").forEach((row) => {
      const del = row.querySelector('input[name$="-DELETE"]');
      const q = row.querySelector('input[name$="-quantity"]'), p = row.querySelector('input[name$="-unit_price"]');
      const t = Math.round(num(q) * num(p) * 100) / 100;
      row.classList.toggle("deleted", !!(del && del.checked));
      row.querySelector(".line-total").textContent = fmt(t);
      if (!del || !del.checked) sum += t;
    });
    const out = editor.querySelector("#piece-total");
    if (out) out.textContent = fmt(sum);
  }

  function init(root) {
    const editor = (root || document).querySelector(".piece-editor");
    if (!editor || editor.dataset.ready) return;
    editor.dataset.ready = "1";
    const tbody = editor.querySelector("#line-rows"), tpl = editor.querySelector("#line-template");
    const total = editor.querySelector('input[name="lines-TOTAL_FORMS"]');
    editor.querySelector("#add-line").addEventListener("click", () => {
      const i = parseInt(total.value, 10);
      tbody.insertAdjacentHTML("beforeend", tpl.innerHTML.replace(/__prefix__/g, i));
      total.value = i + 1;
      tbody.lastElementChild.querySelector("input").focus();
      totals(editor);
    });
    editor.addEventListener("input", () => totals(editor));
    editor.addEventListener("change", () => totals(editor));
    totals(editor);
  }

  document.addEventListener("DOMContentLoaded", () => init(document));
  document.addEventListener("htmx:afterSettle", (e) => init(document));
})();
