# SPDX-License-Identifier: MIT
"""Libellés dans la page, joués SANS navigateur (`parcours.cjs`, mode « libelles ») contre le vrai
lanceur de démonstration : interrupteur par boîte (allumer, refus dit en clair), « Reporter maintenant » (aperçu,
Renoncer, Confirmer), champ `libelles` de `GET /api/boites`. Ne prouve rien du rendu visuel."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]


class TestParcoursLibelles(unittest.TestCase):
    def test_parcours_libelles(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node absent : parcours NON contrôlé')
        from tests import session_http
        from tests.lanceur.test_serveur import demarrer
        from tests.interface.test_interface import WEB, arreter
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                r = subprocess.run([node, str(RACINE / 'tests' / 'interface' / 'parcours.cjs'), str(port), str(WEB / 'app.js'),
                                    str(WEB / 'index.html'), session_http.entete_cookie(port), 'libelles'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                sortie = r.stdout.decode(errors='replace') + r.stderr.decode(errors='replace')
                self.assertEqual(r.returncode, 0, sortie)
                self.assertIn('PARCOURS LIBELLES COMPLET', sortie)
            finally:
                arreter(proc)


if __name__ == '__main__':
    unittest.main()
