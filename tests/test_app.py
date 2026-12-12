"""Tests de non-régression (pytest)."""
import re
from datetime import date

import pytest

from gestion_locative.app import (
    Bien, Locataire, Paiement, calculer_impayes, create_app, db, init_db,
)


@pytest.fixture
def app(tmp_path):
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': f"sqlite:///{tmp_path / 'test.db'}",
    })
    init_db(app)
    with app.app_context():
        bien = Bien(nom='Appartement', type_bien='appartement', adresse='1 rue A',
                    charges_mensuelles=150)
        db.session.add_all([bien, Bien(nom='Local', type_bien='local_commercial', adresse='2 rue B')])
        db.session.flush()
        loc = Locataire(nom='Dupont', prenom='Jean', bien_id=bien.id,
                        date_debut_bail=date(2024, 1, 10), loyer_mensuel=850,
                        jour_paiement=5, actif=True)
        db.session.add(loc)
        db.session.commit()
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def _token(client, url):
    html = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def test_post_sans_csrf_refuse(app, client):
    r = client.post('/biens/1/supprimer')
    assert r.status_code == 302
    with app.app_context():
        assert db.session.get(Bien, 1) is not None


def test_hote_etranger_refuse(client):
    assert client.get('/', headers={'Host': 'evil.example:5000'}).status_code == 400
    assert client.get('/', headers={'Host': '127.0.0.1:5000'}).status_code == 200


def test_bien_avec_locataire_non_supprimable(app, client):
    token = _token(client, '/biens/1')
    client.post('/biens/1/supprimer', data={'csrf_token': token})
    with app.app_context():
        assert db.session.get(Bien, 1) is not None


def test_ajout_paiement_valide_et_invalide(app, client):
    token = _token(client, '/paiements/ajouter')
    base = {'csrf_token': token, 'locataire_id': '1', 'montant': '1000',
            'date_paiement': '2024-02-03', 'categorie': 'loyer'}
    client.post('/paiements/ajouter', data={**base, 'mois_concerne': '2024-13'})
    client.post('/paiements/ajouter', data={**base, 'mois_concerne': '2024-02', 'categorie': 'x'})
    client.post('/paiements/ajouter', data={**base, 'mois_concerne': '2024-02'})
    with app.app_context():
        assert Paiement.query.count() == 1


def test_impayes_partiels_et_fin_de_bail(app):
    with app.app_context():
        loc = db.session.get(Locataire, 1)  # loyer total = 850 + 150 = 1000
        db.session.add_all([
            Paiement(locataire_id=1, montant=1000, date_paiement=date(2024, 1, 5),
                     mois_concerne='2024-01', categorie='loyer'),
            Paiement(locataire_id=1, montant=600, date_paiement=date(2024, 2, 5),
                     mois_concerne='2024-02', categorie='loyer'),
        ])
        db.session.commit()
        # jour de paiement (5) pas encore passé le 04/04 : avril pas encore dû
        assert calculer_impayes(loc, date(2024, 4, 4)) == [('2024-02', 400), ('2024-03', 1000)]
        loc.date_fin_bail = date(2024, 2, 28)
        assert calculer_impayes(loc, date(2024, 6, 20)) == [('2024-02', 400)]


def test_quittance_bissextile_et_partielle(app, client):
    with app.app_context():
        db.session.add(Paiement(locataire_id=1, montant=500, date_paiement=date(2024, 2, 5),
                                mois_concerne='2024-02', categorie='loyer'))
        db.session.commit()
    html = client.get('/quittances/generer/1/2024-02').get_data(as_text=True)
    assert '29/02/2024' in html
    assert 'REÇU DE PAIEMENT PARTIEL' in html
    assert 'donne quittance' not in html


def test_statistiques_apostrophe(app, client):
    with app.app_context():
        db.session.get(Bien, 1).nom = "Local de l'Église"
        db.session.commit()
    html = client.get('/statistiques?annee=99999').get_data(as_text=True)
    assert '&#39;' not in html.split('<script>')[-1]


# ==================== Quittance, versement groupé, signature, IRL ====================

import sqlite3

from gestion_locative import irl
from gestion_locative.app import Bailleur, RevisionLoyer

PNG_1PX = bytes.fromhex(
    '89504e470d0a1a0a0000000d4948445200000001000000010806000000'
    '1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082'
)


