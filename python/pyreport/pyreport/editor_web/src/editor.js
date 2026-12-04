// PyReport document canvas: TipTap (ProseMirror) inside QtWebEngine.
//
// Python owns everything except editing: it sends the schema attributes and
// the document JSON, renders anything rich, and stores the document.  This
// file sets up the editor, renders simple node views and forwards events
// over the bridge (bridge API v1, SPEC §5.4).
//
// Python -> JS  {type: "init", schema, doc}        create the editor
//               {type: "load", doc}                replace the document (new history)
//               {type: "replace", doc}             replace the document as one undo step
//               {type: "insert", node}             insert a node at the selection
//               {type: "command", name, args}      undo, redo, bold, heading, ... (see COMMANDS)
//               {type: "scroll_to", index}         scroll a top-level block into view
//               {type: "get_doc", req}             reply with {type: "doc", req, doc}
//               {type: "outputs", map}             all code outputs {block id: {html, count, status, stale, running}}
//               {type: "output", id, data}         one block's output (data null: none)
//               {type: "fields", values}           field values {key: {text, state}} (key: expr \0 format)
//               {type: "reply", req, ...}          answer to a request (completions)
//               {type: "structure", data}          numbering, toc, citations, labels (model/structure.py)
//               {type: "asset_versions", map}      picture id -> version (annotations changed: reload)
//               {type: "sheet_renders", map, replace}   sheet figures {block id: {html, warnings, title, chart, error}}
// JS -> Python  {type: "ready"}                    bridge connected
//               {type: "loaded"}                   editor created / document loaded
//               {type: "changed", doc}             the document changed (debounced)
//               {type: "selection", block}         index of the top-level block with the cursor
//               {type: "paste_image", mime, name, data}   base64 picture pasted or dropped
//               {type: "run", block, advance}      run a code block (the document is sent first)
//               {type: "complete", req, block, text}   completions for the code before the cursor
//               {type: "selection", block, target} target: the labelable block {type, id} or null
//               {type: "edit_block", pos, kind, attrs}  double-click on a picture or grid
//               {type: "request", what}            the user asked for something Python provides
//                                                  ("picture", "sheet", ...)
//               {type: "error", message}

import { Editor, Node, Extension, mergeAttributes, InputRule } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { Table, TableRow, TableCell, TableHeader } from "@tiptap/extension-table";
import TaskList from "@tiptap/extension-task-list";
import TaskItem from "@tiptap/extension-task-item";
import Image from "@tiptap/extension-image";
import Heading from "@tiptap/extension-heading";
import { BulletList, OrderedList } from "@tiptap/extension-list";
import CodeBlock from "@tiptap/extension-code-block";
import Code from "@tiptap/extension-code";
import { Placeholder } from "@tiptap/extensions";
import Suggestion from "@tiptap/suggestion";
import { Plugin, PluginKey, NodeSelection, TextSelection } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import katex from "katex";
import { codeBlockExtension, configure as configureCode, setOutput, setAllOutputs, redrawCode } from "./codeblock.js";

const ASSET_URL = "pyreport-asset://doc/";
let SCHEMA = {};          // node type -> {attr: default}, from Python
let bridge = null;        // QWebChannel object
let editor = null;
let changeTimer = null;
let suppressChange = false;

// ------------------------------------------------------------------ bridge

function send(msg) {
  if (bridge) bridge.receive(JSON.stringify(msg));
}

const replies = new Map();
let nextReq = 1;

// a request Python answers with {type: "reply", req, ...}
function request(msg) {
  const req = "r" + nextReq++;
  return new Promise((resolve) => {
    replies.set(req, resolve);
    send({ ...msg, req });
    setTimeout(() => { if (replies.delete(req)) resolve(null); }, 5000);
  });
}

function reportError(err) {
  send({ type: "error", message: String((err && err.stack) || err) });
}
window.addEventListener("error", (e) => reportError(e.error || e.message));
window.addEventListener("unhandledrejection", (e) => reportError(e.reason));

// ------------------------------------------------------------------ attributes

// Our attributes are kept in the JSON and travel through copy/paste as
// data-pr-<name> attributes holding JSON.
function prAttr(name, def) {
  return {
    default: def,
    parseHTML: (el) => {
      const v = el.getAttribute("data-pr-" + name);
      if (v === null) return def;
      try { return JSON.parse(v); } catch (e) { return def; }
    },
    renderHTML: (attrs) => {
      const v = attrs[name];
      if (v === def || v === null || v === undefined) return {};
      return { ["data-pr-" + name]: JSON.stringify(v) };
    },
  };
}

function ourAttrs(type, skip = []) {
  const out = {};
  for (const [k, d] of Object.entries(SCHEMA[type] || {})) {
    if (!skip.includes(k)) out[k] = prAttr(k, d);
  }
  return out;
}

// add our attributes to a TipTap extension, keeping the ones it needs itself
function withAttrs(ext, type, own = []) {
  return ext.extend({
    addAttributes() {
      const base = (this.parent && this.parent()) || {};
      return { ...base, ...ourAttrs(type, own) };
    },
  });
}

// ------------------------------------------------------------------ helpers

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

const ASSET_VERSIONS = {};   // picture id -> version of its annotations (a changed version reloads it)

function assetUrl(src) {
  if (!src || !src.startsWith("asset:")) return src;
  const id = src.slice(6);
  return ASSET_URL + encodeURIComponent(id) + (ASSET_VERSIONS[id] ? "?v=" + ASSET_VERSIONS[id] : "");
}

function renderMath(target, latex, display) {
  try {
    katex.render(latex || "\\;", target, { displayMode: display, throwOnError: false, output: "html" });
  } catch (e) {
    target.textContent = latex;
  }
}

// a small floating text box for editing atom attributes (math source, field expression, ...)
function editText(anchor, value, multiline, onDone) {
  const box = el(multiline ? "textarea" : "input", "pr-edit");
  box.value = value;
  if (!multiline) box.type = "text";
  const r = anchor.getBoundingClientRect();
  box.style.left = window.scrollX + r.left + "px";
  box.style.top = window.scrollY + r.bottom + 4 + "px";
  if (multiline) box.rows = Math.max(3, value.split("\n").length + 1);
  document.body.appendChild(box);
  box.focus();
  box.select();
  let done = false;
  const finish = (ok) => {
    if (done) return;
    done = true;
    box.remove();
    onDone(ok ? box.value : null);
    editor.commands.focus();
  };
  box.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); finish(false); }
    else if (e.key === "Enter" && (!multiline || e.ctrlKey)) { e.preventDefault(); finish(true); }
  });
  const opened = Date.now();
  box.addEventListener("blur", () => {
    // focus moving away right as the box opens (the editor refocusing) must not close it
    if (Date.now() - opened < 400) { setTimeout(() => box.isConnected && box.focus(), 0); return; }
    finish(true);
  });
}

