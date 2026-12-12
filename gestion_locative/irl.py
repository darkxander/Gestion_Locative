"""Indice de référence des loyers (IRL) publié par l'INSEE.

Source : série BDM 001515333 (API SDMX publique, sans clé).
"""
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date

URL_IRL = 'https://bdm.insee.fr/series/sdmx/data/SERIES_BDM/001515333?lastNObservations=16'
DUREE_CACHE = 6 * 3600

_cache = {'horodatage': 0.0, 'donnees': None}


def analyser_sdmx(contenu):
    """Extrait {(annee, trimestre): (valeur, date_publication)} d'une réponse SDMX."""
    racine = ET.fromstring(contenu)
    donnees = {}
    for obs in racine.iter():
        if not obs.tag.endswith('Obs'):
            continue
        periode, valeur = obs.get('TIME_PERIOD', ''), obs.get('OBS_VALUE')
        if '-Q' not in periode or not valeur:
            continue
        annee, trimestre = periode.split('-Q')
        publication = None
        if obs.get('DATE_JO'):
            try:
                publication = date.fromisoformat(obs.get('DATE_JO'))
            except ValueError:
                publication = None
        donnees[(int(annee), int(trimestre))] = (float(valeur), publication)
    if not donnees:
        raise ValueError("Réponse de l'INSEE sans valeur d'IRL")
    return donnees


def recuperer_irl(timeout=10):
    """Télécharge les derniers IRL (mis en cache 6 h). Lève OSError ou ValueError."""
    if _cache['donnees'] and time.time() - _cache['horodatage'] < DUREE_CACHE:
        return _cache['donnees']
    requete = urllib.request.Request(URL_IRL, headers={'User-Agent': 'gestion-locative'})
    with urllib.request.urlopen(requete, timeout=timeout) as reponse:
        donnees = analyser_sdmx(reponse.read())
    _cache.update(horodatage=time.time(), donnees=donnees)
    return donnees


def indices_revision(donnees, trimestre, date_revision):
    """Choisit les indices pour une révision à `date_revision`.

    Retourne ((annee, valeur, publication) du nouvel indice,
              (annee - 1, valeur, publication) de l'indice de l'année précédente)
    ou None si les données manquent. Le nouvel indice est le dernier publié
    pour le trimestre de référence à la date de révision (à défaut, le plus
    récent disponible).
    """
    candidats = sorted(
        (annee for (annee, t) in donnees if t == trimestre),
        reverse=True,
    )
    publies = [
        a for a in candidats
        if donnees[(a, trimestre)][1] is None or donnees[(a, trimestre)][1] <= date_revision
    ]
    for annee in (publies or candidats):
        precedent = donnees.get((annee - 1, trimestre))
        if precedent:
            nouveau = donnees[(annee, trimestre)]
            return (annee, nouveau[0], nouveau[1]), (annee - 1, precedent[0], precedent[1])
    return None
