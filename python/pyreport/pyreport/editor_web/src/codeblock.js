// Code blocks: a CodeMirror 6 editor inside the ProseMirror document (after
// ProseMirror's "embedded code editor" example), with run controls and the
// outputs Python renders below the code.
//
// Python decides everything about running: this view only says "run block X"
// and shows the HTML, status and execution count Python sends back.

import { EditorView as CMView, keymap as cmKeymap, drawSelection, highlightActiveLine } from "@codemirror/view";
import { EditorState as CMState } from "@codemirror/state";
import { defaultKeymap, indentWithTab } from "@codemirror/commands";
import { syntaxHighlighting, defaultHighlightStyle, indentOnInput, bracketMatching, indentUnit } from "@codemirror/language";
import { autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap } from "@codemirror/autocomplete";
import { python } from "@codemirror/lang-python";
import { Selection, TextSelection } from "@tiptap/pm/state";
import { undo, redo } from "@tiptap/pm/history";
import katex from "katex";

const PYTHON = ["python", "py", "python3"];
export const outputs = new Map();   // block id -> {html, count, status, stale, running}
const views = new Map();            // block id -> Set of CodeBlockView
let ctx = null;                     // {send, request}

export function configure(context) { ctx = context; }

export function isPython(lang) { return PYTHON.includes(String(lang || "").toLowerCase()); }

export function setOutput(id, data) {
  if (data) outputs.set(id, data); else outputs.delete(id);
  for (const v of views.get(id) || []) v.drawOutput();
}

export function redrawCode() {
  for (const set of views.values()) for (const v of set) v.drawHead();
}

