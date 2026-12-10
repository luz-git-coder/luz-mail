# SPDX-License-Identifier: MIT
"""Tests de `socle/coffre.py` SANS le vrai trousseau : l'outil est remplacé par `faux_trousseau.py` (injecté par
`commande=`). Le secret (en clair ET sous ses formes hexadécimales) doit être absent des arguments, de
l'environnement de l'enfant, des journaux, des sorties et des messages d'erreur."""
from __future__ import annotations

import io
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from socle import coffre

ICI = Path(__file__).resolve().parent
RACINE = ICI.parents[1]
SECRET = 'Mdp-factice-é"\' ;x\ndelete-keychain'   # factice ; guillemets, saut de ligne et accent exprès
FORMES = (SECRET, SECRET.encode('utf-8').hex(), SECRET.encode('utf-8').hex().encode('ascii').hex(),
          'Mdp-factice')


class Banc(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp(prefix='luz-coffre-'))
        shutil.copy(ICI / 'faux_trousseau.py', self.dossier / 'faux_trousseau.py')
        self.commande = (sys.executable, '-I', '-B', str(self.dossier / 'faux_trousseau.py'))
        self.journal = io.StringIO()
        self.gestionnaire = logging.StreamHandler(self.journal)
        racine = logging.getLogger()
        self.niveau = racine.level
        racine.addHandler(self.gestionnaire)
        racine.setLevel(logging.DEBUG)

    def tearDown(self):
        racine = logging.getLogger()
        racine.removeHandler(self.gestionnaire)
        racine.setLevel(self.niveau)
        for f in sorted(self.dossier.iterdir()):
            f.unlink()
        self.dossier.rmdir()

    def mode(self, m):
        (self.dossier / 'mode.txt').write_text(m, encoding='utf-8')

    def coffre(self, **o):
        return coffre.CoffreTrousseau(service='luz-mail', commande=self.commande, **o)

    def appels(self):
        f = self.dossier / 'appels.jsonl'
        return [json.loads(l) for l in f.read_text(encoding='utf-8').splitlines()] if f.exists() else []

    def sans_secret(self, texte, ou):
        for forme in FORMES:
            self.assertNotIn(forme, texte, 'forme du secret trouvée dans %s' % ou)


