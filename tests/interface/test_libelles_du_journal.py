# SPDX-License-Identifier: MIT
"""Chaque événement que l'application écrit au journal a une phrase dans la page : aucune ligne « Événement de
l'application » pour un geste ordinaire (tri, corbeille, envoi, assistant)."""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
APP = RACINE / 'mail' / 'web' / 'app.js'

# Noms composés à l'exécution (préfixe + statut) : listés ici, chacun vérifié comme les autres.
COMPOSES = {'operation_appliquee', 'operation_a_rapprocher', 'operation_echec', 'operation_conflit'}


def libelles_de_la_page():
    source = APP.read_text(encoding='utf-8')
    bloc = re.search(r'\nconst EVENEMENTS = \{(.*?)\n\};', source, re.S).group(1)
    return set(re.findall(r'(\w+):', bloc))


def constantes(noeud):
    """Les noms que l'expression peut valoir : une chaîne, ou les deux branches d'un `a if … else b`."""
    if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
        return {noeud.value}
    if isinstance(noeud, ast.IfExp):
        return constantes(noeud.body) | constantes(noeud.orelse)
    return set()


def evenements_ecrits():
    ecrits = set(COMPOSES)
    for fichier in sorted((RACINE / 'mail').rglob('*.py')):
        arbre = ast.parse(fichier.read_text(encoding='utf-8'))
        for n in ast.walk(arbre):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.args:
                if n.func.attr == '_noter' and not (len(n.args) > 1 and isinstance(n.args[0], ast.Name)
                                                    and n.args[0].id == 'cx'):
                    ecrits |= constantes(n.args[0])
                elif n.func.attr == '_enregistrer_passe' and len(n.args) > 2:
                    ecrits |= constantes(n.args[2])
            if (fichier.name == 'prise_ia.py' and isinstance(n, ast.FunctionDef)
                    and re.fullmatch(r'_(lister|lire|proposer)_\w+', n.name)
                    and [a.arg for a in n.args.args[:3]] == ['self', 'cx', 'confiees']):
                ecrits.add('assistant' + n.name)
    ecrits.discard('cx')
    return ecrits


class TestLibellesDuJournal(unittest.TestCase):
    def test_chaque_evenement_ecrit_a_sa_phrase(self):
        manquants = sorted(evenements_ecrits() - libelles_de_la_page())
        self.assertEqual(manquants, [])

    def test_la_lecture_du_code_trouve_les_gestes_ordinaires(self):
        ecrits = evenements_ecrits()
        for nom in ('corbeille_message', 'corbeille_clic', 'tri_applique', 'tri_apercu', 'envoi_fait',
                    'assistant_lire_message', 'assistant_api_tour'):
            self.assertIn(nom, ecrits)

    def test_controle_positif_un_nom_sans_phrase_est_vu(self):
        self.assertIn('evenement_sans_phrase', ({'evenement_sans_phrase'} | evenements_ecrits()) - libelles_de_la_page())


if __name__ == '__main__':
    unittest.main()
