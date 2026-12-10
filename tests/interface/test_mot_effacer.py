# SPDX-License-Identifier: MIT
"""Le mot affiché (« tapez X », « type X ») est celui qu'exige la page dans chaque langue, et le français celui du serveur."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.interface.test_traductions import textes

WEB = Path(__file__).resolve().parents[2] / 'mail' / 'web'
SERVICES = WEB.parent / 'services.py'


class TestMotEffacer(unittest.TestCase):
    def test_consigne_egale_au_mot_exige(self):
        js = (WEB / 'app.js').read_text(encoding='utf-8')
        m = re.search(r"const MOT_EFFACER = LANGUE === 'en' \? '([A-Z]+)' : '([A-Z]+)';", js)
        self.assertIsNotNone(m)
        exige = {'en': m.group(1), 'fr': m.group(2)}
        consigne = re.search(r'<span>(Pour confirmer, tapez ([A-Z]+))</span><input type="text" id="confirmation-effacer"',
                             (WEB / 'index.html').read_text(encoding='utf-8'))
        self.assertIsNotNone(consigne)
        self.assertEqual(consigne.group(2), exige['fr'])
        anglais = textes()['en'][consigne.group(1)]
        self.assertEqual(re.fullmatch(r'To confirm, type ([A-Z]+)', anglais).group(1), exige['en'])
        self.assertIn("parametres.get('confirmation') != '%s'" % exige['fr'], SERVICES.read_text(encoding='utf-8'))
        self.assertIn("{corps: {confirmation: '%s'}}" % exige['fr'], js)


if __name__ == '__main__':
    unittest.main()
