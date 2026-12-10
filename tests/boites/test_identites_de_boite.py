# SPDX-License-Identifier: MIT
"""Identité des messages côté serveur : l'aperçu de corbeille porte l'UIDVALIDITY ; changer de compte oublie les
anciennes identités sans rien supprimer. Faux serveur de `tests/imap/` seulement."""
from __future__ import annotations

import unittest

from socle.http_local import ErreurHTTP
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import Banc


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestIdentites(Banc):
    def serveur(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, copyuid=True)
        self.a_fermer.append(s.arreter)
        for i in (1, 2):
            s.boites['INBOX'].ajouter(message(i))
        s.boites['Corbeille'] = fx.Boite(uidvalidity=13, attributs=['\\Trash'])
        return s

    def id_de(self, svc, n):
        return next(v['id'] for v in svc._vues() if v['_message_id'] == '<m%d@exemple.invalid>' % n)

    def test_apercu_corbeille_lie_a_l_uidvalidity(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        m1 = self.id_de(svc, 1)
        a = svc.corbeille_apercu({'messages': [m1]})
        svc.cx.execute("UPDATE dossier SET uidvalidity = uidvalidity + 1 WHERE nom = 'INBOX'")
        with self.assertRaises(ErreurHTTP) as e:
            svc.corbeille_executer({'messages': [m1], 'jeton': a['jeton'], 'empreinte': a['empreinte']})
        self.assertEqual(e.exception.code, 'apercu_perime')
        self.assertFalse([c for c in s.commandes if ' MOVE ' in c])


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestChangerDeCompte(unittest.TestCase):
    from tests.boites.test_boites import Base as _B
    setUpClass = classmethod(_B.setUpClass.__func__)
    tearDownClass = classmethod(_B.tearDownClass.__func__)
    setUp, tearDown, faux, services, formulaire = _B.setUp, _B.tearDown, _B.faux, _B.services, _B.formulaire
    del _B

    def etat(self, svc, ident):
        return (svc.cx.execute('SELECT nom, uidvalidity, dernier_uid FROM dossier WHERE boite_id = ? ORDER BY nom',
                               (ident,)).fetchall(),
                svc.cx.execute('SELECT count(*), sum(uid > 0) FROM message WHERE boite_id = ?', (ident,)).fetchone())

    def test_autre_compte_oublie_les_identites(self):
        s1, s2 = self.faux(), self.faux(n=2)
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s1))['boite']['id']
        svc.releve({})
        dossiers, (n, places) = self.etat(svc, ident)
        self.assertTrue(dossiers and all(d[1] is not None for d in dossiers))
        self.assertEqual((n, places), (3, 3))
        avant = (s1.connexions, s2.connexions)
        svc.boite_modifier({'port': s2.port, 'identifiant': 'autre-compte', 'mot_de_passe': fx.MOT_DE_PASSE}, id=ident)
        dossiers, (n, places) = self.etat(svc, ident)
        self.assertEqual([d[1:] for d in dossiers], [(None, 0)] * len(dossiers))
        self.assertEqual((n, places), (3, 0))                                  # rien de supprimé
        m = svc._vues()[0]['id']
        a = svc.corbeille_apercu({'messages': [m]})
        self.assertEqual((a['nombre'], a['ecartes'][0]['motif']), (0, 'releve_attendue'))
        self.assertEqual((s1.connexions, s2.connexions), avant)

    def test_meme_compte_garde_les_identites(self):
        s1 = self.faux()
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s1))['boite']['id']
        svc.releve({})
        avant = self.etat(svc, ident)
        svc.boite_modifier({'nom_affiche': 'Autre nom', 'delai_s': 6}, id=ident)
        self.assertEqual(self.etat(svc, ident), avant)
