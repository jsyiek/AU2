/*
 * AU2 GUI — browser side.
 *
 * Deliberately plain JavaScript with no framework, no dependencies and no build step, so it keeps working for as long
 * as browsers do. The server (server.py / session.py / codec.py) turns AU2's HTMLComponents into "field specs"; this
 * file renders each spec kind and sends the values back. To support a new component kind, add an entry to KINDS below
 * and a matching branch in codec.py.
 */
"use strict";

/* ------------------------------------------------------------------ utils */

// set as DOM properties (live state), everything else is set as an attribute
const PROPS = new Set(["value", "checked", "disabled", "selected"]);

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (PROPS.has(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** Children may be nested arrays and may include null/undefined/false, which are skipped. */
function kids(list) {
  return list.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false)
    .map((c) => (c instanceof Node ? c : document.createTextNode(String(c))));
}
function fill(el, ...children) { el.replaceChildren(...kids(children)); return el; }
function add(el, ...children) { el.append(...kids(children)); return el; }

const $ = (sel) => document.querySelector(sel);
const matches = (text, q) => !q || String(text).toLowerCase().includes(q.toLowerCase());
const toInput = (dt) => (dt || "").replace(" ", "T");   // "YYYY-MM-DD HH:MM" -> datetime-local
const fromInput = (v) => (v || "").replace("T", " ");

function tokenFromUrl() {
  const m = /token=([^&]+)/.exec(location.hash);
  if (m) {
    sessionStorage.setItem("au2-token", m[1]);
    history.replaceState(null, "", location.pathname);  // keep the token out of the address bar
  }
  return sessionStorage.getItem("au2-token") || "";
}
const TOKEN = tokenFromUrl();

/* -------------------------------------------------------------- server I/O */

class ApiError extends Error {}
class JobError extends Error {
  constructor(error) { super(error.message); this.details = error; }
}

async function api(op, body) {
  let res;
  try {
    res = await fetch("/api/" + op, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-AU2-Token": TOKEN },
      body: JSON.stringify(body || {}),
    });
  } catch (e) {
    throw new ApiError("Can't reach AU2. Is the AU2 window still open? If you closed it, start AU2 again.");
  }
  let data = {};
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (!res.ok) throw new ApiError(data.error || `Request failed (${res.status})`);
  return data;
}

/** Follows a backend job to completion: streams its output, answers its prompts, returns its result. */
async function runJob(op, body, description) {
  setBusy(description || "Working…");
  try {
    let snap = await api(op, body);
    let since = 0;
    for (;;) {
      if (snap.log && snap.log.length) Console.append(snap.log);
      since = snap.log_end ?? since;
      if (snap.status === "done") return snap.result;
      if (snap.status === "error") throw new JobError(snap.error);
      if (snap.status === "prompt") {
        setBusy("Waiting for your answer…");
        const answer = await showPrompt(snap.prompt);
        setBusy(description || "Working…");
        snap = await api("prompt", { job: snap.job, prompt: snap.prompt.id, ...answer });
        continue;
      }
      snap = await api("job", { job: snap.job, since, wait: 15 });
    }
  } finally {
    setBusy(null);
  }
}

function setBusy(text) {
  document.body.classList.toggle("busy", !!text);
  const status = $("#status");
  fill(status, ...(text ? [h("span", { class: "spinner" }), text] : []));
}

/* ----------------------------------------------------------------- console */

const Console = {
  unseen: 0,
  append(lines) {
    const log = $("#console-log");
    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
    log.append(lines.join("\n") + "\n");
    if (atBottom) log.scrollTop = log.scrollHeight;
    if ($("#console").classList.contains("collapsed")) {
      this.unseen += lines.length;
      const badge = $("#console-count");
      badge.textContent = String(this.unseen);
      badge.hidden = false;
    }
  },
  toggle(open) {
    const c = $("#console");
    const willOpen = open ?? c.classList.contains("collapsed");
    c.classList.toggle("collapsed", !willOpen);
    $("#console-toggle").setAttribute("aria-expanded", String(willOpen));
    if (willOpen) { this.unseen = 0; $("#console-count").hidden = true; }
  },
};

/* ------------------------------------------------------------------ modals */

function modal(build, { wide = false } = {}) {
  return new Promise((resolve) => {
    const previous = document.activeElement;
    const root = $("#modal-root");
    const box = h("div", { class: "modal" + (wide ? " wide" : ""), role: "dialog", "aria-modal": "true" });
    const backdrop = h("div", { class: "modal-backdrop" }, box);
    const close = (value) => {
      backdrop.remove();
      document.removeEventListener("keydown", onKey, true);
      if (previous && previous.focus) previous.focus();
      resolve(value);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); close(undefined); }
    };
    document.addEventListener("keydown", onKey, true);
    build(box, close);
    add(root, backdrop);
    const focusable = box.querySelector("input, select, textarea") || box.querySelector("button.primary") ||
      box.querySelector("button");
    if (focusable) focusable.focus();
  });
}

