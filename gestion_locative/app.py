"""
Système de Gestion Locative
Application Flask pour gérer la location d'un appartement et d'un local commercial
"""

from flask import (Flask, render_template, request, redirect, url_for, flash, session, abort,
                   Response)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import joinedload

from gestion_locative import irl
from sqlalchemy import func
from datetime import datetime, date, timedelta
from dateutil.relativedelta import relativedelta
from pathlib import Path
import calendar
import hmac
import re
import secrets
import shutil
import sys
import os

db = SQLAlchemy()

# ==================== CONSTANTES ====================

CATEGORIES_PAIEMENT = [
    ('loyer', 'Loyer'),
    ('eau_assainissement', 'Eau et assainissement'),
    ('ordures_menageres', 'Ordures ménagères'),
    ('taxe_fonciere', 'Taxe foncière'),
    ('autre', 'Autre'),
]

MOIS_NOMS = ['', 'Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Juin',
             'Juillet', 'Août', 'Septembre', 'Octobre', 'Novembre', 'Décembre']

CATEGORIES_VALIDES = {c for c, _ in CATEGORIES_PAIEMENT}

MODES_PAIEMENT_VALIDES = {'', 'virement', 'cheque', 'especes', 'prelevement'}

MOIS_REGEX = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')

HOTES_AUTORISES = {'127.0.0.1', 'localhost', '[::1]'}

NB_SAUVEGARDES = 10

TAILLE_MAX_SIGNATURE = 1024 * 1024  # 1 Mo

CIVILITES = {'mme': ('Madame', 'Mme'), 'm': ('Monsieur', 'M.')}

DPE_CLASSES = ['A', 'B', 'C', 'D', 'E', 'F', 'G']

PERIODES_CONSTRUCTION = ['avant 1949', 'de 1949 à 1974', 'de 1975 à 1989', 'de 1989 à 2005', 'depuis 2005']

ELEMENTS_EDL = {
    'commun': ['Sol', 'Murs', 'Plafond', 'Porte(s), huisseries', 'Fenêtre(s), volets',
               'Prises, interrupteurs, éclairage', 'Chauffage / radiateur'],
    'Cuisine': ['Évier, robinetterie', 'Plaques, four', 'Hotte / ventilation', 'Placards, plan de travail'],
    "Salle de bain / salle d'eau": ['Lavabo, robinetterie', 'Douche / baignoire', 'Ventilation', 'Miroir, accessoires'],
    'WC': ['Cuvette, chasse d\'eau', 'Ventilation'],
}

SEUIL_MICRO_FONCIER = 15000
SEUIL_MICRO_BIC = 77700

TRIMESTRES_IRL = [(1, '1er trimestre'), (2, '2e trimestre'), (3, '3e trimestre'), (4, '4e trimestre')]

MOIS_NOMS_COURTS = ['', 'Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Jun',
                     'Jul', 'Aoû', 'Sep', 'Oct', 'Nov', 'Déc']

# ==================== HELPERS ====================


def _get_data_dir():
    """Répertoire de données utilisateur (base de données)."""
    if sys.platform == 'darwin':
        data_dir = os.path.join(
            os.path.expanduser('~'),
            'Library', 'Application Support', 'GestionLocative'
        )
    else:
        data_dir = os.path.join(
            os.path.expanduser('~'),
            '.config', 'gestion_locative'
        )
    os.makedirs(data_dir, exist_ok=True)
    return data_dir


def _safe_float(value, default=None):
    if not value:
        return default
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def _safe_int(value, default=None):
    if not value:
        return default
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def _safe_date(value, fmt='%Y-%m-%d'):
    if not value:
        return None
    try:
        return datetime.strptime(value, fmt).date()
    except (ValueError, TypeError):
        return None


def _parse_bien_form(form):
    return {
        'nom': form.get('nom', '').strip(),
        'type_bien': form.get('type_bien', ''),
        'adresse': form.get('adresse', '').strip(),
        'surface': _safe_float(form.get('surface')),
        'description': form.get('description', ''),
        'charges_mensuelles': _safe_float(form.get('charges_mensuelles'), 0),
        'date_acquisition': _safe_date(form.get('date_acquisition')),
        'meuble': form.get('meuble') == '1',
        'nb_pieces': _safe_int(form.get('nb_pieces')),
        'dpe_classe': form.get('dpe_classe', '') if form.get('dpe_classe', '') in DPE_CLASSES else None,
        'periode_construction': form.get('periode_construction', '') if form.get('periode_construction', '') in PERIODES_CONSTRUCTION else None,
        'chauffage': form.get('chauffage', '') if form.get('chauffage', '') in ('individuel', 'collectif') else None,
        'eau_chaude': form.get('eau_chaude', '') if form.get('eau_chaude', '') in ('individuelle', 'collective') else None,
        'equipements': form.get('equipements', '').strip() or None,
    }


def _parse_locataire_form(form):
    return {
        'civilite': form.get('civilite') if form.get('civilite') in CIVILITES else None,
        'nom': form.get('nom', '').strip(),
        'prenom': form.get('prenom', '').strip() or None,
        'email': form.get('email', ''),
        'telephone': form.get('telephone', ''),
        'date_naissance': _safe_date(form.get('date_naissance')),
        'raison_sociale': form.get('raison_sociale', '').strip() or None,
        'siret': form.get('siret', '').strip() or None,
        'dirigeant': form.get('dirigeant', '').strip() or None,
        'bien_id': _safe_int(form.get('bien_id')),
        'date_debut_bail': _safe_date(form.get('date_debut_bail')),
        'date_fin_bail': _safe_date(form.get('date_fin_bail')),
        'loyer_mensuel': _safe_float(form.get('loyer_mensuel')),
        'depot_garantie': _safe_float(form.get('depot_garantie'), 0),
        'jour_paiement': _safe_int(form.get('jour_paiement'), 1),
        'jour_debut_periode': _safe_int(form.get('jour_debut_periode'), 1),
        'irl_trimestre': _safe_int(form.get('irl_trimestre')),
    }


