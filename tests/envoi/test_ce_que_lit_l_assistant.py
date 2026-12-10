# SPDX-License-Identifier: MIT
"""Par la clé d'API, l'assistant ne lit que les messages joints ; un envoi refusé en partie nomme les adresses
refusées à la page, jamais au journal."""
from __future__ import annotations

from socle.http_local import ErreurHTTP
from tests.assistant_api.test_exigences_b import BaseApi
from tests.envoi.test_envoi import BaseEnvoi


class TestReglesNonOffertes(BaseApi):
    def test_lire_regles_absent_et_refuse(self):
        self.s.ajouter_regle({'format': 1, 'nom': 'Règle sans rapport', 'si': {'champ': 'objet', 'op': 'contient',
                              'valeur': 'facture'}, 'alors': [{'action': 'marquer_lu'}]})
        self.envoyer()
        noms = [o['name'] for o in self.faux.requetes[0]['corps']['tools']]
        self.assertNotIn('lire_regles', noms)
        self.assertIn('lire_message', noms)
        res, _x = self.s._discussion.executer('lire_regles', {})
        self.assertIn('refus', res)
        self.assertNotIn('Règle sans rapport', str(res))


class TestAdressesRefusees(BaseEnvoi):
    def test_page_nomme_les_refusees_journal_non(self):
        self.smtp.refuser = {'refuse@destinataire.example'}
        b = self.neuf(dest=('client@destinataire.example', 'refuse@destinataire.example'))
        a = self.apercu(b['id'])
        with self.assertRaises(ErreurHTTP) as e:
            self.executer(a)
        self.assertEqual(e.exception.code, 'envoye_en_partie')
        self.assertIn('refuse@destinataire.example', e.exception.detail)
        self.assertNotIn('client@destinataire.example', e.exception.detail)
        self.assertNotIn('refuse@destinataire.example', self.journal_texte())
