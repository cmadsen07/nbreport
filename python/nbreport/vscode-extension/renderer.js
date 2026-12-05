// Extends VS Code's Markdown renderer for notebook cells (markdown-it):
//
//   See @fig:setup        ->  See Figure 1          (red when the label does not exist)
//   @eq:x[number]         ->  1
//   ![Caption](a.png){#fig:x width=70%}   ->  the picture, 70% wide, with "Figure 1: Caption" under it
//   # Title {#sec:intro}  ->  the heading, with its label shown small instead of "{#sec:intro}"
//   ==important==         ->  highlighted text
//   Table: Caption {#tbl:x}  (a paragraph right before or after a table)  ->  "Table 1: Caption"
//   [@ds-amp; @iec61000, p. 4]  ->  [1], [2, p. 4]      (red when the key is not in the reference list)
//   ::: bibliography / :::   ->  the numbered reference list
//   ::: appendices / :::     ->  a divider: the level-1 headings after it are Appendix A, B …
//   ::: toc / ::: figures / ::: tables (with :::), or [TOC]  ->  the live contents / list of figures / of tables
//
// <nbr-cap> also works in code-cell outputs: nbreport shows "#| caption:" lines
// under the outputs with one, so they get the live number too.
//
// Numbers come from the extension (extension.js), which reads the whole notebook.
// References are small custom elements, so they update in place whenever the
// numbers change (cells are not re-rendered for that).  In an untrusted folder
// VS Code removes custom elements and the text stays "@fig:setup".

const LABEL = /^(?:sec|fig|tbl|eq|code):[A-Za-z0-9_][A-Za-z0-9_:.\-]*/;
let numbers = null;                      // label -> {text, number, caption}; null until the extension sends them
let citations = {};                      // key -> {number, text, author, known}
let bibliography = [];                   // [{number, key, text, known}] in citation order
let lists = null;                        // {toc: [{level, number, text, appendix}], fig: [{text}], tbl: [...], code: [...]}
const LIST_KINDS = { toc: "toc", contents: "toc", figures: "fig", "list-of-figures": "fig", tables: "tbl",
                     "list-of-tables": "tbl", listings: "code", "list-of-listings": "code" };
const LIST_TITLES = { toc: "Contents", fig: "List of figures", tbl: "List of tables", code: "List of listings" };
const live = new Set();                  // connected <nbr-ref> and <nbr-cap> elements
let post = null;
let reportQueued = false;

/**
 * The text for a reference to *label* in *form* ("Figure 1", only the number, or a page reference), or null if the
 * label isn't known (yet).
 */
function textFor(label, form) {
  const info = numbers && numbers[label];
  if (!info) return null;
  if (form === "number") return info.number;
  if (form === "page") return info.text + " (page)";
  return info.text;
}

/**
 * Tell the extension (50 ms later, once per batch) what the live elements now show; used by the extension's tests.
 */
function report() {
  if (!post || reportQueued) return;
  reportQueued = true;
  setTimeout(() => {
    reportQueued = false;
    const refs = [], caps = [];
    for (const el of live) (el.localName === "nbr-cap" ? caps : refs).push(el.textContent);
    post({ type: "applied", refs, captions: caps });
  }, 50);
}

/**
 * <nbr-ref label=... form=...>: a cross-reference. Shows "Figure 1" from the latest numbers, red with a tooltip
 * when the label doesn't exist; updates in place when the numbers change.
 */
class NbrRef extends HTMLElement {
  /** Called by the browser when the element is put on the page: register it for updates and draw it. */
  connectedCallback() { live.add(this); this.update(); }
  /** Called by the browser when the element is removed: stop updating it. */
  disconnectedCallback() { live.delete(this); }
  /** Show the reference's current text (or @label, red once numbers are known and the label is missing). */
  update() {
    const label = this.getAttribute("label");
    const text = textFor(label, this.getAttribute("form") || "default");
    if (text === null) {
      this.textContent = "@" + label;
      this.toggleAttribute("missing", numbers !== null);       // only red once the numbers are known
      this.title = numbers !== null ? "No numbered block is labelled " + label : label;
    } else {
      this.textContent = text;
      this.removeAttribute("missing");
      const info = numbers[label];
      this.title = label + (info.caption ? ": " + info.caption : "");
    }
    report();
  }
}

