# SPDX-License-Identifier: MIT
"""Lanceur d'ESSAI, réservé aux tests contre le FAUX serveur IMAP de `tests/imap/`.

    python3 -B -m tests.integration.lanceur_essai --donnees <dossier> --boite-imap <reglage.json> […]

Le lanceur normal (`mail.lancer`) REFUSE toute boîte IMAP tant que le coffre des secrets n'existe pas. Ici, et ici
seulement, le mot de passe FICTIF de chaque boîte est lu dans SA variable d'environnement
`LUZ_MAIL_ESSAI_MDP__<id>` (« - » de l'id remplacé par « _ ») : un secret PAR boîte, jamais un secret commun.
Limite dite : `os.environ.pop` n'efface pas la valeur que `ps -E` montre ;
c'est acceptable pour une valeur factice de test, jamais pour un vrai mot de passe. Ce module n'est pas livré avec
l'application (il vit sous `tests/`)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from mail import lancer

VARIABLE_MDP_ESSAI = 'LUZ_MAIL_ESSAI_MDP__'
ANCIENNE_VARIABLE = 'LUZ_MAIL_ESSAI_MDP'


def nom_variable(ident):
    return VARIABLE_MDP_ESSAI + ident.replace('-', '_')


def secrets_d_essai(identifiants, environ=None):
    """{id: fonction qui rend SON mot de passe}, chaque variable lue une fois puis retirée de l'environnement.
    Variable absente pour une boîte, ou ancienne variable commune présente = ValueError (jamais de repli commun)."""
    environ = os.environ if environ is None else environ
    if ANCIENNE_VARIABLE in environ:
        environ.pop(ANCIENNE_VARIABLE)
        raise ValueError('variable commune %s refusée : une variable par boîte (%s<id>)'
                         % (ANCIENNE_VARIABLE, VARIABLE_MDP_ESSAI))
    rendu = {}
    for ident in identifiants:
        valeur = environ.pop(nom_variable(ident), None)
        if not valeur:
            raise ValueError('boîte %s sans mot de passe d\'essai (variable %s)' % (ident, nom_variable(ident)))
        rendu[ident] = (lambda v: (lambda: v))(valeur)
    return rendu


def main(argv=None):
    a = argparse.ArgumentParser(prog='tests.integration.lanceur_essai', description='Luz Mail, ESSAIS (faux serveur)')
    a.add_argument('--donnees', required=True)
    a.add_argument('--boite-imap', action='append', default=[], metavar='REGLAGE.json')
    args = a.parse_args(argv)
    descriptions = [json.loads(Path(f).read_text(encoding='utf-8')) for f in args.boite_imap]
    try:
        secrets = secrets_d_essai([d.get('id') for d in descriptions if isinstance(d, dict)])
    except ValueError as exc:
        a.error(str(exc))
    serveur, services = lancer.assembler(args.donnees, boites_imap=descriptions, secrets=secrets)
    return lancer.servir(serveur, services)


if __name__ == '__main__':
    sys.exit(main())