def _locataire_date_a_date(app):
    """Bail du 06/03/2026, loyer 1115 + 85 de charges, période du 6 au 5."""
    with app.app_context():
        bien = db.session.get(Bien, 1)
        bien.charges_mensuelles = 85
        loc = db.session.get(Locataire, 1)
        loc.date_debut_bail = date(2026, 3, 6)
        loc.loyer_mensuel = 1115
        loc.jour_debut_periode = 6
        db.session.commit()


def test_periode_date_a_date_et_numero(app):
    _locataire_date_a_date(app)
    with app.app_context():
        loc = db.session.get(Locataire, 1)
        assert loc.periode('2026-10') == (date(2026, 10, 6), date(2026, 11, 5))
        assert loc.numero_quittance('2026-10') == 8
        assert loc.numero_quittance('2027-01') == 11
        loc.jour_debut_periode = 1
        assert loc.periode('2024-02') == (date(2024, 2, 1), date(2024, 2, 29))


def test_versement_groupe_et_quittance(app, client):
    _locataire_date_a_date(app)
    token = _token(client, '/paiements/ajouter')
    client.post('/paiements/ajouter', data={
        'csrf_token': token, 'locataire_id': '1', 'categorie': 'loyer', 'montant': '1200',
        'date_paiement': '2026-09-09', 'mois_concerne': '2026-10', 'mode_paiement': 'virement',
        'autre_categorie': ['ordures_menageres'], 'autre_libelle': ['TEOM du 6/03 au 31/12/2026'],
        'autre_montant': ['174'],
    })
    with app.app_context():
        lignes = Paiement.query.all()
        assert len(lignes) == 2 and len({p.groupe for p in lignes}) == 1 and lignes[0].groupe
    html = client.get('/quittances/generer/1/2026-10').get_data(as_text=True)
    assert 'QUITTANCE DE LOYER' in html and 'N° : 08' in html
    assert '€ 1 374' in html
    assert 'TEOM du 6/03 au 31/12/2026' in html
    assert 'du 06/10/2026' in html and '05/11/2026' in html
    assert 'sous réserve de tous mes droits' in html


def test_ligne_supplementaire_invalide_refusee(app, client):
    token = _token(client, '/paiements/ajouter')
    client.post('/paiements/ajouter', data={
        'csrf_token': token, 'locataire_id': '1', 'categorie': 'loyer', 'montant': '1000',
        'date_paiement': '2024-02-03', 'mois_concerne': '2024-02',
        'autre_categorie': ['ordures_menageres'], 'autre_libelle': ['TEOM'], 'autre_montant': ['-5'],
    })
    with app.app_context():
        assert Paiement.query.count() == 0


def test_signature(app, client):
    import io
    token = _token(client, '/parametres')
    base = {'csrf_token': token, 'nom': 'Bailleur', 'adresse': '5 rue X', 'ville': 'Pessac'}
    client.post('/parametres', data={**base, 'signature': (io.BytesIO(b'pas une image'), 's.png')},
                content_type='multipart/form-data')
    with app.app_context():
        assert Bailleur.query.first() is None
    client.post('/parametres', data={**base, 'signature': (io.BytesIO(PNG_1PX), 's.png')},
                content_type='multipart/form-data')
    r = client.get('/signature')
    assert r.status_code == 200 and r.mimetype == 'image/png' and r.data == PNG_1PX
    client.post('/parametres', data={**base, 'supprimer_signature': '1'})
    assert client.get('/signature').status_code == 404


SDMX = b'''<?xml version="1.0"?><m:Data xmlns:m="x"><Series>
<Obs TIME_PERIOD="2026-Q3" OBS_VALUE="148.06" DATE_JO="2026-10-16"/>
<Obs TIME_PERIOD="2026-Q1" OBS_VALUE="146.6" DATE_JO="2026-04-16"/>
<Obs TIME_PERIOD="2025-Q3" OBS_VALUE="145.77" DATE_JO="2025-10-17"/>
<Obs TIME_PERIOD="2025-Q1" OBS_VALUE="145.47" DATE_JO="2025-04-15"/>
<Obs TIME_PERIOD="2024-Q3" OBS_VALUE="144.51" DATE_JO="2024-10-15"/>
</Series></m:Data>'''


def test_choix_des_indices_irl():
    donnees = irl.analyser_sdmx(SDMX)
    nouveau, ancien = irl.indices_revision(donnees, 3, date(2027, 3, 6))
    assert nouveau[:2] == (2026, 148.06) and ancien[:2] == (2025, 145.77)
    # Avant la publication du T3 2026, on retient le T3 2025
    nouveau, ancien = irl.indices_revision(donnees, 3, date(2026, 9, 1))
    assert nouveau[:2] == (2025, 145.77) and ancien[:2] == (2024, 144.51)