/**
 * <nbr-cap label=...>: the "Figure 2: " in front of a caption (figures, tables, and the captions nbreport shows
 * under code-cell outputs); data-fallback is shown until the numbers arrive.
 */
class NbrCap extends HTMLElement {
  /** Register for updates and draw. */
  connectedCallback() { live.add(this); this.update(); }
  /** Stop updating. */
  disconnectedCallback() { live.delete(this); }
  /** Show "Figure 2: " for the label, or the fallback text. */
  update() {
    const text = textFor(this.getAttribute("label"), "default");
    this.textContent = text ? text + ": " : (this.getAttribute("data-fallback") || "");
    report();
  }
}

/** [@a; @b, p. 4] -> "[1], [2, p. 4]"; @a -> "Smith [1]" (as in the Word export). */
class NbrCite extends HTMLElement {
  /** Register for updates and draw. */
  connectedCallback() { live.add(this); this.update(); }
  /** Stop updating. */
  disconnectedCallback() { live.delete(this); }
  /**
   * Show the citation's numbers ([1], [2, p. 4]; author first for in-text citations), red when a key isn't in
   * the reference list; the tooltip shows each reference.
   */
  update() {
    let items = [];
    try { items = JSON.parse(this.getAttribute("items") || "[]"); } catch (e) { items = []; }
    const inText = this.hasAttribute("intext");
    const missing = [];
    const parts = items.map((it) => {
      const c = citations[it.key];
      if (!c || !c.known) missing.push(it.key);
      return "[" + (c ? c.number : "?" + it.key) + (it.locator ? ", " + it.locator : "") + "]";
    });
    const first = items.length ? citations[items[0].key] : null;
    this.textContent = inText ? ((first && first.author ? first.author + " " : "") + (parts[0] || "")) : parts.join(", ");
    this.toggleAttribute("missing", numbers !== null && missing.length > 0);
    this.title = items.map((it) => {
      const c = citations[it.key];
      return it.key + ": " + (c && c.text ? c.text : (numbers === null ? "" : "not in the reference list"));
    }).join("\n");
    report();
  }
}

/** ::: bibliography — the cited references, numbered. */
class NbrBib extends HTMLElement {
  /** Register for updates and draw. */
  connectedCallback() { live.add(this); this.update(); }
  /** Stop updating. */
  disconnectedCallback() { live.delete(this); }
  /** Show the numbered list of cited references (missing ones marked), or a hint if nothing is cited. */
  update() {
    this.innerHTML = bibliography.length
      ? bibliography.map((e) => `<div class="nbr-bib-entry${e.known ? "" : " nbr-bib-missing"}"><span class="nbr-bib-n">[${
          escapeHtml(e.number)}]</span>${escapeHtml(e.text)}</div>`).join("")
      : `<div class="nbr-bib-empty">Reference list (nothing is cited yet)</div>`;
    report();
  }
}

/** ::: toc / figures / tables — the entries as the Word export writes them (Word adds the page numbers). */
class NbrList extends HTMLElement {
  /** Register for updates and draw. */
  connectedCallback() { live.add(this); this.update(); }
  /** Stop updating. */
  disconnectedCallback() { live.delete(this); }
  /**
   * Show the contents (headings up to *levels*, indented, with their numbers; "Appendix A" for appendices) or
   * the list of figures/tables/listings, with its title (heading attribute; "" for none).
   */
  update() {
    const kind = this.getAttribute("kind");
    const levels = Number(this.getAttribute("levels") || 3);
    const title = this.hasAttribute("heading") ? this.getAttribute("heading") : LIST_TITLES[kind];
    let rows = "";
    if (!lists) rows = `<div class="nbr-list-empty">…</div>`;
    else if (kind === "toc") {
      rows = lists.toc.filter((e) => e.level <= levels).map((e) => {
        const num = e.appendix && !e.number.includes(".") ? "Appendix " + e.number : e.number;
        return `<div class="nbr-list-entry" style="padding-left:${(e.level - 1) * 1.4}em"><span class="nbr-list-n">${
          escapeHtml(num)}</span>${escapeHtml(e.text)}</div>`;
      }).join("");
    } else {
      rows = (lists[kind] || []).map((e) => `<div class="nbr-list-entry">${escapeHtml(e.text)}</div>`).join("");
    }
    this.innerHTML = (title ? `<div class="nbr-list-title">${escapeHtml(title)}</div>` : "") +
      (rows || `<div class="nbr-list-empty">(empty)</div>`);
    report();
  }
}

