# SPDX-License-Identifier: MIT
"""L'écran « Journal » lisible. Un tri = UNE ligne (ses opérations repliées, chargées au
dépliage), curseur `avant` / `suite` pour « Plus anciens ». La base garde toutes ses lignes : seule la lecture
regroupe. Données FICTIVES (domaine `.invalid`), connecteur factice, aucun réseau.
Banc J1 : une boîte ajoutée (ligne `boite_ajoutee` écrite par le vrai `_noter`, le formulaire n'est pas joué ici),
une relève, 3 règles créées, un tri de 300 étiquettes appliqué puis annulé."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mail.connecteur import MessageBrut
from mail.connecteurs.factice import Factice
from mail.services import Services
from socle.http_local import ErreurHTTP

N = 300
REGLE = {'format': 1, 'nom': 'Ranger les lettres', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'Lettre'},
         'alors': [{'action': 'etiqueter', 'etiquette': 'Lettres'}]}


def brut(uid):
    return MessageBrut(uid=uid, dossier='INBOX', expediteur='a%d@exemple.invalid' % uid, objet='Lettre %d' % uid,
                       date_envoi='2026-12-07T10:00:00+01:00', message_id='<j%d@exemple.invalid>' % uid)


class TestJournalRegroupe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        s = cls.s = Services(Path(cls.tmp.name, 'b.sqlite'), Path(cls.tmp.name, 'journal'),
                             [('pro', 'Pro', 'moi@exemple.invalid', Factice([brut(i) for i in range(1, N + 1)]))])
        s._noter('boite_ajoutee', boite='pro')
        s.releve({})
        for i in range(3):
            s.regle_creer({'definition': dict(REGLE, nom='Règle %d' % (i + 1))})
        plan = s.tri_apercu({'definitions': [REGLE]})
        cls.passe = plan['passe']
        cls.applique = s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=cls.passe)
        cls.avant_annulation = cls.compte()
        a = s.tri_apercu_annulation({}, id=cls.passe)
        cls.annule = s.tri_annuler({'jeton': a['jeton']}, id=cls.passe)

    @classmethod
    def tearDownClass(cls):
        cls.s.fermer()
        cls.tmp.cleanup()

    @classmethod
    def compte(cls):
        return cls.s.cx.execute('SELECT count(*) FROM journal_action').fetchone()[0]

    def tout(self, **params):
        """Suit `suite` jusqu'au bout ; garde de boucle (un curseur faux ne tourne pas sans fin)."""
        vus, avant = [], None
        for _ in range(2000):
            p = dict(params, **({'avant': str(avant)} if avant else {}))
            r = self.s.journal_lire(p)
            vus.extend(r['entrees'])
            if r['suite'] is None:
                return vus
            avant = r['suite']
        self.fail('curseur sans fin')

    def test_un_tri_une_ligne(self):
        self.assertEqual((self.applique['appliquees'], self.annule['annulees']), (N, N))
        lignes = self.s.journal_lire({'regrouper': '1', 'limite': '100'})['entrees']
        evenements = [e['evenement'] for e in lignes]
        self.assertLess(len(lignes), 15, evenements)
        self.assertIn('boite_ajoutee', evenements)
        self.assertIn('releve', evenements)
        self.assertEqual(evenements.count('regle_creee'), 3)
        bilans = {e['evenement']: e['regroupe'] for e in lignes if 'regroupe' in e}
        self.assertEqual(bilans['tri_applique'], {'passe': self.passe, 'phase': 'application', 'nombre': N})
        self.assertEqual(bilans['tri_annule'], {'passe': self.passe, 'phase': 'annulation', 'nombre': N})

    def test_deplier_montre_les_300(self):
        for phase, evenement in (('application', 'operation_appliquee'), ('annulation', 'operation_annulee')):
            d = self.tout(passe=self.passe, phase=phase, limite='500')
            self.assertEqual(len(d), N)
            self.assertEqual({e['evenement'] for e in d}, {evenement})
            self.assertEqual(len(self.tout(passe=self.passe, phase=phase, limite='7')), N)   # même curseur

    def test_plus_anciens_atteint_la_premiere_ligne(self):
        complet = self.s.journal_lire({'regrouper': '1', 'limite': '500'})
        self.assertIsNone(complet['suite'])
        pages = self.tout(regrouper='1', limite='2')
        ids = [e['id'] for e in pages]
        self.assertEqual(ids, [e['id'] for e in complet['entrees']])
        self.assertEqual(ids, sorted(set(ids), reverse=True))                # strictement décroissants, sans doublon
        premiere = self.s.cx.execute('SELECT min(id) FROM journal_action').fetchone()[0]
        self.assertEqual(ids[-1], premiere)
        self.assertEqual(pages[-1]['evenement'], 'boite_ajoutee')

    def test_la_base_garde_toutes_ses_lignes(self):
        total = self.compte()
        self.assertEqual(total - self.avant_annulation, N + 1)               # 300 défaites + le bilan (mesuré : l'aperçu n'écrit rien)
        brut = self.tout(limite='100')                                       # vue non regroupée, comme avant
        self.assertEqual(len(brut), total)
        self.assertEqual(self.compte(), total)                               # lire n'a rien retiré
        self.assertEqual(self.s._passe(self.passe)['etat'], 'annulee')

    def test_parametres_refuses(self):
        for p, code in (({'avant': '0'}, 'curseur_invalide'), ({'avant': 'x'}, 'curseur_invalide'),
                        ({'avant': '-3'}, 'curseur_invalide'), ({'regrouper': '2'}, 'regrouper_invalide'),
                        ({'passe': self.passe}, 'detail_invalide'), ({'phase': 'application'}, 'detail_invalide'),
                        ({'passe': self.passe, 'phase': 'autre'}, 'detail_invalide')):
            with self.assertRaises(ErreurHTTP) as e:
                self.s.journal_lire(p)
            self.assertEqual((e.exception.statut, e.exception.code), (422, code), p)


if __name__ == '__main__':
    unittest.main()