def _validate_locataire_data(data):
    if not data['bien_id']:
        return 'Veuillez sélectionner un bien.'

    # Déterminer le type de bien pour adapter la validation
    bien = db.session.get(Bien, data['bien_id'])
    if not bien:
        return 'Le bien sélectionné est introuvable.'

    if bien.type_bien == 'local_commercial':
        # Validation locataire professionnel
        if not data.get('raison_sociale'):
            return 'La raison sociale est obligatoire pour un local commercial.'
        if not data.get('siret'):
            return 'Le numéro SIRET est obligatoire pour un local commercial.'
        if len(data['siret']) != 14 or not data['siret'].isdigit():
            return 'Le numéro SIRET doit contenir exactement 14 chiffres.'
        data['civilite'] = None
        # Garantir la compatibilité DB (nom NOT NULL dans les anciennes bases)
        data['nom'] = data['raison_sociale']
        if not data.get('prenom'):
            data['prenom'] = ''
    else:
        # Validation locataire particulier
        if not data['nom'] or not data.get('prenom'):
            return 'Le nom et le prénom sont obligatoires.'
        if not data.get('civilite'):
            return 'Veuillez indiquer la civilité (Madame ou Monsieur).'
        # Nettoyer les champs pro si on est en mode particulier
        data['raison_sociale'] = None
        data['siret'] = None
        data['dirigeant'] = None

    if not data['date_debut_bail']:
        return 'La date de début de bail est obligatoire.'
    if data['loyer_mensuel'] is None or data['loyer_mensuel'] < 0:
        return 'Le loyer mensuel doit être un nombre positif.'
    if data['depot_garantie'] is not None and data['depot_garantie'] < 0:
        return 'Le dépôt de garantie ne peut pas être négatif.'
    if data['jour_paiement'] is not None and (data['jour_paiement'] < 1 or data['jour_paiement'] > 28):
        return 'Le jour de paiement doit être entre 1 et 28.'
    if data['jour_debut_periode'] is None or not 1 <= data['jour_debut_periode'] <= 28:
        return 'Le jour de début de période doit être entre 1 et 28.'
    if data['irl_trimestre'] is not None and data['irl_trimestre'] not in (1, 2, 3, 4):
        return 'Trimestre de référence IRL invalide.'
    if data['date_fin_bail'] and data['date_debut_bail'] and data['date_fin_bail'] < data['date_debut_bail']:
        return 'La date de fin de bail doit être postérieure à la date de début.'
    return None


def _parse_paiement_form(form):
    return {
        'locataire_id': _safe_int(form.get('locataire_id')),
        'montant': _safe_float(form.get('montant')),
        'date_paiement': _safe_date(form.get('date_paiement')),
        'mois_concerne': form.get('mois_concerne', ''),
        'categorie': form.get('categorie', 'loyer'),
        'mode_paiement': form.get('mode_paiement', ''),
        'commentaire': form.get('commentaire', ''),
        'libelle': form.get('libelle', '').strip()[:200] or None,
    }


def _parse_lignes_supplementaires(form):
    """Autres montants inclus dans un même versement (ex. TEOM payée avec le loyer).

    Retourne (lignes, erreur) ; chaque ligne = dict(categorie, libelle, montant).
    """
    lignes = []
    for categorie, libelle, montant in zip(form.getlist('autre_categorie'),
                                          form.getlist('autre_libelle'),
                                          form.getlist('autre_montant')):
        libelle = libelle.strip()[:200]
        if not libelle and not montant.strip():
            continue
        valeur = _safe_float(montant)
        if valeur is None or valeur <= 0:
            return [], 'Chaque montant supplémentaire doit être un nombre positif.'
        if categorie not in CATEGORIES_VALIDES:
            return [], 'Catégorie de paiement invalide.'
        lignes.append({'categorie': categorie, 'libelle': libelle or None, 'montant': valeur})
    return lignes, None


def _validate_paiement_data(data):
    if not data['locataire_id']:
        return 'Veuillez sélectionner un locataire.'
    if db.session.get(Locataire, data['locataire_id']) is None:
        return 'Le locataire sélectionné est introuvable.'
    if data['montant'] is None or data['montant'] <= 0:
        return 'Le montant doit être un nombre positif.'
    if not data['date_paiement']:
        return 'La date de paiement est obligatoire.'
    if not data['mois_concerne']:
        return 'Le mois concerné est obligatoire.'
    if not MOIS_REGEX.match(data['mois_concerne']):
        return 'Le mois concerné doit être au format AAAA-MM.'
    if data['categorie'] not in CATEGORIES_VALIDES:
        return 'Catégorie de paiement invalide.'
    if data['mode_paiement'] not in MODES_PAIEMENT_VALIDES:
        return 'Mode de paiement invalide.'
    return None


def calculer_impayes(locataire, aujourd_hui=None):
    """Liste les mois de loyer non (ou partiellement) réglés d'un locataire.

    Un mois est dû à partir du début du bail jusqu'au mois courant (inclus
    seulement si le jour de paiement est dépassé), sans dépasser la fin du bail.
    Les paiements partiels sont pris en compte : seul le reste dû est compté.
    Retourne une liste de tuples (mois 'AAAA-MM', montant restant dû).
    """
    aujourd_hui = aujourd_hui or date.today()
    if not locataire.date_debut_bail:
        return []

    payes = {}
    for p in locataire.paiements:
        if p.categorie == 'loyer':
            payes[p.mois_concerne] = payes.get(p.mois_concerne, 0) + p.montant

    debut = locataire.date_debut_bail
    mois_cursor = date(debut.year, debut.month, 1)
    mois_fin = date(aujourd_hui.year, aujourd_hui.month, 1)
    if locataire.date_fin_bail:
        fin_bail = date(locataire.date_fin_bail.year, locataire.date_fin_bail.month, 1)
        mois_fin = min(mois_fin, fin_bail)

    impayes = []
    while mois_cursor <= mois_fin:
        mois_courant = (mois_cursor.year, mois_cursor.month) == (aujourd_hui.year, aujourd_hui.month)
        # Le mois courant n'est en retard que si le jour de paiement est passé
        if mois_courant and aujourd_hui.day <= (locataire.jour_paiement or 1):
            break
        mois_str = mois_cursor.strftime('%Y-%m')
        attendu = round(locataire.loyer_total_mois(mois_str), 2)
        reste = round(attendu - payes.get(mois_str, 0), 2)
        if reste > 0.005:
            impayes.append((mois_str, reste))
        mois_cursor += relativedelta(months=1)
    return impayes


def rappel_declaration(aujourd_hui=None):
    """Année de revenus à déclarer si l'on est en période de déclaration (avril - mi-juin)."""
    aujourd_hui = aujourd_hui or date.today()
    if date(aujourd_hui.year, 4, 1) <= aujourd_hui <= date(aujourd_hui.year, 6, 15):
        return aujourd_hui.year - 1
    return None


def synthese_fiscale(annee):
    """Montants encaissés pendant l'année civile, par bien (aide à la déclaration).

    Les loyers sont comptés à la date d'encaissement. La part « charges » d'un
    paiement de loyer est estimée au prorata loyer / provision du terme concerné.
    """
    paiements = Paiement.query.filter(
        Paiement.date_paiement >= date(annee, 1, 1),
        Paiement.date_paiement <= date(annee, 12, 31),
    ).options(joinedload(Paiement.locataire).joinedload(Locataire.bien)).all()

    par_bien = {}
    for p in paiements:
        bien = p.locataire.bien
        ligne = par_bien.setdefault(bien.id, {
            'bien': bien, 'loyers_cc': 0.0, 'loyers_hc': 0.0, 'charges': 0.0,
            'remboursements': 0.0, 'nb_paiements': 0,
        })
        ligne['nb_paiements'] += 1
        if p.categorie == 'loyer':
            debut, _ = p.locataire.periode(p.mois_concerne)
            loyer_hc = p.locataire.loyer_hc_a(debut)
            total = loyer_hc + p.locataire.charges
            part_charges = p.montant * p.locataire.charges / total if total else 0
            ligne['loyers_cc'] += p.montant
            ligne['charges'] += part_charges
            ligne['loyers_hc'] += p.montant - part_charges
        else:
            ligne['remboursements'] += p.montant
    lignes = sorted(par_bien.values(), key=lambda l: l['bien'].nom)
    for ligne in lignes:
        for cle in ('loyers_cc', 'loyers_hc', 'charges', 'remboursements'):
            ligne[cle] = round(ligne[cle], 2)

    nus = [l for l in lignes if not l['bien'].meuble]
    meubles = [l for l in lignes if l['bien'].meuble]
    foncier = round(sum(l['loyers_hc'] for l in nus), 2)
    bic = round(sum(l['loyers_cc'] + l['remboursements'] for l in meubles), 2)
    return {
        'lignes': lignes,
        'nus': nus,
        'meubles': meubles,
        'foncier': foncier,
        'micro_foncier': foncier <= SEUIL_MICRO_FONCIER,
        'abattement_foncier': round(foncier * 0.30, 2),
        'bic': bic,
        'micro_bic': bic <= SEUIL_MICRO_BIC,
        'abattement_bic': round(bic * 0.50, 2),
    }


