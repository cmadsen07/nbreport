// Integration test, run inside a real VS Code (see nbreport/tests/test_vscode_extension.py):
//   Code.exe --extensionDevelopmentPath=<this extension> --extensionTestsPath=<this file> <workspace>
// The workspace holds report.ipynb (made by the Python test).  Results go to
// the JSON file named by NBREPORT_TEST_RESULT; a failed check rejects run().
"use strict";

const fs = require("fs");
const path = require("path");
const vscode = require("vscode");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function until(what, fn, timeout = 30000) {
  const end = Date.now() + timeout;
  let last;
  while (Date.now() < end) {
    try {
      last = await fn();
      if (last) return last;
    } catch (err) {
      last = err;
    }
    await sleep(200);
  }
  throw new Error("timed out waiting for " + what + " (last: " + JSON.stringify(last && last.message || last) + ")");
}

async function run() {
  const results = { checks: [], ok: false };
  const check = (name, cond, detail) => {
    results.checks.push({ name, ok: !!cond, detail });
    if (!cond) throw new Error("check failed: " + name + " " + JSON.stringify(detail));
  };
  try {
    const folder = vscode.workspace.workspaceFolders[0].uri;
    const uri = vscode.Uri.joinPath(folder, "report.ipynb");
    const ext = vscode.extensions.getExtension("nbreport.nbreport-references");
    check("extension found", !!ext);
    const nb = await vscode.workspace.openNotebookDocument(uri);
    await vscode.window.showNotebookDocument(nb);
    const api = await ext.activate();

    // 1. numbers computed for the whole notebook
    const numbers = await until("numbers", () => api.numbersFor(uri));
    const text = (label) => numbers.labels[label] && numbers.labels[label].text;
    check("section number", text("sec:intro") === "Section 1", numbers.labels);
    check("figure from a picture paragraph", text("fig:setup") === "Figure 1", numbers.labels);
    check("figure from a code cell", text("fig:gain") === "Figure 2", numbers.labels);
    check("measurement table", text("tbl:results") === "Table 1", numbers.labels);

    // 2. the renderer drew the references and the caption with those numbers
    const applied = await until("the renderer to show the numbers", () => {
      const a = api.appliedFor(uri);
      return a && a.refs.includes("Figure 1") && a.refs.includes("Table 1") ? a : null;
    });
    results.applied = applied;
    check("references drawn as numbers", ["Figure 1", "Figure 2", "Table 1", "Section 1"].every((t) => applied.refs.includes(t)), applied);
    check("unknown label stays as written", applied.refs.includes("@fig:missing"), applied);
    check("numbered caption under the picture", applied.captions.includes("Figure 1: "), applied);

    // 3. completion after "@" lists the labels with their numbers
    const md = nb.getCells().find((c) => c.kind === vscode.NotebookCellKind.Markup && c.document.getText().includes("See @"));
    const at = md.document.getText().indexOf("@") + 1;
    const list = await vscode.commands.executeCommand("vscode.executeCompletionItemProvider", md.document.uri,
                                                      md.document.positionAt(at), "@");
    const items = (list.items || []).map((i) => [typeof i.label === "string" ? i.label : i.label.label, i.detail]);
    results.completions = items;
    check("completion lists labels", items.some(([l, d]) => l === "fig:gain" && d === "Figure 2"), items);

    // 4. a reference to a missing label is marked in the cell
    const diags = await until("the warning", () => {
      const d = vscode.languages.getDiagnostics(md.document.uri);
      return d.length ? d : null;
    });
    check("missing label warned", diags.some((d) => d.message.includes("fig:missing")), diags.map((d) => d.message));

    // 5. inserting a figure above renumbers everything, live
    const cell = new vscode.NotebookCellData(vscode.NotebookCellKind.Markup,
                                             "![A new first figure.](images/new.png){#fig:first}", "markdown");
    const edit = new vscode.WorkspaceEdit();
    edit.set(uri, [vscode.NotebookEdit.insertCells(1, [cell])]);
    await vscode.workspace.applyEdit(edit);
    const after = await until("renumbering", () => {
      const n = api.numbersFor(uri);
      return n && n.labels["fig:first"] && n.labels["fig:setup"].text === "Figure 2" ? n : null;
    });
    check("numbers follow the edit", after.labels["fig:gain"].text === "Figure 3", after.labels);
    const applied2 = await until("the renderer to update", () => {
      const a = api.appliedFor(uri);
      return a && a.refs.includes("Figure 3") && !a.refs.includes("Table 2") ? a : null;
    });
    check("drawn references updated", applied2.refs.includes("Figure 2") && applied2.refs.includes("Figure 3"), applied2);
    results.applied_after_edit = applied2;
    results.ok = true;
  } catch (err) {
    results.error = String(err && err.stack || err);
    throw err;
  } finally {
    const out = process.env.NBREPORT_TEST_RESULT;
    if (out) fs.writeFileSync(out, JSON.stringify(results, null, 2));
  }
}

module.exports = { run };