/** <nbr-eqno label=...>: the live "(1)" at the right of a labelled display equation. */
class NbrEqno extends HTMLElement {
  /** Register for updates and draw. */
  connectedCallback() { live.add(this); this.update(); }
  /** Stop updating. */
  disconnectedCallback() { live.delete(this); }
  /** Show "(1)", or the label until the numbers arrive. */
  update() {
    const label = this.getAttribute("label");
    this.textContent = textFor(label, "default") || "(" + label + ")";
    this.title = label;
    report();
  }
}

/**
 * "$$ ... $$ {#eq:x}" -> "$$ ... $$" on its own, then a "::: nbr-eqno eq:x" line. VS Code's math only takes a
 * display equation whose closing $$ ends the line; with the label after it, KaTeX got "$$ {#eq:x}" as inline math
 * and failed ("Can't use function '$' in math mode"). Fenced code is left alone. Exported for the tests.
 */
function displayEquationLabels(src) {
  if (src.indexOf("$$") < 0) return src;
  const parts = src.split(/(^[ \t]{0,3}(?:```|~~~)[\s\S]*?^[ \t]{0,3}(?:```|~~~)[^\n]*$)/m);
  return parts.map((part, k) => (k % 2 ? part : part.replace(
    /^([ \t]{0,3}\$\$(?:(?!\$\$)[\s\S])+\$\$)[ \t]*\{([^{}\n]*)\}[ \t]*$/gm,
    (whole, eq, attrs) => {
      const label = attrId(attrs);
      return label ? eq + "\n\n::: nbr-eqno " + label + "\n:::\n" : eq;
    }))).join("");
}

/** Register the custom elements (nbr-list, nbr-ref, nbr-cap, nbr-cite, nbr-bib, nbr-eqno) once. */
function define() {
  if (!customElements.get("nbr-eqno")) customElements.define("nbr-eqno", NbrEqno);
  if (!customElements.get("nbr-list")) customElements.define("nbr-list", NbrList);
  if (!customElements.get("nbr-ref")) customElements.define("nbr-ref", NbrRef);
  if (!customElements.get("nbr-cap")) customElements.define("nbr-cap", NbrCap);
  if (!customElements.get("nbr-cite")) customElements.define("nbr-cite", NbrCite);
  if (!customElements.get("nbr-bib")) customElements.define("nbr-bib", NbrBib);
}

/**
 * Add the extension's CSS as a <template class="markdown-style">, which VS Code copies into every Markdown cell.
 */
