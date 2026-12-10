# SPDX-License-Identifier: MIT
"""Règles du code, contrôlées statiquement :
1. sans IA : aucun module de l'application n'importe une prise IA ;
2. sans réseau sortant : aucun module de `mail/` ni `socle/` n'importe un client réseau ;
3. licence : chaque fichier porte l'en-tête SPDX MIT (LICENSE excepté), compte dit en clair."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
CODE = [p for d in ('mail', 'socle') for p in (RACINE / d).rglob('*.py') if '__pycache__' not in p.parts]
INTERDITS_IA = ('socle.mcp', 'mail.ia', 'mail.outils_ia', 'mail.prise_ia', 'anthropic', 'openai')
# Exception nommée : la prise IA elle-même (processus À PART, lancé par le client d'IA) peut
# importer le transport MCP ; aucun module de l'application ne l'importe, elle (contrôle ci-dessous).
EXCEPTIONS_IA = {'mail/prise_ia.py': ('socle.mcp',),
                 # Exception nommée : le moteur de discussion par
                 # clé d'API réutilise les outils de la prise (lecture et proposition seulement) ; aucun SDK d'éditeur.
                 'mail/assistant_api.py': ('mail.prise_ia', 'socle.mcp')}
INTERDITS_RESEAU = ('imaplib', 'smtplib', 'poplib', 'urllib.request', 'http.client', 'socket', 'ssl', 'ftplib')
# Exceptions nommées : seuls ces fichiers parlent au réseau, et seulement par ces modules.
EXCEPTIONS_RESEAU = {'mail/connecteurs/imap_smtp.py': ('imaplib', 'ssl', 'socket'),
                     # Exception nommée : l'envoi SMTP, SEUL fichier qui importe smtplib.
                     'mail/connecteurs/envoi_smtp.py': ('smtplib', 'ssl'),
                     # Exception nommée : le client de l'assistant par
                     # clé d'API, SEUL fichier qui parle à un service d'IA (http.client sur TLS vérifié, hôte saisi ou 127.0.0.1).
                     'mail/client_ia.py': ('http.client', 'ssl')}
INTERDITS_SYSTEME = ('subprocess', 'ctypes')
# Exception nommée : le coffre des secrets (contrats/coffre.md)
# est le SEUL fichier autorisé à lancer un processus (l'outil du trousseau) ou à charger une bibliothèque native.
EXCEPTIONS_SYSTEME = {'socle/coffre.py': ('subprocess', 'ctypes')}


def permis_systeme(chemin, nom):
    rel = chemin.relative_to(RACINE).as_posix()
    return vise(nom, EXCEPTIONS_SYSTEME.get(rel, ()))


def permis(chemin, nom):
    rel = chemin.relative_to(RACINE).as_posix()
    return vise(nom, EXCEPTIONS_RESEAU.get(rel, ()))


def imports(chemin):
    noms = []
    for n in ast.walk(ast.parse(chemin.read_text(encoding='utf-8'))):
        if isinstance(n, ast.Import):
            noms += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            noms.append(n.module or '')
    return noms


def vise(nom, interdits):
    return any(nom == i or nom.startswith(i + '.') for i in interdits)


class TestReglesDuLot(unittest.TestCase):
    def test_code_present(self):
        self.assertGreaterEqual(len(CODE), 12)

    def test_sans_ia(self):
        fautifs = [(str(p), n) for p in CODE for n in imports(p) if vise(n, INTERDITS_IA)
                   and not vise(n, EXCEPTIONS_IA.get(p.relative_to(RACINE).as_posix(), ()))]
        self.assertEqual(fautifs, [])

    def test_exception_ia_bornee(self):
        # l'exception ne couvre que la prise, et pas les SDK d'éditeurs ; la sonde reconnaît bien la prise
        self.assertEqual(sorted(EXCEPTIONS_IA), ['mail/assistant_api.py', 'mail/prise_ia.py'])
        self.assertTrue(vise('mail.prise_ia', INTERDITS_IA))
        self.assertFalse(vise('anthropic', EXCEPTIONS_IA['mail/prise_ia.py']))
        for sdk in ('anthropic', 'openai'):
            self.assertFalse(vise(sdk, EXCEPTIONS_IA['mail/assistant_api.py']))
        self.assertTrue((RACINE / 'mail' / 'prise_ia.py').is_file())

    def test_sans_reseau_sortant(self):
        fautifs = [(str(p), n) for p in CODE for n in imports(p)
                   if vise(n, INTERDITS_RESEAU) and not permis(p, n)]
        self.assertEqual(fautifs, [])

    def test_exception_reseau_bornee(self):
        # l'exception ne couvre qu'un fichier, et pas l'envoi
        self.assertEqual(sorted(EXCEPTIONS_RESEAU), ['mail/client_ia.py', 'mail/connecteurs/envoi_smtp.py',
                                                     'mail/connecteurs/imap_smtp.py'])
        for module in ('urllib.request', 'socket', 'smtplib', 'imaplib'):
            self.assertFalse(permis(RACINE / 'mail/client_ia.py', module))
        self.assertTrue(permis(RACINE / 'mail/connecteurs/envoi_smtp.py', 'smtplib'))
        self.assertFalse(permis(RACINE / 'mail/connecteurs/envoi_smtp.py', 'imaplib'))
        self.assertFalse(permis(RACINE / 'mail/brouillons.py', 'smtplib'))
        self.assertFalse(permis(RACINE / 'mail/connecteurs/imap_smtp.py', 'smtplib'))
        self.assertFalse(permis(RACINE / 'mail/services.py', 'imaplib'))

    def test_sans_processus_ni_natif(self):
        fautifs = [(str(p), n) for p in CODE for n in imports(p)
                   if vise(n, INTERDITS_SYSTEME) and not permis_systeme(p, n)]
        self.assertEqual(fautifs, [])

    def test_exception_systeme_bornee(self):
        self.assertEqual(list(EXCEPTIONS_SYSTEME), ['socle/coffre.py'])
        self.assertTrue(permis_systeme(RACINE / 'socle/coffre.py', 'subprocess'))
        self.assertFalse(permis_systeme(RACINE / 'mail/services.py', 'subprocess'))
        self.assertTrue(vise('ctypes.util', INTERDITS_SYSTEME))   # contrôle positif de la sonde

    def test_sonde_reseau_mord(self):
        # contrôle positif : la sonde reconnaît bien un import réseau
        self.assertTrue(vise('urllib.request', INTERDITS_RESEAU))
        self.assertTrue(vise('imaplib', INTERDITS_RESEAU))

    def test_entete_spdx_partout(self):
        fichiers = [p for p in RACINE.rglob('*') if p.is_file() and '__pycache__' not in p.parts
                    and '.git' not in p.relative_to(RACINE).parts and p.name not in ('LICENSE', '.DS_Store')
                    and p.suffix != '.mp4']
        sans = [str(p.relative_to(RACINE)) for p in fichiers
                if 'SPDX-License-Identifier: MIT' not in p.read_text(encoding='utf-8', errors='replace')[:400]]
        self.assertEqual(sans, [], '%d fichiers sans en-tête sur %d' % (len(sans), len(fichiers)))


if __name__ == '__main__':
    unittest.main()
