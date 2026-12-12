# 🏠 Gestion Locative

Application web de gestion locative : biens immobiliers, locataires, paiements, quittances,
révision des loyers (IRL), bail, état des lieux et aide à la déclaration d'impôts.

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

- **Tableau de bord** : vue d'ensemble, loyers en retard (paiements partiels et fin de bail pris en compte),
  rappel de la déclaration d'impôts du 1er avril au 15 juin
- **Biens** : appartements et locaux commerciaux ; location vide ou meublée, pièces, DPE,
  période de construction, chauffage, équipements
- **Locataires** : particuliers (avec civilité Madame / Monsieur) ou professionnels (raison sociale, SIRET) ;
  bail, période de loyer au mois civil ou **de date à date** (ex. du 6 au 5), trimestre IRL de référence
- **Paiements** : loyer, eau, ordures ménagères, taxe foncière, autre ; un **versement unique** peut regrouper
  plusieurs montants (ex. loyer + TEOM) avec un libellé repris sur la quittance
- **Quittances** : modèle type (n° du terme, loyer, charges, « Autres », période, signature) ; simple reçu en cas
  de paiement partiel ; impression ou PDF
- **Signature** : image de votre signature (Paramètres) ajoutée aux quittances et avis de révision
- **Révision du loyer (IRL)** : indices récupérés automatiquement auprès de l'INSEE, calcul du nouveau loyer,
  historique des révisions et **avis de révision** à envoyer au locataire
- **Documents** : **bail** de logement vide ou meublé pré-rempli (structure du contrat type, décret 2015-587)
  et **état des lieux** d'entrée / de sortie à imprimer
- **Impôts** : aide à la déclaration des revenus locatifs (micro-foncier case 4BE, régime réel 2044,
  meublé micro-BIC case 5ND). ⚠️ *Ce n'est pas une attestation fiscale* : vérifiez toujours les montants
  et les cases dans la notice de l'année.
- **Statistiques** : revenus par bien et par mois, filtre par année

> Les documents juridiques (bail, état des lieux, avis) sont des modèles à relire et compléter :
> ils ne remplacent pas un conseil juridique.

## 💾 Données

Les données sont stockées localement :
- **macOS** : `~/Library/Application Support/GestionLocative/gestion_locative.db`
- **Linux** : `~/.config/gestion_locative/gestion_locative.db`

Aucune donnée n'est envoyée sur internet (seule la page de révision du loyer interroge l'API
publique de l'INSEE pour lire les indices IRL). Une copie de la base est faite automatiquement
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