/** Shows a synchronous backend prompt (see AU2/plugins/util/prompts.py). Resolves to {value} or {cancelled}. */
async function showPrompt(p) {
  const result = await modal((box, close) => {
    add(box, h("h2", { text: "AU2 needs your input" }), h("p", { text: p.message }));
    const buttons = h("div", { class: "buttons" });
    const cancel = h("button", { type: "button", text: "Cancel", onclick: () => close({ cancelled: true }) });
    if (p.kind === "text" || p.kind === "password") {
      const input = h("input", { type: p.kind === "password" ? "password" : "text", value: p.default || "",
        autocomplete: "off" });
      const form = h("form", { onsubmit: (e) => { e.preventDefault(); close({ value: input.value }); } }, input,
        h("div", { class: "buttons" }, cancel, h("button", { type: "submit", class: "primary", text: "OK" })));
      add(box, form);
      return;
    }
    if (p.kind === "confirm") {
      const yes = h("button", { type: "button", class: p.default ? "primary" : "", text: "Yes",
        onclick: () => close({ value: true }) });
      const no = h("button", { type: "button", class: p.default ? "" : "primary", text: "No",
        onclick: () => close({ value: false }) });
      add(buttons, cancel, no, yes);
    } else if (p.kind === "choose") {
      add(buttons, cancel);
      for (const c of p.choices) {
        add(buttons, h("button", { type: "button", class: c === p.default ? "primary" : "", text: c,
          onclick: () => close({ value: c }) }));
      }
    }
    add(box, buttons);
  });
  return result || { cancelled: true };
}

function showError(err, title) {
  const d = err instanceof JobError ? err.details : null;
  return modal((box, close) => {
    add(box, h("h2", { text: title || "Something went wrong" }), h("p", { text: err.message }));
    if (d) {
      add(box, h("p", { class: "muted",
        text: "Nothing was saved. Any changes this action had made are discarded, and AU2 has reloaded the " +
              "databases from disk." }));
      if (d.crash_report) {
        add(box, h("p", {}, "A crash report was saved to ", h("span", { class: "mono", text: d.crash_report }),
          ". Please send it to the AU2 developers."));
      }
      add(box, h("details", {}, h("summary", { text: "Technical details" }), h("pre", { text: d.traceback })));
    }
    add(box, h("div", { class: "buttons" }, h("button", { type: "button", class: "primary", text: "OK",
      onclick: () => close() })));
  }, { wide: !!d });
}

function confirmDialog(message, okText) {
  return modal((box, close) => {
    add(box, h("p", { text: message }), h("div", { class: "buttons" },
      h("button", { type: "button", text: "Keep editing", onclick: () => close(false) }),
      h("button", { type: "button", class: "primary", text: okText || "OK", onclick: () => close(true) })));
  });
}

/* --------------------------------------------------- reusable sub-widgets */

/**
 * A filterable list of checkboxes. options: [{value, label}]. selected: Set of values (mutated in place).
 * Re-renders only its own rows, so the filter box keeps focus while typing.
 */
function checkList(options, selected, { onChange, filter = options.length > 8, tall = false, emptyText } = {}) {
  const wrap = h("div");
  const list = h("div", { class: "choice-list" + (tall ? " tall" : "") });
  const count = h("span", { class: "count" });
  let query = "";
  const updateCount = () => { count.textContent = `${selected.size} of ${options.length} selected`; };
  const draw = () => {
    const shown = options.filter((o) => matches(o.label, query) || selected.has(o.value));
    fill(list, ...(shown.length ? shown.map((o) => {
      const box = h("input", { type: "checkbox", checked: selected.has(o.value), onchange: () => {
        box.checked ? selected.add(o.value) : selected.delete(o.value);
        updateCount();
        if (onChange) onChange();
      } });
      return h("label", { class: "check" }, box, h("span", { text: o.label }));
    }) : [h("div", { class: "empty", text: options.length ? "No matches." : (emptyText || "Nothing to choose.") })]));
    updateCount();
  };
  if (filter) {
    const setAll = (on) => {
      for (const o of options) if (matches(o.label, query)) on ? selected.add(o.value) : selected.delete(o.value);
      draw();
      if (onChange) onChange();
    };
    add(wrap, h("div", { class: "toolbar" },
      h("input", { type: "search", placeholder: "Filter…", oninput: (e) => { query = e.target.value; draw(); } }),
      h("button", { type: "button", class: "small", text: "Select shown", onclick: () => setAll(true) }),
      h("button", { type: "button", class: "small", text: "Clear shown", onclick: () => setAll(false) }),
      count));
  } else if (options.length) {
    add(wrap, h("div", { class: "toolbar" }, count));
  }
  add(wrap, list);
  draw();
  return wrap;
}

/** A filterable single-choice list (radio buttons). Calls onPick(index). */
function radioList(labels, selected, onPick, { filter = labels.length > 8 } = {}) {
  const wrap = h("div");
  const list = h("div", { class: "choice-list tall", role: "radiogroup" });
  const name = "r" + Math.random().toString(36).slice(2);
  let query = "";
  const draw = () => {
    const shown = labels.map((l, i) => [l, i]).filter(([l, i]) => matches(l, query) || i === selected);
    fill(list, ...(shown.length ? shown.map(([l, i]) => h("label", { class: "check" },
      h("input", { type: "radio", name, checked: i === selected, onchange: () => { selected = i; onPick(i); } }),
      h("span", { text: l }))) : [h("div", { class: "empty", text: labels.length ? "No matches." : "No options." })]));
  };
  if (filter) {
    add(wrap, h("div", { class: "toolbar" }, h("input", { type: "search", placeholder: "Filter…",
      oninput: (e) => { query = e.target.value; draw(); } }), h("span", { class: "count", text: `${labels.length} options` })));
  }
  add(wrap, list);
  draw();
  return wrap;
}

