"""Build the report PDF: report.md -> report.html -> report.pdf (headless Edge or Chrome).

pip install markdown==3.7        # a documentation tool only, not a project dependency
python docs/report/build_pdf.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "chromium",
    "google-chrome",
]
CSS = """
@page { size: A4; margin: 16mm 15mm 16mm 15mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt; line-height: 1.38;
       color: #1d1d1d; }
h1 { font-size: 14pt; color: #1f4e79; border-bottom: 1px solid #c9d6e6; padding-bottom: 2px;
     margin: 16px 0 6px; page-break-after: avoid; }
header h1 { font-size: 19pt; border: none; margin: 0 0 4px; }
header p { margin: 2px 0; color: #444; }
header { border-bottom: 2px solid #1f4e79; padding-bottom: 8px; margin-bottom: 10px; }
p, li { margin: 4px 0; }
ul, ol { padding-left: 20px; margin: 4px 0; }
table { border-collapse: collapse; width: 100%; margin: 6px 0 8px; font-size: 8.8pt;
        page-break-inside: avoid; }
th, td { border: 1px solid #c8c8c8; padding: 3px 6px; text-align: left; vertical-align: top; }
th { background: #eef3f9; }
code { font-family: Consolas, monospace; font-size: 8.8pt; background: #f3f3f3;
       padding: 0 2px; }
img { width: 100%; margin: 4px 0; }
h1.shots { page-break-before: always; }
h2 { font-size: 11.5pt; color: #1f4e79; margin: 12px 0 4px; page-break-after: avoid; }
figure.shot { margin: 6px 0 12px; page-break-inside: avoid; }
figure.shot img { width: auto; max-width: 100%; max-height: 225mm; display: block;
                  margin: 0 auto; border: 1px solid #c8c8c8; }
figure.shot figcaption { font-size: 8.8pt; color: #333; margin-top: 3px; }
"""


def front_matter(text: str) -> tuple[dict[str, str], str]:
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return {}, text
    meta = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"')
    return meta, text[match.end() :]


def main() -> int:
    meta, body = front_matter((HERE / "report.md").read_text(encoding="utf-8"))
    html_body = markdown.markdown(body, extensions=["tables", "sane_lists"])
    header = (
        f"<header><h1>{meta.get('title', '')}</h1><p>{meta.get('subtitle', '')}</p>"
        f"<p>{meta.get('authors', '')}</p><p>{meta.get('date', '')}</p></header>"
    )
    page = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{meta.get('title', 'Report')}</title><style>{CSS}</style></head>"
        f"<body>{header}{html_body}</body></html>"
    )
    out_html = HERE / "report.html"
    out_html.write_text(page, encoding="utf-8", newline="\n")
    browser = next((b for b in BROWSERS if Path(b).exists() or shutil.which(b)), None)
    if browser is None:
        print("no Edge or Chrome found; open report.html and print it to PDF", file=sys.stderr)
        return 1
    subprocess.run(
        [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={HERE / 'report.pdf'}",
            out_html.as_uri(),
        ],
        check=True,
        timeout=120,
    )
    print(f"wrote {HERE / 'report.pdf'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
