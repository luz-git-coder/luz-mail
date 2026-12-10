# SPDX-License-Identifier: MIT
"""Banc commun du services avec les deux boîtes FICTIVES de démonstration (factices, sans envoi) et une
boîte IMAP d'essai dont l'envoi vise le FAUX serveur SMTP local (127.0.0.1). Mot de passe FICTIF."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mail.connecteurs.factice import Factice
from mail.connecteurs.imap_smtp import ImapSmtp, reglage_depuis_prereglage
from mail.donnees_demo import BOITES_DEMO, MESSAGES_DEMO
from mail.services import Services
from socle.http_local import ErreurHTTP

MDP = 'mdp-fictif-123'
ESSAI = 'essai'


class Horloge:
    def __init__(self):
        self.t = datetime(2026, 12, 7, 21, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    fichier_ca = None
    port_smtp = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        reglage = reglage_depuis_prereglage('imap_generique', hote='127.0.0.1', port=1, identifiant='moi',
                                            fichier_ca=self.fichier_ca, delai_s=5)
        boites = [(i, n, a, Factice(MESSAGES_DEMO[i])) for i, n, a in BOITES_DEMO]
        boites.append((ESSAI, 'Essai', 'moi@essai.example', ImapSmtp(reglage), lambda: MDP))
        self.s = Services(d / 'base.sqlite', d / 'journal', boites, demo=True, horloge=Horloge())
        self.s.releve({'boite': 'pro'})
        if self.port_smtp:
            self.s.cx.execute("UPDATE boite SET hote_smtp = '127.0.0.1', port_smtp = ? WHERE id = ?",
                              (self.port_smtp, ESSAI))

    def tearDown(self):
        self.s.fermer()
        self.tmp.cleanup()

    def erreur(self, f):
        try:
            f()
        except ErreurHTTP as e:
            return e.statut, e.code
        self.fail('aucune erreur')

    def journal_texte(self):
        lignes = self.s.cx.execute('SELECT evenement, details FROM journal_action').fetchall()
        fichiers = ''.join(p.read_text(encoding='utf-8') for p in (Path(self.tmp.name) / 'journal').glob('*.jsonl'))
        return json.dumps(lignes, ensure_ascii=False) + fichiers

    def neuf(self, boite=ESSAI, dest=('client@destinataire.example',), objet='Devis', texte='Bonjour,\nvoici.'):
        return self.s.brouillon_creer({'boite': boite, 'destinataires': list(dest), 'objet': objet,
                                       'texte': texte})['brouillon']