function selectBox(labels, selected, onPick, { placeholder } = {}) {
  const sel = h("select", { onchange: () => onPick(sel.value === "" ? null : Number(sel.value)) },
    placeholder !== undefined ? h("option", { value: "", text: placeholder }) : null,
    labels.map((l, i) => h("option", { value: String(i), text: l, selected: i === selected })));
  if (selected === null || selected === undefined || selected < 0) sel.value = placeholder !== undefined ? "" : "0";
  return sel;
}

const presentAssassins = (form, spec) => {
  const v = form.valueOf(spec.depends_on);
  if (!v) return [];
  return Array.isArray(v) ? v : Object.keys(v);
};
const needAssassins = () => h("div", { class: "hint", text: "Choose the assassins in this event first." });

/* ------------------------------------------------------- component kinds */
/*
 * Each kind: init(spec) -> state; render(field, form) -> Node(s); value(field) -> JSON for codec.py.
 * Optional: dependent: true  (re-rendered whenever the field it depends on changes),
 *           note: true       (rendered without a card, no value).
 */
const KINDS = {
  // value is kept so that dependent fields can read it; the server uses its own copy
  hidden: { init: (s) => s.value, render: () => [], value: (f) => f.state, note: true },

  label: { note: true, init: () => null, value: () => null,
    render: (f) => h("div", { class: "label-text", text: f.spec.text }) },

  table: { init: () => ({ query: "" }), value: () => null,
    render(f) {
      const { headings, rows } = f.spec;
      const tbody = h("tbody");
      const draw = () => fill(tbody, ...rows.filter((r) => matches(r.join(" "), f.state.query))
        .map((r) => h("tr", {}, r.map((c) => h("td", { text: c })))));
      draw();
      return [
        rows.length > 12 ? h("div", { class: "toolbar" }, h("input", { type: "search", placeholder: "Filter rows…",
          value: f.state.query, oninput: (e) => { f.state.query = e.target.value; draw(); } }),
          h("span", { class: "count", text: `${rows.length} rows` })) : null,
        h("div", { class: "table-wrap" }, h("table", { class: "data" },
          headings.length ? h("thead", {}, h("tr", {}, headings.map((x) => h("th", { text: x })))) : null, tbody)),
      ];
    } },

  checkbox: { init: (s) => s.value, value: (f) => f.state, titleInside: true,
    render(f, form) {
      return h("label", { class: "check" }, h("input", { type: "checkbox", checked: f.state, disabled: f.spec.locked,
        onchange: (e) => { f.state = e.target.checked; form.changed(f); } }), h("strong", { text: f.spec.title }));
    } },

  text: { init: (s) => s.value, value: (f) => f.state,
    render(f, form) {
      const type = ["email", "password", "text"].includes(f.spec.input_type) ? f.spec.input_type : "text";
      return [h("input", { type, value: f.state, autocomplete: "off", spellcheck: f.spec.html ? "false" : null,
        oninput: (e) => { f.state = e.target.value; form.dirty = true; } }),
        f.spec.hint ? h("div", { class: "hint", text: f.spec.hint }) : null,
        f.spec.html ? h("div", { class: "hint", text: "HTML allowed" + (f.spec.soft ? " (start with <!--HTML--> to use tags)" : "") }) : null];
    } },

  textarea: { init: (s) => s.value, value: (f) => f.state,
    render(f, form) {
      return [h("textarea", { value: f.state, spellcheck: "true", rows: Math.min(20, Math.max(6, f.state.split("\n").length + 2)),
        oninput: (e) => { f.state = e.target.value; form.dirty = true; } }),
        f.spec.html ? h("div", { class: "hint", text: "HTML" + (f.spec.soft ? ": start with <!--HTML--> to use tags, otherwise text is shown as written." : " is allowed.") }) : null];
    } },

  number: { init: (s) => s.value, value: (f) => f.state,
    render(f, form) {
      return [h("input", { type: "text", inputmode: f.spec.integer ? "numeric" : "decimal", class: "narrow", value: f.state,
        placeholder: f.spec.optional ? "(blank for none)" : "",
        oninput: (e) => { f.state = e.target.value; form.dirty = true; } })];
    } },

  datetime: { init: (s) => s.value, value: (f) => f.state,
    render(f, form) {
      const input = h("input", { type: "datetime-local", class: "narrow", value: toInput(f.state),
        oninput: (e) => { f.state = fromInput(e.target.value); form.dirty = true; } });
      return [h("div", { class: "row" }, input,
        f.spec.optional ? h("button", { type: "button", class: "small", text: "Clear",
          onclick: () => { input.value = ""; f.state = ""; } }) : null),
        h("div", { class: "hint", text: "UK time." + (f.spec.optional ? " Leave blank for none / always." : "") })];
    } },

  select: { init: (s) => (s.selected >= 0 ? s.selected : (s.options.length ? 0 : null)), value: (f) => f.state,
    render(f, form) {
      if (!f.spec.options.length) return h("div", { class: "hint", text: "There are no options to choose from." });
      const pick = (i) => { f.state = i; form.dirty = true; form.changed(f); };
      if (f.spec.searchable || f.spec.options.length > 8) return radioList(f.spec.options, f.state, pick, { filter: true });
      return selectBox(f.spec.options, f.state, pick);
    } },

  multiselect: { init: (s) => new Set(s.selected), value: (f) => [...f.state].sort((a, b) => a - b),
    render(f, form) {
      return checkList(f.spec.options.map((label, value) => ({ label, value })), f.state,
        { onChange: () => { form.dirty = true; form.changed(f); }, filter: f.spec.searchable || f.spec.options.length > 8, tall: true });
    } },

  email: { init: () => ({ mode: "UPDATES ONLY", manual: new Set() }),
    value: (f) => ({ mode: f.state.mode, manual: [...f.state.manual] }),
    render(f) {
      const body = h("div");
      const draw = () => {
        const counts = f.spec.counts;
        fill(body, 
          ...f.spec.modes.map((m) => h("label", { class: "check" }, h("input", { type: "radio", name: "email-mode-" + f.spec.key,
            checked: f.state.mode === m, onchange: () => { f.state.mode = m; draw(); } }),
            h("span", { text: m + (m in counts ? ` (${counts[m]})` : "") }))),
          f.state.mode === "MANUAL SELECTION"
            ? checkList(f.spec.assassins.map((a) => ({ label: a, value: a })), f.state.manual, { filter: true }) : null);
      };
      draw();
      return body;
    } },

  config: { init: () => ({ index: null, digits: "" }), value: (f) => f.state,
    render(f, form) {
      const body = h("div");
      const draw = () => {
        const chosen = f.state.index !== null ? f.spec.options[f.state.index] : null;
        fill(body, 
          h("div", { class: "choice-list tall" }, f.spec.options.map((o, i) => h("label",
            { class: "config-option" + (o.danger ? " dangerous" : "") },
            h("input", { type: "radio", name: "cfg-" + f.spec.key, checked: f.state.index === i,
              onchange: () => { f.state = { index: i, digits: "" }; form.dirty = true; draw(); } }),
            h("span", { class: "name", text: (o.danger ? "⚠ " : "") + o.label })))),
          chosen && chosen.danger ? h("div", { class: "danger-box" }, h("p", { text: chosen.danger }),
            h("label", {}, h("span", { class: "mini-label", text: `Type ${chosen.digits} to confirm` }),
              h("input", { type: "text", class: "narrow", inputmode: "numeric", value: f.state.digits,
                oninput: (e) => { f.state.digits = e.target.value; } }))) : null);
      };
      draw();
      return body;
    } },

  digits: { init: () => "", value: (f) => f.state,
    render(f) {
      return h("input", { type: "text", inputmode: "numeric", class: "narrow", autocomplete: "off",
        oninput: (e) => { f.state = e.target.value; } });
    } },

  pseudonyms: {
    init: (s) => ({ existing: s.entries.map((e) => ({ ...e, deleted: false })), added: [] }),
    value: (f) => ({ existing: f.state.existing, new: f.state.added }),
    render(f, form) {
      const body = h("div");
      const row = (entry, { first = false, isNew = false, onRemove } = {}) => h("div",
        { class: "sub-card" + (entry.deleted ? " deleted" : "") },
        h("div", { class: "row" },
          h("div", { class: "grow" }, h("span", { class: "mini-label", text: first ? "Initial pseudonym" : (isNew ? "New pseudonym" : `Pseudonym ${entry.index}`) }),
            h("input", { type: "text", value: entry.text, disabled: entry.deleted,
              oninput: (e) => { entry.text = e.target.value; form.dirty = true; } })),
          first ? h("div", { class: "hint", text: "Always valid" }) : h("div", {},
            h("span", { class: "mini-label", text: "Valid from (blank = always)" }),
            h("input", { type: "datetime-local", value: toInput(entry.valid_from), disabled: entry.deleted,
              oninput: (e) => { entry.valid_from = fromInput(e.target.value); form.dirty = true; } })),
          first ? null : h("button", { type: "button", class: "small" + (entry.deleted ? "" : " danger"),
            text: isNew ? "Remove" : (entry.deleted ? "Undo delete" : "Delete"),
            onclick: () => { if (onRemove) onRemove(); else entry.deleted = !entry.deleted; form.dirty = true; draw(); } })));
      const draw = () => fill(body, 
        ...f.state.existing.map((e) => row(e, { first: e.index === 0 })),
        ...f.state.added.map((e, i) => row(e, { isNew: true, onRemove: () => f.state.added.splice(i, 1) })),
        h("button", { type: "button", text: "+ Add pseudonym", onclick: () => {
          f.state.added.push({ text: "", valid_from: f.spec.now }); draw();
          const inputs = body.querySelectorAll("input[type=text]");
          inputs[inputs.length - 1].focus();
        } }));
      draw();
      return body;
    } },

  teams: { init: (s) => s.teams.map((t) => [...t]), value: (f) => f.state,
    render(f, form) {
      const body = h("div");
      const draw = () => {
        const taken = new Set(f.state.flat());
        fill(body, ...f.state.map((team, ti) => h("div", { class: "sub-card" },
          h("div", { class: "row" }, h("h4", { class: "grow", text: `Team ${ti + 1} (${team.length})` }),
            h("button", { type: "button", class: "small danger", text: "Remove team",
              onclick: () => { f.state.splice(ti, 1); form.dirty = true; draw(); } })),
          h("div", { class: "chips" }, team.map((m, mi) => h("span", { class: "chip" }, m,
            h("button", { type: "button", title: "Remove", "aria-label": `Remove ${m}`, text: "×",
              onclick: () => { team.splice(mi, 1); form.dirty = true; draw(); } })))),
          (() => {
            const choices = f.spec.assassins.filter((a) => !team.includes(a));
            return selectBox(choices.map((a) => a + (taken.has(a) ? "  (in another team)" : "")), null, (i) => {
              if (i === null) return;
              team.push(choices[i]); form.dirty = true; draw();
            }, { placeholder: "Add a member…" });
          })())),
          h("button", { type: "button", text: "+ New team", onclick: () => { f.state.push([]); draw(); } }));
      };
      draw();
      return body;
    } },

  pseudonym_pair: {
    init: (s) => ({ selected: { ...s.selected }, query: "", onlySelected: false }),
    value: (f) => f.state.selected,
    render(f, form) {
      const st = f.state;
      const list = h("div", { class: "choice-list tall" });
      const count = h("span", { class: "count" });
      const updateCount = () => { count.textContent = `${Object.keys(st.selected).length} selected`; };
      const draw = () => {
        const rows = f.spec.assassins.filter((a) => (st.onlySelected ? a.id in st.selected : true) &&
          (matches(a.id + " " + a.pseudonyms.map((p) => p.text).join(" "), st.query) || a.id in st.selected));
        fill(list, ...(rows.length ? rows.map((a) => {
          const on = a.id in st.selected;
          const cb = h("input", { type: "checkbox", checked: on, onchange: () => {
            if (cb.checked) st.selected[a.id] = a.default; else delete st.selected[a.id];
            form.dirty = true; updateCount(); draw(); form.changed(f);
          } });
          let right;
          if (a.pseudonyms.length > 1) {
            const sel = h("select", { disabled: !on, "aria-label": `Pseudonym for ${a.id}`, onchange: () => {
              st.selected[a.id] = Number(sel.value); form.dirty = true; form.changed(f);
            } }, a.pseudonyms.map((p) => h("option", { value: String(p.index), text: p.text })));
            sel.value = String(on ? st.selected[a.id] : a.default);
            right = sel;
          } else {
            right = h("span", { class: "single", text: a.pseudonyms.length ? a.pseudonyms[0].text : "" });
          }
          return h("div", { class: "pair-row" }, h("label", { class: "check" }, cb, h("span", { text: a.id })), right);
        }) : [h("div", { class: "empty", text: f.spec.assassins.length ? "No matches." : "There are no assassins yet." })]));
        updateCount();
      };
      draw();
      return [
        h("div", { class: "toolbar" },
          h("input", { type: "search", placeholder: f.spec.search_title || "Search assassins or pseudonyms…",
            value: st.query, oninput: (e) => { st.query = e.target.value; draw(); } }),
          h("label", { class: "check" }, h("input", { type: "checkbox", checked: st.onlySelected,
            onchange: (e) => { st.onlySelected = e.target.checked; draw(); } }), "Selected only"),
          count),
        list,
      ];
    } },

  reports: { dependent: true, init: (s) => s.reports.map((r) => ({ ...r })),
    value: (f) => f.state,
    render(f, form) {
      const present = presentAssassins(form, f.spec);
      const people = f.spec.people;
      const label = (id) => (people[id] ? people[id].label : id);
      const body = h("div");
      const draw = () => {
        const cards = f.state.map((r, i) => {
          const authors = [...new Set([...present, r.author].filter((a) => a))];
          const authorSel = selectBox(authors.map(label), authors.indexOf(r.author), (j) => {
            r.author = j === null ? "" : authors[j]; r.pseudonym = null; form.dirty = true; draw();
          }, { placeholder: "Choose author…" });
          const pseud = (people[r.author] || { pseudonyms: [] }).pseudonyms;
          const pseudSel = h("select", { onchange: () => { r.pseudonym = pseudSel.value === "" ? null : Number(pseudSel.value); form.dirty = true; } },
            h("option", { value: "", text: "(Auto: their pseudonym in this event)" }),
            pseud.map((p) => h("option", { value: String(p.index), text: p.text })));
          pseudSel.value = r.pseudonym === null || r.pseudonym === undefined ? "" : String(r.pseudonym);
          return h("div", { class: "sub-card" },
            h("div", { class: "grid-2" },
              h("label", {}, h("span", { class: "mini-label", text: "Author" }), authorSel),
              h("label", {}, h("span", { class: "mini-label", text: "Attributed to pseudonym" }), pseudSel)),
            h("label", {}, h("span", { class: "mini-label", text: "Report" }),
              h("textarea", { value: r.text, rows: Math.min(18, Math.max(5, r.text.split("\n").length + 2)),
                oninput: (e) => { r.text = e.target.value; form.dirty = true; } })),
            h("div", { class: "row" }, h("span", { class: "grow" }),
              h("button", { type: "button", class: "small danger", text: "Delete report",
                onclick: () => { f.state.splice(i, 1); form.dirty = true; draw(); } })));
        });
        fill(body, 
          h("details", { class: "help" }, h("summary", { text: "Formatting codes" }),
            h("ul", {},
              h("li", {}, h("code", { text: "[PX]" }), " pseudonym of assassin with ID X (if in the event)"),
              h("li", {}, h("code", { text: "[PX_i]" }), " their i-th pseudonym (0 = first)"),
              h("li", {}, h("code", { text: "[LX]" }), " all their pseudonyms"),
              h("li", {}, h("code", { text: "[NX]" }), " their real name"),
              h("li", {}, h("code", { text: "[VX]" }), " shortcut for [LX] ([NX])")),
            present.length ? h("ul", {}, present.map((id) => h("li", {},
              h("code", { text: (people[id] || {}).secret_id || "?" }), " ", (people[id] || {}).real_name || id))) : null),
          ...cards,
          present.length ? h("button", { type: "button", text: "+ Add report", onclick: () => {
            f.state.push({ author: present.length === 1 ? present[0] : "", pseudonym: null, text: "" }); draw();
          } }) : (f.state.length ? null : needAssassins()));
      };
      draw();
      return body;
    } },

  kills: { dependent: true, init: (s) => new Set(s.selected.map((k) => k.join("\u0000"))),
    value: (f) => [...f.state].map((k) => k.split("\u0000")),
    render(f, form) {
      const present = presentAssassins(form, f.spec);
      if (present.length < 2) return h("div", { class: "hint", text: present.length ? "Only one assassin is in this event, so there can be no kills." : "Choose the assassins in this event first." });
      return present.map((killer) => h("div", { class: "sub-card" }, h("h4", { text: `${killer} killed…` }),
        checkList(present.filter((v) => v !== killer).map((v) => ({ value: killer + "\u0000" + v, label: v })), f.state,
          { filter: false, onChange: () => { form.dirty = true; form.changed(f); } })));
    } },

  kill_select: { dependent: true, init: (s) => new Set(s.selected.map((k) => k.join("\u0000"))),
    value: (f) => [...f.state].map((k) => k.split("\u0000")),
    render(f, form) {
      const kills = form.valueOf(f.spec.depends_on) || [];
      if (!kills.length) return h("div", { class: "hint", text: "No kills are selected above." });
      return checkList(kills.map(([a, b]) => ({ value: a + "\u0000" + b, label: `${a} kills ${b}` })), f.state,
        { filter: false, onChange: () => { form.dirty = true; } });
    } },

  transfer: { dependent: true, init: (s) => ({ gainers: new Set(s.gainers), losers: new Set(s.losers) }),
    value: (f) => ({ gainers: [...f.state.gainers], losers: [...f.state.losers] }),
    render(f, form) {
      const present = presentAssassins(form, f.spec);
      if (!present.length) return needAssassins();
      const opts = present.map((a) => ({ label: a, value: a }));
      return h("div", { class: "grid-2" },
        h("div", {}, h("span", { class: "mini-label", text: `Gain ${f.spec.item}` }), checkList(opts, f.state.gainers, { filter: false })),
        h("div", {}, h("span", { class: "mini-label", text: `Lose ${f.spec.item}` }), checkList(opts, f.state.losers, { filter: false })));
    } },

  assassin_select: { dependent: true, init: (s) => new Set(s.selected), value: (f) => [...f.state],
    render(f, form) {
      const present = presentAssassins(form, f.spec);
      if (!present.length) return needAssassins();
      return checkList(present.map((a) => ({ label: a, value: a })), f.state, { onChange: () => { form.dirty = true; } });
    } },

  per_assassin: { dependent: true,
    init: (s) => ({ on: new Set(Object.keys(s.values)), values: { ...s.values } }),
    value: (f) => Object.fromEntries([...f.state.on].map((a) => [a, f.state.values[a] ?? ""])),
    render(f, form) {
      const present = presentAssassins(form, f.spec);
      if (!present.length) return needAssassins();
      const st = f.state;
      const list = h("div", { class: "choice-list tall" });
      const draw = () => fill(list, ...present.map((a) => {
        const on = st.on.has(a);
        if (on && f.spec.input === "select" && !(st.values[a] >= 0)) st.values[a] = 0;
        if (on && st.values[a] === undefined) st.values[a] = f.spec.global_default ?? "";
        let input = null;
        if (on && f.spec.input === "select") {
          input = selectBox(f.spec.options, st.values[a], (i) => { st.values[a] = i; form.dirty = true; });
        } else if (on) {
          input = h("input", { type: "text", value: st.values[a], inputmode: f.spec.input === "text" ? null : "decimal",
            "aria-label": `Value for ${a}`, oninput: (e) => { st.values[a] = e.target.value; form.dirty = true; } });
        }
        return h("div", { class: "pair-row" }, h("label", { class: "check" }, h("input", { type: "checkbox", checked: on,
          onchange: (e) => { e.target.checked ? st.on.add(a) : st.on.delete(a); form.dirty = true; draw(); } }),
          h("span", { text: a })), input || h("span"));
      }));
      draw();
      return list;
    } },

  crimes: { dependent: true,
    init: (s) => ({ on: new Set(Object.keys(s.values)), values: JSON.parse(JSON.stringify(s.values)) }),
    value: (f) => Object.fromEntries([...f.state.on].map((a) => [a, f.state.values[a]])),
    render(f, form) {
      const present = presentAssassins(form, f.spec);
      if (!present.length) return needAssassins();
      const st = f.state;
      const graph = f.spec.graph || {};
      const kills = form.valueOf(f.spec.kills_from) || [];
      const notes = Object.keys(graph).length ? kills.map(([k, v]) => {
        if ((graph[k] || []).includes(v)) return h("li", { text: `${k} has ${v} as a target.` });
        if ((graph[v] || []).includes(k)) return h("li", { text: `${k} is a target of ${v}.` });
        return h("li", { class: "warn", text: `${k} does not have ${v} as a target nor targeter; this may be an illicit kill.` });
      }) : [];
      const body = h("div");
      const draw = () => fill(body, 
        notes.length ? h("ul", { class: "info-list" }, notes) : null,
        h("div", { class: "hint", text: "Wanted duration in days: more than 0 makes them wanted, 0 makes them not wanted, " +
          "and a negative number removes any mention of wantedness from this event." }),
        ...present.map((a) => {
          const on = st.on.has(a);
          if (on && !st.values[a]) st.values[a] = { duration: "", crime: "", redemption: "" };
          const v = st.values[a];
          const wanted = on && Number(v.duration) > 0;
          return h("div", { class: "sub-card" },
            h("label", { class: "check" }, h("input", { type: "checkbox", checked: on,
              onchange: (e) => { e.target.checked ? st.on.add(a) : st.on.delete(a); form.dirty = true; draw(); } }),
              h("strong", { text: a })),
            on ? h("div", { class: "grid-3" },
              h("label", {}, h("span", { class: "mini-label", text: "Days" }), h("input", { type: "text", inputmode: "numeric",
                value: v.duration, oninput: (e) => { v.duration = e.target.value; form.dirty = true;
                  const w = Number(v.duration) > 0;
                  for (const el of e.target.closest(".sub-card").querySelectorAll("input.wanted-only")) el.disabled = !w; } })),
              h("label", {}, h("span", { class: "mini-label", text: "Crime" }), h("input", { type: "text", class: "wanted-only",
                value: v.crime, disabled: !wanted, oninput: (e) => { v.crime = e.target.value; form.dirty = true; } })),
              h("label", {}, h("span", { class: "mini-label", text: "Redemption" }), h("input", { type: "text", class: "wanted-only",
                value: v.redemption, disabled: !wanted, oninput: (e) => { v.redemption = e.target.value; form.dirty = true; } }))) : null);
        }));
      draw();
      return body;
    } },
};

