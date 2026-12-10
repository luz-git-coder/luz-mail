# SPDX-License-Identifier: MIT
"""Connecteur IMAP branché dans les services, contre le FAUX serveur de `tests/imap/` seulement
(127.0.0.1, TLS réel, certificat jetable, mot de passe fictif). Aucune connexion extérieure, aucun vrai compte.
Sans `openssl`, ces tests sont SAUTÉS (un saut se compte ⚪, jamais réussi)."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from mail.lancer import assembler, boite_imap
from tests.integration.lanceur_essai import VARIABLE_MDP_ESSAI, secrets_d_essai
from socle.http_local import ID
from tests.imap import faux_imap as fx
from tests.lanceur.test_serveur import RACINE, requete
from tests import session_http
from tests.session_http import ECRITURE
from tests.imap.test_imap import message

HOTE = '127.0.0.1'
RE_ID = re.compile(ID + r'\Z')
SANS_ID = (b'From: sans-id@exemple.invalid\r\nTo: moi@exemple.invalid\r\nSubject: Sans identifiant\r\n'
           b'Date: Mon, 07 Dec 2026 11:00:00 +0100\r\n\r\ncorps sans Message-ID\r\n')


def regle(nom, *actions, objet='Fictif'):
    return {'format': 1, 'nom': nom, 'si': {'champ': 'objet', 'op': 'contient', 'valeur': objet},
            'alors': list(actions)}


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestImapServices(unittest.TestCase):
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
            f()
        self.tmp.cleanup()

    def faux(self, **options):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, **options)
        self.a_fermer.append(s.arreter)
        for n in (1, 2, 3):
            s.boites['INBOX'].ajouter(message(n))
        s.boites['Factures'] = fx.Boite(uidvalidity=14)
        s.boites['Archive'] = fx.Boite(uidvalidity=12, attributs=['\\Archive'])
        return s

    def services(self, s, mdp=fx.MOT_DE_PASSE, sous='donnees'):
        desc = {'id': 'essai', 'nom_affiche': 'Essai', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': s.port,
                'identifiant': fx.IDENTIFIANT, 'tls': 'implicite', 'fichier_ca': self.cert, 'delai_s': 5}
        serveur, svc = assembler(Path(self.tmp.name, sous), boites_imap=[desc], secrets={'essai': lambda: mdp})
        self.a_fermer += [serveur.server_close, svc.fermer]
        return svc

    def plan_applique(self, svc, *definitions):
        plan = svc.tri_apercu({'definitions': list(definitions)})
        bilan = svc.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        return plan, bilan

    def annuler(self, svc, passe):
        a = svc.tri_apercu_annulation({}, id=passe)
        return svc.tri_annuler({'jeton': a['jeton']}, id=passe)

    # --- relève ---------------------------------------------------------------------------------------------
    def test_releve_reprise_sans_doublon(self):
        s = self.faux()
        svc = self.services(s)
        r = svc.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs']), (3, []))
        self.assertEqual(svc.releve({})['nouveaux'], 0)
        s.boites['INBOX'].ajouter(message(4))
        self.assertEqual(svc.releve({})['nouveaux'], 1)
        fetch = [c for c in s.commandes if 'UID SEARCH UID' in c.upper() and ':*' in c]
        self.assertTrue(any('4:*' in c for c in fetch), fetch)          # reprise depuis le dernier UID connu
        self.assertEqual(svc.etat({})['messages'], 4)
        self.assertEqual(svc.boites({})['boites'][0]['connecteur'], 'imap_smtp')

    def test_uidvalidity_changee_rien_perdu_rien_double(self):
        s = self.faux()
        svc = self.services(s)
        svc.releve({})
        anciens = {v['_message_id']: v['id'] for v in svc._vues()}
        neuve = fx.Boite(uidvalidity=99)                                # serveur reconstruit : UID renumérotés
        for n in (3, 1, 5, 2):                                          # m5 est nouveau et prend l'UID 3
            neuve.ajouter(message(n))
        s.boites['INBOX'] = neuve
        r = svc.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs']), (1, []))
        vues = {v['_message_id']: v for v in svc._vues()}
        self.assertEqual(len(vues), 4)
        for mid, ident in anciens.items():
            self.assertEqual(vues[mid]['id'], ident)                    # id stable
        self.assertEqual(vues['<m1@exemple.invalid>']['_uid'], 2)       # nouvelle place
        self.assertNotEqual(vues['<m5@exemple.invalid>']['id'], 'essai:INBOX:3')   # place déjà prise : id haché
        self.assertTrue(all(RE_ID.match(v['id']) for v in vues.values()))
        self.assertEqual(svc.cx.execute("SELECT uidvalidity FROM dossier WHERE nom = 'INBOX'").fetchone()[0], 99)

    def test_identifiant_sur_pour_un_dossier_accentue_ou_avec_espace(self):
        s = self.faux()
        s.boites['Envoy&AOk-s'] = fx.Boite(uidvalidity=11, attributs=['\\Sent'])
        s.boites['Envoy&AOk-s'].ajouter(message(7))
        s.boites['Mes factures'] = fx.Boite(uidvalidity=15)
        s.boites['Mes factures'].ajouter(message(8))
        svc = self.services(s)
        svc.releve({})
        ids = [v['id'] for v in svc._vues()]
        self.assertEqual(len(ids), 5)
        self.assertTrue(all(RE_ID.match(i) for i in ids), ids)
        for i in ids:
            self.assertEqual(svc.message({}, id=i)['id'], i)

    def test_authentification_refusee_boite_en_erreur_sans_secret(self):
        s = self.faux()
        svc = self.services(s, mdp='MauvaisMdp-Fictif-9Zx')
        r = svc.releve({})
        # L'erreur porte aussi `motif` et `detail` ; on compare les deux champs d'avant
        self.assertEqual([{k: e[k] for k in ('boite', 'erreur')} for e in r['erreurs']],
                         [{'boite': 'essai', 'erreur': 'AuthentificationRefusee'}])
        self.assertEqual(r['erreurs'][0]['motif'], 'authentification_refusee')
        b = svc.boites({})['boites'][0]
        self.assertEqual((b['etat'], b['motif']), ('erreur', 'authentification_refusee'))
        svc.fermer()
        for f in Path(self.tmp.name).rglob('*'):
            if f.is_file():
                octets = f.read_bytes()
                self.assertNotIn(b'MauvaisMdp', octets, str(f))
                self.assertNotIn(fx.MOT_DE_PASSE.encode(), octets, str(f))

    # --- application et annulation par emplacement -------------------------------------------------------------
    def test_appliquer_puis_annuler_avec_copyuid(self):
        s = self.faux(copyuid=True)
        svc = self.services(s)
        svc.releve({})
        plan, bilan = self.plan_applique(svc, regle('Lire et ranger', {'action': 'marquer_lu'},
                                                    {'action': 'deplacer', 'dossier': 'Factures'}))
        self.assertEqual((bilan['appliquees'], bilan['conflits'], bilan['echecs']), (6, [], []))
        self.assertEqual(s.boites['INBOX'].messages, {})
        self.assertEqual(len(s.boites['Factures'].messages), 3)
        self.assertTrue(all('\\Seen' in d for d, _o in s.boites['Factures'].messages.values()))
        places = sorted((v['dossier'], v['_uid']) for v in svc._vues())
        self.assertEqual(places, [('Factures', 1), ('Factures', 2), ('Factures', 3)])   # UID rendu par COPYUID
        self.assertEqual(svc.releve({})['nouveaux'], 0)
        r = self.annuler(svc, plan['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (6, []))
        self.assertEqual(len(s.boites['INBOX'].messages), 3)
        self.assertTrue(all('\\Seen' not in d for d, _o in s.boites['INBOX'].messages.values()))
        self.assertEqual(svc.releve({})['nouveaux'], 0)
        self.assertEqual(svc.etat({})['messages'], 3)
        for interdit in ('EXPUNGE', 'CLOSE', 'UID COPY', 'CREATE', 'DELETE'):
            self.assertNotIn(interdit, s.verbes())

    def test_archiver_imap_deplace_et_desarchiver_ramene(self):
        s = self.faux(copyuid=True)
        svc = self.services(s)
        svc.releve({})
        plan, bilan = self.plan_applique(svc, regle('Archiver', {'action': 'archiver'}, objet='Fictif 2'))
        self.assertEqual(bilan['appliquees'], 1)
        self.assertEqual(len(s.boites['Archive'].messages), 1)
        v = [v for v in svc._vues() if v['archive']][0]
        self.assertEqual(v['dossier'], 'Archive')
        r = self.annuler(svc, plan['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (1, []))
        self.assertEqual(s.boites['Archive'].messages, {})
        self.assertEqual(len(s.boites['INBOX'].messages), 3)
        self.assertEqual(svc._vue(v['id'])['dossier'], 'INBOX')

    def test_sans_copyuid_uid_inconnu_puis_retrouve_par_message_id(self):
        s = self.faux()
        svc = self.services(s)
        svc.releve({})
        _plan, bilan = self.plan_applique(svc, regle('Ranger', {'action': 'deplacer', 'dossier': 'Factures'}))
        self.assertEqual(bilan['appliquees'], 3)
        self.assertTrue(all(v['_uid'] < 0 for v in svc._vues()))       # place inconnue jusqu'à la relève
        self.assertEqual(svc.releve({})['nouveaux'], 0)
        self.assertTrue(all(v['_uid'] > 0 and v['dossier'] == 'Factures' for v in svc._vues()))
        self.assertEqual(svc.etat({})['messages'], 3)

    def test_message_sans_message_id_refuse_sans_uidplus_et_jamais_double(self):
        s = self.faux()
        s.boites['INBOX'].ajouter(SANS_ID)
        svc = self.services(s)
        svc.releve({})
        _plan, bilan = self.plan_applique(svc, regle('Ranger', {'action': 'deplacer', 'dossier': 'Factures'},
                                                     objet='Sans identifiant'))
        self.assertEqual((bilan['appliquees'], len(bilan['echecs'])), (0, 1))
        self.assertEqual(bilan['echecs'][0]['motif'], 'action_refusee')
        self.assertNotIn('UID MOVE', s.verbes())
        self.assertEqual(svc.releve({})['nouveaux'], 0)
        self.assertEqual(svc.etat({})['messages'], 4)

    def test_coupure_du_serveur_rattrapee_passe_annulable(self):
        s = self.faux()
        svc = self.services(s)
        svc.releve({})
        s.arreter()                                                     # serveur coupé entre aperçu et application
        plan = svc.tri_apercu({'definitions': [regle('Lire', {'action': 'marquer_lu'}, {'action': 'etiqueter',
                                                                                      'etiquette': 'Lu'})]})
        bilan = svc.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        self.assertEqual(len(bilan['conflits']), 3)                      # ServeurIndisponible : conflit, rien local
        self.assertEqual(bilan['appliquees'], 3)                         # les étiquettes locales passent
        self.assertEqual(svc._passe(plan['passe'])['etat'], 'appliquee')
        self.assertTrue(all(not v['lu'] for v in svc._vues()))
        r = self.annuler(svc, plan['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (3, []))

    def test_deux_boites_chacune_son_mot_de_passe(self):
        """Deux faux serveurs, deux mots de passe fictifs ; chaque boîte n'envoie que le SIEN."""
        a, b = self.faux(mot_de_passe='Fictif-A-1'), self.faux(mot_de_passe='Fictif-B-2')
        descs = [{'id': i, 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': s.port, 'identifiant': fx.IDENTIFIANT,
                  'tls': 'implicite', 'fichier_ca': self.cert, 'delai_s': 5} for i, s in (('ba', a), ('bb', b))]
        serveur, svc = assembler(Path(self.tmp.name, 'deux'), boites_imap=descs,
                                 secrets={'ba': lambda: 'Fictif-A-1', 'bb': lambda: 'Fictif-B-2'})
        self.a_fermer += [serveur.server_close, svc.fermer]
        r = svc.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs']), (6, []))
        self.assertEqual((a.logins_refuses, b.logins_refuses), (0, 0))

    def test_lanceur_vrai_processus_boite_imap(self):
        """`main` en vrai processus : réglage JSON lu, mot de passe FICTIF passé par l'environnement du fils (jamais
        en argument), relève contre le faux serveur, arrêt propre ; le mot de passe n'apparaît nulle part."""
        s = self.faux()
        d = Path(self.tmp.name)
        f = d / 'boite.json'
        f.write_text(json.dumps({'id': 'essai', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': s.port,
                                 'identifiant': fx.IDENTIFIANT, 'fichier_ca': self.cert, 'delai_s': 5}),
                     encoding='utf-8')
        donnees = d / 'donnees'
        # session par cookie : aide commune `tests/session_http.py` (adresse d'ouverture lue sur la sortie standard)
        proc, port = session_http.lancer(['tests.integration.lanceur_essai', '--donnees', str(donnees), '--boite-imap',
                                          str(f)], env=dict(os.environ, **{VARIABLE_MDP_ESSAI + 'essai': fx.MOT_DE_PASSE}))
        try:
            self.assertEqual(int((donnees / 'port').read_text()), port)
            j = ECRITURE
            statut, corps = requete(port, 'POST', '/api/releve', {}, j)
            self.assertEqual((statut, json.loads(corps)), (202, {'releve': 'en_cours'}))
            for _ in range(200):
                etat = json.loads(requete(port, 'GET', '/api/releve/etat')[1])
                if etat['etat'] != 'en_cours':
                    break
                time.sleep(0.05)
            self.assertEqual((etat['etat'], etat['resultat']['nouveaux'], etat['resultat']['erreurs']), ('finie', 3, []))
            b = json.loads(requete(port, 'GET', '/api/boites')[1])['boites'][0]
            self.assertEqual((b['connecteur'], b['etat']), ('imap_smtp', 'pret'))
        finally:
            os.kill(proc.pid, signal.SIGTERM)
            code = proc.wait(timeout=10)
            sortie, erreur = proc.stdout.read(), proc.stderr.read()
            proc.stdout.close()
            proc.stderr.close()
        self.assertEqual(code, 0)
        secret = fx.MOT_DE_PASSE.encode()
        self.assertNotIn(secret, sortie + erreur)
        for g in donnees.rglob('*'):
            if g.is_file():
                self.assertNotIn(secret, g.read_bytes(), str(g))