// "gain:.1f" -> {expr: "gain", format: ".1f"}; the format starts at the first ':' outside brackets and strings
function splitField(text) {
  let depth = 0, quote = null;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) { if (c === "\\") i++; else if (c === quote) quote = null; continue; }
    if (c === "'" || c === '"') quote = c;
    else if ("([{".includes(c)) depth++;
    else if (")]}".includes(c)) depth--;
    else if (c === ":" && depth === 0 && text[i + 1] !== "=") return { expr: text.slice(0, i), format: text.slice(i + 1) };
  }
  return { expr: text, format: null };
}

// ask for a value at the cursor (a floating text box), then call back with it
function askAtCursor(value, onDone) {
  const { view } = editor;
  const c = view.coordsAtPos(view.state.selection.from);
  const anchor = el("span");
  anchor.style.cssText = "position:absolute;left:" + (window.scrollX + c.left) + "px;top:" +
    (window.scrollY + c.top) + "px;width:1px;height:" + (c.bottom - c.top) + "px";
  document.body.appendChild(anchor);
  editText(anchor, value, false, (v) => { anchor.remove(); onDone(v); });
}

function insertFieldAtCursor() {
  askAtCursor("", (v) => {
    if (v === null || !v.trim()) return;
    editor.chain().focus().insertContent({ type: "field", attrs: splitField(v.trim()) }).run();
  });
}

function updateAttrs(getPos, attrs) {
  const pos = typeof getPos === "function" ? getPos() : null;
  if (pos === null || pos === undefined) return;
  const { state, view } = editor;
  const node = state.doc.nodeAt(pos);
  if (!node) return;
  view.dispatch(state.tr.setNodeMarkup(pos, undefined, { ...node.attrs, ...attrs }));
}

// ------------------------------------------------------------------ inline atoms

let STRUCT = null;                   // the latest structure from Python
const structureViews = new Set();    // views whose look depends on it: {draw}
const CAPTIONABLE = ["codeBlock", "mathBlock", "figure", "gridFigure", "sheetFigure", "tableFigure", "measurementTable"];
const LABELABLE = ["heading", ...CAPTIONABLE];

// the caption prefix ("Figure 3") of the captionable block at pos: Python sends them in document order
function captionAt(pos) {
  if (!STRUCT || !editor || typeof pos !== "number") return null;
  let k = 0, found = null;
  editor.state.doc.descendants((n, p) => {
    if (found !== null || p > pos) return false;
    if (CAPTIONABLE.includes(n.type.name)) {
      if (p === pos) found = k;
      k++;
    }
    return true;
  });
  return found === null ? null : (STRUCT.ordinal || [])[found] || null;
}

function labelTarget(state) {
  const sel = state.selection;
  if (sel.node && LABELABLE.includes(sel.node.type.name)) return { pos: sel.from, node: sel.node };
  const $from = sel.$from;
  for (let d = $from.depth; d >= 1; d--) {
    const n = $from.node(d);
    if (LABELABLE.includes(n.type.name)) return { pos: $from.before(d), node: n };
  }
  return null;
}

function askLabel(getPos) {
  const pos = typeof getPos === "function" ? getPos() : null;
  if (pos === null || pos === undefined) return;
  editor.view.dispatch(editor.state.tr.setSelection(NodeSelection.create(editor.state.doc, pos)));
  send({ type: "request", what: "label" });
}

function refreshStructure() {
  for (const v of structureViews) v.draw();
  redrawCode();
  if (editor) editor.view.dispatch(editor.state.tr.setMeta("pr-refresh", true).setMeta("addToHistory", false));
}

const FIELD_VALUES = new Map();      // expr \0 format -> {text, state}
const fieldViews = new Set();        // {dom, node, draw}

function fieldKey(attrs) {
  return attrs.expr + "\u0000" + (attrs.format === null || attrs.format === undefined ? "\u0001" : attrs.format);
}

function inlineAtom(name, render, edit) {
  return Node.create({
    name,
    group: "inline",
    inline: true,
    atom: true,
    selectable: true,
    addAttributes() { return ourAttrs(name); },
    parseHTML() { return [{ tag: `span[data-type="${name}"]` }]; },
    renderHTML({ HTMLAttributes }) { return ["span", mergeAttributes({ "data-type": name }, HTMLAttributes)]; },
    addNodeView() {
      return ({ node, getPos }) => {
        const dom = el("span", "pr-chip pr-" + name);
        dom.contentEditable = "false";
        const entry = { dom, node, draw: () => render(dom, entry.node) };
        render(dom, node);
        if (name === "field") fieldViews.add(entry);
        structureViews.add(entry);
        if (edit) dom.addEventListener("dblclick", (e) => { e.preventDefault(); edit(dom, entry.node, getPos); });
        return {
          dom,
          update(n) {
            if (n.type.name !== name) return false;
            entry.node = n;
            render(dom, n);
            return true;
          },
          destroy() { fieldViews.delete(entry); structureViews.delete(entry); },
        };
      };
    },
  });
}

const MathInline = inlineAtom("mathInline",
  (dom, node) => { dom.title = node.attrs.latex; renderMath(dom, node.attrs.latex, false); },
  (dom, node, getPos) => editText(dom, node.attrs.latex, false, (v) => {
    if (v !== null && v.trim()) updateAttrs(getPos, { latex: v.trim() });
  }),
).extend({
  addInputRules() {
    // $x$ typed in text becomes inline math (not "$5 and $10": no space after the opening $)
    return [new InputRule({
      find: /(?:^|[^$\\])\$([^\s$](?:[^$]*[^\s$\\])?)\$$/,
      handler: ({ state, range, match }) => {
        const start = range.from + (match[0].startsWith("$") ? 0 : 1);
        state.tr.replaceWith(start, range.to, this.type.create({ latex: match[1] }));
      },
    })];
  },
});

const Field = inlineAtom("field",
  (dom, node) => {
    const a = node.attrs;
    const source = "{=" + a.expr + (a.format !== null ? ":" + a.format : "") + "}";
    const v = FIELD_VALUES.get(fieldKey(a));
    dom.textContent = v && v.state !== "error" && v.text !== "" ? v.text : source;
    dom.classList.toggle("pr-field-value", !!(v && v.state === "ok"));
    dom.classList.toggle("pr-field-stale", !!(v && v.state === "stale"));
    dom.classList.toggle("pr-field-error", !!(v && v.state === "error"));
    dom.title = source + (v && v.state === "error" ? "\n" + (v.error || "error") : v && v.state === "stale" ? "\n(code changed since this value was computed)" : "");
  },
  (dom, node, getPos) => editText(dom, node.attrs.expr + (node.attrs.format !== null ? ":" + node.attrs.format : ""), false, (v) => {
    if (v === null || !v.trim()) return;
    updateAttrs(getPos, splitField(v.trim()));
  }),
);