/* -------------------------------------------------------------------- form */

class Form {
  constructor(fields, { readOnly = false } = {}) {
    this.fields = [];
    this.byId = new Map();
    this.dirty = false;
    this.readOnly = readOnly;
    for (const spec of fields) {
      const kind = KINDS[spec.kind];
      if (!kind) throw new Error(`This version of the GUI can't display a "${spec.kind}" field.`);
      const field = { spec, kind, state: kind.init(spec), el: null, body: null };
      this.fields.push(field);
      if (spec.id && spec.kind !== "label" && spec.kind !== "table") this.byId.set(spec.id, field);
    }
  }

  valueOf(identifier) {
    const f = this.byId.get(identifier);
    return f ? f.kind.value(f) : undefined;
  }

  /** Re-renders every dependent field that depends (directly or via kills) on `source`. */
  changed(source) {
    const id = source.spec.id;
    for (const f of this.fields) {
      if (f !== source && f.kind.dependent && (f.spec.depends_on === id || f.spec.kills_from === id)) {
        this.renderField(f);
        this.changed(f);
      }
    }
  }

  renderField(f) {
    const content = f.kind.render(f, this);
    fill(f.body, content);
    if (this.readOnly) for (const el of f.body.querySelectorAll("input, select, textarea, button")) el.disabled = true;
  }

