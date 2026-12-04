# nbreport references (VS Code extension)

Live numbers for cross-references in report notebooks, by the same rules as nbreport's Word export:

- `See @fig:setup` shows **Figure 1**, `@tbl:results` **Table 1**, `@sec:intro` **Section 1**, `@eq:power` **(1)**, `@code:load` **Listing 1**; `@fig:x[number]` shows only the number. The numbers change as you add, move and delete figures and tables.
- A reference to a label that does not exist stays `@fig:x`, in red, and the Problems panel warns about it.
- A picture paragraph `![The setup.](images/setup.png){#fig:setup width=60%}` shows the picture 60 % wide with **Figure 1:** The setup. under it; `{#sec:intro}` after a heading is shown as a small label.
- The captions nbreport shows under code-cell outputs (from `#| caption:`) read **Figure 2:** / **Table 1:** with the live number.
- Picture grids (`figure_grid`) are numbered like figures; `@fig:board.a` (or a sub-figure's own label) shows **Figure 3a**.
- `Table: Caption {#tbl:x}` right before or after a Markdown table shows as **Table 1:** Caption.
- `==text==` is shown highlighted.
- Citations `[@lna200-ds]`, `[@a; @b, p. 4]` and `@a` show as **[1]**, **[1], [2, p. 4]** (numbered in citation order, red when the id is not in the reference list; hover for the full entry). `::: bibliography` shows the numbered reference list.
- `::: toc`, `::: figures`, `::: tables` (and `[TOC]`) show the live contents and lists of figures and tables, as the Word export fills them.
- `::: appendices` shows a divider; the level-1 headings after it are numbered A, B … (`@sec:raw` shows **Appendix A**).
- Typing `@` in a Markdown cell lists the labels of the notebook with their numbers, and the reference ids.
- A cell's own numbers appear in its status bar ("Figure 2 · fig:gain"), which is also where labelled code cells show theirs.

Plain JavaScript, no build step and no dependencies:

| File | What |
|---|---|
| `numbering.js` | The numbering rules (no VS Code; tested with Node) |
| `extension.js` | Reads the notebook, sends the numbers to the renderer, completion, warnings, status bar |
| `renderer.js` | Extends VS Code's Markdown renderer for notebook cells: draws the references and captions |
| `package.json` | The extension's manifest |

The reference list is read by the report's own Python (`python -m nbreport references`, run locally with the Python from `python.defaultInterpreterPath` or the `nbreport.python` setting); it is read again when the front matter or a `references.yaml`/`.bib` file changes.

Install it with `python -m nbreport install-extension` (it builds a `.vsix` and runs `code --install-extension`), then reload VS Code. Nothing is downloaded and nothing goes to the Marketplace.

Folders must be trusted (VS Code asks when you open one): in an untrusted folder VS Code strips the extension's elements from Markdown and the references stay as written.

Tests: `node test/numbering.test.js`; `nbreport/tests/test_vscode_extension.py` also checks that the numbering matches the Word export and, with `NBREPORT_TEST_VSCODE=1`, runs `test/suite.js` inside a real VS Code.
