"""The document model: ProseMirror-style JSON plus PyReport Markdown.

* :mod:`schema`       node and mark types, validation, normalisation
* :mod:`attrs`        the ``{#id .class key=value}`` attribute syntax
* :mod:`markdown_in`  PyReport Markdown -> (front matter, document JSON)
* :mod:`markdown_out` document JSON -> canonical PyReport Markdown
* :mod:`document`     :class:`ReportDocument`: front matter + content, labels, executable content
"""
