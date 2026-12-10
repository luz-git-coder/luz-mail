# SPDX-License-Identifier: MIT
"""Base existante : migration du CHECK `prereglage` par recréation de `boite_imap`, copie de sûreté avant migration,
refus d'une version future sans rien écrire, refus d'une base qui porte une boîte d'un type retiré.
Contrat : `contrats/connecteur-boite.md` (« Base existante »).

AUCUN RÉSEAU : `setUpModule` refuse toute résolution autre que 127.0.0.1 ; `subprocess.run` du coffre interdit."""
from __future__ import annotations

import hashlib
import re
import socket
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mail.connecteurs import imap_smtp
from mail.lancer import assembler
from mail.services import SCHEMA, Services, migrer_prereglage
from socle import coffre as module_coffre
from socle import stockage
from socle.coffre import CoffreSession

_ORIGINAUX = {}
_RE_CHECK = re.compile(r"(CHECK \(prereglage IN \()([^)]*)(\))")


class ReseauInterdit(OSError):
    pass


def _garde(nom):
    original = getattr(socket, nom)

    def garde(hote, *args, **kwargs):
        h = hote[0] if isinstance(hote, tuple) else hote
        if h not in ('127.0.0.1', b'127.0.0.1'):
            raise ReseauInterdit('résolution refusée par le banc')
        return original(hote, *args, **kwargs)
    return garde


def setUpModule():
    for nom in ('getaddrinfo', 'gethostbyname', 'create_connection'):
        _ORIGINAUX[nom] = getattr(socket, nom)
        setattr(socket, nom, _garde(nom))


def tearDownModule():
    for nom, f in _ORIGINAUX.items():
        setattr(socket, nom, f)
    _ORIGINAUX.clear()


def interdit(*a, **k):
    raise AssertionError('trousseau touché')


def _schema_avec(dossier, nom, ids):
    """Texte de schema.sql dont SEUL le CHECK `prereglage` diffère (remplacement compté = 1)."""
    t = Path(SCHEMA).read_text(encoding='utf-8')
    assert len(_RE_CHECK.findall(t)) == 1
    p = Path(dossier, nom)
    p.write_text(_RE_CHECK.sub(lambda m: m.group(1) + ','.join("'%s'" % i for i in ids) + m.group(3), t),
                 encoding='utf-8')
    return p


def _ids_actuels():
    return re.findall(r"'([^']*)'", _RE_CHECK.search(Path(SCHEMA).read_text(encoding='utf-8')).group(2))


