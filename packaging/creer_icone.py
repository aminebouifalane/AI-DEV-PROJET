"""T22 : icône de l'installeur (packaging/agent.ico) à partir de src/ui/assets/logo.svg.

Sans dépendance : Chrome sans interface rend le SVG en PNG (fond transparent), puis le
fichier .ico est assemblé avec la bibliothèque standard (entrées PNG, format accepté par
Windows depuis Vista). Une taille que Chrome ne rend pas exactement est ignorée.

Usage : python packaging/creer_icone.py [chemin de chrome.exe]
"""

from __future__ import annotations

import struct
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
SVG = RACINE / "src" / "ui" / "assets" / "logo.svg"
ICO = Path(__file__).resolve().parent / "agent.ico"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
TAILLES = (256, 128, 64, 48, 32, 16)


def taille_png(donnees: bytes) -> tuple[int, int]:
    if donnees[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("pas un PNG")
    return struct.unpack(">II", donnees[16:24])


def rendre(chrome: str, taille: int, dossier: Path) -> bytes | None:
    svg = SVG.read_text(encoding="utf-8")
    page = dossier / f"logo_{taille}.html"
    page.write_text(
        "<!doctype html><html><body style='margin:0;background:transparent'>"
        f"<div style='width:{taille}px;height:{taille}px'>"
        + svg.replace('width="48" height="48"', f'width="{taille}" height="{taille}"', 1)
        + "</div></body></html>",
        encoding="utf-8",
    )
    png = dossier / f"logo_{taille}.png"
    subprocess.run(
        [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         "--default-background-color=00000000", "--force-device-scale-factor=1",
         f"--user-data-dir={dossier / 'profil'}", f"--window-size={taille},{taille}",
         f"--screenshot={png}", page.as_uri()],
        check=True, capture_output=True, timeout=60,
    )  # fmt: skip
    donnees = png.read_bytes()
    return donnees if taille_png(donnees) == (taille, taille) else None


def assembler_ico(images: list[bytes]) -> bytes:
    entete = struct.pack("<HHH", 0, 1, len(images))
    decalage = 6 + 16 * len(images)
    repertoire, corps = b"", b""
    for png in images:
        w, h = taille_png(png)
        repertoire += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(png), decalage)
        corps += png
        decalage += len(png)
    return entete + repertoire + corps


def main() -> None:
    chrome = sys.argv[1] if len(sys.argv) > 1 else CHROME
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as d:
        images = [png for t in TAILLES if (png := rendre(chrome, t, Path(d)))]
    if not images:
        sys.exit("aucune taille rendue : garder l'icône par défaut d'Inno Setup")
    ICO.write_bytes(assembler_ico(images))
    print(f"{ICO} : tailles {[taille_png(p)[0] for p in images]}")


if __name__ == "__main__":
    main()
