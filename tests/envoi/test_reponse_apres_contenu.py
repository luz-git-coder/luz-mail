# SPDX-License-Identifier: MIT
"""Après le contenu (DATA), seul un refus explicite du serveur (4xx, 5xx) rouvre le brouillon ; une réponse
absente, illisible ou inattendue le laisse « à vérifier »."""
from __future__ import annotations

from tests.envoi.test_envoi import BaseEnvoi


class TestReponseApresContenu(BaseEnvoi):
    def envoyer(self, reponse):
        self.smtp.reponse_apres_data = reponse
        b = self.neuf()
        r = self.erreur(lambda: self.executer(self.apercu(b['id'])))
        self.smtp.reponse_apres_data = None
        return r, self.s.brouillon({}, id=b['id'])['brouillon']

    def test_reponse_illisible_a_verifier(self):
        for reponse in ('xx illisible', '2', '354 encore', '221 fin'):
            r, e = self.envoyer(reponse)
            self.assertEqual(r, (502, 'envoi_a_verifier'), reponse)
            self.assertEqual((e['statut'], e['a_verifier']), ('brouillon', True), reponse)
            self.assertEqual(self.erreur(lambda: self.apercu(e['id'])), (409, 'envoi_a_verifier'))

    def test_refus_explicite_rouvre(self):
        for reponse in ('451 plus tard', '552 trop gros', '554 refuse'):
            r, e = self.envoyer(reponse)
            self.assertEqual(r, (502, 'envoi_echoue'), reponse)
            self.assertEqual((e['statut'], e['a_verifier']), ('brouillon', False), reponse)

    def test_acceptation(self):
        self.smtp.reponse_apres_data = '250 accepte'
        b = self.neuf()
        self.assertTrue(self.executer(self.apercu(b['id']))['envoye'])
