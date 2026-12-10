# SPDX-License-Identifier: MIT
"""Étiquettes reportées en libellés chez le fournisseur (réglage PAR BOÎTE, éteint par défaut).
Contre le FAUX serveur de `tests/imap/` seulement : il IMITE l'extension (capacité `X-GM-EXT-1`, `UID STORE ±X-GM-LABELS`)
d'après ce que le contrat en dit ; sa conformité à un vrai serveur reste ⚪ (à vérifier sur la vraie boîte).
Contrats : `contrats/http-routes.md` § « Étiquettes reportées… », `contrats/connecteur-boite.md` § « Libellés… »."""
from __future__ import annotations

import re
import unittest

from mail.connecteur import ActionRefusee
from mail.connecteurs.imap_smtp import libelle_permis
from socle.http_local import ErreurHTTP
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions


def libelles(s, depuis=0):
    return [l for l in s.commandes[depuis:] if 'X-GM-LABELS' in l.upper()]


def poses_libelles(s, depuis=0):
    """Commandes qui CHANGENT un libellé ; la lecture de l'état d'avant est comptée à part."""
    return [l for l in libelles(s, depuis) if re.search(r'\bSTORE\b', l)]


def lectures_libelles(s, depuis=0):
    return [l for l in libelles(s, depuis) if re.match(r'^\S+ UID FETCH \d+ \(X-GM-LABELS\)$', l)]