class TestTrousseauFaux(Banc):
    def test_aller_retour(self):
        c = self.coffre(garder_en_memoire=False)
        c.ranger('boite:1', SECRET)
        self.assertTrue(c.existe('boite:1'))
        self.assertEqual(c.lire('boite:1'), SECRET)
        self.assertTrue(c.oublier('boite:1'))
        self.assertFalse(c.existe('boite:1'))
        with self.assertRaises(coffre.SecretAbsent):
            c.lire('boite:1')
        self.assertFalse(c.oublier('boite:1'))

    def test_secret_jamais_en_argument_ni_environnement(self):
        c = self.coffre(garder_en_memoire=False)
        c.ranger('boite:1', SECRET)
        c.lire('boite:1')
        appels = self.appels()
        self.assertGreaterEqual(len(appels), 4)
        for a in appels:
            self.sans_secret(json.dumps(a['argv']), 'argv')
            self.sans_secret(json.dumps(a['env']), 'environnement')
            self.assertNotIn('LUZ', ''.join(a['env']))
        # contrôle positif : le secret est bien passé, sur l'entrée standard, en hexadécimal, après -T ""
        ajout = [a for a in appels if a['argv'] == ['-i']]
        self.assertEqual(len(ajout), 1)
        self.assertIn(FORMES[2], ajout[0]['stdin'])
        self.assertIn('-T "" -X ', ajout[0]['stdin'])
        self.assertEqual(ajout[0]['stdin'].count('\n'), 1)
        etat = json.loads((self.dossier / 'etat.json').read_text(encoding='utf-8'))
        self.assertEqual([v['T'] for v in etat.values()], [''])

    def test_environnement_ferme(self):
        os.environ['LUZ_TEMOIN_HERITE'] = 'temoin'
        try:
            self.coffre().existe('boite:1')
        finally:
            del os.environ['LUZ_TEMOIN_HERITE']
        self.assertNotIn('LUZ_TEMOIN_HERITE', self.appels()[0]['env'])
        self.assertEqual(self.appels()[0]['env'].get('PATH'), '/usr/bin:/bin')

    def test_outil_bavard_message_fixe(self):
        c = self.coffre(garder_en_memoire=False)
        c.ranger('boite:1', SECRET)
        sortie, erreur = io.StringIO(), io.StringIO()
        with redirect_stdout(sortie), redirect_stderr(erreur):
            for mode, geste in (('echo-ajout', lambda: c.ranger('boite:2', SECRET)),
                                ('echo', lambda: c.lire('boite:1'))):
                self.mode(mode)
                with self.assertRaises(coffre.CoffreErreur) as e:
                    geste()
                trace = ''.join(traceback.format_exception(type(e.exception), e.exception,
                                                           e.exception.__traceback__))
                self.sans_secret(str(e.exception), 'message')
                self.sans_secret(trace, 'trace')
                self.assertIsNone(e.exception.__cause__)
        self.sans_secret(sortie.getvalue() + erreur.getvalue(), 'sorties')
        self.sans_secret(self.journal.getvalue(), 'journal')
        # contrôle positif : l'ajout bavard a bien reçu (et recopié) le secret
        self.assertEqual(sum(FORMES[2] in a['stdin'] for a in self.appels() if a['argv'] == ['-i']), 2)

    def test_delai_depasse(self):
        c = self.coffre(garder_en_memoire=False, delai_lecture=1)
        c.ranger('boite:1', SECRET)
        self.mode('attente')
        with self.assertRaises(coffre.LectureRefusee) as e:
            c.lire('boite:1')
        self.assertIsNone(e.exception.__cause__)
        self.assertTrue(e.exception.__suppress_context__)

    def test_lecture_refusee(self):
        c = self.coffre(garder_en_memoire=False)
        c.ranger('boite:1', SECRET)
        self.mode('refus')
        with self.assertRaises(coffre.LectureRefusee):
            c.lire('boite:1')

    def test_ajout_qui_ment_est_detecte(self):
        self.mode('ajout-ko')
        with self.assertRaises(coffre.CoffreErreur):
            self.coffre().ranger('boite:1', SECRET)

    def test_memoire_du_lancement(self):
        c = self.coffre(garder_en_memoire=True)
        c.ranger('boite:1', SECRET)
        n = len(self.appels())
        self.assertEqual(c.lire('boite:1'), SECRET)
        self.assertEqual(len(self.appels()), n)          # pas de 2ᵉ passage par le système
        c2 = self.coffre(garder_en_memoire=False)
        c2.lire('boite:1')
        c2.lire('boite:1')
        lectures = [a for a in self.appels() if '-w' in a['argv']]
        self.assertEqual(len(lectures), 2)                # chaque lecture repasse par le système
        c.oublier('boite:1')
        with self.assertRaises(coffre.SecretAbsent):
            c.lire('boite:1')                             # la mémoire est vidée par `oublier`

    def test_repr_sans_secret(self):
        c = self.coffre()
        c.ranger('boite:1', SECRET)
        self.sans_secret(repr(c), 'repr')

    def test_outil_absent(self):
        c = coffre.CoffreTrousseau(commande=(str(self.dossier / 'absent'),))
        with self.assertRaises(coffre.CoffreErreur):
            c.existe('boite:1')


class TestNoms(Banc):
    MAUVAIS = ('x\ndelete-keychain', 'x\n', 'x y', 'x"', "x'", 'X', '', '-s', 'a' * 65, 'é', None, 3,
               'x;rm', 'x\t', 'x\r')

    def test_noms_refuses_avant_tout_appel(self):
        for c in (self.coffre(), coffre.CoffreSession()):
            for nom in self.MAUVAIS:
                for geste in (lambda: c.ranger(nom, 'v'), lambda: c.lire(nom), lambda: c.oublier(nom)):
                    with self.assertRaises(coffre.NomRefuse, msg=repr(nom)):
                        geste()
        self.assertEqual(self.appels(), [])

    def test_noms_acceptes(self):
        for nom in ('boite:1', 'ia:anthropic', 'a', 'x.y_z-1', 'a' * 64):
            self.assertEqual(coffre.valider_nom(nom), nom)

    def test_services(self):
        for s in ('luz-mail', 'luz-mail-essai-2015', 'luz-mail-essai-20261207201500'):
            self.assertEqual(coffre.valider_service(s), s)
        for s in ('luz', 'luz-mail\n', 'luz-mail -T x', 'luz-mail-essai-', 'luz-mail-essai-12', 'autre'):
            with self.assertRaises(coffre.NomRefuse):
                coffre.valider_service(s)

    def test_secrets_refuses(self):
        c = coffre.CoffreSession()
        for s in ('', None, 'a\x00b', 'a' * 4097, b'octets'):
            with self.assertRaises(coffre.SecretRefuse):
                c.ranger('boite:1', s)