const FieldWithInput = Field.extend({
  addInputRules() {
    return [new InputRule({
      find: /(?:^|[^\\])\{=([^{}\n]+)\}$/,
      handler: ({ state, range, match }) => {
        const start = range.from + (match[0].startsWith("{") ? 0 : 1);
        state.tr.replaceWith(start, range.to, this.type.create(splitField(match[1].trim())));
      },
    })];
  },
});

const Citation = inlineAtom("citation",
  (dom, node) => {
    const items = node.attrs.items || [];
    const nums = (STRUCT && STRUCT.citations) || {};
    const one = (it) => "[" + (nums[it.key] || it.key) + (it.locator ? ", " + it.locator : "") + "]";
    if (node.attrs.inText && items.length) {
      const who = STRUCT && STRUCT.authors ? STRUCT.authors[items[0].key] : "";
      dom.textContent = (who ? who + " " : "") + one(items[0]);
    } else {
      dom.textContent = items.map(one).join(", ");
    }
    const missing = STRUCT && items.some((it) => !(STRUCT.authors || {}).hasOwnProperty(it.key));
    dom.classList.toggle("pr-broken", !!missing);
    dom.title = items.map((it) => it.key + (it.locator ? ", " + it.locator : "")).join("; ") + (missing ? "\n(not in the reference list)" : "");
  },
  (dom, node, getPos) => editText(dom, (node.attrs.items || []).map((it) => it.key + (it.locator ? ", " + it.locator : "")).join("; "), false, (v) => {
    if (v === null || !v.trim()) return;
    const items = v.split(";").map((s) => s.trim()).filter(Boolean).map((s) => {
      const [key, ...loc] = s.replace(/^@/, "").split(",");
      return { key: key.trim(), locator: loc.join(",").trim() || null };
    });
    updateAttrs(getPos, { items, inText: node.attrs.inText && items.length === 1 && !items[0].locator });
  }),
);

const CrossRef = inlineAtom("crossRef",
  (dom, node) => {
    const a = node.attrs;
    const text = STRUCT ? (STRUCT.numbering || {})[a.target] : null;
    const num = STRUCT ? (STRUCT.numbers || {})[a.target] : null;
    dom.textContent = !text ? "@" + a.target : a.form === "number" ? num : a.form === "page" ? "page of " + text : text;
    dom.classList.toggle("pr-broken", !!STRUCT && !text);
    dom.title = "@" + a.target + (a.form !== "default" ? "[" + a.form + "]" : "") + (STRUCT && !text ? "\n(no such label)" : "");
  },
  (dom, node, getPos) => editText(dom, node.attrs.target, false, (v) => {
    if (v && v.trim()) updateAttrs(getPos, { target: v.trim().replace(/^@/, "") });
  }),
);

// ------------------------------------------------------------------ blocks

const Caption = Node.create({
  name: "caption",
  content: "inline*",
  parseHTML() { return [{ tag: "figcaption" }]; },
  renderHTML() { return ["figcaption", { class: "pr-caption" }, 0]; },
});

function atomBlock(name, render, edit) {
  return Node.create({
    name,
    group: "block",
    atom: true,
    selectable: true,
    draggable: true,
    addAttributes() { return ourAttrs(name); },
    parseHTML() { return [{ tag: `div[data-type="${name}"]` }]; },
    renderHTML({ HTMLAttributes }) { return ["div", mergeAttributes({ "data-type": name }, HTMLAttributes)]; },
    addNodeView() {
      return ({ node, getPos }) => {
        const dom = el("div", "pr-block pr-" + name);
        dom.contentEditable = "false";
        let current = node;
        const entry = { draw: () => { dom.innerHTML = ""; render(dom, current, getPos); } };
        render(dom, node, getPos);
        structureViews.add(entry);
        if (edit) dom.addEventListener("dblclick", (e) => { e.preventDefault(); edit(dom, current, getPos); });
        return {
          dom,
          update(n) {
            if (n.type.name !== name) return false;
            current = n;
            entry.draw();
            return true;
          },
          destroy() { structureViews.delete(entry); },
        };
      };
    },
  });
}

function labelTag(dom, id, getPos) {
  if (id && !id.startsWith("_")) {
    const tag = el("span", "pr-label", id);
    tag.title = "Double-click to change the label";
    if (getPos) tag.addEventListener("dblclick", (e) => { e.preventDefault(); e.stopPropagation(); askLabel(getPos); });
    dom.appendChild(tag);
  }
}

const MathBlock = atomBlock("mathBlock",
  (dom, node, getPos) => {
    const body = el("div", "pr-math");
    renderMath(body, node.attrs.latex, true);
    dom.appendChild(body);
    const number = captionAt(getPos && getPos());
    if (number) {
      const tag = el("span", "pr-eqno", number);
      tag.title = node.attrs.id || "";
      dom.appendChild(tag);
    } else {
      labelTag(dom, node.attrs.id, getPos);
    }
  },
  (dom, node, getPos) => editText(dom, node.attrs.latex, true, (v) => {
    if (v !== null) updateAttrs(getPos, { latex: v.replace(/\$\$/g, "$ $") });
  }),
);

const Toc = atomBlock("toc", (dom) => {
  dom.appendChild(el("div", "pr-tag", "Contents"));
  const entries = (STRUCT && STRUCT.toc) || [];
  if (!entries.length) dom.appendChild(el("div", "pr-placeholder", "Table of contents (no headings yet)"));
  for (const t of entries) {
    const row = el("div", "pr-toc-entry pr-toc-" + t.level);
    row.append(el("span", "pr-toc-n", t.number), document.createTextNode(" " + t.text));
    row.addEventListener("click", () => send({ type: "request", what: "goto:" + t.index }));
    dom.appendChild(row);
  }
});
const Bibliography = atomBlock("bibliography", (dom) => {
  dom.appendChild(el("div", "pr-tag", "References"));
  const entries = (STRUCT && STRUCT.bibliography) || [];
  if (!entries.length) dom.appendChild(el("div", "pr-placeholder", "Bibliography (nothing cited yet)"));
  for (const b of entries) {
    const row = el("div", "pr-bib-entry" + (b.known ? "" : " pr-bib-missing"));
    row.append(el("span", "pr-bib-n", "[" + b.number + "]"), document.createTextNode(" " + b.text));
    dom.appendChild(row);
  }
});
const PageBreak = atomBlock("pageBreak", (dom) => dom.appendChild(el("div", "pr-pagebreak", "Page break")));

