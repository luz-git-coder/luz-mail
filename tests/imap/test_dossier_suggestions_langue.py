# SPDX-License-Identifier: MIT
"""Dossier des suggestions sous deux noms : celui de la langue à sa création, l'existant sinon (le français d'abord),
jamais renommé ni doublé ; la garde « dossier préexistant » vaut pour les deux noms."""
from __future__ import annotations

import unittest

from mail import regles
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import TestDossierDesSuggestions, suppressions

FR, EN = regles.DOSSIERS_SUGGESTIONS


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestDossierSelonLaLangue(TestDossierDesSuggestions):
    def serveur(self, existant=False, n=2, noms=()):
        s = super().serveur(existant=existant, n=n)
        for i, nom in enumerate(noms):
            s.boites[nom] = fx.Boite(uidvalidity=40 + i, attributs=['\\HasNoChildren'])
            s.boites[nom].ajouter(message(90 + i))
        return s

    def suggerer(self, svc, n, adopter=False):
        a = svc.groupe_apercu({'messages': [self.ident(svc, n)], 'action': 'suggerer_suppression'})
        corps = {'jeton': a['jeton'], 'empreinte': a['empreinte']}
        if adopter:
            corps['adopter_dossier_suggestions'] = True
        return a, svc.tri_appliquer(corps, id=a['passe'])

    def trace_nom(self, svc):
        return svc.cx.execute("SELECT origine, nom FROM dossier_suggestions WHERE boite_id = 'essai'").fetchone()

    def test_anglais_cree_deletion_suggestions(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.reglages_modifier({'langue': 'en'})
        a, r = self.suggerer(svc, 1)
        self.assertNotIn('avertissement', a)
        self.assertEqual(a['operations'][0]['parametres'], {'dossier': EN})
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual(self.gestes(s), ['CREATE "%s"' % EN, 'UID MOVE 1 "%s"' % EN])
        self.assertEqual(self.trace_nom(svc), ('cree', EN))
        self.assertNotIn(FR, s.boites)
        self.assertEqual(suppressions(s), [])

    def test_francais_cree_puis_garde_son_nom_en_anglais(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        self.suggerer(svc, 1)
        svc.reglages_modifier({'langue': 'en'})
        a, r = self.suggerer(svc, 2)
        self.assertNotIn('avertissement', a)
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual(self.gestes(s), ['CREATE "%s"' % FR, 'UID MOVE 1 "%s"' % FR, 'UID MOVE 2 "%s"' % FR])
        self.assertNotIn(EN, s.boites)
        self.assertEqual(suppressions(s), [])

    def test_preexistant_pour_les_deux_noms(self):
        for langue, existant in (('en', FR), ('fr', EN), ('en', EN), ('fr', FR)):
            with self.subTest(langue=langue, existant=existant):
                s = self.serveur(noms=(existant,))
                svc = self.services(s, sous='d-%s-%s' % (langue, existant[:3]), releve=True)
                svc.reglages_modifier({'langue': langue})
                a, r = self.suggerer(svc, 1)
                self.assertEqual(a.get('avertissement'), 'dossier_suggestions_preexistant')
                self.assertEqual([e['motif'] for e in r['echecs']], ['dossier_suggestions_preexistant'])
                self.assertEqual((self.gestes(s), self.trace_nom(svc)), ([], None))
                a, r = self.suggerer(svc, 1, adopter=True)
                self.assertEqual(r['appliquees'], 1)
                self.assertEqual(self.gestes(s), ['UID MOVE 1 "%s"' % existant])
                self.assertEqual(self.trace_nom(svc), ('adopte', existant))
                self.assertEqual(sorted(n for n in s.boites if n in (FR, EN)), [existant])
                self.assertEqual(suppressions(s), [])

    def test_preexistant_vu_par_le_service_seul(self):
        # la base connaît le dossier (relève), le serveur ne l'a plus : seule la garde du service demande l'accord
        for langue, existant in (('fr', EN), ('en', FR)):
            with self.subTest(langue=langue, existant=existant):
                s = self.serveur(noms=(existant,))
                svc = self.services(s, sous='s-%s' % langue, releve=True)
                svc.reglages_modifier({'langue': langue})
                del s.boites[existant]
                _a, r = self.suggerer(svc, 1)
                self.assertEqual([e['motif'] for e in r['echecs']], ['dossier_suggestions_preexistant'])
                self.assertEqual((self.gestes(s), self.trace_nom(svc)), ([], None))
                self.assertEqual([n for n in s.boites if n in (FR, EN)], [])

    def test_les_deux_existent_le_francais_d_abord(self):
        s = self.serveur(noms=(FR, EN))
        svc = self.services(s, releve=True)
        svc.reglages_modifier({'langue': 'en'})
        a, _r = self.suggerer(svc, 1)
        self.assertEqual(a['operations'][0]['parametres'], {'dossier': FR})

    def test_autre_nom_apparu_apres_la_releve_rien_n_est_cree(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.reglages_modifier({'langue': 'en'})
        s.boites[FR] = fx.Boite(uidvalidity=40, attributs=['\\HasNoChildren'])     # créé ailleurs depuis
        _a, r = self.suggerer(svc, 1)
        self.assertEqual(r['appliquees'], 0)
        self.assertEqual(len(r['echecs']), 1)
        self.assertEqual((self.gestes(s), self.trace_nom(svc)), ([], None))
        self.assertNotIn(EN, s.boites)

    def test_remettre_en_place_depuis_deletion_suggestions(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.reglages_modifier({'langue': 'en'})
        self.suggerer(svc, 1)
        a = svc.groupe_apercu({'messages': [self.ident(svc, 1)], 'action': 'remettre_en_place'})
        self.assertEqual([o['parametres'] for o in a['operations']], [{'dossier': 'INBOX'}])
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual(suppressions(s), [])

    def test_trace_liee_au_nom(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        self.suggerer(svc, 1)
        self.assertIsNotNone(svc._trace_suggestions('essai', FR))
        self.assertIsNone(svc._trace_suggestions('essai', EN))


class TestLangueReglage(unittest.TestCase):
    def test_nom_refuse_hors_des_deux(self):
        from mail.connecteurs.imap_smtp import ActionRefusee, ImapSmtp
        with self.assertRaises(ActionRefusee):
            ImapSmtp._dossier_suggestions(object.__new__(ImapSmtp), None, False, 'Corbeille')

    def test_nom_neutre_refuse_avant_tout_geste(self):
        # un nom sans rôle spécial : seule la liste des deux noms le refuse
        from types import SimpleNamespace
        from mail.connecteurs.imap_smtp import ActionRefusee, ImapSmtp
        gestes = []
        c = object.__new__(ImapSmtp)
        c._refuser_role_interdit = lambda conn, nom: gestes.append(('role', nom))
        c._lister = lambda conn, avec_statut=False: gestes.append(('lister',)) or []
        conn = SimpleNamespace(create=lambda nom: gestes.append(('create', nom)) or ('OK', [b'']))
        for nom in ('Projets', 'Suggestions', 'deletion suggestions', 'Suggestions de suppression '):
            with self.subTest(nom=nom):
                with self.assertRaises(ActionRefusee):
                    c._dossier_suggestions(conn, True, nom)
                self.assertEqual(gestes, [])


if __name__ == '__main__':
    unittest.main()
