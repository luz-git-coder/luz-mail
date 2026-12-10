# SPDX-License-Identifier: MIT
"""Retours du second essai réel : corbeille hors de la vue unifiée, « Mettre à la corbeille » sur
clic humain seulement, capacités relues après le LOGIN. Contre le FAUX serveur de `tests/imap/` seulement (127.0.0.1,
TLS réel, certificat jetable, mot de passe fictif). Contrats : `contrats/http-routes.md` (`/api/corbeille/*`,
`GET /api/messages`), `contrats/connecteur-boite.md` (`corbeille`)."""
from __future__ import annotations

import json
from pathlib import Path

import unittest

from mail import prise_ia, regles
from mail.connecteur import ActionRefusee
from mail import services as services_mod
from mail.connecteurs import imap_smtp
from socle.http_local import ErreurHTTP
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions

RACINE = Path(__file__).resolve().parents[2]


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestCorbeille(Banc):
    def serveur(self, corbeille=('Corbeille', ['\\Trash']), **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, **k)
        self.a_fermer.append(s.arreter)
        for i in (1, 2):
            s.boites['INBOX'].ajouter(message(i))
        if corbeille:
            s.boites[corbeille[0]] = fx.Boite(uidvalidity=13, attributs=list(corbeille[1]))
        return s

    def id_de(self, svc, n):
        return next(v['id'] for v in svc._vues() if v['_message_id'] == '<m%d@exemple.invalid>' % n)

    # ---- la vue unifiée et les compteurs ne comptent ni la corbeille ni les indésirables ----
    def test_vue_unifiee_et_compteurs_hors_corbeille_et_indesirables(self):
        s = self.serveur()
        for i in (3, 4, 5):
            s.boites['Corbeille'].ajouter(message(i))
        s.boites['Spam'] = fx.Boite(uidvalidity=14, attributs=['\\Junk'])
        s.boites['Spam'].ajouter(message(6))
        svc = self.services(s, releve=True)
        self.assertEqual(svc.messages({})['total'], 2)
        self.assertEqual(len(svc.messages({})['messages']), 2)
        self.assertEqual(svc.messages({'boite': 'essai'})['total'], 2)
        self.assertEqual(svc.messages({'texte': 'corps'})['total'], 2)
        self.assertEqual(svc.messages({'dossier': 'Corbeille'})['total'], 3)     # visibles dans LEUR dossier
        self.assertEqual(svc.messages({'dossier': 'Spam'})['total'], 1)
        b = svc.boites({})['boites'][0]
        self.assertEqual((b['messages'], b['non_lus']), (2, 2))
        par_nom = {d['nom']: d['messages'] for d in b['dossiers']}
        self.assertEqual((par_nom['Corbeille'], par_nom['Spam'], par_nom['INBOX']), (3, 1, 2))

    # ---- corbeille sur clic ----
    def test_aller_retour_corbeille_puis_remettre_en_place(self):
        s = self.serveur(copyuid=True)
        svc = self.services(s, releve=True)
        m1 = self.id_de(svc, 1)
        a = svc.corbeille_apercu({'messages': [m1]})
        self.assertEqual((a['nombre'], a['messages'][0]['dossier_cible']), (1, 'Corbeille'))
        self.assertIn('Votre fournisseur les efface après un temps', a['phrase'])
        self.assertNotIn('UID MOVE', ' '.join(s.commandes))                        # l'aperçu ne déplace rien
        b = svc.corbeille_executer({'messages': [m1], 'jeton': a['jeton'], 'empreinte': a['empreinte']})
        self.assertEqual((b['deplaces'], b['conflits'], b['echecs']), ([m1], [], []))
        self.assertEqual((len(s.boites['Corbeille'].messages), len(s.boites['INBOX'].messages)), (1, 1))
        self.assertEqual(svc.message({}, id=m1)['dossier'], 'Corbeille')
        self.assertEqual(svc.messages({})['total'], 1)
        with self.assertRaises(ErreurHTTP) as e:                                    # rejouer : rien ne repart
            svc.corbeille_executer({'messages': [m1], 'jeton': a['jeton'], 'empreinte': a['empreinte']})
        self.assertEqual(e.exception.code, 'apercu_perime')
        g = svc.groupe_apercu({'messages': [m1], 'action': 'remettre_en_place'})
        self.assertEqual([(o['action'], o['parametres']) for o in g['operations']], [('deplacer', {'dossier': 'INBOX'})])
        r = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual((len(s.boites['Corbeille'].messages), len(s.boites['INBOX'].messages)), (0, 2))
        verbes = [c.split(' ', 1)[1] for c in s.commandes if ' UID MOVE ' in c]
        self.assertEqual(len(verbes), 2, verbes)
        self.assertEqual(suppressions(s), [])                                       # 0 EXPUNGE, 0 CLOSE, 0 \Deleted

    def test_sans_jeton_refus_et_zero_connexion(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        m1 = self.id_de(svc, 1)
        a = svc.corbeille_apercu({'messages': [m1]})
        avant = (s.connexions, len(s.commandes))
        for jeton in (None, '', 'x' * 64):
            with self.assertRaises(ErreurHTTP):
                svc.corbeille_executer({'messages': [m1], 'jeton': jeton, 'empreinte': a['empreinte']})
        self.assertEqual((s.connexions, len(s.commandes)), avant)
        self.assertEqual(len(s.boites['INBOX'].messages), 2)

    def test_pas_de_corbeille_refus_et_zero_commande(self):
        s = self.serveur(corbeille=None)
        svc = self.services(s, releve=True)
        avant = (s.connexions, len(s.commandes))
        with self.assertRaises(ErreurHTTP) as e:
            svc.corbeille_apercu({'messages': [self.id_de(svc, 1)]})
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'pas_de_corbeille'))
        self.assertEqual((s.connexions, len(s.commandes)), avant)

    def test_corbeille_devinee_par_le_nom_seul_refusee_au_serveur(self):
        s = self.serveur(corbeille=('Trash', []))
        svc = self.services(s, releve=True)
        m1 = self.id_de(svc, 1)
        # L'aperçu applique la même règle que le connecteur ⇒ refus AVANT tout jeton
        with self.assertRaises(ErreurHTTP) as e:
            svc.corbeille_apercu({'messages': [m1]})
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'pas_de_corbeille'))
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM jeton_action').fetchone()[0], 0)
        with self.assertRaises(ErreurHTTP) as e:
            svc.corbeille_executer({'messages': [m1], 'jeton': 'x' * 43, 'empreinte': '0' * 64})
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'pas_de_corbeille'))
        # la barrière du connecteur reste (rôle deviné par le nom seul : refus, 0 MOVE)
        with self.assertRaises(ActionRefusee):
            svc.connecteurs['essai'].corbeille({'dossier': 'INBOX', 'uid': 1}, 'jeton-de-test', svc._contexte('essai'))
        self.assertFalse([c for c in s.commandes if ' MOVE ' in c])
        self.assertEqual(svc.message({}, id=m1)['dossier'], 'INBOX')
        self.assertEqual(len(s.boites['Trash'].messages), 0)

    def test_une_regle_et_un_groupe_ne_peuvent_pas(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        d = json.loads((RACINE / 'contrats' / 'regles-exemples.json').read_text('utf-8'))['regles'][0]
        d = dict(d, alors=[{'action': 'corbeille'}])
        self.assertFalse(svc.regles_valider({'definition': d})['valide'])
        d2 = dict(d, alors=[{'action': 'deplacer', 'dossier': 'Corbeille'}])
        self.assertFalse(svc.regles_valider({'definition': d2})['valide'])
        with self.assertRaises(ErreurHTTP):
            svc.groupe_apercu({'messages': [self.id_de(svc, 1)], 'action': 'corbeille'})
        self.assertNotIn('corbeille', services_mod.GROUPE_CLIC)

    def test_l_assistant_ne_peut_pas_voies_a_et_b(self):
        self.assertNotIn('corbeille', prise_ia.ACTIONS_TRI)                         # voie A : actions proposables
        outils = json.loads((RACINE / 'contrats' / 'prise-ia-outils.json').read_text('utf-8'))
        self.assertNotIn('corbeille', json.dumps(outils).lower().replace('dossier_corbeille', ''))
        for f in ('prise_ia.py', 'assistant_api.py', 'client_ia.py'):               # voie B : même liste d'outils
            src = (RACINE / 'mail' / f).read_text('utf-8')
            self.assertNotIn('corbeille_executer', src)
            self.assertNotIn('/api/corbeille', src)


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestCapacitesApresLogin(Banc):
    """Point 3 (dû par 8ecd003d) : un serveur qui n'annonce MOVE et UIDPLUS qu'après le LOGIN, comme Gmail."""

    def test_move_annonce_apres_login_est_pris(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, copyuid=True, capacites_apres_login=True)
        self.a_fermer.append(s.arreter)
        s.boites['INBOX'].ajouter(message(1))
        s.boites['Archive'] = fx.Boite(uidvalidity=12, attributs=['\\Archive'])
        svc = self.services(s, releve=True)
        mid = next(v['id'] for v in svc._vues())
        g = svc.groupe_apercu({'messages': [mid], 'action': 'archiver'})
        r = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual((r['appliquees'], r['echecs']), (1, []))
        self.assertEqual(len(s.boites['Archive'].messages), 1)
        self.assertTrue([c for c in s.commandes if ' UID MOVE ' in c])


if __name__ == '__main__':
    unittest.main()