def gestes_interdits(s):
    return [l for l in s.commandes if re.match(r'^\S+ (UID )?(MOVE|COPY|CREATE|EXPUNGE|CLOSE)\b', l, re.I)]


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestLibelles(Banc):
    def serveur(self, **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, **k)
        self.a_fermer.append(s.arreter)
        for i in (1, 2):
            s.boites['INBOX'].ajouter(message(i))
        return s

    @staticmethod
    def ids(svc):
        return sorted(v['id'] for v in svc._vues())

    def etiqueter(self, svc, nom, action='etiqueter'):
        g = svc.groupe_apercu({'messages': self.ids(svc), 'action': action, 'etiquette': nom})
        return g, svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])

    def test_aller_retour_pose_puis_annulation(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        self.assertEqual(svc.boite_libelles_lire({}, id='essai'), {'boite': 'essai', 'actif': False})   # éteint
        self.assertEqual(svc.boite_libelles({'actif': True}, id='essai'), {'boite': 'essai', 'actif': True})
        d = len(s.commandes)
        g, r = self.etiqueter(svc, 'Projets')
        self.assertEqual((r['appliquees'], r['echecs'], r['conflits']), (2, [], []))
        poses = poses_libelles(s, d)
        self.assertEqual(len(lectures_libelles(s, d)), 4, 'état d’avant lu, puis relu après chaque pose')
        self.assertEqual(len(poses) + len(lectures_libelles(s, d)), len(libelles(s, d)), 'rien d’autre que lire et poser')
        self.assertEqual(len(poses), 2, poses)
        self.assertTrue(all(re.match(r'^\S+ UID STORE \d+ \+X-GM-LABELS \(Projets\)$', l) for l in poses), poses)
        self.assertEqual({u: v for u, v in s.boites['INBOX'].libelles.items()}, {1: {'Projets'}, 2: {'Projets'}})
        self.assertFalse([l for l in s.commandes[d:] if re.search(r'STORE \d+ [+-]FLAGS', l)], 'aucun mot-clé')
        a = svc.tri_apercu_annulation({}, id=g['passe'])
        d = len(s.commandes)
        r = svc.tri_annuler({'jeton': a['jeton']}, id=g['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (2, []))
        self.assertTrue(all(' -X-GM-LABELS (Projets)' in l for l in libelles(s, d)) and len(libelles(s, d)) == 2)
        self.assertEqual(s.boites['INBOX'].libelles, {1: set(), 2: set()})
        self.assertEqual((suppressions(s), gestes_interdits(s)), ([], []))
        self.assertEqual(len(s.boites['INBOX'].messages), 2)                       # rien n'a bougé

    def test_reglage_eteint_zero_commande(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        d, c0 = len(s.commandes), s.connexions
        _g, r = self.etiqueter(svc, 'Projets')
        self.assertEqual(r['appliquees'], 2)
        self.assertEqual((s.commandes[d:], s.connexions - c0), ([], 0))

    def test_serveur_sans_capacite_refus_zero_commande(self):
        s = self.serveur(libelles=False)
        svc = self.services(s, releve=True)
        with self.assertRaises(ErreurHTTP) as e:
            svc.boite_libelles({'actif': True}, id='essai')
        self.assertEqual(getattr(e.exception, 'code', None), 'libelles_non_pris_en_charge')
        self.assertEqual(svc.boite_libelles_lire({}, id='essai')['actif'], False)
        d = len(s.commandes)
        self.etiqueter(svc, 'Projets')
        self.assertEqual((libelles(s), s.commandes[d:]), ([], []))
        # le connecteur refuse aussi seul, AVANT tout STORE, si on lui demande un libellé sans la capacité
        c = svc.connecteurs['essai']
        vue = svc._vues()[0]
        op = dict(svc._op_serveur(vue, 'etiqueter', {'etiquette': 'Projets'}), libelle=True)
        with self.assertRaises(ActionRefusee):
            c.appliquer(op, svc._contexte('essai'))
        self.assertFalse([l for l in s.commandes if ' STORE ' in l.upper()])

    def test_nom_hostile_ou_n1_refuse_zero_libelle(self):
        for nom in ('Corbeille', 'Trash', 'Spam', 'Junk', 'INBOX', 'Important', 'Starred', 'a b', 'a"b', '\\Inbox',
                    'É t', 'É\x85', 'x' * 61, 'a\r\nb', '', 'Corbeille.sous', None, 'Indésirables',
                    'Inde\u0301sirables', 'Indésirables.vieux', 'Courrier\u00a0indésirable'):
            self.assertFalse(libelle_permis(nom), nom)
        self.assertTrue(libelle_permis('Projets'))                                  # contrôle positif
        for nom in ('Été', 'Sécurité', 'Opérateur', 'Vidéo', 'Élevé', '日本'):
            self.assertTrue(libelle_permis(nom), nom)
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        _g, r = self.etiqueter(svc, 'Trash')
        self.assertEqual([x['motif'] for x in r['echecs']], ['action_refusee', 'action_refusee'])
        self.assertEqual(r['conflits'], [], 'un refus ne tue pas la connexion de la passe')
        self.assertEqual(libelles(s), [])

    def test_etiquette_neuve_venue_d_une_regle_reste_locale(self):
        s = self.serveur(libelles=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        v1, v2 = svc._vues()[:2]
        svc._executer(v1, 'etiqueter', {'etiquette': 'NomVenuDUnMail'}, 'regle')    # nom neuf, auteur non humain
        self.assertEqual(libelles(s), [])
        svc._executer(v2, 'etiqueter', {'etiquette': 'NomVenuDUnMail'}, 'regle')    # connu en base, pas de l'humain
        self.assertEqual(libelles(s), [])
        svc._executer(v1, 'etiqueter', {'etiquette': 'Choisi'}, 'utilisateur')       # contrôle positif : l'humain
        self.assertEqual(len(poses_libelles(s)), 1)
        svc._executer(v2, 'etiqueter', {'etiquette': 'Choisi'}, 'regle')             # nom déjà posé par l'humain
        self.assertEqual(len(poses_libelles(s)), 2)
        svc._passe_proposition = True         # passe d'une proposition de l'assistant (opérations marquées `manuel`)
        try:
            svc._executer(v1, 'etiqueter', {'etiquette': 'AutreNom'}, 'utilisateur')
            svc._executer(v2, 'retirer_etiquette', {'etiquette': 'Choisi'}, 'utilisateur')
        finally:
            svc._passe_proposition = False
        self.assertEqual(len(poses_libelles(s)), 2, 'proposition de l\'assistant : aucun libellé')


if __name__ == '__main__':
    unittest.main()
