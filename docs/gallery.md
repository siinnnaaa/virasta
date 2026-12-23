# Gallery

## Banner

![Virasta — Virasta ویراستا](banner.svg)

## One document, two PDF engines

The same report printed by headless Chrome (`native`) and by the browser-free
PyMuPDF `Story` engine (`lite`):

![Chrome vs lite engines](engines.png)

## Academic lab report

Built from `examples/lab_report.md` with `virasta build examples/lab_report.md
-o lab.docx -o lab.pdf` — numbered headings, table of contents, lists of
figures and tables, figure/table captions, `@label` cross references, typeset
equations and BibTeX citations.

![Lab report — page 1](gallery/lab_report_p1.png)
![Lab report — page 2](gallery/lab_report_p2.png)
![Lab report — page 3](gallery/lab_report_p3.png)

All three pages are rendered directly from the generated PDF; the source
Markdown and `refs.bib` are in
[`examples/`](https://github.com/siinnnaaa/virasta/tree/main/examples).
