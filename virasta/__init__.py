"""virasta - create and edit Word (.docx) and PDF files with first-class
Persian/Arabic and mixed-direction text support.

Public API
----------
    from virasta import load_markdown, build_docx, build_pdf, apply_ops

    spec, warnings = load_markdown("doc.md")     # Markdown -> document spec
    build_docx(spec, "out.docx")
    build_pdf(spec, "out.pdf")                   # needs Chrome/Edge
    apply_ops("in.docx", "out.docx", [{"replace": {"find": "a", "with": "b"}}])

The command line is the intended interface for agents (``virasta guide``);
everything it does is also available as a Python function.
"""

from .version import __version__
from .model import DocumentSpec, SpecError, load_spec, parse_spec, validate_spec
from .docx_writer import build_docx
from .docx_reader import read_docx
from .docx_edit import EditError, apply_ops, outline
from .md import load_markdown, markdown_to_spec, markdown_to_blocks
from .md_writer import docx_to_markdown, spec_to_markdown
from .pdf_writer import build_pdf
from . import pdf_tools
from .pdf_edit import apply_pdf_ops
from .convert import convert_file
from .text import (
    detect_direction,
    normalize_persian,
    segment_runs,
    to_persian_digits,
    to_latin_digits,
    visual_clusters,
    visual_lines,
    visual_to_logical,
)

__all__ = [
    "__version__",
    "DocumentSpec",
    "SpecError",
    "EditError",
    "load_spec",
    "load_markdown",
    "markdown_to_spec",
    "markdown_to_blocks",
    "spec_to_markdown",
    "docx_to_markdown",
    "parse_spec",
    "validate_spec",
    "build_docx",
    "build_pdf",
    "read_docx",
    "apply_ops",
    "outline",
    "pdf_tools",
    "apply_pdf_ops",
    "convert_file",
    "detect_direction",
    "normalize_persian",
    "segment_runs",
    "to_persian_digits",
    "to_latin_digits",
    "visual_clusters",
    "visual_lines",
    "visual_to_logical",
]
