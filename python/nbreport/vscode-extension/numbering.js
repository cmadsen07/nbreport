// Numbering of a report notebook, by the same rules as the Word export
// (nbreport/convert.py + pyreport/model/structure.py), so the notebook and the
// report always agree.  Plain functions, no VS Code: tested with Node.
//
// Numbered things, in document order:
//   headings                          # Title {#sec:x}            "Section 1.2" (only labelled ones can be referenced)
//   picture paragraphs                ![Caption](images/a.png){#fig:x}   "Figure n" (numbered with a caption or a label)
//   display equations                 $$ ... $$ {#eq:x}           "(n)"
//   code cells with option lines      #| label: fig:x / tbl:x / code:x   "Figure n" / "Table n" / "Listing n"
//   measurement_table() / sheet()     outputs with a caption are numbered even without a label
//   figure_grid() / table()           likewise; a grid's pictures are fig:x.a, fig:x.b … ("Figure 3a")
//                                     and also have the sub-labels given to figure_grid(labels=...)
//   markdown tables                   with a paragraph "Table: Caption {#tbl:x}" right before or after
//   ::: appendices                    the level-1 headings after it are "Appendix A", "Appendix B" … (A.1 below)
//   ::: bibliography                  the reference list; the export puts a "References" heading in front of it
//                                     when the text before it is not a heading (that heading is numbered too)
//   ::: toc / ::: figures / ::: tables (also [TOC])   the contents and lists of figures and tables: shown from
//                                     `lists` ({toc, fig, tbl, code}), like the Word export fills its TOC fields
// Citations [@key] / @key (not sec:/fig:/… labels) are numbered [1], [2] … in the order they are first cited.
"use strict";

const PREFIXES = ["sec", "fig", "tbl", "eq", "code"];
const FORMATS = { fig: "Figure {n}", tbl: "Table {n}", eq: "({n})", code: "Listing {n}", sec: "Section {n}",
                  appendix: "Appendix {n}" };
const KIND_NAMES = { fig: "Figure", tbl: "Table", eq: "Equation", code: "Listing", sec: "Section" };
const MEASUREMENT_MIME = "application/vnd.nbreport.measurement+json";
const SHEET_MIME = "application/vnd.nbreport.sheet+json";
const GRID_MIME = "application/vnd.nbreport.grid+json";
const TABLE_MIME = "application/vnd.nbreport.table+json";
const CAPTION_MIME = "application/vnd.nbreport.caption+json";   // the caption nbreport shows in the notebook
const SPECIAL = [MEASUREMENT_MIME, SHEET_MIME, GRID_MIME, TABLE_MIME];
const TABLE_CAPTION = /^Table:[ \t]*([\s\S]*?)[ \t]*(?:\{([^{}\n]*)\})?\s*$/;
const TABLE_RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const ID_RE = /^[A-Za-z_][A-Za-z0-9_:.\-]{0,99}$/;
const FIGURE_PARA = /^!\[((?:[^\]\\]|\\.)*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)(?:\{([^{}\n]*)\})?\s*$/;
const OPTION = /^#\|\s*([A-Za-z_][\w-]*)\s*:\s*(.*?)\s*$/;

/**
 * True if *value* is a cross-reference label: a known prefix (sec, fig, tbl, eq, code), a colon, then letters,
 * digits, _ : . - (not ending in . : -). Same rule as pyreport.model.attrs.is_label.
 */
function isLabel(value) {
  return !!value && ID_RE.test(value) && !/[.:\-]$/.test(value) && value.includes(":") &&
    PREFIXES.includes(value.split(":")[0]);
}

/** The id of an attribute block's inside: "#fig:x width=70%" -> "fig:x". */
function attrId(text) {
  const m = /(?:^|\s)#([^\s}]+)/.exec(text || "");
  return m ? m[1] : null;
}

/** "#| key: value" lines at the top of a code cell. */
function cellOptions(source) {
  const opts = {};
  for (const line of source.split("\n")) {
    const m = OPTION.exec(line);
    if (!m) break;
    opts[m[1].toLowerCase()] = m[2].trim().replace(/^"|"$/g, "");
  }
  return opts;
}

