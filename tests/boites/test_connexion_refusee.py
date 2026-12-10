# SPDX-License-Identifier: MIT
"""Connexion refusée : le motif est nommé, et aucun mot de passe ne part vers un serveur qui interdit LOGIN.
motif de relève par boîte ; LOGINDISABLED : aucun mot de passe envoyé ; « jamais relevée » ;
port en mémoire (deux instances) et fichier `port` sans lien suivi ; dossier corbeille saisi dans la page ;
feuille de style des annonces. Contre le FAUX serveur IMAP de `tests/imap/` seulement (127.0.0.1, certificat jetable).
Le message de relève, le nom d'utilisateur pré-rempli et l'essai d'une règle vers la corbeille, côté page, sont
joués dans `tests/interface/parcours.cjs`."""
from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from mail import assistant_api
from mail.connecteur import ActionRefusee
from mail.lancer import assembler
from socle.http_local import ErreurHTTP
from tests.boites.test_boites import Base
from tests.imap import faux_imap as fx

RACINE = Path(__file__).resolve().parents[2]
TEXTE_1C = 'Ce serveur n’accepte pas la connexion par mot de passe'


def lignes_login(serveur):
    return [l for l in serveur.commandes if re.search(r'\b(LOGIN|AUTHENTICATE)\b', l.upper())]


class Test1cEt1a(Base):
    def faux_sans_login(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, login_desactive=True)
        self.a_fermer.append(s.arreter)
        return s

    def test_controle_positif_login_part_sur_un_serveur_ordinaire(self):
        s = self.faux()
        svc = self.services()
        self.assertEqual(svc.boite_tester(self.formulaire(s))['connexion'], 'reussie')
        self.assertTrue(lignes_login(s), 'contrôle positif : LOGIN attendu')

    def test_logindisabled_au_test_aucune_commande_login(self):
        s = self.faux_sans_login()
        svc = self.services()
        r = svc.boite_tester(self.formulaire(s))
        self.assertEqual((r['connexion'], r['motif']), ('refusee', 'mot_de_passe_non_accepte'))
        self.assertTrue(r['detail'].startswith(TEXTE_1C))
        self.assertEqual(lignes_login(s), [])
        self.assertIn('CAPABILITY', ' '.join(s.commandes).upper())     # le serveur a bien été lu

    def test_1c_et_1a_a_la_releve(self):
        s = self.faux_sans_login()
        svc = self.services()
        b = svc.boite_creer(self.formulaire(s))['boite']
        r = svc.releve({})
        self.assertEqual(len(r['erreurs']), 1)
        e = r['erreurs'][0]
        self.assertEqual((e['boite'], e['motif']), (b['id'], 'mot_de_passe_non_accepte'))
        self.assertTrue(e['detail'].startswith(TEXTE_1C))
        self.assertEqual(lignes_login(s), [])
        vue = svc.boites({})['boites'][0]
        self.assertEqual((vue['etat'], vue['motif']), ('erreur', 'mot_de_passe_non_accepte'))

    def test_1a_mot_de_passe_refuse_nomme_son_motif(self):
        s = self.faux()
        svc = self.services()
        svc.boite_creer(self.formulaire(s, mdp='Faux-Mdp-0000'))
        e = svc.releve({})['erreurs'][0]
        self.assertEqual(e['motif'], 'authentification_refusee')
        self.assertEqual(e['detail'], 'Identifiant ou mot de passe refusé par le serveur : vérifiez-les dans l’écran Boîtes.')


class Test1d(Base):
    def test_jamais_relevee_puis_prete_puis_jamais_relevee_si_reglage_change(self):
        s = self.faux()
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s))['boite']['id']
        etat = lambda: svc.boites({})['boites'][0]['etat']   # noqa: E731
        self.assertEqual(etat(), 'jamais_relevee')
        self.assertEqual(svc.releve({})['erreurs'], [])
        self.assertEqual(etat(), 'pret')
        svc.boite_modifier({'nom_affiche': 'Autre nom'}, id=ident)
        self.assertEqual(etat(), 'pret')                                 # rien de la connexion n'a changé
        svc.boite_modifier({'identifiant': 'autre@exemple.invalid'}, id=ident)
        self.assertEqual(etat(), 'jamais_relevee')


