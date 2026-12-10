# SPDX-License-Identifier: MIT
"""En VRAI processus : la page porte « Appliquer ce plan » et « Annuler le dernier tri » ; le câblage
HTTP aperçu → application → annulation tient (409 plan périmé, 403 jeton rejoué ou absent), arrêt propre."""
from __future__ import annotations

import json
import os
import re
import signal
import tempfile
import unittest

from tests.lanceur.test_serveur import demarrer, requete
from tests.session_http import ECRITURE


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestHttpM3(unittest.TestCase):
    def test_chaine_complete(self):
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                statut, page = requete(port, 'GET', '/')
                self.assertIn('Appliquer ce plan'.encode(), page)
                self.assertIn('Annuler le dernier tri'.encode(), page)
                j = ECRITURE
                post = lambda chemin, corps: requete(port, 'POST', chemin, corps, j)  # noqa: E731
                ids = [r['id'] for r in json.loads(requete(port, 'GET', '/api/regles')[1])['regles']]
                plan = json.loads(post('/api/tri/apercu', {'regles': ids})[1])
                base = '/api/tri/%s/' % plan['passe']
                self.assertEqual(post(base + 'appliquer', {'jeton': plan['jeton'], 'empreinte': '0' * 64})[0], 409)
                self.assertEqual(post(base + 'appliquer', {'jeton': plan['jeton'], 'empreinte': plan['empreinte']})[0], 403)
                plan = json.loads(post('/api/tri/apercu', {'regles': ids})[1])
                base = '/api/tri/%s/' % plan['passe']
                statut, bilan = post(base + 'appliquer', {'jeton': plan['jeton'], 'empreinte': plan['empreinte']})
                self.assertEqual(statut, 200)
                self.assertEqual(json.loads(bilan)['appliquees'], len(plan['operations']))
                passes = json.loads(requete(port, 'GET', '/api/passes')[1])['passes']
                self.assertEqual(passes[0]['etat'], 'appliquee')
                self.assertEqual(post(base + 'annuler', {})[0], 403)
                a = json.loads(post(base + 'apercu-annulation', {})[1])
                statut, bilan = post(base + 'annuler', {'jeton': a['jeton']})
                self.assertEqual((statut, json.loads(bilan)['conflits']), (200, []))
                detail = json.loads(requete(port, 'GET', '/api/messages/pro:INBOX:5')[1])
                self.assertIn('texte', detail['contenu_tiers'])
                self.assertEqual(requete(port, 'GET', '/api/messages?texte=facture')[0], 200)
            finally:
                os.kill(proc.pid, signal.SIGTERM)
                self.assertEqual(proc.wait(timeout=10), 0)
                proc.stdout.close()
                proc.stderr.close()


if __name__ == '__main__':
    unittest.main()
