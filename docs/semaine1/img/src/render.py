"""Rend les maquettes HTML de ce dossier en PNG dans docs/semaine1/img/.

Usage (depuis la racine du dépôt) :
    pip install playwright
    python -m playwright install chromium
    python docs/semaine1/img/src/render.py

Playwright n'est volontairement pas dans requirements.txt : il ne sert qu'à régénérer les images.
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

SRC_DIR = Path(__file__).resolve().parent
OUT_DIR = SRC_DIR.parent
PAGES = ["e1-requetes-lentes", "e2-diagnostic", "e3-estimation"]


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
        for name in PAGES:
            page.goto((SRC_DIR / f"{name}.html").as_uri())
            page.wait_for_load_state("networkidle")
            out = OUT_DIR / f"{name}.png"
            page.screenshot(path=str(out), full_page=True)
            print(f"{out.relative_to(OUT_DIR.parents[2])} écrit")
        browser.close()


if __name__ == "__main__":
    main()