def test_revision_loyer(app, client, monkeypatch):
    monkeypatch.setattr(irl, 'recuperer_irl', lambda timeout=10: irl.analyser_sdmx(SDMX))
    _locataire_date_a_date(app)
    with app.app_context():
        db.session.get(Locataire, 1).irl_trimestre = 3
        db.session.commit()
    html = client.get('/locataires/1/revision').get_data(as_text=True)
    assert 'value="148.06"' in html and 'value="145.77"' in html
    token = _token(client, '/locataires/1/revision')
    r = client.post('/locataires/1/revision', data={
        'csrf_token': token, 'trimestre': '3', 'annee_indice': '2026', 'date_effet': '2027-03-06',
        'indice_nouveau': '148.06', 'indice_ancien': '145.77', 'ancien_loyer': '1115',
    })
    assert r.status_code == 302
    with app.app_context():
        loc = db.session.get(Locataire, 1)
        rev = RevisionLoyer.query.one()
        assert rev.nouveau_loyer == round(1115 * 148.06 / 145.77, 2) == 1132.52
        assert loc.loyer_mensuel == 1132.52
        # Les termes antérieurs restent à l'ancien loyer
        assert loc.loyer_hc_a(date(2027, 2, 6)) == 1115
        assert loc.loyer_hc_a(date(2027, 3, 6)) == 1132.52
        assert loc.loyer_total_mois('2027-02') == 1200
        rev_id = rev.id
    avis = client.get(f'/revisions/{rev_id}/avis').get_data(as_text=True)
    assert '1 132,52' in avis and '06/03/2027' in avis
    client.post(f'/revisions/{rev_id}/supprimer', data={'csrf_token': token})
    with app.app_context():
        assert RevisionLoyer.query.count() == 0
        assert db.session.get(Locataire, 1).loyer_mensuel == 1115


def test_migration_ancienne_base(tmp_path):
    chemin = tmp_path / 'ancienne.db'
    con = sqlite3.connect(chemin)
    con.executescript('''
        CREATE TABLE bien (id INTEGER PRIMARY KEY, nom VARCHAR(100) NOT NULL, type_bien VARCHAR(50) NOT NULL,
            adresse VARCHAR(200) NOT NULL, surface FLOAT, description TEXT, charges_mensuelles FLOAT, date_acquisition DATE);
        CREATE TABLE locataire (id INTEGER PRIMARY KEY, nom VARCHAR(100) NOT NULL, prenom VARCHAR(100), email VARCHAR(120),
            telephone VARCHAR(20), date_naissance DATE, bien_id INTEGER NOT NULL, date_debut_bail DATE NOT NULL,
            date_fin_bail DATE, loyer_mensuel FLOAT NOT NULL, depot_garantie FLOAT, jour_paiement INTEGER, actif BOOLEAN);
        CREATE TABLE paiement (id INTEGER PRIMARY KEY, locataire_id INTEGER NOT NULL, montant FLOAT NOT NULL,
            date_paiement DATE NOT NULL, mois_concerne VARCHAR(7) NOT NULL, categorie VARCHAR(50) NOT NULL,
            mode_paiement VARCHAR(50), commentaire TEXT, quittance_generee BOOLEAN);
        CREATE TABLE bailleur (id INTEGER PRIMARY KEY, nom VARCHAR(200) NOT NULL, adresse VARCHAR(500) NOT NULL,
            code_postal VARCHAR(10), ville VARCHAR(100), telephone VARCHAR(20), email VARCHAR(120), siret VARCHAR(20));
        INSERT INTO bien VALUES (1, 'B', 'appartement', 'A', 10, '', 50, NULL);
        INSERT INTO locataire VALUES (1, 'N', 'P', '', '', NULL, 1, '2025-01-01', NULL, 500, 0, 1, 1);
    ''')
    con.commit()
    con.close()
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{chemin}'})
    init_db(app)
    with app.app_context():
        loc = db.session.get(Locataire, 1)
        assert loc.jour_debut_periode == 1 and loc.irl_trimestre is None
        assert loc.loyer_total == 550
    assert app.test_client().get('/locataires/1').status_code == 200


# ==================== Bail, état des lieux, aide fiscale ====================

from gestion_locative.app import rappel_declaration, synthese_fiscale


