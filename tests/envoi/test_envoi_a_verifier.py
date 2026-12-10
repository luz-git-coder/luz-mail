# SPDX-License-Identifier: MIT
"""Envoi au résultat inconnu : coupure après le début du contenu, ou arrêt entre l'état écrit et l'appel SMTP
⇒ brouillon « à vérifier », jamais renvoyé d'un clic ; deux boutons pour en sortir, hors de portée de l'assistant."""
from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from mail import routes
from mail.connecteurs import envoi_smtp
from tests.envoi.test_envoi import RACINE, BaseEnvoi


class TestEnvoiAVerifier(BaseEnvoi):
    def envoyer(self, b):
        return self.erreur(lambda: self.executer(self.apercu(b['id'])))

    def etat(self, b):
        return self.s.brouillon({}, id=b['id'])['brouillon']

    def coupe(self):
        self.smtp.couper_apres_data = True
        b = self.neuf()
        self.assertEqual(self.envoyer(b), (502, 'envoi_a_verifier'))
        self.smtp.couper_apres_data = False
        return b

    def test_coupure_apres_data_a_verifier_sans_second_envoi(self):
        b = self.coupe()
        self.assertEqual(len(self.smtp.enveloppes), 1)
        e = self.etat(b)
        self.assertEqual((e['statut'], e['a_verifier']), ('brouillon', True))
        connexions = self.smtp.connexions
        self.assertEqual(self.erreur(lambda: self.apercu(b['id'])), (409, 'envoi_a_verifier'))
        self.assertEqual(self.erreur(lambda: self.s.brouillon_modifier({'objet': 'x'}, id=b['id'])),
                         (409, 'envoi_a_verifier'))
        self.assertEqual(self.erreur(lambda: self.s.brouillon_abandonner({}, id=b['id'])), (409, 'envoi_a_verifier'))
        self.assertEqual((len(self.smtp.enveloppes), self.smtp.connexions), (1, connexions))
        self.assertIn('envoi_a_verifier', self.journal_texte())

    def test_jeton_d_avant_la_coupure_ne_renvoie_pas(self):
        self.smtp.couper_apres_data = True
        b = self.neuf()
        a1, a2 = self.apercu(b['id']), self.apercu(b['id'])
        self.assertEqual(self.erreur(lambda: self.executer(a1)), (502, 'envoi_a_verifier'))
        self.smtp.couper_apres_data = False
        self.assertEqual(self.erreur(lambda: self.executer(a2)), (409, 'envoi_a_verifier'))
        self.assertEqual(len(self.smtp.enveloppes), 1)

    def test_arret_entre_etat_et_appel(self):
        b = self.neuf()
        with mock.patch.object(envoi_smtp, 'envoyer', side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.executer(self.apercu(b['id']))
        self.assertEqual(self.s.cx.execute('SELECT statut, a_verifier FROM brouillon WHERE id = ?',
                                           (b['id'],)).fetchone(), ('brouillon', 1))
        self.assertEqual(self.smtp.enveloppes, [])

    def test_refus_avant_le_contenu_erreur_ordinaire(self):
        self.smtp.refuser_data = True
        b = self.neuf()
        self.assertEqual(self.envoyer(b), (502, 'envoi_echoue'))
        self.assertEqual((self.etat(b)['statut'], self.etat(b)['a_verifier']), ('brouillon', False))
        self.assertEqual(self.smtp.enveloppes, [])
        self.s.brouillon_modifier({'objet': 'Autre'}, id=b['id'])
        self.smtp.refuser_data = False
        self.assertTrue(self.executer(self.apercu(b['id']))['envoye'])           # contrôle positif
        self.assertEqual(len(self.smtp.enveloppes), 1)

    def test_tous_destinataires_refuses_erreur_ordinaire(self):
        self.smtp.refuser = ('client@destinataire.example',)
        b = self.neuf()
        self.assertEqual(self.envoyer(b), (502, 'envoi_echoue'))
        self.assertFalse(self.etat(b)['a_verifier'])
        self.assertEqual(self.smtp.enveloppes, [])

    def test_il_est_parti(self):
        b = self.coupe()
        e = self.s.brouillon_marquer_parti({}, id=b['id'])['brouillon']
        self.assertEqual((e['statut'], e['a_verifier']), ('envoye', False))
        self.assertEqual(self.s.cx.execute('SELECT envoye_par FROM brouillon WHERE id = ?', (b['id'],)).fetchone()[0],
                         'utilisateur')
        self.assertIn('envoi_verifie_parti', self.journal_texte())
        self.assertEqual(self.erreur(lambda: self.s.brouillon_marquer_parti({}, id=b['id'])), (409, 'pas_a_verifier'))
        self.assertEqual(self.erreur(lambda: self.apercu(b['id'])), (409, 'brouillon_clos'))
        self.assertEqual(len(self.smtp.enveloppes), 1)

    def test_il_n_est_pas_parti(self):
        b = self.coupe()
        e = self.s.brouillon_marquer_non_parti({}, id=b['id'])['brouillon']
        self.assertEqual((e['statut'], e['a_verifier']), ('brouillon', False))
        self.assertIn('envoi_verifie_non_parti', self.journal_texte())
        self.assertTrue(self.executer(self.apercu(b['id']))['envoye'])
        self.assertEqual(len(self.smtp.enveloppes), 2)

    def test_boutons_refuses_hors_verification(self):
        b = self.neuf()
        self.assertEqual(self.erreur(lambda: self.s.brouillon_marquer_parti({}, id=b['id'])), (409, 'pas_a_verifier'))
        self.assertEqual(self.erreur(lambda: self.s.brouillon_marquer_non_parti({}, id=b['id'])),
                         (409, 'pas_a_verifier'))
        self.assertEqual(self.etat(b)['statut'], 'brouillon')

    def test_assistant_sans_acces_aux_boutons(self):
        traitants = {r[2]: r[1] for r in routes.ROUTES}
        self.assertEqual(traitants['brouillon_marquer_parti'], '/api/brouillons/' + routes.ID + '/parti')
        self.assertEqual(traitants['brouillon_marquer_non_parti'], '/api/brouillons/' + routes.ID + '/pas-parti')
        outils = json.loads((RACINE / 'contrats' / 'prise-ia-outils.json').read_text('utf-8'))['outils']
        self.assertTrue(outils)
        for f in ('mail/prise_ia.py', 'mail/assistant_api.py', 'socle/mcp.py', 'mail/regles.py'):
            source = (RACINE / f).read_text('utf-8')
            for mot in ('marquer_parti', 'marquer_non_parti', 'pas-parti', 'a_verifier'):
                self.assertNotIn(mot, source, f)
        for o in outils:
            self.assertNotIn('parti', json.dumps(o))

    @unittest.skipUnless(sqlite3.sqlite_version_info >= (3, 35), 'DROP COLUMN absent (⚪)')
    def test_base_d_avant_ouverte(self):
        b = self.neuf()
        chemin = self.s.chemin_base
        self.s.cx.execute('ALTER TABLE brouillon DROP COLUMN a_verifier')
        self.s.fermer()
        avant = set(Path(chemin).parent.iterdir())
        self.setUp_services_seul()
        copies = [p for p in set(Path(chemin).parent.iterdir()) - avant if '.avant-migration-' in p.name]
        self.assertEqual(len(copies), 1)
        self.assertFalse(self.etat(b)['a_verifier'])
        self.assertTrue(self.executer(self.apercu(b['id']))['envoye'])

    def setUp_services_seul(self):
        from mail.services import Services
        from tests.envoi.base import BOITES_DEMO, ESSAI, MDP, MESSAGES_DEMO, Factice, Horloge, ImapSmtp, \
            reglage_depuis_prereglage
        d = Path(self.tmp.name)
        reglage = reglage_depuis_prereglage('imap_generique', hote='127.0.0.1', port=1, identifiant='moi',
                                            fichier_ca=self.fichier_ca, delai_s=5)
        boites = [(i, n, a, Factice(MESSAGES_DEMO[i])) for i, n, a in BOITES_DEMO]
        boites.append((ESSAI, 'Essai', 'moi@essai.example', ImapSmtp(reglage), lambda: MDP))
        self.s = Services(d / 'base.sqlite', d / 'journal', boites, demo=True, horloge=Horloge())


if __name__ == '__main__':
    unittest.main()
