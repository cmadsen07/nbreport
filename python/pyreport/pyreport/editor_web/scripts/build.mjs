// Build dist/: the editor bundle, KaTeX's CSS and fonts, and a licence list.
// Run with `npm run build`; the output is committed so the app never needs Node.
import { build } from "esbuild";
import fs from "node:fs";
import path from "node:path";

const root = path.dirname(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")));
const dist = path.join(root, "dist");
fs.rmSync(dist, { recursive: true, force: true });
fs.mkdirSync(path.join(dist, "katex", "fonts"), { recursive: true });

await build({
  entryPoints: [path.join(root, "src", "editor.js")],
  bundle: true, format: "iife", target: "chrome110", minify: true,
  legalComments: "eof", outfile: path.join(dist, "editor.js"), logLevel: "warning",
});

const katex = path.join(root, "node_modules", "katex", "dist");
fs.copyFileSync(path.join(katex, "katex.min.css"), path.join(dist, "katex", "katex.min.css"));
for (const f of fs.readdirSync(path.join(katex, "fonts"))) {
  if (f.endsWith(".woff2")) fs.copyFileSync(path.join(katex, "fonts", f), path.join(dist, "katex", "fonts", f));
}

// licences of everything installed (all bundled code comes from here)
const rows = [];
const walk = (dir) => {
  for (const name of fs.readdirSync(dir)) {
    if (name.startsWith(".")) continue;
    const p = path.join(dir, name);
    if (name.startsWith("@")) { walk(p); continue; }
    const pj = path.join(p, "package.json");
    if (!fs.existsSync(pj)) continue;
    const j = JSON.parse(fs.readFileSync(pj, "utf8"));
    rows.push(`${j.name}@${j.version}\t${typeof j.license === "string" ? j.license : JSON.stringify(j.license)}`);
    if (fs.existsSync(path.join(p, "node_modules"))) walk(path.join(p, "node_modules"));
  }
};
walk(path.join(root, "node_modules"));
rows.sort();
const bad = rows.filter((r) => !/\t(MIT|ISC|BSD-[23]-Clause|Apache-2\.0|0BSD)$/.test(r));
fs.writeFileSync(path.join(dist, "LICENSES.txt"),
  "Third-party packages used to build editor.js (all bundled code is from these):\n\n" + rows.join("\n") + "\n");
if (bad.length) { console.error("Packages with other licences:\n" + bad.join("\n")); process.exit(1); }
console.log(`built dist/ (${rows.length} packages, all permissive licences)`);
