// nbreport references for VS Code: live numbers for @fig:x / @tbl:x / @sec:x / @eq:x / @code:x in notebooks.
//
// The extension host reads the whole notebook, numbers it (numbering.js, the
// export's rules) and sends the numbers to the Markdown renderer (renderer.js),
// which shows "Figure 1" for @fig:setup.  It also completes labels after "@",
// marks references to labels that do not exist, and shows each cell's numbers
// in the cell's status bar.
//
// Citations [@key] / @key are numbered [1], [2] … and checked against the
// report's reference list, which Python reads (python -m nbreport references:
// the front matter's references:, or references.yaml / .bib next to the
// notebook).  The list is read again when the front matter or a reference
// file changes.
"use strict";

const vscode = require("vscode");
const cp = require("child_process");
const path = require("path");
const { computeNumbers, findRefs, findCitationSpans, refText, MEASUREMENT_MIME, SHEET_MIME, GRID_MIME, TABLE_MIME } =
  require("./numbering");
const REFERENCE_FILE = /(^|[\\/])references\.(ya?ml|json|bib)$|\.bib$/i;

const RENDERER_ID = "nbreport.references";
const NOTEBOOK_TYPE = "jupyter-notebook";
const decoder = new TextDecoder();

/** The cells as plain data for numbering.js. */
function cellsOf(notebook) {
  return notebook.getCells().map((cell) => ({
    kind: cell.kind === vscode.NotebookCellKind.Markup ? "markdown" : "code",
    source: cell.document.getText(),
    tags: (cell.metadata && (cell.metadata.tags || (cell.metadata.metadata || {}).tags)) || [],
    outputs: cell.outputs.map((output) => {
      const data = {};
      for (const item of output.items) {
        if (item.mime === MEASUREMENT_MIME || item.mime === SHEET_MIME || item.mime === GRID_MIME || item.mime === TABLE_MIME) {
          try {
            data[item.mime] = JSON.parse(decoder.decode(item.data));
          } catch (err) {
            data[item.mime] = {};
          }
        } else {
          data[item.mime] = true;
        }
      }
      return { data };
    }),
  }));
}

/** The front matter: the raw cell at the top that starts with "---" (as typed, maybe unsaved). */
function frontText(notebook) {
  for (const cell of notebook.getCells()) {
    const text = cell.document.getText();
    if (!text.trim()) continue;
    return cell.kind === vscode.NotebookCellKind.Code && cell.document.languageId === "raw" && text.trim().startsWith("---")
      ? text : "";
  }
  return "";
}

/**
 * Called by VS Code when a notebook opens: creates the renderer messaging channel, the diagnostics collection, the
 * reference-file watcher, the @ completion provider and the cell status bar provider, and subscribes to notebook
 * open/change/close/save events. Every change re-numbers the notebook (update), debounced by later().
 */
