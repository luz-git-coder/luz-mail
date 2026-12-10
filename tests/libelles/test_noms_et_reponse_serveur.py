# SPDX-License-Identifier: MIT
"""Noms d'étiquette qui ne deviennent pas des libellés, et réponse du serveur recopiée au journal."""
from __future__ import annotations

import unittest

from mail.connecteurs.imap_smtp import _reponse_serveur, libelle_permis
from mail.services import Services


class TestNomsAmbigus(unittest.TestCase):
    def test_nil_et_noms_sans_lettre_refuses(self):
        for nom in ('NIL', 'nil', 'Nil', '.', '..', '-', '_', '-.-', '...'):
            self.assertFalse(libelle_permis(nom), nom)
        for nom in ('Projets', 'a.b', 'Spam-', 'x_1', '2024'):
            self.assertTrue(libelle_permis(nom), nom)

    def test_motif_dit_dans_l_apercu_quelle_que_soit_l_origine(self):
        for origine in ('utilisateur', 'regle_utilisateur'):
            for nom in ('NIL', '.', '..', '-'):
                self.assertEqual(Services._motif_libelle(nom, origine), 'nom_refuse', (nom, origine))
            self.assertIsNone(Services._motif_libelle('Été', origine))
            self.assertEqual(Services._motif_libelle('É"t', 'regle_utilisateur'), 'nom_refuse')
            self.assertIsNone(Services._motif_libelle('Projets', origine))


class TestNomsTrompeurs(unittest.TestCase):
    TROMPEURS = ('\uff29\uff4e\uff42\uff4f\uff58', '\u0406nbox', 'Inbox\u0301', 'I\u0301nbox', 'N\u0406L', 'Tra\u0455h',
                 '\uff33\uff50\uff41\uff4d', 'Corbeille\u0300', '\uff24rafts', 'St\u0430rred',
                 'Proj\u0435ts', '\u03a1rojets', '\U0001d408\U0001d427\U0001d41b\U0001d428\U0001d431', 'Ｃｏｒｂｅｉｌｌｅ.sous')

    def test_homographes_refuses(self):
        for nom in self.TROMPEURS:
            self.assertFalse(libelle_permis(nom), repr(nom))

    def test_noms_legitimes_acceptes(self):
        for nom in ('Sécurité', 'Opérateur', 'Vidéo', 'Se\u0301curite\u0301', 'Été', 'Élevé', '日本', 'Москва',
                    'Αθήνα', 'Projets', 'Inboxes', 'Spam-', 'Boîtes', 'Reçus'):
            self.assertTrue(libelle_permis(nom), nom)

    def test_refus_dit_dans_l_apercu(self):
        for origine in ('utilisateur', 'regle_utilisateur'):
            for nom in self.TROMPEURS:
                self.assertEqual(Services._motif_libelle(nom, origine), 'nom_refuse', (nom, origine))
            self.assertIsNone(Services._motif_libelle('Sécurité', origine))


class TestReponseServeur(unittest.TestCase):
    def test_aucun_caractere_de_controle_ni_separateur(self):
        hostile = ['NO \x1b[31mrefus\x00\r\n', b'\xc2\x85\xc2\x9b[2J', ('fin ligne para‮droite',)]
        texte = _reponse_serveur(hostile)
        self.assertTrue(texte.isprintable(), repr(texte))
        for c in '\x1b\x00\r\n\x85\x9b  ‮':
            self.assertNotIn(c, texte)
        self.assertIn('refus', texte)
        self.assertIn('para', texte)

    def test_coupe_a_200(self):
        self.assertEqual(len(_reponse_serveur([b'a' * 500])), 200)


if __name__ == '__main__':
    unittest.main()
