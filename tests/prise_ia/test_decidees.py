# SPDX-License-Identifier: MIT
"""Une proposition décidée garde sa trace — `decidee_le`, `decidee_par` et, pour un
classement accepté, la `passe` de tri appliquée (lus au journal, aucun changement de schéma)."""
from __future__ import annotations

from tests.prise_ia.base import NEUTRE, BaseDemo


class TestDecidees(BaseDemo):
    def proposer(self):
        return self.outils.appeler('proposer_tri', {'operations': [{'message_id': NEUTRE, 'action': 'archiver'}]})['proposition']

    def vue(self, ident):
        (p,) = [x for x in self.services.assistant_propositions({})['propositions'] if x['id'] == ident]
        return p

    def test_acceptee_refusee_et_en_attente(self):
        acceptee, refusee, attente = self.proposer(), self.proposer(), self.proposer()
        apercu = self.services.assistant_accepter({}, id=acceptee)
        self.services.tri_appliquer({'jeton': apercu['jeton'], 'empreinte': apercu['empreinte']}, id=apercu['passe'])
        self.services.assistant_refuser({}, id=refusee)
        a, r, e = self.vue(acceptee), self.vue(refusee), self.vue(attente)
        self.assertEqual((a['statut'], a['passe'], a['decidee_par']), ('acceptee', apercu['passe'], 'utilisateur'))
        self.assertTrue(isinstance(a['decidee_le'], str) and a['decidee_le'])
        self.assertEqual((r['statut'], r['passe'], r['decidee_par']), ('refusee', None, 'utilisateur'))
        self.assertTrue(r['decidee_le'])
        self.assertEqual((e['statut'], e['passe'], e['decidee_le'], e['decidee_par']), ('proposee', None, None, None))
        # Filtre par statut inchangé : les décidées n'apparaissent pas dans « proposee ».
        ids = [x['id'] for x in self.services.assistant_propositions({'statut': 'proposee'})['propositions']]
        self.assertEqual(ids, [attente])