function styles() {
  if (document.getElementById("nbreport-styles")) return;
  // VS Code copies <template class="markdown-style"> into every Markdown cell's shadow root
  const template = document.createElement("template");
  template.id = "nbreport-styles";
  template.classList.add("markdown-style");
  template.innerHTML = `<style>
    nbr-ref { color: var(--vscode-textLink-foreground); border-bottom: 1px dotted currentColor; cursor: default; }
    nbr-ref[missing] { color: var(--vscode-errorForeground, #e51400); border-bottom-style: wavy; }
    .nbr-figure { display: block; text-align: center; margin: 0.4em 0; }
    .nbr-figure img { max-width: 100%; }
    .nbr-caption { display: block; font-size: 0.92em; margin-top: 0.3em; }
    nbr-cap { font-weight: 600; }
    nbr-eqno { display: block; text-align: right; margin-top: -2.4em; margin-bottom: 0.9em; pointer-events: none; }
    .nbr-table-caption { display: block; text-align: center; font-size: 0.92em; margin: 0.4em 0; }
    mark { background: #fff3a3; color: #1f1f1f; padding: 0 1px; border-radius: 2px; }
    nbr-cite { color: var(--vscode-textLink-foreground); cursor: default; }
    nbr-cite[missing] { color: var(--vscode-errorForeground, #e51400); text-decoration: wavy underline; }
    nbr-bib { display: block; margin: 0.4em 0; }
    .nbr-bib-entry { padding-left: 2.6em; text-indent: -2.6em; margin: 0.15em 0; }
    .nbr-bib-n { display: inline-block; width: 2.6em; text-indent: 0; }
    .nbr-bib-missing { color: var(--vscode-errorForeground, #e51400); }
    .nbr-bib-empty { opacity: 0.6; font-style: italic; }
    .nbr-appendices { display: flex; align-items: center; gap: 0.8em; margin: 0.8em 0; opacity: 0.75;
                      font-size: 0.85em; text-transform: uppercase; letter-spacing: 0.08em; }
    .nbr-appendices::before, .nbr-appendices::after { content: ""; flex: 1; border-top: 1px solid currentColor; }
    nbr-list { display: block; margin: 0.5em 0; padding: 0.4em 0.8em; border-left: 3px solid var(--vscode-textLink-foreground); }
    .nbr-list-title { font-weight: 600; font-size: 1.1em; margin-bottom: 0.3em; }
    .nbr-list-entry { margin: 0.1em 0; }
    .nbr-list-n { display: inline-block; min-width: 2.2em; margin-right: 0.6em; }
    .nbr-list-empty { opacity: 0.6; font-style: italic; }
    .nbr-pagebreak { border-top: 1px dashed var(--vscode-editorRuler-foreground, #888); opacity: 0.6; font-size: 0.8em; text-align: center; margin: 0.6em 0; }
    .nbr-label { font-size: 0.7em; opacity: 0.55; font-family: var(--vscode-editor-font-family, monospace);
                 margin-left: 0.6em; font-weight: normal; }
  </style>`;
  document.head.appendChild(template);
}

/** Text made safe for HTML (& < > " '). */
const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/** The id in an attribute block's inside ("#fig:x width=70%" -> "fig:x"), or null. */
function attrId(text) {
  const m = /(?:^|\s)#([^\s}]+)/.exec(text || "");
  return m ? m[1] : null;
}

/** The value of key=value (or key="value") in an attribute block's inside, or null. */
function attrValue(text, key) {
  const m = new RegExp("(?:^|\\s)" + key + "=(\"[^\"]*\"|[^\\s}]+)").exec(text || "");
  return m ? m[1].replace(/^"|"$/g, "") : null;
}

