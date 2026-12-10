# SPDX-License-Identifier: MIT
"""Lanceur de la prise IA, utilisable depuis n'importe quel dossier courant et en mode isolé (`python3 -B -I`) :
il ajoute SA PROPRE racine (le dossier de ce fichier) en tête du chemin d'import, rien d'autre.

    python3 -B -I <racine de luz-mail>/prise-ia.py --donnees <dossier de données>

C'est la commande que l'écran « Assistant IA » de Luz Mail donne à copier dans le client d'IA."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mail.prise_ia import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