function activate(context) {
  const messaging = vscode.notebooks.createRendererMessaging(RENDERER_ID);
  const diagnostics = vscode.languages.createDiagnosticCollection("nbreport");
  const numbers = new Map();             // notebook uri -> computeNumbers() result
  const applied = new Map();             // notebook uri -> what the renderer last reported (for tests)
  const statusChanged = new vscode.EventEmitter();
  const timers = new Map();

  const refLists = new Map();            // notebook uri -> {front, byKey, list, warnings, files, error, loaded}

  /** True for Jupyter notebooks (every .ipynb is treated as a report). */
  const isReport = (nb) => nb && nb.notebookType === NOTEBOOK_TYPE;

  /** The caption words and chapter numbering of the report's template profile (read with the reference list). */
  const numberingOf = (notebook) => (refLists.get(notebook.uri.toString()) || {}).numbering || null;

  /** Read the reference list with Python (again if *force* or the front matter changed). */
  function loadReferences(notebook, force) {
    if (!isReport(notebook) || notebook.uri.scheme !== "file") return;
    const key = notebook.uri.toString();
    const front = frontText(notebook);
    const cur = refLists.get(key);
    if (cur && cur.running) { if (force || cur.front !== front) cur.again = true; return; }
    if (cur && !force && cur.front === front) return;
    const cfg = (section) => vscode.workspace.getConfiguration(section, notebook.uri);
    const python = cfg("nbreport").get("python") || cfg("python").get("defaultInterpreterPath") || "python";
    const entry = Object.assign({ byKey: {}, list: [], warnings: [], files: [] }, cur || {}, { front, running: true });
    refLists.set(key, entry);
    const nbPath = notebook.uri.fsPath;
    let child;
    try {
      child = cp.execFile(python, ["-m", "nbreport", "references", "--json", "--front-stdin", nbPath],
        { cwd: path.dirname(nbPath), timeout: 30000, windowsHide: true, maxBuffer: 16 * 1024 * 1024 },
        (err, stdout, stderr) => {
          entry.running = false;
          entry.loaded = true;
          if (err) {
            const lines = String(stderr || err.message).trim().split("\n");
            entry.error = "The reference list could not be read with " + python + ": " + lines[lines.length - 1];
          } else {
            try {
              const data = JSON.parse(stdout);
              entry.list = data.references || [];
              entry.byKey = {};
              for (const r of entry.list) entry.byKey[r.key] = r;
              entry.warnings = data.warnings || [];
              entry.files = data.files || [];
              entry.numbering = data.numbering || null;   // the template profile's caption words
              entry.error = null;
            } catch (e) {
              entry.error = "The reference list could not be read: " + e.message;
            }
          }
          if (entry.again) { entry.again = false; loadReferences(notebook, true); }
          if (refLists.get(key) === entry) update(notebook, true);
        });
      child.stdin.on("error", () => {});
      child.stdin.end(front);
    } catch (e) {
      entry.running = false;
      entry.error = "Python (" + python + ") could not be started: " + e.message;
    }
  }

  /**
   * Re-number a notebook and push the result everywhere: computeNumbers() on its cells; labels, citations
   * (numbered, checked against the reference list), the bibliography and the lists are sent to the renderer of
   * each editor showing it; warnings for references to labels that don't exist and citations not in the list;
   * problems with the reference list on the front matter; the status bar is refreshed.
   */
  function update(notebook, fromLoad) {
    if (!isReport(notebook)) return;
    if (!fromLoad) loadReferences(notebook, false);
    const result = computeNumbers(cellsOf(notebook), numberingOf(notebook));
    numbers.set(notebook.uri.toString(), result);
    const labels = {};
    for (const [label, info] of Object.entries(result.labels)) {
      labels[label] = { text: info.text, number: info.number, caption: info.caption };
    }
    const refs = refLists.get(notebook.uri.toString()) || { byKey: {}, list: [] };
    const known = !!(refs.loaded && !refs.error);
    const citations = {};
    const bibliography = [];
    for (const [ckey, n] of Object.entries(result.citations)) {
      const r = refs.byKey[ckey];
      citations[ckey] = { number: n, text: r ? r.text : "", author: r ? r.author || "" : "", known: !!r || !known };
      bibliography.push({ number: n, key: ckey, text: r ? r.text : ckey + " (not in the reference list)", known: !!r });
    }
    for (const editor of vscode.window.visibleNotebookEditors) {
      if (editor.notebook === notebook) {
        messaging.postMessage({ type: "numbers", labels, citations, bibliography, referencesKnown: known,
                                lists: result.lists }, editor);
      }
    }
    // labels used twice: the first one counts, as in the export
    const dupAt = new Map();
    for (const dup of result.duplicates || []) {
      const doc = notebook.cellAt(dup.cell).document;
      const at = doc.getText().indexOf(dup.label);
      const range = at < 0 ? new vscode.Range(0, 0, 0, 0)
        : new vscode.Range(doc.positionAt(at), doc.positionAt(at + dup.label.length));
      const d = new vscode.Diagnostic(range, "The label '" + dup.label + "' is already used in cell " + (dup.first + 1) +
        "; references go there, and the export leaves it off this cell", vscode.DiagnosticSeverity.Warning);
      d.source = "nbreport";
      if (!dupAt.has(dup.cell)) dupAt.set(dup.cell, []);
      dupAt.get(dup.cell).push(d);
    }
    // references to labels that do not exist
    for (const cell of notebook.getCells()) {
      if (cell.kind !== vscode.NotebookCellKind.Markup) {
        diagnostics.set(cell.document.uri, dupAt.get(cell.index) || []);
        continue;
      }
      const doc = cell.document;
      const found = (dupAt.get(cell.index) || []).slice();
      for (const ref of findRefs(doc.getText())) {
        if (result.labels[ref.label]) continue;
        const range = new vscode.Range(doc.positionAt(ref.start), doc.positionAt(ref.end));
        const d = new vscode.Diagnostic(range, "No numbered block is labelled '" + ref.label + "' in this notebook",
                                        vscode.DiagnosticSeverity.Warning);
        d.source = "nbreport";
        found.push(d);
      }
      if (known) {
        for (const c of findCitationSpans(doc.getText())) {
          c.keys.forEach((ckey, k) => {
            if (refs.byKey[ckey]) return;
            const [a, b] = c.ranges[k];
            const d = new vscode.Diagnostic(new vscode.Range(doc.positionAt(a), doc.positionAt(b)),
              "'" + ckey + "' is not in the reference list (references: in the front matter, or references.yaml / .bib " +
              "next to the notebook)", vscode.DiagnosticSeverity.Warning);
            d.source = "nbreport";
            found.push(d);
          });
        }
      }
      diagnostics.set(doc.uri, found);
    }
    // problems with the reference list itself: on the front matter (or the first cell)
    const first = notebook.getCells().find((c) => c.document.getText().trim());
    if (first && first.kind === vscode.NotebookCellKind.Code) {
      const problems = (refs.warnings || []).concat(refs.error ? [refs.error] : []).map((message) => {
        const d = new vscode.Diagnostic(new vscode.Range(0, 0, 0, 3), message, vscode.DiagnosticSeverity.Warning);
        d.source = "nbreport";
        return d;
      });
      diagnostics.set(first.document.uri, problems.concat(dupAt.get(first.index) || []));
    }
    statusChanged.fire();
  }

  /** A reference file changed: read the lists of the reports that use it (or sit next to it) again. */
  function referenceFileChanged(uri) {
    if (!REFERENCE_FILE.test(uri.fsPath)) return;
    for (const nb of vscode.workspace.notebookDocuments) {
      if (!isReport(nb) || nb.uri.scheme !== "file") continue;
      const entry = refLists.get(nb.uri.toString());
      const same = path.dirname(nb.uri.fsPath) === path.dirname(uri.fsPath);
      if (same || (entry && (entry.files || []).some((f) => path.resolve(f) === path.resolve(uri.fsPath)))) {
        loadReferences(nb, true);
      }
    }
  }
  const watcher = vscode.workspace.createFileSystemWatcher("**/*.{bib,yaml,yml,json}");

  /** Update a notebook 250 ms after the last change (typing doesn't re-number on every key). */
  function later(notebook) {
    if (!isReport(notebook)) return;
    const key = notebook.uri.toString();
    clearTimeout(timers.get(key));
    timers.set(key, setTimeout(() => update(notebook), 250));
  }

  context.subscriptions.push(
    diagnostics,
    statusChanged,
    watcher,
    watcher.onDidChange(referenceFileChanged),
    watcher.onDidCreate(referenceFileChanged),
    watcher.onDidDelete(referenceFileChanged),
    vscode.workspace.onDidSaveTextDocument((doc) => referenceFileChanged(doc.uri)),
    messaging.onDidReceiveMessage(({ editor, message }) => {
      if (!message) return;
      if (message.type === "ready") update(editor.notebook);       // a renderer started: send it the numbers
      else if (message.type === "applied") applied.set(editor.notebook.uri.toString(), message);
    }),
    vscode.workspace.onDidOpenNotebookDocument(update),
    vscode.workspace.onDidChangeNotebookDocument((e) => later(e.notebook)),
    vscode.workspace.onDidCloseNotebookDocument((nb) => {
      numbers.delete(nb.uri.toString());
      refLists.delete(nb.uri.toString());
      for (const cell of nb.getCells()) diagnostics.delete(cell.document.uri);
    }),
    vscode.window.onDidChangeVisibleNotebookEditors((editors) => editors.forEach((ed) => update(ed.notebook))),

    // "@" in a Markdown cell: the labels of this notebook with their numbers
    vscode.languages.registerCompletionItemProvider({ notebookType: NOTEBOOK_TYPE, language: "markdown" }, {
      provideCompletionItems(document, position) {
        const before = document.lineAt(position).text.slice(0, position.character);
        const m = /@([A-Za-z0-9_:.\-]*)$/.exec(before);
        if (!m) return undefined;
        const nb = vscode.workspace.notebookDocuments.find((n) => n.getCells().some((c) => c.document === document));
        const result = nb && (numbers.get(nb.uri.toString()) || computeNumbers(cellsOf(nb), numberingOf(nb)));
        if (!result) return undefined;
        const range = new vscode.Range(position.translate(0, -m[1].length), position);
        const items = Object.entries(result.labels).map(([label, info], k) => {
          const item = new vscode.CompletionItem(label, vscode.CompletionItemKind.Reference);
          item.detail = info.text;
          item.documentation = info.caption ? new vscode.MarkdownString(info.caption) : undefined;
          item.range = range;
          item.sortText = String(k).padStart(4, "0");
          return item;
        });
        const refs = refLists.get(nb.uri.toString());
        for (const r of (refs && refs.list) || []) {     // the reference list: citations
          const item = new vscode.CompletionItem(r.key, vscode.CompletionItemKind.Value);
          const n = result.citations[r.key];
          item.detail = (n ? "[" + n + "] " : "reference: ") + r.short;
          item.documentation = new vscode.MarkdownString().appendText(r.text);
          item.range = range;
          item.sortText = "z" + r.key;
          items.push(item);
        }
        return items;
      },
    }, "@"),

    // the cell's own numbers under it: "Figure 2 · fig:gain"
    vscode.notebooks.registerNotebookCellStatusBarItemProvider(NOTEBOOK_TYPE, {
      onDidChangeCellStatusBarItems: statusChanged.event,
      provideCellStatusBarItems(cell) {
        const result = numbers.get(cell.notebook.uri.toString());
        const labels = result && result.cells[cell.index];
        if (!labels || !labels.length) return [];
        return labels.map((label) => {
          const info = result.labels[label];
          const item = new vscode.NotebookCellStatusBarItem(info.text + " · " + label,
                                                            vscode.NotebookCellStatusBarAlignment.Left);
          item.tooltip = info.caption ? info.text + ": " + info.caption : info.text;
          return item;
        });
      },
    }),
  );
  vscode.workspace.notebookDocuments.forEach(update);

  // for the tests (test/suite.js)
  return {
    numbersFor: (uri) => numbers.get(uri.toString()),
    referencesFor: (uri) => refLists.get(uri.toString()),
    appliedFor: (uri) => applied.get(uri.toString()),
    refText,
  };
}

/** Called by VS Code when the extension stops; nothing to clean up (subscriptions are disposed by VS Code). */
function deactivate() {}

module.exports = { activate, deactivate };
