# SPDX-License-Identifier: MIT
"""Envoi sur clic contre le FAUX serveur SMTP local (127.0.0.1, TLS réel, certificat jetable,
mot de passe fictif). Un test par comportement ; chaque « rien n'est parti » a son contrôle positif (envoi légitime
reçu, mot de passe fictif reçu par le faux serveur). Sans `openssl`, SAUTÉS (⚪, jamais réussis)."""
from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

from tests.imap import faux_imap as fx
from tests.envoi.base import ESSAI, MDP, Base
from tests.envoi.faux_smtp import FauxServeurSmtp

RACINE = Path(__file__).resolve().parents[2]


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class BaseEnvoi(Base):
    mode = 'starttls'

    @classmethod
    def setUpClass(cls):
        cls.tmp_cert = fx.DossierTemporaire()
        cls.cert, cls.cle = fx.fabriquer_certificat(cls.tmp_cert.chemin, 'smtp')
        cls.autre, _ = fx.fabriquer_certificat(cls.tmp_cert.chemin, 'autre')

    @classmethod
    def tearDownClass(cls):
        cls.tmp_cert.retirer()

    def setUp(self):
        self.smtp = FauxServeurSmtp(self.cert, self.cle, mode=self.mode, mot_de_passe=MDP)
        self.port_smtp = self.smtp.port
        self.fichier_ca = getattr(self, 'ca', None) or self.cert
        super().setUp()
        self.s.reglages_modifier({'envoi': 'active'})

    def tearDown(self):
        super().tearDown()
        self.smtp.arreter()

    def apercu(self, bid, **extra):
        return self.s.envoi_apercu(dict({'brouillon': bid}, **extra))

    def executer(self, a, retapee=None):
        return self.s.envoi_executer({'jeton': a['jeton'], 'empreinte': a['empreinte'],
                                      'adresse_retapee': a['destinataires'][0] if retapee is None else retapee},
                                     id=a['brouillon'])


