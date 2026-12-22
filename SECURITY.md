# Security policy

## Reporting a vulnerability

Please **do not** open a public issue for a security problem.

Use GitHub's private vulnerability reporting:
<https://github.com/siinnnaaa/virasta/security/advisories/new>

Include the version (`virasta --version`), the command or file that triggers
the problem and its impact.  You can expect an initial reply within a few
days.

## Scope and notes

Virasta runs locally and does not send documents anywhere.  Things worth
reporting:

- a crafted `.docx`, `.pdf` or Markdown file that escapes the output folder or
  runs code (HTML/script injection in the generated HTML/PDF, path traversal
  in image paths, XXE in the DOCX/XLSX XML reader);
- a generated PDF or DOCX that leaks local file contents unexpectedly;
- problems in the GitHub Actions workflows of this repository.

Out of scope: resource exhaustion from deliberately huge inputs, and issues
in the third-party libraries (`python-docx`, `PyMuPDF`, `fonttools`,
`Pillow`, `matplotlib`) that are already fixed upstream — please report those
to the upstream project, and open a Dependabot PR or an issue here to bump the
pin.
