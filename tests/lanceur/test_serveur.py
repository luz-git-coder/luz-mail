# SPDX-License-Identifier: MIT
"""Lanceur en VRAI processus (`python -B -m mail.lancer`, même interpréteur que la série) :
127.0.0.1, fichier `port` en 0600, page et état servis (session par cookie : aide `tests/session_http.py`),
Host refusé (421), POST sans `X-Luz-Requete` (403),
simulation par HTTP, arrêt par SIGTERM sur le PID (code 0) puis port fermé."""
from __future__ import annotations

import http.client
import json
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests import session_http
from tests.session_http import ECRITURE

RACINE = Path(__file__).resolve().parents[2]


def demarrer(dossier, demo, ouvrir=True, port=None):
    """Vrai processus `mail.lancer` ; session ouverte par le nonce imprimé (aide commune `tests/session_http.py`)."""
    args = ['mail.lancer', '--donnees', dossier] + (['--demo'] if demo else []) + (['--port', str(port)] if port else [])
    return session_http.lancer(args, ouvrir=ouvrir)


requete = session_http.requete


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestLanceur(unittest.TestCase):
    def arreter(self, proc, port):
        os.kill(proc.pid, signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=10), 0)
        proc.stdout.close()
        proc.stderr.close()
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', port), timeout=1).close()

    def test_demo(self):
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, 'port')).st_mode), 0o600)
                statut, page = requete(port, 'GET', '/')
                self.assertEqual(statut, 200)
                statut, etat = requete(port, 'GET', '/api/etat')
                self.assertEqual(statut, 200)
                etat = json.loads(etat)
                self.assertEqual((etat['demo'], etat['boites'], etat['messages'], etat['regles']), (True, 2, 8, 7))   # 7 règles
                self.assertEqual(requete(port, 'GET', '/api/etat', entetes={'Host': 'evil.example'})[0], 421)
                self.assertEqual(requete(port, 'POST', '/api/tri/simuler', {})[0], 403)
                ids = [r['id'] for r in json.loads(requete(port, 'GET', '/api/regles')[1])['regles']]
                statut, plan = requete(port, 'POST', '/api/tri/simuler', {'regles': ids}, ECRITURE)
                self.assertEqual(statut, 200)
                self.assertGreater(len(json.loads(plan)['operations']), 0)
                self.assertEqual(requete(port, 'GET', '/api/messages?limite=0')[0], 422)
            finally:
                if proc.poll() is None:
                    self.arreter(proc, port)

    def test_sans_demo_aucun_connecteur(self):
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=False)
            try:
                etat = json.loads(requete(port, 'GET', '/api/etat')[1])
                self.assertEqual((etat['demo'], etat['boites'], etat['messages'], etat['regles']), (False, 0, 0, 0))
            finally:
                if proc.poll() is None:
                    self.arreter(proc, port)


if __name__ == '__main__':
    unittest.main()
