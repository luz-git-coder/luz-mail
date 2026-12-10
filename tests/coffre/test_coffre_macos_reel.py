# SPDX-License-Identifier: MIT
"""Essai RÉEL du trousseau macOS, sur un élément FACTICE `luz-mail-essai-<horodatage>` créé puis retiré.

SAUTÉ par défaut, partout. Il ne tourne que si les trois conditions sont vraies :
  - macOS (`sys.platform == 'darwin'`) et `/usr/bin/security` exécutable ;
  - variable `LUZ_MAIL_ESSAI_TROUSSEAU=1` posée PAR UN HUMAIN au lancement : la lecture `-w` peut
    afficher une demande du système à l'écran ; personne ne clique pour le test ;
  - `LUZ_MAIL_ESSAI_LECTURES` = 1 (défaut) ou 2 : nombre de lectures, donc de demandes possibles (3 au plus avec
    l'effacement).
Délai par lecture : `LUZ_MAIL_ESSAI_DELAI` secondes (défaut 30). Le test ne touche AUCUN autre élément : le service
`luz-mail-essai-…` est neuf, vérifié absent avant la création. Résultat imprimé (une ligne par geste) : c'est la
donnée du point 2 (preuve de présence humaine), voir `contrats/coffre.md` § 4.
"""
from __future__ import annotations

import os
import sys
import time
import unittest

from socle import coffre

ACTIF = (sys.platform == 'darwin' and os.access(coffre.OUTIL_MACOS, os.X_OK)
         and os.environ.get('LUZ_MAIL_ESSAI_TROUSSEAU') == '1')
RAISON = ('trousseau réel : non lancé (macOS + LUZ_MAIL_ESSAI_TROUSSEAU=1 posée à la main ; '
          'un environnement de développement peut refuser l\'outil du trousseau)')


@unittest.skipUnless(ACTIF, RAISON)
class TestTrousseauReel(unittest.TestCase):
    def setUp(self):
        self.service = 'luz-mail-essai-' + time.strftime('%Y%m%d%H%M%S')
        self.nom = 'essai'
        self.lectures = min(2, max(1, int(os.environ.get('LUZ_MAIL_ESSAI_LECTURES', '1'))))
        self.delai = int(os.environ.get('LUZ_MAIL_ESSAI_DELAI', '30'))
        self.c = coffre.CoffreTrousseau(service=self.service, delai_lecture=self.delai, garder_en_memoire=False)

    def tearDown(self):
        try:
            retire = self.c.oublier(self.nom)
            print('[essai] effacement :', 'retiré' if retire else 'déjà absent')
        except coffre.CoffreErreur as e:
            print('[essai] effacement EN ÉCHEC :', type(e).__name__, '— à retirer à la main :', self.service)
        print('[essai] présent après :', self.c.existe(self.nom))

    def test_creation_lectures_effacement(self):
        self.assertFalse(self.c.existe(self.nom), 'élément d\'essai déjà présent : arrêt')
        valeur = 'valeur-factice-luz-mail-' + time.strftime('%H%M%S')
        debut = time.monotonic()
        self.c.ranger(self.nom, valeur)
        print('[essai] création : %.1f s, présent : %s' % (time.monotonic() - debut, self.c.existe(self.nom)))
        for i in range(1, self.lectures + 1):
            debut = time.monotonic()
            try:
                lu = self.c.lire(self.nom)
                issue = 'LUE SANS DEMANDE VISIBLE ?' if lu == valeur else 'LUE, VALEUR DIFFÉRENTE'
            except coffre.LectureRefusee as e:
                issue = 'refusée ou délai : ' + str(e)
            print('[essai] lecture %d : %s (%.1f s)' % (i, issue, time.monotonic() - debut))
