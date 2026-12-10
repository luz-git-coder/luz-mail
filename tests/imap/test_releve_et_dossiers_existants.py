# SPDX-License-Identifier: MIT
"""Relève sur une base d'avant, dossier des suggestions déjà présent, clic unique, plafond de passe.
Contre le FAUX serveur de `tests/imap/` seulement (127.0.0.1, TLS réel, certificat jetable, mot de passe fictif).
Contrats : `contrats/connecteur-boite.md` (R5 étendu ; « Dossier qui existait avant ») et `contrats/http-routes.md`."""
from __future__ import annotations

import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mail import services as services_mod
from mail.connecteurs import imap_smtp
from mail.lancer import assembler
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message

HOTE = '127.0.0.1'
TOUS = '[Gmail]/Tous les messages'
IMPORTANT = '[Gmail]/Important'
NOM = 'Suggestions de suppression'


def suppressions(s):
    return [c for c in s.commandes
            if re.search(r'^\S+ (UID )?(EXPUNGE|CLOSE|DELETE|RENAME)\b', c, re.I) or re.search(r'STORE\b.*\\Deleted', c, re.I)]


class Banc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_cert = fx.DossierTemporaire()
        cls.cert, cls.cle = fx.fabriquer_certificat(cls.tmp_cert.chemin, 'serveur')

    @classmethod
    def tearDownClass(cls):
        cls.tmp_cert.retirer()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a_fermer = []

    def tearDown(self):
        for f in reversed(self.a_fermer):
            try:
                f()
            except Exception:  # noqa: BLE001
                pass
        self.tmp.cleanup()

    def services(self, s, sous='donnees', releve=False):
        desc = {'id': 'essai', 'nom_affiche': 'Essai', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': s.port,
                'identifiant': fx.IDENTIFIANT, 'tls': 'implicite', 'fichier_ca': self.cert, 'delai_s': 5}
        serveur, svc = assembler(Path(self.tmp.name, sous), boites_imap=[desc],
                                 secrets={'essai': lambda: fx.MOT_DE_PASSE})
        self.a_fermer += [serveur.server_close, svc.fermer]
        if releve:
            svc.releve({})
        return svc

    @staticmethod
    def places(svc):
        return {v['_message_id']: (v['dossier'], v['archive']) for v in svc._vues()}


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestBaseDAvant(Banc):
    """Base écrite par l'ANCIEN rangement (4e4c966d : le dernier dossier vu l'emporte, aucune nature ; lu dans
    `git show 4e4c966d:…/services.py` l.740-756), reproduit en forçant `_peut_prendre` à vrai et toute nature à
    `reel`, puis la colonne `nature` retirée comme dans `test_g1_base_d_avant…` ; ensuite le code neuf, deux fois."""

    def faux_gmail(self, tous_d_abord):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, copyuid=True)
        self.a_fermer.append(s.arreter)
        b = {'INBOX': s.boites['INBOX'],
             '[Gmail]': fx.Boite(uidvalidity=2, attributs=['\\HasChildren', '\\Noselect']),
             TOUS: fx.Boite(uidvalidity=11, attributs=['\\All', '\\HasNoChildren']),
             IMPORTANT: fx.Boite(uidvalidity=9, attributs=['\\Important', '\\HasNoChildren']),
             'Factures': fx.Boite(uidvalidity=21, attributs=['\\HasNoChildren'])}
        for n, ou in ((1, ('INBOX', TOUS, IMPORTANT)), (2, (TOUS,)), (4, ('Factures', TOUS)),
                      (5, ('INBOX', 'Factures', TOUS)), (6, (TOUS, IMPORTANT))):
            for d in ou:
                b[d].ajouter(message(n))
        ordre = ([ 'Factures', TOUS, IMPORTANT, '[Gmail]', 'INBOX'] if tous_d_abord
                 else ['INBOX', '[Gmail]', TOUS, IMPORTANT, 'Factures'])
        s.boites = {n: b[n] for n in ordre}
        return s

    ATTENDU = {'<m1@exemple.invalid>': ('INBOX', False), '<m2@exemple.invalid>': (TOUS, True),
               '<m4@exemple.invalid>': ('Factures', False), '<m5@exemple.invalid>': ('INBOX', False),
               '<m6@exemple.invalid>': (TOUS, True)}

    def base_d_avant(self, s, sous):
        svc = self.services(s, sous)
        with mock.patch.object(services_mod.Services, '_peut_prendre', lambda *a, **k: True), \
                mock.patch.object(imap_smtp, '_nature', lambda *a, **k: 'reel'):
            svc.releve({})
        chemin = svc.chemin_base
        svc.fermer()
        cx = sqlite3.connect(chemin)
        ddl = cx.execute("SELECT sql FROM sqlite_master WHERE name = 'dossier'").fetchone()[0]
        ddl_avant = re.sub(r",\s*nature\s+TEXT CHECK \(nature IS NULL OR nature IN \('reel','tout','virtuel'\)\)", '',
                           ddl)
        # La base d'avant n'a pas non plus la colonne `role_annonce`
        ddl_avant = re.sub(r"\s*role_annonce\s+INTEGER NOT NULL DEFAULT 0,", '', ddl_avant)
        ddl_avant = re.sub(r"\s*identite_verifiee\s+INTEGER NOT NULL DEFAULT 0,", '', ddl_avant)
        self.assertNotEqual(ddl, ddl_avant)
        cx.executescript('PRAGMA foreign_keys = OFF; ALTER TABLE dossier RENAME TO dossier_x; %s; '
                         'INSERT INTO dossier SELECT boite_id, nom, role, uidvalidity, dernier_uid FROM dossier_x; '
                         'DROP TABLE dossier_x;' % ddl_avant)
        cx.execute('UPDATE message SET archive = 0')
        cx.commit()
        virtuels = cx.execute('SELECT count(*) FROM message WHERE dossier = ?', (IMPORTANT,)).fetchone()[0]
        total = cx.execute('SELECT count(*) FROM message').fetchone()[0]
        cx.close()
        return virtuels, total

    def test_aucun_message_reste_dans_un_virtuel_deux_ordres(self):
        for tous_d_abord in (False, True):
            with self.subTest(tous_d_abord=tous_d_abord):
                s = self.faux_gmail(tous_d_abord)
                sous = 'd%d' % tous_d_abord
                virtuels, total = self.base_d_avant(s, sous)
                self.assertGreaterEqual(virtuels, 1)          # la base d'avant a bien un message sous « Important »
                self.assertEqual(total, 5)
                svc = self.services(s, sous)
                r = svc.releve({})
                self.assertEqual((r['nouveaux'], r['erreurs']), (0, []))
                self.assertEqual(self.places(svc), self.ATTENDU)
                self.assertEqual(svc.cx.execute('SELECT count(*) FROM message').fetchone()[0], 5)
                self.assertEqual(svc.cx.execute('SELECT count(*) FROM message WHERE dossier = ?',
                                                (IMPORTANT,)).fetchone()[0], 0)
                r2 = svc.releve({})
                self.assertEqual((r2['nouveaux'], r2['erreurs']), (0, []))
                self.assertEqual(self.places(svc), self.ATTENDU)
                self.assertEqual(suppressions(s), [])

    def test_premiere_releve_interrompue_r5_refaite_ensuite(self):
        # 1re relève neuve interrompue (identifiants refusés sur INBOX, listée d'abord) : rien ne doit marquer
        # « relu » un dossier qui ne l'a pas été ; la relève suivante fait R5 en entier.
        from mail.connecteur import AuthentificationRefusee
        s = self.faux_gmail(False)
        virtuels, _total = self.base_d_avant(s, 'interrompue')
        self.assertGreaterEqual(virtuels, 1)
        svc = self.services(s, 'interrompue')
        orig = services_mod.Services._relever_dossier

        def coupe(this, ident, connecteur, d, *a, **k):
            if d.nom == 'INBOX':
                raise AuthentificationRefusee('coupure simulée')
            return orig(this, ident, connecteur, d, *a, **k)
        with mock.patch.object(services_mod.Services, '_relever_dossier', coupe):
            svc.releve({})
        r = svc.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs']), (0, []))
        self.assertEqual(self.places(svc), self.ATTENDU)
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM message WHERE dossier = ?', (IMPORTANT,)).fetchone()[0], 0)
        self.assertEqual(suppressions(s), [])


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestDossierDesSuggestions(Banc):
    def serveur(self, existant=False, n=2):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, copyuid=True)
        self.a_fermer.append(s.arreter)
        for i in range(1, n + 1):
            s.boites['INBOX'].ajouter(message(i))
        if existant:
            s.boites[NOM] = fx.Boite(uidvalidity=40, attributs=['\\HasNoChildren'])
            s.boites[NOM].ajouter(message(90))          # rangé là par l'utilisateur lui-même
        return s

    @staticmethod
    def ident(svc, n):
        return next(v['id'] for v in svc._vues() if v['_message_id'] == '<m%d@exemple.invalid>' % n)

    @staticmethod
    def gestes(s, depuis=0):
        return [c.split(' ', 1)[1] for c in s.commandes[depuis:] if re.search(r' (UID (MOVE|COPY)|CREATE) ', c)]

    def trace(self, svc):
        l = svc.cx.execute("SELECT origine FROM dossier_suggestions WHERE boite_id = 'essai'").fetchone()
        return l[0] if l else None

    def test_preexistant_avertit_refuse_puis_adopte_sur_confirmation(self):
        s = self.serveur(existant=True)
        svc = self.services(s, releve=True)
        a = svc.groupe_apercu({'messages': [self.ident(svc, 1)], 'action': 'suggerer_suppression'})
        self.assertEqual((a.get('avertissement'), a.get('boites_a_confirmer')), ('dossier_suggestions_preexistant',
                                                                                   ['essai']))
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual([e['motif'] for e in r['echecs']], ['dossier_suggestions_preexistant'])
        self.assertEqual((self.gestes(s), self.trace(svc)), ([], None))
        a = svc.groupe_apercu({'messages': [self.ident(svc, 1)], 'action': 'suggerer_suppression'})
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte'],
                               'adopter_dossier_suggestions': True}, id=a['passe'])
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual((self.gestes(s), self.trace(svc)), (['UID MOVE 1 "%s"' % NOM], 'adopte'))
        a = svc.groupe_apercu({'messages': [self.ident(svc, 2)], 'action': 'suggerer_suppression'})
        self.assertNotIn('avertissement', a)                                 # une seule confirmation par boîte
        self.assertEqual(svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']},
                                           id=a['passe'])['appliquees'], 1)
        self.assertEqual(suppressions(s), [])

    def test_cree_par_luz_mail_trace_cree_sans_avertissement(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        a = svc.groupe_apercu({'messages': [self.ident(svc, 1)], 'action': 'suggerer_suppression'})
        self.assertNotIn('avertissement', a)
        svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual(self.trace(svc), 'cree')
        self.assertEqual(self.gestes(s), ['CREATE "%s"' % NOM, 'UID MOVE 1 "%s"' % NOM])
        self.assertEqual(suppressions(s), [])

    def test_dossier_apparu_apres_la_releve_refuse_au_geste(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        s.boites[NOM] = fx.Boite(uidvalidity=40, attributs=['\\HasNoChildren'])     # créé ailleurs depuis
        a = svc.groupe_apercu({'messages': [self.ident(svc, 1)], 'action': 'suggerer_suppression'})
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual([e['motif'] for e in r['echecs']], ['dossier_suggestions_preexistant'])
        self.assertEqual((self.gestes(s), self.trace(svc)), ([], None))
        self.assertEqual(suppressions(s), [])

    def test_remettre_en_place_sans_trace_refuse_jamais_en_reception(self):
        s = self.serveur(existant=True)
        svc = self.services(s, releve=True)
        a = svc.groupe_apercu({'messages': [self.ident(svc, 90)], 'action': 'remettre_en_place'})
        self.assertEqual((a['operations'], a['passe']), ([], None))
        self.assertEqual(a['ecartes'], [{'message_id': self.ident(svc, 90), 'motif': 'sans_trace_de_suggestion'}])
        self.assertEqual(self.gestes(s), [])
        self.assertEqual(len(s.boites[NOM].messages), 1)
        self.assertEqual(suppressions(s), [])

    def test_plafond_de_30_operations_par_passe_imap(self):
        s = self.serveur(n=31)
        svc = self.services(s, releve=True)
        ids = [self.ident(svc, i) for i in range(1, 32)]
        a = svc.groupe_apercu({'messages': ids, 'action': 'marquer_lu'})
        self.assertEqual(len(a['operations']), 31)
        with self.assertRaises(services_mod.ErreurHTTP) as e:
            svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual(e.exception.code if hasattr(e.exception, 'code') else None, 'passe_trop_grande')
        self.assertFalse(any(' UID STORE ' in c for c in s.commandes))           # rien n'est appliqué
        a = svc.groupe_apercu({'messages': ids, 'action': 'marquer_lu'})
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte'], 'decochees': [31]}, id=a['passe'])
        self.assertEqual((r['appliquees'], r['decochees']), (30, 1))
        self.assertEqual(suppressions(s), [])


if __name__ == '__main__':
    unittest.main()
