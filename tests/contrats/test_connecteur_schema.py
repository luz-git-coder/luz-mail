# SPDX-License-Identifier: MIT
"""Contrats `connecteur-boite.md` et `schema.sql`."""
from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

from mail.connecteur import Capacite, ConnecteurBoite, MessageBrut, verifier_declaration
from mail.connecteurs.factice import Factice
from mail.donnees_demo import MESSAGES_DEMO

SCHEMA = Path(__file__).resolve().parents[2] / 'contrats' / 'schema.sql'
T = '2026-12-07T18:00:00+00:00'


class TestConnecteur(unittest.TestCase):
    def test_factice_conforme_et_messages_valides(self):
        self.assertEqual(verifier_declaration(Factice), [])
        total = 0
        for msgs in MESSAGES_DEMO.values():
            for m in msgs:
                self.assertEqual(m.verifier(), [], m)
                total += 1
        self.assertEqual(total, 8)

    def test_releve_par_uid(self):
        f = Factice(MESSAGES_DEMO['pro'])
        self.assertEqual([m.uid for m in f.relever('INBOX', 3, None)], [4, 5])

    def test_declaration_fautive_detectee(self):
        class Faux(ConnecteurBoite):
            identifiant = 'Faux!'
            nom_affiche = ''
            protocole = 'pop3'
            capacites = Capacite.ENVOYER
            rythme_max_par_minute = 1000

            def dossiers(self, c):
                return []

            def relever(self, d, u, c):
                return []
        erreurs = set(verifier_declaration(Faux))
        self.assertTrue({'identifiant', 'nom_affiche', 'protocole', 'capacites', 'rythme_max_par_minute',
                         'capacite_sans_methode:envoyer'} <= erreurs, erreurs)

    def test_factice_ne_sait_ni_envoyer_ni_jeter(self):
        f = Factice()
        self.assertFalse(Factice.capacites & (Capacite.ENVOYER | Capacite.CORBEILLE))
        with self.assertRaises(Exception):
            f.envoyer(None, None, None)
        with self.assertRaises(Exception):
            f.corbeille(None, None, None)

    def test_message_brut_invalide(self):
        self.assertEqual(set(MessageBrut(0, '', 'pas-une-adresse', texte='x' * 70000).verifier()),
                         {'uid', 'dossier', 'expediteur', 'texte'})


class TestSchema(unittest.TestCase):
    def setUp(self):
        self.cx = sqlite3.connect(':memory:')
        self.cx.executescript(SCHEMA.read_text(encoding='utf-8'))

    def tearDown(self):
        self.cx.close()

    def test_journal_en_ajout_seul(self):
        self.cx.execute("INSERT INTO journal_action (horodatage, evenement, auteur) VALUES (?, 'x', 'utilisateur')", (T,))
        for sql in ("UPDATE journal_action SET evenement = 'y'", 'DELETE FROM journal_action'):
            with self.assertRaises(sqlite3.DatabaseError):
                self.cx.execute(sql)

    def test_regle_active_seulement_par_l_utilisateur(self):
        ins = ('INSERT INTO regle (id, nom, definition, statut, auteur, cree_le, modifie_le, activee_par) '
               'VALUES (?, ?, ?, ?, ?, ?, ?, ?)')
        with self.assertRaises(sqlite3.IntegrityError):
            self.cx.execute(ins, ('r1', 'n', '{}', 'active', 'ia', T, T, None))
        self.cx.execute(ins, ('r2', 'n', '{}', 'proposee', 'ia', T, T, None))
        self.cx.execute(ins, ('r3', 'n', '{}', 'active', 'ia', T, T, 'utilisateur'))

    def test_operation_refuse_envoi_et_suppression(self):
        self.cx.execute("INSERT INTO passe_tri (id, regles, empreinte, etat, simulee_le) VALUES ('p', '[]', ?, 'simulee', ?)",
                        ('0' * 64, T))
        for action in ('envoyer', 'supprimer', 'transferer', 'corbeille'):
            with self.assertRaises(sqlite3.IntegrityError):
                self.cx.execute("INSERT INTO operation (id, passe_id, rang, message_id, regle_id, action, etat_avant, "
                                "etat_apres) VALUES (?, 'p', 1, 'm', 'r', ?, '{}', '{}')", ('o-' + action, action))

    def test_brouillon_envoye_seulement_par_l_utilisateur(self):
        self.cx.execute("INSERT INTO boite (id, nom_affiche, adresse, connecteur, cree_le) VALUES ('b', 'b', 'a@b.example', 'factice', ?)", (T,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.cx.execute("INSERT INTO brouillon (id, boite_id, auteur, statut, cree_le) VALUES ('d', 'b', 'ia', 'envoye', ?)", (T,))

    def test_cles_primaires_non_nulles(self):
        """SQLite admet NULL dans une cle primaire TEXT sans NOT NULL (comportement herite)."""
        nulles = []
        for (table,) in self.cx.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
            for c in self.cx.execute('PRAGMA table_info(%s)' % table):
                if c[5] > 0 and not c[3] and c[2].upper() != 'INTEGER':
                    nulles.append(table + '.' + c[1])
        self.assertEqual(nulles, [])

    def test_aucune_colonne_de_secret(self):
        colonnes = []
        for (table,) in self.cx.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
            colonnes += [c[1] for c in self.cx.execute('PRAGMA table_info(%s)' % table)]
        interdits = ('mot_de_passe', 'password', 'secret_valeur', 'jeton_clair', 'token')
        self.assertFalse([c for c in colonnes if any(i in c for i in interdits)], colonnes)
        self.assertIn('ref_secret', colonnes)


if __name__ == '__main__':
    unittest.main()