def test_bail_et_etat_des_lieux(app, client):
    with app.app_context():
        bien = db.session.get(Bien, 1)
        bien.nb_pieces, bien.dpe_classe, bien.periode_construction = 3, 'D', 'avant 1949'
        loc = db.session.get(Locataire, 1)
        loc.depot_garantie = 2000  # > 1 mois de loyer HC (850)
        loc.irl_trimestre = 2
        db.session.commit()
    bail = client.get('/locataires/1/bail').get_data(as_text=True)
    assert 'CONTRAT DE LOCATION' in bail and 'Durée du contrat : <strong>3 ans</strong>' in bail
    assert 'dépasse le maximum légal' in bail and '2e trimestre' in bail and 'plomb' in bail
    edl = client.get('/locataires/1/etat-des-lieux?type=sortie').get_data(as_text=True)
    assert 'ÉTAT DES LIEUX DE SORTIE' in edl and 'Chambre 2' in edl and 'Nouvelle adresse' in edl
    assert 'Inventaire du mobilier' not in edl


def test_bail_refuse_pour_local_commercial(app, client):
    with app.app_context():
        db.session.get(Locataire, 1).bien_id = 2
        db.session.commit()
    assert client.get('/locataires/1/bail').status_code == 302
    assert client.get('/locataires/1/etat-des-lieux').status_code == 200


def test_synthese_fiscale(app, client):
    with app.app_context():
        # loyer 850 + 150 de charges : 12 loyers encaissés en 2025, dont un payé en avance le 28/12/2024
        db.session.add(Paiement(locataire_id=1, montant=1000, date_paiement=date(2024, 12, 28),
                                mois_concerne='2025-01', categorie='loyer'))
        for m in range(2, 13):
            db.session.add(Paiement(locataire_id=1, montant=1000, date_paiement=date(2025, m, 3),
                                    mois_concerne=f'2025-{m:02d}', categorie='loyer'))
        db.session.add(Paiement(locataire_id=1, montant=174, date_paiement=date(2025, 3, 3),
                                mois_concerne='2025-03', categorie='ordures_menageres'))
        db.session.commit()
        s = synthese_fiscale(2025)
        assert s['lignes'][0]['loyers_cc'] == 11000
        assert s['foncier'] == 9350 and s['micro_foncier']
        assert s['lignes'][0]['remboursements'] == 174
    html = client.get('/impots?annee=2025').get_data(as_text=True)
    assert "pas une attestation fiscale" in html and '4BE' in html and '9350 €' in html


def test_rappel_declaration():
    assert rappel_declaration(date(2027, 4, 1)) == 2026
    assert rappel_declaration(date(2027, 6, 15)) == 2026
    assert rappel_declaration(date(2027, 6, 16)) is None
    assert rappel_declaration(date(2027, 3, 31)) is None


def test_civilite(app, client):
    token = _token(client, '/locataires/1/modifier')
    base = {'csrf_token': token, 'nom': 'MARTIN', 'prenom': 'Marie', 'bien_id': '1',
            'date_debut_bail': '2024-01-10', 'loyer_mensuel': '850', 'jour_paiement': '5',
            'jour_debut_periode': '1', 'actif': 'on'}
    client.post('/locataires/1/modifier', data=base)  # civilité manquante : refusé
    with app.app_context():
        assert db.session.get(Locataire, 1).nom == 'Dupont'
    client.post('/locataires/1/modifier', data={**base, 'civilite': 'mme'})
    with app.app_context():
        loc = db.session.get(Locataire, 1)
        assert loc.nom_civilite == 'Mme Marie MARTIN' and loc.appel == 'Madame'
        db.session.add(RevisionLoyer(locataire_id=1, date_effet=date(2025, 1, 10), ancien_loyer=850,
                                     nouveau_loyer=870, trimestre=2, annee_indice=2024,
                                     indice_ancien=140, indice_nouveau=143.3))
        db.session.add(Paiement(locataire_id=1, montant=1000, date_paiement=date(2024, 2, 5),
                                mois_concerne='2024-02', categorie='loyer'))
        db.session.commit()
    avis = client.get('/revisions/1/avis').get_data(as_text=True)
    assert '<p>Madame,</p>' in avis and "agréer, Madame, l'expression" in avis and 'Monsieur' not in avis
    assert 'Mme Marie MARTIN' in client.get('/quittances/generer/1/2024-02').get_data(as_text=True)
    with app.app_context():
        loc = db.session.get(Locataire, 1)
        loc.civilite = None
        assert loc.appel == 'Madame, Monsieur' and loc.nom_civilite == 'Marie MARTIN'
