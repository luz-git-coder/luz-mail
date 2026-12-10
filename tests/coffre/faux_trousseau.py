# SPDX-License-Identifier: MIT
"""FAUX outil de trousseau pour les tests de `socle/coffre.py` (jamais le vrai trousseau).

Lancé par `sys.executable -I -B faux_trousseau.py <arguments>` depuis une COPIE placée dans un dossier temporaire.
Il note chaque appel (arguments, environnement, entrée standard) dans `appels.jsonl` à côté de lui, garde un faux
trousseau dans `etat.json`, et lit son comportement dans `mode.txt` :
  normal  : imite l'outil (codes 0 / 44, `-w` imprime la valeur) ;
  echo-ajout : comme echo, pour le seul appel `-i` (l'ajout) ;
  echo    : recopie arguments et entrée standard sur stdout ET stderr, puis code 1 (un outil bavard en erreur) ;
  attente : dort 30 s (une demande du système restée sans réponse) ;
  refus   : `-w` rend le code 51 (lecture refusée) ;
  ajout-ko: `add-generic-password` rend 0 sans rien ranger (un `-i` qui ment sur son code).
"""
import json
import os
import shlex
import sys
import time

ICI = os.path.dirname(os.path.abspath(__file__))


def lire_json(nom, defaut):
    try:
        with open(os.path.join(ICI, nom), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return defaut


def options(args):
    vu, drapeaux, i = {}, set(), 0
    while i < len(args):
        a = args[i]
        if a in ('-s', '-a', '-l', '-T', '-X', '-w_val'):
            vu[a] = args[i + 1] if i + 1 < len(args) else None
            i += 2
        else:
            drapeaux.add(a)
            i += 1
    return vu, drapeaux


def commande(args, mode, etat):
    if not args:
        return 2
    verbe, reste = args[0], args[1:]
    o, d = options(reste)
    cle = '%s\x1f%s' % (o.get('-s'), o.get('-a'))
    if verbe == 'add-generic-password':
        if mode == 'ajout-ko':
            return 0
        if o.get('-T') != '' or '-X' not in o:
            return 3
        etat[cle] = {'valeur': bytes.fromhex(o['-X']).decode('ascii'), 'T': o['-T']}
        return 0
    if verbe == 'find-generic-password':
        if cle not in etat:
            return 44
        if '-w' in d:
            if mode == 'refus':
                return 51
            sys.stdout.write(etat[cle]['valeur'] + '\n')
        return 0
    if verbe == 'delete-generic-password':
        return 0 if etat.pop(cle, None) is not None else 44
    return 2


def main():
    argv = sys.argv[1:]
    entree = sys.stdin.read() if argv[:1] == ['-i'] else ''
    with open(os.path.join(ICI, 'appels.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps({'argv': argv, 'env': dict(os.environ), 'stdin': entree}) + '\n')
    try:
        with open(os.path.join(ICI, 'mode.txt'), encoding='utf-8') as f:
            mode = f.read().strip()
    except FileNotFoundError:
        mode = 'normal'
    if mode == 'echo' or (mode == 'echo-ajout' and argv[:1] == ['-i']):
        bavard = 'ERREUR argv=%r stdin=%r' % (argv, entree)
        sys.stdout.write(bavard)
        sys.stderr.write(bavard)
        return 1
    if mode == 'attente':
        time.sleep(30)
        return 0
    etat = lire_json('etat.json', {})
    if argv[:1] == ['-i']:
        code = 0
        for ligne in entree.splitlines():
            if ligne.strip():
                code = commande(shlex.split(ligne), mode, etat)
    else:
        code = commande(argv, mode, etat)
    with open(os.path.join(ICI, 'etat.json'), 'w', encoding='utf-8') as f:
        json.dump(etat, f)
    return code


if __name__ == '__main__':
    sys.exit(main())
