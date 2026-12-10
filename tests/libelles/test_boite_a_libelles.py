# SPDX-License-Identifier: MIT
"""Défauts montrés par la première relève réelle d'une boîte « à libellés » (façon Gmail).
Contre le FAUX serveur de `tests/imap/` seulement (127.0.0.1, TLS réel, certificat jetable, mot de passe fictif).
LIMITE (dite) : le faux serveur ne modélise PAS les libellés de Gmail ; ces tests prouvent le rangement en base et
les COMMANDES IMAP envoyées, pas leur effet chez Gmail (⚪ à vérifier sur la vraie boîte).
Contrat : `contrats/connecteur-boite.md` § « Libellés façon Gmail… » (R1 à R5)."""
from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import unicodedata
import unittest
from pathlib import Path

from mail.connecteurs.imap_smtp import ImapSmtp, _role
from mail.connecteur import Dossier
from mail.lancer import assembler
from mail.regles import dossier_interdit
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message

HOTE = '127.0.0.1'
TOUS = '[Gmail]/Tous les messages'


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestGmailLibelles(unittest.TestCase):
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
            except Exception:  # noqa: BLE001 — services déjà fermés
                pass
        self.tmp.cleanup()

    def faux_gmail(self, tous_d_abord=False):
        """m1 dans INBOX + Tous + Important ; m2 seulement dans Tous ; m3 dans Spam ; `[Gmail]` non sélectionnable."""
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, copyuid=True)
        self.a_fermer.append(s.arreter)
        b = {'INBOX': s.boites['INBOX'],
             '[Gmail]': fx.Boite(uidvalidity=2, attributs=['\\HasChildren', '\\Noselect']),
             TOUS: fx.Boite(uidvalidity=11, attributs=['\\All', '\\HasNoChildren']),
             '[Gmail]/Important': fx.Boite(uidvalidity=9, attributs=['\\Important', '\\HasNoChildren']),
             '[Gmail]/Spam': fx.Boite(uidvalidity=6, attributs=['\\Junk', '\\HasNoChildren'])}
        b['INBOX'].ajouter(message(1))
        b[TOUS].ajouter(message(1))
        b[TOUS].ajouter(message(2))
        b['[Gmail]/Important'].ajouter(message(1))
        b['[Gmail]/Spam'].ajouter(message(3))
        # m4 dans un libellé réel + Tous (seul R1 le garde) ; m5 dans INBOX + un libellé réel (seul R2 le garde)
        b['Factures'] = fx.Boite(uidvalidity=21, attributs=['\\HasNoChildren'])
        b['Factures'].ajouter(message(4))
        b[TOUS].ajouter(message(4))
        b['INBOX'].ajouter(message(5))
        b['Factures'].ajouter(message(5))
        b[TOUS].ajouter(message(5))
        ordre = (['Factures', TOUS, '[Gmail]/Important', '[Gmail]/Spam', '[Gmail]', 'INBOX'] if tous_d_abord
                 else ['INBOX', '[Gmail]', TOUS, '[Gmail]/Important', '[Gmail]/Spam', 'Factures'])
        s.boites = {n: b[n] for n in ordre}
        return s

    def services(self, s, sous='donnees'):
        desc = {'id': 'essai', 'nom_affiche': 'Essai', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': s.port,
                'identifiant': fx.IDENTIFIANT, 'tls': 'implicite', 'fichier_ca': self.cert, 'delai_s': 5}
        serveur, svc = assembler(Path(self.tmp.name, sous), boites_imap=[desc],
                                 secrets={'essai': lambda: fx.MOT_DE_PASSE})
        self.a_fermer += [serveur.server_close, svc.fermer]
        return svc

    @staticmethod
    def places(svc):
        return {v['_message_id']: (v['dossier'], v['archive']) for v in svc._vues()}

    ATTENDU = {'<m1@exemple.invalid>': ('INBOX', False), '<m2@exemple.invalid>': (TOUS, True),
               '<m3@exemple.invalid>': ('[Gmail]/Spam', False), '<m4@exemple.invalid>': ('Factures', False),
               '<m5@exemple.invalid>': ('INBOX', False)}

    # --- G1 : rangement, dans les deux ordres de LIST (R1-R4) ---------------------------------------------------
    def test_reception_archive_indesirables_dans_les_deux_ordres(self):
        for tous_d_abord in (False, True):
            with self.subTest(tous_d_abord=tous_d_abord):
                svc = self.services(self.faux_gmail(tous_d_abord), sous='d%d' % tous_d_abord)
                r = svc.releve({})
                self.assertEqual(r['erreurs'], [])
                self.assertEqual(r['nouveaux'], 5)
                self.assertEqual(self.places(svc), self.ATTENDU)
                self.assertEqual(svc.cx.execute('SELECT count(*) FROM message').fetchone()[0], 5)                    # 0 doublon
                r2 = svc.releve({})                                                # relève rejouée : rien ne change
                self.assertEqual((r2['nouveaux'], r2['erreurs']), (0, []))
                self.assertEqual(self.places(svc), self.ATTENDU)

    # --- G1 : base d'avant (tout rangé dans « Tous les messages », colonne `nature` absente) --------------------
    def test_base_d_avant_corrigee_sans_doublon_ni_perte(self):
        s = self.faux_gmail()
        svc = self.services(s)
        svc.releve({})
        chemin = svc.chemin_base
        svc.fermer()
        cx = sqlite3.connect(chemin)
        # reconstitue la forme d'avant : table `dossier` SANS la colonne, m1 rangé dans Tous, archive = 0 partout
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
        cx.execute("UPDATE message SET dossier = ?, uid = 1, archive = 0 WHERE message_id = '<m1@exemple.invalid>'",
                   (TOUS,))
        for uid, mid in ((3, '<m4@exemple.invalid>'), (4, '<m5@exemple.invalid>')):     # UID dans « Tous »
            cx.execute('UPDATE message SET dossier = ?, uid = ? WHERE message_id = ?', (TOUS, uid, mid))
        cx.execute('UPDATE message SET archive = 0')
        cx.commit()
        self.assertNotIn('nature', [l[1] for l in cx.execute('PRAGMA table_info(dossier)')])
        cx.close()
        svc2 = self.services(s)                                    # même dossier de données : ALTER gardé par PRAGMA
        self.assertIn('nature', [l[1] for l in svc2.cx.execute('PRAGMA table_info(dossier)')])
        self.assertEqual(self.places(svc2)['<m1@exemple.invalid>'], (TOUS, False))
        r = svc2.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs']), (0, []))
        self.assertEqual(self.places(svc2), self.ATTENDU)
        self.assertEqual(svc2.cx.execute('SELECT count(*) FROM message').fetchone()[0], 5)
        self.assertEqual(svc2.releve({})['nouveaux'], 0)
        self.assertEqual(self.places(svc2), self.ATTENDU)

    # --- G1 : archiver puis désarchiver (commandes reçues par le faux serveur) ----------------------------------
    def test_archiver_move_hors_inbox_desarchiver_copie(self):
        s = self.faux_gmail()
        svc = self.services(s)
        svc.releve({})
        vue = next(v for v in svc._vues() if v['_message_id'] == '<m1@exemple.invalid>')
        avant = len(s.commandes)
        svc._executer(vue, 'archiver', {}, 'utilisateur')
        archiver = [c.split(' ', 1)[1] for c in s.commandes[avant:] if re.search(r' UID (MOVE|COPY) ', c)]
        self.assertEqual(archiver, ['UID MOVE 1 "%s"' % TOUS])
        self.assertEqual(self.places(svc)['<m1@exemple.invalid>'], (TOUS, True))
        vue = next(v for v in svc._vues() if v['_message_id'] == '<m1@exemple.invalid>')
        dans_tous = len(s.boites[TOUS].messages)
        avant = len(s.commandes)
        svc._executer(vue, 'desarchiver', {'dossier': 'INBOX'}, 'utilisateur')
        desarchiver = [c.split(' ', 1)[1] for c in s.commandes[avant:] if re.search(r' UID (MOVE|COPY|STORE) ', c)]
        self.assertEqual(len(desarchiver), 1, desarchiver)
        self.assertTrue(desarchiver[0].startswith('UID COPY ') and desarchiver[0].endswith(' "INBOX"'), desarchiver)
        self.assertNotIn('EXPUNGE', s.verbes())
        self.assertEqual(len(s.boites[TOUS].messages), dans_tous)           # rien retiré de « Tous »
        self.assertEqual(self.places(svc)['<m1@exemple.invalid>'], ('INBOX', False))
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM message').fetchone()[0], 5)

    # --- G2 : dossier non sélectionnable sauté ; dossier en échec nommé avec son motif --------------------------
    def test_noselect_saute_et_dossier_en_echec_nomme(self):
        s = self.faux_gmail()
        s.boites['Notes'] = fx.Boite(uidvalidity=4)
        s.boites['Notes'].refuse = True
        svc = self.services(s)
        r = svc.releve({})
        self.assertEqual(len(r['erreurs']), 1, r['erreurs'])
        e = r['erreurs'][0]
        self.assertEqual((e['dossier'], e['motif']), ('Notes', 'dossier_non_releve'))
        self.assertTrue(e['detail'].startswith('Non relevé'))
        noms = {l[0] for l in svc.cx.execute('SELECT nom FROM dossier')}
        self.assertNotIn('[Gmail]', noms)
        self.assertEqual(len(noms), 5)                                     # INBOX, Tous, Important, Spam, Factures
        journal = [json.loads(l[0]) for l in svc.cx.execute(
            "SELECT details FROM journal_action WHERE evenement = 'releve_dossier_echec'")]
        self.assertEqual(journal, [{'boite': 'essai', 'dossier': 'Notes', 'motif': 'dossier_non_releve'}])


