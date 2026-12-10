# SPDX-License-Identifier: MIT
"""Libellés : l'annulation suit la TRACE de l'opération (jamais le réglage du moment) ;
« Reporter maintenant les étiquettes déjà posées » (aperçu, confirmation, annulation, plafond, une connexion par passe).
Contre le FAUX serveur de `tests/imap/` seulement (sa conformité à un vrai serveur reste ⚪).
Contrat : `contrats/http-routes.md` § « Étiquettes reportées… »."""
from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest import mock

from mail import services as services_mod
from socle.http_local import ErreurHTTP
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.libelles.test_report_en_libelles import gestes_interdits, lectures_libelles, libelles, poses_libelles
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestLibellesFinitions(Banc):
    def serveur(self, n=2, **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, **k)
        self.a_fermer.append(s.arreter)
        for i in range(1, n + 1):
            s.boites['INBOX'].ajouter(message(i))
        return s

    @staticmethod
    def ids(svc):
        return sorted(v['id'] for v in svc._vues())

    def etiqueter(self, svc, nom, action='etiqueter'):
        g = svc.groupe_apercu({'messages': self.ids(svc), 'action': action, 'etiquette': nom})
        return g, svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])

    def annuler(self, svc, passe):
        a = svc.tri_apercu_annulation({}, id=passe)
        return svc.tri_annuler({'jeton': a['jeton']}, id=passe)

    def etiquettes_locales(self, svc):
        return {v['id']: sorted(v['etiquettes']) for v in svc._vues()}

    # ---- annulation : la trace, pas le réglage du moment ----
    def test_annulation_apres_reglage_eteint_retire_le_libelle(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        g, r = self.etiqueter(svc, 'Projets')
        self.assertEqual(r['appliquees'], 2)
        self.assertEqual(s.boites['INBOX'].libelles, {1: {'Projets'}, 2: {'Projets'}})
        svc.boite_libelles({'actif': False}, id='essai')            # éteint ENTRE l'application et l'annulation
        d = len(s.commandes)
        r = self.annuler(svc, g['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (2, []))
        partis = libelles(s, d)
        self.assertEqual(len(partis), 2, partis)
        self.assertTrue(all(re.match(r'^\S+ UID STORE \d+ -X-GM-LABELS \(Projets\)$', l) for l in partis), partis)
        self.assertEqual(s.boites['INBOX'].libelles, {1: set(), 2: set()})
        self.assertEqual((suppressions(s), gestes_interdits(s)), ([], []))

    def test_trace_absente_aucun_libelle_meme_reglage_allume(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        g, _r = self.etiqueter(svc, 'Projets')                       # réglage éteint : rien de reporté (trace 0)
        svc.boite_libelles({'actif': True}, id='essai')             # allumé ENTRE l'application et l'annulation
        d = len(s.commandes)
        r = self.annuler(svc, g['passe'])
        self.assertEqual(r['annulees'], 2)
        self.assertEqual(libelles(s, d), [])
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM operation WHERE passe_id = ? AND libelle = 1',
                                        (g['passe'],)).fetchone()[0], 0)

    # ---- « Reporter maintenant » ----
    def test_reporter_maintenant_apercu_confirmation_annulation(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        self.etiqueter(svc, 'Projets')                               # réglage éteint : étiquettes locales seulement
        with self.assertRaises(ErreurHTTP) as e:
            svc.boite_libelles_reporter({}, id='essai')
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'libelles_eteints'))
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        a = svc.boite_libelles_reporter({}, id='essai')
        self.assertEqual(libelles(s, d), [], 'l’aperçu n’envoie rien')
        self.assertEqual((a['messages_touches'], a['restants'], len(a['operations'])), (2, 0, 2))
        self.assertTrue(a['phrase'].startswith('2 messages recevront un libellé'), a['phrase'])
        avant = self.etiquettes_locales(svc)
        c0 = s.connexions
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual((r['appliquees'], r['conflits'], r['echecs']), (2, [], []))
        self.assertEqual(s.connexions - c0, 1, 'une connexion par passe')
        self.assertTrue(all(' +X-GM-LABELS (Projets)' in l for l in poses_libelles(s, d)) and len(poses_libelles(s, d)) == 2)
        self.assertEqual(len(lectures_libelles(s, d)), 4, 'état d’avant lu, puis relu après chaque pose')
        self.assertEqual(self.etiquettes_locales(svc), avant, 'étiquettes locales inchangées')
        journal = ''.join(p.read_text(encoding='utf-8') for p in Path(svc.dossier_journal).rglob('*') if p.is_file())
        self.assertIn('libelles_report_apercu', journal)
        self.assertIn(a['passe'], journal)
        d = len(s.commandes)
        r = self.annuler(svc, a['passe'])
        self.assertEqual(r['annulees'], 2)
        self.assertTrue(all(' -X-GM-LABELS (Projets)' in l for l in libelles(s, d)) and len(libelles(s, d)) == 2)
        self.assertEqual(self.etiquettes_locales(svc), avant, 'annuler retire le libellé, garde l’étiquette')
        self.assertEqual(s.boites['INBOX'].libelles, {1: set(), 2: set()})
        self.assertEqual((suppressions(s), gestes_interdits(s)), ([], []))

    def test_reporter_maintenant_reglage_eteint_avant_confirmation(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        self.etiqueter(svc, 'Projets')
        a = svc.boite_libelles_reporter({}, id='essai')
        svc.boite_libelles({'actif': False}, id='essai')
        d = len(s.commandes)
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual((r['appliquees'], len(r['echecs'])), (0, 2))
        self.assertEqual(libelles(s, d), [])

    def test_reporter_maintenant_plafond_dit(self):
        s = self.serveur(n=3, libelles=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        self.etiqueter(svc, 'Projets')
        with mock.patch.object(services_mod, 'PASSE_IMAP_MAX', 2):
            a = svc.boite_libelles_reporter({}, id='essai')
        self.assertEqual((len(a['operations']), a['restants']), (2, 1))
        self.assertIn('2 changements au plus à la fois ; reste à faire : 1, recliquez ensuite', a['phrase'])

    def test_champ_libelles_de_get_boites_sans_connexion(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        c0 = s.connexions
        self.assertIs(svc.boites({})['boites'][0]['libelles'], False)
        svc.boite_libelles({'actif': True}, id='essai')
        c1 = s.connexions
        self.assertIs(svc.boites({})['boites'][0]['libelles'], True)
        self.assertEqual(s.connexions, c1, 'GET /api/boites : aucune connexion')
        self.assertEqual(c1 - c0, 1)


if __name__ == '__main__':
    unittest.main()
