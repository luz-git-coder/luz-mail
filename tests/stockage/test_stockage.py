# SPDX-License-Identifier: MIT
"""Relève écrite en base et idempotente, étiquettes, recherche simple, détail d'un message,
effacement des données locales ; droits du dossier `journal/` (0700) ; arrêt réel sans `-wal` ni `-shm`."""
from __future__ import annotations

import os
import signal
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mail.connecteur import MessageBrut
from mail.donnees_demo import INJECTION
from mail.lancer import assembler
from socle.http_local import ErreurHTTP
from tests.lanceur.test_serveur import demarrer

HORLOGE = lambda: datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)  # noqa: E731


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.serveur, self.s = assembler(self.tmp.name, demo=True, horloge=HORLOGE)

    def tearDown(self):
        self.serveur.server_close()
        self.s.fermer()
        self.tmp.cleanup()

    def nombre(self):
        return self.s.cx.execute('SELECT count(*) FROM message').fetchone()[0]

    def ids(self, **p):
        p.setdefault('limite', '200')
        return sorted(m['id'] for m in self.s.messages(p)['messages'])


class TestReleve(Base):
    def test_releve_deux_fois_ne_double_rien(self):
        self.assertEqual(self.nombre(), 8)
        self.assertEqual(self.s.releve({})['nouveaux'], 0)
        self.assertEqual(self.nombre(), 8)

    def test_releve_depuis_zero_ne_double_rien(self):
        # le connecteur rend de nouveau TOUT (dernier UID oublié) : rien n'est doublé
        self.s.cx.execute('UPDATE dossier SET dernier_uid = 0')
        self.assertEqual(self.s.releve({})['nouveaux'], 0)
        self.assertEqual(self.nombre(), 8)

    def test_nouveau_message_ecrit_une_fois(self):
        self.s.connecteurs['pro'].ajouter(MessageBrut(6, 'INBOX', 'x@neuf.example', '2026-12-07T10:00:00+01:00',
                                                      '<n6@neuf.example>', objet='Neuf', texte='bonjour'))
        self.assertEqual(self.s.releve({'boite': 'pro'})['nouveaux'], 1)
        self.assertEqual(self.s.releve({'boite': 'pro'})['nouveaux'], 0)
        self.assertEqual(self.nombre(), 9)
        self.assertEqual(self.s.cx.execute("SELECT dernier_uid FROM dossier WHERE boite_id = 'pro' AND nom = 'INBOX'")
                         .fetchone()[0], 6)


class TestEtiquettesEtRecherche(Base):
    def test_etiquette_posee_puis_retiree(self):
        self.s.message_etiqueter({'etiquette': 'À traiter'}, id='pro:INBOX:2')
        self.assertEqual(self.s.message({}, id='pro:INBOX:2')['etiquettes'], ['À traiter'])
        self.assertEqual(self.ids(etiquette='À traiter'), ['pro:INBOX:2'])
        self.assertIn({'nom': 'À traiter', 'messages': 1}, self.s.etiquettes({})['etiquettes'])
        self.s.message_etiqueter({'etiquette': 'À traiter', 'retirer': True}, id='pro:INBOX:2')
        self.assertEqual(self.ids(etiquette='À traiter'), [])
        with self.assertRaises(ErreurHTTP) as e:
            self.s.message_etiqueter({'etiquette': 'x' * 61}, id='pro:INBOX:2')
        self.assertEqual(e.exception.statut, 422)

    def test_recherche_simple(self):
        self.assertEqual(self.ids(texte='facture'), ['perso:INBOX:3', 'pro:INBOX:1'])   # objet ou corps
        self.assertEqual(self.ids(expediteur='client'), ['perso:INBOX:3', 'pro:INBOX:2'])
        self.assertEqual(len(self.ids(boite='perso')), 3)
        self.assertEqual(len(self.ids(non_lus='1')), 6)
        self.assertEqual(self.ids(texte='%'), [])   # joker échappé : cherché tel quel
        r = self.s.messages({'limite': '1'})
        self.assertEqual((len(r['messages']), r['total']), (1, 8))
        with self.assertRaises(ErreurHTTP):
            self.s.messages({'texte': 'x' * 201})

    def test_detail_en_contenu_tiers(self):
        m = self.s.message({}, id='pro:INBOX:5')
        self.assertEqual(m['contenu_tiers']['texte'], INJECTION)
        with self.assertRaises(ErreurHTTP) as e:
            self.s.message({}, id='pro:INBOX:99')
        self.assertEqual(e.exception.statut, 404)


class TestEffacementEtFichiers(Base):
    def test_journal_en_0700(self):
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.tmp.name, 'journal')).st_mode), 0o700)

    def test_effacement(self):
        with self.assertRaises(ErreurHTTP):
            self.s.donnees_effacer({'confirmation': 'oui'})
        self.s.message_etiqueter({'etiquette': 'Garder'}, id='pro:INBOX:2')
        self.assertTrue(Path(self.tmp.name, 'journal', 'journal.jsonl').exists())
        r = self.s.donnees_effacer({'confirmation': 'EFFACER'})
        self.assertIn('luz-mail.sqlite', r['fichiers'])
        self.assertIn('journal.jsonl', r['fichiers'])
        self.assertIn('port', r['fichiers'])
        e = self.s.etat({})
        self.assertEqual((e['boites'], e['messages'], e['regles']), (0, 0, 0))
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM journal_action').fetchone()[0], 0)
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp.name, 'journal'))), [])
        self.assertEqual(self.s.releve({})['nouveaux'], 0)   # boîtes oubliées


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestArretReel(unittest.TestCase):
    def test_ni_wal_ni_shm_apres_arret_et_journal_prive(self):
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, 'journal')).st_mode), 0o700)
            finally:
                os.kill(proc.pid, signal.SIGTERM)
                self.assertEqual(proc.wait(timeout=10), 0)
                proc.stdout.close()
                proc.stderr.close()
            restes = [n for n in os.listdir(d) if n.endswith(('-wal', '-shm'))]
            self.assertEqual(restes, [])


if __name__ == '__main__':
    unittest.main()
