# SPDX-License-Identifier: MIT
"""Routes servies (contrat complet : `contrats/http-routes.md`).
Toute route exige le cookie de session, et toute route POST en plus `X-Luz-Requete: 1`. Corbeille sur clic
(`mail/corbeille.py`) : aperçu puis jeton à usage unique ;
aucune route de suppression définitive."""
from __future__ import annotations

from pathlib import Path

from socle.http_local import ID

WEB = Path(__file__).resolve().parent / 'web'
STATIQUES = {'/app.js': ('app.js', 'text/javascript; charset=utf-8'),
             '/textes.js': ('textes.js', 'text/javascript; charset=utf-8'),
             '/style.css': ('style.css', 'text/css; charset=utf-8')}
ROUTES = (
    ('GET', '/api/etat', 'etat'),
    ('GET', '/api/boites', 'boites'),
    ('GET', '/api/boites/prereglages', 'prereglages'),
    ('GET', '/api/boites/' + ID + '/libelles', 'boite_libelles_lire'),
    ('GET', '/api/messages', 'messages'),
    ('GET', '/api/messages/' + ID, 'message'),
    ('GET', '/api/etiquettes', 'etiquettes'),
    ('GET', '/api/regles', 'regles'),
    ('GET', '/api/passes', 'passes'),
    ('GET', '/api/passes/' + ID, 'passe'),
    ('GET', '/api/journal', 'journal_lire'),
    ('GET', '/api/reglages', 'reglages'),
    ('POST', '/api/reglages', 'reglages_modifier'),
    ('POST', '/api/groupe/apercu', 'groupe_apercu'),
    ('POST', '/api/releve', 'releve_lancer'),
    ('GET', '/api/releve/etat', 'releve_etat'),
    ('POST', '/api/releve/arreter', 'releve_arreter'),
    # Boîtes IMAP : le mot de passe voyage dans le corps JSON seulement, va au coffre, ne revient jamais.
    ('POST', '/api/boites', 'boite_creer'),
    ('POST', '/api/boites/tester', 'boite_tester'),
    ('POST', '/api/boites/' + ID + '/modifier', 'boite_modifier'),
    ('POST', '/api/boites/' + ID + '/mot-de-passe', 'boite_mot_de_passe'),
    ('POST', '/api/boites/' + ID + '/retirer', 'boite_retirer'),
    ('POST', '/api/boites/' + ID + '/libelles', 'boite_libelles'),
    ('POST', '/api/boites/' + ID + '/libelles/reporter', 'boite_libelles_reporter'),
    ('POST', '/api/messages/' + ID + '/etiquettes', 'message_etiqueter'),
    ('POST', '/api/regles/valider', 'regles_valider'),
    ('POST', '/api/regles', 'regle_creer'),
    ('POST', '/api/regles/' + ID + '/activer', 'regle_activer'),
    ('POST', '/api/regles/' + ID + '/modifier', 'regle_modifier'),
    ('POST', '/api/regles/' + ID + '/retirer', 'regle_retirer'),
    ('POST', '/api/tri/simuler', 'tri_simuler'),
    ('POST', '/api/tri/apercu', 'tri_apercu'),
    ('POST', '/api/tri/' + ID + '/appliquer', 'tri_appliquer'),
    ('POST', '/api/tri/' + ID + '/apercu-annulation', 'tri_apercu_annulation'),
    ('POST', '/api/tri/' + ID + '/annuler', 'tri_annuler'),
    ('POST', '/api/donnees/effacer', 'donnees_effacer'),
    # Brouillons (texte brut) et envoi sur clic (réglage, aperçu, jeton, adresse retapée).
    ('GET', '/api/brouillons', 'brouillons'),
    ('GET', '/api/brouillons/' + ID, 'brouillon'),
    ('POST', '/api/brouillons', 'brouillon_creer'),
    ('POST', '/api/brouillons/repondre', 'brouillon_repondre'),
    ('POST', '/api/brouillons/' + ID + '/modifier', 'brouillon_modifier'),
    ('POST', '/api/brouillons/' + ID + '/abandonner', 'brouillon_abandonner'),
    ('POST', '/api/brouillons/' + ID + '/parti', 'brouillon_marquer_parti'),
    ('POST', '/api/brouillons/' + ID + '/pas-parti', 'brouillon_marquer_non_parti'),
    ('POST', '/api/envois/apercu', 'envoi_apercu'),
    ('POST', '/api/envois/' + ID + '/executer', 'envoi_executer'),
    ('POST', '/api/corbeille/apercu', 'corbeille_apercu'),
    ('POST', '/api/corbeille/executer', 'corbeille_executer'),
    ('GET', '/api/assistant', 'assistant'),
    ('POST', '/api/assistant/activer', 'assistant_activer'),
    ('GET', '/api/assistant/activite', 'assistant_activite'),
    ('GET', '/api/assistant/propositions', 'assistant_propositions'),
    ('POST', '/api/assistant/propositions/' + ID + '/accepter', 'assistant_accepter'),
    ('POST', '/api/assistant/propositions/' + ID + '/refuser', 'assistant_refuser'),
    # Assistant par clé d'API (contrats/assistant-api.md) : clé au coffre, un tour par requête.
    ('GET', '/api/assistant/api', 'assistant_api'),
    ('POST', '/api/assistant/api/configurer', 'assistant_api_configurer'),
    ('POST', '/api/assistant/api/retirer-cle', 'assistant_api_retirer_cle'),
    ('POST', '/api/assistant/api/plafonds', 'assistant_api_plafonds'),
    ('POST', '/api/assistant/discussion/apercu', 'assistant_discussion_apercu'),
    ('POST', '/api/assistant/discussion/demander', 'assistant_discussion_demander'),
    ('POST', '/api/assistant/discussion/continuer', 'assistant_discussion_continuer'),
    ('POST', '/api/assistant/discussion/arreter', 'assistant_discussion_arreter'),
    ('POST', '/api/assistant/discussion/effacer', 'assistant_discussion_effacer'),
)
