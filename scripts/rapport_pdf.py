"""T18 bis : export de docs/rapport.md en docs/rapport.pdf, sans téléchargement.

Markdown -> HTML (paquet `markdown`), puis impression en PDF par Edge ou Chrome en mode headless.
La figure docs/figures/architecture.png doit exister (export Mermaid, docs/rapport.md, section 4).

    pip install markdown==3.11.4
    python scripts/rapport_pdf.py
"""

from __future__ import annotations

import re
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
body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
/* Titres : bleu foncé (h1, h2, filet fin), bleu moyen (h3) */
h1 { font-size: 20pt; color: #1F4E79; text-align: center; margin: 30mm 0 14mm; }
h2 { font-size: 14pt; color: #1F4E79; border-bottom: 0.75pt solid #1F4E79; margin-top: 18pt; }
h2 { padding-bottom: 2pt; margin-bottom: 4pt; }
h3 { font-size: 11.5pt; color: #2E75B6; } h4 { font-size: 10.5pt; color: #1F4E79; }
/* « Rédaction : … » sous chaque titre de section : petit, gris, italique */
p.redaction { font-size: 8pt; color: #7F7F7F; margin: 0 0 8pt; }
h2, h3, h4, h2 + p { break-after: avoid; } p, li { orphans: 3; widows: 3; }
.saut { break-before: page; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; font-size: 8.5pt; }
th, td { border: 0.5pt solid #BFBFBF; padding: 3pt 4pt; vertical-align: top; }
th { background: #1F4E79; color: #fff; font-weight: bold; text-align: left; }
th code { background: none; color: #fff; }
tbody tr:nth-child(even) td { background: #F2F6FA; } tr { break-inside: avoid; }
table { break-inside: avoid; } table.long { break-inside: auto; }
p:has(+ table), p:has(+ pre), p:has(+ ul), p:has(+ ol) { break-after: avoid; }
code { font-family: Consolas, monospace; font-size: 8.5pt; background: #f3f3f3; }
pre { background: #f3f3f3; padding: 6pt; font-size: 8pt; white-space: pre-wrap; }
pre { break-inside: avoid; } pre.long { break-inside: auto; }
pre code { background: none; }
blockquote { border-left: 3px solid #999; margin-left: 0; padding-left: 8pt; color: #333; }
img { max-width: 100%; }
/* Figure 1 : section 4 sur une page neuve, figure à pleine largeur sur la même page */
img[src$="architecture.png"] { display: block; width: 100%; max-height: 218mm; margin: 0 auto; }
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


# Sauts de page forcés : page de titre seule (p. 1), résumé (p. 2), table des matières (p. 3),
# début du corps, et section 4 (titre et figure 1 sur la même page). Ailleurs, le texte s'enchaîne.
SAUTS = ("Résumé", "Table des matières", "1. Introduction", "4. Architecture")


def sauts_de_page(html: str) -> str:
    for titre in SAUTS:
        balise = f"<h2>{titre}</h2>"
        if html.count(balise) != 1:
            sys.exit(f"titre introuvable ou en double : {titre}")
        html = html.replace(balise, f'<h2 class="saut">{titre}</h2>')
    return html


def blocs_longs(html: str) -> str:
    """Blocs de code de plus de 25 lignes et grands tableaux : coupés entre deux pages si besoin."""

    def classe(m: re.Match) -> str:
        long = m.group(1).count("\n") > 25
        return f'<pre class="long">{m.group(1)}</pre>' if long else m.group(0)

    html = re.sub(r"<pre>(.*?)</pre>", classe, html, flags=re.S)
    # Tableau de plus de 8 lignes : coupé entre deux pages plutôt que repoussé d'un bloc
    return re.sub(
        r"<table>(.*?)</table>",
        lambda m: f'<table class="long">{m.group(1)}</table>'
        if m.group(1).count("<tr") > 9
        else m.group(0),
        html,
        flags=re.S,
    )


def main() -> None:
    corps = markdown.markdown(
        indentation_x2(SRC.read_text(encoding="utf-8")),
        extensions=["tables", "fenced_code", "sane_lists"],
    )
    corps = blocs_longs(sauts_de_page(corps))
    corps = corps.replace("<p><em>Rédaction : ", '<p class="redaction"><em>Rédaction : ')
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
