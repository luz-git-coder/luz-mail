# SPDX-License-Identifier: MIT
"""Aucun faux « destinataire changé » pour un expéditeur « Nom <adresse> »,
« Tester l'envoi » sans AUCUN message, copie dans « Envoyés » par IMAP APPEND (réussite et échec, sans jamais défaire
l'envoi). Faux serveurs locaux seulement (127.0.0.1), mot de passe FICTIF. Sans `openssl`, les tests TLS sont SAUTÉS (⚪)."""
from __future__ import annotations

import json
import unittest

from mail import mime
from mail.connecteur import ActionRefusee, Contexte
from mail.connecteurs.imap_smtp import ImapSmtp, Reglage
from tests.imap import faux_imap as fx
from tests.envoi.base import ESSAI, MDP, Base
from tests.envoi.test_brouillons import DEVIS
from tests.envoi.test_envoi import BaseEnvoi

NOMME = '"Dupont, Jean" <Jean.Dupont@Exemple.EXAMPLE>'


class TestExpediteurNomme(Base):
    def test_imap_range_l_adresse_seule(self):
        for entete in (b'From: ' + NOMME.encode() + b'\r\n', b'From: =?utf-8?q?J=C3=A9r=C3=B4me_D?= <j@x.fr>\r\n',
                       b'From: Jean Dupont <J@X.fr>\r\n'):
            exp = mime.analyser(entete + b'Subject: s\r\n\r\ncorps')['expediteur']
            self.assertNotIn('<', exp)
            self.assertNotIn(' ', exp)

    def nommer(self, mid):
        self.s.cx.execute('UPDATE message SET expediteur = ? WHERE id = ?', (NOMME, mid))

    def test_regle_sans_faux_changement(self):
        self.nommer('pro:INBOX:4')                          # le message « devis » de la démonstration
        rid = self.s.ajouter_regle(DEVIS)
        self.s.regle_activer({'actif': True}, id=rid)
        plan = self.s.tri_apercu({'regles': [rid]})
        self.s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        bs = self.s.brouillons({})['brouillons']
        self.assertEqual([(b['auteur'], b['destinataires'], b['destinataire_change']) for b in bs],
                         [('regle', ['Jean.Dupont@Exemple.EXAMPLE'], False)])

    def test_assistant_sans_faux_changement(self):
        self.nommer('pro:INBOX:5')
        self.s.cx.execute("INSERT INTO proposition_ia (id, nature, message_id, contenu, cree_le) VALUES "
                          "('p1', 'brouillon', 'pro:INBOX:5', ?, '2026-12-07')", (json.dumps({'texte': 'R'}),))
        r = self.s.assistant_accepter({}, id='p1')
        b = self.s.brouillon({}, id=r['brouillon'])['brouillon']
        self.assertEqual((b['auteur'], b['destinataires'], b['destinataire_change'], b['destinataires_attendus']),
                         ('ia', ['Jean.Dupont@Exemple.EXAMPLE'], False, ['Jean.Dupont@Exemple.EXAMPLE']))


class TestTesterEnvoi(BaseEnvoi):
    def formulaire(self, **autres):
        return dict({'adresse': 'moi@essai.example', 'prereglage': 'imap_generique', 'hote': '127.0.0.1', 'port': 993,
                     'identifiant': 'moi', 'tls': 'implicite', 'fichier_ca': self.cert, 'hote_smtp': '127.0.0.1',
                     'port_smtp': self.smtp.port, 'mot_de_passe': MDP, 'envoi': True}, **autres)

    def test_connexion_et_auth_sans_aucun_message(self):
        r = self.s.boite_tester(self.formulaire())
        self.assertEqual(r, {'connexion': 'reussie', 'serveur': 'envoi'})
        self.assertEqual(self.smtp.auths, [('moi', MDP)])                      # contrôle positif : AUTH joué
        for verbe in ('MAIL', 'RCPT', 'DATA'):
            self.assertNotIn(verbe, self.smtp.commandes)
        self.assertEqual(self.smtp.enveloppes, [])
        self.assertLess(self.smtp.commandes.index('STARTTLS'), self.smtp.commandes.index('AUTH'))

    def test_refus_et_smtp_non_regle(self):
        r = self.s.boite_tester(self.formulaire(mot_de_passe='mauvais-fictif'))
        self.assertEqual((r['connexion'], r['motif']), ('refusee', 'authentification_refusee'))
        self.assertNotIn('mauvais-fictif', json.dumps(r))
        r = self.s.boite_tester(self.formulaire(hote_smtp='', port_smtp=''))
        self.assertEqual((r['connexion'], r['motif']), ('refusee', 'smtp_non_regle'))
        self.assertEqual(self.erreur(lambda: self.s.boite_tester(self.formulaire(envoi='oui'))), (422, 'reglage_invalide'))
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM boite_imap').fetchone()[0], 0)   # rien d'enregistré