/** Markdown with fenced code blocks blanked (same length, so positions stay). */
function withoutFences(text) {
  return text.replace(/^(```+|~~~+)[^\n]*\n[\s\S]*?^\1[ \t]*$/gm, (m) => m.replace(/[^\n]/g, " "));
}

/** 1 -> "A", 27 -> "AA" (as Word numbers appendices). */
function appendixLetter(k) {
  if (k <= 0) return "0";
  return String.fromCharCode(65 + (k - 1) % 26).repeat(Math.floor((k - 1) / 26) + 1);
}

/** The numbered blocks of a markdown cell, in order: [{type, level?, label, caption, pos, afterHeading?}]. */
function markdownBlocks(text) {
  const src = withoutFences(text);
  const out = [];
  // ::: appendices / ::: bibliography
  const directiveRe = /^ {0,3}:{3,}[ \t]*(appendices|appendix|bibliography)\b/gm;  // as the export (markdown-it container)
  let d;
  while ((d = directiveRe.exec(src))) {
    const kind = d[1] === "bibliography" ? "bibliography" : "appendices";
    const before = src.slice(0, d.index).trim().split("\n").pop() || "";
    out.push({ type: kind, pos: d.index, afterHeading: before.startsWith("#"), firstInCell: !src.slice(0, d.index).trim() });
  }
  // headings
  const headingRe = /^(#{1,6})[ \t]+(.*?)[ \t]*$/gm;
  let m;
  while ((m = headingRe.exec(src))) {
    let title = m[2].replace(/[ \t]+#+[ \t]*$/, "");
    let label = null;
    const attrs = /[ \t]*\{([^{}\n]*)\}$/.exec(title);
    if (attrs) {
      label = attrId(attrs[1]);
      title = title.slice(0, attrs.index);
    }
    out.push({ type: "heading", level: m[1].length, label, caption: title.trim(), pos: m.index });
  }
  // picture paragraphs (a paragraph that is only a picture)
  const paraRe = /(?:^|\n[ \t]*\n)([\s\S]*?)(?=\n[ \t]*\n|$)/g;
  while ((m = paraRe.exec(src))) {
    const para = m[1].trim();
    const pm = FIGURE_PARA.exec(para);
    if (pm) {
      out.push({ type: "figure", label: attrId(pm[3]), caption: pm[1].trim(), pos: m.index + m[0].indexOf(m[1]) });
    }
    if (m[0].length === 0) paraRe.lastIndex++;
  }
  // tables with a "Table: Caption {#tbl:x}" paragraph right before or after them
  const paras = [];
  const splitRe = /(?:^|\n[ \t]*\n)([\s\S]*?)(?=\n[ \t]*\n|$)/g;
  while ((m = splitRe.exec(src))) {
    if (m[1].trim()) paras.push({ text: m[1].trim(), pos: m.index + m[0].indexOf(m[1]) });
    if (m[0].length === 0) splitRe.lastIndex++;
  }
  /** True if a paragraph is a pipe table (header row and a ---|--- rule). */
  const isTable = (t) => { const l = t.split("\n"); return l.length >= 2 && l[0].includes("|") && TABLE_RULE.test(l[1]) && l[1].includes("-"); };
  const taken = new Set();   // a table has one caption: the first one found, like the export
  for (let k = 0; k < paras.length; k++) {
    const cap = TABLE_CAPTION.exec(paras[k].text);
    if (!cap) continue;
    const before = k > 0 && !taken.has(k - 1) && isTable(paras[k - 1].text) && !isTable(paras[k].text);
    const after = !before && k + 1 < paras.length && isTable(paras[k + 1].text);
    if (!before && !after) continue;
    const t = before ? k - 1 : k + 1;
    taken.add(t);
    out.push({ type: "table", label: attrId(cap[2]), caption: cap[1].trim(), pos: paras[t].pos });
    if (after) k++;
  }
  // display equations with a label
  const eqRe = /\$\$([\s\S]+?)\$\$[ \t]*(?:\{([^{}\n]*)\})?/g;
  while ((m = eqRe.exec(src))) {
    out.push({ type: "equation", label: attrId(m[2]), caption: m[1].trim().slice(0, 60), pos: m.index });
  }
  return out.sort((a, b) => a.pos - b.pos);
}

/**
 * nbreport's own outputs of a code cell (measurement table, sheet, grid, table), recognised by their MIME types;
 * captions shown in the notebook are skipped. Each becomes a numbered block like in the export.
 */
function specialOutputs(cell) {
  const out = [];
  for (const o of cell.outputs || []) {
    if (!o.data || o.data[CAPTION_MIME]) continue;
    if (o.data[MEASUREMENT_MIME]) out.push({ kind: "measurement", spec: o.data[MEASUREMENT_MIME] });
    else if (o.data[SHEET_MIME]) out.push({ kind: "sheet", spec: o.data[SHEET_MIME] });
    else if (o.data[GRID_MIME]) out.push({ kind: "grid", spec: o.data[GRID_MIME] });
    else if (o.data[TABLE_MIME]) out.push({ kind: "table", spec: o.data[TABLE_MIME] });
  }
  return out;
}

/**
 * True if a code cell has an ordinary output (a plot, text, a DataFrame), which makes the cell a figure/table when
 * it has a label.
 */
function hasPlainOutput(cell) {
  return (cell.outputs || []).some((o) => !o.data || !(SPECIAL.some((mime) => o.data[mime]) || o.data[CAPTION_MIME]));
}

/** A caption format ("Fig. {n}", "Figure {chapter}-{n}") with the number and the chapter filled in. */
function formatText(fmt, n, chapter) {
  return String(fmt || "{n}").split("{n}").join(n).split("{chapter}").join(chapter);
}

/** The kind a label numbers ("fig", "tbl", "eq", "code"), or null for section labels and non-labels. */
function kindFromLabel(label) {
  if (!isLabel(label)) return null;
  const prefix = label.split(":")[0];
  return prefix === "sec" ? null : prefix;
}

/**
 * Number a notebook the way the Word export does (pyreport.model.structure). *cells*: [{kind: "markdown"|"code",
 * source, outputs: [{data: {mime: value}}], tags?}].
 *
 * Returns {labels: {label: {text, number, kind, kindName, caption, cell}}, cells: [[label, ...] per cell],
 * citations: {key: number in order of first use}, lists: {toc: [{level, number, text, appendix, label}],
 * fig: [{text, label}], tbl: [...], code: [...]}}. Headings, appendices (::: appendices), figures, tables,
 * equations and listings are numbered; a "References" heading is counted where the export adds one.
 * *numbering* (from the report's template profile, as `python -m nbreport references --json` gives it):
 * {formats: {fig: "Fig. {n}", ...}, chapters: true for "Figure 2.1"}; the default words without it.
 */
function computeNumbers(cells, numbering) {
  const formats = Object.assign({}, FORMATS, (numbering && numbering.formats) || {});
  const chapters = !!(numbering && numbering.chapters);
  let heading = [0, 0, 0, 0, 0, 0];
  let appendix = false;
  let lastWasHeading = false;
  let sawBibliography = false;               // the exported text so far ends with a heading
  const citations = {};                     // key -> "1", "2" … in citation order
  /** The current chapter number as text (the appendix letter after ::: appendices). */
  const chapter = () => (appendix ? appendixLetter(heading[0]) : String(heading[0]));
  const seq = {};
  const labels = {};
  const duplicates = [];                    // { label, cell, first }: a label used again (the first one counts)
  const perCell = cells.map(() => []);
  const lists = { toc: [], fig: [], tbl: [], code: [] };
  /**
   * Count a level-1 heading the export adds itself ("References" before an automatic reference list) and put it
   * in the contents.
   */
  const heading1 = (title) => {
    heading[0] += 1;
    for (let k = 1; k < 6; k++) heading[k] = 0;
    if (chapters) for (const k of Object.keys(seq)) seq[k] = 0;
    lists.toc.push({ level: 1, number: chapter(), text: title, appendix: appendix });
  };

  /**
   * Give the next number of *kind* to a block: records "Figure 3" for its label, the cell it is in, and its
   * entry in the list of figures/tables.
   */
  const number = (kind, label, caption, index) => {
    seq[kind] = (seq[kind] || 0) + 1;
    const n = chapters && heading[0] ? chapter() + "." + seq[kind] : String(seq[kind]);
    const text = formatText(formats[kind], n, chapter());
    if (lists[kind]) lists[kind].push({ text: text + (caption ? ": " + caption : ""), label: isLabel(label) ? label : null });
    if (isLabel(label) && labels[label]) {
      duplicates.push({ label, cell: index, first: labels[label].cell });  // the export gives it a new id
    } else if (isLabel(label)) {
      labels[label] = { text, number: n, kind, kindName: KIND_NAMES[kind], caption: caption || "", cell: index };
      perCell[index].push(label);
    }
    return { text, number: n };
  };
  // the pictures of a grid: fig:x.a -> "Figure 3a", and their own labels
  const subFigures = (label, spec, numbered, index) => {
    if (!isLabel(label)) return;
    (spec.images || []).forEach((im, k) => {
      const letter = String.fromCharCode(97 + k);
      const info = { text: numbered.text + letter, number: numbered.number + letter, kind: "fig", kindName: "Figure",
                     caption: im.caption || "", cell: index };
      labels[label + "." + letter] = info;
      if (isLabel(im.label) && !labels[im.label]) {
        labels[im.label] = info;
        perCell[index].push(im.label);
      }
    });
  };

  cells.forEach((cell, index) => {
    const source = cell.source || "";
    if (cell.kind === "markdown") {
      for (const key of findCitations(source)) {
        if (!(key in citations)) citations[key] = String(Object.keys(citations).length + 1);
      }
      const blocks = markdownBlocks(source);
      for (const b of blocks) {
        if (b.type === "appendices") {
          appendix = true;
          heading = [0, 0, 0, 0, 0, 0];
          if (chapters) for (const k of Object.keys(seq)) seq[k] = 0;
        } else if (b.type === "bibliography") {
          sawBibliography = true;
          if (!(b.afterHeading || (b.firstInCell && lastWasHeading))) heading1("References");  // added by the export
        } else if (b.type === "heading") {
          heading[b.level - 1] += 1;
          for (let k = b.level; k < 6; k++) heading[k] = 0;
          if (b.level === 1 && chapters) for (const k of Object.keys(seq)) seq[k] = 0;
          lists.toc.push({ level: b.level, number: [chapter()].concat(heading.slice(1, b.level)).join("."),
                           text: b.caption, appendix, label: isLabel(b.label) ? b.label : null });
          if (isLabel(b.label) && b.label.startsWith("sec:") && labels[b.label]) {
            duplicates.push({ label: b.label, cell: index, first: labels[b.label].cell });
          } else if (isLabel(b.label) && b.label.startsWith("sec:")) {
            const n = [chapter()].concat(heading.slice(1, b.level)).join(".");
            const fmt = appendix ? formats.appendix : formats.sec;
            labels[b.label] = { text: formatText(fmt, n, chapter()), number: n, kind: "sec",
                                kindName: appendix ? "Appendix" : "Section", caption: b.caption, cell: index };
            perCell[index].push(b.label);
          }
        } else if (b.type === "figure") {
          const kind = b.label ? kindFromLabel(b.label) : (b.caption ? "fig" : null);
          if (kind) number(kind, b.label, b.caption, index);
        } else if (b.type === "table") {
          const kind = b.label ? kindFromLabel(b.label) : (b.caption ? "tbl" : null);
          if (kind) number(kind, b.label, b.caption, index);
        } else if (b.type === "equation") {
          const kind = kindFromLabel(b.label);
          if (kind) number(kind, b.label, b.caption, index);
        }
      }
      if (source.trim()) {
        const lines = withoutFences(source).trim().split("\n");
        lastWasHeading = /^#{1,6}[ \t]/.test(lines[lines.length - 1]);
      }
      return;
    }
    if (cell.kind !== "code") return;
    const opts = cellOptions(source);
    if (["false", "no", "0"].includes((opts.export || "").toLowerCase()) || (cell.tags || []).includes("remove-cell")) return;
    if ((cell.outputs || []).length || opts.show === "code" || opts.show === "code+output") lastWasHeading = false;
    let label = isLabel(opts.label) ? opts.label : null;
    if (label && labels[label]) {
      // as the export: a code cell whose label is taken is exported without it (its caption is not numbered)
      duplicates.push({ label, cell: index, first: labels[label].cell });
      label = null;
    }
    const caption = opts.caption || "";
    const special = specialOutputs(cell);
    // a caption may cite: counted where the export puts the caption (with the cell's first output)
    const citeCaption = () => {
      for (const key of findCitations(caption)) {
        if (!(key in citations)) citations[key] = String(Object.keys(citations).length + 1);
      }
    };
    if (special.length) {
      citeCaption();
      special.forEach((s, k) => {
        const lab = k === 0 ? label : null;
        const cap = k === 0 ? caption : "";
        let kind = lab ? kindFromLabel(lab) : null;
        if (!lab && cap) {
          kind = s.kind === "grid" ? "fig" : (s.kind === "measurement" || s.kind === "table") ? "tbl" :
            ((s.spec.chart || s.spec.as === "image") ? "fig" : "tbl");
        }
        if (kind) {
          const numbered = number(kind, lab, cap, index);
          if (s.kind === "grid" && kind === "fig") subFigures(lab, s.spec || {}, numbered, index);
        }
      });
      return;
    }
    const show = opts.show;
    if (show === "none") return;
    if (!hasPlainOutput(cell) && show !== "code" && show !== "code+output") return;  // not in the report
    citeCaption();
    const kind = kindFromLabel(label);
    if (kind) number(kind, label, caption, index);
  });
  // citations but no ::: bibliography: the export adds the list, with its heading, before the appendices
  if (Object.keys(citations).length && !sawBibliography) {
    const at = lists.toc.findIndex((e) => e.appendix);
    const n = lists.toc.filter((e) => e.level === 1 && !e.appendix).length + 1;
    lists.toc.splice(at < 0 ? lists.toc.length : at, 0, { level: 1, number: String(n), text: "References", appendix: false });
  }
  return { labels, cells: perCell, citations, lists, duplicates };
}

/** Citation keys in markdown text, in order: [@a; @b, p. 4] and @a (not labels, not e-mail addresses). */
function findCitations(text) {
  return findCitationSpans(text).flatMap((c) => c.keys);
}

/** [{keys, start, end}] of the citations in markdown text (positions of each key: keyRanges). */
function findCitationSpans(text) {
  let src = withoutFences(text);
  src = src.replace(/(`+)[^`\n][\s\S]*?\1/g, (m) => m.replace(/[^\n]/g, " "));
  src = src.replace(/\$\$[\s\S]*?\$\$|\$[^$\n]+\$/g, (m) => m.replace(/[^\n]/g, " "));
  const out = [];
  /** The citation key at the start of *s* (trailing . : - removed), or null. */
  const keyAt = (s) => { const m = /^[A-Za-z0-9_][A-Za-z0-9_:.\-]*/.exec(s); if (!m) return null; const k = m[0].replace(/[.:\-]+$/, ""); return k || null; };
  const re = /\[@[^\]\n]*\]|@/g;
  let m;
  while ((m = re.exec(src))) {
    const start = m.index;
    if (m[0] === "@") {
      if (start > 0 && /[A-Za-z0-9_@\\]/.test(src[start - 1])) continue;
      const key = keyAt(src.slice(start + 1));
      if (!key || isLabel(key) || src[start - 1] === "[") continue;
      out.push({ keys: [key], ranges: [[start + 1, start + 1 + key.length]], start, end: start + 1 + key.length });
      continue;
    }
    if (/\]\{/.test(src.slice(start + m[0].length - 1, start + m[0].length + 1))) continue;   // [@x]{.bold}: a span
    const keys = [], ranges = [];
    const inner = m[0].slice(1, -1);
    let ok = true, offset = start + 1;
    for (const part of inner.split(";")) {
      const lead = part.length - part.trimStart().length;
      const p = part.trimStart();
      const key = p.startsWith("@") ? keyAt(p.slice(1)) : null;
      if (!key) { ok = false; break; }
      if (!isLabel(key)) { keys.push(key); ranges.push([offset + lead + 1, offset + lead + 1 + key.length]); }
      offset += part.length + 1;
    }
    if (ok && keys.length) out.push({ keys, ranges, start, end: start + m[0].length });
  }
  return out;
}

/**
 * Cross-references in markdown text: [{label, form, start, end}] (form: "default" | "page" | "number").
 * Code spans and fenced code are skipped; "@fig:x." does not take the full stop.
 */
function findRefs(text) {
  let src = withoutFences(text);
  src = src.replace(/(`+)[^`\n][\s\S]*?\1/g, (m) => m.replace(/[^\n]/g, " "));
  const out = [];
  const re = /(^|[^\w@\\])\[?@((?:sec|fig|tbl|eq|code):[A-Za-z0-9_][A-Za-z0-9_:.\-]*)(\[(page|number)\])?\]?/g;
  let m;
  while ((m = re.exec(src))) {
    let label = m[2];
    const full = label;
    while (/[.:\-]$/.test(label)) label = label.slice(0, -1);   // "See @fig:x." -> fig:x
    const start = src.indexOf("@", m.index + m[1].length);       // the span is "@label"
    const form = m[4] && label === full ? m[4] : "default";
    out.push({ label, form, start, end: start + 1 + label.length });
  }
  return out;
}

/** What a reference shows: "Figure 1", "1" (number form), "Figure 1 (page)". */
function refText(info, form) {
  if (!info) return null;
  if (form === "number") return info.number;
  if (form === "page") return info.text + " (page)";
  return info.text;
}

module.exports = { computeNumbers, findRefs, findCitations, findCitationSpans, refText, markdownBlocks, cellOptions,
                   isLabel, attrId, appendixLetter, FORMATS,
                   MEASUREMENT_MIME, SHEET_MIME, GRID_MIME, TABLE_MIME, CAPTION_MIME };
