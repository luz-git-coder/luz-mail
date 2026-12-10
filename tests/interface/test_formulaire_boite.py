# SPDX-License-Identifier: MIT
"""Formulaire « Ajouter une boîte » corrigé après le premier essai réel.

1. Serveur : table domaine -> préréglage (`DOMAINES_PREREGLAGES`), domaines Microsoft non pris en charge, rendus par
   `GET /api/boites/prereglages` (contrat `http-routes.md`, `connecteur-boite.md` § Préréglages).
2. Page (structure) : adresse avant le fournisseur ; nom de connexion rangé dans « Réglages avancés » ; plus de
   « Nom d'utilisateur » visible ; boutons « Relever ».
3. Page (comportement) : parcours Node `parcours.cjs formulaire` contre le vrai serveur de démonstration."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mail.connecteurs import imap_smtp
from mail.gestion_boites import GestionBoites

RACINE = Path(__file__).resolve().parents[2]
HTML = (RACINE / 'mail' / 'web' / 'index.html').read_text(encoding='utf-8')


class TestDomaines(unittest.TestCase):
    def test_chaque_domaine_va_vers_un_prereglage_existant(self):
        self.assertTrue(imap_smtp.DOMAINES_PREREGLAGES)
        for d, pre in imap_smtp.DOMAINES_PREREGLAGES.items():
            self.assertIn(pre, imap_smtp.PREREGLAGES, d)
            self.assertNotEqual(pre, 'imap_generique', d)
            self.assertEqual(d, d.lower().strip(), d)
            self.assertFalse(imap_smtp.domaine_non_pris_en_charge(d), d)

    def test_domaines_attendus(self):
        t = imap_smtp.DOMAINES_PREREGLAGES
        self.assertEqual((t['gmail.com'], t['googlemail.com'], t['icloud.com'], t['me.com'], t['wanadoo.fr']),
                         ('gmail', 'gmail', 'icloud', 'icloud', 'orange'))
        for d in ('outlook.fr', 'hotmail.com', 'live.fr', 'msn.com', 'exemple.invalid', 'gandi.net'):
            self.assertNotIn(d, t)

    def test_microsoft(self):
        for d in ('outlook.fr', 'outlook.com', 'hotmail.co.uk', 'live.fr', 'msn.com', 'HOTMAIL.FR'):
            self.assertTrue(imap_smtp.domaine_non_pris_en_charge(d), d)
        for d in ('gmail.com', 'livebox.fr', 'outlook.exemple.invalid', 'msn.com.exemple.invalid', '', None):
            self.assertFalse(imap_smtp.domaine_non_pris_en_charge(d), d)

    def test_rendus_par_la_route(self):
        r = GestionBoites.prereglages(SimpleNamespace(coffre=None), {})
        self.assertEqual(r['domaines'], imap_smtp.DOMAINES_PREREGLAGES)
        self.assertEqual(r['domaines_non_pris_en_charge'], list(imap_smtp.DOMAINES_NON_PRIS_EN_CHARGE))

    def test_regle_serveur_gmail_inchangee_et_essai_dit(self):
        g = imap_smtp.PREREGLAGES['gmail']
        self.assertEqual(g['identifiant'], 'a_saisir')          # la page d'aide ne dit pas la forme : rien d'inventé
        self.assertIn('essayé le 08/12/2026 avec un vrai compte : adresse complète', g['consigne'])
        self.assertNotIn('essayé le', imap_smtp.PREREGLAGES['gmx']['consigne'])


class TestStructure(unittest.TestCase):
    def test_nom_de_connexion_dans_les_reglages_avances(self):
        avances = re.search(r'<details class="avances plein" id="boite-avances">(.*?)</details>', HTML, re.S).group(1)
        self.assertIn('id="ligne-identifiant"', avances)
        self.assertIn('id="boite-identifiant"', avances)
        self.assertIn('Nom de connexion, s’il diffère de l’adresse', avances)
        self.assertNotIn('Nom d’utilisateur', HTML)

    def test_adresse_d_abord(self):
        form = re.search(r'<form id="form-boite".*?</form>', HTML, re.S).group(0)
        self.assertLess(form.index('id="boite-adresse"'), form.index('id="boite-prereglage"'))
        self.assertLess(form.index('id="boite-microsoft"'), form.index('id="boite-mdp"'))
        micro = re.search(r'id="boite-microsoft"[^>]*>([^<]+)</p>', form).group(1)
        self.assertIn('non pris en charge', micro)
        self.assertIn('rien ne sera essayé ni ajouté', micro)

    def test_boutons_relever(self):
        for i in ('gerer-relever-tout', 'boite-relever-maintenant'):
            self.assertEqual(HTML.count('id="%s"' % i), 1, i)


class TestParcoursFormulaire(unittest.TestCase):
    def test_parcours_formulaire(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node absent : parcours NON contrôlé')
        from tests import session_http
        from tests.lanceur.test_serveur import demarrer
        from tests.interface.test_interface import WEB, arreter
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                r = subprocess.run([node, str(RACINE / 'tests' / 'interface' / 'parcours.cjs'), str(port), str(WEB / 'app.js'),
                                    str(WEB / 'index.html'), session_http.entete_cookie(port), 'formulaire'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                sortie = r.stdout.decode(errors='replace') + r.stderr.decode(errors='replace')
                self.assertEqual(r.returncode, 0, sortie)
                self.assertIn('PARCOURS FORMULAIRE COMPLET', sortie)
            finally:
                arreter(proc)


if __name__ == '__main__':
    unittest.main()
