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
    assert '29 Février 2024' in html
    assert 'REÇU DE PAIEMENT PARTIEL' in html
    assert 'donne quittance' not in html


def test_statistiques_apostrophe(app, client):
    with app.app_context():
        db.session.get(Bien, 1).nom = "Local de l'Église"
        db.session.commit()
    html = client.get('/statistiques?annee=99999').get_data(as_text=True)
    assert '&#39;' not in html.split('<script>')[-1]
