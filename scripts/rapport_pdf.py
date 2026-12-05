"""T18 bis : export de docs/rapport.md en docs/rapport.pdf, sans téléchargement.

Markdown -> HTML (paquet `markdown`), puis impression en PDF par Edge ou Chrome en mode headless.
La figure docs/figures/architecture.png doit exister (export Mermaid, docs/rapport.md, section 4).

    pip install markdown==3.11.4
    python scripts/rapport_pdf.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "rapport.md"
OUT = ROOT / "docs" / "rapport.pdf"
TMP = ROOT / "docs" / ".rapport_export.html"  # à côté du .md : chemins relatifs des figures

NAVIGATEURS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "msedge",
    "google-chrome",
    "chromium",
]

CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10pt; line-height: 1.4; color: #111; }
h1 { font-size: 18pt; } h2 { font-size: 14pt; border-bottom: 1px solid #999; margin-top: 18pt; }
h3 { font-size: 11.5pt; } h4 { font-size: 10.5pt; }
h2 { break-before: page; } h2:first-of-type { break-before: auto; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; font-size: 8.5pt; }
th, td { border: 1px solid #bbb; padding: 3pt 4pt; vertical-align: top; }
th { background: #eee; } tr { break-inside: avoid; }
code { font-family: Consolas, monospace; font-size: 8.5pt; background: #f3f3f3; }
pre { background: #f3f3f3; padding: 6pt; font-size: 8pt; white-space: pre-wrap; }
pre { break-inside: avoid; }
pre code { background: none; }
blockquote { border-left: 3px solid #999; margin-left: 0; padding-left: 8pt; color: #333; }
img { max-width: 100%; }
/* Figure 1 sur sa propre page, à pleine largeur (environ 214 mm de haut), légende comprise */
img[src$="architecture.png"] { display: block; width: 100%; break-before: page; }
"""


def navigateur() -> str:
    for nom in NAVIGATEURS:
        chemin = shutil.which(nom) or (nom if Path(nom).exists() else None)
        if chemin:
            return chemin
    sys.exit("Edge ou Chrome introuvable")


def indentation_x2(texte: str) -> str:
    """Le paquet markdown veut 4 espaces par niveau de liste ; le rapport en met 2 ou 3."""
    lignes, dans_code = [], False
    for ligne in texte.splitlines():
        if ligne.lstrip().startswith("```"):
            dans_code = not dans_code
        retrait = len(ligne) - len(ligne.lstrip(" "))
        lignes.append(ligne if dans_code or not retrait else " " * retrait + ligne)
    return "\n".join(lignes)


def main() -> None:
    corps = markdown.markdown(
        indentation_x2(SRC.read_text(encoding="utf-8")),
        extensions=["tables", "fenced_code", "sane_lists"],
    )
    html = f'<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><style>{CSS}</style></head>'
    TMP.write_text(f"{html}<body>{corps}</body></html>", encoding="utf-8")
    try:
        subprocess.run(
            [
                navigateur(),
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={OUT}",
                TMP.as_uri(),
            ],
            check=True,
            timeout=120,
        )
    finally:
        TMP.unlink(missing_ok=True)
    print(f"{OUT.relative_to(ROOT)} : {OUT.stat().st_size // 1024} Ko")


if __name__ == "__main__":
    main()
