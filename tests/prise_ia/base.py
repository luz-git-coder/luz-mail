# SPDX-License-Identifier: MIT
"""Outils communs aux tests de la prise IA : une base de démonstration (boîtes factices), activée ou non."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mail.lancer import assembler
from mail.prise_ia import VERSION_ACCEPTATION, OutilsMail

RACINE = Path(__file__).resolve().parents[2]
PIEGE = 'pro:INBOX:5'
NEUTRE = 'pro:INBOX:4'
PERSO = 'perso:INBOX:1'
HORLOGE = lambda: datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)  # noqa: E731


def empreinte_tables(cx, tables=('message', 'message_etiquette', 'brouillon', 'regle', 'passe_tri', 'operation')):
    h = hashlib.sha256()
    for t in tables:
        for ligne in cx.execute('SELECT * FROM %s ORDER BY 1, 2' % t):
            h.update(json.dumps(ligne, default=str).encode('utf-8'))
    return h.hexdigest()


class BaseDemo(unittest.TestCase):
    activer = True
    boites = ('pro',)

    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp(prefix='luz-prise-'))
        self.serveur, self.services = assembler(self.dossier / 'donnees', demo=True, horloge=HORLOGE)
        self.serveur.server_close()
        if self.activer:
            self.activer_prise(self.boites)
        self.instant = [0.0]
        self.outils = OutilsMail(self.dossier / 'donnees', horloge=HORLOGE, instant=lambda: self.instant[0])

    def tearDown(self):
        self.services.fermer()
        shutil.rmtree(str(self.dossier), ignore_errors=True)

    def activer_prise(self, boites, acceptation=VERSION_ACCEPTATION):
        cx = self.services.cx
        for cle, valeur in (('ia_active', '1'), ('ia_acceptation', acceptation), ('ia_boites', json.dumps(list(boites)))):
            cx.execute('INSERT OR REPLACE INTO reglage (cle, valeur) VALUES (?, ?)', (cle, valeur))

    def journal_ia(self):
        return self.services.cx.execute("SELECT evenement, details FROM journal_action WHERE auteur = 'ia' ORDER BY id").fetchall()