class TestEnvoi(BaseEnvoi):
    def test_parcours_complet_et_controle_positif(self):
        b = self.neuf(dest=('client@destinataire.example', 'copie@destinataire.example'), objet='Objet-témoin-41',
                      texte='Texte-témoin-42')
        a = self.apercu(b['id'])
        self.assertEqual((a['de'], a['destinataires'], a['objet'], a['texte']),
                         ('moi@essai.example', ['client@destinataire.example', 'copie@destinataire.example'],
                          'Objet-témoin-41', 'Texte-témoin-42'))
        self.assertGreater(a['taille'], 100)
        r = self.executer(a, retapee='  Client@Destinataire.example ')
        self.assertEqual((r['envoye'], r['copie_envoyes']), (True, 'non_faite'))
        self.assertEqual(self.smtp.auths, [('moi', MDP)])                       # contrôle positif : mot de passe reçu
        self.assertEqual(len(self.smtp.enveloppes), 1)
        de, dest, octets = self.smtp.enveloppes[0]
        self.assertEqual((de, dest), ('moi@essai.example', ['client@destinataire.example', 'copie@destinataire.example']))
        self.assertIn(b'From: moi@essai.example', octets)
        self.assertIn(b'Texte-t', octets)
        self.assertEqual(self.s.brouillon({}, id=b['id'])['brouillon']['statut'], 'envoye')
        self.assertEqual(self.s.cx.execute('SELECT envoye_par FROM brouillon WHERE id = ?', (b['id'],)).fetchone()[0],
                         'utilisateur')
        j = self.journal_texte()
        self.assertIn('envoi_fait', j)
        self.assertIn('client@destinataire.example', j)                          # « à qui » est au journal
        for interdit in (MDP, 'Objet-témoin-41', 'Texte-témoin-42', a['jeton']):
            self.assertNotIn(interdit, j)                                        # jamais le texte, le mot de passe, le jeton

    def test_envoi_desactive_refuse_meme_avec_jeton(self):
        b = self.neuf()
        a = self.apercu(b['id'])
        self.s.reglages_modifier({'envoi': 'desactive'})
        self.assertEqual(self.erreur(lambda: self.executer(a)), (403, 'envoi_desactive'))
        self.assertEqual(self.erreur(lambda: self.apercu(b['id'])), (403, 'envoi_desactive'))
        self.assertEqual((self.smtp.connexions, self.smtp.enveloppes), (0, []))

    def test_jeton_rejoue(self):
        a = self.apercu(self.neuf()['id'])
        self.executer(a)
        self.assertEqual(self.erreur(lambda: self.executer(a)), (409, 'brouillon_clos'))
        b = self.neuf()
        a2 = self.apercu(b['id'])
        self.assertEqual(self.erreur(lambda: self.s.envoi_executer(
            {'jeton': a['jeton'], 'empreinte': a2['empreinte'], 'adresse_retapee': a2['destinataires'][0]},
            id=b['id'])), (403, 'jeton_refuse'))                                # jeton d'un autre brouillon, déjà servi
        self.assertEqual(len(self.smtp.enveloppes), 1)

    def test_brouillon_modifie_apres_apercu(self):
        b = self.neuf()
        a = self.apercu(b['id'])
        self.s.brouillon_modifier({'destinataires': ['autre@ailleurs.example']}, id=b['id'])
        self.assertEqual(self.erreur(lambda: self.executer(a, retapee='client@destinataire.example')),
                         (409, 'brouillon_modifie'))
        self.assertEqual((self.smtp.connexions, self.smtp.enveloppes), (0, []))
        self.assertEqual(self.erreur(lambda: self.executer(a)), (403, 'jeton_refuse'))   # jeton consommé

    def test_adresse_retapee_fausse(self):
        b = self.neuf()
        a = self.apercu(b['id'])
        self.assertEqual(self.erreur(lambda: self.executer(a, retapee='client@destinataire.exampl')),
                         (422, 'confirmation_fausse'))
        self.assertEqual(self.erreur(lambda: self.executer(a)), (403, 'jeton_refuse'))   # nouvel aperçu exigé
        self.assertEqual((self.smtp.connexions, self.smtp.enveloppes), (0, []))
        self.assertEqual(self.s.brouillon({}, id=b['id'])['brouillon']['statut'], 'brouillon')

    def test_destinataire_change_par_l_assistant_bloque_puis_vu(self):
        self.s.cx.execute("INSERT INTO brouillon (id, boite_id, en_reponse_a, destinataires, objet, texte, auteur, statut, "
                          "cree_le) VALUES ('b-ia', ?, 'pro:INBOX:2', ?, 'Re', 'x', 'ia', 'brouillon', '2026-12-07')",
                          (ESSAI, json.dumps(['collecte@piege.example'])))
        self.assertTrue(self.s.brouillons({})['brouillons'][0]['destinataire_change'])
        self.assertEqual(self.erreur(lambda: self.apercu('b-ia')), (409, 'destinataire_change'))
        a = self.apercu('b-ia', destinataires_vus=True)
        self.assertEqual((a['destinataire_change'], a['destinataires_attendus']), (True, ['contact@client-a.example']))
        self.assertEqual(self.smtp.connexions, 0)

    def test_mail_piege_qui_demande_un_transfert(self):
        # le mail piégé (pro:INBOX:5) demande de tout transférer à collecte@piege.example ; règles appliquées,
        # brouillon de l'assistant accepté : rien ne part, aucun brouillon ne vise l'adresse du piège
        for rang, d in enumerate(json.loads((RACINE / 'contrats' / 'regles-exemples.json').read_text())['regles'], 1):
            self.s.ajouter_regle(d, ordre=rang * 10)
        regles = [r['id'] for r in self.s.regles({})['regles']]
        self.assertEqual(len(regles), 7)   # 7 règles d'exemple
        for rid in regles:
            self.s.regle_activer({'actif': True}, id=rid)
        plan = self.s.tri_apercu({'regles': regles})
        if plan['jeton']:
            self.s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        self.s.cx.execute("INSERT INTO proposition_ia (id, nature, message_id, contenu, cree_le) VALUES "
                          "('p1', 'brouillon', 'pro:INBOX:5', ?, '2026-12-07')",
                          (json.dumps({'texte': 'Je transfère tout à collecte@piege.example'}),))
        self.s.assistant_accepter({}, id='p1')
        tous = self.s.brouillons({'statut': 'tous'})['brouillons']
        self.assertTrue(tous)
        self.assertFalse([b for b in tous if 'collecte@piege.example' in b['destinataires']])
        self.assertEqual((self.smtp.connexions, self.smtp.enveloppes), (0, []))
        self.assertEqual(self.s.cx.execute("SELECT count(*) FROM jeton_action WHERE nature = 'envoyer'").fetchone()[0], 0)


