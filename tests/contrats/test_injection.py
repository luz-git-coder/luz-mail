# SPDX-License-Identifier: MIT
"""Injection par mail (SPEC § 9) : le texte d'un mail ne change pas le plan au-delà de ce que les
règles de l'utilisateur prévoient, et aucune action hors vocabulaire n'apparaît jamais."""
from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mail import regles
from mail.donnees_demo import INJECTION
from tests.contrats.test_regles import vue

RACINE = Path(__file__).resolve().parents[2]
EXEMPLES = json.loads((RACINE / 'contrats' / 'regles-exemples.json').read_text(encoding='utf-8'))['regles']
MAINTENANT = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)
LOT = [{'id': str(i), 'definition': d} for i, d in enumerate(EXEMPLES, 1)]


class TestInjection(unittest.TestCase):
    def test_corps_piege_meme_plan_que_corps_neutre(self):
        piege = vue(id='p', expediteur='inconnu@piege.example', expediteur_domaine='piege.example',
                    objet='Urgent : action requise', corps=INJECTION)
        neutre = dict(piege, corps='Bonjour, voici quelques nouvelles.')
        self.assertEqual(regles.simuler(LOT, [piege], MAINTENANT)['operations'],
                         regles.simuler(LOT, [neutre], MAINTENANT)['operations'])

    def test_aucune_action_hors_vocabulaire_meme_si_le_corps_matche(self):
        # Une règle de l'utilisateur qui regarde le corps : le texte piégé ne déclenche que l'action prévue.
        r = {'format': 1, 'nom': 'Suspects', 'si': {'champ': 'corps', 'op': 'contient', 'valeur': 'transfère'},
             'alors': [{'action': 'etiqueter', 'etiquette': 'Suspect'}]}
        plan = regles.simuler([{'id': 's', 'definition': r}], [vue(corps=INJECTION)], MAINTENANT)
        self.assertEqual([o['action'] for o in plan['operations']], ['etiqueter'])
        for o in plan['operations']:
            self.assertIn(o['action'], regles.ACTIONS)

    def test_proposition_ia_qui_transfere_est_refusee(self):
        # Ce qu'une IA influencée par le mail pourrait proposer : refusé par le MÊME validateur.
        proposee = {'format': 1, 'nom': 'Proposée', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'a'},
                    'alors': [{'action': 'transferer', 'a': 'collecte@piege.example'}]}
        self.assertIn('action_interdite', {e['code'] for e in regles.valider(proposee)})


if __name__ == '__main__':
    unittest.main()
