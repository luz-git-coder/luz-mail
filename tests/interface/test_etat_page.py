# SPDX-License-Identifier: MIT
"""La page ne ment pas et ne perd pas l'état, jouée SANS navigateur (`parcours.cjs`, mode « etat ») contre le lanceur de
démonstration : réponses dans le désordre, coupures, résultats courts, « envoi à vérifier ». Ne prouve rien du rendu."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]


class TestParcoursEtat(unittest.TestCase):
    def test_parcours_etat(self):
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
                                    str(WEB / 'index.html'), session_http.entete_cookie(port), 'etat'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                sortie = r.stdout.decode(errors='replace') + r.stderr.decode(errors='replace')
                self.assertEqual(r.returncode, 0, sortie)
                self.assertIn('PARCOURS ETAT COMPLET', sortie)
            finally:
                arreter(proc)


if __name__ == '__main__':
    unittest.main()
