// Today window: page logic. Loaded by today_gui.py, which inlines it into web/index.html (no server).
"use strict";
const $ = (id) => document.getElementById(id);
const S = { date: null, st: null, view: "plan", filter: "all", editing: null, dailyEdit: null, lastV: "", busy: false, lastRender: 0 };

/* ---------- tiny DOM helper (text is always set as text, never parsed as HTML) ---------- */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style") el.style.cssText = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
  return el;
}

/* two-click delete: first click arms the button, second confirms */
function confirmBtn(label, cls, onConfirm) {
  const b = h("button", { class: cls }, label);
  b.addEventListener("click", (e) => {
    e.stopPropagation();
    if (b.dataset.armed) { onConfirm(); return; }
    b.dataset.armed = "1"; b.textContent = "Sure?";
    setTimeout(() => { delete b.dataset.armed; b.textContent = label; }, 2500);
  });
  return b;
}

/* ---------- bridge ---------- */
async function call(name, ...args) {
  try {
    const r = await window.pywebview.api[name](...args);
    if (r && r.error) { toast(r.error, true); return null; }
    return r;
  } catch (e) { toast(String(e), true); return null; }
}
let toastT;
function toast(msg, err, ms) {
  const t = $("toast"); t.textContent = msg; t.className = "toast show" + (err ? " error" : "");
  clearTimeout(toastT); toastT = setTimeout(() => (t.className = "toast" + (err ? " error" : "")), ms || (err ? 4200 : 2200));
}