  build() {
    return this.fields.filter((f) => f.spec.kind !== "hidden").map((f) => {
      const note = f.kind.note;
      f.body = h("div");
      f.error = h("div", { class: "error", role: "alert", hidden: true });
      const title = !note && !f.kind.titleInside && f.spec.title ? h("span", { class: "title", text: f.spec.title }) : null;
      f.el = h("div", { class: "field" + (note ? " note" : ""), "data-key": f.spec.key }, title, f.body, f.error);
      this.renderField(f);
      return f.el;
    });
  }

  values() {
    const out = {};
    for (const f of this.fields) if (!f.kind.note) out[f.spec.key] = f.kind.value(f);
    return out;
  }

  showErrors(errors) {
    let first = null;
    for (const f of this.fields) {
      if (!f.el) continue;
      const msg = errors[f.spec.key];
      f.el.classList.toggle("invalid", !!msg);
      f.error.hidden = !msg;
      f.error.textContent = msg || "";
      if (msg && !first) first = f.el;
    }
    if (first) first.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

/* --------------------------------------------------------------------- app */

const App = {
  menu: [],
  screen: null,
  form: null,
  activeName: null,

  async start() {
    if (!TOKEN) {
      fill($("#view"), h("div", { class: "welcome" }, h("h1", { text: "Open AU2 from its window" }),
        h("p", { text: "This page needs the link printed in the AU2 window (it contains a one-time key). " +
          "Start AU2 with the au2_gui launcher, or copy the link it prints." })));
      return;
    }
    $("#menu-search").addEventListener("input", () => this.drawMenu());
    $("#menu-search").addEventListener("keydown", (e) => {
      if (e.key === "Enter") { const b = $("#menu button"); if (b) b.click(); }
    });
    $("#reload-menu").addEventListener("click", () => this.loadMenu());
    $("#quit").addEventListener("click", () => this.quit());
    $("#console-toggle").addEventListener("click", () => Console.toggle());
    $("#console-clear").addEventListener("click", () => { $("#console-log").textContent = ""; });
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && this.form && !$("#modal-root").children.length) {
        e.preventDefault(); this.submit();
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#menu-search").focus(); }
    });
    window.addEventListener("beforeunload", (e) => { if (this.form && this.form.dirty) e.preventDefault(); });
    try {
      this.info = await api("info");
    } catch (e) { this.info = {}; }
    this.welcome();
    if (this.info.current_job) await this.resume(this.info.current_job);
    await this.loadMenu();
  },

