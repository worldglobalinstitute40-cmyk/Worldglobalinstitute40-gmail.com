// WGI — progressive enhancement (no inline scripts, CSP friendly)
(function () {
  "use strict";
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  // Mobile menus
  $$("[data-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = document.getElementById(btn.dataset.toggle);
      if (!el) return;
      const open = el.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  });

  // Show UTC timestamps in the viewer's local time zone
  const locale = document.documentElement.lang === "en" ? "en-GB" : document.documentElement.lang;
  $$("time[data-utc]").forEach((el) => {
    const d = new Date(el.dataset.utc.replace(" ", "T") + "Z");
    if (isNaN(d)) return;
    const opts = el.dataset.fmt === "date"
      ? { dateStyle: "medium" }
      : { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" };
    try { el.textContent = new Intl.DateTimeFormat(locale, opts).format(d); } catch (e) { el.textContent = d.toLocaleString(); }
    el.title = Intl.DateTimeFormat().resolvedOptions().timeZone;
  });
  $$("[data-local-tz]").forEach((el) => { el.textContent = Intl.DateTimeFormat().resolvedOptions().timeZone; });

  // Pre-select the browser's time zone in time zone pickers that have no saved value
  const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  $$("select[data-autotz]").forEach((sel) => {
    if (sel.dataset.autotz === "force" || !sel.value || sel.value === "Asia/Karachi") {
      if ($$("option", sel).some((o) => o.value === browserTz)) sel.value = browserTz;
    }
  });

  // Confirmation for destructive actions
  $$("form[data-confirm]").forEach((f) => {
    f.addEventListener("submit", (e) => { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); });
  });

  // Exam countdown + auto-submit
  const timer = document.querySelector("[data-seconds]");
  if (timer) {
    let left = parseInt(timer.dataset.seconds, 10);
    const form = document.getElementById(timer.dataset.form);
    const out = timer.querySelector("b");
    const tick = () => {
      const m = Math.floor(left / 60), s = left % 60;
      out.textContent = `${m}:${String(s).padStart(2, "0")}`;
      if (left <= 0) { if (form && !form.dataset.sent) { form.dataset.sent = "1"; form.submit(); } return; }
      left -= 1; setTimeout(tick, 1000);
    };
    tick();
  }

  // Question editor: show MCQ options only for MCQ type
  $$("select[data-qtype]").forEach((sel) => {
    const box = document.getElementById(sel.dataset.qtype);
    const sync = () => { if (box) box.hidden = sel.value !== "mcq"; };
    sel.addEventListener("change", sync); sync();
  });

  // Class editor: highlight students enrolled in the selected course
  const courseSel = document.querySelector("select[data-course-filter]");
  if (courseSel) {
    const sync = () => {
      $$("[data-courses]").forEach((row) => {
        const ids = row.dataset.courses.split(",");
        row.classList.toggle("muted", !ids.includes(courseSel.value));
      });
    };
    courseSel.addEventListener("change", sync); sync();
  }

  // Auto-submit filter selects
  $$("form.filters select").forEach((s) => s.addEventListener("change", () => s.form.submit()));
})();
