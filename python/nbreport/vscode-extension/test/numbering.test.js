// node test/numbering.test.js  (no test framework needed)
"use strict";
const assert = require("assert");
const { computeNumbers, findRefs, findCitations, refText, markdownBlocks, cellOptions } = require("../numbering");

const M = "application/vnd.nbreport.measurement+json";
const S = "application/vnd.nbreport.sheet+json";
const md = (source) => ({ kind: "markdown", source, outputs: [] });
const code = (source, outputs = [{ data: { "text/plain": "1" } }]) => ({ kind: "code", source, outputs });
let passed = 0;
function test(name, fn) {
  fn();
  passed++;
  console.log("ok  " + name);
}

test("cell options", () => {
  assert.deepStrictEqual(cellOptions('#| label: fig:gain\n#| caption: "Gain."\nx = 1\n#| later: no'),
                         { label: "fig:gain", caption: "Gain." });
});

test("markdown blocks in order, fences ignored", () => {
  const b = markdownBlocks("# Intro {#sec:intro}\n\n![The setup.](images/s.png){#fig:setup width=70%}\n\n" +
                           "```\n# not a heading\n![x](y.png){#fig:no}\n```\n\n$$ E = mc^2 $$ {#eq:e}\n\n## Sub");
  assert.deepStrictEqual(b.map((x) => [x.type, x.label]),
                         [["heading", "sec:intro"], ["figure", "fig:setup"], ["equation", "eq:e"], ["heading", null]]);
  assert.strictEqual(b[1].caption, "The setup.");
});

test("numbering like the export", () => {
  const r = computeNumbers([
    md("# Intro {#sec:intro}\n\nSee @fig:setup.\n\n![The setup.](images/s.png){#fig:setup}"),
    code("#| export: false\nimport numpy"),
    code("import math", []),                                             // no output: not in the report
    code("#| label: fig:gain\n#| caption: Gain.\nplot()", [{ data: { "image/png": "..." } }]),
    code("#| label: fig:none\nx = 1", []),                               // labelled but no output: not exported
    md("## Results {#sec:res}\n\n![Uncaptioned](a.png)\n\n![](b.png)\n\n$$ x $$ {#eq:x}\n\n$$ y $$"),
    code("#| label: tbl:m\n#| caption: Limits.\nmeasurement_table(df)", [{ data: { [M]: { roles: [] } } }]),
    code("#| caption: Lab range.\nsheet(...)", [{ data: { [S]: { path: "d.xlsx", range: "A1:B2", as: "table" } } }]),
    code("#| caption: Lab chart.\nsheet(..., chart=1)", [{ data: { [S]: { path: "d.xlsx", chart: "1", as: "image" } } }]),
    code("#| label: code:load\n#| show: code\nload()", []),
    code("#| label: tbl:sheet2\nsheet(...)", [{ data: { [S]: { path: "d.xlsx", as: "image" } } }]),
    md("# Second {#sec:two}"),
  ]);
  const t = (k) => r.labels[k] && r.labels[k].text;
  assert.strictEqual(t("sec:intro"), "Section 1");
  assert.strictEqual(t("fig:setup"), "Figure 1");
  assert.strictEqual(t("fig:gain"), "Figure 2");
  assert.strictEqual(t("fig:none"), undefined);
  assert.strictEqual(t("sec:res"), "Section 1.1");
  // "Uncaptioned" has a caption (its alt text): Figure 3; the empty one is not numbered
  assert.strictEqual(t("eq:x"), "(1)");
  assert.strictEqual(t("tbl:m"), "Table 1");
  // the captioned sheet range is Table 2, the chart Figure 4 (both unlabelled)
  assert.strictEqual(t("code:load"), "Listing 1");
  assert.strictEqual(t("tbl:sheet2"), "Table 3");                      // the label decides, not as=image
  assert.strictEqual(t("sec:two"), "Section 2");
  assert.deepStrictEqual(r.cells[0], ["sec:intro", "fig:setup"]);
  assert.strictEqual(r.labels["fig:gain"].caption, "Gain.");
});

test("references found, code skipped, full stops not taken", () => {
  const refs = findRefs("See @fig:setup. And [@tbl:m], @eq:x[number], @fig:a[page] and `@fig:code`.\n" +
                        "```\n@fig:fenced\n```\nmail@fig:no and \\@fig:escaped and @iec61000 [@smith2020]");
  assert.deepStrictEqual(refs.map((r) => [r.label, r.form]),
                         [["fig:setup", "default"], ["tbl:m", "default"], ["eq:x", "number"], ["fig:a", "page"]]);
  const text = "See @fig:setup.";
  const r = findRefs(text)[0];
  assert.strictEqual(text.slice(r.start, r.end), "@fig:setup");
});