  /** Reattaches to a job that was still running when the page was (re)loaded, e.g. one waiting for a prompt. */
  async resume(jobId) {
    try {
      const res = await runJob("job", { job: jobId, since: 0, wait: 0 }, "Resuming unfinished work…");
      if (res && res.fields) this.show(res);
    } catch (e) {
      await showError(e, "Unfinished work failed");
    }
  },

  welcome() {
    this.screen = null; this.form = null; this.activeName = null;
    const info = this.info || {};
    fill($("#view"), h("div", { class: "welcome" },
      h("h1", { text: "Auto-Umpire 2" }),
      h("p", { text: "Choose an action on the left. Search with Ctrl+K (⌘K on Mac). Submit a form with Ctrl+Enter." }),
      h("dl", {}, info.version ? [h("dt", { text: "Version" }), h("dd", { text: info.version })] : null,
        h("dt", { text: "Databases" }), h("dd", { text: info.database || "?" }))));
    this.drawMenu();
  },

  async loadMenu() {
    try {
      const res = await runJob("menu", {}, "Loading menu…");
      this.menu = res.items;
    } catch (e) {
      await showError(e, "Couldn't load the menu");
    }
    this.drawMenu();
  },

  drawMenu() {
    const q = $("#menu-search").value.trim();
    const groups = new Map();
    for (const item of this.menu) {
      if (!matches(item.name + " " + item.plugin, q)) continue;
      if (!groups.has(item.plugin)) groups.set(item.plugin, []);
      groups.get(item.plugin).push(item);
    }
    const order = [...groups.keys()].sort((a, b) => (a === "Core" ? -1 : b === "Core" ? 1 : a.localeCompare(b)));
    fill($("#menu"), ...(order.length ? order.map((g) => [h("h3", { text: g }),
      groups.get(g).map((item) => h("button", { type: "button", class: item.name === this.activeName ? "active" : "",
        text: item.name, onclick: () => this.open(item) }))]).flat(2)
      : [h("div", { class: "sidebar-empty", text: this.menu.length ? "No matching actions." : "No actions available." })]));
  },

