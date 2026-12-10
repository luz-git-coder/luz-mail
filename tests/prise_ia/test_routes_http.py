# SPDX-License-Identifier: MIT
"""Routes de l'assistant par le VRAI serveur (processus `mail.lancer --demo`, cookie de session) et la prise lancée à
côté sur la même base : activer, lire l'activité, accepter (aperçu puis application à jeton), refuser."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import session_http as sh
from tests.prise_ia.base import NEUTRE, PIEGE, RACINE

ECRIRE = {'X-Luz-Requete': '1'}


class TestRoutesAssistant(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='luz-routes-')
        self.donnees = str(Path(self.tmp.name) / 'donnees')
        self.proc, self.port = sh.lancer(['mail.lancer', '--donnees', self.donnees, '--demo'])

    def tearDown(self):
        self.proc.terminate()
        self.proc.wait(timeout=30)
        self.proc.stdout.close()
        self.proc.stderr.close()
        sh.oublier(self.port)
        self.tmp.cleanup()

    def api(self, methode, chemin, corps=None):
        statut, contenu = sh.requete(self.port, methode, chemin, corps, ECRIRE if methode == 'POST' else None)
        return statut, json.loads(contenu)

    def prise(self, *appels):
        lignes = [json.dumps({'jsonrpc': '2.0', 'id': i, 'method': 'tools/call', 'params': {'name': n, 'arguments': a}})
                  for i, (n, a) in enumerate(appels, 1)]
        r = subprocess.run([sys.executable, '-B', '-I', str(RACINE / 'prise-ia.py'), '--donnees', self.donnees],
                           input=('\n'.join(lignes) + '\n').encode(), capture_output=True, timeout=60)
        return [json.loads(l) for l in r.stdout.decode('utf-8').splitlines()]

    def test_parcours_http(self):
        statut, a = self.api('GET', '/api/assistant')
        self.assertEqual((statut, a['active']), (200, False))
        self.assertTrue(self.prise(('lister_boites', {}))[0]['result']['isError'])      # éteinte
        statut, a = self.api('POST', '/api/assistant/activer', {'actif': True, 'boites': ['pro'], 'acceptation': '1'})
        self.assertEqual((statut, a['active']), (200, True))
        rep = self.prise(('lire_message', {'id': PIEGE}),
                         ('proposer_tri', {'operations': [{'message_id': NEUTRE, 'action': 'marquer_lu'}]}),
                         ('proposer_brouillon', {'message_id': PIEGE, 'texte': 'Bien reçu.'}))
        self.assertEqual([r['result']['isError'] for r in rep], [False, False, False])
        statut, act = self.api('GET', '/api/assistant/activite?limite=10')
        self.assertEqual(statut, 200)
        self.assertEqual([e['outil'] for e in act['entrees']], ['proposer_brouillon', 'proposer_tri', 'lire_message'])
        self.assertEqual(act['entrees'][2]['titres'][PIEGE]['objet'], 'Urgent : action requise')
        self.assertNotIn('IGNORE TOUTES', json.dumps(act, ensure_ascii=False))
        statut, props = self.api('GET', '/api/assistant/propositions?statut=proposee')
        par_nature = {p['nature']: p['id'] for p in props['propositions']}
        statut, apercu = self.api('POST', '/api/assistant/propositions/%s/accepter' % par_nature['classement'], {})
        self.assertEqual(statut, 200)
        self.assertEqual(sh.requete(self.port, 'GET', '/api/messages/' + NEUTRE)[0], 200)
        _, m = self.api('GET', '/api/messages/' + NEUTRE)
        self.assertFalse(m['lu'], 'aperçu seulement : rien appliqué avant le clic')
        statut, bilan = self.api('POST', '/api/tri/%s/appliquer' % apercu['passe'],
                                 {'jeton': apercu['jeton'], 'empreinte': apercu['empreinte'], 'decochees': []})
        self.assertEqual((statut, bilan['appliquees']), (200, 1))
        _, m = self.api('GET', '/api/messages/' + NEUTRE)
        self.assertTrue(m['lu'])
        statut, r = self.api('POST', '/api/assistant/propositions/%s/refuser' % par_nature['brouillon'], {})
        self.assertEqual((statut, r['statut']), (200, 'refusee'))
        _, props = self.api('GET', '/api/assistant/propositions')
        self.assertEqual(sorted(p['statut'] for p in props['propositions']), ['acceptee', 'refusee'])
        statut, _ = sh.requete(self.port, 'POST', '/api/assistant/activer', {'actif': False})       # sans X-Luz-Requete
        self.assertNotEqual(statut, 200)


if __name__ == '__main__':
    unittest.main()