def _sauvegarder_db(db_path, data_dir, nb=NB_SAUVEGARDES):
    """Copie la base au démarrage et conserve les `nb` dernières sauvegardes."""
    if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return None
    dossier = os.path.join(data_dir, 'sauvegardes')
    os.makedirs(dossier, exist_ok=True)
    horodatage = datetime.now().strftime('%Y%m%d-%H%M%S')
    cible = os.path.join(dossier, f'gestion_locative-{horodatage}.db')
    shutil.copy2(db_path, cible)
    sauvegardes = sorted(
        f for f in os.listdir(dossier)
        if f.startswith('gestion_locative-') and f.endswith('.db')
    )
    for ancien in sauvegardes[:-nb]:
        os.remove(os.path.join(dossier, ancien))
    return cible


# ==================== MODÈLES ====================

class Bien(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nom = db.Column(db.String(100), nullable=False)
    type_bien = db.Column(db.String(50), nullable=False)
    adresse = db.Column(db.String(200), nullable=False)
    surface = db.Column(db.Float)
    description = db.Column(db.Text)
    charges_mensuelles = db.Column(db.Float, default=0)
    date_acquisition = db.Column(db.Date)
    # Informations utilisées pour le bail, l'état des lieux et l'aide fiscale
    meuble = db.Column(db.Boolean, default=False)
    nb_pieces = db.Column(db.Integer)
    dpe_classe = db.Column(db.String(1))
    periode_construction = db.Column(db.String(20))
    chauffage = db.Column(db.String(20))
    eau_chaude = db.Column(db.String(20))
    equipements = db.Column(db.Text)

    locataires = db.relationship('Locataire', backref='bien', lazy=True, cascade='all, delete-orphan')

    def __repr__(self):
        return f'<Bien {self.nom}>'

    @property
    def locataire_actuel(self):
        for loc in self.locataires:
            if loc.actif:
                return loc
        return None


class Locataire(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    civilite = db.Column(db.String(5))  # 'mme', 'm' ou None (société / non précisée)
    nom = db.Column(db.String(100), nullable=False)
    prenom = db.Column(db.String(100))
    email = db.Column(db.String(120))
    telephone = db.Column(db.String(20))
    date_naissance = db.Column(db.Date)

    # Champs spécifiques locataire professionnel (local commercial)
    raison_sociale = db.Column(db.String(200))
    siret = db.Column(db.String(14))
    dirigeant = db.Column(db.String(200))

    bien_id = db.Column(db.Integer, db.ForeignKey('bien.id'), nullable=False)
    date_debut_bail = db.Column(db.Date, nullable=False)
    date_fin_bail = db.Column(db.Date)
    loyer_mensuel = db.Column(db.Float, nullable=False)
    depot_garantie = db.Column(db.Float, default=0)
    jour_paiement = db.Column(db.Integer, default=1)
    # Jour de début de la période de loyer : 1 = mois civil, 6 = du 6 au 5 du mois suivant
    jour_debut_periode = db.Column(db.Integer, default=1)
    # Trimestre de référence de l'IRL prévu au bail (None = loyer non indexé)
    irl_trimestre = db.Column(db.Integer)
    actif = db.Column(db.Boolean, default=True)

    paiements = db.relationship('Paiement', backref='locataire', lazy=True, cascade='all, delete-orphan')
    revisions = db.relationship('RevisionLoyer', backref='locataire', lazy=True,
                                cascade='all, delete-orphan', order_by='RevisionLoyer.date_effet')

    def __repr__(self):
        if self.raison_sociale:
            return f'<Locataire {self.raison_sociale}>'
        return f'<Locataire {self.prenom} {self.nom}>'

    @property
    def nom_complet(self):
        if self.raison_sociale:
            return self.raison_sociale
        return f'{self.prenom} {self.nom}'

    @property
    def appel(self):
        """Formule d'appel d'un courrier : « Madame », « Monsieur » ou « Madame, Monsieur »."""
        return CIVILITES[self.civilite][0] if self.civilite in CIVILITES else 'Madame, Monsieur'

    @property
    def nom_civilite(self):
        """« Mme Marie MARTIN », « M. Jean DUPONT » ou le nom seul (société)."""
        if self.civilite in CIVILITES and not self.raison_sociale:
            return f'{CIVILITES[self.civilite][1]} {self.nom_complet}'
        return self.nom_complet

    @property
    def est_professionnel(self):
        return bool(self.raison_sociale)

    @property
    def charges(self):
        return (self.bien.charges_mensuelles or 0) if self.bien else 0

    def loyer_hc_a(self, jour):
        """Loyer hors charges applicable à une date, d'après l'historique des révisions."""
        revisions = sorted(self.revisions, key=lambda r: r.date_effet)
        if not revisions:
            return self.loyer_mensuel
        if jour >= revisions[-1].date_effet:
            return self.loyer_mensuel
        loyer = revisions[0].ancien_loyer
        for revision in revisions:
            if revision.date_effet <= jour:
                loyer = revision.nouveau_loyer
        return loyer

    def periode(self, mois):
        """Dates (début, fin) de la période de loyer 'AAAA-MM'."""
        annee, num = (int(x) for x in mois.split('-'))
        debut = date(annee, num, self.jour_debut_periode or 1)
        return debut, debut + relativedelta(months=1) - timedelta(days=1)

    def loyer_total_mois(self, mois):
        debut, _ = self.periode(mois)
        return self.loyer_hc_a(debut) + self.charges

    def numero_quittance(self, mois):
        """Numéro du terme depuis le début du bail (1 = premier mois)."""
        annee, num = (int(x) for x in mois.split('-'))
        debut = self.date_debut_bail
        return (annee - debut.year) * 12 + (num - debut.month) + 1

    @property
    def loyer_courant(self):
        return self.loyer_hc_a(date.today())

    @property
    def loyer_total(self):
        return self.loyer_courant + self.charges

    @property
    def periode_libelle(self):
        jour = self.jour_debut_periode or 1
        if jour == 1:
            return 'Mois civil'
        return f'Du {jour} au {jour - 1} du mois suivant'


class RevisionLoyer(db.Model):
    """Révision annuelle du loyer (indexation IRL)."""
    id = db.Column(db.Integer, primary_key=True)
    locataire_id = db.Column(db.Integer, db.ForeignKey('locataire.id'), nullable=False)
    date_effet = db.Column(db.Date, nullable=False)
    ancien_loyer = db.Column(db.Float, nullable=False)
    nouveau_loyer = db.Column(db.Float, nullable=False)
    trimestre = db.Column(db.Integer, nullable=False)
    annee_indice = db.Column(db.Integer, nullable=False)
    indice_ancien = db.Column(db.Float, nullable=False)
    indice_nouveau = db.Column(db.Float, nullable=False)
    date_creation = db.Column(db.Date, nullable=False, default=date.today)

    @property
    def variation(self):
        return (self.indice_nouveau / self.indice_ancien - 1) * 100


class Bailleur(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nom = db.Column(db.String(200), nullable=False)
    adresse = db.Column(db.String(500), nullable=False)
    code_postal = db.Column(db.String(10))
    ville = db.Column(db.String(100))
    telephone = db.Column(db.String(20))
    email = db.Column(db.String(120))
    siret = db.Column(db.String(20))
    signature = db.Column(db.LargeBinary)
    signature_mime = db.Column(db.String(30))

    def __repr__(self):
        return f'<Bailleur {self.nom}>'

    @property
    def adresse_complete(self):
        adresse = self.adresse
        if self.code_postal and self.ville:
            adresse += f', {self.code_postal} {self.ville}'
        return adresse


class Paiement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    locataire_id = db.Column(db.Integer, db.ForeignKey('locataire.id'), nullable=False)
    montant = db.Column(db.Float, nullable=False)
    date_paiement = db.Column(db.Date, nullable=False)
    mois_concerne = db.Column(db.String(7), nullable=False)
    categorie = db.Column(db.String(50), nullable=False, default='loyer')
    mode_paiement = db.Column(db.String(50))
    commentaire = db.Column(db.Text)
    # Libellé affiché sur la quittance (ex. « TEOM du 6/03 au 31/12/2026 »)
    libelle = db.Column(db.String(200))
    # Identifiant commun aux lignes d'un même versement
    groupe = db.Column(db.String(32))
    quittance_generee = db.Column(db.Boolean, default=False)

    def __repr__(self):
        return f'<Paiement {self.montant}€ - {self.categorie} - {self.mois_concerne}>'

    @property
    def categorie_label(self):
        labels = dict(CATEGORIES_PAIEMENT)
        return labels.get(self.categorie, self.categorie)

    @property
    def designation(self):
        return self.libelle or self.categorie_label


# ==================== APPLICATION FACTORY ====================

def create_app(test_config=None):
    """Crée et configure l'application Flask."""
    template_folder = str(Path(__file__).parent / 'templates')

    app = Flask(__name__, template_folder=template_folder)
    app.config['SECRET_KEY'] = secrets.token_hex(32)
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['SESSION_COOKIE_SAMESITE'] = 'Strict'
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['MAX_CONTENT_LENGTH'] = 3 * 1024 * 1024
    app.config['DATA_DIR'] = None

    if test_config:
        app.config.update(test_config)
    if not app.config.get('SQLALCHEMY_DATABASE_URI'):
        data_dir = _get_data_dir()
        app.config['DATA_DIR'] = data_dir
        app.config['DB_PATH'] = os.path.join(data_dir, 'gestion_locative.db')
        app.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{app.config['DB_PATH']}"

    db.init_app(app)

    _register_security(app)
    _register_routes(app)
    return app


def _csrf_token():
    if '_csrf_token' not in session:
        session['_csrf_token'] = secrets.token_urlsafe(32)
    return session['_csrf_token']


def _register_security(app):
    """Protections pour une application web locale sans authentification.

    - Host autorisé uniquement (anti DNS-rebinding : un site tiers ne peut pas
      lire les données en se faisant passer pour 127.0.0.1).
    - Jeton CSRF sur tous les POST (un site tiers ne peut pas supprimer ou
      modifier des données via un formulaire caché).
    - En-têtes anti-clickjacking / sniffing.
    """
    app.jinja_env.globals['csrf_token'] = _csrf_token
    app.jinja_env.filters['montant'] = _format_montant

    @app.before_request
    def _verifier_requete():
        if _hote_sans_port(request.host or '') not in HOTES_AUTORISES:
            abort(400)
        if request.method == 'POST' and not app.config.get('CSRF_DISABLED'):
            attendu = session.get('_csrf_token')
            recu = request.form.get('csrf_token', '')
            if not attendu or not hmac.compare_digest(attendu, recu):
                flash('Session expirée ou requête invalide, veuillez réessayer.', 'danger')
                return redirect(request.referrer if _referrer_local() else url_for('index'))

    @app.after_request
    def _entetes_securite(response):
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('Referrer-Policy', 'no-referrer')
        return response


def _format_montant(valeur):
    """1374 -> '1 374' ; 1374.5 -> '1 374,50' (format français)."""
    valeur = round(float(valeur or 0), 2)
    if valeur == int(valeur):
        texte = f'{int(valeur):,}'
    else:
        texte = f'{valeur:,.2f}'
    return texte.replace(',', '\u202f').replace('.', ',')


def _type_image(contenu):
    if contenu.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if contenu.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    return None


def _irl_pour_js(donnees):
    """{'2026-3': 148.06, ...} pour le calcul en direct dans le formulaire."""
    if not donnees:
        return {}
    return {f'{a}-{t}': v for (a, t), (v, _) in donnees.items()}


def _hote_sans_port(host):
    if host.startswith('['):
        return host.split(']')[0] + ']'
    return host.rsplit(':', 1)[0]


def _referrer_local():
    ref = request.referrer or ''
    return ref.startswith(request.host_url)


def _register_routes(app):
    """Enregistre toutes les routes sur l'application."""

    # ==================== ROUTES PRINCIPALES ====================

    @app.route('/')
    def index():
        biens = Bien.query.all()
        locataires_actifs = Locataire.query.filter_by(actif=True).options(
            joinedload(Locataire.bien),
            joinedload(Locataire.paiements)
        ).all()

        revenus_mensuels = sum(loc.loyer_total for loc in locataires_actifs)

        mois_actuel = date.today().strftime('%Y-%m')
        paiements_mois = Paiement.query.filter_by(mois_concerne=mois_actuel).all()
        total_percu = sum(p.montant for p in paiements_mois)

        # Calculer les mois impayés pour chaque locataire actif
        aujourd_hui = date.today()
        loyers_en_retard = []
        for loc in locataires_actifs:
            impayes = calculer_impayes(loc, aujourd_hui)
            if impayes:
                loyers_en_retard.append({
                    'locataire': loc,
                    'nb_mois': len(impayes),
                    'montant_du': round(sum(reste for _, reste in impayes), 2),
                    'mois_impayes': [m for m, _ in impayes],
                })

        # Trier : les plus en retard en premier
        loyers_en_retard.sort(key=lambda x: x['nb_mois'], reverse=True)

        return render_template('index.html',
                             annee_declaration=rappel_declaration(),
                             biens=biens,
                             locataires_actifs=locataires_actifs,
                             revenus_mensuels=revenus_mensuels,
                             total_percu=total_percu,
                             loyers_en_retard=loyers_en_retard,
                             mois_actuel=mois_actuel)

    # ==================== ROUTES BIENS ====================

    @app.route('/biens')
    def liste_biens():
        biens = Bien.query.all()
        return render_template('biens/liste.html', biens=biens)

    @app.route('/biens/ajouter', methods=['GET', 'POST'])
    def ajouter_bien():
        if request.method == 'POST':
            data = _parse_bien_form(request.form)
            if not data['nom']:
                flash('Le nom du bien est obligatoire.', 'danger')
                return render_template('biens/formulaire.html', bien=None)
            if not data['adresse']:
                flash("L'adresse est obligatoire.", 'danger')
                return render_template('biens/formulaire.html', bien=None)
            if data['charges_mensuelles'] is not None and data['charges_mensuelles'] < 0:
                flash('Les charges mensuelles ne peuvent pas être négatives.', 'danger')
                return render_template('biens/formulaire.html', bien=None)
            try:
                bien = Bien(**data)
                db.session.add(bien)
                db.session.commit()
                flash('Bien ajouté avec succès !', 'success')
                return redirect(url_for('liste_biens'))
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement. Vérifiez les données saisies.", 'danger')
                return render_template('biens/formulaire.html', bien=None)
        return render_template('biens/formulaire.html', bien=None)

    @app.route('/biens/<int:id>')
    def detail_bien(id):
        bien = db.get_or_404(Bien, id)
        return render_template('biens/detail.html', bien=bien)

    @app.route('/biens/<int:id>/modifier', methods=['GET', 'POST'])
    def modifier_bien(id):
        bien = db.get_or_404(Bien, id)
        if request.method == 'POST':
            data = _parse_bien_form(request.form)
            if not data['nom']:
                flash('Le nom du bien est obligatoire.', 'danger')
                return render_template('biens/formulaire.html', bien=bien)
            if not data['adresse']:
                flash("L'adresse est obligatoire.", 'danger')
                return render_template('biens/formulaire.html', bien=bien)
            if data['charges_mensuelles'] is not None and data['charges_mensuelles'] < 0:
                flash('Les charges mensuelles ne peuvent pas être négatives.', 'danger')
                return render_template('biens/formulaire.html', bien=bien)
            try:
                for key, value in data.items():
                    setattr(bien, key, value)
                db.session.commit()
                flash('Bien modifié avec succès !', 'success')
                return redirect(url_for('detail_bien', id=id))
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement. Vérifiez les données saisies.", 'danger')
                return render_template('biens/formulaire.html', bien=bien)
        return render_template('biens/formulaire.html', bien=bien)

    @app.route('/biens/<int:id>/supprimer', methods=['POST'])
    def supprimer_bien(id):
        bien = db.get_or_404(Bien, id)
        if bien.locataires:
            flash("Impossible de supprimer un bien qui a des locataires (et donc un historique "
                  "de paiements). Supprimez ou réaffectez d'abord ses locataires.", 'danger')
            return redirect(url_for('detail_bien', id=id))
        try:
            db.session.delete(bien)
            db.session.commit()
            flash('Bien supprimé avec succès !', 'success')
        except Exception:
            db.session.rollback()
            flash('Erreur lors de la suppression du bien.', 'danger')
        return redirect(url_for('liste_biens'))

    # ==================== ROUTES LOCATAIRES ====================

    @app.route('/locataires')
    def liste_locataires():
        locataires = Locataire.query.all()
        return render_template('locataires/liste.html', locataires=locataires)

    @app.route('/locataires/ajouter', methods=['GET', 'POST'])
    def ajouter_locataire():
        biens = Bien.query.all()
        if request.method == 'POST':
            data = _parse_locataire_form(request.form)
            erreur = _validate_locataire_data(data)
            if erreur:
                flash(erreur, 'danger')
                return render_template('locataires/formulaire.html', locataire=None, biens=biens)
            try:
                locataire = Locataire(**data, actif=True)
                db.session.add(locataire)
                db.session.commit()
                flash('Locataire ajouté avec succès !', 'success')
                return redirect(url_for('liste_locataires'))
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement. Vérifiez les données saisies.", 'danger')
                return render_template('locataires/formulaire.html', locataire=None, biens=biens)
        return render_template('locataires/formulaire.html', locataire=None, biens=biens)

    @app.route('/locataires/<int:id>')
    def detail_locataire(id):
        locataire = db.get_or_404(Locataire, id)
        paiements = Paiement.query.filter_by(locataire_id=id).order_by(Paiement.date_paiement.desc()).all()
        return render_template('locataires/detail.html', locataire=locataire, paiements=paiements)

    @app.route('/locataires/<int:id>/modifier', methods=['GET', 'POST'])
    def modifier_locataire(id):
        locataire = db.get_or_404(Locataire, id)
        biens = Bien.query.all()
        if request.method == 'POST':
            data = _parse_locataire_form(request.form)
            erreur = _validate_locataire_data(data)
            if erreur:
                flash(erreur, 'danger')
                return render_template('locataires/formulaire.html', locataire=locataire, biens=biens)
            try:
                for key, value in data.items():
                    setattr(locataire, key, value)
                locataire.actif = 'actif' in request.form
                db.session.commit()
                flash('Locataire modifié avec succès !', 'success')
                return redirect(url_for('detail_locataire', id=id))
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement. Vérifiez les données saisies.", 'danger')
                return render_template('locataires/formulaire.html', locataire=locataire, biens=biens)
        return render_template('locataires/formulaire.html', locataire=locataire, biens=biens)

    @app.route('/locataires/<int:id>/supprimer', methods=['POST'])
    def supprimer_locataire(id):
        locataire = db.get_or_404(Locataire, id)
        if locataire.paiements and request.form.get('confirmer_paiements') != 'oui':
            flash(f"Ce locataire a {len(locataire.paiements)} paiement(s) enregistré(s). "
                  "Pour conserver l'historique, décochez plutôt « Locataire actif ». "
                  "Cochez la case de confirmation pour supprimer quand même.", 'warning')
            return redirect(url_for('detail_locataire', id=id))
        try:
            db.session.delete(locataire)
            db.session.commit()
            flash('Locataire supprimé avec succès !', 'success')
        except Exception:
            db.session.rollback()
            flash('Erreur lors de la suppression du locataire.', 'danger')
        return redirect(url_for('liste_locataires'))

    # ==================== ROUTES PAIEMENTS ====================

    @app.route('/paiements')
    def liste_paiements():
        paiements = Paiement.query.order_by(Paiement.date_paiement.desc()).all()
        return render_template('paiements/liste.html', paiements=paiements)

    @app.route('/paiements/ajouter', methods=['GET', 'POST'])
    def ajouter_paiement():
        locataires = Locataire.query.filter_by(actif=True).all()
        if request.method == 'POST':
            data = _parse_paiement_form(request.form)
            erreur = _validate_paiement_data(data)
            lignes, erreur_lignes = _parse_lignes_supplementaires(request.form)
            erreur = erreur or erreur_lignes
            if erreur:
                flash(erreur, 'danger')
                return render_template('paiements/formulaire.html', paiement=None, locataires=locataires, categories=CATEGORIES_PAIEMENT)
            try:
                groupe = secrets.token_hex(8) if lignes else None
                db.session.add(Paiement(**data, groupe=groupe))
                for ligne in lignes:
                    db.session.add(Paiement(**{**data, **ligne}, groupe=groupe))
                db.session.commit()
                total = data['montant'] + sum(l['montant'] for l in lignes)
                flash(f'Paiement de {total:.2f} € enregistré avec succès !', 'success')
                return redirect(url_for('liste_paiements'))
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement. Vérifiez les données saisies.", 'danger')
                return render_template('paiements/formulaire.html', paiement=None, locataires=locataires, categories=CATEGORIES_PAIEMENT)
        return render_template('paiements/formulaire.html', paiement=None, locataires=locataires, categories=CATEGORIES_PAIEMENT)

    @app.route('/paiements/<int:id>/modifier', methods=['GET', 'POST'])
    def modifier_paiement(id):
        paiement = db.get_or_404(Paiement, id)
        locataires = Locataire.query.filter(
            (Locataire.actif.is_(True)) | (Locataire.id == paiement.locataire_id)
        ).all()
        if request.method == 'POST':
            data = _parse_paiement_form(request.form)
            erreur = _validate_paiement_data(data)
            if erreur:
                flash(erreur, 'danger')
                return render_template('paiements/formulaire.html', paiement=paiement, locataires=locataires, categories=CATEGORIES_PAIEMENT)
            try:
                for key, value in data.items():
                    setattr(paiement, key, value)
                db.session.commit()
                flash('Paiement modifié avec succès !', 'success')
                return redirect(url_for('liste_paiements'))
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement. Vérifiez les données saisies.", 'danger')
                return render_template('paiements/formulaire.html', paiement=paiement, locataires=locataires, categories=CATEGORIES_PAIEMENT)
        return render_template('paiements/formulaire.html', paiement=paiement, locataires=locataires, categories=CATEGORIES_PAIEMENT)

    @app.route('/paiements/<int:id>/supprimer', methods=['POST'])
    def supprimer_paiement(id):
        paiement = db.get_or_404(Paiement, id)
        try:
            db.session.delete(paiement)
            db.session.commit()
            flash('Paiement supprimé avec succès !', 'success')
        except Exception:
            db.session.rollback()
            flash('Erreur lors de la suppression du paiement.', 'danger')
        return redirect(url_for('liste_paiements'))

    # ==================== ROUTES QUITTANCES ====================

    @app.route('/quittances')
    def liste_quittances():
        locataires = Locataire.query.filter_by(actif=True).all()
        now = date.today().strftime('%Y-%m')
        return render_template('quittances/liste.html', locataires=locataires, now=now)

    @app.route('/quittances/generer/<int:locataire_id>/<mois>')
    def generer_quittance(locataire_id, mois):
        locataire = db.get_or_404(Locataire, locataire_id)

        try:
            parts = mois.split('-')
            if len(parts) != 2:
                raise ValueError
            annee = parts[0]
            mois_num = int(parts[1])
            int(annee)
            if mois_num < 1 or mois_num > 12:
                raise ValueError
        except (ValueError, AttributeError):
            flash('Format de mois invalide.', 'danger')
            return redirect(url_for('liste_quittances'))

        mois_nom = MOIS_NOMS[mois_num]
        bailleur = Bailleur.query.first()
        paiements = Paiement.query.filter_by(
            locataire_id=locataire_id, mois_concerne=mois
        ).order_by(Paiement.date_paiement).all()

        paiements_loyer = [p for p in paiements if p.categorie == 'loyer']
        autres = [p for p in paiements if p.categorie != 'loyer']
        total_paiements = round(sum(p.montant for p in paiements), 2)
        total_loyer = round(sum(p.montant for p in paiements_loyer), 2)
        debut, fin = locataire.periode(mois)
        loyer_hc = locataire.loyer_hc_a(debut)
        loyer_du = round(loyer_hc + locataire.charges, 2)
        # Une quittance n'est due que pour un loyer intégralement réglé ;
        # sinon il s'agit d'un simple reçu (art. 21 loi n° 89-462).
        paiement_complet = bool(paiements_loyer) and total_loyer + 0.005 >= loyer_du
        dates_paiement = sorted({p.date_paiement for p in paiements})

        return render_template('quittances/quittance.html',
                             locataire=locataire,
                             bailleur=bailleur,
                             paiements=paiements,
                             autres=autres,
                             total_paiements=total_paiements,
                             total_loyer=total_loyer,
                             loyer_hc=loyer_hc,
                             loyer_du=loyer_du,
                             reste_du=max(round(loyer_du - total_loyer, 2), 0),
                             paiement_complet=paiement_complet,
                             dates_paiement=dates_paiement,
                             numero=locataire.numero_quittance(mois),
                             debut=debut,
                             fin=fin,
                             mois=mois,
                             mois_nom=mois_nom,
                             annee=annee,
                             date_generation=date.today())

    # ==================== ROUTES PARAMÈTRES ====================

    @app.route('/parametres', methods=['GET', 'POST'])
    def parametres():
        bailleur = Bailleur.query.first()
        if request.method == 'POST':
            try:
                nom = request.form.get('nom', '').strip()
                adresse = request.form.get('adresse', '').strip()
                if not nom or not adresse:
                    flash('Le nom et l\'adresse sont obligatoires.', 'danger')
                    return render_template('parametres.html', bailleur=bailleur)

                fields = {
                    'nom': nom,
                    'adresse': adresse,
                    'code_postal': request.form.get('code_postal', ''),
                    'ville': request.form.get('ville', ''),
                    'telephone': request.form.get('telephone', ''),
                    'email': request.form.get('email', ''),
                    'siret': request.form.get('siret', ''),
                }

                fichier = request.files.get('signature')
                signature = None
                if fichier and fichier.filename:
                    contenu = fichier.read(TAILLE_MAX_SIGNATURE + 1)
                    mime = _type_image(contenu)
                    if len(contenu) > TAILLE_MAX_SIGNATURE:
                        flash('La signature ne doit pas dépasser 1 Mo.', 'danger')
                        return render_template('parametres.html', bailleur=bailleur)
                    if not mime:
                        flash('La signature doit être une image PNG ou JPEG.', 'danger')
                        return render_template('parametres.html', bailleur=bailleur)
                    signature = (contenu, mime)

                if bailleur:
                    for key, value in fields.items():
                        setattr(bailleur, key, value)
                else:
                    bailleur = Bailleur(**fields)
                    db.session.add(bailleur)

                if signature:
                    bailleur.signature, bailleur.signature_mime = signature
                elif request.form.get('supprimer_signature'):
                    bailleur.signature, bailleur.signature_mime = None, None

                db.session.commit()
                flash('Paramètres enregistrés avec succès !', 'success')
                return redirect(url_for('parametres'))
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement des paramètres.", 'danger')
        return render_template('parametres.html', bailleur=bailleur)

    @app.route('/signature')
    def signature_bailleur():
        bailleur = Bailleur.query.first()
        if not bailleur or not bailleur.signature:
            abort(404)
        return Response(bailleur.signature, mimetype=bailleur.signature_mime,
                        headers={'Cache-Control': 'no-store'})

    # ==================== ROUTES RÉVISION DU LOYER (IRL) ====================

    @app.route('/locataires/<int:id>/revision', methods=['GET', 'POST'])
    def reviser_loyer(id):
        locataire = db.get_or_404(Locataire, id)
        aujourd_hui = date.today()
        derniere = locataire.revisions[-1] if locataire.revisions else None

        if request.method == 'POST':
            trimestre = _safe_int(request.form.get('trimestre'))
            annee_indice = _safe_int(request.form.get('annee_indice'))
            date_effet = _safe_date(request.form.get('date_effet'))
            indice_ancien = _safe_float(request.form.get('indice_ancien'))
            indice_nouveau = _safe_float(request.form.get('indice_nouveau'))
            ancien_loyer = _safe_float(request.form.get('ancien_loyer'))
            erreur = None
            if trimestre not in (1, 2, 3, 4) or not annee_indice:
                erreur = "Indiquez le trimestre et l'année de l'indice."
            elif not date_effet:
                erreur = "La date d'effet est obligatoire."
            elif date_effet <= locataire.date_debut_bail:
                erreur = "La date d'effet doit être postérieure au début du bail."
            elif derniere and date_effet <= derniere.date_effet:
                erreur = "La date d'effet doit être postérieure à la dernière révision."
            elif not indice_ancien or not indice_nouveau or indice_ancien <= 0 or indice_nouveau <= 0:
                erreur = 'Les deux indices doivent être renseignés.'
            elif not ancien_loyer or ancien_loyer <= 0:
                erreur = 'Le loyer actuel doit être positif.'
            if erreur:
                flash(erreur, 'danger')
                return redirect(url_for('reviser_loyer', id=id))

            nouveau_loyer = round(ancien_loyer * indice_nouveau / indice_ancien, 2)
            revision = RevisionLoyer(
                locataire_id=id, date_effet=date_effet, ancien_loyer=ancien_loyer,
                nouveau_loyer=nouveau_loyer, trimestre=trimestre, annee_indice=annee_indice,
                indice_ancien=indice_ancien, indice_nouveau=indice_nouveau,
            )
            try:
                db.session.add(revision)
                locataire.loyer_mensuel = nouveau_loyer
                if not locataire.irl_trimestre:
                    locataire.irl_trimestre = trimestre
                db.session.commit()
            except Exception:
                db.session.rollback()
                flash("Erreur lors de l'enregistrement de la révision.", 'danger')
                return redirect(url_for('reviser_loyer', id=id))
            flash(f'Loyer révisé : {ancien_loyer:.2f} € → {nouveau_loyer:.2f} € '
                  f'à compter du {date_effet.strftime("%d/%m/%Y")}.', 'success')
            return redirect(url_for('detail_locataire', id=id, avis=revision.id))

        # Proposition : date anniversaire du bail
        debut = locataire.date_debut_bail
        def anniversaire(annee):
            try:
                return debut.replace(year=annee)
            except ValueError:  # 29 février
                return date(annee, 2, 28)
        date_effet = anniversaire(aujourd_hui.year)
        note_retard = None
        if date_effet <= debut:
            date_effet = anniversaire(debut.year + 1)
        elif date_effet < aujourd_hui:
            if derniere is None or derniere.date_effet < date_effet:
                note_retard = date_effet
                date_effet = aujourd_hui
            else:
                date_effet = anniversaire(aujourd_hui.year + 1)

        trimestre = locataire.irl_trimestre or 0
        proposition = None
        erreur_insee = None
        try:
            donnees = irl.recuperer_irl()
        except (OSError, ValueError) as exc:
            donnees = None
            erreur_insee = str(exc)
        if donnees and trimestre:
            proposition = irl.indices_revision(donnees, trimestre, date_effet)

        return render_template('locataires/revision.html',
                             locataire=locataire,
                             date_effet=date_effet,
                             note_retard=note_retard,
                             trimestre=trimestre,
                             trimestres=TRIMESTRES_IRL,
                             proposition=proposition,
                             donnees_irl=_irl_pour_js(donnees),
                             erreur_insee=erreur_insee,
                             ancien_loyer=locataire.loyer_hc_a(date_effet - timedelta(days=1)))

    @app.route('/revisions/<int:id>/avis')
    def avis_revision(id):
        revision = db.get_or_404(RevisionLoyer, id)
        return render_template('revisions/avis.html',
                             revision=revision,
                             locataire=revision.locataire,
                             bailleur=Bailleur.query.first(),
                             trimestre_nom=dict(TRIMESTRES_IRL)[revision.trimestre],
                             date_generation=date.today())

    @app.route('/revisions/<int:id>/supprimer', methods=['POST'])
    def supprimer_revision(id):
        revision = db.get_or_404(RevisionLoyer, id)
        locataire = revision.locataire
        if revision is not locataire.revisions[-1]:
            flash('Seule la dernière révision peut être annulée.', 'danger')
            return redirect(url_for('detail_locataire', id=locataire.id))
        locataire.loyer_mensuel = revision.ancien_loyer
        db.session.delete(revision)
        db.session.commit()
        flash(f'Révision annulée : loyer remis à {revision.ancien_loyer:.2f} €.', 'success')
        return redirect(url_for('detail_locataire', id=locataire.id))

    # ==================== ROUTES DOCUMENTS (BAIL, ÉTAT DES LIEUX) ====================

    @app.route('/locataires/<int:id>/bail')
    def generer_bail(id):
        locataire = db.get_or_404(Locataire, id)
        if locataire.bien.type_bien != 'appartement':
            flash("La génération du bail n'est proposée que pour un logement : un bail commercial "
                  "relève d'un autre régime (code de commerce).", 'warning')
            return redirect(url_for('detail_locataire', id=id))
        bailleur = Bailleur.query.first()
        bien = locataire.bien
        personne_morale = bool(bailleur and bailleur.siret)
        if bien.meuble:
            duree = '1 an'
        else:
            duree = '6 ans' if personne_morale else '3 ans'
        plafond_depot = locataire.loyer_mensuel * (2 if bien.meuble else 1)
        return render_template('documents/bail.html',
                             locataire=locataire, bailleur=bailleur, bien=bien,
                             personne_morale=personne_morale, duree=duree,
                             plafond_depot=plafond_depot,
                             trimestre_nom=dict(TRIMESTRES_IRL).get(locataire.irl_trimestre),
                             date_generation=date.today())

    @app.route('/locataires/<int:id>/etat-des-lieux')
    def generer_etat_des_lieux(id):
        locataire = db.get_or_404(Locataire, id)
        type_edl = 'sortie' if request.args.get('type') == 'sortie' else 'entree'
        bien = locataire.bien
        if bien.type_bien == 'appartement':
            nb = max(bien.nb_pieces or 2, 1)
            pieces = ['Entrée / dégagement', 'Séjour'] + \
                     [f'Chambre {i}' for i in range(1, nb)] + \
                     ['Cuisine', "Salle de bain / salle d'eau", 'WC', 'Annexes (cave, balcon, parking…)']
        else:
            pieces = ['Surface de vente / bureau', 'Réserve', 'Sanitaires', 'Façade / vitrine', 'Annexes']
        return render_template('documents/etat_des_lieux.html',
                             locataire=locataire, bailleur=Bailleur.query.first(), bien=bien,
                             type_edl=type_edl, pieces=pieces, elements=ELEMENTS_EDL,
                             date_generation=date.today())

    # ==================== AIDE À LA DÉCLARATION D'IMPÔTS ====================

    @app.route('/impots')
    def aide_impots():
        aujourd_hui = date.today()
        annee = _safe_int(request.args.get('annee'), aujourd_hui.year - 1)
        if not 1900 <= annee <= 2200:
            annee = aujourd_hui.year - 1
        annees = sorted({aujourd_hui.year - 1, aujourd_hui.year} | {
            int(a[0]) for a in db.session.query(func.distinct(func.strftime('%Y', Paiement.date_paiement))).all()
            if a[0] and a[0].isdigit()
        }, reverse=True)
        return render_template('impots.html',
                             annee=annee,
                             annees=annees,
                             synthese=synthese_fiscale(annee),
                             seuil_foncier=SEUIL_MICRO_FONCIER,
                             seuil_bic=SEUIL_MICRO_BIC,
                             en_periode=rappel_declaration() == annee)

    # ==================== ROUTES STATISTIQUES ====================

    @app.route('/statistiques')
    def statistiques():
        date_courante = date.today()

        # Année sélectionnée (défaut = année courante)
        annee = _safe_int(request.args.get('annee'), date_courante.year)
        if not 1900 <= annee <= 2200:
            annee = date_courante.year

        # Années disponibles (celles qui ont des paiements + année courante)
        annees_db = db.session.query(
            func.distinct(func.substr(Paiement.mois_concerne, 1, 4))
        ).all()
        annees_disponibles = sorted(set(
            [int(a[0]) for a in annees_db if a[0] and a[0].isdigit()] + [date_courante.year]
        ), reverse=True)

        # Revenus par bien et par mois pour l'année sélectionnée
        mois_min = f'{annee}-01'
        mois_max = f'{annee}-12'

        revenus_par_bien_bruts = db.session.query(
            Paiement.mois_concerne,
            Bien.id,
            Bien.nom,
            Bien.type_bien,
            func.sum(Paiement.montant)
        ).join(Locataire, Paiement.locataire_id == Locataire.id
        ).join(Bien, Locataire.bien_id == Bien.id
        ).filter(
            Paiement.mois_concerne >= mois_min,
            Paiement.mois_concerne <= mois_max
        ).group_by(Paiement.mois_concerne, Bien.id).all()

        # Construire la structure pour le template
        biens_list = Bien.query.order_by(Bien.id).all()

        revenus_par_bien = {}
        for bien in biens_list:
            revenus_par_bien[bien.id] = {
                'nom': bien.nom,
                'type_bien': bien.type_bien,
                'mois': {}
            }
        for mois_c, bien_id, nom, type_bien, total in revenus_par_bien_bruts:
            if bien_id in revenus_par_bien:
                revenus_par_bien[bien_id]['mois'][mois_c] = float(total or 0)

        # Labels des 12 mois de l'année
        mois_labels = []
        mois_keys = []
        for m in range(1, 13):
            mois_labels.append(MOIS_NOMS_COURTS[m])
            mois_keys.append(f'{annee}-{m:02d}')

        # Revenus mensuels globaux (pour le résumé)
        revenus_mensuels = []
        for i, mois_str in enumerate(mois_keys):
            total = sum(
                revenus_par_bien[bid]['mois'].get(mois_str, 0)
                for bid in revenus_par_bien
            )
            revenus_mensuels.append({
                'mois': mois_labels[i],
                'total': total
            })

        # Stats par bien (occupancy, totaux)
        biens_stats = []
        biens = Bien.query.options(joinedload(Bien.locataires)).all()

        totaux_par_locataire = dict(db.session.query(
            Paiement.locataire_id,
            func.sum(Paiement.montant)
        ).group_by(Paiement.locataire_id).all())

        for bien in biens:
            locataire = bien.locataire_actuel
            total_percu = totaux_par_locataire.get(locataire.id, 0) or 0 if locataire else 0
            biens_stats.append({
                'bien': bien,
                'locataire': locataire,
                'total_percu': total_percu
            })

        return render_template('statistiques.html',
                             annee=annee,
                             annees_disponibles=annees_disponibles,
                             mois_labels=mois_labels,
                             mois_keys=mois_keys,
                             biens_list=biens_list,
                             revenus_par_bien=revenus_par_bien,
                             revenus_mensuels=revenus_mensuels,
                             biens_stats=biens_stats)


# ==================== INITIALISATION ====================

def _migrate_db():
    """Ajoute les colonnes manquantes pour les mises à jour."""
    from sqlalchemy import inspect, text
    inspector = inspect(db.engine)
    migrations = {
        'locataire': {
            'civilite': 'VARCHAR(5)',
            'raison_sociale': 'VARCHAR(200)',
            'siret': 'VARCHAR(14)',
            'dirigeant': 'VARCHAR(200)',
            'jour_debut_periode': 'INTEGER DEFAULT 1',
            'irl_trimestre': 'INTEGER',
        },
        'bien': {
            'meuble': 'BOOLEAN DEFAULT 0',
            'nb_pieces': 'INTEGER',
            'dpe_classe': 'VARCHAR(1)',
            'periode_construction': 'VARCHAR(20)',
            'chauffage': 'VARCHAR(20)',
            'eau_chaude': 'VARCHAR(20)',
            'equipements': 'TEXT',
        },
        'paiement': {
            'libelle': 'VARCHAR(200)',
            'groupe': 'VARCHAR(32)',
        },
        'bailleur': {
            'signature': 'BLOB',
            'signature_mime': 'VARCHAR(30)',
        },
    }
    tables = inspector.get_table_names()
    for table, colonnes_attendues in migrations.items():
        if table not in tables:
            continue
        existantes = {col['name'] for col in inspector.get_columns(table)}
        for col_name, col_type in colonnes_attendues.items():
            if col_name not in existantes:
                db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN {col_name} {col_type}'))
    db.session.commit()


def init_db(app):
    """Initialise la base de données."""
    db_path = app.config.get('DB_PATH')
    if db_path and app.config.get('DATA_DIR'):
        try:
            cible = _sauvegarder_db(db_path, app.config['DATA_DIR'])
            if cible:
                print(f"Sauvegarde de la base : {cible}")
        except OSError as exc:
            print(f"Attention : sauvegarde impossible ({exc})")

    with app.app_context():
        db.create_all()
        _migrate_db()