/* ---------- dates ---------- */
function iso(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
function addDays(s, n) { const [y, m, d] = s.split("-").map(Number); return iso(new Date(y, m - 1, d + n)); }
function nowHHMM() { const d = new Date(); return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"); }
function fmtNow() { const d = new Date(); let h = d.getHours() % 12 || 12; return h + ":" + String(d.getMinutes()).padStart(2, "0") + (d.getHours() < 12 ? " AM" : " PM"); }

/* ---------- load + render ---------- */
async function refresh(force) {
  if (S.busy) { if (force) S.pending = true; return; }
  if (!force && (S.editing || S.dailyEdit)) return;   // don't yank a form out from under the cursor
  if (!force && document.activeElement && document.activeElement.closest(".detail")) return;
  S.busy = true;
  const st = await call("state", S.date, $("showHidden").checked);
  S.busy = false;
  if (S.pending) { S.pending = false; return refresh(true); }
  if (!st) return;
  S.st = st; S.date = st.date; S.lastV = st.version; S.lastRender = Date.now();
  render();
  if (S.view === "apps") loadApps();
  if (S.view === "jobs") loadJobs();
}

function render() {
  const st = S.st; if (!st) return;
  $("boot").style.display = "none";
  const [y, m, d] = st.today.split("-").map(Number);
  const td = new Date(y, m - 1, d);
  $("sdDow").textContent = td.toLocaleDateString("en-US", { weekday: "long" });
  $("sdDay").textContent = td.toLocaleDateString("en-US", { month: "long", day: "numeric" });
  renderPlan(); renderDaily(); renderDeadlines(); renderInbox(); renderBadges(); renderScanInfo();
}

function renderBadges() {
  const st = S.st;
  const open = st.is_today ? st.items.filter((i) => !i.done).length : null;
  $("bPlan").textContent = open ? open : "";
  const c = st.counts, hot = c.offer + c.interview + c.oa_open;
  const b = $("bInbox"); b.textContent = hot || ""; b.className = "badge" + (hot ? " hot" : "");
  $("bMail").textContent = st.accounts.length ? st.accounts.length : "";
  const at = st.apps_totals || {};
  $("bApps").textContent = at.applications ? at.applications : "";
  $("bJobs").textContent = st.jobs_unreported ? st.jobs_unreported : "";   // an unfinished batch is waiting
}

function renderScanInfo() {
  const st = S.st, el = $("scanInfo"), errs = Object.keys(st.inbox_errors || {});
  if (st.scanning) return;
  el.className = "scaninfo" + (errs.length ? " err" : "");
  if (!st.accounts.length) el.textContent = "No mail accounts yet";
  else if (errs.length) el.textContent = "Scan problem: " + errs.join(", ");
  else el.textContent = st.inbox_updated ? "Checked " + st.inbox_updated.replace(/^\d{4}-/, "") : "Not checked yet";
}

/* ---------- plan ---------- */
function renderPlan() {
  const st = S.st;
  $("pTitle").textContent = st.human;
  const rel = $("pRel"); rel.textContent = st.rel || (st.is_past ? "Past" : "Upcoming");
  rel.className = "pill" + (st.is_past ? " past" : "");
  $("dToday").disabled = st.is_today;
  const done = st.items.filter((i) => i.done).length;
  $("pProg").textContent = st.items.length ? done + " of " + st.items.length + " done" : "";
  const mins = st.items.filter((i) => !i.done && i.mins).reduce((a, i) => a + i.mins, 0);
  $("sSub").textContent = mins ? fmtMins(mins) + " left" : "";

  const carry = $("carry"); carry.replaceChildren();
  if (st.carry.n) {
    carry.append(h("div", { class: "banner" },
      h("span", {}, st.carry.n + " unfinished from " + st.carry.from_fmt),
      h("button", { class: "btn primary", onclick: async () => { const r = await call("plan_carry", S.date); if (r) { toast("Carried " + r.n + " over"); refresh(true); } } }, "Carry over")));
  }

  const box = $("sched"); box.replaceChildren();
  if (!st.items.length) { box.append(h("div", { class: "empty" }, st.is_past ? "Nothing was planned." : "Nothing planned yet. Type above and press Return.")); return; }
  const timed = st.items.filter((i) => i.time), loose = st.items.filter((i) => !i.time);
  const now = nowHHMM();
  let nowDrawn = !st.is_today;
  if (timed.length) {
    box.append(h("div", { class: "sect" }, "Scheduled"));
    for (const it of timed) {
      if (!nowDrawn && it.time > now) { box.append(h("div", { class: "nowline" }, fmtNow())); nowDrawn = true; }
      box.append(planRow(it)); if (S.editing === it.id) box.append(editForm(it));
    }
    if (!nowDrawn) box.append(h("div", { class: "nowline" }, fmtNow()));
  }
  if (loose.length) {
    box.append(h("div", { class: "sect" }, "Anytime"));
    for (const it of loose) { box.append(planRow(it)); if (S.editing === it.id) box.append(editForm(it)); }
  }
}

function fmtMins(n) { return n >= 60 ? Math.floor(n / 60) + "h" + (n % 60 ? " " + String(n % 60).padStart(2, "0") + "m" : "") : n + "m"; }

function planRow(it) {
  const st = S.st;
  const meta = [];
  if (it.mins_fmt && !it.time) meta.push(h("span", { class: "chip" }, it.mins_fmt));
  if (it.note) meta.push(h("span", { class: "selectable" }, it.note));
  const acts = h("div", { class: "acts" },
    it.time ? h("button", { class: "ibtn", title: "15 min earlier", onclick: (e) => { e.stopPropagation(); shift(it, -15); } }, "−15") : null,
    it.time ? h("button", { class: "ibtn", title: "15 min later", onclick: (e) => { e.stopPropagation(); shift(it, 15); } }, "+15") : null,
    !it.done ? h("button", { class: "ibtn", title: st.is_past ? "Move to today" : "Move to the next day",
      onclick: async (e) => { e.stopPropagation(); const to = st.is_past ? st.today : addDays(S.date, 1); if (await call("plan_move", S.date, it.id, to)) { toast("Moved to " + (to === st.today ? "today" : to === addDays(st.today, 1) ? "tomorrow" : to)); refresh(true); } } }, st.is_past ? "→ today" : "→ next day") : null,
    h("button", { class: "ibtn", title: "Edit", onclick: (e) => { e.stopPropagation(); openEdit(it.id); } }, "Edit"),
    confirmBtn("Delete", "ibtn del", async () => { if (await call("plan_remove", S.date, it.id)) refresh(true); }));
  return h("div", { class: "row" + (it.done ? " done" : "") + (it.urgent ? " urgent" : ""), ondblclick: () => openEdit(it.id) },
    h("button", { class: "check" + (it.done ? " on" : ""), title: it.done ? "Mark not done" : "Mark done",
      onclick: async () => { if (await call("plan_update", S.date, it.id, { done: !it.done })) refresh(true); } }),
    it.time ? h("div", { class: "time" }, h("b", {}, it.time_fmt), it.end_fmt ? h("i", {}, "to " + it.end_fmt) : null) : null,
    h("div", { class: "main-col" }, h("div", { class: "title selectable" }, it.title), meta.length ? h("div", { class: "meta" }, meta) : null),
    it.urgent && !it.done ? h("span", { class: "dot", title: "Urgent" }) : null,
    acts);
}

async function shift(it, d) { if (await call("plan_shift", S.date, it.id, d)) refresh(true); }
function openEdit(id) { S.editing = S.editing === id ? null : id; renderPlan(); const f = document.querySelector(".edit input"); if (f) f.focus(); }

function editForm(it) {
  const title = h("input", { class: "field", value: it.title });
  const time = h("input", { class: "field", value: it.time_fmt, placeholder: "6:10pm" });
  const mins = h("input", { class: "field", value: it.mins || "", placeholder: "45" });
  const note = h("textarea", { class: "field", placeholder: "Note" }); note.value = it.note;
  const urg = h("input", { type: "checkbox" }); urg.checked = it.urgent;
  const save = async () => {
    const r = await call("plan_update", S.date, it.id, { title: title.value, time: time.value, mins: mins.value, note: note.value, urgent: urg.checked });
    if (r) { S.editing = null; refresh(true); }
  };
  const form = h("div", { class: "edit", onkeydown: (e) => {
      if (e.key === "Enter" && (e.target.tagName !== "TEXTAREA" || e.metaKey)) { e.preventDefault(); save(); }
      if (e.key === "Escape") { S.editing = null; renderPlan(); }
    } },
    h("label", {}, "Title", title), h("label", {}, "Time", time), h("label", {}, "Minutes", mins),
    h("label", { class: "full" }, "Note", note),
    h("div", { class: "bar" }, h("label", { class: "toggle" }, urg, "Urgent"), h("div", { class: "spacer" }),
      h("button", { class: "btn", onclick: () => { S.editing = null; renderPlan(); } }, "Cancel"),
      h("button", { class: "btn primary", onclick: save }, "Save")));
  return form;
}

/* ---------- daily ---------- */
function renderDaily() {
  const st = S.st, box = $("daily"); box.replaceChildren();
  const done = st.daily.filter((d) => d.done).length;
  $("dSub").textContent = st.daily.length ? done + "/" + st.daily.length : "";
  if (!st.daily.length) { box.append(h("div", { class: "empty" }, "No daily tasks yet.")); return; }
  for (const d of st.daily) {
    if (S.dailyEdit === d.id) { box.append(dailyEditRow(d)); continue; }
    const acts = h("div", { class: "acts" },
      h("button", { class: "ibtn", onclick: () => { S.dailyEdit = d.id; renderDaily(); const f = document.querySelector("#daily input"); if (f) f.focus(); } }, "Edit"),
      confirmBtn("Delete", "ibtn del", async () => { if (await call("daily_remove", d.id)) refresh(true); }));
    if (d.target) {
      const pct = Math.min(100, Math.round((d.count / d.target) * 100));
      box.append(h("div", { class: "row" + (d.done ? " done-c" : ""), ondblclick: () => { S.dailyEdit = d.id; renderDaily(); } },
        h("button", { class: "check" + (d.done ? " on" : ""), title: d.done ? "Reset to 0" : "Mark all done", onclick: () => dailyToggle(d) }),
        h("div", { class: "main-col" }, h("div", { class: "title" }, d.title),
          h("div", { class: "counter" }, h("div", { class: "bar-bg" }, h("div", { class: "bar-fg", style: "width:" + pct + "%" })),
            h("span", { class: "num" }, d.count + "/" + d.target))),
        acts,
        h("div", { class: "step" },
          h("button", { title: "−1", onclick: () => dailyInc(d, -1) }, "−"),
          h("button", { title: "+1 (⇧ for +5)", onclick: (e) => dailyInc(d, e.shiftKey ? 5 : 1) }, "+"))));
    } else {
      box.append(h("div", { class: "row" + (d.done ? " done" : ""), ondblclick: () => { S.dailyEdit = d.id; renderDaily(); } },
        h("button", { class: "check" + (d.done ? " on" : ""), onclick: () => dailyToggle(d) }),
        h("div", { class: "main-col" }, h("div", { class: "title" }, d.title)), acts));
    }
  }
}
async function dailyToggle(d) { if (await call("daily_toggle", d.id, S.date)) refresh(true); }
async function dailyInc(d, k) { if (await call("daily_inc", d.id, S.date, k)) refresh(true); }
function dailyEditRow(d) {
  const t = h("input", { class: "field", value: d.title, style: "flex:1;min-width:0" });
  const n = h("input", { class: "field", value: d.target || "", placeholder: "count", style: "width:64px", title: "Target count (empty = checkbox)" });
  const save = async () => { if (await call("daily_edit", d.id, t.value, n.value)) { S.dailyEdit = null; refresh(true); } };
  return h("div", { class: "row", style: "gap:6px", onkeydown: (e) => { if (e.key === "Enter") save(); if (e.key === "Escape") { S.dailyEdit = null; renderDaily(); } } },
    t, n, h("button", { class: "btn primary", onclick: save }, "Save"));
}

/* ---------- deadlines ---------- */
function renderDeadlines() {
  const st = S.st, box = $("deadlines"); box.replaceChildren();
  const open = st.deadlines.filter((d) => !d.done).length;
  $("lSub").textContent = open ? open + " open" : "";
  if (!st.deadlines.length) { box.append(h("div", { class: "empty" }, "No deadlines.")); return; }
  for (const d of st.deadlines) {
    box.append(h("div", { class: "row" + (d.done ? " done" : "") },
      h("button", { class: "check" + (d.done ? " on" : ""), title: d.done ? "Mark open" : "Mark done",
        onclick: async () => { if (await call("deadline_act", d.id, d.source, d.done ? "undo" : "done")) refresh(true); } }),
      h("div", { class: "main-col" },
        h("div", { class: "title selectable" }, d.name),
        h("div", { class: "meta" }, d.when_fmt, d.source === "inbox" ? h("span", { class: "from" }, "  ·  from mail") : null,
          d.note ? h("div", { class: "selectable" }, d.note) : null)),
      h("div", { class: "acts" }, h("button", { class: "ibtn del", title: d.source === "inbox" ? "Hide" : "Delete",
        onclick: async () => { if (await call("deadline_act", d.id, d.source, "remove")) refresh(true); } }, d.source === "inbox" ? "Hide" : "Delete")),
      h("span", { class: "until sev-" + d.sev }, d.until)));
  }
}

/* ---------- inbox ---------- */
const FILTERS = [["all", "All"], ["oa", "Assessments"], ["interview", "Interviews"], ["event", "Events"], ["offer", "Offers"], ["important", "Flagged"], ["rejection", "Rejections"]];
function renderInbox() {
  const st = S.st;
  const errs = Object.entries(st.inbox_errors || {});
  const n = $("iNotice");
  n.className = "notice" + (errs.length ? " err" : "");
  n.textContent = errs.length ? errs.map(([a, e]) => a + ": " + e).join("  ·  ")
    : st.summary + (st.inbox_updated ? "  ·  checked " + st.inbox_updated : "") + (st.accounts.length ? "" : "  ·  add a mail account to scan automatically");
  const counts = {}; for (const i of st.inbox) counts[i.kind] = (counts[i.kind] || 0) + 1;
  const chips = $("iChips"); chips.replaceChildren();
  for (const [k, label] of FILTERS) {
    if (k !== "all" && !counts[k]) continue;
    chips.append(h("button", { class: S.filter === k ? "on" : "", onclick: () => { S.filter = k; renderInbox(); } }, label, h("span", { class: "n" }, k === "all" ? st.inbox.length : counts[k])));
  }
  const box = $("inbox"); box.replaceChildren();
  const rows = st.inbox.filter((i) => S.filter === "all" || i.kind === S.filter);
  if (!rows.length) { box.append(h("div", { class: "empty" }, "Nothing here.")); return; }
  for (const i of rows) {
    const kcls = i.kind === "oa" && i.status === "done" ? "oadone" : i.kind;
    const right = i.due_fmt ? h("div", { class: "right" }, h("div", {}, i.due_fmt), h("span", { class: "until sev-" + i.sev }, i.until))
                            : h("div", { class: "right" }, i.date_fmt);
    const acts = h("div", { class: "acts" },
      i.kind === "oa" ? h("button", { class: "ibtn", onclick: async (e) => { e.stopPropagation(); if (await call("inbox_act", i.id, "toggle_done")) refresh(true); } }, i.status === "done" ? "Reopen" : "Mark done") : null,
      h("button", { class: "ibtn del", onclick: async (e) => { e.stopPropagation(); if (await call("inbox_act", i.id, i.status === "hidden" ? "unhide" : "hide")) refresh(true); } }, i.status === "hidden" ? "Unhide" : "Hide"));
    box.append(h("div", { class: "row" + (i.status === "done" ? " done" : "") + (i.status === "hidden" ? " hidden" : ""),
        title: i.link ? "Open in Gmail" : "", onclick: () => { if (i.link) call("open_url", i.link); } },
      h("span", { class: "lbl k-" + kcls }, i.label),
      h("div", { class: "main-col" },
        h("div", {}, h("span", { class: "company" }, i.company || "?"), "  ", h("span", { class: "title" }, i.title)),
        i.detail ? h("div", { class: "meta" }, i.detail) : null),
      acts, right));
  }
}

/* ---------- eligibility colors (one stance per posting row and per application) ---------- */
// Decided in jobs/batch.py and workauth.py: green sponsors, yellow will not sponsor (CPT still possible),
// red not eligible (the only one that does not count; it stays until Skip or the next Prepare), gray unclear.
// This only draws the chip.
const STANCES = ["green", "yellow", "red", "gray"];
const STANCE_WORD = { green: "sponsors", yellow: "no sponsorship", red: "not eligible", gray: "unclear" };
const SOURCE_WORD = { posting: "the posting", verifier: "the verifier", rejection: "a rejection", mail: "the mail",
  manual: "you", cap: "the cap list", filter: "the listing" };

function stanceTitle(st) {
  const lines = [STANCE_WORD[st.stance] + ": " + st.why + (st.kept ? " (you count it anyway)" : "")];
  for (const e of st.evidence || []) if (e.text) lines.push("[" + STANCE_WORD[e.stance] + "] “" + e.text + "”" + (e.source ? " (" + (SOURCE_WORD[e.source] || e.source) + ")" : ""));
  return lines.join("\n");
}
function stanceChip(st) {
  if (!st) return null;
  return h("span", { class: "ea ea-" + st.stance + (st.kept ? " kept" : ""), title: stanceTitle(st) },
    STANCE_WORD[st.stance] + (st.kept ? " · counted" : ""));
}
function stanceLegend(note) {
  return h("div", { class: "ealegend" }, ...STANCES.map((k) => h("span", { class: "ea ea-" + k }, STANCE_WORD[k])),
    h("span", {}, note || "Red rows do not count, and Applied through passes over them. Prepare returns any you have not skipped to the pool. Hover a chip for the sentence it rests on."));
}
function stanceBlock(st) {
  // The evidence, most severe first, each with where it was read.
  const box = h("div", { class: "evlist" });
  box.append(h("div", { class: "evhead" }, stanceChip(st), h("span", { class: "selectable" }, st.why + (st.kept ? ". You count it anyway." : "."))));
  for (const e of st.evidence || []) {
    if (!e.text && !e.label) continue;
    box.append(h("div", { class: "evline" }, h("span", { class: "ea ea-" + e.stance + " sm" }, STANCE_WORD[e.stance]),
      h("span", { class: "selectable" }, (e.label ? e.label + (e.text ? ": " : "") : "") + (e.text ? "“" + e.text + "”" : ""),
        h("span", { class: "src" }, "  " + (SOURCE_WORD[e.source] || e.source || "")))));
  }
  return box;
}

/* ---------- applications ---------- */
const STAGE_ORDER = { applied: 0, oa: 1, oa_done: 2, interview: 3, offer: 4 };
const A_FILTERS = [
  ["all", "All", () => true],
  ["progress", "In progress", (a) => a.status === "active" && a.stage !== "applied"],
  ["waiting", "Waiting", (a) => a.status === "active" && a.stage === "applied"],
  ["oa", "Assessment", (a) => a.status === "active" && (a.stage === "oa" || a.stage === "oa_done")],
  ["interview", "Interview", (a) => a.status === "active" && a.stage === "interview"],
  ["offer", "Offer", (a) => a.stage === "offer" && a.status !== "rejected"],
  ["rejected", "Rejected", (a) => a.status === "rejected"],
  ["closed", "Withdrawn / closed", (a) => a.status === "withdrawn" || a.status === "closed"],
  ["check", "Check match", (a) => a.uncertain],
  ["visa", "Visa / citizenship", (a) => !!a.block],
  ["red", "Not eligible", (a) => !!a.stance && a.stance.stance === "red"],
  ["yellow", "No sponsorship", (a) => !!a.stance && a.stance.stance === "yellow"],
];
S.aFilter = "all"; S.aOpen = null; S.aConf = "all";

// Which email backs each application is decided in tracker.py (evidence) and confirm.py (filing mail under
// the applications you reported, and looking in Gmail for the rest); this draws it. An email says one of
// three things happened: it was received, it is being dealt with (an assessment, an interview, an offer),
// or it ended (a rejection).
const STEP_WORD = { received: "Received", progress: "In process", ended: "Ended" };
const STEP_TIP = { received: "The email saying it was received", progress: "Mail showing it being dealt with: an assessment, an interview or an offer",
  ended: "The email that ended it" };
const CONF_VIEWS = [["all", "Both"], ["unconfirmed", "No email yet"], ["confirmed", "Confirmed"]];
function isConfirmed(a) { return !!(a.evidence && a.evidence.confirmed); }

function lookupText(a) {
  const lk = a.lookup;
  if (!lk) {
    const days = (S.apps && S.apps.lookup_days) || 150;
    const age = S.st && a.applied ? (Date.parse(S.st.today) - Date.parse(a.applied)) / 864e5 : 0;
    if (age > days) return "Not looked for in Gmail: Check mail looks only for applications reported in the last " + days + " days.";
    return "Not looked for in Gmail yet. The next Check mail searches for " + a.company + "'s mail from a week before you reported it.";
  }
  return "Check mail looked in Gmail on " + lk.on_fmt + " for " + a.company + "'s mail from " + lk.since_fmt + " to " + lk.until_fmt + ": " +
    (lk.found ? plural(lk.found, "job email") + " from this employer, none of them clearly this application's." : "nothing about this application.");
}

function evidenceChip(a) {
  const ev = a.evidence || {};
  if (ev.by === "mail") {
    const e = ev.event || {};
    const tip = STEP_TIP[ev.step] + ": “" + (e.subject || e.label || "") + "”, " + (e.date_fmt || "") +
      (ev.auto ? "\nFiled here automatically: " + e.matched + "." : "") + (e.uncertain ? "\nMatched by guess: open the application to check it." : "") + "\nClick to open it in Gmail.";
    return h("span", { class: "mailchip mc-" + ev.step + (ev.auto ? " auto" : ""), title: tip,
      onclick: (x) => { x.stopPropagation(); if (e.link) call("open_url", e.link); } }, STEP_WORD[ev.step]);
  }
  if (ev.by === "hand") return h("span", { class: "mailchip mc-hand", title: "You marked it confirmed. No email says so." }, "By you");
  return h("span", { class: "mailchip mc-none", title: lookupText(a) }, "No email");
}

function confSection(kind, n, first) {
  if (kind === "confirmed")
    return h("div", { class: "sect csect" + (first ? " first" : "") }, h("span", {}, "Confirmed · " + n),
      h("span", { class: "csub" }, "an email from the employer says it was received, is in process, or ended (or you said so yourself)"));
  return h("div", { class: "sect csect" + (first ? " first" : "") }, h("span", {}, "No email yet · " + n),
    h("span", { class: "csub" }, "only your own report says you applied"), h("span", { class: "spacer" }),
    h("button", { class: "linkbtn", title: "File the mail already in Today under these, without the network. Check mail does this too, and also looks in Gmail for each.", onclick: matchApps }, "Match emails now"));
}

async function matchApps(e) {
  if (e) e.stopPropagation();
  const r = await call("apps_match");
  if (!r) return;
  toast(r.matched ? "Filed mail under " + plural(r.apps, "application") + ". " + r.unconfirmed + " still with no email." : "Nothing new to match. " + r.unconfirmed + " with no email yet.", false, 4000);
  loadApps(); refresh(true);
}

async function afterEdit(msg) { toast(msg); loadApps(); refresh(true); }

function evidenceBlock(a) {
  const ev = a.evidence || {}, box = h("div", { class: "evbox" });
  if (ev.by === "mail") {
    box.append(h("div", { class: "evtitle" }, "Confirmed by email"));
    for (const k of ["received", "progress", "ended"]) {
      const e = (ev.steps || {})[k];
      if (!e) {
        if (k === "received") box.append(h("div", { class: "evstep" }, h("span", { class: "k" }, STEP_WORD[k]), h("span", { class: "d" }, ""),
          h("span", { class: "s none" }, "No confirmation email; a later one shows it."), h("span")));
        continue;
      }
      box.append(h("div", { class: "evstep" }, h("span", { class: "k mc-" + k }, STEP_WORD[k]), h("span", { class: "d" }, e.date_fmt),
        h("span", { class: "s link", title: "Open in Gmail", onclick: () => { if (e.link) call("open_url", e.link); } }, e.subject || e.label),
        e.matched ? h("button", { class: "ibtn", title: "Not this application's email? It goes to a record of its own and is never matched again.",
          onclick: async () => { if (await call("app_move_event", e.key, "new")) afterEdit("Moved to a record of its own"); } }, "Not this one") : h("span")));
      if (e.matched) box.append(h("div", { class: "evwhy selectable" }, (e.uncertain ? "Matched by guess: " : "Filed here automatically: ") + e.matched + "."));
    }
    return box;
  }
  if (ev.by === "hand") {
    box.append(h("div", { class: "evtitle" }, "Confirmed by you"),
      h("div", { class: "evwhy" }, "No email from " + a.company + " is filed under it." + (a.lookup ? " " + lookupText(a) : "")),
      h("div", { class: "evbar" }, h("button", { class: "btn", onclick: async () => { if (await call("app_confirm", a.id, "")) afterEdit("Back to No email yet"); } }, "Undo")));
    return box;
  }
  box.append(h("div", { class: "evtitle" }, "No email yet"), h("div", { class: "evwhy" }, lookupText(a)));
  if ((a.suggest || []).length) {
    box.append(h("div", { class: "evsub" }, "Possibly this application's (they did not fit clearly enough to file on their own):"));
    for (const s of a.suggest) {
      box.append(h("div", { class: "sugg" },
        h("div", { class: "main-col" }, h("div", { class: "selectable" }, h("b", {}, s.company), " · " + (s.role || "role not named")),
          h("div", { class: "s selectable" }, (s.date_fmt ? s.date_fmt + ": " : "") + "“" + (s.subject || "") + "”. It " + s.why + ".")),
        s.link ? h("button", { class: "ibtn", title: "Open in Gmail", onclick: () => call("open_url", s.link) }, "Open") : null,
        h("button", { class: "btn", title: s.key ? "File this email under this application" : "Fold that record into this application",
          onclick: async () => { if (await (s.key ? call("app_move_event", s.key, a.id) : call("app_merge", s.id, a.id))) afterEdit("Filed under this application"); } }, "Same application"),
        h("button", { class: "ibtn", title: "Stop offering it here", onclick: async () => { if (await call("app_not_same", a.id, s.ref)) loadApps(); } }, "Not it")));
    }
  }
  box.append(h("div", { class: "evbar" }, h("button", { class: "btn", title: "No email says so, but you know it went through (a portal, a recruiter, a referral). It moves to Confirmed.",
    onclick: async () => { if (await call("app_confirm", a.id, "yes")) afterEdit("Marked confirmed by you"); } }, "Confirm by hand")));
  return box;
}

async function loadApps() {
  const r = await call("apps");
  if (!r) return;
  S.apps = r;
  renderApps();
}
async function loadHistorySince() { const r = await call("apps"); if (r) $("hSince").value = r.history_since; }

function renderApps() {
  const r = S.apps; if (!r) return;
  const t = r.totals;
  // notice
  const hist = Object.keys(r.history || {});
  $("aNotice").textContent = !r.accounts.length
    ? "Showing what the inbox already had. Add a mail account (Mail accounts) and Check mail to load everything since " + r.history_since_fmt + "."
    : !hist.length ? "Check mail once to load everything since " + r.history_since_fmt + " (takes a few minutes the first time)."
    : "From your mail since " + r.history_since_fmt + (r.updated ? "  ·  updated " + r.updated.replace(/^\d{4}-/, "") : "");
  // tiles
  const pct = t.applications ? Math.round((t.heard_back / t.applications) * 100) : 0;
  const tiles = [
    ["all", "Applications", t.applications, "", "heard back from " + pct + "%"],
    ["progress", "In progress", t.in_progress, "blue", t.waiting + " waiting to hear back"],
    ["oa", "Reached assessment", t.reached_oa, "orange", ""],
    ["interview", "Reached interview", t.reached_interview, "blue", ""],
    ["offer", "Offers", t.offers, "green", ""],
    ["rejected", "Rejected", t.rejected, "red", t.rejection_emails + " rejection email" + (t.rejection_emails === 1 ? "" : "s")],
    ["~unconfirmed", "No email yet", t.unconfirmed || 0, "", ((t.confirmed || 0) - (t.confirmed_by_hand || 0)) + " confirmed by email" + (t.confirmed_by_hand ? ", " + t.confirmed_by_hand + " by you" : "")],
  ];
  const tb = $("aTiles"); tb.replaceChildren();
  for (const [f, l, n, cls, sub] of tiles)
    tb.append(h("div", { class: "tile " + cls, title: "Show these",
      onclick: () => { if (f.startsWith("~")) { S.aConf = f.slice(1); S.aFilter = "all"; } else S.aFilter = f; renderApps(); } },
      h("div", { class: "n" }, n), h("div", { class: "l" }, l), sub ? h("div", { class: "s" }, sub) : null));
  // chart
  const ch = $("aChart"); ch.replaceChildren();
  const max = Math.max(1, ...r.weekly.map((w) => Math.max(w.applied, w.rejected)));
  r.weekly.forEach((w, i) => {
    const [y, m, d] = w.week.split("-").map(Number);
    const lab = new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" });
    ch.append(h("div", { class: "wk", title: "Week of " + lab + ": " + w.applied + " applied, " + w.rejected + " rejected" },
      h("div", { class: "bars" },
        h("div", { class: "b a", style: "height:" + Math.round((w.applied / max) * 100) + "%" }),
        h("div", { class: "b r", style: "height:" + Math.round((w.rejected / max) * 100) + "%" })),
      h("div", { class: "lab" }, i % 2 === r.weekly.length % 2 ? "" : lab)));
  });
  // chips
  const chips = $("aChips"); chips.replaceChildren();
  for (const [k, label, fn] of A_FILTERS) {
    const n = r.apps.filter(fn).length;
    if ((k === "check" || k === "visa" || k === "red" || k === "yellow") && !n) continue;
    chips.append(h("button", { class: S.aFilter === k ? "on" : "", onclick: () => { S.aFilter = k; renderApps(); } }, label, h("span", { class: "n" }, n)));
  }
  // list
  const q = $("aSearch").value.trim().toLowerCase();
  const fn = (A_FILTERS.find((f) => f[0] === S.aFilter) || A_FILTERS[0])[2];
  let rows = r.apps.filter(fn).filter((a) => !q || (a.company + " " + a.role).toLowerCase().includes(q));
  const sort = $("aSort").value;
  rows.sort(sort === "company" ? (a, b) => a.company.localeCompare(b.company) || b.applied.localeCompare(a.applied)
    : sort === "applied" ? (a, b) => b.applied.localeCompare(a.applied)
    : sort === "stage" ? (a, b) => (STAGE_ORDER[b.stage] - STAGE_ORDER[a.stage]) || (a.status === "active" ? -1 : 1) - (b.status === "active" ? -1 : 1) || b.last.localeCompare(a.last)
    : (a, b) => b.last.localeCompare(a.last));
  const seg = $("aConf"); seg.replaceChildren();
  const nConf = { all: rows.length, confirmed: rows.filter(isConfirmed).length };
  nConf.unconfirmed = rows.length - nConf.confirmed;
  for (const [k, label] of CONF_VIEWS)
    seg.append(h("button", { class: S.aConf === k ? "on" : "", title: k === "unconfirmed" ? "Applications only your own report vouches for" : "",
      onclick: () => { S.aConf = k; renderApps(); } }, label, h("span", { class: "n" }, nConf[k])));
  const box = $("aList"); box.replaceChildren();
  if (r.apps.some((a) => a.stance)) box.append(stanceLegend("Each application's color comes from its posting, its mail, and rejections at that company. Hover for the sentence."));
  if (!rows.length) { box.append(h("div", { class: "empty" }, r.apps.length ? "No applications match." : "No applications yet.")); return; }
  // Unconfirmed and confirmed are listed apart, each in the order chosen above. The short list that needs
  // you comes first, and each part is cut at 300 rows on its own, so a long confirmed list never hides it.
  const both = S.aConf === "all";
  let first = true;
  for (const k of both ? ["unconfirmed", "confirmed"] : [S.aConf]) {
    const list = rows.filter((a) => isConfirmed(a) === (k === "confirmed"));
    if (both && !list.length) continue;
    box.append(confSection(k, list.length, first)); first = false;
    if (!list.length) { box.append(h("div", { class: "empty" }, k === "confirmed" ? "None of these has an email behind it yet." : "Every one of these has an email behind it.")); continue; }
    const limit = (S.aLimit || {})[k] || 300;
    for (const a of list.slice(0, limit)) { box.append(appRow(a)); if (S.aOpen === a.id) box.append(appDetail(a)); }
    if (list.length > limit)
      box.append(h("div", { class: "empty" }, h("button", { class: "linkbtn", onclick: () => { S.aLimit = Object.assign({}, S.aLimit, { [k]: list.length }); renderApps(); } },
        "Show all " + list.length + (k === "confirmed" ? " confirmed" : ""))));
  }
}

function stagePill(a) {
  if (a.status !== "active") return h("span", { class: "stage st-" + a.status }, a.status_label + (a.status_manual ? " ✎" : ""));
  return h("span", { class: "stage st-" + a.stage }, a.stage_label + (a.stage_manual ? " ✎" : ""));
}

function appRow(a) {
  const ended = a.status !== "active";
  let when1 = "Applied " + a.applied_fmt, when2 = "";
  if (a.status === "rejected") when2 = "Rejected " + a.ended_fmt;
  else if (ended) when2 = "Last update " + a.last_fmt;
  else if (a.stage !== "applied") when2 = a.stage_label + " " + a.stage_date_fmt;
  else if (a.quiet_days != null) when2 = a.quiet_days === 0 ? "today" : a.quiet_days + "d, no reply yet";
  return h("div", { class: "row" + (ended ? " ended" : "") + (S.aOpen === a.id ? " open" : ""),
      onclick: () => { S.aOpen = S.aOpen === a.id ? null : a.id; renderApps(); } },
    h("div", { class: "main-col" }, h("div", { class: "co selectable" }, a.company),
      h("div", { class: "role selectable" + (a.role ? "" : " none") }, a.role || "role not named in the email")),
    a.uncertain ? h("span", { class: "flag", title: "An email here was matched by guess. Open to check it." }, "check") : null,
    a.block ? h("span", { class: "flag ban", title: "This company is on the do-not-apply list: " + a.block.why + ". Open to see why, or to lift it." }, "do not apply") : null,
    !isConfirmed(a) && (a.suggest || []).length ? h("span", { class: "flag", title: "Mail in Today may be this application's: open it to see and decide." }, "possible match") : null,
    evidenceChip(a),
    stanceChip(a.stance),
    stagePill(a),
    h("div", { class: "when" }, h("div", {}, when1), when2 ? h("div", { class: "sub" }, when2) : null));
}

function appDetail(a) {
  const r = S.apps;
  const same = r.apps.filter((x) => x.id !== a.id && x.ckey === a.ckey);
  const tl = h("div", { class: "tl" });
  for (const e of a.events) {
    const mv = h("select", { class: "field", title: "This email belongs to…" },
      h("option", { value: "" }, e.uncertain ? "Matched by guess: move to…" : "Move to…"),
      ...same.map((x) => h("option", { value: x.id }, x.company + " · " + (x.role || "no role") + " (applied " + x.applied_fmt + ")")),
      h("option", { value: "new" }, "A separate application"));
    mv.onchange = async () => { if (mv.value && await call("app_move_event", e.key, mv.value)) { toast("Moved"); loadApps(); refresh(true); } };
    tl.append(h("div", { class: "ev" },
      h("span", { class: "d" }, e.date_fmt),
      h("span", {}, h("span", { class: "stage st-" + (e.kind === "rejection" ? "rejected" : e.kind) }, e.label)),
      h("span", { class: "s" + (e.link ? " link" : ""), title: e.link ? (e.matched ? "Filed here automatically: " + e.matched + ".\n" : "") + "Open in Gmail" : "", onclick: () => { if (e.link) call("open_url", e.link); } },
        e.source === "reported" ? "You reported applying" : e.subject + (e.source === "seed" ? "  (from the first inbox)" : "") + (e.matched ? "  ↺" : "")),
      (same.length || a.events.length > 1 || e.uncertain) ? mv : h("span")));
  }
  const co = h("input", { class: "field", value: a.company });
  const role = h("input", { class: "field", value: a.role, placeholder: "Role" });
  const stage = h("select", { class: "field" }, h("option", { value: "" }, "Auto: " + ({ applied: "Applied", oa: "Assessment", oa_done: "Assessment done", interview: "Interview", offer: "Offer" })[a.auto_stage]),
    ...r.stages.map(([k, l]) => h("option", { value: k }, l)));
  stage.value = a.stage_manual ? a.stage : "";
  const status = h("select", { class: "field" }, h("option", { value: "" }, "Auto: " + (a.auto_status === "rejected" ? "Rejected" : "Active")),
    ...r.statuses.map(([k, l]) => h("option", { value: k }, l)));
  status.value = a.status_manual ? a.status : "";
  const note = h("input", { class: "field", value: a.note, placeholder: "Note (recruiter name, referral, anything)" });
  // Whether a rejection was over a visa or citizenship is worked out in tracker.py (work_auth_block), from
  // the mail and from the posting. This only overrides the answer: Yes bans the company, No lifts a ban.
  const visa = h("select", { class: "field", title: "Was this a rejection over a visa, citizenship or a clearance? Yes puts the company on the do-not-apply list; No takes it off." },
    h("option", { value: "" }, "Auto"), h("option", { value: "yes" }, "Yes: do not apply again"), h("option", { value: "no" }, "No"));
  visa.value = a.work_auth_manual || "";
  const why = a.block ? h("div", { class: "banwhy selectable" },
    h("b", {}, "On the do-not-apply list: "), a.block.why + "." + (a.block.text ? " “" + a.block.text + "”" : "")) : null;
  const save = async () => {
    if (await call("app_update", a.id, { company: co.value, role: role.value, stage: stage.value, status: status.value, note: note.value, work_auth: visa.value })) { toast("Saved"); loadApps(); refresh(true); }
  };
  let merge = null;
  if (same.length) {
    const sel = h("select", { class: "field" }, h("option", { value: "" }, "Merge into…"),
      ...same.map((x) => h("option", { value: x.id }, (x.role || "no role") + " (applied " + x.applied_fmt + ")")));
    sel.onchange = async () => { if (sel.value && await call("app_merge", a.id, sel.value)) { S.aOpen = sel.value; toast("Merged"); loadApps(); refresh(true); } };
    merge = sel;
  }
  return h("div", { class: "detail", onclick: (e) => e.stopPropagation(), onkeydown: (e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") save(); if (e.key === "Escape") { S.aOpen = null; renderApps(); } } },
    evidenceBlock(a), tl, why, a.stance && (a.stance.evidence || []).length ? stanceBlock(a.stance) : null,
    h("div", { class: "editgrid" },
      h("label", {}, "Company", co), h("label", {}, "Role", role), h("label", {}, "Stage", stage), h("label", {}, "Status", status),
      h("label", { class: "wide3" }, "Note", note), h("label", {}, "Visa rejection", visa)),
    h("div", { class: "editbar" }, merge, h("div", { class: "spacer" }),
      confirmBtn("Delete", "btn danger", async () => { if (await call("app_delete", a.id)) { S.aOpen = null; toast("Deleted (it won't come back on rescans)"); loadApps(); refresh(true); } }),
      h("button", { class: "btn primary", onclick: save }, "Save")));
}

/* ---------- jobs ---------- */
// Presentation only. What is eligible, the order, what carries over and what counts are decided in jobs/;
// this tab shows the stored batch and sends back "applied through N", skips and one-row verify requests.
S.jobs = null; S.jOpen = null; S.jBusy = ""; S.jReport = ""; S.jFloorP = null; S.jLeft = false;

async function loadJobs() {
  const r = await call("jobs_state");
  if (!r) return;
  S.jobs = r;
  if (r.running && !S.jBusy) S.jBusy = "Working…";
  if (!r.running) S.jBusy = "";
  renderJobs();
}

function plural(n, one, many) { return n + " " + (n === 1 ? one : many || one + "s"); }

function jobFacts(j) {
  const out = [];
  if (S.jBusy) out.push(["busy", S.jBusy]);
  const open = j.unreported.length, lp = j.last_prepare;
  if (!j.rows.length) {
    out.push(["", !j.ready ? "No batch yet. Prepare fetches the feed and lists what is new since " + j.cutoff_date + "."
      : lp && lp.found === 0 ? "Nothing new and eligible since the last batch."
      : "No open batch. Prepare lists what is new since the last one."]);
  } else if (open) {
    out.push(["", plural(open, "row") + " not yet reported. Report how far you got, or skip what you passed on. At the next Prepare you choose whether the rest carry over, go back to the pool, or are discarded."]);
  }
  const shut = j.rows.filter((r) => r.status === "shown" && isClosed(r)).length;
  if (shut) out.push(["", plural(shut, "posting looks", "postings look") + " closed. They are at the bottom and do not count."]);
  // Red rows stay where they are until he skips them or the next Prepare returns them to the pool (his call,
  // 2026-11-23); this says what that means. A capped one is taken out instead, and says so in its own section.
  const reds = j.rows.filter((r) => r.status === "shown" && !isClosed(r) && !r.capped && r.stance && r.stance.blocked).length;
  if (reds) out.push(["", reds === 1
    ? "1 row is not eligible. It does not count, and Applied through passes over it. Unless you skip it, the next Prepare returns it to the pool."
    : reds + " rows are not eligible. They do not count, and Applied through passes over them. Unless you skip them, the next Prepare returns them to the pool."]);
  if (lp && lp.created && lp.found < lp.requested)
    out.push(["", "Asked for " + lp.requested + ", found " + plural(lp.found, lp.swept ? "eligible posting" : "new eligible posting") + (lp.swept ? " (" + lp.swept + " from the backlog)" : "") + (lp.carried ? " (plus " + lp.carried + " carried over)" : "") + "."]);
  // What the last Prepare did with the rows that were still open, when he did not carry them over.
  if (lp && lp.released)
    out.push(["", "Returned " + plural(lp.released, "row") + " to the pool; " + (lp.back ? lp.back + " made it back into this batch on " + (lp.back === 1 ? "its" : "their") + " score." : "none made it back into this batch.")]);
  // And the red rows it returned to the pool, whatever he picked (2026-11-23).
  if (lp && lp.red_released)
    out.push(["", "Returned " + plural(lp.red_released, "red row") + " to the pool; " + (lp.red_back ? lp.red_back + " came back on " + (lp.red_back === 1 ? "its" : "their") + " score and " + (lp.red_back === 1 ? "was" : "were") + " read again." : "none came back into this batch.")]);
  if (lp && lp.discarded) out.push(["", "Discarded " + plural(lp.discarded, "row") + " the last batch left open."]);
  // The backlog sweep. What it lets in and how much is left are decided in jobs/batch.py; the count is
  // from the last Prepare, so it is only shown when that Prepare ran with the floor that is set now.
  if (j.sweep_floor != null) {
    const known = lp && lp.sweep_floor === j.sweep_floor;
    out.push(["", "Backlog sweep on: postings from on or before " + j.cutoff_date + " that score " + j.sweep_floor + " or higher are offered too."
      + (!known ? " Prepare to pull them in."
        : lp.sweep_left ? " " + plural(lp.sweep_left, "more is", "more are") + " waiting."
        : lp.swept ? " This batch has the last of them."
        : " Nothing is left at that score; lower it or clear the field.")]);
  }
  if (j.rows.length && j.verifier === "none")
    out.push(["warn", "Unverified: no " + j.key_name + " in .env, so eligibility comes from the feed's tags only. Read each posting for sponsorship, citizenship and class standing."]);
  if (lp && lp.feed_error) {
    const age = j.feed.age_hours;
    out.push(["err", "Could not reach the feed (" + lp.feed_error + "). Using the cached copy" + (age == null ? "." : ", last checked " + (age < 1 ? "under an hour" : plural(age, "hour")) + " ago.")]);
  }
  // One seed line at most. Which problem it is, if any, is decided in jobs/batch.py; a seed that is
  // there and has not been read yet (the state before the first Prepare) is not one.
  const seedLine = {
    missing: ["warn", "No exclusion seed: jobs-data/exclusions.seed.json is missing, so companies you applied to, banned or capped outside this app are not excluded. Copy the file in and press Prepare."],
    unreadable: ["err", "jobs-data/exclusions.seed.json could not be read" + (j.seed_imported ? ". The entries from the last good copy still exclude, but your latest change does not." : ", so nothing in it is excluded.") + " Fix the JSON and press Prepare."],
    gone: ["warn", "jobs-data/exclusions.seed.json is gone. Its entries still exclude, but the list cannot be changed until the file is back."],
    stale: ["warn", "The exclusion seed is from " + (j.seed_age || {}).taken + " (" + (j.seed_age || {}).days + " days old). Replace jobs-data/exclusions.seed.json with a fresh copy and press Prepare."],
  }[j.seed_problem];
  if (seedLine) out.push(seedLine);
  // Whether "Save to" can write the letter file is worked out in jobs/batch.py (letter_file).
  const lf = j.letter_file;
  if (lf && j.letter_key && j.letter_profile) {
    const where = (lf.path || "").replace(/^\/Users\/[^/]+/, "~");
    if (lf.state === "ready") out.push(["", "Letter file: ready (" + where + ")."]);
    else if (lf.state === "blocked") out.push(["warn", "Letter file: blocked by macOS. " + lf.text]);
    else out.push(["", "Letter file: missing (" + where + "): " + lf.text + "."]);
  }
  return out;
}

function shortPart(p) { return (p.points > 0 ? "+" : "") + p.points + " " + (p.label || p.text.replace(/\.$/, "")); }

// Whether a posting is still open is decided in jobs/closed.py and kept on the row; this only shows it.
function isClosed(r) { return !!(r.detail && r.detail.closed && r.detail.closed.state === "closed"); }

// The row's eligibility chip. Prepare has the verifier read every row before it finishes (his call,
// 2026-11-06), so while it runs a row it has not answered for yet says so, instead of looking "unclear".
// A row that is red already is not read again, so it shows its chip straight away.
function jobChip(r) {
  const j = S.jobs, st = r.stance;
  if (j.preparing && j.verifier === "llm" && r.status === "shown" && !r.checked && st && st.stance !== "red")
    return h("span", { class: "ea ea-gray pending", title: "Being read now. Prepare checks every row's eligibility before it finishes." }, "checking…");
  return stanceChip(st);
}

function jobRow(r) {
  const j = S.jobs, d = r.detail || {}, live = r.status === "shown", open = S.jOpen === r.position;
  const shut = live && isClosed(r);
  const red = live && !!(r.stance && r.stance.blocked);       // stays in place until Skip, and does not count
  const parts = (d.parts || []).filter((p) => p.points);
  const state = r.status === "applied" ? h("span", { class: "stage jst-applied" }, "Applied")
    : r.status === "skipped" ? h("span", { class: "stage jst-skipped" }, "Skipped")
    : r.status === "released" ? h("span", { class: "stage jst-skipped", title: "Sent back to the pool at a Prepare" }, "To pool")
    : d.carried_from != null ? h("span", { class: "stage jst-carried", title: "Unfinished in the previous batch, so it is first in this one" }, "Carried over")
    : d.returned_from != null ? h("span", { class: "stage jst-carried", title: "Sent back to the pool from batch " + d.returned_from + ", then picked again on its score" }, "Back from pool") : null;
  return h("div", { class: "row" + (live ? "" : " ended") + (shut ? " closed" : "") + (open ? " open" : ""), onclick: () => toggleJob(r) },
    h("div", { class: "pos" }, r.position),
    h("div", { class: "main-col" },
      h("div", { class: "co selectable" }, r.company),
      h("div", { class: "role selectable" }, r.title + (r.city ? "  ·  " + r.city : "")),
      parts.length ? h("div", { class: "meta why" }, "Score " + d.score + ":  " + parts.map(shortPart).join("  ·  ")) : null),
    h("div", { class: "acts" },
      live && j.verifier === "llm" ? h("button", { class: "ibtn", title: "Read the posting and check it against your eligibility", onclick: (e) => { e.stopPropagation(); verifyJob(r.position); } }, d.verdict ? "Verify again" : "Verify") : null,
      live ? confirmBtn("Skip", "ibtn del", async () => { if (await call("jobs_skip", [r.position])) { toast("Skipped " + r.company); loadJobs(); refresh(true); } }) : null),
    (r.same_company || []).length ? h("span", { class: "flag", title: r.same_company.map((x) => x.text).join(" ") }, "other role here") : null,
    d.pay ? h("span", { class: "chip jpay" + (d.pay.source === "estimate" ? " est" : ""), title: d.pay.note }, d.pay.text) : null,
    r.resume ? h("span", { class: "chip", title: "Recommended resume" + (d.resume_why ? ": " + d.resume_why : "") }, r.resume) : null,
    d.backlog ? h("span", { class: "stage jst-backlog", title: "Posted before your cutoff; the backlog sweep let it in on its score" }, "Backlog") : null,
    jobChip(r), r.capped && live ? h("span", { class: "stage jst-skipped", title: "This company's application cap is full" }, r.capped) : null, state,
    shut ? h("span", { class: "stage jst-skipped", title: d.closed.how }, "Closed (checked " + d.closed.checked + ")") : null,
    live && r.url ? h("button", { class: shut || red ? "btn" : "btn primary", title: r.url, onclick: (e) => { e.stopPropagation(); call("open_url", r.url); } }, shut || red ? "Open" : "Apply") : null);
}

function jobDetail(r) {
  const j = S.jobs, d = r.detail || {}, v = d.verdict;
  const score = h("div", { class: "jparts" });
  for (const p of d.parts || []) score.append(h("span", { class: "pts" }, (p.points > 0 ? "+" : "") + p.points), h("span", { class: "selectable" }, p.text));
  score.append(h("span", { class: "pts tot" }, d.score), h("span", { class: "tot" }, "Score"));
  const kids = [];
  if (r.stance) {
    kids.push(h("div", { class: "jsect" }, "Eligibility"), stanceBlock(r.stance));
    if (r.status === "shown" && r.stance.stance === "red")
      kids.push(h("div", { class: "jletter-head" }, h("button", { class: "btn", onclick: async (e) => {
        e.stopPropagation();
        const k = await call("jobs_keep", r.position, !r.stance.kept);
        if (k) { toast(k.kept ? "Counted: Applied through covers it now, and the chip stays red" : "Not counted: Applied through passes over it again"); loadJobs(); refresh(true); }
      } }, r.stance.kept ? "Stop counting it" : "Count it anyway"),
        h("span", { class: "meta" }, r.stance.kept ? "You count this one, so Applied through covers it. It stays until you skip it or report it."
          : "It does not count, and Applied through passes over it. Unless you skip it, the next Prepare returns it to the pool. Count it anyway if you think you are eligible.")));
  }
  const c = d.closed;
  if (c && c.state === "closed")
    kids.push(h("div", { class: "jsect" }, "Still open?"), h("div", { class: "selectable" },
      "Closed: " + c.how.replace(/\.$/, "") + ". Seen closed since " + (c.since || c.checked) + ", last checked " + c.checked
      + ". It does not count toward the batch and is checked again whenever you open it; after 14 days closed it leaves at the next Prepare."));
  else if (c && c.state === "open")
    kids.push(h("div", { class: "jsect" }, "Still open?"), h("div", { class: "selectable meta" }, "Open (checked " + c.checked + ": " + c.how.replace(/\.$/, "") + ")."));
  kids.push(h("div", { class: "jsect" }, "Why it ranked here"), score);
  // Which number this is (the posting's or ours) and why is decided in jobs/pay.py; the note says it.
  if (d.pay) kids.push(h("div", { class: "jsect" }, "Expected pay"), h("div", { class: "selectable" }, d.pay.text + "  ·  " + d.pay.note));
  if (d.resume_why) kids.push(h("div", { class: "jsect" }, "Resume"), h("div", { class: "selectable" }, r.resume + ": " + d.resume_why + "."));
  const flags = (d.flags || []).filter((f) => f.text).map((f) => f.text);
  for (const x of r.same_company || []) flags.push(x.text);
  if (flags.length) { kids.push(h("div", { class: "jsect" }, "Check before applying")); for (const f of flags) kids.push(h("div", { class: "selectable" }, f)); }
  kids.push(h("div", { class: "jsect" }, "Posting check"));
  if (j.verifier === "none") kids.push(h("div", {}, "Not verified. Add " + j.key_name + " to .env to have this posting read for sponsorship, citizenship, class standing and graduation window."));
  else if (!v) kids.push(h("div", {}, j.preparing ? "Being read with the rest of the batch…" : S.jBusy || "Not read yet. The next Prepare reads it, or press Verify to read it now."));
  else {
    const why = v.error && !(v.summary || "").includes(v.error) ? v.error + " " : "";
    kids.push(h("div", { class: "selectable" }, why + (v.summary || "") + (v.pay ? "  Pay: " + v.pay + "." : "") + (v.cached ? "  (from the cache)" : "")));
    const checks = h("div", { class: "jparts" });
    for (const [k, c] of Object.entries(v.checks || {})) {
      if (c.ok == null && !c.evidence) continue;
      checks.append(h("span", { class: "pts" }, c.ok === true || c.overruled ? "ok" : c.ok === false ? "no" : "?"),
        h("span", { class: "selectable" }, k.replace("_", " "), c.evidence ? h("span", { class: "ev" }, c.evidence) : null,
          c.overruled ? h("span", { class: "ev" }, "The model said no; it does not count: " + c.overruled + ".") : null));
    }
    if (checks.children.length) kids.push(checks);
  }
  // For a row still to be applied to, or one that was given its list while it was.
  if (r.skills_form && (d.skills || r.status === "shown")) { kids.push(h("div", { class: "jsect" }, "Skills to enter on " + r.skills_form)); kids.push(skillsBlock(r, d)); }
  kids.push(h("div", { class: "jsect" }, "Cover letter"));
  kids.push(letterBlock(r, d));
  if (r.url) kids.push(h("div", { class: "jlink selectable" }, r.url));
  return h("div", { class: "detail", onclick: (e) => e.stopPropagation() }, kids);
}

// Workday's and Oracle Cloud's application forms have a Skills box. Which skills go in it is decided in
// jobs/skills.py: at most ten, the ones the posting names first, every one of them from one of the resumes
// (he enters every experience whatever resume is attached). Clicking one copies it.
function skillsBlock(r, d) {
  const j = S.jobs, K = d.skills;
  if (!K) return h("div", {}, j.letter_profile ? (S.jBusy || "Not read yet.")
    : "Add jobs-data/resume.json first. The skills are taken from your resumes, so nothing is suggested that they do not name.");
  if (!K.skills.length) return h("div", { class: "selectable" }, K.note);
  const chips = K.skills.map((s) => h("button", {
    class: "jskill" + (s.posting ? " hit" : ""),
    title: (s.posting ? "Named in the posting." : s.domain ? "Asked for in this company's line of work." : "From your resumes.") + " Click to copy.",
    onclick: async (e) => { e.stopPropagation(); if (await call("copy_text", s.name)) toast("Copied " + s.name); } }, s.name));
  return h("div", {}, h("div", { class: "jskills" }, chips),
    h("div", { class: "meta selectable" }, K.note + (K.read !== "page" && S.jBusy ? "  " + S.jBusy : "")));
}

// A letter is only ever drafted on request: it costs a page fetch and a long model call, and he does not
// want one for every row. The draft is stored on the row, so it comes back when he reopens it.
function letterBlock(r, d) {
  const j = S.jobs, L = d.letter;
  if (!j.letter_key)
    return h("div", {}, "Add " + j.key_name + " to .env to draft one here.");
  if (!j.letter_profile)
    return h("div", {}, "Add jobs-data/resume.json first. A letter is written from the variant this row "
      + "picked (" + (r.resume || "?") + "), so it can only claim what that resume says.");
  const ask = h("button", { class: "btn", onclick: (e) => { e.stopPropagation(); draftLetter(r.position); } },
    L && L.text ? "Draft again" : "Draft from the posting");
  if (!L || (!L.text && !L.error))
    return h("div", { class: "jletter-head" }, ask,
      h("span", { class: "meta" }, S.jBusy || ("Uses the " + (r.resume || "?") + " resume.")));
  const docName = (j.letter_doc || "").split("/").pop();
  const bits = [h("div", { class: "jletter-head" }, ask,
    h("button", { class: "btn", onclick: async (e) => {
        e.stopPropagation();
        if (await call("copy_text", L.text)) toast("Copied");
      } }, "Copy"),
    L.text ? h("button", { class: "btn", title: j.letter_doc,
      onclick: async (e) => {
        e.stopPropagation();
        const w = await call("jobs_letter_save", r.position);
        if (w) { if (w.saved) toast("Written to " + docName); else toast("Not written to " + docName + "; a copy is in letters/", true, 6000); loadJobs(); }
      } }, "Save to " + docName) : null,
    h("span", { class: "meta" }, (L.variant || "") + " resume · " + plural(L.words || 0, "word")
      + (L.retried ? " · rewritten once" : "")
      + (L.saved_to ? " · written to " + docName : L.saved_copy ? " · copy in letters/" : "")))];
  if (L.error) bits.push(h("div", { class: "err selectable" }, L.error));
  if (L.save_problem) bits.push(h("div", { class: "warn selectable" }, L.save_problem));
  for (const p of L.problems || []) bits.push(h("div", { class: "warn selectable" }, "Still reads wrong: " + p));
  // Which experiences the model picked before writing, and why; his to disagree with.
  if ((L.picks || []).length)
    bits.push(h("div", { class: "meta selectable" }, "Leads with: " + L.picks.map((p) => p.experience + (p.why ? " (" + p.why.replace(/\.$/, "") + ")" : "")).join("; ") + "."));
  if (L.text) bits.push(h("div", { class: "jletter selectable" }, L.text));
  return h("div", {}, bits);
}

async function draftLetter(position) {
  const r = await call("jobs_letter", position);
  if (!r) return;
  if (r.started) { S.jBusy = "Drafting the letter…"; renderJobs(); }
  else toast("Still working on the last request");
}

// Opening a row shows it and verifies nothing (his call, 2026-11-06): Prepare has every row read before it
// finishes, and Verify on a row reads it again. A page that could not be read is left to the next Prepare.
function toggleJob(r) {
  const opening = S.jOpen !== r.position;
  S.jOpen = opening ? r.position : null;
  renderJobs();
  const j = S.jobs, d = r.detail || {};
  if (!opening || r.status !== "shown" || S.jBusy) return;
  // A Workday or Oracle row whose skills were never set against its posting is read for them; that also
  // asks whether the posting is still open. Otherwise opening a row asks that on its own: always for a row
  // shown closed, and at most once a day for the rest.
  if (r.skills_form && j.letter_profile && (d.skills || {}).read == null) readSkills(r.position);
  else if (r.url && (isClosed(r) || !d.closed || d.closed.checked !== iso(new Date()))) checkJob(r.position);
}

async function checkJob(position) {
  const r = await call("jobs_check", position);
  if (r && r.started) { S.jBusy = "Checking whether posting " + position + " is still open…"; renderJobs(); }
}

async function readSkills(position) {
  const r = await call("jobs_skills", position);
  if (r && r.started) { S.jBusy = "Reading posting " + position + " for its skills…"; renderJobs(); }
}

async function verifyJob(position) {
  const r = await call("jobs_verify", position);
  if (!r) return;
  if (r.started) { S.jBusy = "Reading posting " + position + "…"; renderJobs(); }
  else toast("Still working on the last request");
}

function renderJobs() {
  const j = S.jobs; if (!j) return;
  const open = j.unreported.length;
  const pill = $("jPill"); pill.textContent = open ? open + " open" : ""; pill.style.display = open ? "" : "none";
  const facts = $("jFacts"); facts.replaceChildren();
  for (const [cls, text] of jobFacts(j)) facts.append(h("div", { class: cls }, text));
  $("jPrepare").disabled = !!S.jBusy;
  const fl = $("jFloor");
  fl.disabled = !!S.jBusy;
  if (document.activeElement !== fl && !S.jFloorP) fl.value = j.sweep_floor == null ? "" : j.sweep_floor;
  $("jReport").disabled = !open || !!S.jBusy || !!S.jReporting;
  $("jThrough").max = j.rows.length || 1;
  $("jResult").textContent = S.jReport;
  if (!open) S.jLeft = false;
  const left = $("jLeft");
  left.hidden = !S.jLeft || !!S.jBusy;
  left.replaceChildren(...(left.hidden ? [] : leftoverChoice(open)));
  $("jClose").replaceChildren(open ? confirmBtn("Close batch", "btn danger", async () => {
    const r = await call("jobs_close_batch");
    if (r) { toast("Skipped " + plural(r.skipped.length, "row")); S.jOpen = null; loadJobs(); refresh(true); }
  }) : "");
  renderBans(j);
  const box = $("jList"); box.replaceChildren();
  if (!j.rows.length) { box.append(h("div", { class: "empty" }, "Nothing to show.")); return; }
  box.append(stanceLegend());
  // Rows keep their order. A red row stays in its place until he skips it or the next Prepare returns it to
  // the pool (2026-11-23): its chip says not eligible, it does not count, and Applied through passes over it.
  // Capped and closed rows are shown apart, below.
  const capped = (r) => r.status === "shown" && !!r.capped;
  const closed = (r) => r.status === "shown" && !capped(r) && isClosed(r);
  const add = (r) => { box.append(jobRow(r)); if (S.jOpen === r.position) box.append(jobDetail(r)); };
  for (const r of j.rows) if (!capped(r) && !closed(r)) add(r);
  const caps = j.rows.filter(capped), shut = j.rows.filter(closed);
  if (caps.length) {
    box.append(h("div", { class: "sect" }, "Company cap reached: taken out at the next Prepare (" + caps.length + ")"));
    for (const r of caps) add(r);
  }
  // Closed postings sort last and do not count; they stay in case one reopens (opening a row asks again).
  if (shut.length) {
    box.append(h("div", { class: "sect" }, "Closed: not counted, checked again when you open one (" + shut.length + ")"));
    for (const r of shut) add(r);
  }
}

// The do-not-apply list. Who is on it and why is decided in jobs/batch.py (bans). An entry worked out from a
// rejection can be lifted here, which is the same as answering No on that application.
function renderBans(j) {
  const list = j.bans || [], box = $("jBans");
  // A company can be on it twice (the seed file and a rejection, or two applications), so count names.
  const names = new Set(list.map((b) => b.company.toLowerCase())).size;
  $("jBanSub").textContent = list.length ? plural(names, "company", "companies") : "";
  box.replaceChildren();
  if (!list.length && !(j.marks || []).length && !(j.caps || []).length) { box.append(h("div", { class: "empty" }, "Nobody is on it. A company is added when it rejects you over citizenship, a clearance or F-1 status.")); return; }
  const label = { seed: "Seed file", manual: "By hand", email: "Rejection", posting: "Rejection", marked: "Marked", permanent: "Permanent" };
  const tip = { seed: "From jobs-data/exclusions.seed.json. Edit the file to change it.", email: "The rejection email gives the reason.",
    posting: "Rejected with nothing in between, and the posting rules you out. An inference: lift it if it is wrong.", marked: "You answered Yes on the application.",
    permanent: "A company-wide rule you can never meet, from the permanent list in jobs-data/exclusions.seed.json." };
  const caps = j.caps || [];
  if (caps.length) {
    box.append(h("div", { class: "sect" }, "Application caps"));
    for (const c of caps)
      box.append(h("div", { class: "row jwhy" }, h("span", { class: "st" }, c.hidden ? "Full" : c.active ? "Open" : "Not in force"),
        h("div", { class: "main-col" }, h("div", { class: "title selectable" }, c.name),
          h("div", { class: "meta selectable" }, c.text.charAt(0).toUpperCase() + c.text.slice(1) + "."),
          c.note ? h("div", { class: "meta selectable jquote" }, c.note) : null)));
  }
  const marks = j.marks || [];
  if (marks.length) {
    box.append(h("div", { class: "sect" }, "Would not sponsor: still offered, shown yellow"));
    for (const m of marks)
      box.append(h("div", { class: "row jwhy" }, h("span", { class: "ea ea-yellow" }, "no sponsorship"),
        h("div", { class: "main-col" }, h("div", { class: "title selectable" }, m.company + (m.role ? "  ·  " + m.role : "")),
          h("div", { class: "meta selectable" }, m.why.charAt(0).toUpperCase() + m.why.slice(1) + "."),
          m.text ? h("div", { class: "meta selectable jquote" }, "“" + m.text + "”") : null)));
  }
  if ((marks.length || caps.length) && list.length) box.append(h("div", { class: "sect" }, "Do not apply"));
  for (const b of list)
    box.append(h("div", { class: "row jwhy" }, h("span", { class: "st", title: tip[b.source] || "" }, label[b.source] || b.source),
      h("div", { class: "main-col" }, h("div", { class: "title selectable" }, b.company + (b.role ? "  ·  " + b.role : "")),
        b.why ? h("div", { class: "meta selectable" }, b.why.charAt(0).toUpperCase() + b.why.slice(1) + ".") : null,
        b.text ? h("div", { class: "meta selectable jquote" }, "“" + b.text + "”") : null),
      b.app_id ? confirmBtn("Lift", "btn", async () => {
        if (await call("app_update", b.app_id, { work_auth: "no" })) {
          // Lifting one entry brings the company back only when nothing else keeps it on the list.
          const still = list.some((o) => o !== b && o.company.toLowerCase() === b.company.toLowerCase());
          toast(still ? "Lifted. " + b.company + " has another entry on the list." : b.company + " is offered again", false, still ? 5000 : 0);
          loadJobs(); refresh(true);
        }
      }) : null));
}

// Store the backlog floor when the field differs from what is stored. One request at a time: the field's
// change event and a Prepare click can both ask, and a second write arriving after Prepare has started
// would be refused.
function saveFloor() {
  if (S.jFloorP) return S.jFloorP;
  const j = S.jobs, raw = $("jFloor").value.trim();
  if (!j || (raw === "" ? null : Number(raw)) === j.sweep_floor) return Promise.resolve(true);
  S.jFloorP = (async () => {
    try {
      const r = await call("jobs_sweep", raw);
      if (!r) return false;
      j.sweep_floor = r.sweep_floor;
      toast(r.sweep_floor == null ? "Backlog sweep off" : "Backlog sweep on from score " + r.sweep_floor);
      return true;
    } finally { S.jFloorP = null; }
  })();
  return S.jFloorP;
}

async function prepareJobs() {
  const j = S.jobs, open = j ? j.unreported.length : 0;
  // His rule: before a new batch, look at the last one. With rows still open, Prepare asks what happens to
  // them instead of deciding for him; pressing it again puts the question away.
  if (open) { S.jLeft = !S.jLeft; renderJobs(); return; }
  startPrepare("carry");
}

// leftover: what happens to the open batch's unreported rows, one of jobs/batch.py LEFTOVER.
async function startPrepare(leftover) {
  S.jLeft = false;
  if (!(await saveFloor())) { renderJobs(); return; }
  const r = await call("jobs_prepare", $("jN").value, leftover);
  if (!r) { renderJobs(); return; }
  if (r.started) { S.jBusy = "Starting…"; S.jReport = ""; renderJobs(); }
  else { toast("Already working"); renderJobs(); }
}

// The question Prepare asks while rows are open. Discarding retires them for good, so it takes a second click.
function leftoverChoice(open) {
  return [
    h("span", { class: "q" }, plural(open, "row") + " still open. Before the next batch:"),
    h("button", { class: "btn", title: "Put them first in the next batch, in the order they are in now", onclick: () => startPrepare("carry") }, "Carry over"),
    h("button", { class: "btn", title: "Put them back with every other candidate. Each one comes back only if it still ranks; the rest wait for a later batch", onclick: () => startPrepare("release") }, "Return to pool"),
    confirmBtn("Discard", "btn danger", () => startPrepare("discard")),
    h("button", { class: "btn", title: "Keep this batch as it is (Esc)", onclick: () => { S.jLeft = false; renderJobs(); } }, "Cancel"),
  ];
}

// The toast at the end of a Prepare: what the batch is, then how its rows came out on eligibility.
function preparedText(p) {
  const st = p.stances || {}, seen = [];
  if (st.red) seen.push(st.red + " not eligible");
  if (st.yellow) seen.push(st.yellow + " no sponsorship");
  if (p.check_failed) seen.push(p.check_failed + " could not be checked");
  return preparedBatch(p) + (seen.length ? "  ·  " + seen.join(", ") : "");
}

function preparedBatch(p) {
  const bits = [];
  if (p.carried) bits.push(p.carried + " carried over");
  if (p.swept) bits.push(p.swept + " from the backlog");
  if (p.released) bits.push(p.back ? p.back + " of " + p.released + " returned rows picked again" : p.released + " returned to the pool");
  if (p.red_released) bits.push(p.red_back ? p.red_back + " of " + p.red_released + " red rows picked again" : plural(p.red_released, "red row") + " returned to the pool");
  if (p.discarded) bits.push(p.discarded + " discarded");
  if (p.created) return "Batch ready: " + plural(p.rows, "posting") + (bits.length ? ", " + bits.join(", ") : "");
  if (p.released) return "Returned " + plural(p.released + (p.red_released || 0), "row") + " to the pool. Nothing is eligible for a new batch";
  if (p.discarded) return "Discarded " + plural(p.discarded, "row") + (p.red_released ? " and returned " + plural(p.red_released, "red row") + " to the pool" : "") + ". Nothing new and eligible";
  if (p.red_released) return "Returned " + plural(p.red_released, "red row") + " to the pool. " + (p.rows ? "Nothing new; the open batch stands" : "Nothing new and eligible");
  return p.rows ? "Nothing new; the open batch stands" : "Nothing new and eligible";
}

async function reportJobs() {
  if (S.jReporting) return;          // Enter and then a click: one report, not two at once (2026-10-31)
  const n = $("jThrough").value.trim();
  if (!n) { $("jThrough").focus(); return; }
  S.jReporting = true; $("jReport").disabled = true;
  let r;
  try { r = await call("jobs_report_through", n); }
  finally { S.jReporting = false; $("jReport").disabled = false; }
  if (!r) return;
  const bits = [plural(r.counted, "application") + " counted"];
  if (r.already_tracked) bits.push(r.already_tracked + " already tracked from mail");
  if (r.daily) bits.push("today " + r.daily.count + (r.daily.target ? "/" + r.daily.target : ""));
  if (r.remaining.length) bits.push(r.remaining.length + " still open");
  if ((r.passed_over || []).length) bits.push("not reported (red or closed): " + r.passed_over.join(", "));
  S.jReport = bits.join("  ·  ");
  toast(r.reported ? "Reported " + plural(r.reported, "application") : "Nothing new to report up to " + n);
  $("jThrough").value = ""; S.jOpen = null;
  loadJobs(); refresh(true);
}

async function whyJobs() {
  const q = $("jWhy").value.trim(); if (!q) return;
  const r = await call("jobs_why", q); if (!r) return;
  const label = { shown: "In a batch", excluded: "Excluded", backlog: "Backlog", waiting: "Waiting", not_in_feed: "Not in feed" };
  const box = $("jWhyOut"); box.replaceChildren();
  for (const a of r.answers)
    box.append(h("div", { class: "row jwhy" }, h("span", { class: "st" }, label[a.status] || a.status),
      h("div", { class: "main-col" }, a.title ? h("div", { class: "title selectable" }, a.company + "  ·  " + a.title) : null,
        h("div", { class: "meta selectable" }, a.text))));
}

window.onJobs = (p) => {
  if (p.progress) { S.jBusy = p.progress; if (S.jobs) renderJobs(); return; }
  if (!p.done) return;
  S.jBusy = "";
  const errs = Object.values(p.errors || {});
  if (errs.length) toast(errs.join(", "), true);
  else if (p.kind === "letter" && p.letter && p.letter.error) toast(p.letter.error, true);
  else if (p.kind === "check" && p.changed) toast(p.closed.state === "closed" ? "Posting " + p.position + " looks closed now" : "Posting " + p.position + " is open again");
  else if (p.kind === "prepare") toast(preparedText(p));
  loadJobs(); refresh(true);
};

/* ---------- mail accounts ---------- */
// One-click fills for the address field, from TODAY_ACCOUNT_HINTS in ~/.config/today/.env (see .env.example).
// No hints configured is the normal case for a fresh clone: the sentence just ends after "paste it below".
function renderHints(hints) {
  const el = $("mHints"); if (!el) return;
  el.replaceChildren();
  if (!hints.length) return;
  el.append(" Fill in: ");
  hints.forEach((a, i) => {
    if (i) el.append(" · ");
    el.append(h("button", { class: "linkbtn", onclick: () => { $("mEmail").value = a; $("mPw").focus(); } }, a));
  });
}

async function loadAccounts() {
  const box = $("accts"); box.replaceChildren(h("div", { class: "empty" }, "Checking Keychain…"));
  const r = await call("accounts"); if (!r) return;
  renderHints(r.hints || []);
  box.replaceChildren();
  if (!r.accounts.length) { box.append(h("div", { class: "empty" }, "None yet. Add one below to let Check mail find OAs, interviews and rejections.")); return; }
  for (const a of r.accounts) {
    box.append(h("div", { class: "row", style: "align-items:center" },
      h("div", { class: "main-col" }, h("div", { class: "title selectable" }, a.email),
        h("div", { class: "meta " + (a.has_password ? "ok" : "bad") }, a.has_password ? "App password saved in Keychain" : "No password saved: add it again below")),
      confirmBtn("Remove", "btn danger", async () => { if (await call("mail_remove", a.email)) { loadAccounts(); refresh(true); } })));
  }
}

/* ---------- scan ---------- */
async function scan() {
  if (S.st && S.st.scanning) return;
  const r = await call("scan");
  if (r && r.started) setScanning("Starting…");
}
function setScanning(text) { $("scanBtn").classList.add("spin"); const i = $("scanInfo"); i.className = "scaninfo"; i.textContent = text; if (S.st) S.st.scanning = true; }
window.onScan = (p) => {
  if (p.progress) { setScanning(p.progress); return; }
  if (p.done) {
    $("scanBtn").classList.remove("spin");
    const errs = Object.keys(p.errors || {});
    toast(errs.length ? "Mail check finished with problems (" + errs.join(", ") + ")" : "Mail checked: " + p.found + " relevant message" + (p.found === 1 ? "" : "s"), !!errs.length);
    if (S.st) S.st.scanning = false;
    if (p.tracker) toast((errs.length ? "Finished with problems. " : "Mail checked. ") + p.tracker.applications + " applications, " + p.tracker.active + " active, " + p.tracker.rejected + " rejected", !!errs.length);
    if (p.closed && p.closed.length) toast("Added to the do-not-apply list: " + p.closed.join(", ") + ". The Jobs tab shows why.", false, 9000);
    else if (p.matched && p.tracker) toast("Mail checked. Filed mail under " + plural(p.matched, "application") + " you reported; " + p.tracker.unconfirmed + " still with no email.", false, 6000);
    refresh(true);
  }
};

/* ---------- wiring ---------- */
function setView(v) {
  S.view = v;
  document.querySelectorAll(".nav button").forEach((b) => b.classList.toggle("on", b.dataset.view === v));
  document.querySelectorAll(".view").forEach((s) => s.classList.toggle("on", s.id === "v-" + v));
  if (v === "mail") { loadAccounts(); loadHistorySince(); }
  if (v === "apps") loadApps();
  if (v === "jobs") loadJobs();          // shows the stored batch; Prepare is a deliberate press, never automatic
  $("main").scrollTop = 0;
}
function go(date) { S.date = date; S.editing = null; S.dailyEdit = null; refresh(true); }

function wire() {
  document.querySelectorAll(".nav button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
  $("dPrev").onclick = () => go(addDays(S.date, -1));
  $("dNext").onclick = () => go(addDays(S.date, 1));
  $("dToday").onclick = () => go(S.st.today);
  $("scanBtn").onclick = scan;
  $("showHidden").onchange = () => refresh(true);

  $("qAdd").addEventListener("keydown", async (e) => {
    if (e.key === "Escape") { e.target.value = ""; e.target.blur(); }
    if (e.key !== "Enter" || !e.target.value.trim()) return;
    const r = await call("plan_add", S.date, e.target.value);
    if (r) { e.target.value = ""; refresh(true); }
  });
  $("dAdd").addEventListener("keydown", async (e) => {
    if (e.key === "Escape") { e.target.value = ""; e.target.blur(); }
    if (e.key !== "Enter" || !e.target.value.trim()) return;
    if (await call("daily_add", e.target.value)) { e.target.value = ""; refresh(true); }
  });
  const addDeadline = async () => {
    if (!$("lName").value.trim()) { $("lName").focus(); return; }
    if (await call("deadline_add", $("lName").value, $("lWhen").value)) { $("lName").value = ""; $("lWhen").value = ""; refresh(true); }
  };
  $("lAdd").onclick = addDeadline;
  ["lName", "lWhen"].forEach((id) => $(id).addEventListener("keydown", (e) => { if (e.key === "Enter") addDeadline(); }));

  document.querySelectorAll("[data-url]").forEach((b) => (b.onclick = () => call("open_url", b.dataset.url)));
  document.querySelectorAll("[data-fill]").forEach((b) => (b.onclick = () => { $("mEmail").value = b.dataset.fill; $("mPw").focus(); }));
  const addAcct = async () => {
    const btn = $("mAdd"); btn.disabled = true; btn.textContent = "Testing…";
    const r = await call("mail_add", $("mEmail").value, $("mPw").value);
    btn.disabled = false; btn.textContent = "Test & save";
    if (r) { $("mPw").value = ""; toast("Saved " + $("mEmail").value + (r.saved === "keychain" ? " (Keychain)" : "")); $("mEmail").value = ""; loadAccounts(); refresh(true); }
  };
  $("mAdd").onclick = addAcct;
  $("hSave").onclick = async () => { if (await call("set_history_since", $("hSince").value)) toast("Saved"); };
  $("aRescan").onclick = async () => {
    const r = await call("scan", true);
    if (r && r.started) { setScanning("Re-reading mail history…"); toast("Rescanning history. This can take a few minutes."); }
  };
  $("aSearch").addEventListener("input", renderApps);
  $("aSort").addEventListener("change", renderApps);
  $("mPw").addEventListener("keydown", (e) => { if (e.key === "Enter") addAcct(); });

  $("jPrepare").onclick = prepareJobs;
  $("jFloor").addEventListener("change", async () => { if (await saveFloor()) renderJobs(); });
  $("jReport").onclick = reportJobs;
  $("jThrough").addEventListener("keydown", (e) => { if (e.key === "Enter") reportJobs(); });
  $("jWhy").addEventListener("keydown", (e) => { if (e.key === "Enter") whyJobs(); if (e.key === "Escape") { e.target.value = ""; $("jWhyOut").replaceChildren(); } });

  document.addEventListener("keydown", (e) => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
    if (e.metaKey && ["1", "2", "3", "4", "5"].includes(e.key)) { e.preventDefault(); setView(["plan", "inbox", "apps", "mail", "jobs"][+e.key - 1]); return; }
    if (e.metaKey && e.key.toLowerCase() === "r") { e.preventDefault(); scan(); return; }
    if (e.metaKey && e.key.toLowerCase() === "n") { e.preventDefault(); setView("plan"); $("qAdd").focus(); return; }
    if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "Escape" && S.jLeft) { S.jLeft = false; renderJobs(); return; }
    if (e.key === "Escape" && (S.editing || S.dailyEdit)) { S.editing = null; S.dailyEdit = null; render(); return; }
    if (S.view !== "plan") return;
    if (e.key === "n") { e.preventDefault(); $("qAdd").focus(); }
    else if (e.key === "ArrowLeft") go(addDays(S.date, -1));
    else if (e.key === "ArrowRight") go(addDays(S.date, 1));
    else if (e.key === "t" && S.st && !S.st.is_today) go(S.st.today);
  });
}

/* ---------- keep current: files changed elsewhere, midnight, countdowns ---------- */
async function tick() {
  const v = await window.pywebview.api.version().catch(() => null);
  if (v && !v.error) {
    const today = v.v.split("|")[0];
    if (S.st && today !== S.st.today) {           // midnight: follow the new day if we were on "today"
      const wasToday = S.st.is_today;
      if (wasToday) { S.date = today; toast("New day"); }
      return refresh(true);
    }
    if (v.v !== S.lastV || Date.now() - S.lastRender > 60000) refresh(false);
    if (v.scanning && S.st && !S.st.scanning) setScanning("Checking mail…");
    if (v.jobs_running && !S.jBusy && S.view === "jobs") { S.jBusy = "Working…"; if (S.jobs) renderJobs(); }
  }
}

window.addEventListener("error", (e) => { try { window.pywebview.api.log_js(e.message + " @" + e.lineno + ":" + e.colno); } catch (_) {} });
window.addEventListener("unhandledrejection", (e) => { try { window.pywebview.api.log_js("promise: " + (e.reason && (e.reason.stack || e.reason))); } catch (_) {} });

async function init() {
  if (S.inited) return; S.inited = true;
  wire();
  await refresh(true);
  if (S.st && S.st.scanning) setScanning("Checking mail…");
  setInterval(tick, 3000);
}
if (window.pywebview && window.pywebview.api) init();
else window.addEventListener("pywebviewready", init);