class TestSession(unittest.TestCase):
    def test_rien_sur_le_disque(self):
        avant = os.getcwd()
        vide = tempfile.mkdtemp(prefix='luz-coffre-session-')
        try:
            os.chdir(vide)
            c = coffre.CoffreSession()
            self.assertEqual(c.moteur, 'session')
            with self.assertRaises(coffre.SecretAbsent):
                c.lire('boite:1')            # au lancement : rien, la page doit redemander
            c.ranger('boite:1', SECRET)
            self.assertTrue(c.existe('boite:1'))
            self.assertEqual(c.lire('boite:1'), SECRET)
            self.assertNotIn(SECRET, repr(c))
            self.assertTrue(c.oublier('boite:1'))
            self.assertFalse(c.existe('boite:1'))
            with self.assertRaises(coffre.SecretAbsent):
                c.lire('boite:1')
            self.assertEqual(os.listdir(vide), [])
        finally:
            os.chdir(avant)
            os.rmdir(vide)

    def test_nouvelle_session_vide(self):
        a = coffre.CoffreSession()
        a.ranger('boite:1', 'v')
        with self.assertRaises(coffre.SecretAbsent):
            coffre.CoffreSession().lire('boite:1')

    def test_choix_du_moteur(self):
        self.assertEqual(coffre.choisir_moteur('linux'), 'session')
        self.assertEqual(coffre.choisir_moteur('win32'), 'session')
        self.assertEqual(coffre.choisir_moteur('darwin', outil='/chemin/absent'), 'session')
        self.assertIsInstance(coffre.ouvrir(plateforme='linux'), coffre.CoffreSession)
        if sys.platform == 'darwin':
            self.assertEqual(coffre.choisir_moteur('darwin'), 'trousseau-macos')
            self.assertIsInstance(coffre.ouvrir(plateforme='darwin'), coffre.CoffreTrousseau)


class TestProcessusEnfant(Banc):
    """Le plus fort : un VRAI processus qui utilise le coffre avec un outil bavard ; on lit tout ce qu'il émet
    (descripteurs 1 et 2, pas seulement sys.stdout)."""

    def test_sorties_du_processus(self):
        self.mode('echo-ajout')
        script = ('import sys, traceback\n'
                  'from socle import coffre\n'
                  'c = coffre.CoffreTrousseau(commande=tuple(sys.argv[2:]))\n'
                  'try:\n'
                  '    c.ranger("boite:1", sys.argv[1])\n'
                  'except coffre.CoffreErreur:\n'
                  '    traceback.print_exc()\n'
                  '    raise\n')
        fini = subprocess.run([sys.executable, '-I', '-B', '-c', 'import sys; sys.path.insert(0, %r)\n' % str(RACINE)
                               + script, SECRET] + list(self.commande),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        tout = fini.stdout.decode('utf-8', 'replace') + fini.stderr.decode('utf-8', 'replace')
        self.assertNotEqual(fini.returncode, 0)
        self.assertIn('CoffreErreur', tout)              # contrôle positif : l'erreur a bien été imprimée
        for forme in FORMES[1:]:                         # FORMES[0] est dans l'argv du témoin lui-même, pas ici
            self.assertNotIn(forme, tout)
        self.assertNotIn('Mdp-factice', tout)
        ajout = [a for a in self.appels() if a['argv'] == ['-i']]
        self.assertEqual(len(ajout), 1)                  # contrôle positif : le secret a bien été envoyé
        self.assertIn(FORMES[2], ajout[0]['stdin'])


if __name__ == '__main__':
    unittest.main()