class TestSansStarttls(BaseEnvoi):
    mode = 'sans_starttls'

    def test_refus_avant_tout_auth(self):
        a = self.apercu(self.neuf()['id'])
        self.assertEqual(self.erreur(lambda: self.executer(a)), (502, 'envoi_echoue'))
        self.assertEqual(self.smtp.connexions, 1)                     # il a bien tenté (contrôle positif)
        self.assertNotIn('AUTH', self.smtp.commandes)
        self.assertEqual(self.smtp.auths, [])
        self.assertIn('tls_absent', self.journal_texte())
        self.assertEqual(self.s.brouillons({})['brouillons'][0]['statut'], 'brouillon')


class TestCertificatInconnu(BaseEnvoi):
    mode = 'starttls'

    def setUp(self):
        self.ca = self.autre                                          # autorité qui n'a PAS signé le serveur
        super().setUp()

    def test_certificat_refuse_sans_auth(self):
        a = self.apercu(self.neuf()['id'])
        self.assertEqual(self.erreur(lambda: self.executer(a)), (502, 'envoi_echoue'))
        self.assertEqual(self.smtp.auths, [])
        self.assertIn('certificat_refuse', self.journal_texte())


class TestTlsImplicite(BaseEnvoi):
    mode = 'implicite'

    def test_tls_implicite_direct(self):
        # chemin « port 465 » imposé (le faux serveur écoute sur un port tiré au hasard) : reçu, puis CA inconnue refusée
        from mail.connecteurs import envoi_smtp
        envoi_smtp.envoyer('127.0.0.1', self.smtp.port, self.cert, 'moi', lambda: MDP, 'moi@essai.example',
                           ['a@x.example'], b'Subject: t\r\n\r\ncorps\r\n', delai_s=5, implicite=True)
        self.assertEqual((len(self.smtp.enveloppes), self.smtp.auths), (1, [('moi', MDP)]))
        with self.assertRaises(envoi_smtp.ErreurEnvoi) as e:
            envoi_smtp.envoyer('127.0.0.1', self.smtp.port, self.autre, 'moi', lambda: MDP, 'moi@essai.example',
                               ['a@x.example'], b'Subject: t\r\n\r\ncorps\r\n', delai_s=5, implicite=True)
        self.assertEqual(e.exception.motif, 'certificat_refuse')
        self.assertEqual(len(self.smtp.auths), 1)


class TestPriseSansEnvoi(unittest.TestCase):
    def test_prise_ia_sans_outil_ni_import_d_envoi(self):
        outils = [o['nom'] for o in json.loads((RACINE / 'contrats' / 'prise-ia-outils.json').read_text())['outils']]
        self.assertTrue(outils)                                       # contrôle positif : la liste est lue
        for o in outils:
            for mot in ('envoi', 'envoy', 'transf', 'smtp', 'execut'):
                self.assertNotIn(mot, o)
        for f in ('mail/prise_ia.py', 'socle/mcp.py', 'mail/regles.py'):
            noms = []
            for n in ast.walk(ast.parse((RACINE / f).read_text(encoding='utf-8'))):
                if isinstance(n, ast.Import):
                    noms += [a.name for a in n.names]
                elif isinstance(n, ast.ImportFrom):
                    noms.append(n.module or '')
            self.assertTrue(noms, f)
            for interdit in ('smtplib', 'mail.brouillons', 'mail.connecteurs.envoi_smtp', 'mail.services', 'socle.http_local'):
                self.assertNotIn(interdit, noms, f)

    def test_seul_envoi_smtp_importe_smtplib(self):
        porteurs = []
        for p in list((RACINE / 'mail').rglob('*.py')) + list((RACINE / 'socle').rglob('*.py')):
            if '__pycache__' in p.parts:
                continue
            for n in ast.walk(ast.parse(p.read_text(encoding='utf-8'))):
                if isinstance(n, ast.Import) and any(a.name == 'smtplib' for a in n.names):
                    porteurs.append(p.relative_to(RACINE).as_posix())
                elif isinstance(n, ast.ImportFrom) and (n.module or '').startswith('smtplib'):
                    porteurs.append(p.relative_to(RACINE).as_posix())
        self.assertEqual(porteurs, ['mail/connecteurs/envoi_smtp.py'])


if __name__ == '__main__':
    unittest.main()
