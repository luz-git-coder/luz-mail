# SPDX-License-Identifier: MIT
from __future__ import annotations

import json
import threading
from pathlib import Path

LIMITE = 5 * 1024 * 1024
MOTS = ('mot_de_passe', 'jeton', 'secret', 'cle', 'token', 'password', 'cookie')


VALEUR_MAX = 300


def filtrer_cles(details, cles):
    """Seules les clés de la liste blanche `cles` entrent au journal (les autres sont retirées et comptées) ;
    un texte est coupé à VALEUR_MAX ; dessous, toute clé qui ressemble à un secret vaut `***`. `cles` None = ancien
    comportement (filtre par nom seulement)."""
    if cles is None:
        return filtrer(details)
    gardes, retirees = {}, 0
    for k, v in details.items():
        if k not in cles:
            retirees += 1
            continue
        gardes[k] = v[:VALEUR_MAX] if isinstance(v, str) else v
    gardes = filtrer(gardes)
    if retirees:
        gardes['cles_retirees'] = retirees
    return gardes


def filtrer(valeur):
    if isinstance(valeur, dict):
        return {k: '***' if any(m in str(k).lower() for m in MOTS) else filtrer(v) for k, v in valeur.items()}
    if isinstance(valeur, (list, tuple)):
        return [filtrer(v) for v in valeur]
    return valeur


class Journal:
    def __init__(self, dossier, cles=None):
        self.cles = frozenset(cles) if cles is not None else None
        self.dossier = Path(dossier)
        self.dossier.mkdir(parents=True, exist_ok=True)

    _verrou = threading.Lock()      # relève à part et requêtes : une écriture (et sa rotation) à la fois

    def ecrire(self, evenement, **details):
        with self._verrou:
            self._ecrire(evenement, **details)

    def _ecrire(self, evenement, **details):
        contenu = (json.dumps({'evenement': evenement, 'details': filtrer_cles(details, self.cles)}, ensure_ascii=False) + '\n').encode('utf-8')
        if len(contenu) > LIMITE:
            raise ValueError('Événement trop volumineux pour le journal')
        courant = self.dossier / 'journal.jsonl'
        if courant.exists() and courant.stat().st_size + len(contenu) > LIMITE:
            ancien = self.dossier / 'journal.4.jsonl'
            if ancien.exists():
                ancien.unlink()
            for i in range(3, 0, -1):
                source = self.dossier / ('journal.%s.jsonl' % i)
                if source.exists():
                    source.replace(self.dossier / ('journal.%s.jsonl' % (i + 1)))
            courant.replace(self.dossier / 'journal.1.jsonl')
        with courant.open('ab') as fichier:
            fichier.write(contenu)
