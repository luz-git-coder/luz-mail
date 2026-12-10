# SPDX-License-Identifier: MIT
"""Session par cookie, en VRAI processus (`mail.lancer --demo`) sauf un essai en processus
(dossier web de test). Contrat : `contrats/http-routes.md` § « Session par cookie »."""
from __future__ import annotations

import json
import os
import re
import signal
import tempfile
import threading
import unittest
from pathlib import Path

from tests import session_http as sh
from tests.lanceur.test_serveur import RACINE, demarrer

HEX64 = re.compile(rb'[0-9a-fA-F]{64}')


def arreter(proc, port):
    if proc.poll() is None:
        os.kill(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
    proc.stdout.close()
    proc.stderr.close()
    sh.oublier(port)


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestSessionCookie(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proc, self.port = demarrer(self.tmp.name, demo=True, ouvrir=False)

    def tearDown(self):
        arreter(self.proc, self.port)
        self.tmp.cleanup()

    def brute(self, methode, chemin, corps=None, entetes=None):
        statut, rep, contenu, envoyes = sh.requete_brute(self.port, methode, chemin, corps, entetes)
        if 'Cookie' not in (entetes or {}):
            self.assertNotIn('cookie', [k.lower() for k in envoyes])   # preuve : aucun cookie envoyé
        return statut, rep, contenu

    def sans_cookie_401(self):
        cas = [('GET', '/', None), ('GET', '/app.js', None), ('GET', '/style.css', None), ('GET', '/favicon.ico', None),
               ('GET', '/api/etat', None), ('GET', '/api/messages', None), ('POST', '/api/tri/simuler', {}),
               ('POST', '/api/donnees/effacer', {'confirmation': 'EFFACER'})]
        for methode, chemin, corps in cas:
            statut, _, contenu = self.brute(methode, chemin, corps, dict(sh.ECRITURE) if methode == 'POST' else None)
            self.assertEqual(statut, 401, (methode, chemin))
            if chemin != '/':
                self.assertEqual(json.loads(contenu)['erreur'], 'session_absente', chemin)
        return len(cas)

    def test_sans_cookie_tout_est_401(self):
        self.assertEqual(self.sans_cookie_401(), 8)
        statut, rep, page = self.brute('GET', '/')
        self.assertIn('Ouvrez Luz Mail depuis son lanceur'.encode(), page)
        self.assertIn(b'<p lang="en">Open Luz Mail from its launcher.</p>', page)
        self.assertNotRegex(page, HEX64)
        self.assertNotIn(self.proc.nonce.encode(), page)
        self.assertIn(('Content-Type', 'text/html; charset=utf-8'), rep)
        # faux cookie, cookie exotique (non ASCII) : 401, jamais 500
        for valeur in ('luz_mail_session=' + 'a' * 43, 'luz_mail_session=été', 'autre=1', 'luz_mail_session'):
            self.assertEqual(self.brute('GET', '/api/etat', entetes={'Cookie': valeur})[0], 401, valeur)

    def test_nonce_faux_puis_vrai_puis_rejoue(self):
        for mauvais in ('x' * 43, '%C3%A9', '', self.proc.nonce[:-1], self.proc.nonce + '&n=' + self.proc.nonce):
            self.assertEqual(sh.ouvrir(self.port, mauvais)[0], 403, mauvais)
        self.assertEqual(self.brute('GET', '/ouvrir')[0], 403)                     # n absent
        # aucun nonce faux n'a consommé le vrai
        statut, rep, _ = sh.ouvrir(self.port, self.proc.nonce)
        self.assertEqual(statut, 303)
        self.assertIn(('Location', '/'), rep)
        valeur, attributs = sh.cookie_de(rep, self.port)
        self.assertTrue(valeur and re.fullmatch(r'[A-Za-z0-9_\-]{40,}', valeur))
        self.assertEqual(sorted(attributs), ['httponly', 'path=/', 'samesite=strict'])
        self.assertEqual(sh.ouvrir(self.port, self.proc.nonce)[0], 403)            # rejoué
        c = {'Cookie': sh.nom_cookie(self.port) + '=' + valeur}
        for chemin in ('/', '/app.js', '/api/etat', '/api/regles'):
            self.assertEqual(self.brute('GET', chemin, entetes=c)[0], 200, chemin)
        self.assertEqual(self.brute('GET', '/api/etat', entetes={'Cookie': 'theme=x; %s=%s; y=z' % (sh.nom_cookie(self.port), valeur)})[0],
                         200)

    def test_ecriture_exige_x_luz_requete(self):
        valeur = sh.ouvrir_session(self.port, self.proc.nonce)
        c = {'Cookie': sh.nom_cookie(self.port) + '=' + valeur}
        for h in ({}, {'X-Luz-Requete': '0'}, {'X-Luz-Requete': '1 '}, {'X-Luz-Jeton': 'f' * 64}):
            statut, _, contenu = self.brute('POST', '/api/tri/simuler', {}, dict(c, **h))
            self.assertEqual((statut, json.loads(contenu)['erreur']), (403, 'requete_refusee'), h)
        self.assertEqual(self.brute('POST', '/api/reglages', {'theme': 'clair'}, dict(c, **sh.ECRITURE))[0], 200)
        # contrôles d'hôte et d'origine gardés, AVANT le cookie
        self.assertEqual(self.brute('GET', '/api/etat', entetes=dict(c, Host='ailleurs.example'))[0], 421)
        self.assertEqual(self.brute('POST', '/api/tri/simuler', {}, dict(c, Origin='http://ailleurs.example',
                                                                         **sh.ECRITURE))[0], 403)
        self.assertEqual(self.brute('GET', '/ouvrir?n=' + self.proc.nonce, entetes={'Host': 'ailleurs.example'})[0], 421)

    def test_page_sans_jeton_et_nonce_hors_fichiers(self):
        valeur = sh.ouvrir_session(self.port, self.proc.nonce)
        statut, _, page = self.brute('GET', '/', entetes={'Cookie': sh.nom_cookie(self.port) + '=' + valeur})
        self.assertEqual(statut, 200)
        self.assertNotIn(valeur.encode(), page)
        self.assertNotIn(self.proc.nonce.encode(), page)
        self.assertNotRegex(page, HEX64)
        self.assertEqual(self.brute('POST', '/api/reglages', {'theme': 'sombre'},
                                    {'Cookie': sh.nom_cookie(self.port) + '=' + valeur, 'X-Luz-Requete': '1'})[0], 200)
        # le nonce et le cookie n'entrent dans aucun fichier du dossier de données ; `port` = le port seul
        self.assertEqual(Path(self.tmp.name, 'port').read_text(), str(self.port))
        for f in Path(self.tmp.name).rglob('*'):
            if f.is_file():
                contenu = f.read_bytes()
                self.assertNotIn(self.proc.nonce.encode(), contenu, str(f))
                self.assertNotIn(valeur.encode(), contenu, str(f))

    def test_second_lancement_invalide_l_ancien_cookie(self):
        ancien_nonce = self.proc.nonce
        valeur = sh.ouvrir_session(self.port, ancien_nonce)
        c = {'Cookie': sh.nom_cookie(self.port) + '=' + valeur}
        self.assertEqual(self.brute('GET', '/api/etat', entetes=c)[0], 200)
        port = self.port
        arreter(self.proc, port)
        self.proc, self.port = demarrer(self.tmp.name, demo=True, ouvrir=False, port=port)
        self.assertEqual(self.port, port)
        self.assertNotEqual(self.proc.nonce, ancien_nonce)
        self.assertEqual(self.brute('GET', '/api/etat', entetes=c)[0], 401)
        self.assertEqual(sh.ouvrir(self.port, ancien_nonce)[0], 403)
        self.assertEqual(sh.ouvrir(self.port, self.proc.nonce)[0], 303)


class TestPageServieTelleQuelle(unittest.TestCase):
    """En processus, dossier web DE TEST : un ancien gabarit `__LUZ_JETON__` est servi tel quel (aucune substitution)."""

    def test_aucune_substitution(self):
        from socle.http_local import ServeurLocal
        with tempfile.TemporaryDirectory() as d:
            web = Path(d, 'web')
            web.mkdir()
            (web / 'index.html').write_text('<meta name="luz-jeton" content="__LUZ_JETON__">', encoding='utf-8')
            s = ServeurLocal(object(), d, (), web, {})
            fil = threading.Thread(target=s.serve_forever, daemon=True)
            fil.start()
            try:
                valeur = sh.ouvrir_session(s.server_port, s.nonce)
                statut, page = sh.requete(s.server_port, 'GET', '/')
                self.assertEqual((statut, page), (200, b'<meta name="luz-jeton" content="__LUZ_JETON__">'))
                self.assertNotIn(valeur.encode(), page)
            finally:
                s.shutdown()
                s.server_close()
                sh.oublier(s.server_port)

    def test_source_sans_ancien_jeton(self):
        source = (RACINE / 'socle' / 'http_local.py').read_text(encoding='utf-8')
        for mot in ('__LUZ_JETON__', 'X-Luz-Jeton', 'self.jeton'):
            self.assertNotIn(mot, source)


if __name__ == '__main__':
    unittest.main()
