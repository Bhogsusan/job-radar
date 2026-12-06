/* Job Radar front end. Reads jobs.json; keeps status, comments and manually added jobs in localStorage. */
(function () {
  "use strict";

  const STATUSES = ["Done", "Near deadline", "Weeks left", "Closed / skip"];
  const CLS = { "Done": "s-done", "Near deadline": "s-near", "Weeks left": "s-weeks", "Closed / skip": "s-closed" };
  // ?p=<nickname> selects a profile; no parameter = the default profile
  const params = new URLSearchParams(location.search);
  const PID = /^[a-z0-9-]{2,30}$/.test(params.get("p") || "") ? params.get("p") : "";
  const DATA_URL = PID ? `p/${PID}.json` : "jobs.json";
  const pre = PID ? `jr.p.${PID}.` : "jr."; // default keeps the original keys
  const KEY = { status: pre + "status", comments: pre + "comments", manual: pre + "manual", lastVisit: pre + "lastVisit", filters: pre + "filters" };
  // repo for the "Create my profile" link, e.g. bhogsusan.github.io/job-radar -> bhogsusan/job-radar
  const REPO = /\.github\.io$/.test(location.hostname)
    ? `${location.hostname.split(".")[0]}/${location.pathname.split("/")[1]}`
    : "Bhogsusan/job-radar";

  // ---------- storage (never throws) ----------
  function load(k, fallback) {
    try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : fallback; } catch (e) { return fallback; }
  }
  function save(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode: ignore */ } }

  let statusMap = load(KEY.status, {});
  let comments = load(KEY.comments, {});
  let manual = load(KEY.manual, []);
  const lastVisit = load(KEY.lastVisit, null);
  let feed = { jobs: [] };

  const $ = (s) => document.querySelector(s);
  const tbody = $("#jobs tbody");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const today = new Date(); today.setHours(0, 0, 0, 0);

  function daysLeft(dl) {
    if (!dl || !/^\d{4}-\d{2}-\d{2}$/.test(dl)) return null;
    const d = new Date(dl + "T00:00:00");
    return Math.round((d - today) / 86400000);
  }
  function autoStatus(j) {
    const n = daysLeft(j.deadline);
    if (n === null) return j.deadline ? "Near deadline" : "Weeks left"; // "Snarest" = apply soon
    if (n < 0) return "Closed / skip";
    return n <= 14 ? "Near deadline" : "Weeks left";
  }
  const statusOf = (j) => statusMap[j.id] || autoStatus(j);
  function fmtDeadline(dl) {
    if (!dl) return "—";
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dl)) return esc(dl);
    const [y, m, d] = dl.split("-");
    const n = daysLeft(dl);
    const tail = n === null ? "" : n < 0 ? " (passed)" : n === 0 ? " (today)" : ` (${n}d)`;
    return `${d}.${m}.${y}<span class="hint">${tail}</span>`;
  }
  const isNew = (j) => !j.manual && lastVisit && j.first_seen && j.first_seen > lastVisit;

  // ---------- filters ----------
  const F = { q: $("#q"), type: $("#fType"), nor: $("#fNor"), fit: $("#fFit"), status: $("#fStatus"), sort: $("#sort"), onlyNew: $("#fNew") };
  const savedF = load(KEY.filters, null);
  if (savedF) {
    ["type", "nor", "fit", "status", "sort"].forEach((k) => { if (savedF[k] != null) F[k].value = savedF[k]; });
  }
  function filtersNow() {
    return { type: F.type.value, nor: F.nor.value, fit: F.fit.value, status: F.status.value, sort: F.sort.value };
  }

  function allJobs() {
    return manual.map((m) => Object.assign({ manual: true }, m)).concat(feed.jobs || []);
  }

  function visible() {
    const q = F.q.value.trim().toLowerCase();
    const minFit = +F.fit.value;
    let list = allJobs().filter((j) => {
      const st = statusOf(j);
      if (F.type.value && j.type !== F.type.value) return false;
      if (F.nor.value === "no" && j.norwegian === "Yes") return false;
      if (F.nor.value === "en" && !/^No/.test(j.norwegian || "")) return false;
      if ((j.fit || 0) < minFit && !j.manual) return false;
      if (F.status.value === "open" && st === "Closed / skip") return false;
      if (F.status.value && F.status.value !== "open" && st !== F.status.value) return false;
      if (F.onlyNew.checked && !isNew(j)) return false;
      if (q && !(`${j.company} ${j.title} ${j.description} ${j.location}`.toLowerCase().includes(q))) return false;
      return true;
    });
    const dkey = (j) => (/^\d{4}/.test(j.deadline || "") ? j.deadline : j.deadline ? "0000" : "9999");
    if (F.sort.value === "deadline") list.sort((a, b) => dkey(a).localeCompare(dkey(b)));
    else if (F.sort.value === "new") list.sort((a, b) => (b.first_seen || b.published || "").localeCompare(a.first_seen || a.published || ""));
    else list.sort((a, b) => (Number(!!b.manual) - Number(!!a.manual)) || ((b.fit || 0) - (a.fit || 0)) || dkey(a).localeCompare(dkey(b)));
    return list;
  }

  // ---------- render ----------
  function render() {
    save(KEY.filters, filtersNow());
    const list = visible();
    const rows = list.map((j) => {
      const st = statusOf(j);
      const opts = STATUSES.map((s) => `<option${s === st ? " selected" : ""}>${s}</option>`).join("");
      const nor = j.norwegian === "Yes" ? `<span class="nor-yes">Yes</span>` : esc(j.norwegian || "Not stated");
      return `<tr data-id="${esc(j.id)}">
        <td class="co" data-label="Company"><div class="v">${esc(j.company)}${j.manual ? '<span class="manual">added</span><button class="del" title="Remove" data-del="1" aria-label="Remove job">✕</button>' : ""}</div></td>
        <td class="ti" data-label="Job title"><div class="v">${esc(j.title)}${isNew(j) ? '<span class="new">NEW</span>' : ""}</div></td>
        <td data-label="Type"><div class="v">${esc(j.type)}</div></td>
        <td data-label="Location"><div class="v">${esc(j.location)}</div></td>
        <td data-label="Norwegian required?"><div class="v">${nor}</div></td>
        <td class="dl" data-label="Deadline"><div class="v">${fmtDeadline(j.deadline)}</div></td>
        <td class="fit" data-label="Fit"><div class="v">${esc(j.fit || "")}</div></td>
        <td data-label="Status"><div class="v"><select class="status ${CLS[st]}" aria-label="Status">${opts}</select></div></td>
        <td class="de" data-label="Short description"><div class="v">${esc(j.description)}</div></td>
        <td data-label="Link"><div class="v"><a href="${esc(j.link)}" target="_blank" rel="noopener">Open ad</a>${j.apply_url && j.apply_url !== j.link ? ` · <a href="${esc(j.apply_url)}" target="_blank" rel="noopener">Apply</a>` : ""}</div></td>
        <td class="cm" data-label="Comments"><div class="v"><textarea aria-label="Comments" placeholder="Your notes…">${esc(comments[j.id] || "")}</textarea></div></td>
      </tr>`;
    });
    tbody.innerHTML = rows.join("");
    $("#empty").hidden = list.length > 0;
    renderStats(list.length);
  }

  function renderStats(shown) {
    const all = allJobs();
    const upd = feed.updated ? new Date(feed.updated) : null;
    const nNew = all.filter(isNew).length;
    const nDone = all.filter((j) => statusOf(j) === "Done").length;
    $("#stats").innerHTML =
      `<span><b>${shown}</b>shown</span><span><b>${all.length}</b>total</span>` +
      `<span><b>${nNew}</b>new</span><span><b>${nDone}</b>applied</span>` +
      `<span><b>${upd ? upd.toLocaleDateString("nb-NO") : "—"}</b>updated</span>`;
  }

  // ---------- events ----------
  ["input", "change"].forEach((ev) => Object.values(F).forEach((el) => el.addEventListener(ev, render)));

  tbody.addEventListener("change", (e) => {
    const tr = e.target.closest("tr"); if (!tr) return;
    const id = tr.dataset.id;
    if (e.target.matches("select.status")) {
      statusMap[id] = e.target.value; save(KEY.status, statusMap);
      e.target.className = "status " + CLS[e.target.value];
      renderStats(tbody.children.length);
    }
  });
  tbody.addEventListener("input", (e) => {
    if (!e.target.matches("textarea")) return;
    const id = e.target.closest("tr").dataset.id;
    if (e.target.value.trim()) comments[id] = e.target.value; else delete comments[id];
    save(KEY.comments, comments);
  });
  tbody.addEventListener("click", (e) => {
    if (!e.target.dataset.del) return;
    const id = e.target.closest("tr").dataset.id;
    if (!confirm("Remove this job from your list?")) return;
    manual = manual.filter((m) => m.id !== id); save(KEY.manual, manual); render();
  });

  // add job
  const dlg = $("#addDlg"), form = $("#addForm");
  $("#addBtn").addEventListener("click", () => { form.reset(); dlg.showModal(); });
  dlg.addEventListener("close", () => {
    if (dlg.returnValue !== "save") return;
    const d = Object.fromEntries(new FormData(form).entries());
    manual.unshift({
      id: "m-" + Date.now(), company: d.company, title: d.title, link: d.link, type: d.type,
      location: d.location, norwegian: d.norwegian, deadline: d.deadline || null,
      fit: Math.max(1, Math.min(5, +d.fit || 3)), description: d.description, source: "added by you",
    });
    save(KEY.manual, manual); render();
  });

  // export (CSV with BOM opens cleanly in Excel)
  $("#exportBtn").addEventListener("click", () => {
    const cols = ["Company", "Job title", "Type", "Location", "Norwegian required?", "Deadline", "Fit", "Status", "Short description", "Link", "Comments"];
    const q = (v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`;
    const lines = [cols.map(q).join(";")].concat(visible().map((j) =>
      [j.company, j.title, j.type, j.location, j.norwegian, j.deadline || "", j.fit, statusOf(j), j.description, j.link, comments[j.id] || ""].map(q).join(";")));
    const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = `job-radar-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a); a.click(); a.remove();
  });

  // ---------- load ----------
  // ---------- profiles ----------
  $("#newProfile").href = `https://github.com/${REPO}/issues/new?template=profile.yml`;
  const switcher = $("#profile");
  switcher.addEventListener("change", () => {
    const v = switcher.value;
    location.search = v ? `?p=${encodeURIComponent(v)}` : "";
  });
  fetch("p/index.json", { cache: "no-cache" })
    .then((r) => r.ok ? r.json() : { profiles: [] })
    .catch(() => ({ profiles: [] }))
    .then((idx) => {
      const opts = [`<option value="">Data & AI (default)</option>`].concat(
        (idx.profiles || []).map((p) => `<option value="${esc(p.id)}">${esc(p.name)} · ${esc((p.fields || []).join(", "))}</option>`));
      switcher.innerHTML = opts.join("");
      switcher.value = PID;
    });

  function showProfile(p) {
    const el = $("#profileInfo");
    if (!p) { el.textContent = ""; return; }
    const bits = [(p.fields || []).join(", "), (p.regions || []).join(", "),
      { student: "Student / summer job", graduate: "New graduate", experienced: "Experienced" }[p.level] || ""];
    if (p.keywords && p.keywords.length) bits.push("words: " + p.keywords.join(", "));
    el.textContent = bits.filter(Boolean).join(" · ");
  }

  fetch(DATA_URL, { cache: "no-cache" })
    .then((r) => r.ok ? r.json() : Promise.reject(r.status))
    .catch(() => ({ jobs: [], missing: true }))
    .then((data) => {
      feed = data || { jobs: [] };
      if (feed.missing && PID) $("#empty").textContent = `No list for profile "${PID}" yet. If you just created it, wait a few minutes and reload.`;
      showProfile(feed.profile);
      render();
      save(KEY.lastVisit, new Date().toISOString().slice(0, 10));
    });
})();