test("reference text", () => {
  const info = { text: "Figure 2", number: "2" };
  assert.strictEqual(refText(info, "default"), "Figure 2");
  assert.strictEqual(refText(info, "number"), "2");
  assert.strictEqual(refText(undefined, "default"), null);
});

test("picture grids, tables, markdown table captions; notebook captions are not outputs", () => {
  const G = "application/vnd.nbreport.grid+json", T = "application/vnd.nbreport.table+json";
  const CAP = { data: { "application/vnd.nbreport.caption+json": { label: "fig:x", caption: "c" } } };
  const r = computeNumbers([
    code("#| label: fig:board\n#| caption: Board.\nfigure_grid(...)",
         [{ data: { [G]: { cols: 2, images: [{ caption: "Top" }, { caption: "Gain", label: "fig:gain" }] } } }, CAP]),
    md("Table: Typed. {#tbl:md}\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\nTable: second caption, ignored {#tbl:no}"),
    code("#| label: tbl:t\n#| caption: T.\ntable(df)", [CAP, { data: { [T]: { columns: ["a"], rows: [] } } }]),
    code("#| caption: Uncaptioned grid gets a number.\nfigure_grid(...)", [{ data: { [G]: { images: [{}] } } }]),
    code("#| label: fig:onlycap\nx = 1", [CAP]),                        // only a notebook caption: not exported
    md("| A |\n|---|\n| 1 |\n\nTable: After. {#tbl:after}"),
    code("#| label: fig:plot\nplot()", [{ data: { "image/png": "..." } }]),
  ]);
  const t = (k) => r.labels[k] && r.labels[k].text;
  assert.strictEqual(t("fig:board"), "Figure 1");
  assert.strictEqual(t("fig:board.a"), "Figure 1a");
  assert.strictEqual(t("fig:board.b"), "Figure 1b");
  assert.strictEqual(t("fig:gain"), "Figure 1b");
  assert.strictEqual(t("tbl:md"), "Table 1");
  assert.strictEqual(t("tbl:no"), undefined);
  assert.strictEqual(t("tbl:t"), "Table 2");
  assert.strictEqual(t("fig:onlycap"), undefined);
  assert.strictEqual(t("tbl:after"), "Table 3");
  assert.strictEqual(t("fig:plot"), "Figure 3");                      // the uncaptioned-label grid was Figure 2
  assert.deepStrictEqual(r.cells[0], ["fig:board", "fig:gain"]);
});

test("citations in citation order, not labels or e-mail addresses", () => {
  assert.deepStrictEqual(findCitations("See [@ds-amp; @iec61000, p. 4], @iec61000 and @fig:x. Mail a@b.com. `@code` [@fig:y]"),
                         ["ds-amp", "iec61000", "iec61000"]);
  const r = computeNumbers([md("A [@b]."), md("Then @a and [@b]."), md("```\n@c\n```")]);
  assert.deepStrictEqual(r.citations, { b: "1", a: "2" });
});

test("appendices and the References heading like the export", () => {
  const r = computeNumbers([
    md("# Intro {#sec:intro}\n\nText."),
    md("::: bibliography\n:::"),                                       // the export adds "# References" (chapter 2)
    md("# Results {#sec:res}"),
    md("# Sources\n\n::: bibliography\n:::"),                          // has its own heading: chapter 4
    md("::: appendices\n:::\n\n# Raw data {#sec:raw}\n\n## Sweep {#sec:sweep}"),
    md("# Photos {#sec:photos}"),
  ]);
  const t = (k) => r.labels[k].text;
  assert.strictEqual(t("sec:res"), "Section 3");
  assert.strictEqual(t("sec:raw"), "Appendix A");
  assert.strictEqual(t("sec:sweep"), "Appendix A.1");
  assert.strictEqual(r.labels["sec:sweep"].number, "A.1");
  assert.strictEqual(t("sec:photos"), "Appendix B");
  const r2 = computeNumbers([md("# References"), md("::: bibliography\n:::"), md("# Next {#sec:n}")]);
  assert.strictEqual(r2.labels["sec:n"].text, "Section 2");              // the heading is in the cell before
});

test("contents and lists of figures and tables, like the export", () => {
  const r = computeNumbers([
    md("::: toc\n:::\n\n::: figures\n:::"),
    md("# Intro\n\n![A pic.](a.png){#fig:a}\n\nCited [@x].\n\n## Sub"),
    code("#| label: tbl:t\n#| caption: Values.\nt", [{ data: { "application/vnd.nbreport.table+json": {} } }]),
    md("::: appendices\n:::\n\n# Raw\n\n![Raw pic.](b.png)"),
  ]);
  assert.deepStrictEqual(r.lists.toc.map((e) => [e.level, e.number, e.text]),
                         [[1, "1", "Intro"], [2, "1.1", "Sub"], [1, "2", "References"], [1, "A", "Raw"]]);
  assert.deepStrictEqual(r.lists.fig.map((e) => e.text), ["Figure 1: A pic.", "Figure 2: Raw pic."]);
  assert.deepStrictEqual(r.lists.tbl.map((e) => e.text), ["Table 1: Values."]);
});

