# SPDX-License-Identifier: MIT
"""Interface en anglais, sans navigateur : la langue affichée est envoyée au serveur (nom du dossier des suggestions
à sa création), l'aperçu nomme « Deletion suggestions », et « Erase everything » ne s'active que sur DELETE."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]


class TestParcoursAnglais(unittest.TestCase):
    def test_parcours_anglais(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node absent : parcours NON contrôlé')
        from tests import session_http
        from tests.interface.test_interface import WEB, arreter
        from tests.lanceur.test_serveur import demarrer
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                r = subprocess.run([node, str(RACINE / 'tests' / 'interface' / 'parcours.cjs'), str(port), str(WEB / 'app.js'),
                                    str(WEB / 'index.html'), session_http.entete_cookie(port), 'anglais'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                sortie = r.stdout.decode(errors='replace') + r.stderr.decode(errors='replace')
                self.assertEqual(r.returncode, 0, sortie)
                self.assertIn('PARCOURS ANGLAIS COMPLET', sortie)
            finally:
                arreter(proc)


if __name__ == '__main__':
    unittest.main()