// figure-like blocks: a non-editable body and an editable caption
function captioned(name, content, renderBody) {
  return Node.create({
    name,
    group: "block",
    content,
    draggable: true,
    isolating: true,
    addAttributes() { return ourAttrs(name); },
    parseHTML() { return [{ tag: `figure[data-type="${name}"]` }]; },
    renderHTML({ HTMLAttributes }) { return ["figure", mergeAttributes({ "data-type": name }, HTMLAttributes), 0]; },
    addNodeView() {
      return ({ node, getPos }) => {
        const dom = el("figure", "pr-figure pr-" + name);
        const body = el("div", "pr-figure-body");
        body.contentEditable = "false";
        const contentDOM = el("div", "pr-figure-content");
        dom.append(body, contentDOM);
        let current = node;
        body.addEventListener("dblclick", (e) => {
          if (e.target.classList && e.target.classList.contains("pr-label")) return;
          e.preventDefault();
          send({ type: "edit_block", pos: getPos(), kind: name, attrs: current.attrs });
        });
        body.title = name === "figure" ? "Double-click to annotate" : name === "gridFigure" ? "Double-click to edit the grid" : "";
        const draw = () => {
          body.innerHTML = "";
          renderBody(body, current);
          labelTag(body, current.attrs.id, getPos);
          const prefix = captionAt(getPos());
          dom.style.setProperty("--pr-prefix", prefix ? JSON.stringify(prefix + ": ") : "none");
          dom.classList.toggle("pr-numbered", !!prefix);
        };
        const entry = { draw };
        structureViews.add(entry);
        draw();
        return {
          dom,
          contentDOM,
          update(n) {
            if (n.type.name !== name) return false;
            current = n;
            draw();
            return true;
          },
          ignoreMutation(m) { return !contentDOM.contains(m.target); },
          destroy() { structureViews.delete(entry); },
        };
      };
    },
  });
}

const Figure = captioned("figure", "caption", (body, n) => {
  const img = el("img", "pr-img");
  img.src = assetUrl(n.attrs.src);
  img.alt = n.attrs.alt || "";
  if (n.attrs.width) img.style.width = /^\d+(\.\d+)?%$/.test(n.attrs.width) ? n.attrs.width : "";
  body.appendChild(img);
});

const GridFigure = captioned("gridFigure", "caption", (body, n) => {
  const grid = el("div", "pr-grid");
  grid.style.gridTemplateColumns = `repeat(${n.attrs.cols || 2}, 1fr)`;
  (n.attrs.images || []).forEach((im, i) => {
    const cell = el("div", "pr-grid-cell");
    const img = el("img", "pr-img");
    img.src = assetUrl(im.src);
    cell.append(img, el("div", "pr-subcaption", "(" + String.fromCharCode(97 + i) + ") " + (im.caption || "")));
    grid.appendChild(cell);
  });
  body.appendChild(grid);
});

// Sheet figures: Python renders the workbook (sheets.py) and sends {block id: render};
// the frame is kept per block, so redraws don't rebuild big tables or lose the panning
const SHEET_RENDERS = {};   // block id -> {html, warnings, scroll: [row, col] | null, title, chart}
const SHEET_FRAMES = new Map();   // block id -> {html, frame, top, left}

function sheetFrame(id, r) {
  let f = SHEET_FRAMES.get(id);
  if (f && f.html === r.html) return f;
  const frame = el("div", "pr-sheet-frame" + (r.chart ? " pr-sheet-chart-frame" : ""));
  frame.innerHTML = r.html;   // built and escaped by Python
  f = { html: r.html, frame, top: null, left: null };
  frame.addEventListener("scroll", () => { f.top = frame.scrollTop; f.left = frame.scrollLeft; });
  // drag to pan (the mouse wheel scrolls too)
  let drag = null;
  frame.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    drag = { x: e.clientX, y: e.clientY, top: frame.scrollTop, left: frame.scrollLeft };
    frame.classList.add("pr-panning");
    e.preventDefault();
  });
  window.addEventListener("mousemove", (e) => {
    if (!drag) return;
    frame.scrollTop = drag.top - (e.clientY - drag.y);
    frame.scrollLeft = drag.left - (e.clientX - drag.x);
  });
  window.addEventListener("mouseup", () => { drag = null; frame.classList.remove("pr-panning"); });
  SHEET_FRAMES.set(id, f);
  return f;
}

function placeFrame(f) {
  requestAnimationFrame(() => {
    if (f.top !== null) {
      f.frame.scrollTop = f.top;
      f.frame.scrollLeft = f.left;
      return;
    }
    const anchor = f.frame.querySelector("[data-anchor]");
    if (anchor) {   // first view: the range's corner near the top left
      f.frame.scrollTop = Math.max(0, anchor.offsetTop - 22);
      f.frame.scrollLeft = Math.max(0, anchor.offsetLeft - 36);
    }
    f.top = f.frame.scrollTop;
    f.left = f.frame.scrollLeft;
  });
}

const SheetFigure = captioned("sheetFigure", "caption", (body, n) => {
  const r = SHEET_RENDERS[n.attrs.id];
  const head = el("div", "pr-tag pr-sheet-title");
  const chart = (n.attrs.extra || {}).chart;
  head.textContent = (r && r.title ? r.title : "Sheet") +
    (chart ? "  ·  chart " + chart : n.attrs.range ? "  ·  " + n.attrs.range.replace(/^.*!/, "") : "") +
    "  ·  " + (n.attrs.as === "image" ? "picture" : "table");
  const edit = el("button", "pr-sheet-edit", "Edit workbook");
  edit.title = "Open the workbook in PySheet or Excel; saving there updates this figure";
  edit.addEventListener("mousedown", (e) => e.stopPropagation());
  edit.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    send({ type: "request", what: "sheet_edit:" + n.attrs.id });
  });
  head.appendChild(edit);
  body.appendChild(head);
  body.title = "Drag to pan, double-click to choose the range";
  if (!r) {
    body.appendChild(el("div", "pr-placeholder", "Loading the workbook…"));
    return;
  }
  if (r.error) {
    body.appendChild(el("div", "pr-placeholder pr-sheet-error", r.error));
    return;
  }
  const f = sheetFrame(n.attrs.id, r);
  body.appendChild(f.frame);
  placeFrame(f);
  for (const w of r.warnings || []) body.appendChild(el("div", "pr-sheet-warn", "⚠ " + w));
});

const TableFigure = captioned("tableFigure", "table caption", () => {});
const SIGNOFF = [["tested_by", "Tested by"], ["date", "Date"], ["equipment", "Equipment"]];

const MeasurementTable = captioned("measurementTable", "table caption", (body, n) => {
  const m = STRUCT && STRUCT.measurements ? STRUCT.measurements[n.attrs.id] : null;
  const head = el("div", "pr-tag pr-measure-head");
  head.textContent = "Measurement table" + (n.attrs.mode === "protocol" ? " \u00b7 protocol" : "");
  if (m && m.summary) {
    const sum = el("span", "pr-summary pr-" + m.verdict, m.summary);
    head.append("  \u00b7  ", sum);
  }
  head.title = "Double-click to set the columns, mode and sign-off";
  body.appendChild(head);
  const extra = n.attrs.extra || {};
  const sign = SIGNOFF.filter(([k]) => extra[k]).map(([k, label]) => label + ": " + extra[k]).join("  ·  ");
  if (sign) body.appendChild(el("div", "pr-signoff", sign));
});

function rolesOf(node) {
  const stored = String((node.attrs.extra || {}).roles || "").split(/\s+/).filter(Boolean);
  if (stored.length) return stored;
  const m = STRUCT && STRUCT.measurements ? STRUCT.measurements[node.attrs.id] : null;
  return m ? m.roles : [];
}

