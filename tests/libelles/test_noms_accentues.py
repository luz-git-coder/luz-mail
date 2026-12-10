# SPDX-License-Identifier: MIT
"""Libellés aux noms non ASCII (UTF-7 modifié, RFC 3501 § 5.1.3), relecture après la pose, dossiers nés d'un
libellé. Contre le FAUX serveur de `tests/imap/` seulement : la forme que Gmail attend et rend pour un nom accentué
reste ⚪ à vérifier sur la vraie boîte."""
from __future__ import annotations

import json
import random
import re
import unittest

from mail.connecteurs import imap_smtp as im
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions
from tests.libelles.test_report_en_libelles import gestes_interdits


class TestCodec(unittest.TestCase):
    VECTEURS = (('Sécurité', 'S&AOk-curit&AOk-'), ('Opérateur', 'Op&AOk-rateur'), ('Vidéo', 'Vid&AOk-o'),
                ('Élevé & co', '&AMk-lev&AOk- &- co'), ('R&D', 'R&-D'), ('&', '&-'), ('Mes dossiers', 'Mes dossiers'),
                ('', ''), ('éé', '&AOkA6Q-'),
                # exemple de la RFC 3501 § 5.1.3
                ('~peter/mail/台北/日本語', '~peter/mail/&U,BTFw-/&ZeVnLIqe-'))

    def test_vecteurs(self):
        for clair, code in self.VECTEURS:
            self.assertEqual(im.mutf7_encoder(clair), code, clair)
            self.assertEqual(im.mutf7_decoder(code), clair, code)

    def test_aller_retour_200_chaines(self):
        tirage = random.Random(3501)
        alphabet = 'aZ09 &-_./"\\éÉàçœ€日本語台北\U0001F600\U00010348\x01\x7f'
        for _ in range(200):
            clair = ''.join(tirage.choice(alphabet) for _ in range(tirage.randint(0, 24)))
            code = im.mutf7_encoder(clair)
            self.assertTrue(code.isascii() and all(0x20 <= ord(c) <= 0x7e for c in code), repr(code))
            self.assertEqual(im.mutf7_decoder(code), clair, repr(clair))

    def test_forme_envoyee(self):
        self.assertEqual(im.libelle_envoye('Projets'), 'Projets')
        self.assertEqual(im.libelle_envoye('Sécurité'), '"S&AOk-curit&AOk-"')
        self.assertEqual(im.libelle_envoye('Se\u0301curite\u0301'), '"S&AOk-curit&AOk-"', 'NFD ramené en NFC')


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestLibellesAccentues(Banc):
    def serveur(self, n=2, **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, libelles=True, **k)
        self.a_fermer.append(s.arreter)
        for i in range(1, n + 1):
            s.boites['INBOX'].ajouter(message(i))
        return s

    def etiqueter(self, svc, nom):
        ids = sorted(v['id'] for v in svc._vues() if v['dossier'] == 'INBOX')
        g = svc.groupe_apercu({'messages': ids, 'action': 'etiqueter', 'etiquette': nom})
        return g, svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])

    def annuler(self, svc, passe):
        a = svc.tri_apercu_annulation({}, id=passe)
        return svc.tri_annuler({'jeton': a['jeton']}, id=passe)

    @staticmethod
    def lignes(s, motif, depuis=0):
        return [re.sub(r'^\S+ ', '', l) for l in s.commandes[depuis:] if re.search(motif, l, re.I)]

    def test_pose_relecture_annulation(self):
        s = self.serveur()
        s.boites['INBOX'].libelles[2] = {'s&AOk-curit&AOk-'}       # déjà là, autre casse : rien n'est posé
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        g, r = self.etiqueter(svc, 'Sécurité')
        self.assertEqual((r['appliquees'], r['echecs'], r['libelles_refuses']), (2, [], 0))
        self.assertEqual(self.lignes(s, r'STORE.*X-GM-LABELS', d), ['UID STORE 1 +X-GM-LABELS ("S&AOk-curit&AOk-")'])
        self.assertEqual(self.lignes(s, r'FETCH.*X-GM-LABELS', d), ['UID FETCH %d (X-GM-LABELS)' % u for u in (1, 1, 2)])
        self.assertEqual(s.boites['INBOX'].libelles, {1: {'S&AOk-curit&AOk-'}, 2: {'s&AOk-curit&AOk-'}})
        self.assertEqual(len(self.lignes(s, r' LOGIN ', d)), 1, 'une connexion par passe, relecture comprise')
        d = len(s.commandes)
        self.annuler(svc, g['passe'])
        self.assertEqual(self.lignes(s, r'STORE.*X-GM-LABELS', d), ['UID STORE 1 -X-GM-LABELS ("S&AOk-curit&AOk-")'])
        self.assertEqual(s.boites['INBOX'].libelles, {1: set(), 2: {'s&AOk-curit&AOk-'}})
        self.assertEqual((suppressions(s), gestes_interdits(s)), ([], []))

    def test_ok_sans_effet_dit_refuse(self):
        s = self.serveur(libelles_sans_effet=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        g, r = self.etiqueter(svc, 'Vidéo')
        self.assertEqual(r['appliquees'], 0)
        self.assertEqual([x['motif'] for x in r['echecs']], ['libelle_refuse', 'libelle_refuse'])
        self.assertEqual(r['libelles_refuses'], 2)
        self.assertEqual(len(self.lignes(s, r' LOGIN ', d)), 1, 'une connexion par passe')
        self.assertEqual(svc.cx.execute('SELECT statut, libelle FROM operation WHERE passe_id = ? ORDER BY rang',
                                        (g['passe'],)).fetchall(), [('echec', 0), ('echec', 0)])
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM libelle_reporte').fetchone(), (0,))
        self.assertFalse([l for l in s.commandes[d:] if '-X-GM-LABELS' in l])
        self.assertEqual(gestes_interdits(s), [])

    def test_relecture_refusee_resultat_inconnu(self):
        s = self.serveur(n=1, relecture_refusee=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        _g, r = self.etiqueter(svc, 'Vidéo')
        self.assertEqual((r['appliquees'], r['echecs'], len(r['a_rapprocher'])), (0, [], 1))

    def test_dossier_ne_d_un_libelle_masque(self):
        s = self.serveur()
        s.boites['Voyages'] = fx.Boite(uidvalidity=11)                # à l'utilisateur AVANT tout report
        s.boites['Voyages'].ajouter(message(5))
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        for nom in ('Achats', 'Sécurité', 'Voyages'):
            self.etiqueter(svc, nom)
        s.boites['Achats'] = fx.Boite(uidvalidity=12)                 # créés côté serveur par les libellés
        s.boites['S&AOk-curit&AOk-'] = fx.Boite(uidvalidity=13)
        s.boites['S&AOk-curit&AOk-'].ajouter(message(7))           # message que Luz Mail n'a pas libellé : montré
        svc.releve({})

        def colonne():
            b = svc.boites({})['boites'][0]
            return {d['nom']: d['masque'] for d in b['dossiers']}
        vu = colonne()
        self.assertEqual({n: vu[n] for n in ('INBOX', 'Voyages', 'Achats', 'Sécurité')},
                         {'INBOX': False, 'Voyages': False, 'Achats': True, 'Sécurité': False})
        en_base = {n for (n,) in svc.cx.execute("SELECT nom FROM dossier WHERE boite_id = 'essai'")}
        self.assertTrue({'Achats', 'Sécurité', 'Voyages'} <= en_base, en_base)
        self.assertEqual(svc.cx.execute("SELECT dossier, count(*) FROM message GROUP BY dossier ORDER BY dossier"
                                        ).fetchall(), [('INBOX', 2), ('Sécurité', 1), ('Voyages', 1)])
        # base d'avant la trace : reprise depuis les opérations (homonyme avec messages = antérieur)
        svc.cx.execute('DELETE FROM libelle_reporte')
        svc._reprendre_libelles_reportes()
        self.assertEqual(json.loads(json.dumps(colonne()))['Voyages'], False)
        self.assertEqual(colonne()['Achats'], True)

    def colonne(self, svc):
        return {d['nom']: d['masque'] for d in svc.boites({})['boites'][0]['dossiers']}

    def test_dossier_absent_de_la_base_a_la_pose_reste_visible(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        s.boites['Factures'] = fx.Boite(uidvalidity=21)               # pas encore relevé au moment de la pose
        s.boites['Factures'].ajouter(message(5))
        self.etiqueter(svc, 'Factures')
        self.assertEqual(svc.cx.execute("SELECT dossier_avant FROM libelle_reporte WHERE nom = 'factures'").fetchall(),
                         [(0,)])
        svc.releve({})
        self.assertIs(self.colonne(svc)['Factures'], False)

    def test_dossier_ne_d_un_libelle_montre_des_qu_un_autre_message_y_est_range(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        self.etiqueter(svc, 'Achats')
        s.boites['Achats'] = fx.Boite(uidvalidity=12)                 # le dossier-libellé montre les messages libellés
        s.boites['Achats'].ajouter(message(1))
        s.boites['Achats'].ajouter(message(2))
        svc.releve({})
        self.assertIs(self.colonne(svc)['Achats'], True)
        svc.cx.execute("UPDATE message SET dossier = 'Achats' WHERE dossier = 'INBOX'")   # archivés : rangés sous le libellé
        self.assertEqual(svc.cx.execute("SELECT count(*) FROM message WHERE dossier = 'Achats'").fetchone(), (2,))
        self.assertIs(self.colonne(svc)['Achats'], True)
        s.boites['Achats'].ajouter(message(7))                       # libellé hors de Luz Mail
        svc.releve({})
        self.assertIs(self.colonne(svc)['Achats'], False)


if __name__ == '__main__':
    unittest.main()
