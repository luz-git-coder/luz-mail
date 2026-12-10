# SPDX-License-Identifier: MIT
"""Voie B, interface (contrôle statique, sans navigateur). Onglets Discussion / Activité, aperçu, compteur,
« Arrêter », clé en champ masqué jamais relu, routes de la page = routes du serveur, et côté page : le code de la
discussion n'insère jamais de HTML et ne crée aucun lien. Le rendu réel (DOM, clics) reste ⚪ non contrôlé ici."""
from __future__ import annotations

import re
import unittest

from mail.routes import ROUTES
from tests.prise_ia.base import RACINE

WEB = RACINE / 'mail' / 'web'


class TestInterfaceDiscussion(unittest.TestCase):
    def setUp(self):
        self.html = (WEB / 'index.html').read_text(encoding='utf-8')
        self.js = (WEB / 'app.js').read_text(encoding='utf-8')
        debut = self.js.index('// --- Voie B : discussion')
        self.voie_b = self.js[debut:self.js.index('// --- Démarrage', debut)]

    def test_onglets_apercu_compteur_arreter(self):
        for ident in ('onglet-discussion', 'onglet-activite', 'corps-discussion', 'corps-activite', 'discussion-apercu',
                      'discussion-compteur', 'discussion-arreter', 'discussion-confirmer', 'form-cle-api', 'api-lu',
                      'api-experimental', 'api-destination', 'champ-api-format', 'champ-api-adresse', 'champ-api-port',
                      'form-api-plafonds', 'api-max-tokens', 'api-jetons-discussion'):
            self.assertEqual(self.html.count('id="%s"' % ident), 1, ident)
        self.assertIn('<input type="password" id="api-cle"', self.html)
        self.assertIn('discussion.arret', self.voie_b)
        self.assertIn("$('api-cle').value = ''", self.voie_b)          # la clé ne reste pas dans la page

    def test_aucune_insertion_de_html_ni_lien(self):
        for interdit in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', "'a'", '.href', 'eval('):
            self.assertNotIn(interdit, self.voie_b, interdit)
        self.assertIn('Domaine réel', self.voie_b)
        self.assertIn("rendreProposition(ul, x)", self.voie_b)            # Accepter / Refuser comme en voie A

    def test_routes_de_la_page_existent(self):
        serveur = {c for m, c, n in ROUTES}
        page = set(re.findall(r"'(/api/assistant/(?:api|discussion)[^']*)'", self.js))
        self.assertEqual(len(page), 9)                                   # + plafonds réglables depuis la page
        self.assertEqual(page - serveur, set())


    def test_suite_montree_puis_envoyee_sur_clic_seulement(self):
        self.assertNotIn('for (;;)', self.voie_b)                         # plus de relance automatique
        self.assertIn("api('discContinuer', {corps: {empreinte: a.empreinte}})", self.voie_b)
        self.assertIn('montrerSuite(r.suite_apercu)', self.voie_b)
        self.assertIn('octets_prochain_envoi', self.voie_b)

    def test_experimental_et_avance_affiches(self):
        self.assertIn('(expérimental)', self.html)
        self.assertIn('votre clé part vers l’adresse que vous saisissez', self.html)
        self.assertIn('<input type="number" id="api-port" min="1024" max="65535"', self.html)


if __name__ == '__main__':
    unittest.main()