// PASS / FAIL in the result column, tinted measured values; editable columns in protocol mode
const MeasureDecorations = Extension.create({
  name: "prMeasure",
  addProseMirrorPlugins() {
    return [new Plugin({
      key: new PluginKey("prMeasure"),
      props: {
        decorations(state) {
          const decos = [];
          state.doc.descendants((node, pos) => {
            if (node.type.name !== "measurementTable") return node.isBlock;
            const m = STRUCT && STRUCT.measurements ? STRUCT.measurements[node.attrs.id] : null;
            const roles = rolesOf(node);
            const protocol = node.attrs.mode === "protocol";
            const table = node.firstChild;
            if (!table) return false;
            let rowPos = pos + 2;
            table.forEach((row, _o, r) => {
              let cellPos = rowPos + 1;
              row.forEach((cell, _o2, c) => {
                const role = roles[c] || "-";
                const cls = ["pr-role-" + role];
                const attrs = {};
                if (r > 0 && m) {
                  const v = m.rows[r - 1] || "";
                  if (role === "result" && v) { cls.push("pr-verdict", "pr-" + v); attrs["data-verdict"] = v.toUpperCase(); }
                  if (role === "measured" && v) cls.push("pr-measured-" + v);
                }
                if (protocol) cls.push(r > 0 && (role === "measured" || role === "note") ? "pr-editable" : "pr-locked");
                attrs.class = cls.join(" ");
                decos.push(Decoration.node(cellPos, cellPos + cell.nodeSize, attrs));
                cellPos += cell.nodeSize;
              });
              rowPos += row.nodeSize;
            });
            return false;
          });
          return DecorationSet.create(state.doc, decos);
        },
      },
    })];
  },
});

// protocol mode: only measured and note cells change; Tab goes to the next empty measured cell
function protocolCell(doc, pos) {
  const $p = doc.resolve(pos);
  for (let d = $p.depth; d >= 1; d--) {
    const node = $p.node(d);
    if (node.type.name === "measurementTable") {
      if (node.attrs.mode !== "protocol") return null;
      // measurementTable(d) > table(d+1) > row(d+2) > cell(d+3)
      if ($p.depth < d + 3) return { node, editable: false };
      const row = $p.index(d + 1), col = $p.index(d + 2);
      const role = rolesOf(node)[col] || "-";
      return { node, cellStart: $p.before(d + 3), editable: row > 0 && (role === "measured" || role === "note") };
    }
  }
  return null;
}

const ProtocolLock = Extension.create({
  name: "prProtocolLock",
  priority: 1000,
  addProseMirrorPlugins() {
    return [new Plugin({
      key: new PluginKey("prProtocolLock"),
      filterTransaction(tr) {
        if (!tr.docChanged || tr.getMeta("pr-allow")) return true;
        for (let i = 0; i < tr.steps.length; i++) {
          const doc = tr.docs[i];
          let ok = true;
          tr.steps[i].getMap().forEach((from, to) => {
            if (!ok) return;
            const a = protocolCell(doc, from), b = protocolCell(doc, to);
            if (!a && !b) return;
            ok = !!(a && b && a.editable && b.editable && a.cellStart === b.cellStart);
          });
          if (!ok) return false;
        }
        return true;
      },
    })];
  },
  addKeyboardShortcuts() {
    return {
      Tab: ({ editor: ed }) => {
        const { state } = ed;
        const here = protocolCell(state.doc, state.selection.from);
        if (!here) return false;
        // the table node and its position
        const $p = state.doc.resolve(state.selection.from);
        let d = $p.depth;
        while (d > 0 && $p.node(d).type.name !== "measurementTable") d--;
        const tpos = $p.before(d);
        const node = $p.node(d);
        const roles = rolesOf(node);
        const cells = [];
        let rowPos = tpos + 2;
        node.firstChild.forEach((row, _o, r) => {
          let cellPos = rowPos + 1;
          row.forEach((cell, _o2, c) => {
            if (r > 0 && roles[c] === "measured") cells.push({ pos: cellPos, empty: cell.textContent.trim() === "" });
            cellPos += cell.nodeSize;
          });
          rowPos += row.nodeSize;
        });
        const from = state.selection.from;
        const next = cells.find((c) => c.pos > from && c.empty) || cells.find((c) => c.empty) || cells.find((c) => c.pos > from);
        if (!next) return true;
        ed.view.dispatch(state.tr.setSelection(TextSelection.create(state.doc, next.pos + 2)).scrollIntoView());
        return true;
      },
    };
  },
});

const Directive = Node.create({
  name: "directive",
  group: "block",
  content: "block+",
  defining: true,
  addAttributes() { return ourAttrs("directive"); },
  parseHTML() { return [{ tag: 'div[data-type="directive"]' }]; },
  renderHTML({ HTMLAttributes }) { return ["div", mergeAttributes({ "data-type": "directive" }, HTMLAttributes), 0]; },
  addNodeView() {
    return ({ node }) => {
      const dom = el("div", "pr-directive");
      const head = el("div", "pr-tag", node.attrs.name);
      head.contentEditable = "false";
      const contentDOM = el("div");
      dom.append(head, contentDOM);
      return {
        dom, contentDOM,
        update(n) { if (n.type.name !== "directive") return false; head.textContent = n.attrs.name; return true; },
        ignoreMutation(m) { return !contentDOM.contains(m.target); },
      };
    };
  },
});

// ------------------------------------------------------------------ slash menu

const SLASH_ITEMS = [
  { title: "Text", keys: "paragraph", run: (c) => c.setParagraph() },
  { title: "Heading 1", keys: "h1 title", run: (c) => c.setHeading({ level: 1 }) },
  { title: "Heading 2", keys: "h2", run: (c) => c.setHeading({ level: 2 }) },
  { title: "Heading 3", keys: "h3", run: (c) => c.setHeading({ level: 3 }) },
  { title: "Bullet list", keys: "ul unordered", run: (c) => c.toggleBulletList() },
  { title: "Numbered list", keys: "ol ordered", run: (c) => c.toggleOrderedList() },
  { title: "Task list", keys: "todo checkbox", run: (c) => c.toggleTaskList() },
  { title: "Quote", keys: "blockquote", run: (c) => c.toggleBlockquote() },
  { title: "Code", keys: "python code block", run: (c) => c.setCodeBlock({ language: "python" }) },
  { title: "Table", keys: "grid", run: (c) => c.insertTable({ rows: 3, cols: 3, withHeaderRow: true }) },
  { title: "Equation", keys: "math latex formula", run: (c) => c.insertContent({ type: "mathBlock", attrs: { latex: "E = mc^2" } }) },
  { title: "Field (Python value)", keys: "field variable value expression python",
    run: (c) => { c.run(); setTimeout(insertFieldAtCursor, 0); return editor.chain(); } },
  { title: "Inline math", keys: "math latex", run: (c) => c.insertContent({ type: "mathInline", attrs: { latex: "x" } }) },
  { title: "Picture…", keys: "image figure photo", run: (c) => { send({ type: "request", what: "picture" }); return c; } },
  { title: "Picture grid…", keys: "grid subfigure images photos", run: (c) => { send({ type: "request", what: "grid" }); return c; } },
  { title: "Sketch…", keys: "draw drawing sketch diagram", run: (c) => { send({ type: "request", what: "sketch" }); return c; } },
  { title: "Sheet figure…", keys: "excel pysheet spreadsheet workbook xlsx chart", run: (c) => { send({ type: "request", what: "sheet" }); return c; } },
  { title: "Divider", keys: "hr rule line", run: (c) => c.setHorizontalRule() },
  { title: "Page break", keys: "pagebreak", run: (c) => c.insertContent({ type: "pageBreak" }) },
  { title: "Table of contents", keys: "toc", run: (c) => c.insertContent({ type: "toc" }) },
  { title: "Bibliography", keys: "references", run: (c) => c.insertContent({ type: "bibliography" }) },
];

