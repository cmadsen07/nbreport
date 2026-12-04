# Pictures and sketches

## Adding pictures

- **Paste** a screenshot or a copied picture with **Ctrl+V**, or **drop** an image file on the page. It becomes a figure with a caption line.
- **Insert ▸ Picture…** (or `/picture`) picks a file: PNG, JPEG, GIF, BMP, WebP or SVG (up to 50 MB).
- The original is stored inside the `.pyreport` file, once, however often it is used.
- Click the caption line to type a caption; the figure is then numbered ("Figure 1"). Give it a `fig:` label with **Ctrl+L** to reference it.
- Width: set in the source view as `{width=50%}` after the picture (a percentage of the text width).

## Annotating

Double-click a picture to open the annotation editor.

| Tool | Does |
|---|---|
| Select | Click a shape to select it; drag to move it; **Delete** removes it |
| Arrow, Line | Drag from start to end |
| Rectangle, Ellipse | Drag a box (tick *Fill* for a filled shape) |
| Pen | Draw freehand |
| Text | Click where the text goes and type it (multi-line) |
| Marker | Numbered circles ①②③, numbered automatically |
| Highlight | A translucent marker stroke |
| Blur | Hides a rectangular region |
| Crop | Drag the part to keep |

- Choose the colour from the swatches and the line width from the box. **Ctrl+Z** and **Ctrl+Y** undo and redo inside the editor.
- **OK** keeps the annotations, **Cancel** throws away this session's changes.
- The original picture is never changed. Annotations are stored as shapes beside it and drawn on what the document shows and exports, so you can change or remove them at any time.

> **About blur:** blurring hides the region in what PyReport shows and exports. The unblurred original stays inside the `.pyreport` file. Share the exported Word or PDF file, not the `.pyreport` itself, if the region must stay hidden.

## Sketches

**Insert ▸ Sketch…** (or `/sketch`) opens the same editor on a blank canvas, for quick diagrams: pen, lines, arrows, boxes, ellipses, text and markers, with *Snap to grid* and a canvas size (width × height). The sketch is inserted as a figure. Double-click it later to change it; the shapes stay editable.

## Picture grids

**Insert ▸ Picture grid…** (or `/picture grid`) places several pictures side by side as one figure with sub-captions (a), (b), (c)…

- In the dialog: *Add pictures…*, *Up* and *Down* to reorder, *Remove*, type each sub-caption and choose the number of columns (1–6).
- Double-click the grid later to change it.
- The grid is one numbered figure ("Figure 2"); its parts are referenced as `@fig:boards.a` ("Figure 2a").

## In Word

Pictures, sketches and grids are exported as pictures with the annotations drawn in, at their full resolution, scaled to the given width (never wider than the text). Captions become Word captions with numbering fields.
