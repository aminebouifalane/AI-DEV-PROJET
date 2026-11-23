# Sources des maquettes d'écrans

Chaque écran du livrable 3 est une page HTML statique (fil de fer façon Streamlit) :

| Source | Image produite |
| :-- | :-- |
| `e1-requetes-lentes.html` | `../e1-requetes-lentes.png` |
| `e2-diagnostic.html` | `../e2-diagnostic.png` |
| `e3-estimation.html` | `../e3-estimation.png` |

`maquette.css` contient le style commun. Les valeurs affichées sont illustratives.

**Régénérer les images** (depuis la racine du dépôt) :

```bash
pip install playwright
python -m playwright install chromium
python docs/semaine1/img/src/render.py
```

Sans Playwright : ouvrir la page HTML dans Chrome, puis outils de développement → `Ctrl+Shift+P` → « Capture full size screenshot », et enregistrer sous le nom de l'image.
