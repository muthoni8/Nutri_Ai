/* NutriAI: small progressive enhancements. Every page still works without JS. */
(function () {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  /* ---------- mobile nav ---------- */
  const toggle = $("[data-nav-toggle]");
  const nav = $("#site-nav");
  if (toggle && nav) {
    toggle.addEventListener("click", () => {
      const open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", String(open));
    });
  }

  /* ---------- "Dashboard" dropdown in the header ----------
     CSS opens it on hover and keyboard focus. This adds the arrow button for touch
     screens, closes it on a click elsewhere, and lets Escape close it. */
  $$("[data-nav-dd]").forEach((dd) => {
    const btn = $("[data-nav-dd-toggle]", dd);
    const setOpen = (open) => {
      dd.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", String(open));
    };
    btn.addEventListener("click", () => {
      dd.classList.remove("is-dismissed");
      setOpen(!dd.classList.contains("is-open"));
    });
    document.addEventListener("click", (e) => { if (!dd.contains(e.target)) setOpen(false); });
    dd.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      dd.classList.add("is-dismissed"); // hide it even though focus is still inside
      btn.focus();
    });
    const undismiss = () => dd.classList.remove("is-dismissed");
    dd.addEventListener("mouseleave", undismiss);
    dd.addEventListener("focusout", (e) => { if (!dd.contains(e.relatedTarget)) { undismiss(); setOpen(false); } });
  });

  /* ---------- landing page: header over the hero ----------
     The header starts see-through on top of the hero photo. Pin it, and make it solid
     (white) once the page is scrolled or the phone menu is open, so it stays readable. */
  const siteHeader = $(".site-header");
  if (siteHeader && document.body.classList.contains("page-landing")) {
    document.body.classList.add("header-fixed");
    const syncHeader = () =>
      siteHeader.classList.toggle(
        "is-solid",
        window.scrollY > 24 || Boolean(nav && nav.classList.contains("is-open"))
      );
    syncHeader();
    window.addEventListener("scroll", syncHeader, { passive: true });
    if (toggle) toggle.addEventListener("click", syncHeader);
  }

  /* ---------- flash messages ---------- */
  $$("[data-dismiss]").forEach((btn) =>
    btn.addEventListener("click", () => btn.closest(".flash").remove())
  );

  /* ---------- offline banner (new plans need the Gemini API) ---------- */
  const banner = $("[data-offline-banner]");
  const genBtn = $("[data-generate-btn]");
  function syncOnline() {
    const offline = !navigator.onLine;
    if (banner) banner.hidden = !offline;
    if (genBtn) genBtn.disabled = offline;
  }
  window.addEventListener("online", syncOnline);
  window.addEventListener("offline", syncOnline);
  syncOnline();

  /* ---------- show/hide password ---------- */
  $$("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.dataset.togglePassword);
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.textContent = show ? "Hide" : "Show";
    });
  });

  /* ---------- client-side validation (the server checks again) ---------- */
  function fieldMessage(input) {
    if (input.dataset.match) {
      const other = document.getElementById(input.dataset.match);
      if (other && input.value !== other.value) return "Passwords do not match.";
    }
    if (input.validity.valueMissing) return "This field is required.";
    if (input.validity.typeMismatch) return "Enter a valid email address.";
    if (input.validity.tooShort) return `Use at least ${input.minLength} characters.`;
    if (input.validity.rangeUnderflow) return `Must be at least ${input.min}.`;
    if (input.validity.rangeOverflow) return `Must be ${input.max} or less.`;
    return "";
  }
  function showError(input, msg) {
    const field = input.closest(".field") || input.parentElement;
    let el = field.querySelector(".field-error");
    input.classList.toggle("is-invalid", !!msg);
    input.setAttribute("aria-invalid", msg ? "true" : "false");
    if (!msg) { if (el) el.remove(); return; }
    if (!el) {
      el = document.createElement("p");
      el.className = "field-error";
      el.id = (input.id || input.name) + "-error";
      field.appendChild(el);
      input.setAttribute("aria-describedby", ((input.getAttribute("aria-describedby") || "") + " " + el.id).trim());
    }
    el.textContent = msg;
  }
  $$("form[data-validate]").forEach((form) => {
    const inputs = $$("input[required], input[data-match], input[min], input[max]", form)
      .filter((i) => i.type !== "radio" && i.type !== "checkbox");
    inputs.forEach((i) => i.addEventListener("blur", () => showError(i, fieldMessage(i))));
    form.addEventListener("submit", (e) => {
      let first = null;
      inputs.forEach((i) => {
        const msg = fieldMessage(i);
        showError(i, msg);
        if (msg && !first) first = i;
      });
      if (first) { e.preventDefault(); first.focus(); }
    });
  });

  /* ---------- live BMR preview (same formula as nutrition.py) ---------- */
  const ACTIVITY = { sedentary: 1.2, light: 1.375, moderate: 1.55, active: 1.725, very_active: 1.9 };
  const bmrForm = $("[data-bmr-form]");
  if (bmrForm) {
    const out = (k, v) => { const el = $(`[data-out="${k}"]`, bmrForm); if (el) el.textContent = v; };
    const fmt = (n) => Math.round(n).toLocaleString("en-KE");
    function recalc() {
      const age = +bmrForm.age.value, w = +bmrForm.weight_kg.value, h = +bmrForm.height_cm.value;
      const sex = (bmrForm.querySelector("[name=sex]:checked") || {}).value;
      const act = (bmrForm.querySelector("[name=activity_level]:checked") || {}).value;
      const budget = +bmrForm.weekly_budget_kes.value;
      const daily = $("[data-daily-budget]", bmrForm);
      if (daily && budget > 0) daily.textContent = "KES " + fmt(budget / 7);
      if (!age || !w || !h || !sex || !act) { ["bmr", "calories", "carbs", "protein", "fat"].forEach((k) => out(k, "-")); return; }
      const bmr = 10 * w + 6.25 * h - 5 * age + (sex === "male" ? 5 : -161);
      const kcal = bmr * ACTIVITY[act];
      out("bmr", fmt(bmr));
      out("calories", fmt(kcal));
      out("carbs", fmt((kcal * 0.5) / 4));
      out("protein", fmt((kcal * 0.2) / 4));
      out("fat", fmt((kcal * 0.3) / 9));
    }
    bmrForm.addEventListener("input", recalc);
    bmrForm.addEventListener("change", recalc);
    recalc();
  }

  /* ---------- add custom allergy chips ---------- */
  $$("[data-chip-add]").forEach((btn) => {
    const group = btn.dataset.chipAdd;
    const input = $(`[data-chip-input="${group}"]`);
    const list = $(`[data-chip-group="${group}"]`);
    function add() {
      const value = input.value.trim();
      if (!value) return;
      const exists = $$("input", list).some((i) => i.value.toLowerCase() === value.toLowerCase());
      if (!exists) {
        const label = document.createElement("label");
        label.className = "chip";
        const cb = Object.assign(document.createElement("input"), { type: "checkbox", name: group, value, checked: true });
        const span = document.createElement("span");
        span.textContent = value;
        label.append(cb, span);
        list.appendChild(label);
      }
      input.value = "";
      input.focus();
    }
    btn.addEventListener("click", add);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
  });

  /* ---------- generate form: default start date + loading state ---------- */
  const genForm = $("[data-generate-form]");
  if (genForm) {
    const start = genForm.start_date;
    if (start && !start.value) {
      const d = new Date();
      d.setDate(d.getDate() + ((8 - d.getDay()) % 7 || 7)); // next Monday
      start.value = d.toISOString().slice(0, 10);
    }
    // "How many people": "Other" shows a number box (CSS does the showing). Here: the box is
    // required only while "Other" is picked, picking it moves focus into the box, and
    // typing in the box picks "Other" for you.
    const other = $("[data-people-other]", genForm);
    const number = $("[data-people-number]", genForm);
    if (other && number) {
      const out = $("[data-people-out]");
      const sync = (focus) => {
        number.required = other.checked;
        if (other.checked && focus) number.focus();
        if (out) {
          const picked = $('input[name="household_size"]:checked', genForm);
          const n = other.checked ? number.value.trim() : (picked ? picked.value : "1");
          out.textContent = !n ? "? people" : n === "1" ? "1 person" : n + " people";
        }
      };
      $$('input[name="household_size"]', genForm).forEach((r) => r.addEventListener("change", () => sync(true)));
      number.addEventListener("input", () => { other.checked = true; sync(false); });
      sync(false);
    }

    // While the plan is made (30 to 60 seconds with Gemini), cover the page with a panel that
    // walks through the steps and counts the seconds, so it's clear nothing has frozen.
    const planning = $("[data-planning]");
    const label = $(".btn-label", genBtn);
    const status = $("[data-generate-status]");
    const idleLabel = label.textContent, idleStatus = status.textContent;
    let timer = 0;

    function stopPlanning() {
      clearInterval(timer);
      genBtn.classList.remove("is-loading");
      label.textContent = idleLabel;
      status.textContent = idleStatus;
      syncOnline(); // re-enables the button unless the device is offline
      if (planning) planning.hidden = true;
    }

    genForm.addEventListener("submit", () => {
      genBtn.disabled = true;
      genBtn.classList.add("is-loading");
      label.textContent = "Planning your week…";
      status.textContent = "Planning meals around you, within your budget and without your allergens…";
      if (!planning) return;
      const steps = $$("[data-step]", planning);
      const elapsed = $("[data-planning-elapsed]", planning);
      const slow = $("[data-planning-slow]", planning);
      const started = Date.now();
      const tick = () => {
        const s = Math.floor((Date.now() - started) / 1000);
        elapsed.textContent = s;
        // The current step is the last one whose start time has passed; earlier ones are done.
        const current = steps.filter((li) => s >= +li.dataset.step).length - 1;
        steps.forEach((li, i) => {
          li.classList.toggle("is-done", i < current);
          li.classList.toggle("is-current", i === current);
        });
        slow.hidden = s < 60;
      };
      planning.hidden = false;
      document.body.classList.add("is-planning");
      tick();
      timer = setInterval(tick, 1000);
    });

    // Coming back with the browser's Back button can restore this page mid-"planning": reset it.
    window.addEventListener("pageshow", (e) => {
      if (e.persisted) { document.body.classList.remove("is-planning"); stopPlanning(); }
    });
  }

  /* ---------- tabs (days of the week + shopping list) ---------- */
  $$("[data-tabs]").forEach((root) => {
    const tabs = $$('[role="tab"]', root);
    function select(tab, moveFocus = true) {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (moveFocus) tab.focus();
      if (moveFocus) tab.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    tabs.forEach((t, i) => {
      t.addEventListener("click", () => select(t));
      t.addEventListener("keydown", (e) => {
        const map = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 };
        if (e.key in map) { e.preventDefault(); select(tabs[(map[e.key] + tabs.length) % tabs.length]); }
      });
    });
    // Open today's tab if this week is shown in Monday-to-Sunday order.
    const todayIdx = (new Date().getDay() + 6) % 7;
    if (tabs.length === 8) select(tabs[todayIdx], false);
    // A link such as /plans/3#panel-shop opens that tab (the dashboard's "Shopping list" button)
    const linked = location.hash && tabs.find((t) => "#" + t.getAttribute("aria-controls") === location.hash);
    if (linked) select(linked, false);
  });

  /* ---------- shopping list ticks persist on this device ---------- */
  $$("[data-shopping-list]").forEach((list) => {
    const key = "nutriai:" + list.dataset.shoppingList;
    let saved = [];
    try { saved = JSON.parse(localStorage.getItem(key)) || []; } catch (_) {}
    const boxes = $$('input[type="checkbox"]', list);
    boxes.forEach((b) => { b.checked = saved.includes(b.value); });
    list.addEventListener("change", () => {
      localStorage.setItem(key, JSON.stringify(boxes.filter((b) => b.checked).map((b) => b.value)));
    });
    const clear = $("[data-clear-checks]", list);
    if (clear) clear.addEventListener("click", () => {
      boxes.forEach((b) => { b.checked = false; });
      localStorage.removeItem(key);
    });
  });

  /* ---------- print ---------- */
  $$("[data-print]").forEach((b) => b.addEventListener("click", () => window.print()));

  /* ---------- slide-in on scroll ([data-reveal]) ----------
     Content starts visible; only once JS is running is it hidden and then revealed. */
  const reveals = $$("[data-reveal]");
  if (reveals.length && "IntersectionObserver" in window) {
    document.body.classList.add("reveal-ready");
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.2 });
    reveals.forEach((el) => io.observe(el));
  }

  /* ---------- log in / sign up panel: gently moving photo ----------
     Sets --px/--py (pointer position, -1..1, eased) and --sy (scroll, px) on the panel;
     the CSS turns those into parallax. (The home page photo stays still.)
     Nothing runs for visitors who prefer reduced motion. */
  const hero = $("[data-hero-fx]");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (hero && !reduceMotion) {
    let targetX = 0, targetY = 0, x = 0, y = 0, scrollY = 0, frame = 0;

    const render = () => {
      frame = 0;
      x += (targetX - x) * 0.12;
      y += (targetY - y) * 0.12;
      hero.style.setProperty("--px", x.toFixed(3));
      hero.style.setProperty("--py", y.toFixed(3));
      hero.style.setProperty("--sy", scrollY.toFixed(0));
      if (Math.abs(targetX - x) > 0.002 || Math.abs(targetY - y) > 0.002) schedule();
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(render); };

    hero.addEventListener("pointermove", (e) => {
      if (e.pointerType !== "mouse") return; // touch screens get the slow drift instead
      const r = hero.getBoundingClientRect();
      targetX = ((e.clientX - r.left) / r.width - 0.5) * 2;
      targetY = ((e.clientY - r.top) / r.height - 0.5) * 2;
      schedule();
    });
    hero.addEventListener("pointerleave", () => { targetX = 0; targetY = 0; schedule(); });
    window.addEventListener("scroll", () => {
      scrollY = Math.min(window.scrollY, hero.offsetHeight);
      schedule();
    }, { passive: true });

    // Pause the endless animations while the hero is scrolled out of view
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(([entry]) =>
        hero.classList.toggle("fx-paused", !entry.isIntersecting)
      ).observe(hero);
    }
  }

  /* ---------- auth screens: background video ----------
     The <video> ships without a src, so nothing is downloaded until this runs. It picks the
     small file for the phone banner and the larger one for the desktop half, and stays on the
     still poster for reduced motion or data-saver mode. It pauses while off screen. */
  const authVideo = $("[data-auth-video]");
  const saveData = navigator.connection && navigator.connection.saveData;
  if (authVideo && !reduceMotion && !saveData) {
    const wide = window.matchMedia("(min-width: 860px)").matches;
    authVideo.src = wide ? authVideo.dataset.srcLg : authVideo.dataset.srcSm;
    authVideo.addEventListener("playing", () => authVideo.classList.add("is-playing"), { once: true });
    const play = () => { const p = authVideo.play(); if (p) p.catch(() => {}); }; // autoplay refused: poster stays
    play();
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(([entry]) =>
        entry.isIntersecting ? play() : authVideo.pause()
      ).observe(authVideo);
    }
  }
})();