function suggestionMenu(char, items, command, render) {
  let box = null, list = [], index = 0, pick = null;
  const draw = () => {
    box.innerHTML = "";
    list.forEach((it, i) => {
      const row = el("div", "pr-menu-item" + (i === index ? " pr-active" : ""));
      render(row, it);
      row.addEventListener("mousedown", (e) => { e.preventDefault(); pick(it); });
      box.appendChild(row);
    });
    if (!list.length) box.appendChild(el("div", "pr-menu-empty", "No match"));
  };
  const place = (rect) => {
    if (!rect) return;
    box.style.left = window.scrollX + rect.left + "px";
    box.style.top = window.scrollY + rect.bottom + 4 + "px";
  };
  return {
    char,
    allowSpaces: false,
    startOfLine: false,
    items: ({ query }) => items(query.toLowerCase()),
    command,
    render: () => ({
      onStart: (p) => {
        box = el("div", "pr-menu");
        document.body.appendChild(box);
        list = p.items; index = 0; pick = p.command;
        draw(); place(p.clientRect && p.clientRect());
      },
      onUpdate: (p) => {
        list = p.items; index = 0; pick = p.command;
        draw(); place(p.clientRect && p.clientRect());
      },
      onKeyDown: ({ event }) => {
        if (event.key === "ArrowDown") { index = (index + 1) % Math.max(1, list.length); draw(); return true; }
        if (event.key === "ArrowUp") { index = (index + list.length - 1) % Math.max(1, list.length); draw(); return true; }
        if (event.key === "Enter" || event.key === "Tab") { if (list[index]) pick(list[index]); return true; }
        if (event.key === "Escape") { box && box.remove(); box = null; return true; }
        return false;
      },
      onExit: () => { box && box.remove(); box = null; },
    }),
  };
}

function slashMenu() {
  return suggestionMenu("/",
    (q) => SLASH_ITEMS.filter((it) => !q || it.title.toLowerCase().includes(q) || it.keys.includes(q)),
    ({ editor, range, props }) => { props.run(editor.chain().focus().deleteRange(range)).run(); },
    (row, it) => { row.textContent = it.title; });
}

// @: cross-references to labelled blocks and citations of references
function atMenu() {
  return suggestionMenu("@",
    (q) => {
      const out = [];
      for (const l of (STRUCT && STRUCT.labels) || []) {
        if (!q || l.id.toLowerCase().includes(q) || (l.text + " " + l.preview).toLowerCase().includes(q)) out.push({ ref: l });
      }
      for (const r of (STRUCT && STRUCT.references) || []) {
        if (!q || r.key.toLowerCase().includes(q) || r.text.toLowerCase().includes(q)) out.push({ cite: r });
      }
      return out.slice(0, 30);
    },
    ({ editor, range, props }) => {
      const node = props.ref
        ? { type: "crossRef", attrs: { target: props.ref.id, form: "default" } }
        : { type: "citation", attrs: { items: [{ key: props.cite.key, locator: null }], inText: false } };
      editor.chain().focus().deleteRange(range).insertContent([node, { type: "text", text: " " }]).run();
    },
    (row, it) => {
      if (it.ref) {
        row.append(el("b", null, it.ref.text), document.createTextNode("  " + it.ref.id + (it.ref.preview ? "  \u2013 " + it.ref.preview : "")));
      } else {
        row.append(el("b", null, "[" + it.cite.key + "]"), document.createTextNode("  " + it.cite.text));
      }
    });
}

const SlashCommands = Extension.create({
  name: "slashCommands",
  addProseMirrorPlugins() {
    return [
      Suggestion({ editor: this.editor, pluginKey: new PluginKey("slash"), ...slashMenu() }),
      Suggestion({ editor: this.editor, pluginKey: new PluginKey("at"), ...atMenu() }),
    ];
  },
});

// ------------------------------------------------------------------ drag handle

// A handle left of the hovered top-level block; dragging it moves the block
// (ProseMirror's own drag-and-drop of a node selection).
// A handle left of the hovered top-level block: drag it to move the block
// (ProseMirror's own drag-and-drop of a node selection), and a "+" that adds
// a text line below the block (the way to get text between two code blocks).
// Blocks that own data stored outside the text (code outputs, ...) always have an id:
// new ones get a hidden id ("_" + 8 hex digits, as Python makes them) and a copy
// pasted next to its original gets a fresh one.
const DATA_BLOCKS = ["codeBlock", "sheetFigure", "measurementTable"];

