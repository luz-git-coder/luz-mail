# SPDX-License-Identifier: MIT
"""Contrat `contrats/regle-format.md` : les 6 exemples sont valides et simulables ; vocabulaire fermé ;
envoi, transfert et suppression refusés dans une règle."""
from __future__ import annotations

import copy
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mail import regles

RACINE = Path(__file__).resolve().parents[2]
EXEMPLES = json.loads((RACINE / 'contrats' / 'regles-exemples.json').read_text(encoding='utf-8'))['regles']
MAINTENANT = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)


def vue(**champs):
    base = {'id': 'm1', 'boite': 'pro', 'dossier': 'INBOX', 'date_envoi': '2026-12-01T09:00:00+01:00',
            'expediteur': 'a@b.example', 'expediteur_domaine': 'b.example', 'destinataires': ['moi@pro.example'],
            'objet': '', 'corps': '', 'liste_id': None, 'pieces_jointes': [], 'noms_pieces_jointes': [],
            'a_piece_jointe': False, 'taille_ko': None, 'lu': False, 'drapeau': False, 'archive': False,
            'etiquettes': []}
    base.update(champs)
    return base


class TestExemples(unittest.TestCase):
    def test_six_exemples_valides(self):
        self.assertEqual(len(EXEMPLES), 7)   # + « proposer à la suppression » (inactive)
        for d in EXEMPLES:
            self.assertEqual(regles.valider(d), [], d['nom'])

    def test_chaque_exemple_s_applique_a_un_message_qui_lui_correspond(self):
        cas = [
            vue(expediteur_domaine='energie.example', a_piece_jointe=True),
            vue(liste_id='<x.lettre.example>'),
            vue(expediteur_domaine='client-a.example'),
            vue(expediteur='offres@alertes.emploi.example', objet='Nouvelles offres pour vous'),
            vue(boite='perso', lu=True, date_envoi='2026-10-01T10:00:00+02:00'),
            vue(objet='Demande de DEVIS'),
        ]
        for d, m in zip(EXEMPLES, cas):
            plan = regles.simuler([{'id': 'x', 'definition': d}], [m], MAINTENANT)
            self.assertGreater(len(plan['operations']), 0, d['nom'])
            self.assertEqual(len(plan['empreinte']), 64)

    def test_exemple_5_respecte_le_non(self):
        m = vue(boite='perso', lu=True, date_envoi='2026-10-01T10:00:00+02:00', etiquettes=['Clients'])
        self.assertEqual(regles.simuler([{'id': 'x', 'definition': EXEMPLES[4]}], [m], MAINTENANT)['operations'], [])


class TestValidation(unittest.TestCase):
    def regle(self, **remplace):
        d = copy.deepcopy(EXEMPLES[0])
        d.update(remplace)
        return d

    def codes(self, d):
        return {e['code'] for e in regles.valider(d)}

    def test_actions_interdites(self):
        for nom in ('envoyer', 'repondre', 'transferer', 'supprimer', 'corbeille'):
            self.assertIn('action_interdite', self.codes(self.regle(alors=[{'action': nom}])), nom)

    def test_action_inconnue_et_parametres(self):
        self.assertIn('action_inconnue', self.codes(self.regle(alors=[{'action': 'executer'}])))
        self.assertIn('parametres_invalides', self.codes(self.regle(alors=[{'action': 'archiver', 'url': 'x'}])))
        self.assertIn('parametres_invalides', self.codes(self.regle(alors=[{'action': 'etiqueter'}])))

    def test_vocabulaire_ferme(self):
        self.assertIn('champ_inconnu', self.codes(self.regle(si={'champ': 'entete_brut', 'op': 'egal', 'valeur': 'x'})))
        self.assertIn('operateur_invalide', self.codes(self.regle(si={'champ': 'objet', 'op': 'regex', 'valeur': '.*'})))
        self.assertIn('cles_invalides', self.codes(self.regle(script='x')))
        self.assertIn('format_invalide', self.codes(self.regle(format=2)))

    def test_bornes(self):
        profond = {'champ': 'lu', 'op': 'vrai'}
        for _ in range(5):
            profond = {'non': profond}
        self.assertIn('trop_profond', self.codes(self.regle(si=profond)))
        large = {'un_de': [{'champ': 'lu', 'op': 'vrai'}] * 21}
        self.assertIn('trop_de_conditions', self.codes(self.regle(si=large)))
        self.assertIn('actions_invalides', self.codes(self.regle(alors=[{'action': 'archiver'}] * 9)))

    def test_simuler_refuse_une_regle_invalide(self):
        with self.assertRaises(ValueError):
            regles.simuler([{'id': 'x', 'definition': self.regle(alors=[{'action': 'transferer'}])}], [vue()])


class TestSimulationPure(unittest.TestCase):
    def test_entrees_non_modifiees_et_empreinte_stable(self):
        messages = [vue(expediteur_domaine='energie.example', a_piece_jointe=True), vue(id='m2', objet='devis')]
        avant = copy.deepcopy(messages)
        lot = [{'id': str(i), 'definition': d} for i, d in enumerate(EXEMPLES)]
        p1 = regles.simuler(lot, messages, MAINTENANT)
        p2 = regles.simuler(lot, messages, MAINTENANT)
        self.assertEqual(messages, avant)
        self.assertEqual(p1['empreinte'], p2['empreinte'])

    def test_arreter_coupe_les_regles_suivantes(self):
        m = vue(expediteur_domaine='energie.example', a_piece_jointe=True, objet='devis')
        lot = [{'id': '1', 'definition': EXEMPLES[0]}, {'id': '6', 'definition': EXEMPLES[5]}]
        plan = regles.simuler(lot, [m], MAINTENANT)
        self.assertEqual({o['regle'] for o in plan['operations']}, {'1'})

    def test_operation_sans_effet_non_listee(self):
        m = vue(liste_id='<l>', lu=True, dossier='Lettres', etiquettes=['Lettres'])
        self.assertEqual(regles.simuler([{'id': '2', 'definition': EXEMPLES[1]}], [m], MAINTENANT)['operations'], [])


if __name__ == '__main__':
    unittest.main()