class TestCopieEnvoyes(BaseEnvoi):
    def setUp(self):
        super().setUp()
        self.imap = fx.FauxServeurImap(mode='implicite', cert=self.cert, cle=self.cle, mot_de_passe=MDP)
        self.imap.boites['Sent'] = fx.Boite(uidvalidity=21, attributs=['\\Sent'])
        self.smtp.identifiant = fx.IDENTIFIANT                # même identifiant pour les deux faux serveurs
        self.s.connecteurs[ESSAI] = ImapSmtp(Reglage(hote='127.0.0.1', port=self.imap.port, identifiant=fx.IDENTIFIANT,
                                                     tls='implicite', fichier_ca=self.cert, delai_s=5))

    def tearDown(self):
        self.imap.arreter()
        super().tearDown()

    def envoyer(self):
        b = self.neuf(objet='Objet-copie', texte='Texte-copie')
        return b, self.executer(self.apercu(b['id']))

    def test_copie_faite_avec_les_memes_octets(self):
        b, r = self.envoyer()
        self.assertEqual((r['envoye'], r['copie_envoyes'], r['copie_dossier']), (True, 'faite', 'Sent'))
        copies = list(self.imap.boites['Sent'].messages.values())
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0][0], {'\\Seen'})
        self.assertEqual(copies[0][1].replace(b'\r\n', b'\n'), self.smtp.enveloppes[0][2].replace(b'\r\n', b'\n'))
        self.assertIn('envoi_copie_faite', self.journal_texte())
        for interdit in ('EXPUNGE', 'CREATE', 'DELETE', 'CLOSE'):
            self.assertNotIn(interdit, self.imap.verbes())

    def test_echec_de_copie_ne_defait_pas_l_envoi(self):
        self.imap.append_refuse = True
        b, r = self.envoyer()
        self.assertEqual((r['envoye'], r['copie_envoyes'], r['copie_motif']), (True, 'non_faite', 'erreur_connecteur'))
        self.assertEqual(len(self.smtp.enveloppes), 1)                         # l'envoi, lui, est fait
        self.assertEqual(self.s.brouillon({}, id=b['id'])['brouillon']['statut'], 'envoye')
        self.assertIn('envoi_copie_echec', self.journal_texte())

    def test_sans_dossier_envoyes_rien_n_est_cree(self):
        del self.imap.boites['Sent']
        b, r = self.envoyer()
        self.assertEqual((r['copie_envoyes'], r['copie_motif']), ('non_faite', 'dossier_envoyes_absent'))
        self.assertNotIn('CREATE', self.imap.verbes())
        self.assertNotIn('APPEND', self.imap.verbes())
        self.assertEqual(self.s.brouillon({}, id=b['id'])['brouillon']['statut'], 'envoye')

    def test_connecteur_refuse_un_message_vide(self):
        c = self.s.connecteurs[ESSAI]
        with self.assertRaises(ActionRefusee):
            c.copier_envoye(b'', Contexte(hotes_permis=('127.0.0.1',), secret=lambda: MDP))


if __name__ == '__main__':
    unittest.main()
