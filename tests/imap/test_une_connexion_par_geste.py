# SPDX-License-Identifier: MIT
"""(1) la relecture des capacités après le LOGIN est prouvée sous TOUTES les versions d'imaplib ;
(2) une passe = une connexion IMAP. Contre le FAUX serveur de `tests/imap/` seulement (127.0.0.1, TLS réel, certificat
jetable, mot de passe fictif). Contrat : `contrats/connecteur-boite.md` § « Une passe = une connexion »."""
from __future__ import annotations

import re
import unittest

from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions


def comptes(s, depuis=0):
    """(LOGIN, LIST, LOGOUT, connexions) lus au journal du faux serveur à partir de la commande n° `depuis`."""
    c = s.commandes[depuis:]
    n = lambda v: sum(1 for l in c if re.match(r'^\S+ %s\b' % v, l, re.I))   # noqa: E731
    return n('LOGIN'), n('LIST'), n('LOGOUT')


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestCapacitesSousToutImaplib(Banc):
    """Point 1. Sous Python 3.13, `imaplib.IMAP4.login` relit lui-même les capacités (`_refresh_capabilities`) ; sous
    3.9 (l'interpréteur du service), non. Le test d'avant (`corbeille/test_corbeille`) ne prouvait donc la relecture du
    connecteur que sous 3.9 : sous 3.13 le mutant « relecture retirée » y restait vert (mesuré par un banc de mutants).
    Ici, la réponse au LOGIN porte la liste d'AVANT l'authentification (dispositif de test, ⚪ sur un vrai serveur) :
    imaplib 3.13 la prend pour la liste à jour ; seule la commande CAPABILITY envoyée par le connecteur APRÈS le LOGIN
    apprend MOVE et UIDPLUS. Ce test prouve que le connecteur ne dépend pas de la version d'imaplib."""

    def test_move_appris_seulement_par_la_relecture_du_connecteur(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, copyuid=True, capacites_apres_login=True,
                               capacites_dans_login=True)
        self.a_fermer.append(s.arreter)
        s.boites['INBOX'].ajouter(message(1))
        s.boites['Archive'] = fx.Boite(uidvalidity=12, attributs=['\\Archive'])
        svc = self.services(s, releve=True)
        mid = next(v['id'] for v in svc._vues())
        depuis = len(s.commandes)
        g = svc.groupe_apercu({'messages': [mid], 'action': 'archiver'})
        r = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual((r['appliquees'], r['echecs'], r['conflits']), (1, [], []))
        self.assertEqual(len(s.boites['Archive'].messages), 1)
        verbes = [l.split()[1].upper() for l in s.commandes[depuis:]]
        self.assertIn('CAPABILITY', verbes[verbes.index('LOGIN'):], 'CAPABILITY attendu APRÈS le LOGIN')
        self.assertEqual(suppressions(s), [])


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestUnePasseUneConnexion(Banc):
    """Point 2 : N opérations d'une passe sur une boîte = 1 connexion, 1 LOGIN, LIST une fois (+1 par dossier créé)."""

    def serveur(self, n, **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, **k)
        self.a_fermer.append(s.arreter)
        for i in range(1, n + 1):
            s.boites['INBOX'].ajouter(message(i))
        s.boites['Archive'] = fx.Boite(uidvalidity=12, attributs=['\\Archive'])
        s.boites['Corbeille'] = fx.Boite(uidvalidity=13, attributs=['\\Trash'])
        return s

    @staticmethod
    def ident(svc, n):
        return next(v['id'] for v in svc._vues() if v['_message_id'] == '<m%d@exemple.invalid>' % n)

    def appliquer(self, svc, ids, action, **k):
        g = svc.groupe_apercu(dict({'messages': ids, 'action': action}, **k))
        return g, svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])

    def test_30_suggestions_un_login_puis_annulation_un_login(self):
        s = self.serveur(30, copyuid=True)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 31)]
        d, c0 = len(s.commandes), s.connexions
        g, r = self.appliquer(svc, ids, 'suggerer_suppression')
        mesure = comptes(s, d) + (s.connexions - c0,)
        self.assertEqual((r['appliquees'], r['echecs'], r['conflits']), (30, [], []), mesure)
        # 1 LOGIN, LIST lu une fois puis une fois après le CREATE du dossier des suggestions, 1 LOGOUT, 1 connexion
        self.assertEqual(mesure, (1, 2, 1, 1), 'LOGIN, LIST, LOGOUT, connexions = %r' % (mesure,))
        self.assertEqual(len(s.boites['Suggestions de suppression'].messages), 30)
        a = svc.tri_apercu_annulation({}, id=g['passe'])
        d, c0 = len(s.commandes), s.connexions
        r = svc.tri_annuler({'jeton': a['jeton']}, id=g['passe'])
        mesure = comptes(s, d) + (s.connexions - c0,)
        self.assertEqual((r['annulees'], r['conflits']), (30, []))
        self.assertEqual(mesure, (1, 1, 1, 1), 'annulation : LOGIN, LIST, LOGOUT, connexions = %r' % (mesure,))
        self.assertEqual(len(s.boites['INBOX'].messages), 30)
        self.assertEqual(suppressions(s), [])

    def test_corbeille_de_5_messages_un_login(self):
        s = self.serveur(5, copyuid=True)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 6)]
        ap = svc.corbeille_apercu({'messages': ids})
        d, c0 = len(s.commandes), s.connexions
        r = svc.corbeille_executer({'messages': ids, 'jeton': ap['jeton'], 'empreinte': ap['empreinte']})
        self.assertEqual((len(r['deplaces']), r['conflits'], r['echecs']), (5, [], []))
        self.assertEqual(comptes(s, d) + (s.connexions - c0,), (1, 1, 1, 1))
        self.assertEqual(suppressions(s), [])

    def test_echec_au_milieu_les_autres_continuent_un_login(self):
        s = self.serveur(10, copyuid=True)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 11)]
        g = svc.groupe_apercu({'messages': ids, 'action': 'archiver'})
        s.boites['INBOX'].messages.pop(5)            # déplacé ailleurs entre l'aperçu et le clic
        d, c0 = len(s.commandes), s.connexions
        r = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(r['appliquees'], 9)
        self.assertEqual([(x['message_id'], x['motif']) for x in r['conflits']], [(self.ident(svc, 5), 'serveur')])
        self.assertEqual(comptes(s, d)[0::2] + (s.connexions - c0,), (1, 1, 1))
        self.assertEqual(len(s.boites['Archive'].messages), 9)
        self.assertEqual(suppressions(s), [])

    def test_connexion_coupee_le_reste_en_echec_serveur_sans_reconnexion(self):
        s = self.serveur(10, coupure_au_store=4)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 11)]
        d, c0 = len(s.commandes), s.connexions
        _g, r = self.appliquer(svc, ids, 'marquer_lu')
        self.assertEqual(r['appliquees'], 3)
        self.assertEqual(sorted(x['message_id'] for x in r['conflits']), sorted(ids[4:]))
        self.assertEqual({x['motif'] for x in r['conflits']}, {'serveur'})
        self.assertEqual([x['message_id'] for x in r['a_rapprocher']], [ids[3]])   # coupé pendant son STORE
        self.assertEqual((comptes(s, d)[0], s.connexions - c0), (1, 1), 'aucune reconnexion dans la passe')
        lus = {v['_message_id']: v['lu'] for v in svc._vues()}
        self.assertEqual(sorted(k for k, v in lus.items() if v),
                         sorted('<m%d@exemple.invalid>' % i for i in (1, 2, 3)), 'rien noté appliqué à tort')
        self.assertEqual(suppressions(s), [])

    def test_reponse_bad_la_passe_s_arrete_plus_rien_ne_part(self):
        s = self.serveur(6, bad_au_store=2)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 7)]
        _g, r = self.appliquer(svc, ids, 'marquer_lu')
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual(sorted(x['message_id'] for x in r['conflits']), sorted(ids[1:]))
        self.assertEqual(s.stores, 2, 'après une réponse incomprise, aucune commande de plus sur la connexion')

    def test_login_refuse_en_cours_de_passe_un_seul_essai(self):
        s = self.serveur(5)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 6)]
        g = svc.groupe_apercu({'messages': ids, 'action': 'marquer_lu'})
        s.mot_de_passe = 'Change-Depuis-La-Releve'          # mot de passe changé côté serveur depuis la relève
        d = len(s.commandes)
        r = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(r['appliquees'], 0)
        self.assertEqual({x['motif'] for x in r['conflits']}, {'serveur'})
        self.assertEqual(len(r['conflits']), 5)
        self.assertEqual((comptes(s, d)[0], s.logins_refuses), (1, 1), 'jamais un second LOGIN dans la passe')

    def test_logout_meme_sur_exception_au_milieu(self):
        s = self.serveur(6, copyuid=True)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 7)]
        g = svc.groupe_apercu({'messages': ids, 'action': 'marquer_lu'})
        vraie, vus = svc._appliquer_une, []

        def piege(*a):
            vus.append(1)
            if len(vus) == 3:
                raise RuntimeError('panne simulée au milieu de la passe')
            return vraie(*a)
        svc._appliquer_une = piege
        d = len(s.commandes)
        with self.assertRaises(RuntimeError):
            svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(comptes(s, d)[0::2], (1, 1), 'LOGIN, LOGOUT')
        self.assertEqual(suppressions(s), [])


if __name__ == '__main__':
    unittest.main()
