# SPDX-License-Identifier: MIT
"""Deux instances dans le même navigateur, et une adresse d'ouverture rejouée.
VRAIS processus (`mail.lancer --demo`). Le « navigateur » est simulé comme un vrai : un magasin de cookies indexé par le
NOM seulement (un cookie ne tient pas compte du port), envoyé en entier à chaque serveur de 127.0.0.1.
Contrat : `contrats/http-routes.md` § « Session par cookie »."""
from __future__ import annotations

import os
import tempfile
import unittest

from tests import session_http as sh
from tests.integration.test_session import arreter
from tests.lanceur.test_serveur import demarrer

PHRASE = 'Cette adresse a déjà servi'


class Navigateur:
    """Magasin de cookies d'un navigateur pour 127.0.0.1 : {nom: valeur}, sans le port."""

    def __init__(self):
        self.cookies = {}

    def entetes(self, extra=None):
        h = dict(extra or {})
        if self.cookies:
            h['Cookie'] = '; '.join('%s=%s' % kv for kv in self.cookies.items())
        return h

    def get(self, port, chemin, extra=None):
        statut, rep, contenu, _ = sh.requete_brute(port, 'GET', chemin, entetes=self.entetes(extra))
        for nom, valeur in rep:
            if nom.lower() == 'set-cookie':
                cle, _, val = valeur.split(';')[0].strip().partition('=')
                self.cookies[cle] = val
        return statut, rep, contenu


def entete(rep, nom):
    return [v for k, v in rep if k.lower() == nom.lower()]


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestDeuxInstances(unittest.TestCase):
    def setUp(self):
        self.tmps = [tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()]
        self.procs = []
        for t in self.tmps:
            self.procs.append(demarrer(t.name, demo=True, ouvrir=False))

    def tearDown(self):
        for proc, port in self.procs:
            arreter(proc, port)
        for t in self.tmps:
            t.cleanup()

    def test_deux_instances_ne_se_deconnectent_pas(self):
        nav = Navigateur()
        (pa, a), (pb, b) = self.procs
        self.assertEqual(nav.get(a, '/ouvrir?n=' + pa.nonce)[0], 303)
        self.assertEqual(nav.get(a, '/api/etat')[0], 200)
        self.assertEqual(nav.get(b, '/ouvrir?n=' + pb.nonce)[0], 303)
        self.assertEqual(nav.get(b, '/api/etat')[0], 200)
        self.assertEqual(nav.get(a, '/api/etat')[0], 200, 'ouvrir B a déconnecté A')
        self.assertEqual(sorted(nav.cookies), sorted(['luz_mail_session_%d' % a, 'luz_mail_session_%d' % b]))

    def test_ancien_nom_refuse(self):
        nav = Navigateur()
        pa, a = self.procs[0]
        nav.get(a, '/ouvrir?n=' + pa.nonce)
        (valeur,) = nav.cookies.values()
        statut, _, _, _ = sh.requete_brute(a, 'GET', '/api/etat', entetes={'Cookie': 'luz_mail_session=' + valeur})
        self.assertEqual(statut, 401)

    def test_adresse_rejouee_avec_session_redirige(self):
        nav = Navigateur()
        pa, a = self.procs[0]
        nav.get(a, '/ouvrir?n=' + pa.nonce)
        avant = dict(nav.cookies)
        for n in (pa.nonce, 'faux' * 10):
            statut, rep, contenu = nav.get(a, '/ouvrir?n=' + n)
            self.assertEqual((statut, entete(rep, 'Location'), entete(rep, 'Set-Cookie')), (303, ['/'], []), n[:6])
        self.assertEqual(nav.cookies, avant)
        self.assertEqual(nav.get(a, '/api/etat')[0], 200)

    def test_adresse_rejouee_sans_session_page_claire(self):
        nav = Navigateur()
        pa, a = self.procs[0]
        nav.get(a, '/ouvrir?n=' + pa.nonce)
        autre = Navigateur()      # autre navigateur, ou cookie de l'instance B seulement
        autre.cookies['luz_mail_session_%d' % self.procs[1][1]] = nav.cookies['luz_mail_session_%d' % a]
        for qui, n in ((Navigateur(), pa.nonce), (autre, pa.nonce), (Navigateur(), 'faux' * 10), (Navigateur(), '')):
            statut, rep, page = qui.get(a, '/ouvrir?n=' + n if n else '/ouvrir')
            self.assertEqual(statut, 403)
            self.assertEqual(entete(rep, 'Content-Type'), ['text/html; charset=utf-8'])
            self.assertEqual(entete(rep, 'X-Frame-Options'), ['DENY'])
            self.assertEqual(entete(rep, 'Set-Cookie'), [])
            texte = page.decode('utf-8')
            self.assertIn(PHRASE, texte)
            for interdit in ('{', 'ouverture_refusee', 'erreur', pa.nonce):
                self.assertNotIn(interdit, texte)


if __name__ == '__main__':
    unittest.main()
