"""Convert a small LaTeX subset to native Word math (OMML).

Word's Office Math Markup Language lets equations stay editable in the DOCX
instead of being pasted as pictures.  TeX is a full programming language, so
this module deliberately accepts a documented subset and returns ``None``
when the source uses anything else (callers then fall back to the rendered
image or plain text):

* groups ``{...}``, fractions ``\\frac{a}{b}``, roots ``\\sqrt{x}`` and
  ``\\sqrt[n]{x}``;
* scripts ``x_i``, ``x^2``, ``x_i^2`` (brace or single-token operands);
* delimiters ``\\left( ... \\right)`` with ``( ) [ ] | . \\{ \\} \\langle
  \\rangle``;
* matrices ``\\begin{pmatrix} a & b \\\\ c & d \\end{pmatrix}``;
* Greek letters (``\\alpha`` … ``\\Omega``), common symbols and operators
  (``\\sum \\int \\lim \\infty \\leq \\geq \\neq \\approx \\pm \\times
  \\cdot \\partial \\nabla \\to \\in \\subset \\cup \\cap \\forall
  \\exists \\ldots`` …), functions (``\\sin \\cos \\log \\ln \\exp`` …),
  ``\\text{...}`` and spacing commands ``\\,`` ``\\;`` ``\\quad``.

Anything else (``\\begin{align}``, user macros, ``\\over``, …) raises
internally and :func:`latex_to_omml` returns ``None``.
"""

from __future__ import annotations

from xml.sax.saxutils import escape as _xml_escape


class OmmlError(ValueError):
    pass


_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
    "epsilon": "ϵ", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ",
    "phi": "ϕ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ",
    "Omega": "Ω",
}

_SYMBOLS = {
    "sum": "∑", "prod": "∏", "int": "∫", "oint": "∮", "infty": "∞",
    "lim": "lim", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡", "sim": "∼",
    "pm": "±", "mp": "∓", "times": "×", "div": "÷", "cdot": "⋅",
    "partial": "∂", "nabla": "∇", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "leftrightarrow": "↔", "Rightarrow": "⇒",
    "Leftarrow": "⇐", "Leftrightarrow": "⇔", "in": "∈", "notin": "∉",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃",
    "ldots": "…", "dots": "…", "cdots": "⋯", "circ": "∘",
    "degree": "°", "propto": "∝", "ll": "≪", "gg": "≫",
    "mid": "|", "vert": "|", "Vert": "‖", "angle": "∠",
}

_FUNCTIONS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos",
    "arctan", "sinh", "cosh", "tanh", "log", "ln", "lg", "exp",
    "max", "min", "sup", "inf", "arg", "det", "gcd", "dim", "ker",
    "deg", "Pr",
}

_ASCII = {"-": "−", "*": "∗"}

_DELIMS = {
    "(": "(", ")": ")", "[": "[", "]": "]", "|": "|", ".": "",
    "{": "{", "}": "}", "langle": "⟨", "rangle": "⟩",
    "lvert": "|", "rvert": "|", "lVert": "‖", "rVert": "‖",
}

_M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"


