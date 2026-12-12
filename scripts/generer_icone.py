"""Génère scripts/GestionLocative.icns (icône de l'app macOS).

Usage : uv run --with pillow python scripts/generer_icone.py
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

TAILLE = 1024
ICI = Path(__file__).parent


def _degrade(taille, haut, bas):
    img = Image.new('RGB', (taille, taille))
    d = ImageDraw.Draw(img)
    for y in range(taille):
        t = y / (taille - 1)
        d.line([(0, y), (taille, y)], fill=tuple(round(h + (b - h) * t) for h, b in zip(haut, bas)))
    return img


def dessiner(taille=TAILLE):
    s = 4  # suréchantillonnage pour des bords lisses
    T = taille * s
    img = Image.new('RGBA', (T, T), (0, 0, 0, 0))

    # Fond : carré arrondi (grille macOS : 824/1024, rayon ~185)
    marge, rayon = int(T * 100 / 1024), int(T * 185 / 1024)
    masque = Image.new('L', (T, T), 0)
    ImageDraw.Draw(masque).rounded_rectangle([marge, marge, T - marge, T - marge], rayon, fill=255)
    img.paste(_degrade(T, (52, 152, 219), (44, 62, 80)), (0, 0), masque)

    d = ImageDraw.Draw(img)
    u = T / 1024
    blanc = (255, 255, 255, 255)
    bleu = (44, 62, 80, 255)

    # Maison : toit, cheminée, corps
    d.rectangle([660 * u, 270 * u, 730 * u, 400 * u], fill=blanc)
    d.polygon([(512 * u, 235 * u), (805 * u, 490 * u), (219 * u, 490 * u)], fill=blanc)
    d.rectangle([300 * u, 470 * u, 724 * u, 790 * u], fill=blanc)

    # Porte arrondie
    d.rounded_rectangle([372 * u, 590 * u, 492 * u, 790 * u], int(60 * u), fill=bleu)
    d.rectangle([372 * u, 700 * u, 492 * u, 790 * u], fill=bleu)

    # Pièce « € » (paiements)
    cx, cy, r = 705 * u, 715 * u, 120 * u
    d.ellipse([cx - r - 14 * u, cy - r - 14 * u, cx + r + 14 * u, cy + r + 14 * u], fill=blanc)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(39, 174, 96, 255))
    ep = 22 * u
    d.arc([cx - 72 * u, cy - 80 * u, cx + 72 * u, cy + 80 * u], 50, 310, fill=blanc, width=int(ep))
    d.rectangle([cx - 95 * u, cy - 30 * u - ep / 2, cx + 25 * u, cy - 30 * u + ep / 2], fill=blanc)
    d.rectangle([cx - 95 * u, cy + 25 * u - ep / 2, cx + 25 * u, cy + 25 * u + ep / 2], fill=blanc)

    return img.resize((taille, taille), Image.LANCZOS)


def main():
    base = dessiner()
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / 'GestionLocative.iconset'
        iconset.mkdir()
        for px in (16, 32, 128, 256, 512):
            base.resize((px, px), Image.LANCZOS).save(iconset / f'icon_{px}x{px}.png')
            base.resize((px * 2, px * 2), Image.LANCZOS).save(iconset / f'icon_{px}x{px}@2x.png')
        sortie = Path(tmp) / 'GestionLocative.icns'
        subprocess.run(['iconutil', '-c', 'icns', str(iconset), '-o', str(sortie)], check=True)
        shutil.copy(sortie, ICI / 'GestionLocative.icns')
    print('Icône générée :', ICI / 'GestionLocative.icns')


if __name__ == '__main__':
    main()