/** markdown-it plugin: references, picture captions, label attributes. */
function nbreport(md) {
  // @label (not in "mail@x"), with an optional [number] / [page] form
  function ref(state, silent) {
    const pos = state.pos, src = state.src;
    if (src.charCodeAt(pos) !== 0x40 /* @ */) return false;
    if (pos > 0 && /[\w@\\]/.test(src[pos - 1])) return false;
    const m = LABEL.exec(src.slice(pos + 1));
    if (!m) return false;
    let label = m[0];
    while (/[.:\-]$/.test(label)) label = label.slice(0, -1);
    let end = pos + 1 + label.length, form = "default";
    const f = label === m[0] ? /^\[(page|number)\]/.exec(src.slice(end)) : null;
    if (f) { form = f[1]; end += f[0].length; }
    if (!silent) {
      const token = state.push("nbr_ref", "", 0);
      token.meta = { label, form };
    }
    state.pos = end;
    return true;
  }
  // [@label]
  function bracketRef(state, silent) {
    const src = state.src, pos = state.pos;
    if (src.charCodeAt(pos) !== 0x5b /* [ */ || src.charCodeAt(pos + 1) !== 0x40) return false;
    const m = /^\[@((?:sec|fig|tbl|eq|code):[A-Za-z0-9_][A-Za-z0-9_:.\-]*?)\]/.exec(src.slice(pos));
    if (!m) return false;
    if (!silent) {
      const token = state.push("nbr_ref", "", 0);
      token.meta = { label: m[1], form: "default" };
    }
    state.pos += m[0].length;
    return true;
  }
  // ==highlighted== (not "a == b", not "===")
  function highlight(state, silent) {
    const src = state.src, pos = state.pos, max = state.posMax;
    if (src.charCodeAt(pos) !== 0x3d || src.charCodeAt(pos + 1) !== 0x3d) return false;
    const next = src[pos + 2];
    if (next === undefined || next === "=" || /\s/.test(next) || (pos > 0 && src[pos - 1] === "=")) return false;
    let close = pos + 2;
    for (;;) {
      close = src.indexOf("==", close);
      if (close < 0 || close + 2 > max) return false;
      if (!/[\s\\]/.test(src[close - 1]) && src[close + 2] !== "=") break;
      close++;
    }
    if (!silent) {
      const oldMax = state.posMax;
      state.pos = pos + 2;
      state.posMax = close;
      state.push("mark_open", "mark", 1);
      state.md.inline.tokenize(state);
      state.push("mark_close", "mark", -1);
      state.posMax = oldMax;
    }
    state.pos = close + 2;
    return true;
  }
  const KEY = /^[A-Za-z0-9_][A-Za-z0-9_:.\-]*/;
  /** The citation key or label at the start of *text* (trailing . : - removed), or null. */
  const keyAt = (text) => { const m = KEY.exec(text); if (!m) return null; const k = m[0].replace(/[.:\-]+$/, ""); return k || null; };
  // @key (a citation: not a label, not "mail@x")
  function cite(state, silent) {
    const pos = state.pos, src = state.src;
    if (src.charCodeAt(pos) !== 0x40 /* @ */) return false;
    if (pos > 0 && /[A-Za-z0-9_@\\]/.test(src[pos - 1])) return false;
    const key = keyAt(src.slice(pos + 1, state.posMax));
    if (!key || LABEL.test(key)) return false;
    if (!silent) {
      const token = state.push("nbr_cite", "", 0);
      token.meta = { items: [{ key, locator: null }], inText: true };
    }
    state.pos = pos + 1 + key.length;
    return true;
  }
  // [@a; @b, p. 4]
  function citeGroup(state, silent) {
    const src = state.src, pos = state.pos;
    if (src.charCodeAt(pos) !== 0x5b /* [ */ || src.charCodeAt(pos + 1) !== 0x40) return false;
    const m = /^\[(@[^\[\]\n]*)\]/.exec(src.slice(pos, state.posMax));
    if (!m || src[pos + m[0].length] === "{") return false;              // [@x]{.bold}: a span
    const items = [];
    for (const part of m[1].split(";")) {
      const p = part.trim();
      const key = p.startsWith("@") ? keyAt(p.slice(1)) : null;
      if (!key || LABEL.test(key)) return false;                          // [@fig:x] is a cross-reference
      const rest = p.slice(1 + key.length).trim();
      if (rest && !rest.startsWith(",")) return false;
      items.push({ key, locator: rest ? rest.slice(1).trim() || null : null });
    }
    if (!silent) {
      const token = state.push("nbr_cite", "", 0);
      token.meta = { items, inText: false };
    }
    state.pos += m[0].length;
    return true;
  }
  md.inline.ruler.before("emphasis", "nbr_highlight", highlight);
  md.inline.ruler.before("link", "nbr_cite_group", citeGroup);
  md.inline.ruler.before("link", "nbr_bracket_ref", bracketRef);
  md.inline.ruler.before("emphasis", "nbr_ref", ref);
  md.inline.ruler.after("nbr_ref", "nbr_cite", cite);
  md.renderer.rules.nbr_cite = (tokens, idx) => {
    const { items, inText } = tokens[idx].meta;
    const shown = inText ? "@" + items[0].key
      : "[" + items.map((it) => "@" + it.key + (it.locator ? ", " + it.locator : "")).join("; ") + "]";
    return `<nbr-cite items="${escapeHtml(JSON.stringify(items))}"${inText ? " intext" : ""}>${escapeHtml(shown)}</nbr-cite>`;
  };
  // ::: toc / figures / tables / bibliography / appendices / pagebreak … ":::" — parsed like the export does
  // (markdown-it's container rule): the opening line may follow text directly, have more colons (::::) and up
  // to 3 spaces of indent; it ends at the next line of only colons (as many or more). These directives hold
  // nothing: lines between the opener and the closer are shown as normal text, as the export keeps them.
  function directiveHtml(name, rest) {
    if (name === "bibliography") return "<nbr-bib></nbr-bib>\n";
    if (name === "appendices" || name === "appendix") return `<div class="nbr-appendices">Appendices</div>\n`;
    if (name === "nbr-eqno") return `<nbr-eqno label="${escapeHtml(rest.trim())}"></nbr-eqno>\n`;
    if (name === "pagebreak") return `<div class="nbr-pagebreak">page break</div>\n`;
    if (LIST_KINDS[name]) {
      const attrs = rest.replace(/[{}]/g, " ");
      const title = attrValue(attrs, "title");
      const levels = attrValue(attrs, "levels");
      return `<nbr-list kind="${LIST_KINDS[name]}"${title !== null ? ` heading="${escapeHtml(title)}"` : ""}${
        levels ? ` levels="${escapeHtml(levels)}"` : ""}></nbr-list>\n`;
    }
    return null;
  }
  /** The text of line *n* of a markdown-it block state, without its indentation. */
  function lineAt(state, n) {
    return state.src.slice(state.bMarks[n] + state.tShift[n], state.eMarks[n]);
  }
  /**
   * markdown-it block rule for ::: toc / figures / tables / bibliography / appendices / pagebreak (registered
   * before "fence"; it may interrupt a paragraph). Emits the live element and skips to the closing ::: (lines in
   * between are rendered as normal Markdown); without a closer only the opening line is used. Other directives
   * (figure, grid ...) are left alone.
   */
  function directiveBlock(state, startLine, endLine, silent) {
    if (state.sCount[startLine] - state.blkIndent >= 4) return false;
    const m = /^(:{3,})[ \t]*([A-Za-z][\w-]*)(.*)$/.exec(lineAt(state, startLine));
    if (!m) return false;
    const html = directiveHtml(m[2].toLowerCase(), m[3]);
    if (html === null) return false;                                // figure, grid … : shown as before
    if (silent) return true;
    let close = -1;
    for (let n = startLine + 1; n < endLine; n++) {
      if (state.sCount[n] < state.blkIndent && state.bMarks[n] + state.tShift[n] < state.eMarks[n]) break;
      if (state.sCount[n] - state.blkIndent >= 4) continue;
      const c = /^(:{3,})[ \t]*$/.exec(lineAt(state, n));
      if (c && c[1].length >= m[1].length) { close = n; break; }
    }
    const token = state.push("html_block", "", 0);
    token.content = html;
    token.map = [startLine, startLine + 1];
    if (close < 0) {                                                 // no closer: only the opening line
      state.line = startLine + 1;
      return true;
    }
    const inner = [startLine + 1, close];
    if (inner[0] < inner[1] && state.src.slice(state.bMarks[inner[0]], state.eMarks[inner[1] - 1]).trim()) {
      const oldParent = state.parentType, oldMax = state.lineMax;
      state.parentType = "nbr_directive";
      state.lineMax = close;
      state.md.block.tokenize(state, inner[0], close);
      state.parentType = oldParent;
      state.lineMax = oldMax;
    }
    state.line = close + 1;
    return true;
  }
  // labelled display equations: the label off the $$ line before the math plugin sees it
  md.core.ruler.before("block", "nbr_equation_labels", (state) => { state.src = displayEquationLabels(state.src); });
  md.block.ruler.before("fence", "nbr_directive", directiveBlock, { alt: ["paragraph", "reference", "blockquote", "list"] });
  // [TOC] alone in a paragraph: the contents
  md.core.ruler.push("nbr_toc", (state) => {
    const tokens = state.tokens;
    for (let i = 1; i + 1 < tokens.length; i++) {
      const t = tokens[i];
      if (t.type !== "inline" || tokens[i - 1].type !== "paragraph_open" || tokens[i + 1].type !== "paragraph_close") continue;
      if (t.content.trim() !== "[TOC]") continue;
      const html = new state.Token("html_block", "", 0);
      html.content = `<nbr-list kind="toc"></nbr-list>\n`;
      tokens.splice(i - 1, 3, html);
    }
  });
  md.renderer.rules.nbr_ref = (tokens, idx) => {
    const { label, form } = tokens[idx].meta;
    const shown = textFor(label, form) || "@" + label;
    return `<nbr-ref label="${escapeHtml(label)}" form="${form}">${escapeHtml(shown)}</nbr-ref>`;
  };

  // "{#fig:x width=70%}" after a lone picture, "{#sec:x}" after a heading
  md.core.ruler.push("nbr_attributes", (state) => {
    const tokens = state.tokens;
    for (let i = 1; i < tokens.length; i++) {
      const t = tokens[i];
      if (t.type !== "inline" || !t.children || !t.children.length) continue;
      const kids = t.children;
      const last = kids[kids.length - 1];
      const attrs = last.type === "text" ? /\s*\{([^{}\n]*)\}\s*$/.exec(last.content) : null;
      if (!attrs) continue;
      const prev = tokens[i - 1];
      if (prev.type === "paragraph_open" && kids.length === 2 && kids[0].type === "image" && last.content.trim() === attrs[0].trim()) {
        kids[0].meta = Object.assign({}, kids[0].meta, { nbr: { label: attrId(attrs[1]), width: attrValue(attrs[1], "width") } });
        kids.pop();
      } else if (prev.type === "heading_open") {
        last.content = last.content.slice(0, attrs.index);
        const label = attrId(attrs[1]);
        if (label) {
          const tag = new state.Token("html_inline", "", 0);
          tag.content = `<span class="nbr-label">${escapeHtml(label)}</span>`;
          kids.push(tag);
        }
      }
    }
  });
  // "Table: Caption {#tbl:x}" next to a table -> a numbered caption
  md.core.ruler.push("nbr_table_captions", (state) => {
    const tokens = state.tokens;
    for (let i = 1; i + 1 < tokens.length; i++) {
      const t = tokens[i];
      if (t.type !== "inline" || tokens[i - 1].type !== "paragraph_open" || !t.children || !t.children.length) continue;
      const first = t.children[0];
      if (first.type !== "text" || !/^Table:[ \t]*/.test(first.content)) continue;
      const before = i >= 2 && tokens[i - 2].type === "table_close";
      const after = i + 2 < tokens.length && tokens[i + 2].type === "table_open";
      if (!before && !after) continue;
      first.content = first.content.replace(/^Table:[ \t]*/, "");
      let label = null;
      const last = t.children[t.children.length - 1];
      const attrs = last.type === "text" ? /\s*\{([^{}\n]*)\}\s*$/.exec(last.content) : null;
      if (attrs) {
        label = attrId(attrs[1]);
        last.content = last.content.slice(0, attrs.index);
      }
      const cap = new state.Token("html_inline", "", 0);
      cap.content = label ? `<nbr-cap label="${escapeHtml(label)}" data-fallback="Table: "></nbr-cap>` : "<b>Table: </b>";
      t.children.unshift(cap);
      tokens[i - 1].attrJoin("class", "nbr-table-caption");
    }
  });
  const image = md.renderer.rules.image;
  md.renderer.rules.image = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    let html = image ? image(tokens, idx, options, env, self) : self.renderToken(tokens, idx, options);
    const nbr = token.meta && token.meta.nbr;
    if (!nbr) return html;
    if (nbr.width && /^\d+(\.\d+)?%$/.test(nbr.width)) html = html.replace(/^<img /, `<img style="width:${nbr.width}" `);
    const caption = token.children ? self.renderInline(token.children, options, env) : escapeHtml(token.content);
    const cap = nbr.label ? `<nbr-cap label="${escapeHtml(nbr.label)}"></nbr-cap>` : "";
    return `<span class="nbr-figure">${html}<span class="nbr-caption">${cap}${caption}</span></span>`;
  };
}

/**
 * Called by VS Code when the renderer loads: defines the elements and styles, connects messaging (the extension
 * sends {type: "numbers", labels, citations, bibliography, lists}; every live element updates) and extends VS
 * Code's Markdown renderer with the nbreport plugin, then says "ready" so the extension sends the numbers.
 */
export async function activate(ctx) {
  define();
  styles();
  if (ctx.postMessage) post = (m) => ctx.postMessage(m);
  if (ctx.onDidReceiveMessage) {
    ctx.onDidReceiveMessage((message) => {
      if (!message || message.type !== "numbers") return;
      numbers = message.labels || {};
      citations = message.citations || {};
      bibliography = message.bibliography || [];
      lists = message.lists || null;
      for (const el of live) el.update();
      report();
    });
  }
  const markdownItRenderer = await ctx.getRenderer("vscode.markdown-it-renderer");
  if (!markdownItRenderer) throw new Error("Could not load 'vscode.markdown-it-renderer'");
  markdownItRenderer.extendMarkdownIt((md) => md.use(nbreport));
  if (post) post({ type: "ready" });
}
