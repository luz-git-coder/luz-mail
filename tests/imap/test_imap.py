# SPDX-License-Identifier: MIT
"""Connecteur `imap_smtp` contre un FAUX serveur IMAP sur 127.0.0.1 (TLS réel, certificat de test).
Aucune connexion extérieure, aucun vrai compte, mot de passe fictif. Sans `openssl`, ces tests sont SAUTÉS
(et un saut se compte ⚪, jamais réussi)."""
from __future__ import annotations

import contextlib
import io
import logging
import time
import unittest
from unittest import mock

from mail.connecteur import (ActionRefusee, AuthentificationRefusee, Capacite, Contexte, ErreurConnecteur,
                             HoteInterdit, ServeurIndisponible, verifier_declaration)
from mail.connecteurs import imap_smtp as im
from tests.imap import faux_imap as fx
from tests.imap.test_mime import HTML_PIEGE, MALFORME, SIMPLE

HOTE = '127.0.0.1'


def message(n, objet='Fictif'):
    return ('From: expediteur%d@exemple.invalid\r\nTo: moi@exemple.invalid\r\nSubject: %s %d\r\n'
            'Date: Mon, 07 Dec 2026 10:%02d:00 +0100\r\nMessage-ID: <m%d@exemple.invalid>\r\n\r\ncorps %d\r\n'
            % (n, objet, n, n % 60, n, n)).encode()


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestImap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = fx.DossierTemporaire()
        cls.cert, cls.cle = fx.fabriquer_certificat(cls.tmp.chemin, 'serveur')
        cls.cert_inconnu, cls.cle_inconnue = fx.fabriquer_certificat(cls.tmp.chemin, 'inconnu')
        cls.cert_mauvais_nom, cls.cle_mauvais_nom = fx.fabriquer_certificat(cls.tmp.chemin, 'autre-nom',
                                                                           san='DNS:autre.invalid')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.retirer()

    def setUp(self):
        self.serveurs = []
        self.journal = []

    def tearDown(self):
        for s in self.serveurs:
            s.arreter()

    def serveur(self, cert=None, cle=None, peupler=True, **options):
        s = fx.FauxServeurImap(cert=cert or self.cert, cle=cle or self.cle, **options)
        if peupler:
            s.boites['INBOX'].ajouter(SIMPLE)
            s.boites['INBOX'].ajouter(message(2), ['\\Seen'])
            s.boites['INBOX'].ajouter(message(3), ['\\Flagged'])
            s.boites['Envoy&AOk-s'] = fx.Boite(uidvalidity=11, attributs=['\\Sent'], litteral=True)
            s.boites['Archive'] = fx.Boite(uidvalidity=12, attributs=['\\Archive'])
            s.boites['Corbeille'] = fx.Boite(uidvalidity=13, attributs=['\\Trash'])
            s.boites['Factures'] = fx.Boite(uidvalidity=14)
        self.serveurs.append(s)
        return s

    def connecteur(self, s, fichier_ca=None, tls=None, **valeurs):
        r = im.Reglage(hote=HOTE, port=s.port, identifiant=fx.IDENTIFIANT,
                       tls=tls or ('starttls' if s.mode != 'implicite' else 'implicite'),
                       fichier_ca=self.cert if fichier_ca is None else fichier_ca, delai_s=5, **valeurs)
        return im.ImapSmtp(r)

    def contexte(self, mdp=fx.MOT_DE_PASSE, hotes=(HOTE,), **extra):
        return Contexte(hotes_permis=hotes, secret=(lambda: mdp) if mdp is not None else None,
                        journal=lambda ev, **d: self.journal.append((ev, d)), extra=extra)

    # --- déclaration et lecture -----------------------------------------------------------------------------
    def test_declaration_conforme_sans_envoi(self):
        self.assertEqual(verifier_declaration(im.ImapSmtp), [])
        self.assertFalse(im.ImapSmtp.capacites & Capacite.ENVOYER)
        s = self.serveur()
        with self.assertRaises(ActionRefusee):
            self.connecteur(s).envoyer({}, 'jeton', self.contexte())

    def test_dossiers_roles_utf7_et_uidvalidity(self):
        s = self.serveur()
        ds = {d.nom: d for d in self.connecteur(s).dossiers(self.contexte())}
        self.assertEqual(ds['INBOX'].role, 'reception')
        self.assertEqual(ds['Envoyés'].role, 'envoyes')        # nom en littéral, UTF-7 modifié décodé
        self.assertEqual(ds['Envoyés'].uidvalidity, 11)
        self.assertEqual(ds['Corbeille'].role, 'corbeille')
        self.assertEqual(ds['Archive'].role, 'archive')
        self.assertEqual(im.mutf7_encoder('Envoyés & reçus'), 'Envoy&AOk-s &- re&AOc-us')
        self.assertEqual(im.mutf7_decoder(im.mutf7_encoder('Été/日本')), 'Été/日本')

    def test_releve_complete_conforme(self):
        s = self.serveur()
        ms = self.connecteur(s).relever('INBOX', 0, self.contexte())
        self.assertEqual([m.uid for m in ms], [1, 2, 3])
        self.assertTrue(all(m.verifier() == [] for m in ms))
        self.assertEqual(ms[0].objet, 'Facture décembre')
        self.assertEqual([m.lu for m in ms], [False, True, False])
        self.assertEqual([m.drapeau for m in ms], [False, False, True])

    def test_lecture_ne_marque_pas_lu(self):
        s = self.serveur()
        self.connecteur(s).relever('INBOX', 0, self.contexte())
        self.assertNotIn('\\Seen', s.boites['INBOX'].messages[1][0])
        v = s.verbes()
        self.assertIn('EXAMINE', v)
        self.assertNotIn('SELECT', v)
        self.assertNotIn('UID STORE', v)
        self.assertTrue(all('BODY.PEEK' in l for l in s.commandes if 'UID FETCH' in l.upper()))

    def test_reprise_par_uid(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        self.assertEqual([m.uid for m in c.relever('INBOX', 1, ctx)], [2, 3])
        self.assertEqual(c.relever('INBOX', 3, ctx), [])          # `4:*` rend le n° 3 : filtré
        s.boites['INBOX'].ajouter(message(4))
        self.assertEqual([m.uid for m in c.relever('INBOX', 3, ctx)], [4])
        self.assertEqual(c.derniere_uidvalidity['INBOX'], 7)

    def test_reprise_apres_coupure(self):
        s = self.serveur(coupure_au_fetch=1)
        c, ctx = self.connecteur(s), self.contexte()
        with self.assertRaises(ServeurIndisponible):
            c.relever('INBOX', 0, ctx)                             # rien de rendu : le service garde son UID
        self.assertEqual([m.uid for m in c.relever('INBOX', 0, ctx)], [1, 2, 3])

    def test_uidvalidity_changee(self):
        s = self.serveur()
        with self.assertRaises(im.UidvaliditeChangee) as e:
            self.connecteur(s).relever('INBOX', 2, self.contexte(uidvalidity_attendue={'INBOX': 6}))
        self.assertEqual((e.exception.attendue, e.exception.trouvee), (6, 7))
        self.assertNotIn('UID FETCH', s.verbes())
        self.assertEqual(len(self.connecteur(s).relever('INBOX', 0, self.contexte(uidvalidity_attendue=7))), 3)

    def test_borne_500_et_flags_apres_litteral(self):
        s = self.serveur(peupler=False, flags_apres_litteral={2})
        for n in range(1, 521):
            s.boites['INBOX'].ajouter(message(n), ['\\Seen'] if n == 2 else [])
        ms = self.connecteur(s).relever('INBOX', 0, self.contexte())
        self.assertEqual(len(ms), 500)
        self.assertEqual((ms[0].uid, ms[-1].uid), (1, 500))
        self.assertTrue(ms[1].lu)

    def test_gros_message_lu_en_partie_le_dit(self):
        from tests.imap.test_mime import AVEC_PJ
        s = self.serveur(peupler=False)
        s.boites['INBOX'].ajouter(AVEC_PJ)
        s.boites['INBOX'].ajouter(message(2))
        with mock.patch.object(im, 'OCTETS_LUS_MAX', 400):
            ms = self.connecteur(s).relever('INBOX', 0, self.contexte())
        self.assertIn('[message lu en partie (400 octets sur %d)' % len(AVEC_PJ), ms[0].texte)
        self.assertLess(len(ms[0].pieces_jointes), 3)
        self.assertNotIn('lu en partie', ms[1].texte)
        self.assertTrue(all(m.verifier() == [] for m in ms))

    def test_message_malforme_et_html_dans_la_releve(self):
        s = self.serveur(peupler=False)
        s.boites['INBOX'].ajouter(message(1))
        s.boites['INBOX'].ajouter(MALFORME)
        s.boites['INBOX'].ajouter(b'\x00\xff' * 50)
        s.boites['INBOX'].ajouter(HTML_PIEGE)
        ms = self.connecteur(s).relever('INBOX', 0, self.contexte())
        self.assertEqual([m.uid for m in ms], [1, 2, 3, 4])        # aucun UID perdu
        self.assertTrue(all(m.verifier() == [] for m in ms))
        self.assertNotIn('exfiltration', ms[3].texte)

    # --- transport ------------------------------------------------------------------------------------------
    def test_refus_sans_tls(self):
        with self.assertRaises(ErreurConnecteur):
            im.ImapSmtp(im.Reglage(hote=HOTE, port=143, identifiant='x', tls='aucun'))
        s = self.serveur(mode='clair')                               # serveur sans STARTTLS
        with self.assertRaises(ServeurIndisponible):
            self.connecteur(s, tls='starttls').relever('INBOX', 0, self.contexte())
        self.assertNotIn('LOGIN', s.verbes())

    def test_certificat_inconnu_refuse(self):
        s = self.serveur(cert=self.cert_inconnu, cle=self.cle_inconnue)
        with self.assertRaises(im.CertificatRefuse):
            self.connecteur(s).relever('INBOX', 0, self.contexte())
        with self.assertRaises(im.CertificatRefuse):   # autorités du système : refusé aussi
            im.ImapSmtp(im.Reglage(hote=HOTE, port=s.port, identifiant='x', delai_s=5)).dossiers(self.contexte())
        self.assertNotIn('LOGIN', s.verbes())

    def test_nom_d_hote_verifie_meme_epingle(self):
        s = self.serveur(cert=self.cert_mauvais_nom, cle=self.cle_mauvais_nom)
        with self.assertRaises(im.CertificatRefuse):
            self.connecteur(s, fichier_ca=self.cert_mauvais_nom).dossiers(self.contexte())

    def test_starttls_et_prereglage_bridge(self):
        with self.assertRaises(ErreurConnecteur):          # sans certificat épinglé : refus, pas de repli
            im.ImapSmtp(im.reglage_depuis_prereglage('proton_bridge', identifiant='x'))
        s = self.serveur(mode='starttls')
        r = im.reglage_depuis_prereglage('proton_bridge', identifiant=fx.IDENTIFIANT, port=s.port,
                                         fichier_ca=self.cert, delai_s=5)
        self.assertEqual((r.hote, r.tls), ('127.0.0.1', 'starttls'))
        self.assertEqual(len(im.ImapSmtp(r).relever('INBOX', 0, self.contexte())), 3)
        self.assertLess(s.verbes().index('STARTTLS'), s.verbes().index('LOGIN'))
        source = open(im.__file__, encoding='utf-8').read()
        self.assertNotIn('CERT_NONE', source)
        self.assertNotIn('check_hostname = False', source)
        self.assertNotIn('_create_unverified_context', source)

    def test_hote_hors_liste_aucune_connexion(self):
        s = self.serveur()
        with self.assertRaises(HoteInterdit):
            self.connecteur(s).relever('INBOX', 0, self.contexte(hotes=('autre.example',)))
        time.sleep(0.1)
        self.assertEqual(s.connexions, 0)

    def test_delai_depasse(self):
        s = self.serveur(muet=True, peupler=False)
        c = im.ImapSmtp(im.Reglage(hote=HOTE, port=s.port, identifiant='x', fichier_ca=self.cert, delai_s=0.5))
        debut = time.monotonic()
        with self.assertRaises(ServeurIndisponible):
            c.dossiers(self.contexte())
        self.assertLess(time.monotonic() - debut, 4)

    # --- secret ---------------------------------------------------------------------------------------------
    def test_mot_de_passe_absent_des_journaux(self):
        s = self.serveur()
        c = self.connecteur(s)
        vus = []
        fermer = im.ImapSmtp._fermer

        def espion(moi, conn):
            vus.append(repr(getattr(conn, '_cmd_log', '')))
            return fermer(moi, conn)
        sortie, enregistrements = io.StringIO(), []
        capteur = logging.Handler()
        capteur.emit = lambda rec: enregistrements.append(rec.getMessage())
        logging.getLogger().addHandler(capteur)
        try:
            with mock.patch.object(im.ImapSmtp, '_fermer', espion), contextlib.redirect_stderr(sortie), \
                    contextlib.redirect_stdout(sortie):
                c.relever('INBOX', 0, self.contexte())
                with self.assertRaises(AuthentificationRefusee) as e:
                    c.dossiers(self.contexte(mdp='Faux-' + fx.MOT_DE_PASSE))
        finally:
            logging.getLogger().removeHandler(capteur)
        self.assertTrue(e.exception.__suppress_context__)
        self.assertIsNone(e.exception.__cause__)
        traces = [repr(self.journal), sortie.getvalue(), repr(enregistrements), repr(c), repr(vars(c)),
                  repr(c.reglage), str(e.exception), repr(vus)]
        self.assertTrue(vus)
        for t in traces:
            self.assertNotIn(fx.MOT_DE_PASSE, t)
        self.assertNotIn(fx.IDENTIFIANT, repr(self.journal))

    def test_secret_absent_ou_login_desactive(self):
        s = self.serveur()
        with self.assertRaises(AuthentificationRefusee):
            self.connecteur(s).dossiers(self.contexte(mdp=None))
        s2 = self.serveur(login_desactive=True)
        with self.assertRaises(AuthentificationRefusee):
            self.connecteur(s2).dossiers(self.contexte())
        self.assertNotIn('LOGIN', s2.verbes())

    # --- opérations -----------------------------------------------------------------------------------------
    def op(self, action, uid=1, dossier='INBOX', **parametres):
        return {'action': action, 'parametres': parametres, 'dossier': dossier, 'uid': uid, 'uidvalidity': 7,
                'message_id': '<m%d@exemple.invalid>' % uid}

    def test_marquer_et_drapeau(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        c.appliquer(self.op('marquer_lu'), ctx)
        c.appliquer(self.op('drapeau'), ctx)
        self.assertEqual(s.boites['INBOX'].messages[1][0], {'\\Seen', '\\Flagged'})
        c.appliquer(self.op('marquer_non_lu'), ctx)
        c.appliquer(self.op('retirer_drapeau'), ctx)
        self.assertEqual(s.boites['INBOX'].messages[1][0], set())

    def test_etiqueter_si_le_serveur_le_permet(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        c.appliquer(self.op('etiqueter', etiquette='Factures'), ctx)
        self.assertIn('Factures', s.boites['INBOX'].messages[1][0])
        with self.assertRaises(ActionRefusee):
            c.appliquer(self.op('etiqueter', etiquette='Été'), ctx)
        s2 = self.serveur(mots_cles=False)
        with self.assertRaises(ActionRefusee):
            self.connecteur(s2).appliquer(self.op('etiqueter', etiquette='Factures'), ctx)

    def test_deplacer_archiver_sans_purge(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        place = c.appliquer({'action': 'deplacer', 'parametres': {'dossier': 'Factures'}, 'dossier': 'INBOX', 'uid': 1,
                             'uidvalidity': 7, 'message_id': '<m1@exemple.invalid>'}, ctx)
        self.assertEqual(place, {'dossier': 'Factures', 'uid': None, 'uidvalidity': None})   # sans UIDPLUS
        c.appliquer(self.op('archiver', uid=2), ctx)
        self.assertEqual(sorted(s.boites['INBOX'].messages), [3])
        self.assertEqual(len(s.boites['Factures'].messages), 1)
        self.assertEqual(len(s.boites['Archive'].messages), 1)
        with self.assertRaises(ActionRefusee):
            c.appliquer({'action': 'deplacer', 'parametres': {'dossier': 'Inexistant'}, 'dossier': 'INBOX',
                         'uid': 3}, ctx)
        s2 = self.serveur(move=False)
        with self.assertRaises(ActionRefusee):
            self.connecteur(s2).appliquer(self.op('archiver'), ctx)
        for srv in (s, s2):
            for interdit in ('EXPUNGE', 'CLOSE', 'UID COPY', 'CREATE', 'DELETE'):
                self.assertNotIn(interdit, srv.verbes())

    def test_corbeille_sur_jeton_sans_suppression(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        m = c.relever('INBOX', 0, ctx)[0]
        with self.assertRaises(ActionRefusee):
            c.corbeille(m, '', ctx)
        preuve = c.corbeille(m, 'jeton-consomme-par-le-service', self.contexte(uidvalidity_attendue={'INBOX': 7}))
        self.assertEqual(preuve['dossier_cible'], 'Corbeille')
        self.assertEqual(len(s.boites['Corbeille'].messages), 1)
        self.assertNotIn('EXPUNGE', s.verbes())

    def test_operations_refusees_et_conflits(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        for action in ('envoyer', 'supprimer', 'transferer', 'preparer_brouillon', 'corbeille'):
            with self.assertRaises(ActionRefusee):
                c.appliquer(self.op(action), ctx)
        with self.assertRaises(ActionRefusee):                       # emplacement IMAP absent
            c.appliquer({'action': 'marquer_lu', 'message_id': 'm1'}, ctx)
        with self.assertRaises(im.UidvaliditeChangee):
            c.appliquer(dict(self.op('marquer_lu'), uidvalidity=99), ctx)
        with self.assertRaises(ErreurConnecteur):                    # message déjà parti
            c.appliquer(self.op('marquer_lu', uid=42), ctx)
        self.assertNotIn('UID STORE', s.verbes())


    # --- emplacement rendu, désarchivage, message sans Message-ID, UID inconnu ----------
    def test_copyuid_rend_le_nouvel_emplacement_et_desarchiver_ramene(self):
        s = self.serveur(copyuid=True)
        c, ctx = self.connecteur(s), self.contexte()
        place = c.appliquer(self.op('archiver', uid=2), ctx)
        self.assertEqual(place, {'dossier': 'Archive', 'uid': 1, 'uidvalidity': 12})
        retour = c.appliquer({'action': 'desarchiver', 'parametres': {'dossier': 'INBOX'}, 'dossier': 'Archive',
                              'uid': 1, 'uidvalidity': 12, 'message_id': '<m2@exemple.invalid>'}, ctx)
        self.assertEqual(retour['dossier'], 'INBOX')
        self.assertEqual(retour['uid'], 4)                           # nouvel UID dans INBOX (4 = prochain)
        self.assertEqual(sorted(s.boites['INBOX'].messages), [1, 3, 4])
        self.assertEqual(s.boites['Archive'].messages, {})
        self.assertIsNone(c.appliquer(self.op('marquer_lu', uid=4), ctx))   # marquer ne rend pas d'emplacement

    def test_sans_message_id_ni_uidplus_refus_avant_le_geste(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        with self.assertRaises(ActionRefusee):
            c.appliquer(dict(self.op('deplacer', dossier='INBOX', uid=1), parametres={'dossier': 'Factures'},
                             message_id=None), ctx)
        self.assertNotIn('UID MOVE', s.verbes())
        self.assertEqual(sorted(s.boites['INBOX'].messages), [1, 2, 3])
        s2 = self.serveur(copyuid=True)                              # avec UIDPLUS : permis, l'UID revient
        place = self.connecteur(s2).appliquer(dict(self.op('deplacer', uid=1), parametres={'dossier': 'Factures'},
                                                   message_id=None), ctx)
        self.assertEqual(place['uid'], 1)

    def test_uid_inconnu_est_un_conflit_pas_un_refus(self):
        s = self.serveur()
        c, ctx = self.connecteur(s), self.contexte()
        with self.assertRaises(ErreurConnecteur) as e:
            c.appliquer(dict(self.op('marquer_lu'), uid=None), ctx)
        self.assertNotIsInstance(e.exception, ActionRefusee)
        self.assertEqual(s.connexions, 0)                            # refus avant toute connexion

if __name__ == '__main__':
    unittest.main()
