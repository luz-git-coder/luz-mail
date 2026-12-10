# SPDX-License-Identifier: MIT
"""Garantie écrite exacte (sur l'écran et dans chaque page client), écran « Assistant IA », panneau d'activité
et deux défauts d'affichage connus (contrôle sur le TEXTE ; le rendu n'est pas regardé ici)."""
from __future__ import annotations

import re
import unittest

from mail.services import GARANTIE_IA
from tests.prise_ia.base import RACINE

WEB = RACINE / 'mail' / 'web'
CLIENTS = ('claude-desktop', 'claude-code', 'codex', 'local')


def lire(nom):
    return (WEB / nom).read_text(encoding='utf-8')


class TestA16Garantie(unittest.TestCase):
    def test_phrase_sur_l_ecran_et_dans_chaque_page_client(self):
        html = lire('index.html')
        self.assertIn('ne tient pas', GARANTIE_IA)
        ecran = html[html.index('id="panneau-activation"'):html.index('id="panneau-clients"')]
        self.assertIn(GARANTIE_IA, ecran)
        for c in CLIENTS:
            debut = html.index('id="client-%s"' % c)
            page = html[debut:html.index('</details>', debut)]
            self.assertIn(GARANTIE_IA, page, c)
            self.assertIn('id="commande-%s"' % c, page)
        self.assertEqual(html.count(GARANTIE_IA), 1 + len(CLIENTS))

    def test_ecran_dit_ce_qui_part_et_le_panneau_est_branche(self):
        html, js = lire('index.html'), lire('app.js')
        self.assertIn('Un pouce haut ou bas', (RACINE / 'ESSAYER.md').read_text(encoding='utf-8'))
        ecran = html[html.index('id="ecran-assistant"'):html.index('</section>', html.index('id="ecran-assistant"'))]
        for avertissement in ('Un pouce haut ou bas envoie toute la conversation à l’éditeur.',
                              'Ne laissez jamais l’IA ouvrir un lien ou une image tirés d’un mail.'):
            self.assertEqual(ecran.count('<p class="petit">%s</p>' % avertissement), 1, avertissement)
        for texte in ('Partent chez l’éditeur de votre IA', 'jamais les pièces jointes ni les mots de passe',
                      'id="assistant-accepte"', 'id="activite-propositions"', 'id="activite-lectures"'):
            self.assertIn(texte, html)
        self.assertNotIn('Bientôt', html[html.index('id="ecran-assistant"'):html.index('</section>', html.index('id="ecran-assistant"'))])
        for appel in ("api('activite'", "api('propositions'", "api('accepter'", "api('refuser'", "api('appliquer'",
                      'setInterval(', "api('assistantActiver'"):
            self.assertIn(appel, js)
        self.assertNotIn('innerHTML', js)


class TestDefautsAffichage(unittest.TestCase):
    def test_barre_de_liste_repliee_dans_une_liste_etroite(self):
        css = lire('style.css')
        bloc = re.search(r'@container \(max-width: 600px\) \{(.*?)\n\}', css, re.S).group(1)
        # Le repli doit battre `.barre { flex-wrap: nowrap }` : sélecteur plus spécifique que `.barre` seul.
        self.assertIn('.colonne-liste .barre { flex-wrap: wrap; }', bloc)
        self.assertIn('.colonne-liste .recherche { flex-basis: 100%; }', bloc)
        self.assertIn('.barre { flex: none; display: flex;', css)


if __name__ == '__main__':
    unittest.main()
