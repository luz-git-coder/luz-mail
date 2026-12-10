# SPDX-License-Identifier: MIT
"""La démonstration montre tout : corbeille et indésirables annoncés sur les deux boîtes fictives,
libellés annoncés par la pro et refusés (en clair) par la perso, « Mettre à la corbeille » d'un message fictif puis
« Remettre en place », une règle fictive « proposer à la suppression » (inactive). Toute connexion réseau sortante
pendant le test est refusée ET comptée : attendu 0. La page de démonstration (parcours Node, mode « libelles ») est
jouée contre le vrai lanceur dans `tests/interface/test_libelles_page.py`."""
from __future__ import annotations

import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mail.lancer import assembler
from socle.http_local import ErreurHTTP


class TestDemoComplete(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tentatives = []
        vrai = socket.socket.connect

        def connect(soi, adresse):
            if soi.family in (socket.AF_INET, socket.AF_INET6):
                self.tentatives.append(adresse)
                raise OSError('réseau interdit pendant le test')
            return vrai(soi, adresse)

        def creer(adresse, *a, **k):
            self.tentatives.append(adresse)
            raise OSError('réseau interdit pendant le test')
        self.garde = [mock.patch.object(socket.socket, 'connect', connect),
                      mock.patch.object(socket, 'create_connection', creer)]
        for g in self.garde:
            g.start()
        self.serveur, self.svc = assembler(Path(self.tmp.name, 'donnees'), demo=True)

    def tearDown(self):
        try:
            self.serveur.server_close()
            self.svc.fermer()
        finally:
            for g in self.garde:
                g.stop()
            self.tmp.cleanup()

    def boite(self, ident):
        return next(b for b in self.svc.boites({})['boites'] if b['id'] == ident)

    def test_corbeille_et_indesirables_annonces(self):
        for ident in ('pro', 'perso'):
            roles = {d['role'] for d in self.boite(ident)['dossiers']}
            self.assertTrue({'reception', 'corbeille', 'indesirables'} <= roles, (ident, roles))
        self.assertEqual(sum(self.boite(i)['messages'] for i in ('pro', 'perso')), 8, 'les 8 messages fictifs restent')
        self.assertEqual(self.tentatives, [])

    def test_libelles_oui_puis_non_dit_en_clair(self):
        self.assertEqual(self.svc.boite_libelles({'actif': True}, id='pro'), {'boite': 'pro', 'actif': True})
        with self.assertRaises(ErreurHTTP) as e:
            self.svc.boite_libelles({'actif': True}, id='perso')
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'libelles_non_pris_en_charge'))
        self.assertEqual((self.boite('pro')['libelles'], self.boite('perso')['libelles']), (True, False))
        # une étiquette posée par l'utilisateur devient un libellé « serveur » de la boîte pro (en mémoire)
        pro = sorted(v['id'] for v in self.svc._vues() if v['boite'] == 'pro')[:1]
        g = self.svc.groupe_apercu({'messages': pro, 'action': 'etiqueter', 'etiquette': 'Projets'})
        r = self.svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(r['appliquees'], 1)
        factice = self.svc.connecteurs['pro']
        self.assertEqual(list(factice.libelles.values()), [{'Projets'}])
        self.assertEqual(self.tentatives, [])

    def test_mettre_a_la_corbeille_puis_remettre_en_place(self):
        vue = next(v for v in self.svc._vues() if v['boite'] == 'perso' and v['dossier'] == 'INBOX')
        a = self.svc.corbeille_apercu({'messages': [vue['id']]})
        self.assertEqual((a['nombre'], a['messages'][0]['dossier_cible']), (1, 'Corbeille'))
        r = self.svc.corbeille_executer({'messages': [vue['id']], 'jeton': a['jeton'], 'empreinte': a['empreinte']})
        self.assertEqual((r['deplaces'], r['conflits'], r['echecs']), ([vue['id']], [], []))
        self.assertEqual(self.svc._vue(vue['id'])['dossier'], 'Corbeille')
        self.assertEqual(self.boite('perso')['messages'], 2, 'la corbeille n’est pas comptée')
        g = self.svc.groupe_apercu({'messages': [vue['id']], 'action': 'remettre_en_place'})
        r = self.svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual(self.svc._vue(vue['id'])['dossier'], 'INBOX')
        self.assertEqual(self.boite('perso')['messages'], 3)
        self.assertEqual(self.tentatives, [])

    def test_regle_fictive_proposer_a_la_suppression_inactive(self):
        regles = self.svc.regles({})['regles']
        self.assertEqual(len(regles), 7)
        r = [x for x in regles if any(a.get('action') == 'suggerer_suppression' for a in x['definition']['alors'])]
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]['statut'], 'inactive')
        self.assertTrue(all('.example' in str(c.get('valeur')) for c in r[0]['definition']['si']['tout']))
        self.assertEqual(self.tentatives, [])


if __name__ == '__main__':
    unittest.main()