export function setAllOutputs(map) {
  outputs.clear();
  for (const [id, data] of Object.entries(map || {})) outputs.set(id, data);
  for (const set of views.values()) for (const v of set) v.drawOutput();
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// completions come from the kernel, through Python
function kernelCompletions(getId) {
  return async (context) => {
    const word = context.matchBefore(/[\w.]*$/);
    if (!context.explicit && (!word || word.from === word.to)) return null;
    const text = context.state.doc.sliceString(0, context.pos);
    const reply = await ctx.request({ type: "complete", block: getId(), text });
    if (!reply || !reply.items || !reply.items.length) return null;
    return {
      from: context.pos - (reply.prefix || "").length,
      options: reply.items.map(([label, kind]) => ({ label, type: kind === "function" ? "function" : kind === "module" ? "namespace" : "variable" })),
      validFor: /^\w*$/,
    };
  };
}

class CodeBlockView {
  constructor(node, view, getPos, editor) {
    this.node = node;
    this.view = view;
    this.getPos = getPos;
    this.editor = editor;
    this.updating = false;

    this.dom = el("div", "pr-code");
    this.head = el("div", "pr-code-head");
    this.head.contentEditable = "false";
    this.runButton = el("button", "pr-run", "▶");
    this.runButton.title = "Run (Ctrl+Enter); Shift+Enter runs and moves on";
    this.runButton.addEventListener("mousedown", (e) => { e.preventDefault(); this.run(false); });
    this.count = el("span", "pr-count");
    this.info = el("span", "pr-code-info");
    this.state = el("span", "pr-code-state");
    this.info.title = "Double-click to set the label";
    this.info.addEventListener("dblclick", (e) => { e.preventDefault(); if (ctx && ctx.askLabel) ctx.askLabel(this.getPos); });
    this.head.append(this.runButton, this.count, this.info, this.state);
    this.out = el("div", "pr-output");
    this.out.contentEditable = "false";
    this.out.addEventListener("mousedown", (e) => {
      const b = e.target.closest ? e.target.closest("[data-action]") : null;
      if (!b) return;
      e.preventDefault();
      ctx.send({ type: "output_action", block: this.node.attrs.id, action: b.getAttribute("data-action"),
                 index: Number(b.getAttribute("data-index")) });
    });

    const lang = isPython(node.attrs.language) ? [python()] : [];
    this.cm = new CMView({
      doc: node.textContent,
      extensions: [
        cmKeymap.of([...this.keys(), ...closeBracketsKeymap, ...completionKeymap, ...defaultKeymap, indentWithTab]),
        drawSelection(),
        highlightActiveLine(),
        syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
        indentOnInput(),
        indentUnit.of("    "),
        CMState.tabSize.of(4),
        bracketMatching(),
        closeBrackets(),
        ...lang,
        isPython(node.attrs.language) ? autocompletion({ override: [kernelCompletions(() => this.node.attrs.id)] }) : [],
        CMView.updateListener.of((u) => this.forward(u)),
      ],
    });
    this.dom.append(this.head, this.cm.dom, this.out);
    this.register(node.attrs.id);
    this.drawHead();
    this.drawOutput();
  }

  register(id) {
    if (this.id === id) return;
    if (this.id && views.get(this.id)) views.get(this.id).delete(this);
    this.id = id;
    if (!id) return;
    if (!views.has(id)) views.set(id, new Set());
    views.get(id).add(this);
  }

  run(advance) {
    if (!isPython(this.node.attrs.language)) return true;
    ctx.send({ type: "run", block: this.node.attrs.id, advance: !!advance });
    if (advance) this.leave(1);
    return true;
  }

  drawHead() {
    const a = this.node.attrs;
    const py = isPython(a.language);
    this.runButton.style.display = py ? "" : "none";
    const number = ctx && ctx.captionAt ? ctx.captionAt(this.getPos()) : null;
    this.info.textContent = (number ? number + "  ·  " : "") + (a.language || "text") + (a.id && !a.id.startsWith("_") ? "  " + a.id : "") +
      (a.show ? "  show=" + a.show : "") + (a.caption ? "  “" + a.caption + "”" : "");
  }

  drawOutput() {
    const o = outputs.get(this.node.attrs.id);
    this.count.textContent = o && o.count ? "[" + o.count + "]" : o && o.running ? "[*]" : "[ ]";
    this.state.textContent = !o ? "" : o.running ? "running…" : o.queued ? "queued" : o.stale ? "edited since run" : o.status === "error" ? "error" : o.status === "interrupted" ? "interrupted" : "";
    this.dom.classList.toggle("pr-running", !!(o && (o.running || o.queued)));
    this.dom.classList.toggle("pr-stale", !!(o && o.stale && !o.running));
    this.dom.classList.toggle("pr-failed", !!(o && o.status === "error" && !o.running));
    const html = o ? o.html || "" : "";
    if (this.out.dataset.html !== html) {
      this.out.dataset.html = html;
      this.out.innerHTML = html; // generated and escaped by Python
      for (const m of this.out.querySelectorAll(".pr-out-latex")) {
        try { katex.render(m.getAttribute("data-latex"), m, { displayMode: true, throwOnError: false }); } catch (e) { /* shown as text */ }
      }
    }
    this.out.style.display = html ? "" : "none";
  }

  // CodeMirror -> ProseMirror
  forward(update) {
    if (this.updating || !this.cm.hasFocus) return;
    let offset = this.getPos() + 1;
    const { main } = update.state.selection;
    const selFrom = offset + main.from, selTo = offset + main.to;
    const pmSel = this.view.state.selection;
    if (update.docChanged || pmSel.from !== selFrom || pmSel.to !== selTo) {
      const tr = this.view.state.tr;
      update.changes.iterChanges((fromA, toA, fromB, toB, text) => {
        if (text.length) tr.replaceWith(offset + fromA, offset + toA, this.view.state.schema.text(text.toString()));
        else tr.delete(offset + fromA, offset + toA);
        offset += (toB - fromB) - (toA - fromA);
      });
      tr.setSelection(TextSelection.create(tr.doc, selFrom, selTo));
      this.view.dispatch(tr);
    }
  }

  setSelection(anchor, head) {
    this.cm.focus();
    this.updating = true;
    this.cm.dispatch({ selection: { anchor, head } });
    this.updating = false;
  }

  keys() {
    const view = this.view;
    return [
      { key: "ArrowUp", run: () => this.maybeEscape("line", -1) },
      { key: "ArrowLeft", run: () => this.maybeEscape("char", -1) },
      { key: "ArrowDown", run: () => this.maybeEscape("line", 1) },
      { key: "ArrowRight", run: () => this.maybeEscape("char", 1) },
      { key: "Ctrl-Enter", run: () => this.run(false) },
      { key: "Shift-Enter", run: () => this.run(true) },
      { key: "Alt-Enter", run: () => this.addLine(1) },
      { key: "Alt-Shift-Enter", run: () => this.addLine(-1) },
      { key: "Mod-z", run: () => undo(view.state, view.dispatch) },
      { key: "Mod-y", run: () => redo(view.state, view.dispatch) },
      { key: "Shift-Mod-z", run: () => redo(view.state, view.dispatch) },
    ];
  }

  // a text line below / above this code block (Alt+Enter / Alt+Shift+Enter)
  addLine(dir) {
    const pos = this.getPos();
    const at = dir > 0 ? pos + this.node.nodeSize : pos;
    const tr = this.view.state.tr.insert(at, this.view.state.schema.nodes.paragraph.create());
    this.view.dispatch(tr.setSelection(TextSelection.create(tr.doc, at + 1)).scrollIntoView());
    this.view.focus();
    return true;
  }

  maybeEscape(unit, dir) {
    const { state } = this.cm;
    let { main } = state.selection;
    if (!main.empty) return false;
    if (unit === "line") main = state.doc.lineAt(main.head);
    if (dir < 0 ? main.from > 0 : main.to < state.doc.length) return false;
    return this.leave(dir);
  }

  leave(dir) {
    const target = this.getPos() + (dir < 0 ? 0 : this.node.nodeSize);
    const tr = this.view.state.tr;
    const $t = tr.doc.resolve(target);
    const neighbour = dir < 0 ? $t.nodeBefore : $t.nodeAfter;
    // land in text: if the neighbour is not a text paragraph or heading (another code block,
    // a figure, the end of the document), a new empty paragraph is made there to type in
    const isText = neighbour && neighbour.isTextblock && neighbour.type.name !== "codeBlock";
    let selection;
    if (isText) {
      selection = Selection.near($t, dir);
    } else {
      tr.insert(target, this.view.state.schema.nodes.paragraph.create());
      selection = TextSelection.create(tr.doc, target + 1);
    }
    this.view.dispatch(tr.setSelection(selection).scrollIntoView());
    this.view.focus();
    return true;
  }

  update(node) {
    if (node.type !== this.node.type) return false;
    const langChanged = isPython(node.attrs.language) !== isPython(this.node.attrs.language);
    if (langChanged) return false; // rebuild with the right language support
    this.node = node;
    this.register(node.attrs.id);
    this.drawHead();
    this.drawOutput();
    if (this.updating) return true;
    const newText = node.textContent, curText = this.cm.state.doc.toString();
    if (newText !== curText) {
      let start = 0, curEnd = curText.length, newEnd = newText.length;
      while (start < curEnd && curText.charCodeAt(start) === newText.charCodeAt(start)) ++start;
      while (curEnd > start && newEnd > start && curText.charCodeAt(curEnd - 1) === newText.charCodeAt(newEnd - 1)) { curEnd--; newEnd--; }
      this.updating = true;
      this.cm.dispatch({ changes: { from: start, to: curEnd, insert: newText.slice(start, newEnd) } });
      this.updating = false;
    }
    return true;
  }

  selectNode() { this.cm.focus(); }
  stopEvent(e) { return this.cm.dom.contains(e.target) || this.out.contains(e.target) || this.head.contains(e.target); }
  ignoreMutation() { return true; }
  destroy() { this.register(null); this.cm.destroy(); }
}

// moving into a code block from the text around it
function arrowHandler(dir) {
  return ({ editor }) => {
    const { state, view } = editor;
    if (!(state.selection.empty && view.endOfTextblock(dir))) return false;
    const side = dir === "left" || dir === "up" ? -1 : 1;
    const $head = state.selection.$head;
    if ($head.depth < 1) return false;
    const nextPos = Selection.near(state.doc.resolve(side > 0 ? $head.after() : $head.before()), side);
    if (nextPos.$head && nextPos.$head.parent.type.name === "codeBlock") {
      view.dispatch(state.tr.setSelection(nextPos));
      return true;
    }
    return false;
  };
}

export function codeBlockExtension(base, withAttrs) {
  return withAttrs(base, "codeBlock", ["language"]).extend({
    addNodeView() {
      return ({ node, getPos, editor }) => new CodeBlockView(node, editor.view, getPos, editor);
    },
    addKeyboardShortcuts() {
      return {
        ...(this.parent ? this.parent() : {}),
        ArrowLeft: arrowHandler("left"),
        ArrowRight: arrowHandler("right"),
        ArrowUp: arrowHandler("up"),
        ArrowDown: arrowHandler("down"),
      };
    },
  });
}