class TestNomsDeDossiers(unittest.TestCase):
    """G2 : noms usuels (repli seulement), un par un ; NFC + casefold."""

    def test_roles_par_le_nom(self):
        nfd = unicodedata.normalize('NFD', 'Gelöschte Elemente')
        for nom, role in (('Deleted Messages', 'corbeille'), ('Deleted Items', 'corbeille'),
                          ('Gelöschte Elemente', 'corbeille'), (nfd, 'corbeille'), ('Junk-E-Mail', 'indesirables'),
                          ('Junk E-mail', 'indesirables'), ('TRASH', 'corbeille'), ('Notes', 'autre')):
            with self.subTest(nom=nom):
                self.assertEqual(_role(nom, []), role)

    def test_noms_interdits_pour_deplacer(self):
        nfd = unicodedata.normalize('NFD', 'Gelöschte Elemente')
        for nom in ('Deleted Messages', 'Junk-E-Mail', 'Gelöschte Elemente', nfd, 'Trash/Ancien',
                    '[Gmail]/Corbeille', 'Corbeille/2025', 'Spam.vieux'):
            with self.subTest(nom=nom):
                self.assertTrue(dossier_interdit(nom))
        for nom in ('Factures', 'INBOX', 'Notes', '[Gmail]/Tous les messages'):
            with self.subTest(nom=nom):
                self.assertFalse(dossier_interdit(nom))

    def test_role_annonce_prime_sur_le_nom(self):
        c = ImapSmtp.__new__(ImapSmtp)
        c._lister = lambda conn, avec_statut: [(Dossier('Trash', 'corbeille'), ['\\HasNoChildren']),
                                               (Dossier('Deleted Messages', 'corbeille'), []),
                                               (Dossier('[Gmail]/Corbeille', 'corbeille'), ['\\Trash'])]
        self.assertEqual(c._dossier_de_role(None, 'corbeille', None), '[Gmail]/Corbeille')


if __name__ == '__main__':
    unittest.main()