  async leaveCurrent() {
    if (this.form && this.form.dirty && this.screen && this.screen.stage !== "result") {
      if (!(await confirmDialog("Discard the changes you've made to this form?", "Discard"))) return false;
    }
    if (this.screen) api("close", { flow: this.screen.flow }).catch(() => {});
    return true;
  },

  async open(item) {
    if (!(await this.leaveCurrent())) return;
    this.activeName = item.name;
    this.drawMenu();
    try {
      this.show(await runJob("open", { index: item.index, name: item.name }, `Opening ${item.name}…`));
    } catch (e) {
      await showError(e, `Couldn't open “${item.name}”`);
      this.welcome();
      if (e instanceof JobError || /out of date/.test(e.message)) await this.loadMenu();
    }
  },

  show(screen) {
    this.screen = screen;
    let form;
    try {
      form = new Form(screen.fields, { readOnly: screen.stage === "result" });
    } catch (e) {
      showError(e, "Can't display this screen");
      return;
    }
    this.form = form;
    const stepText = screen.steps > 1 && screen.stage !== "result" ? `Step ${screen.step + 1} of ${screen.steps}` : "";
    const actions = h("div", { class: "actions" });
    if (screen.stage === "result") {
      add(actions, 
        h("button", { type: "button", class: "primary", text: "Done", onclick: () => this.welcome() }),
        h("button", { type: "button", text: "Do this again", onclick: () => {
          const item = this.menu.find((m) => m.name === screen.title); if (item) this.open(item);
        } }));
    } else {
      add(actions, 
        screen.can_back ? h("button", { type: "button", text: "← Back", onclick: () => this.back() }) : null,
        h("button", { type: "button", text: "Cancel", onclick: async () => { if (await this.leaveCurrent()) this.welcome(); } }),
        h("span", { class: "spacer" }),
        h("span", { class: "shortcut", text: "Ctrl+Enter" }),
        h("button", { type: "button", class: "primary", text: screen.submit || "Submit", disabled: !!screen.empty,
          onclick: () => this.submit() }));
    }
    const fields = form.build();
    fill($("#view"), 
      h("div", { class: "view-head" }, h("h1", { text: screen.title }), stepText ? h("span", { class: "steps", text: stepText }) : null),
      screen.stage === "result" ? h("div", { class: "result-banner" }, h("strong", { text: "✓ Finished." }), "Any changes have been saved. Check the messages below.") : null,
      screen.empty ? h("div", { class: "field note" }, h("div", { class: "label-text muted", text: "There is nothing to choose here." })) : null,
      ...fields,
      screen.stage === "result" && !fields.length ? h("p", { class: "muted", text: "No further output." }) : null,
      actions);
    $("#main").scrollTop = 0;
    const firstInput = $("#view .field input:not([type=search]), #view .field select, #view .field textarea");
    if (firstInput && screen.stage !== "result") firstInput.focus({ preventScroll: true });
  },

  async submit() {
    if (!this.screen || this.screen.stage === "result" || document.body.classList.contains("busy")) return;
    const screen = this.screen;
    try {
      const res = await runJob("submit", { flow: screen.flow, values: this.form.values() }, `${screen.title}…`);
      if (res.errors) { this.form.showErrors(res.errors); return; }
      this.show(res);
      if (res.stage === "result") this.loadMenu();  // actions can enable/disable plugins
    } catch (e) {
      await showError(e, `“${screen.title}” failed`);
      if (e instanceof JobError) { this.welcome(); await this.loadMenu(); }
    }
  },

  async back() {
    try {
      this.show(await runJob("back", { flow: this.screen.flow }, "Going back…"));
    } catch (e) {
      await showError(e);
    }
  },

  async quit() {
    if (!(await this.leaveCurrent())) return;
    try {
      await api("quit");
      fill(document.body, h("div", { class: "welcome", style: "padding:40px" }, h("h1", { text: "AU2 has stopped." }),
        h("p", { text: "You can close this tab." })));
    } catch (e) {
      showError(e);
    }
  },
};

App.start();