test("directive fences like the export: more colons, indent, right after text", () => {
  const r = computeNumbers([md("# Intro"), md("Text before.\n:::: appendices\n::::\n\n# Raw {#sec:raw}")]);
  assert.strictEqual(r.labels["sec:raw"].text, "Appendix A");
  const r2 = computeNumbers([md("# Intro"), md("  ::: appendix\n  :::\n\n# More {#sec:more}")]);
  assert.strictEqual(r2.labels["sec:more"].text, "Appendix A");
});

test("the template profile's caption words and chapter numbers", () => {
  const cells = [md("# One"), md("![A.](a.png){#fig:a}"), md("# Two {#sec:two}\n\n![B.](b.png){#fig:b}"),
                 md("::: appendices\n:::\n\n# Data\n\n![C.](c.png){#fig:c}")];
  const plain = computeNumbers(cells);
  assert.deepStrictEqual(["fig:a", "fig:b", "fig:c"].map((l) => plain.labels[l].text), ["Figure 1", "Figure 2", "Figure 3"]);
  const r = computeNumbers(cells, { formats: { fig: "Fig. {n}", sec: "Chapter {n}" }, chapters: true });
  assert.deepStrictEqual(["fig:a", "fig:b", "fig:c"].map((l) => r.labels[l].text), ["Fig. 1.1", "Fig. 2.1", "Fig. A.1"]);
  assert.strictEqual(r.labels["fig:b"].number, "2.1");
  assert.strictEqual(r.labels["sec:two"].text, "Chapter 2");
  assert.deepStrictEqual(r.lists.fig.map((e) => e.text), ["Fig. 1.1: A.", "Fig. 2.1: B.", "Fig. A.1: C."]);
});

test("a citation in a code cell's caption is numbered where the caption is", () => {
  const png = [{ data: { "image/png": "x" } }];
  const r = computeNumbers([md("See [@b]."), code("#| label: fig:p\n#| caption: As in [@a] and @fig:p.\nplot()", png),
                            code("#| caption: Not exported [@c].\nx", []), md("Also [@a].")]);
  assert.deepStrictEqual(r.citations, { b: "1", a: "2" });
});

test("a label used twice: the first counts, a code cell loses it (as the export)", () => {
  const png = [{ data: { "image/png": "x" } }];
  const r = computeNumbers([code("#| label: fig:twice\n#| caption: First.\nplot()", png),
                            code("#| label: fig:twice\n#| caption: Second.\nplot()", png),
                            md("![Third.](c.png){#fig:twice}"), md("See @fig:twice.")]);
  assert.strictEqual(r.labels["fig:twice"].text, "Figure 1");
  assert.strictEqual(r.labels["fig:twice"].cell, 0);
  assert.deepStrictEqual(r.duplicates.map((d) => [d.cell, d.first]), [[1, 0], [2, 0]]);
  assert.deepStrictEqual(r.lists.fig.map((e) => e.text), ["Figure 1: First.", "Figure 2: Third."]);
});

test("labelled display equations reach VS Code's math without the label (renderer)", () => {
  const fs = require("fs"), vm = require("vm"), path = require("path");
  const src = fs.readFileSync(path.join(__dirname, "..", "renderer.js"), "utf8").replace(/^export /gm, "");
  const ctx = { HTMLElement: class {}, customElements: { get() { return true; }, define() {} }, document: {} };
  vm.createContext(ctx);
  vm.runInContext(src + "\nthis.f = displayEquationLabels;", ctx);
  const f = ctx.f;
  assert.strictEqual(f("$$F = \\frac{a}{b}$$ {#eq:friis}\n\nSee @eq:friis."),
                     "$$F = \\frac{a}{b}$$\n\n::: nbr-eqno eq:friis\n:::\n\n\nSee @eq:friis.");
  assert.strictEqual(f("$$\nP = U I\n$$ {#eq:multi}"), "$$\nP = U I\n$$\n\n::: nbr-eqno eq:multi\n:::\n");
  for (const same of ["$$a^2$$", "It costs $5 and $10.", "```\n$$x$$ {#eq:code}\n```", "Inline $x$ {#eq:no} text"]) {
    assert.strictEqual(f(same), same);
  }
});

console.log("%d tests passed", passed);