class TestSecretEtReglage(unittest.TestCase):
    def test_secret_lu_une_fois_et_retire(self):
        env = {VARIABLE_MDP_ESSAI + 'b1': 'Fictif-1', VARIABLE_MDP_ESSAI + 'b_2': 'Fictif-2', 'AUTRE': 'x'}
        secrets = secrets_d_essai(['b1', 'b-2'], env)
        self.assertEqual((secrets['b1'](), secrets['b-2']()), ('Fictif-1', 'Fictif-2'))   # un secret PAR boîte
        self.assertEqual(env, {'AUTRE': 'x'})
        with self.assertRaises(ValueError):
            secrets_d_essai(['b3'], {'LUZ_MAIL_ESSAI_MDP': 'commun'})   # l'ancienne variable commune ne sert plus

    def test_assembler_refuse_un_secret_commun(self):
        # L'ancien paramètre `secret` (un seul pour toutes les boîtes) n'existe plus
        with tempfile.TemporaryDirectory() as d, self.assertRaises(TypeError):
            assembler(d, secret=lambda: 'x')
        base = {'id': 'b', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': 993, 'identifiant': 'u'}
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            assembler(d, boites_imap=[base], secrets={})   # boîte sans SON secret = refus

    def test_reglage_avec_secret_refuse(self):
        base = {'id': 'b', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': 993, 'identifiant': 'u'}
        for cle in ('mot_de_passe', 'password', 'jeton_acces'):
            with self.assertRaises(ValueError):
                boite_imap(dict(base, **{cle: 'x'}))
        with self.assertRaises(ValueError):
            boite_imap(dict(base, inconnue=1))
        self.assertEqual(boite_imap(base)[3].reglage.hote, HOTE)

    def test_lancer_sans_mot_de_passe_refuse(self):
        from mail import lancer
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, 'b.json')
            f.write_text(json.dumps({'id': 'b', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': 993,
                                     'identifiant': 'u'}), encoding='utf-8')
            import io
            from unittest import mock
            # Le lanceur NORMAL refuse toute boîte IMAP tant que le coffre n'existe pas, même variable posée
            for env in ({}, {'LUZ_MAIL_ESSAI_MDP': 'x', VARIABLE_MDP_ESSAI + 'b': 'x'}):
                erreur = io.StringIO()
                with mock.patch.dict('os.environ', env, clear=True), self.assertRaises(SystemExit):
                    # si le refus manquait, le serveur ne doit pas démarrer (sinon le test attendrait sans fin)
                    with mock.patch('sys.stderr', erreur), mock.patch.object(lancer, 'servir', side_effect=AssertionError(
                            'boîte IMAP acceptée sans coffre')):
                        lancer.main(['--donnees', str(Path(d, 'donnees')), '--boite-imap', str(f)])
                self.assertIn('coffre des secrets', erreur.getvalue())
                self.assertFalse(Path(d, 'donnees').exists())
        self.assertFalse(hasattr(lancer, 'secret_d_essai'))
        self.assertNotIn('environ.pop', Path(lancer.__file__).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