def _base_ancienne(chemin, dossier):
    """Base d'avant les 12 fournisseurs préréglés : CHECK = ('imap_generique', 'proton_bridge') ; 2 boîtes."""
    cx = stockage.ouvrir(chemin, _schema_avec(dossier, 'schema-ancien.sql', ('imap_generique', 'proton_bridge')))
    for i, (pre, hote, port, tls) in enumerate((('imap_generique', 'imap.exemple.invalid', 993, 'implicite'),
                                                ('proton_bridge', '127.0.0.1', 1143, 'starttls'))):
        cx.execute("INSERT INTO boite (id, nom_affiche, adresse, connecteur, cree_le) VALUES (?, ?, ?, 'imap_smtp', ?)",
                   ('b%d' % i, 'Boîte %d' % i, 'b%d@exemple.invalid' % i, '2026-12-08T12:00:00Z'))
        cx.execute('INSERT INTO boite_imap (boite_id, prereglage, hote, port, identifiant, tls, delai_s, '
                   'dossier_corbeille) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   ('b%d' % i, pre, hote, port, 'b%d@exemple.invalid' % i, tls, 30 + i, 'Corbeille' if i else None))
    return cx


def _lignes(cx):
    return cx.execute('SELECT * FROM boite_imap ORDER BY boite_id').fetchall()


def _sql_table(cx):
    return cx.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='boite_imap'").fetchone()[0]


def _ids_table(cx):
    return set(re.findall(r"'([^']*)'", _RE_CHECK.search(_sql_table(cx)).group(2)))


def _vidage(chemin):
    cx = sqlite3.connect('file:%s?mode=ro' % chemin, uri=True)
    try:
        return list(cx.iterdump())
    finally:
        cx.close()


def _sha(chemin):
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()


class _Garde(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.base = self.d / 'luz-mail.sqlite'
        g = mock.patch.object(module_coffre.subprocess, 'run', side_effect=interdit)
        g.start()
        self.addCleanup(g.stop)

    def _services(self):
        s = Services(self.base, self.d / 'journal', coffre=CoffreSession())
        self.addCleanup(s.fermer)
        return s


class TestMigration(_Garde):
    """CHECK `prereglage` étendu : base existante migrée par recréation (une transaction, colonnes nommées)."""

    def _ancienne_puis_actuelle(self):
        cx = _base_ancienne(self.base, self.tmp.name)
        avant = _lignes(cx)
        self.assertEqual(_ids_table(cx), {'imap_generique', 'proton_bridge'})   # contrôle positif : base « d'avant »
        cx.close()
        cx = stockage.ouvrir(self.base, SCHEMA)
        self.addCleanup(cx.close)
        return cx, avant

    def test_migration_conserve_les_lignes(self):
        cx, avant = self._ancienne_puis_actuelle()
        self.assertEqual(len(avant), 2)
        self.assertTrue(migrer_prereglage(cx))
        self.assertEqual(_lignes(cx), avant)                          # ligne à ligne, toutes les colonnes
        self.assertEqual(_ids_table(cx), set(_ids_actuels()))
        self.assertIsNone(cx.execute("SELECT 1 FROM sqlite_master WHERE name='boite_imap_b2'").fetchone())

    def test_migration_relancee_ne_change_rien(self):
        cx, _ = self._ancienne_puis_actuelle()
        self.assertTrue(migrer_prereglage(cx))
        apres = (_lignes(cx), _sql_table(cx))
        self.assertFalse(migrer_prereglage(cx))
        self.assertEqual((_lignes(cx), _sql_table(cx)), apres)

    def test_base_neuve_accepte_un_fournisseur_et_refuse_inconnu(self):
        cx = stockage.ouvrir(self.base, SCHEMA)
        self.addCleanup(cx.close)
        self.assertFalse(migrer_prereglage(cx))
        ordre = ('INSERT INTO boite_imap (boite_id, prereglage, hote, port, identifiant, tls) '
                 "VALUES (?, ?, 'h', 993, 'a@b.invalid', 'implicite')")
        for i in (0, 1):
            cx.execute("INSERT INTO boite (id, nom_affiche, adresse, connecteur, cree_le) VALUES (?, 'n', 'a@b.invalid', "
                       "'imap_smtp', 'x')", ('n%d' % i,))
        cx.execute(ordre, ('n0', 'gmail'))
        with self.assertRaises(sqlite3.IntegrityError):
            cx.execute(ordre, ('n1', 'inconnu'))
        self.assertEqual(cx.execute('SELECT prereglage FROM boite_imap').fetchall(), [('gmail',)])

    def test_inconnu_refuse_apres_migration(self):
        cx, _ = self._ancienne_puis_actuelle()
        self.assertTrue(migrer_prereglage(cx))
        with self.assertRaises(sqlite3.IntegrityError):
            cx.execute("UPDATE boite_imap SET prereglage = 'inconnu' WHERE boite_id = 'b0'")
        cx.execute("UPDATE boite_imap SET prereglage = 'gmail' WHERE boite_id = 'b0'")

    def test_migration_jouee_au_lancement(self):
        dossier = self.d / 'donnees'
        dossier.mkdir(mode=0o700)
        cx = _base_ancienne(dossier / 'luz-mail.sqlite', self.tmp.name)
        avant = _lignes(cx)
        cx.close()
        serveur, svc = assembler(dossier)
        self.addCleanup(serveur.server_close)
        self.addCleanup(svc.fermer)
        self.assertEqual(_lignes(svc.cx), avant)
        self.assertEqual(_ids_table(svc.cx), set(_ids_actuels()))

    def test_check_egal_aux_prereglages(self):
        self.assertEqual(set(_ids_actuels()), set(imap_smtp.PREREGLAGES))


class TestD6CopieDeSurete(_Garde):
    def test_copie_de_surete_identique_avant_migration(self):
        _base_ancienne(self.base, self.tmp.name).close()
        avant = _vidage(self.base)
        self._services()
        copies = sorted(self.d.glob('luz-mail.sqlite.avant-migration-*'))
        self.assertEqual(len(copies), 1, copies)
        self.assertEqual(Path(copies[0]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(_vidage(copies[0]), avant)                          # mêmes lignes, même schéma
        self.assertNotEqual(_vidage(self.base), avant)                       # contrôle positif : migrée

    def test_base_a_jour_pas_de_copie(self):
        self._services().fermer()
        self._services()
        self.assertEqual(list(self.d.glob('*.avant-migration-*')), [])

    def test_version_future_refusee_sans_rien_modifier(self):
        self._services().fermer()
        cx = sqlite3.connect(str(self.base))
        cx.execute("UPDATE meta SET valeur = '99' WHERE cle = 'version_contrat'")
        cx.commit()
        cx.close()
        avant = (_sha(self.base), sorted(p.name for p in self.d.iterdir()))
        with self.assertRaises(stockage.ErreurVersion):
            Services(self.base, self.d / 'journal', coffre=CoffreSession())
        self.assertEqual((_sha(self.base), sorted(p.name for p in self.d.iterdir())), avant)

    def test_coupure_au_milieu_base_d_avant_intacte(self):
        """Coupure SIMULÉE par une exception juste avant la suppression de l'ancienne table (un arrêt brutal du
        processus : ⚪ non essayé)."""
        _base_ancienne(self.base, self.tmp.name).close()
        cx = stockage.ouvrir(self.base, SCHEMA)
        avant = list(cx.iterdump())

        class Coupure(Exception):
            pass

        class Mandataire:
            def execute(self, sql, *a):
                if sql.startswith('DROP TABLE boite_imap'):
                    raise Coupure()
                return cx.execute(sql, *a)
        with self.assertRaises(Coupure):
            migrer_prereglage(Mandataire())
        cx.close()
        self.assertEqual(_vidage(self.base), avant)


class TestTypeRetire(_Garde):
    """Une base qui porte une boîte `microsoft_oauth` (type retiré de cette version, jamais publié) est traitée comme
    une version future : refusée AVANT toute écriture, avec un message clair."""

    def _base_avec_boite_retiree(self):
        ids = [i for i in _ids_actuels() if i != 'microsoft_oauth'] + ['microsoft_oauth']
        cx = stockage.ouvrir(self.base, _schema_avec(self.tmp.name, 'schema-avec-retire.sql', ids))
        cx.execute("INSERT INTO boite (id, nom_affiche, adresse, connecteur, cree_le) VALUES ('b0', 'B', 'a@b.invalid', "
                   "'imap_smtp', 'x')")
        cx.execute("INSERT INTO boite_imap (boite_id, prereglage, hote, port, identifiant, tls) VALUES "
                   "('b0', 'microsoft_oauth', 'imap.exemple.invalid', 993, 'a@b.invalid', 'implicite')")
        cx.commit()
        cx.execute('PRAGMA journal_mode = DELETE')
        cx.close()

    def test_boite_d_un_type_retire_refusee_sans_rien_modifier(self):
        self._base_avec_boite_retiree()
        (self.d / 'journal').mkdir(mode=0o700)               # comme une base déjà lancée
        avant = (_sha(self.base), sorted(p.name for p in self.d.iterdir()))
        with self.assertRaises(stockage.ErreurVersion) as e:
            Services(self.base, self.d / 'journal', coffre=CoffreSession())
        self.assertIn('Microsoft', str(e.exception))
        self.assertIn('rien n’a été modifié', str(e.exception))
        self.assertEqual((_sha(self.base), sorted(p.name for p in self.d.iterdir())), avant)
        self.assertEqual(list(self.d.glob('*.avant-migration-*')), [])

    def test_meme_base_sans_la_boite_retiree_s_ouvre(self):
        self._base_avec_boite_retiree()                                       # contrôle positif : seule la ligne gêne
        cx = sqlite3.connect(str(self.base))
        cx.execute("UPDATE boite_imap SET prereglage = 'gmail'")
        cx.commit()
        cx.close()
        self.assertEqual(self._services().cx.execute('SELECT prereglage FROM boite_imap').fetchall(), [('gmail',)])


class TestSecretGardeQuandLeTypeNeChangePas(_Garde):
    def test_meme_type_rien_d_oublie(self):
        s = self._services()
        ident = s.boite_creer({'prereglage': 'imap_generique', 'adresse': 'a@exemple.invalid',
                               'hote': 'imap.exemple.invalid', 'port': 993, 'tls': 'implicite',
                               'identifiant': 'a@exemple.invalid', 'hote_smtp': 'smtp.exemple.invalid',
                               'port_smtp': 587, 'mot_de_passe': 'mot-de-passe-du-banc'})['boite']['id']
        s.boite_modifier({'nom_affiche': 'Autre nom'}, id=ident)
        self.assertEqual(s.coffre.lire('boite:' + ident), 'mot-de-passe-du-banc')


if __name__ == '__main__':
    unittest.main()
