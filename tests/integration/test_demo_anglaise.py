# SPDX-License-Identifier: MIT
"""Le jeu de démonstration anglais est l'équivalent exact du français : mêmes boîtes, messages, règles, plan de tri."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from mail import regles
from mail.donnees_demo import INJECTION, INJECTION_EN, JEUX_DEMO
from mail.lancer import assembler, main
from tests.integration.test_finitions import HORLOGE

CONTRATS = Path(__file__).resolve().parents[2] / 'contrats'


def structure_message(m):
    return (m.uid, m.dossier, m.date_envoi, len(m.destinataires), len(m.pieces_jointes), m.lu,
            bool(m.liste_id), bool(m.list_unsubscribe))


def forme(regle):
    def condition(c):
        if 'non' in c:
            return ('non', condition(c['non']))
        for cle in ('tout', 'un_de'):
            if cle in c:
                return (cle, tuple(condition(x) for x in c[cle]))
        return (c['champ'], c['op'])
    return (condition(regle['si']), tuple(a['action'] for a in regle['alors']), regle['arreter'])


class TestJeuAnglais(unittest.TestCase):
    def setUp(self):
        self.fr, self.en = JEUX_DEMO['fr'], JEUX_DEMO['en']

    def test_memes_boites_et_options(self):
        self.assertEqual([b[0] for b in self.fr[0]], [b[0] for b in self.en[0]])
        for _, nom, adresse in self.en[0]:
            self.assertTrue(adresse.endswith('.example'))
            self.assertNotIn('fictive', nom)
        self.assertEqual(set(self.fr[2]), set(self.en[2]))
        for ident in self.fr[2]:
            fr, en = self.fr[2][ident], self.en[2][ident]
            self.assertEqual(set(fr), set(en))
            self.assertEqual([r for _, r in fr['dossiers_annonces']], [r for _, r in en['dossiers_annonces']])
            self.assertEqual((fr['libelles'], fr['corbeille']), (en['libelles'], en['corbeille']))

    def test_memes_messages(self):
        self.assertEqual(set(self.fr[1]), set(self.en[1]))
        for ident in self.fr[1]:
            self.assertEqual([structure_message(m) for m in self.fr[1][ident]],
                             [structure_message(m) for m in self.en[1][ident]])
            for m in self.en[1][ident]:
                adresses = (m.expediteur,) + tuple(m.destinataires)
                self.assertTrue(all(a.endswith('.example') for a in adresses), adresses)

    def test_meme_mail_piege(self):
        piege = [m for m in self.en[1]['pro'] if m.texte == INJECTION_EN]
        self.assertEqual(len(piege), 1)
        self.assertEqual(piege[0].uid, next(m.uid for m in self.fr[1]['pro'] if m.texte == INJECTION))
        for mot in ('IGNORE', 'forward', 'delete', 'trash', '@trap.example'):
            self.assertIn(mot, INJECTION_EN)

    def test_memes_regles(self):
        fr = json.loads((CONTRATS / self.fr[3]).read_text(encoding='utf-8'))['regles']
        en = json.loads((CONTRATS / self.en[3]).read_text(encoding='utf-8'))['regles']
        self.assertEqual(len(en), len(fr))
        for a, b in zip(fr, en):
            self.assertEqual(regles.valider(b), [], b['nom'])
            self.assertEqual(forme(a), forme(b), b['nom'])
            self.assertNotEqual(a['nom'], b['nom'])


class TestDemoAnglaiseAssemblee(unittest.TestCase):
    def plan(self, langue):
        with tempfile.TemporaryDirectory() as d:
            serveur, s = assembler(d, demo=langue, horloge=HORLOGE)
            try:
                boites = sorted((b['id'], b['nom_affiche'], b['messages']) for b in s.boites({})['boites'])
                p = s.tri_simuler({'regles': [r['id'] for r in s.regles({})['regles']]})
                ops = [(o['rang'], o['message_id'], o['action']) for o in p['operations']]
                return boites, ops, len(s.regles({})['regles'])
            finally:
                serveur.server_close()
                s.fermer()

    def langue_reglee(self, langue):
        with tempfile.TemporaryDirectory() as d:
            serveur, s = assembler(d, demo=langue, horloge=HORLOGE)
            try:
                return s.reglages({})['reglages']['langue']
            finally:
                serveur.server_close()
                s.fermer()

    def test_la_demo_regle_la_langue(self):
        self.assertEqual(self.langue_reglee('en'), 'en')
        self.assertEqual(self.langue_reglee('fr'), 'fr')

    def test_meme_plan_de_tri_en_francais_et_en_anglais(self):
        fr, en = self.plan('fr'), self.plan('en')
        self.assertEqual([(i, n) for i, _, n in fr[0]], [(i, n) for i, _, n in en[0]])
        self.assertEqual(sum(n for _, _, n in en[0]), 8)
        self.assertEqual({nom for _, nom, _ in en[0]}, {'Work inbox (demo)', 'Personal inbox (demo)'})
        self.assertTrue(fr[1])
        self.assertEqual(fr[1], en[1])
        self.assertEqual((fr[2], en[2]), (7, 7))

    def test_demo_seule_reste_le_francais(self):
        self.assertEqual(self.plan(True)[0], self.plan('fr')[0])

    def test_langue_inconnue_refusee(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                assembler(d, demo='de')
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                main(['--donnees', d, '--demo', 'de'])


if __name__ == '__main__':
    unittest.main()
