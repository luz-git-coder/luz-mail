# SPDX-License-Identifier: MIT
"""« Tout effacer » retire chaque copie de sûreté `*.avant-migration-*` que Luz Mail a faite
avant une mise à niveau, et RIEN d'autre : motif de nom fermé, dossier de la base seulement, aucun lien suivi ni retiré
(contrat `http-routes.md`, ligne `POST /api/donnees/effacer`)."""
from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mail import services as module_services
from mail.services import Services
from socle import coffre as module_coffre
from socle.coffre import CoffreSession
from tests.stockage.test_migration_base import _base_ancienne, interdit
from tests.stockage.test_migration_base import setUpModule, tearDownModule  # noqa: F401 — garde réseau

BASE = 'luz-mail.sqlite'
# Noms qu'un glob `*.avant-migration-*` emporterait, mais que le motif fermé doit laisser (fichiers étrangers).
PIEGES = ('notes.txt', BASE + '.avant-migration-notes.txt', BASE + '.avant-migration-20261208-155820.bak',
          'autre.sqlite.avant-migration-20261208-155820', BASE + '.avant-migration-20261208-155820-100',
          BASE + '.avant-migration-2026120-155820', BASE + '.avant-migration-20261208-155820-wal.txt')


class TestToutEffacerCopiesDeSurete(unittest.TestCase):
    def setUp(self):
        garde = mock.patch.object(module_coffre.subprocess, 'run', side_effect=interdit)
        garde.start()
        self.addCleanup(garde.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        racine = Path(self.tmp.name)
        self.d = racine / 'donnees'
        self.d.mkdir(mode=0o700)
        self.ailleurs = racine / 'ailleurs'
        self.ailleurs.mkdir()

    def _lancer_base_migree(self):
        _base_ancienne(self.d / BASE, str(self.d)).close()
        s = Services(self.d / BASE, self.d / 'journal', coffre=CoffreSession())
        self.addCleanup(s.fermer)
        copies = sorted(self.d.glob(BASE + '.avant-migration-*'))
        self.assertEqual(len(copies), 1, copies)                       # contrôle positif : la migration a eu lieu
        cx = sqlite3.connect('file:%s?mode=ro' % copies[0], uri=True)
        self.assertEqual(cx.execute('SELECT count(*) FROM boite').fetchone()[0], 2)   # mêmes boîtes que la base
        cx.close()
        return s, copies[0]

    def test_motif_reconnait_le_nom_que_luz_mail_cree(self):
        s, copie = self._lancer_base_migree()
        motif = re.escape(BASE) + module_services.MOTIF_COPIE_AVANT_MIGRATION
        self.assertIsNotNone(re.fullmatch(motif, copie.name))
        for nom in PIEGES:
            self.assertIsNone(re.fullmatch(motif, nom), nom)

    def test_tout_effacer_retire_les_copies_et_rien_d_autre(self):
        s, copie = self._lancer_base_migree()
        autres = [BASE + '.avant-migration-20261201-101010-2']
        autres += [copie.name + r for r in ('-wal', '-shm', '-journal')]   # restes d'une copie coupée en route
        for nom in autres + list(PIEGES):
            (self.d / nom).write_bytes(b'x')
        cible = self.ailleurs / 'cible.txt'
        cible.write_bytes(b'ne pas toucher')
        lien = self.d / (BASE + '.avant-migration-20261208-121212')       # lien au nom piégé
        os.symlink(str(cible), str(lien))
        lien_fixe = self.d / 'port'                                        # même règle pour les noms fixes
        os.symlink(str(cible), str(lien_fixe))
        sous = self.d / (BASE + '.avant-migration-20261208-111111')        # dossier au nom valide : jamais parcouru
        sous.mkdir()
        (sous / 'dedans').write_bytes(b'y')

        listees = module_services.copies_avant_migration(self.d / BASE)   # chaque garde vérifiée seule (2 couches)
        self.assertNotIn(lien, listees)
        self.assertNotIn(sous, listees)
        self.assertEqual(sorted(p.name for p in listees), sorted([copie.name] + autres))

        r = s.donnees_effacer({'confirmation': 'EFFACER'})

        restes = set(os.listdir(str(self.d)))
        self.assertFalse([n for n in restes if n.startswith(BASE + '.avant-migration-2026120')
                          and n not in PIEGES and n != lien.name and n != sous.name], restes)
        self.assertNotIn(copie.name, restes)
        for nom in autres:
            self.assertNotIn(nom, restes)
            self.assertIn(nom, r['fichiers'])
        self.assertIn(copie.name, r['fichiers'])
        for nom in PIEGES:
            self.assertIn(nom, restes)                                     # fichier étranger : toujours là
        self.assertTrue(os.path.islink(str(lien)))                         # lien ni suivi ni retiré
        self.assertTrue(os.path.islink(str(lien_fixe)))
        self.assertEqual(cible.read_bytes(), b'ne pas toucher')
        self.assertEqual((sous / 'dedans').read_bytes(), b'y')
        self.assertNotIn(lien.name, r['fichiers'])
        self.assertNotIn('port', r['fichiers'])


if __name__ == '__main__':
    unittest.main()
