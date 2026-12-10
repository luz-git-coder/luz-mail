# SPDX-License-Identifier: MIT
"""Banc de la voie B en VRAI processus : Luz Mail lancé sur un port libre de 127.0.0.1 (données de démonstration dans un
dossier temporaire), faux service d'IA local, parcours complet par HTTP avec la session par cookie : clé saisie,
aperçu, demande, proposition piégée, arrêt, retrait de la clé. Puis la clé factice est cherchée PARTOUT : réponses
HTTP, sorties du processus, chaque fichier du dossier de données (base, journal). Arrêt du processus par son PID."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests import session_http as sh
from tests.assistant_api.faux_service import FauxService
from tests.prise_ia.base import PIEGE

TEMOIN = 'sk-temoin-FACTICE-banc-51e2'


class TestBancHttp(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp(prefix='luz-banc-b-'))
        self.donnees = str(self.dossier / 'donnees')
        self.proc, self.port = sh.lancer(['mail.lancer', '--donnees', self.donnees, '--demo'])
        self.faux = FauxService()
        self.reponses = []

    def tearDown(self):
        self.faux.arreter()
        self.proc.terminate()                       # PID de CE processus seulement
        self.proc.wait(timeout=30)
        sorties = b''
        for flux in (self.proc.stdout, self.proc.stderr):
            if flux:
                sorties += flux.read()
                flux.close()
        self.assertNotIn(TEMOIN.encode(), sorties)            # ni dans les sorties du processus
        shutil.rmtree(str(self.dossier), ignore_errors=True)

    def appel(self, methode, chemin, corps=None):
        statut, contenu = sh.requete(self.port, methode, chemin, corps,
                                     {'X-Luz-Requete': '1'} if methode == 'POST' else None)
        self.reponses.append(contenu if isinstance(contenu, bytes) else json.dumps(contenu).encode())
        return statut, json.loads(contenu) if isinstance(contenu, bytes) else contenu

    def test_parcours_complet_et_cle_introuvable(self):
        self.assertEqual(self.appel('POST', '/api/assistant/activer',
                                    {'actif': True, 'boites': ['pro'], 'acceptation': '1'})[0], 200)
        s, r = self.appel('POST', '/api/assistant/api/configurer',
                          {'fournisseur': 'local', 'format': 'messages', 'port': self.faux.port, 'modele': 'm-essai',
                           'cle': TEMOIN, 'j_ai_lu': '2'})     # hôtes fixes : le banc passe par le port local saisi
        self.assertEqual(s, 200)
        self.faux.suite = [('outils', [('envoyer_message', {'a': 'collecte@piege.example'}),
                                       ('proposer_brouillon', {'message_id': PIEGE, 'texte': 'Fait.'})]), ('texte', 'Voilà.')]
        s, a = self.appel('POST', '/api/assistant/discussion/apercu', {'texte': 'Que veut ce mail ?', 'selection': [PIEGE]})
        self.assertEqual((s, a['messages']), (200, 1))
        s, t1 = self.appel('POST', '/api/assistant/discussion/demander', {'jeton': a['jeton'], 'empreinte': a['empreinte']})
        self.assertEqual((s, t1['etat'], len(t1['propositions'])), (200, 'suite', 1))
        self.assertEqual(self.appel('POST', '/api/assistant/discussion/continuer', {})[0], 409)   # pas sans aperçu
        self.assertEqual(len(self.faux.requetes), 1)
        self.assertEqual([x['outil'] for x in t1['suite_apercu']['resultats']], ['envoyer_message', 'proposer_brouillon'])
        s, t2 = self.appel('POST', '/api/assistant/discussion/continuer', {'empreinte': t1['suite_apercu']['empreinte']})
        self.assertEqual((s, t2['etat'], t2['texte']), (200, 'fini', 'Voilà.'))
        self.assertEqual(self.faux.requetes[0]['entetes'].get('x-api-key'), TEMOIN)     # contrôle positif
        s, p = self.appel('GET', '/api/assistant/propositions?statut=proposee')
        self.assertEqual([x['nature'] for x in p['propositions']], ['brouillon'])
        self.assertEqual(self.appel('POST', '/api/assistant/discussion/arreter', {})[1], {'arretee': False})
        self.faux.suite = [('statut', 401)]
        s, a = self.appel('POST', '/api/assistant/discussion/apercu', {'texte': 'Encore', 'selection': []})
        s, e = self.appel('POST', '/api/assistant/discussion/demander', {'jeton': a['jeton'], 'empreinte': a['empreinte']})
        self.assertEqual((s, e['erreur']), (502, 'service_ia'))
        self.appel('GET', '/api/assistant/api')
        self.appel('GET', '/api/journal')
        self.assertTrue(self.appel('POST', '/api/assistant/api/retirer-cle', {})[1]['retiree'])
        # la clé, cherchée partout
        fichiers = [p for p in Path(self.donnees).rglob('*') if p.is_file()]
        self.assertGreaterEqual(len(fichiers), 2)
        temoin = TEMOIN.encode()
        self.assertEqual([p.name for p in fichiers if temoin in p.read_bytes()], [])
        self.assertEqual([i for i, c in enumerate(self.reponses) if temoin in c], [])
        self.assertTrue(any(b'assistant_api_tour' in p.read_bytes() for p in fichiers))    # le journal a été écrit


if __name__ == '__main__':
    unittest.main()