function hiddenId() {
  const b = new Uint8Array(4);
  crypto.getRandomValues(b);
  return "_" + Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

// Add an empty text line below (dir 1) or above (dir -1) the block at *pos* and put the cursor in it.
function addParagraph(view, pos, dir) {
  const node = view.state.doc.nodeAt(pos);
  if (!node) return false;
  const at = dir > 0 ? pos + node.nodeSize : pos;
  const tr = view.state.tr.insert(at, view.state.schema.nodes.paragraph.create());
  view.dispatch(tr.setSelection(TextSelection.create(tr.doc, at + 1)).scrollIntoView());
  view.focus();
  return true;
}

// the top-level block holding the cursor (or the selected block)
function currentBlockPos(state) {
  const sel = state.selection;
  if (sel.node && sel.$from.depth === 0) return sel.from;
  return sel.$from.depth >= 1 ? sel.$from.before(1) : null;
}

const AddLine = Extension.create({
  name: "prAddLine",
  addKeyboardShortcuts() {
    const go = (dir) => ({ editor }) => {
      const pos = currentBlockPos(editor.state);
      return pos === null ? false : addParagraph(editor.view, pos, dir);
    };
    return { "Alt-Enter": go(1), "Alt-Shift-Enter": go(-1) };
  },
});
window.pyreportAddParagraph = (dir) => {
  const pos = currentBlockPos(editor.state);
  if (pos !== null) addParagraph(editor.view, pos, dir);
};

const BlockIds = Extension.create({
  name: "prBlockIds",
  addProseMirrorPlugins() {
    return [new Plugin({
      key: new PluginKey("prBlockIds"),
      appendTransaction: (transactions, oldState, newState) => {
        if (!transactions.some((t) => t.docChanged)) return null;
        const seen = new Set();
        let tr = null;
        newState.doc.descendants((node, pos) => {
          if (!DATA_BLOCKS.includes(node.type.name)) return true;
          let id = node.attrs.id;
          if (!id || seen.has(id)) {
            do { id = hiddenId(); } while (seen.has(id));
            tr = tr || newState.tr;
            tr.setNodeMarkup(pos, undefined, { ...node.attrs, id });
          }
          seen.add(id);
          return false;
        });
        return tr;
      },
    })];
  },
});

const DragHandle = Extension.create({
  name: "prDragHandle",
  addProseMirrorPlugins() {
    return [new Plugin({
      key: new PluginKey("prDragHandle"),
      view: (view) => {
        let blockPos = null;
        const handle = el("div", "pr-handle", "⡇");
        handle.draggable = true;
        handle.title = "Drag to move; click to select the block";
        const add = el("div", "pr-add", "+");
        add.title = "Add a text line below this block (Alt+Enter; Alt+Shift+Enter adds one above)";
        document.body.append(handle, add);
        const select = () => {
          if (blockPos === null) return false;
          view.dispatch(view.state.tr.setSelection(NodeSelection.create(view.state.doc, blockPos)));
          return true;
        };
        handle.addEventListener("mousedown", () => { select(); });
        handle.addEventListener("dragstart", (e) => {
          if (!select()) return;
          const slice = view.state.selection.content();
          const { dom, text } = view.serializeForClipboard(slice);
          e.dataTransfer.clearData();
          e.dataTransfer.setData("text/html", dom.innerHTML);
          e.dataTransfer.setData("text/plain", text);
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setDragImage(view.nodeDOM(blockPos) || handle, 0, 0);
          view.dragging = { slice, move: true };
        });
        add.addEventListener("mousedown", (e) => {
          e.preventDefault();
          if (blockPos === null) return;
          addParagraph(view, blockPos, 1);
        });
        // a plain DOM listener: code blocks (CodeMirror) keep their events from ProseMirror
        const move = (event) => {
          let dom = event.target instanceof Element ? event.target : null;
          while (dom && dom.parentElement !== view.dom) dom = dom.parentElement;
          if (!dom) return;
          let pos;
          try { pos = view.posAtDOM(dom, 0); } catch (err) { return; }
          const $pos = view.state.doc.resolve(Math.min(pos, view.state.doc.content.size));
          const start = $pos.depth >= 1 ? $pos.before(1) : pos;
          if (view.nodeDOM(start) !== dom) return;
          blockPos = start;
          const r = dom.getBoundingClientRect();
          const left = window.scrollX + Math.max(4, view.dom.getBoundingClientRect().left - 26);
          handle.style.top = add.style.top = window.scrollY + r.top + 2 + "px";
          handle.style.left = left + "px";
          add.style.left = Math.max(2, left - 20) + "px";
          handle.style.display = add.style.display = "block";
        };
        view.dom.addEventListener("mousemove", move);
        return { destroy() { view.dom.removeEventListener("mousemove", move); handle.remove(); add.remove(); } };
      },
    })];
  },
});

// ------------------------------------------------------------------ paste / drop pictures

function readImages(files) {
  for (const file of files) {
    if (!file.type.startsWith("image/")) continue;
    const reader = new FileReader();
    reader.onload = () => {
      const data = String(reader.result).split(",", 2)[1];
      send({ type: "paste_image", mime: file.type, name: file.name || "pasted." + file.type.split("/")[1], data });
    };
    reader.readAsDataURL(file);
  }
}

// other dropped files (data: CSV, Excel, Touchstone) go to Python, which decides what they are
function readOtherFiles(files) {
  for (const file of files) {
    if (file.type.startsWith("image/") || file.size > 200 * 1024 * 1024) continue;
    const reader = new FileReader();
    reader.onload = () => send({ type: "drop_file", name: file.name, data: String(reader.result).split(",", 2)[1] || "" });
    reader.readAsDataURL(file);
  }
}

function imageFiles(dt) {
  return dt ? Array.from(dt.files || []).filter((f) => f.type.startsWith("image/")) : [];
}

// ------------------------------------------------------------------ editor

const COMMANDS = {
  undo: (c) => c.undo(), redo: (c) => c.redo(),
  bold: (c) => c.toggleBold(), italic: (c) => c.toggleItalic(), underline: (c) => c.toggleUnderline(),
  strike: (c) => c.toggleStrike(), code: (c) => c.toggleCode(),
  paragraph: (c) => c.setParagraph(), heading: (c, a) => c.toggleHeading({ level: a.level || 1 }),
  bulletList: (c) => c.toggleBulletList(), orderedList: (c) => c.toggleOrderedList(),
  taskList: (c) => c.toggleTaskList(), blockquote: (c) => c.toggleBlockquote(),
  codeBlock: (c) => c.toggleCodeBlock({ language: "python" }), horizontalRule: (c) => c.setHorizontalRule(),
  table: (c) => c.insertTable({ rows: 3, cols: 3, withHeaderRow: true }),
  addRowAfter: (c) => c.addRowAfter(), addColumnAfter: (c) => c.addColumnAfter(),
  deleteRow: (c) => c.deleteRow(), deleteColumn: (c) => c.deleteColumn(), deleteTable: (c) => c.deleteTable(),
  link: (c, a) => (a.href ? c.extendMarkRange("link").setLink({ href: a.href }) : c.unsetLink()),
  selectAll: (c) => c.selectAll(),
  insertField: (c) => { setTimeout(insertFieldAtCursor, 0); return c; },
  setAttrsAt: (c, a) => c.command(({ tr }) => {
    const node = tr.doc.nodeAt(a.pos);
    if (!node || node.type.name !== a.type) return false;
    tr.setNodeMarkup(a.pos, undefined, { ...node.attrs, ...a.attrs });
    tr.setMeta("pr-allow", true);
    return true;
  }),
  insertAfterBlock: (c, a) => c.command(({ tr, state }) => {
    let at = null;
    tr.doc.descendants((n, p) => {
      if (at === null && n.type.name === "codeBlock" && n.attrs.id === a.id) at = p + n.nodeSize;
      return at === null;
    });
    if (at === null) return false;
    tr.insert(at, state.schema.nodeFromJSON(a.node));
    return true;
  }),
  replaceAt: (c, a) => c.command(({ tr, state }) => {
    const node = tr.doc.nodeAt(a.pos);
    if (!node || node.type.name !== a.type) return false;
    tr.replaceWith(a.pos, a.pos + node.nodeSize, state.schema.nodeFromJSON(a.node));
    tr.setMeta("pr-allow", true);
    return true;
  }),
  addLineBelow: (c) => c.command(({ view, state }) => { const p = currentBlockPos(state); return p !== null && addParagraph(view, p, 1); }),
  addLineAbove: (c) => c.command(({ view, state }) => { const p = currentBlockPos(state); return p !== null && addParagraph(view, p, -1); }),
  setLabel: (c, a) => c.command(({ state, tr }) => {
    const t = labelTarget(state);
    if (!t) return false;
    tr.setNodeMarkup(t.pos, undefined, { ...t.node.attrs, id: a.id || null });
    return true;
  }),
};

function start(schema, doc) {
  SCHEMA = schema;
  editor = new Editor({
    element: document.getElementById("editor"),
    extensions: [
      StarterKit.configure({
        codeBlock: false, bulletList: false, orderedList: false, heading: false, code: false,
        link: { openOnClick: false, autolink: false, linkOnPaste: true, HTMLAttributes: { target: null, rel: null } },
      }),
      withAttrs(Heading, "heading", ["level"]),
      withAttrs(BulletList, "bulletList"),
      withAttrs(OrderedList, "orderedList", ["start"]),
      Code.extend({ excludes: "" }),
      codeBlockExtension(CodeBlock, withAttrs),
      withAttrs(TaskList, "taskList"),
      withAttrs(TaskItem.configure({ nested: true }), "taskItem", ["checked"]),
      withAttrs(Table.configure({ resizable: false }), "table"),
      TableRow,
      TableHeader.extend({ content: "paragraph" }),
      TableCell.extend({ content: "paragraph" }),
      withAttrs(Image.configure({ inline: true }), "image", ["src", "alt", "title"]).extend({
        renderHTML({ HTMLAttributes }) { return ["img", { ...HTMLAttributes, src: assetUrl(HTMLAttributes.src) }]; },
      }),
      MathInline, FieldWithInput, Citation, CrossRef,
      Caption, MathBlock, Toc, Bibliography, PageBreak,
      Figure, GridFigure, SheetFigure, TableFigure, MeasurementTable, Directive,
      Placeholder.configure({
        placeholder: ({ node }) => (node.type.name === "caption" ? "Caption" : "Type / for blocks"),
        includeChildren: true,
      }),
      SlashCommands,
      DragHandle,
      BlockIds,
      MeasureDecorations,
      ProtocolLock,
      AddLine,
    ],
    content: doc,
    enableContentCheck: true,
    onContentError: ({ error }) => reportError("content error: " + error),
    editorProps: {
      handlePaste: (view, event) => {
        const files = imageFiles(event.clipboardData);
        if (!files.length) return false;
        readImages(files);
        return true;
      },
      handleDrop: (view, event, slice, moved) => {
        if (moved) return false;
        const all = event.dataTransfer ? Array.from(event.dataTransfer.files || []) : [];
        if (!all.length) return false;
        readImages(all);
        readOtherFiles(all);
        return true;
      },
    },
    onUpdate: () => scheduleChanged(),
    onSelectionUpdate: ({ editor: ed }) => {
      const $from = ed.state.selection.$from;
      const t = labelTarget(ed.state);
      send({ type: "selection", block: $from.depth >= 1 ? $from.index(0) : null,
             target: t ? { type: t.node.type.name, id: t.node.attrs.id || null } : null });
    },
  });
  window.pyreportEditor = editor; // for tests and debugging
  configureCode({
    send: (m) => { if (m.type === "run") sendChangedNow(); send(m); },
    captionAt,
    askLabel,
    request,
  });
  send({ type: "loaded" });
}

function scheduleChanged() {
  if (suppressChange) return;
  clearTimeout(changeTimer);
  changeTimer = setTimeout(() => send({ type: "changed", doc: editor.getJSON() }), 250);
}

function sendChangedNow() {
  clearTimeout(changeTimer);
  changeTimer = null;
  send({ type: "changed", doc: editor.getJSON() });
}

function flushChanged() {
  if (changeTimer) {
    clearTimeout(changeTimer);
    changeTimer = null;
  }
}

function handle(msg) {
  try {
    switch (msg.type) {
      case "init":
        start(msg.schema, msg.doc);
        break;
      case "load":
        suppressChange = true;
        editor.commands.setContent(msg.doc, { emitUpdate: false });
        // a freshly loaded document has no undo history
        editor.view.updateState(editor.view.state.reconfigure({ plugins: editor.view.state.plugins }));
        suppressChange = false;
        send({ type: "loaded" });
        break;
      case "replace":
        editor.chain().command(({ tr }) => { tr.setMeta("pr-allow", true); return true; })
          .setContent(msg.doc, { emitUpdate: true }).run();
        break;
      case "insert":
        editor.chain().focus().insertContent(msg.node).run();
        break;
      case "command": {
        const fn = COMMANDS[msg.name];
        if (!fn) throw new Error("unknown command " + msg.name);
        fn(editor.chain().focus(), msg.args || {}).run();
        break;
      }
      case "scroll_to": {
        const dom = editor.view.dom.children[msg.index];
        if (dom) dom.scrollIntoView({ block: "center" });
        let pos = 0;
        for (let i = 0; i < msg.index && i < editor.state.doc.childCount; i++) pos += editor.state.doc.child(i).nodeSize;
        editor.chain().focus().setTextSelection(Math.min(pos + 1, editor.state.doc.content.size)).run();
        break;
      }
      case "get_doc":
        flushChanged();
        send({ type: "doc", req: msg.req, doc: editor.getJSON() });
        break;
      case "outputs":
        setAllOutputs(msg.map);
        break;
      case "output":
        setOutput(msg.id, msg.data);
        break;
      case "fields":
        FIELD_VALUES.clear();
        for (const [k, v] of Object.entries(msg.values || {})) FIELD_VALUES.set(k, v);
        for (const f of fieldViews) f.draw();
        break;
      case "reply": {
        const resolve = replies.get(msg.req);
        if (resolve) { replies.delete(msg.req); resolve(msg); }
        break;
      }
      case "asset_versions":
        Object.assign(ASSET_VERSIONS, msg.map || {});
        refreshStructure();
        break;
      case "sheet_renders":
        if (msg.replace) for (const k of Object.keys(SHEET_RENDERS)) delete SHEET_RENDERS[k];
        Object.assign(SHEET_RENDERS, msg.map || {});
        refreshStructure();
        break;
      case "structure":
        STRUCT = msg.data;
        refreshStructure();
        break;
      default:
        throw new Error("unknown message " + msg.type);
    }
  } catch (err) {
    reportError(err);
  }
}

// ------------------------------------------------------------------ boot

window.addEventListener("DOMContentLoaded", () => {
  /* global QWebChannel, qt */
  new QWebChannel(qt.webChannelTransport, (channel) => {
    bridge = channel.objects.bridge;
    bridge.toJs.connect((text) => handle(JSON.parse(text)));
    send({ type: "ready" });
  });
});
