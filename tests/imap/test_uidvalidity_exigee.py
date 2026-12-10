# SPDX-License-Identifier: MIT
"""Le connecteur IMAP refuse toute modification (STORE, MOVE, COPY, corbeille) sans UIDVALIDITY attendue :
aucune connexion, aucune commande."""
from __future__ import annotations

import re
import unittest

from mail.connecteur import ActionRefusee
from tests.imap import faux_imap as fx
from tests.imap import test_imap as ti


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestUidvalidityExigee(unittest.TestCase):
    setUpClass = classmethod(ti.TestImap.setUpClass.__func__)
    tearDownClass = classmethod(ti.TestImap.tearDownClass.__func__)
    setUp, tearDown, serveur, connecteur, contexte = (ti.TestImap.setUp, ti.TestImap.tearDown, ti.TestImap.serveur,
                                                      ti.TestImap.connecteur, ti.TestImap.contexte)

    def refus_sans_commande(self, appel):
        s = self.serveur()
        with self.assertRaises(ActionRefusee):
            appel(self.connecteur(s))
        self.assertEqual((s.connexions, s.commandes), (0, []))
        self.assertEqual([sorted(s.boites[n].messages) for n in ('INBOX', 'Corbeille')], [[1, 2, 3], []])

    def test_corbeille_sans_uidvalidity(self):
        for extra in ({}, {'uidvalidity_attendue': {'Autre': 7}}, {'uidvalidity_attendue': True},
                      {'uidvalidity_attendue': {'INBOX': '7'}}):
            self.refus_sans_commande(lambda c: c.corbeille({'dossier': 'INBOX', 'uid': 1}, 'jeton',
                                                           self.contexte(**extra)))

    def test_appliquer_sans_uidvalidity(self):
        for action, params in (('marquer_lu', {}), ('etiqueter', {'etiquette': 'X'}), ('deplacer', {'dossier': 'Archive'}),
                               ('archiver', {}), ('suggerer_suppression', {})):
            for uv in (None, False, '7'):
                op = {'action': action, 'parametres': params, 'dossier': 'INBOX', 'uid': 1}
                if uv is not None:
                    op['uidvalidity'] = uv
                self.refus_sans_commande(lambda c: c.appliquer(op, self.contexte()))

    def test_corbeille_devinee_par_le_nom_refusee(self):
        s = self.serveur()
        s.boites['Corbeille'].attributs = ()
        s.boites['Trash'] = fx.Boite(uidvalidity=15)
        with self.assertRaises(ActionRefusee):
            self.connecteur(s).corbeille({'dossier': 'INBOX', 'uid': 1}, 'jeton',
                                         self.contexte(uidvalidity_attendue={'INBOX': 7}))
        self.assertEqual([c for c in s.commandes if re.search(r'\bUID (MOVE|COPY|STORE)\b', c)], [])
        self.assertEqual([sorted(s.boites[n].messages) for n in ('INBOX', 'Corbeille', 'Trash')], [[1, 2, 3], [], []])

    def test_controle_positif(self):
        s = self.serveur()
        r = self.connecteur(s).corbeille({'dossier': 'INBOX', 'uid': 1}, 'jeton',
                                         self.contexte(uidvalidity_attendue={'INBOX': 7}))
        self.assertEqual(r['dossier_cible'], 'Corbeille')
        self.assertEqual(sorted(s.boites['Corbeille'].messages), [1])