class TestN15(Base):
    def test_dossier_corbeille_saisi_puis_refuse_comme_cible_de_regle(self):
        s = self.faux()
        s.boites['Poubelle'] = fx.Boite()
        svc = self.services()
        b = svc.boite_creer(self.formulaire(s, dossier_corbeille='Poubelle'))['boite']
        self.assertEqual(b['reglage']['dossier_corbeille'], 'Poubelle')
        connecteur = svc.connecteurs[b['id']]
        self.assertEqual(connecteur.reglage.dossier_corbeille, 'Poubelle')
        with self.assertRaises(ActionRefusee):
            connecteur.appliquer({'action': 'deplacer', 'parametres': {'dossier': 'Poubelle'}, 'dossier': 'INBOX',
                                  'uid': 1, 'message_id': '<x@exemple.invalid>'}, svc._contexte(b['id']))
        self.assertNotIn('MOVE', ' '.join(s.commandes).upper())

    def test_dossier_corbeille_efface_et_invalide(self):
        s = self.faux()
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s, dossier_corbeille='Poubelle'))['boite']['id']
        b = svc.boite_modifier({'dossier_corbeille': ''}, id=ident)['boite']
        self.assertIsNone(b['reglage']['dossier_corbeille'])
        with self.assertRaises(ErreurHTTP) as e:
            svc.boite_modifier({'dossier_corbeille': 'a\nb'}, id=ident)
        self.assertEqual(e.exception.code, 'reglage_invalide')
        self.assertIn('dossier_corbeille', e.exception.detail)

    def test_migration_d_une_base_au_schema_d_avant(self):
        ancien = (RACINE / 'contrats' / 'schema.sql').read_text(encoding='utf-8')
        ancien = re.sub(r',\n  -- Base existante.*?connexion_reussie_le  TEXT', '', ancien, flags=re.S)
        self.assertNotIn('connexion_reussie_le', ancien)
        dossier = Path(self.tmp.name, 'ancienne')
        dossier.mkdir()
        cx = sqlite3.connect(str(dossier / 'luz-mail.sqlite'))
        cx.executescript(ancien)
        cx.close()
        self.services('ancienne')
        cx = sqlite3.connect(str(dossier / 'luz-mail.sqlite'))
        colonnes = {l[1] for l in cx.execute('PRAGMA table_info(boite_imap)')}
        cx.close()
        self.assertTrue({'dossier_corbeille', 'connexion_reussie_le'} <= colonnes)


class TestN12(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a_fermer = []

    def tearDown(self):
        for f in reversed(self.a_fermer):
            f()
        self.tmp.cleanup()

    def assembler(self, dossier):
        serveur, svc = assembler(dossier)
        self.a_fermer += [serveur.server_close, svc.fermer]
        return serveur, svc

    def test_deux_instances_sur_un_meme_dossier_refusent_chacune_leur_port(self):
        d = Path(self.tmp.name, 'donnees')
        srv1, s1 = self.assembler(d)
        srv2, s2 = self.assembler(d)
        self.assertNotEqual(srv1.server_port, srv2.server_port)
        self.assertEqual((s1.port_ecoute(), s2.port_ecoute()), (srv1.server_port, srv2.server_port))
        self.assertEqual((d / 'port').read_text(encoding='ascii'), str(srv2.server_port))   # le fichier : la dernière
        for svc, srv in ((s1, srv1), (s2, srv2)):
            with self.assertRaises(ErreurHTTP) as e:
                svc.assistant_api_configurer({'fournisseur': 'local', 'format': 'chat', 'modele': 'm',
                                              'j_ai_lu': assistant_api.VERSION_LU, 'port': srv.server_port})
            self.assertEqual(e.exception.code, 'port_luz_mail')

    def test_fichier_port_ecrit_sans_suivre_de_lien(self):
        d = Path(self.tmp.name, 'donnees')
        d.mkdir()
        cible = Path(self.tmp.name, 'cible')
        cible.write_text('intact', encoding='ascii')
        os.symlink(str(cible), str(d / 'port'))
        with self.assertRaises(OSError):
            self.assembler(d)
        self.assertEqual(cible.read_text(encoding='ascii'), 'intact')


class TestN13FeuilleDeStyle(unittest.TestCase):
    def test_annonces_jamais_masquees_quand_le_bandeau_est_affiche(self):
        css = (RACINE / 'mail' / 'web' / 'style.css').read_text(encoding='utf-8')
        css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
        regles = re.findall(r'([^{}]*\.annonces[^{}]*)\{([^}]*)\}', css)
        self.assertTrue(regles, 'contrôle positif : règles de .annonces trouvées')
        for selecteur, corps in regles:
            if re.search(r'display\s*:\s*none', corps):
                self.assertIn(':has(#bandeau-certificats[hidden])', selecteur.replace(' ', ''),
                              'conteneur des annonces masqué sans condition sur le bandeau : ' + selecteur.strip())


if __name__ == '__main__':
    unittest.main()
