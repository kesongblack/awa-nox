"use strict";
// Settings page, the folder picker, and the file viewer.

async function loadSettings() {
  state.settings = await api("/api/settings");
  return state.settings;
}

function openSettings() { state.settingsBack = state.tab === "settings" ? (state.settingsBack || "tracker") : state.tab; setTab("settings"); }

async function renderSettings(m) {
  m.append(el("button", { className: "ghost", textContent: "← Back", style: "margin-bottom:10px", onclick: () => setTab(state.settingsBack === "docs" ? "chat" : (state.settingsBack || "tracker")) }));
  let s;
  try { s = await loadSettings(); } catch (e) { m.append(el("div", { className: "err", textContent: e.message })); return; }

  // ----- folders -----
  const folders = el("div", { className: "topic", style: "padding:4px 0" });
  if (!s.folders.length) folders.append(el("div", { className: "meta", style: "padding:10px 14px", textContent: "No folders yet. Add one below to let the assistant open and change files there." }));
  for (const f of s.folders) {
    folders.append(el("div", { className: "frow" },
      el("div", { style: "flex:1;min-width:0" }, el("b", { textContent: "📁 " + f.label, style: "font-weight:600" }), el("div", { className: "meta", textContent: f.path, style: "word-break:break-all" })),
      el("button", { className: "mini del", textContent: "Remove", onclick: async () => {
        if (!confirm('Stop using "' + f.label + '"? Your files stay where they are.')) return;
        try { await api("/api/settings/folder/remove", { path: f.path }); render(); } catch (e) { alert(e.message); }
      } })));
  }
  const inp = el("input", { placeholder: "Folder path, e.g. C:\\Users\\you\\Documents\\Work", style: "flex:1;min-width:0" });
  const add = async p => {
    if (!p.trim()) return;
    try { await api("/api/settings/folder/add", { path: p.trim() }); render(); } catch (e) { alert(e.message); }
  };
  inp.onkeydown = e => { if (e.key === "Enter") add(inp.value); };
  const addRow = el("div", { className: "add", style: "border:0;padding:10px 0 0" }, inp, el("button", { className: "pri", textContent: "Add", onclick: () => add(inp.value) }));
  const sug = s.suggestions.length ? el("div", { style: "margin-top:8px" }, el("div", { className: "meta", textContent: "Quick add:" }),
    el("div", { style: "display:flex;gap:6px;flex-wrap:wrap;margin-top:6px" }, ...s.suggestions.map(p => el("button", { className: "mini", textContent: "+ " + p.replace(/^\/mnt\/c\/Users\//, ""), onclick: () => add(p) })))) : "";
  m.append(el("h3", { className: "sh", textContent: "Folders the assistant may use" }),
    el("div", { className: "meta", textContent: "The assistant can only open and change files inside these folders (and their subfolders). Nothing else on the laptop is reachable from the app. Supported files: .docx, .xlsx, .pptx, .md, .txt." }),
    folders, addRow, sug);

  // ----- saving -----
  const ask = el("input", { type: "checkbox", checked: s.ask_overwrite, style: "width:22px;height:22px;flex:none" });
  ask.onchange = async () => { try { await api("/api/settings/set", { ask_overwrite: ask.checked }); } catch (e) { alert(e.message); ask.checked = !ask.checked; } };
  m.append(el("h3", { className: "sh", textContent: "Saving changes to your files" }),
    el("label", { className: "topic", style: "display:flex;gap:12px;padding:12px 14px;align-items:flex-start;cursor:pointer" }, ask,
      el("div", {}, el("b", { textContent: "Ask before overwriting a file", style: "font-weight:600" }),
        el("div", { className: "meta", textContent: "When you accept a change you choose: overwrite the original, or save the change as a new copy beside it. If your request says “replace” or “overwrite”, the original is overwritten without asking. Either way the previous version is kept in a hidden .awa-versions folder next to the file." }))));

  // ----- Word -----
  const toggle = (checked, title, text, key, invert) => {
    const cb = el("input", { type: "checkbox", checked, style: "width:22px;height:22px;flex:none" });
    cb.onchange = async () => { try { await api("/api/settings/set", { [key]: invert ? (cb.checked ? "auto" : "xml") : cb.checked }); } catch (e) { alert(e.message); cb.checked = !cb.checked; } };
    return el("label", { className: "topic", style: "display:flex;gap:12px;padding:12px 14px;align-items:flex-start;cursor:pointer;margin-bottom:8px" }, cb,
      el("div", {}, el("b", { textContent: title, style: "font-weight:600" }), el("div", { className: "meta", textContent: text })));
  };
  m.append(el("h3", { className: "sh", textContent: "Word documents" }),
    s.word_available
      ? el("div", {}, toggle(s.docx_engine !== "xml", "Edit .docx files through Microsoft Word", "Word makes the changes itself, so formatting, tables, fields and page setup stay exactly as they are. Needs Word on this laptop; files open in Word must be closed first.", "docx_engine", true),
          toggle(s.track_changes, "Show my changes by default", "Pre-selected when you save a change to a Word, Excel or PowerPoint file: tracked changes in Word, highlighted cells with a was → now note in Excel, and a comment per changed slide in PowerPoint. You can still choose clean or marked each time you save.", "track_changes", false))
      : el("div", { className: "meta", textContent: "Microsoft Word wasn't found on this laptop, so Word files are edited directly in the file (formatting of changed paragraphs may be simplified)." }));

  // ----- about -----
  m.append(el("h3", { className: "sh", textContent: "About" }),
    el("div", { className: "topic", style: "padding:12px 14px" },
      el("div", { className: "meta", textContent: "Notes and chats are stored in " + s.data_dir }),
      el("div", { className: "meta", textContent: "Last nightly backup: " + (s.last_backup || "none yet") })));
}

// ---------- overwrite or copy? (asked every time unless the request says "replace") ----------
// Asks how to save a change. Returns { mode, mark, allow_formulas } or null if cancelled.
//   needMode: ask overwrite vs copy (skipped when the request said "replace", or the setting is off)
//   x: the file card (name, result.formula_cells)
const MARK_TEXT = {
  docx: ["Show my changes as tracked changes in Word", "Clean: just change the text"],
  xlsx: ["Highlight changed cells and add a note (was → now)", "Clean: just change the cells"],
  pptx: ["Add a comment on each changed slide (was → now)", "Clean: just change the text"],
};
function askSave(x, needMode) {
  return new Promise(resolve => {
    const ext = (x.name.match(/\.(\w+)$/) || [, ""])[1].toLowerCase();
    const marks = MARK_TEXT[ext];
    const fcells = (x.result && x.result.formula_cells) || [];
    const d = el("dialog", { className: "hist" });
    let mode = needMode ? null : "overwrite";
    let mark = !!(state.settings && state.settings.track_changes);
    let allow = false;
    const finish = v => { d.close(); d.remove(); resolve(v); };
    d.addEventListener("cancel", () => { d.remove(); resolve(null); });
    d.append(el("b", { textContent: "Save the change to “" + x.name + "”" }),
      el("div", { className: "meta", style: "margin:6px 0 12px", textContent: "The previous version is always kept in a hidden .awa-versions folder next to the file." }));
    const seg = (title, opts, current, onpick) => {
      const row = el("div", { style: "margin-bottom:12px" }, el("div", { className: "lbl", textContent: title, style: "margin-top:0" }));
      opts.forEach(([val, text]) => {
        const b = el("button", { className: "ghost", style: "width:100%;margin-bottom:6px;text-align:left", textContent: text });
        const paint = () => { b.style.borderColor = current() === val ? "var(--accent)" : ""; b.style.background = current() === val ? "var(--bg)" : ""; };
        b.onclick = () => { onpick(val); row.querySelectorAll("button").forEach(q => q._paint && q._paint()); };
        b._paint = paint; paint();
        row.append(b);
      });
      return row;
    };
    if (needMode) d.append(seg("Where to save", [["overwrite", "Overwrite the original"], ["copy", "Save as a new copy beside it"]], () => mode, v => { mode = v; go.disabled = false; }));
    if (marks) d.append(seg("Revision marks", [[true, marks[0]], [false, marks[1]]], () => mark, v => { mark = v; }));
    if (fcells.length) {
      const cb = el("input", { type: "checkbox", style: "width:22px;height:22px;flex:none", onchange: () => { allow = cb.checked; } });
      d.append(el("label", { style: "display:flex;gap:10px;align-items:flex-start;margin-bottom:12px" }, cb,
        el("div", { className: "meta", textContent: "Also overwrite " + fcells.length + " cell(s) that already contain a formula: " + fcells.slice(0, 6).join(", ") + (fcells.length > 6 ? "…" : "") })));
    }
    const go = el("button", { className: "pri", style: "width:100%;margin-bottom:6px", textContent: "Save", disabled: needMode, onclick: () => finish({ mode, mark, allow_formulas: allow }) });
    d.append(go, el("button", { className: "ghost", style: "width:100%", textContent: "Cancel", onclick: () => finish(null) }));
    document.body.append(d);
    d.showModal();
  });
}

// ---------- folder / file picker ----------
async function openPicker(onPick) {
  const dlg2 = el("dialog", { className: "hist" });
  const close = () => { dlg2.close(); dlg2.remove(); };
  dlg2.addEventListener("cancel", () => dlg2.remove());
  const crumb = el("div", { className: "meta", style: "word-break:break-all;margin:6px 0" });
  const list = el("div", {});
  async function go(path) {
    list.replaceChildren(el("div", { className: "empty", textContent: "Loading…" }));
    let d;
    try { d = await api("/api/files?path=" + encodeURIComponent(path || "")); } catch (e) { list.replaceChildren(el("div", { className: "err", textContent: e.message })); return; }
    crumb.textContent = d.path || "Your allowed folders";
    const rows = [];
    if (d.parent !== null) rows.push(el("div", { className: "hrow" }, el("div", { className: "hmain", onclick: () => go(d.parent) }, el("b", { textContent: "⬆ Up" }))));
    d.dirs.forEach(x => rows.push(el("div", { className: "hrow" }, el("div", { className: "hmain", onclick: () => go(x.path) }, el("b", { textContent: "📁 " + x.name })))));
    d.files.forEach(x => rows.push(el("div", { className: "hrow" }, el("div", { className: "hmain", onclick: () => { close(); onPick(x); } },
      el("b", { textContent: "📄 " + x.name }), el("div", { className: "meta", textContent: Math.max(1, Math.round(x.size / 1024)) + " KB · " + new Date(x.mtime * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }) })))));
    if (!d.path && !d.dirs.length) rows.push(el("div", { className: "empty", textContent: "No folders added yet." }), el("button", { className: "pri", textContent: "Open Settings to add one", onclick: () => { close(); openSettings(); } }));
    else if (!d.dirs.length && !d.files.length) rows.push(el("div", { className: "empty", textContent: "No supported files here (.docx, .xlsx, .pptx, .md, .txt)." }));
    if (d.others) rows.push(el("div", { className: "meta", style: "padding:8px 6px", textContent: d.others + " other file(s) hidden: type not supported yet." }));
    list.replaceChildren(...rows);
  }
  dlg2.append(el("b", { textContent: "Pick a file" }), crumb, list, el("div", { style: "margin-top:12px;text-align:right" }, el("button", { className: "ghost", textContent: "Cancel", onclick: close })));
  document.body.append(dlg2);
  dlg2.showModal();
  go("");
}

// ---------- file viewer (opened from a chat card or a task link) ----------
function isPathLike(s) { return /^\//.test(s) || /^[A-Za-z]:[\\/]/.test(s); }

function openFile(path, back) {
  state.docBack = back || "chat"; state.docOpen = { path }; state.docMode = null;
  setTab("docs");
}

async function renderFileView(m) {
  const { path } = state.docOpen;
  m.append(backBtn(leaveDoc, state.docBack === "tracker" ? "Tracker" : "Chat"));
  let f;
  try { f = await api("/api/file?path=" + encodeURIComponent(path)); }
  catch (e) { m.append(el("div", { className: "err", textContent: e.message })); return; }
  m.append(el("b", { textContent: f.name, style: "font-size:18px;word-break:break-word" }),
    el("div", { className: "meta", textContent: f.path, style: "word-break:break-all;margin:4px 0 10px" }),
    el("div", { className: "docbody", textContent: f.text || "(empty)" }),
    el("div", { className: "meta", textContent: "To change this file, ask in the chat: press + and choose “File from my folders”." }),
    el("a", { href: "/api/file/download?path=" + encodeURIComponent(f.path), className: "ghost dl", textContent: "⬇ Download a copy" }));
}
