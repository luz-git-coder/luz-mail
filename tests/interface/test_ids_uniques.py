# SPDX-License-Identifier: MIT
"""Un identifiant HTML en double fait agir la page sur le mauvais élément sans rien signaler (le bloc de
l'identifiant d'application est resté masqué ainsi, le banc à faux DOM ne le voyait pas). La page n'en porte aucun."""
import collections
import re
import unittest
from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / 'mail' / 'web' / 'index.html'


class TestIdentifiantsUniques(unittest.TestCase):
    def test_aucun_identifiant_en_double(self):
        ids = re.findall(r'\bid="([^"]+)"', PAGE.read_text(encoding='utf-8'))
        self.assertGreater(len(ids), 50)                       # contrôle positif : la page a bien été lue
        doubles = sorted(i for i, n in collections.Counter(ids).items() if n > 1)
        self.assertEqual(doubles, [])


if __name__ == '__main__':
    unittest.main()
