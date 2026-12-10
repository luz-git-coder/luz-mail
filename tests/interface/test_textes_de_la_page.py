# SPDX-License-Identifier: MIT
"""Page : contrôles STATIQUES (texte du trousseau à jour, avertissement « Toujours
autoriser » au choix du coffre) et du message sur le port du modèle local côté page. Le reste est joué dans le parcours Node
(`tests/interface/parcours.cjs`, lancé par `tests.interface.test_interface`) ; ce fichier vérifie qu'ils y sont bien joués.
Le rendu réel (navigateur) reste ⚪ non contrôlé ici."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
WEB = RACINE / 'mail' / 'web'


class TestTextesDeLaPage(unittest.TestCase):
    def setUp(self):
        self.html = (WEB / 'index.html').read_text(encoding='utf-8')
        self.js = (WEB / 'app.js').read_text(encoding='utf-8')

    def panneau_coffre(self):
        debut = self.html.index('<h2>Coffre des mots de passe</h2>')
        return self.html[debut:self.html.index('</div>', debut)]

    def test_ajout6_trousseau_plus_dit_jamais_essaye(self):
        self.assertNotIn('pas encore essayé sur un vrai Mac', self.html)
        self.assertIn('essayé une fois sur un Mac', self.panneau_coffre())

    def test_ajout6_avertissement_toujours_autoriser_au_choix_du_coffre(self):
        coffre = self.panneau_coffre()
        self.assertIn('value="trousseau"', coffre)
        self.assertRegex(coffre, r'id="coffre-toujours">[^<]*jamais « Toujours autoriser »[^<]*</p>')

    def test_panneaux_sans_explication_avertissements_sur_une_ligne(self):
        self.assertNotIn('En savoir plus', self.html)
        self.assertNotIn('introduction', self.html)
        for titre in ('Libellés dans votre messagerie', 'Règles à essayer', 'Nouvelle règle', 'Tris récents',
                      'Mots de passe à saisir', 'Apparence', 'Liste des messages', 'Envoi de messages'):
            suite = self.html[self.html.index('<h2>' + titre):]
            suivant = re.search(r'<(?!/h2)[a-z]+[^>]*>', suite[suite.index('</h2>') + 5:]).group(0)
            self.assertFalse(suivant.startswith('<p'), '%s : paragraphe sous le titre (%s)' % (titre, suivant))
        avertissements = (r'id="coffre-toujours">[^<]*jamais « Toujours autoriser »[^<]*</p>',
                          r'class="bandeau-tiers">Contenu reçu d’un tiers[^<]*</p>',
                          r'<p class="petit">Partent chez l’éditeur de votre IA[^<]*</p>',
                          r'id="boite-microsoft"[^>]*>Outlook\.com, Hotmail, Live : non pris en charge[^<]*</p>',
                          r'<span>[^<]*modèle sur cet ordinateur, qui la reçoit sans chiffrement</span>')
        for motif in avertissements:
            m = re.search(motif, self.html)
            self.assertIsNotNone(m, motif)
            self.assertLessEqual(len(re.sub(r'<[^>]+>', '', m.group(0))), 140, m.group(0))
        self.assertEqual(self.html.count('<p class="garantie">La validation'), 5)

    def test_message_du_port_refuse_dans_la_page(self):
        self.assertRegex(self.js, r"port_luz_mail: 'Ce port est celui de Luz Mail, rien n’est parti : saisissez le port de votre modèle")

    def test_ajouts_1_a_5_joues_dans_le_parcours(self):
        parcours = (RACINE / 'tests' / 'interface' / 'parcours.cjs').read_text(encoding='utf-8')
        for n in range(1, 6):
            self.assertTrue(re.search(r"verifier\([^\n]*'ajout %d : " % n, parcours), 'ajout %d absent du parcours' % n)


if __name__ == '__main__':
    unittest.main()