class _Parser:
    def __init__(self, text: str):
        self.s = text
        self.i = 0
        self.n = len(text)

    def error(self, message: str):
        raise OmmlError(message)

    def skip_ws(self) -> None:
        while self.i < self.n and self.s[self.i].isspace():
            self.i += 1

    def peek(self) -> str:
        self.skip_ws()
        return self.s[self.i] if self.i < self.n else ""

    def _command_at(self) -> str | None:
        self.skip_ws()
        if self.i >= self.n or self.s[self.i] != "\\":
            return None
        j = self.i + 1
        while j < self.n and self.s[j].isalpha():
            j += 1
        if j == self.i + 1 and j < self.n:
            return self.s[j]
        return self.s[self.i + 1:j]

    def expect(self, token: str) -> None:
        self.skip_ws()
        if not self.s.startswith(token, self.i):
            self.error(f"expected {token!r} at position {self.i}")
        self.i += len(token)

    def parse(self):
        node = self.parse_sequence()
        self.skip_ws()
        if self.i != self.n:
            self.error(f"unexpected {self.s[self.i]!r} at position {self.i}")
        return node

    def parse_sequence(self, stops: set[str] | None = None, *,
                       stop_right: bool = False,
                       stop_matrix: bool = False):
        nodes = []
        while True:
            self.skip_ws()
            if self.i >= self.n:
                break
            c = self.s[self.i]
            if stops and c in stops:
                break
            if stop_right and self._command_at() == "right":
                break
            if stop_matrix and (c == "&" or self.s.startswith("\\\\", self.i)
                                or self._command_at() == "end"):
                break
            atom = self.parse_primary()
            nodes.append(self.parse_scripts(atom))
        return ("seq", nodes)

    def parse_primary(self):
        self.skip_ws()
        if self.i >= self.n:
            self.error("unexpected end of formula")
        c = self.s[self.i]
        if c == "{":
            return self.parse_group()
        if c == "\\":
            return self.parse_command()
        if c.isdigit() or (c == "." and self.i + 1 < self.n
                           and self.s[self.i + 1].isdigit()):
            j = self.i
            while j < self.n and (self.s[j].isdigit() or self.s[j] == "."):
                j += 1
            text = self.s[self.i:j]
            self.i = j
            return ("text", text, False)
        if c.isalpha():
            self.i += 1
            return ("text", c, False)
        self.i += 1
        return ("text", _ASCII.get(c, c), True)

    def parse_scripts(self, base):
        sub = sup = None
        while True:
            self.skip_ws()
            if self.i >= self.n or self.s[self.i] not in "^_":
                break
            kind = self.s[self.i]
            self.i += 1
            arg = self.parse_argument()
            if kind == "_":
                if sub is not None:
                    self.error("double subscript")
                sub = arg
            else:
                if sup is not None:
                    self.error("double superscript")
                sup = arg
        if sub is not None or sup is not None:
            return ("script", base, sub, sup)
        return base

    def parse_argument(self):
        self.skip_ws()
        if self.i < self.n and self.s[self.i] == "{":
            return self.parse_group()
        return self.parse_primary()

    def parse_group(self):
        self.skip_ws()
        if self.i >= self.n or self.s[self.i] != "{":
            self.error(f"expected '{{' at position {self.i}")
        self.i += 1
        node = self.parse_sequence(stops={"}"})
        self.expect("}")
        return node

    def read_raw_group(self) -> str:
        self.skip_ws()
        if self.i >= self.n or self.s[self.i] != "{":
            self.error(f"expected '{{' at position {self.i}")
        self.i += 1
        depth = 1
        start = self.i
        while self.i < self.n and depth:
            ch = self.s[self.i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            self.i += 1
        if self.i >= self.n:
            self.error("unclosed group")
        raw = self.s[start:self.i]
        self.i += 1
        return raw

    def read_env_name(self) -> str:
        self.skip_ws()
        if self.i >= self.n or self.s[self.i] != "{":
            self.error("expected environment name")
        return self.read_raw_group().strip()

    def parse_delimiter(self) -> str:
        self.skip_ws()
        if self.i >= self.n:
            self.error("missing delimiter")
        ch = self.s[self.i]
        if ch == "\\":
            j = self.i + 1
            while j < self.n and self.s[j].isalpha():
                j += 1
            if j == self.i + 1 and j < self.n:
                name = self.s[j]
                j += 1
            else:
                name = self.s[self.i + 1:j]
            self.i = j
        else:
            name = ch
            self.i += 1
        if name not in _DELIMS:
            self.error(f"unsupported delimiter {name!r}")
        return _DELIMS[name]

    def parse_matrix(self, env: str):
        if env != "pmatrix":
            self.error(f"unsupported environment {env!r}")
        rows: list[list] = []
        while True:
            cells = []
            while True:
                cells.append(self.parse_sequence(stops={"&"}, stop_matrix=True))
                self.skip_ws()
                if self.i < self.n and self.s[self.i] == "&":
                    self.i += 1
                    continue
                break
            rows.append(cells)
            self.skip_ws()
            if self.s.startswith("\\\\", self.i):
                self.i += 2
                continue
            if self._command_at() == "end":
                self.i += 1
                while self.i < self.n and self.s[self.i].isalpha():
                    self.i += 1
                end_env = self.read_env_name()
                if end_env != env:
                    self.error(f"mismatched environment {end_env!r}")
                break
            if self.i >= self.n:
                self.error("unclosed matrix")
            self.error(f"unexpected {self.s[self.i]!r} in matrix")
        width = max((len(row) for row in rows), default=0)
        if width == 0 or any(len(row) != width for row in rows):
            self.error("matrix rows must have the same number of cells")
        return ("matrix", rows)

    def parse_command(self):
        self.i += 1  # backslash
        if self.i >= self.n:
            self.error("trailing backslash")
        if self.s[self.i].isalpha():
            j = self.i
            while j < self.n and self.s[j].isalpha():
                j += 1
            name = self.s[self.i:j]
            self.i = j
        else:
            name = self.s[self.i]
            self.i += 1
        if name == "frac":
            num = self.parse_group()
            den = self.parse_group()
            return ("frac", num, den)
        if name == "sqrt":
            self.skip_ws()
            deg = None
            if self.i < self.n and self.s[self.i] == "[":
                self.i += 1
                deg = self.parse_sequence(stops={"]"})
                self.expect("]")
            body = self.parse_group()
            return ("sqrt", deg, body)
        if name == "left":
            open_ch = self.parse_delimiter()
            body = self.parse_sequence(stop_right=True)
            if self._command_at() != "right":
                self.error("\\left without matching \\right")
            self.i += 1  # backslash
            while self.i < self.n and self.s[self.i].isalpha():
                self.i += 1
            close_ch = self.parse_delimiter()
            return ("delim", open_ch, close_ch, body)
        if name == "right":
            self.error("unmatched \\right")
        if name == "begin":
            env = self.read_env_name()
            return self.parse_matrix(env)
        if name == "end":
            self.error("unmatched \\end")
        if name == "text":
            return ("text", self.read_raw_group(), True)
        if name in ("quad", "qquad"):
            return ("text", "  " if name == "quad" else "    ", True)
        if name in (",", ";", ":", " ", "!"):
            return ("text", "" if name == "!" else " ", True)
        if name in ("{", "}"):
            return ("text", name, True)
        if name in _GREEK:
            return ("text", _GREEK[name], False)
        if name in _SYMBOLS:
            return ("text", _SYMBOLS[name], True)
        if name in _FUNCTIONS:
            return ("text", name, True)
        self.error(f"unsupported LaTeX command \\{name}")


def _el(tag: str, content: str) -> str:
    return f"<m:{tag}>{content}</m:{tag}>"


def _run(text: str, upright: bool) -> str:
    if not text:
        return ""
    rpr = '<m:rPr><m:sty m:val="p"/></m:rPr>' if upright else ""
    return (f"<m:r>{rpr}<m:t xml:space=\"preserve\">"
            f"{_xml_escape(text)}</m:t></m:r>")


def _emit(node) -> str:
    kind = node[0]
    if kind == "seq":
        return "".join(_emit(child) for child in node[1])
    if kind == "text":
        return _run(node[1], node[2])
    if kind == "frac":
        return (_el("f", _el("num", _emit(node[1]))
                    + _el("den", _emit(node[2]))))
    if kind == "sqrt":
        deg, body = node[1], node[2]
        if deg is None:
            return ("<m:rad><m:radPr><m:degHide m:val=\"1\"/></m:radPr>"
                    "<m:deg/>" + _el("e", _emit(body)) + "</m:rad>")
        return ("<m:rad>" + _el("deg", _emit(deg))
                + _el("e", _emit(body)) + "</m:rad>")
    if kind == "script":
        base, sub, sup = node[1], node[2], node[3]
        if sub is not None and sup is not None:
            return ("<m:sSubSup>" + _el("e", _emit(base))
                    + _el("sub", _emit(sub)) + _el("sup", _emit(sup))
                    + "</m:sSubSup>")
        if sub is not None:
            return ("<m:sSub>" + _el("e", _emit(base))
                    + _el("sub", _emit(sub)) + "</m:sSub>")
        return ("<m:sSup>" + _el("e", _emit(base))
                + _el("sup", _emit(sup)) + "</m:sSup>")
    if kind == "delim":
        open_ch, close_ch, body = node[1], node[2], node[3]
        props = (f'<m:dPr><m:begChr m:val="{_xml_escape(open_ch, {chr(34): "&quot;"})}"/>'
                 f'<m:endChr m:val="{_xml_escape(close_ch, {chr(34): "&quot;"})}"/></m:dPr>')
        return "<m:d>" + props + _el("e", _emit(body)) + "</m:d>"
    if kind == "matrix":
        rows = node[1]
        cols = len(rows[0]) if rows else 1
        parts = ["<m:m><m:mPr><m:mcs><m:mc><m:mcPr>"
                 f'<m:count m:val="{cols}"/>'
                 '<m:mcJc m:val="center"/></m:mcPr></m:mc></m:mcs></m:mPr>']
        for row in rows:
            parts.append("<m:mr>")
            parts.extend(_el("e", _emit(cell)) for cell in row)
            parts.append("</m:mr>")
        parts.append("</m:m>")
        return "".join(parts)
    raise OmmlError(f"unsupported node {kind!r}")  # pragma: no cover


def latex_to_omml(latex: str) -> str | None:
    """Return an ``<m:oMath>`` XML fragment, or ``None`` if outside the subset."""
    source = (latex or "").strip()
    if source.startswith("$$") and source.endswith("$$") and len(source) > 4:
        source = source[2:-2].strip()
    if source.startswith("$") and source.endswith("$") and len(source) > 2:
        source = source[1:-1].strip()
    if not source:
        return None
    try:
        node = _Parser(source).parse()
        inner = _emit(node)
    except (OmmlError, IndexError):
        return None
    if not inner.strip():
        return None
    return f'<m:oMath xmlns:m="{_M_NS}">{inner}</m:oMath>'
