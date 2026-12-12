# 🏠 Gestion Locative

Application web de gestion locative : biens immobiliers, locataires, paiements et quittances.

## 🚀 Installation et lancement

### Prérequis : installer uv (une seule fois)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Lancer l'application

```bash
uvx --from git+https://github.com/darkxander/Gestion_Locative gestion-locative
```

La première fois, les dépendances sont téléchargées automatiquement (~30 secondes).
Le navigateur s'ouvre ensuite automatiquement. `Ctrl+C` pour arrêter.

### 🖱 App macOS à double-cliquer

Depuis un clone du dépôt :

```bash
scripts/creer_app_macos.sh
```

Cela crée **« Gestion Locative.app »** dans `~/Applications` (glissez-la dans le Dock si besoin) :
- double-clic → le serveur démarre et le navigateur s'ouvre ;
- clic sur l'icône du Dock → rouvre la page dans le navigateur ;
- `Cmd-Q` → arrête le serveur.

L'app utilise le code du clone : après un `git pull`, elle tourne directement sur la nouvelle version.
Journal : `~/Library/Logs/GestionLocative.log`.
L'icône (`scripts/GestionLocative.icns`) se régénère avec
`uv run --with pillow python scripts/generer_icone.py`.

## 🛠 Développement

```bash
git clone https://github.com/darkxander/Gestion_Locative
cd Gestion_Locative
pip install -e .
gestion-locative
```

## ✨ Fonctionnalités

- **Biens** : appartements, locaux commerciaux
- **Locataires** : informations, bail, historique
- **Paiements** : loyer, eau, ordures ménagères, taxe foncière
- **Quittances** : génération PDF imprimable
- **Statistiques** : revenus, taux d'occupation
- **Tableau de bord** : vue d'ensemble, alertes loyers en retard

## 💾 Données

Les données sont stockées localement :
- **macOS** : `~/Library/Application Support/GestionLocative/gestion_locative.db`
- **Linux** : `~/.config/gestion_locative/gestion_locative.db`

Rien n'est envoyé sur internet. Une copie de la base est faite automatiquement
à chaque démarrage dans le sous-dossier `sauvegardes/` (10 dernières conservées).
Pour une sauvegarde externe, copiez simplement le fichier `.db`.

## 📝 Notes

- Fonctionne **en local** : les données ne quittent pas la machine. L'interface
  (Bootstrap, Chart.js) est chargée depuis un CDN, une connexion internet est donc
  nécessaire pour l'affichage.
- Seules les requêtes adressées à `127.0.0.1`/`localhost` sont acceptées et tous les
  formulaires sont protégés par un jeton CSRF.
- Compatible macOS et Linux

## 🧪 Tests

```bash
uv run --with pytest pytest -q
```

---

Développé avec ❤️ en Python/Flask
