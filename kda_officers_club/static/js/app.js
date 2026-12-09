/* KDA Officers Club CMIS - UI behaviour (no external dependencies besides Bootstrap/Chart.js) */
(function () {
  "use strict";
  const $ = (s, c) => (c || document).querySelector(s);
  const $$ = (s, c) => Array.from((c || document).querySelectorAll(s));

  // Sidebar toggle (mobile)
  $$("[data-toggle-sidebar]").forEach(b => b.addEventListener("click", () => document.body.classList.toggle("sidebar-open")));
  const backdrop = $(".sidebar-backdrop");
  if (backdrop) backdrop.addEventListener("click", () => document.body.classList.remove("sidebar-open"));

  // Global search shortcut: "/" or Ctrl+K
  document.addEventListener("keydown", e => {
    const tag = (e.target.tagName || "").toLowerCase();
    if ((e.key === "/" && !["input", "textarea", "select"].includes(tag)) || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k")) {
      const s = $("#global-search-input");
      if (s) { e.preventDefault(); s.focus(); s.select(); }
    }
  });

  // Prevent double submission of forms (duplicate payments, bookings...)
  $$("form").forEach(f => {
    if (f.method.toLowerCase() !== "post") return;
    f.addEventListener("submit", e => {
      if (f.dataset.submitted === "1") { e.preventDefault(); return; }
      if (f.dataset.confirm && !window.confirm(f.dataset.confirm)) { e.preventDefault(); return; }
      f.dataset.submitted = "1";
      $$("button[type=submit], input[type=submit]", f).forEach(b => {
        b.disabled = true;
        if (b.tagName === "BUTTON" && !b.dataset.noSpinner) b.insertAdjacentHTML("afterbegin", '<span class="spinner-border spinner-border-sm me-2"></span>');
      });
      setTimeout(() => { f.dataset.submitted = ""; $$("button[type=submit]", f).forEach(b => { b.disabled = false; const s = $(".spinner-border", b); if (s) s.remove(); }); }, 8000);
    });
  });

  // Show / hide password
  $$("[data-toggle-password]").forEach(btn => btn.addEventListener("click", () => {
    const inp = document.getElementById(btn.dataset.togglePassword);
    const show = inp.type === "password";
    inp.type = show ? "text" : "password";
    btn.innerHTML = show ? '<i class="fa-regular fa-eye-slash"></i>' : '<i class="fa-regular fa-eye"></i>';
    btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
  }));

  // Clickable table rows
  $$("tr[data-href]").forEach(tr => tr.addEventListener("click", e => {
    if (e.target.closest("a, button, input, form, label")) return;
    window.location = tr.dataset.href;
  }));

  // Member lookup autocomplete (datalist)
  const lookupUrl = document.body.dataset.memberLookup;
  let dl = $("#member-options");
  $$("[data-member-lookup]").forEach(inp => {
    if (!dl) { dl = document.createElement("datalist"); dl.id = "member-options"; document.body.appendChild(dl); }
    let timer;
    inp.addEventListener("input", () => {
      clearTimeout(timer);
      const q = inp.value.trim();
      if (q.length < 2 || q.includes(" - ")) return;
      timer = setTimeout(() => fetch(lookupUrl + "?q=" + encodeURIComponent(q), { credentials: "same-origin" })
        .then(r => r.json()).then(d => {
          dl.innerHTML = "";
          d.results.forEach(r => { const o = document.createElement("option"); o.value = r.value; o.label = r.status + " · " + r.mobile; dl.appendChild(o); });
        }).catch(() => {}), 220);
    });
    inp.addEventListener("change", () => inp.dispatchEvent(new CustomEvent("member-selected", { bubbles: true })));
  });

  // Auto-dismiss success alerts
  $$(".alert-success.auto-dismiss").forEach(a => setTimeout(() => { try { bootstrap.Alert.getOrCreateInstance(a).close(); } catch (e) {} }, 6000));

  // Simple client-side table sort for report tables
  $$("table[data-sortable] thead th").forEach((th, idx) => {
    th.style.cursor = "pointer";
    th.title = "Click to sort";
    th.addEventListener("click", () => {
      const tbody = th.closest("table").tBodies[0];
      const rows = Array.from(tbody.rows).filter(r => !r.classList.contains("totals-row"));
      const asc = th.dataset.dir !== "asc";
      th.dataset.dir = asc ? "asc" : "desc";
      const val = r => { const t = (r.cells[idx] ? r.cells[idx].innerText : "").replace(/,/g, "").trim(); const n = parseFloat(t); return isNaN(n) || !/^-?[\d.]+$/.test(t) ? t.toLowerCase() : n; };
      rows.sort((a, b) => { const x = val(a), y = val(b); return (x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1); });
      rows.forEach(r => tbody.insertBefore(r, tbody.querySelector(".totals-row")));
    });
  });

  // Chart defaults
  if (window.Chart) {
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.font.size = 11.5;
    Chart.defaults.color = "#6b7487";
    Chart.defaults.plugins.legend.labels.usePointStyle = true;
    Chart.defaults.plugins.legend.labels.boxWidth = 8;
    Chart.defaults.plugins.tooltip.backgroundColor = "#0b1f3a";
    Chart.defaults.plugins.tooltip.padding = 10;
    Chart.defaults.plugins.tooltip.cornerRadius = 8;
    Chart.defaults.elements.bar.borderRadius = 6;
    Chart.defaults.scale.grid.color = "#eef1f6";
  }
  window.KDA = { palette: ["#0b1f3a", "#c9a54c", "#2a4f86", "#1e8a4c", "#b9770e", "#c0392b", "#7d8aa5", "#5b8def"] };
})();
