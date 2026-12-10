# SPDX-License-Identifier: MIT
"""Aide de test COMMUNE pour parler au serveur en vrai processus avec la session par cookie.

- `lancer(args)` démarre le lanceur, lit SUR SA SORTIE STANDARD (avec délai maximal) la ligne
  `Luz Mail : http://127.0.0.1:<port>/ouvrir?n=<nonce>`, puis, sauf `ouvrir=False`, échange le nonce contre le cookie
  `luz_mail_session_<port>` et le retient pour ce port.
- `requete(port, …)` ajoute ce cookie (sauf `session=False`) ; les écritures passent `ECRITURE` (`X-Luz-Requete: 1`).
- `requete_brute(port, …)` n'envoie QUE les en-têtes donnés (jamais de cookie implicite) et rend aussi les en-têtes
  envoyés, pour prouver qu'un test « sans cookie » n'en a envoyé aucun.
POSIX seulement (`select` sur un tube)."""
from __future__ import annotations

import http.client
import json
import os
import re
import select
import subprocess
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
ECRITURE = {'X-Luz-Requete': '1'}
MOTIF_ADRESSE = re.compile(r'Luz Mail : (http://127\.0\.0\.1:(\d+)/ouvrir\?n=([A-Za-z0-9_\-]{20,100}))\Z')
_SESSIONS = {}   # port -> valeur du cookie luz_mail_session_<port>


def nom_cookie(port):
    return 'luz_mail_session_%d' % port


def lire_adresse(proc, delai=15.0):
    """(adresse, port, nonce) depuis la PREMIÈRE ligne de la sortie standard ; délai maximal, jamais de blocage."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        prets, _, _ = select.select([proc.stdout], [], [], 0.1)
        if prets:
            ligne = proc.stdout.readline().decode('utf-8', 'replace').rstrip('\n')
            trouve = MOTIF_ADRESSE.fullmatch(ligne)
            if not trouve:
                proc.kill()
                proc.wait(timeout=10)
                raise AssertionError('ligne d\'ouverture inattendue : %r' % ligne[:120])
            return trouve.group(1), int(trouve.group(2)), trouve.group(3)
        if proc.poll() is not None:
            raise AssertionError('lanceur mort : %r' % proc.stderr.read())
    proc.kill()
    proc.wait(timeout=10)
    raise AssertionError('adresse d\'ouverture jamais imprimée')


def lancer(args, env=None, ouvrir=True):
    """Lance `python -B -m <args>` depuis la racine ; rend (proc, port). `proc.adresse_ouverture`, `proc.nonce`."""
    proc = subprocess.Popen([sys.executable, '-B', '-m'] + list(args), cwd=str(RACINE), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)
    adresse, port, nonce = lire_adresse(proc)
    proc.adresse_ouverture, proc.nonce = adresse, nonce
    _SESSIONS.pop(port, None)
    if ouvrir:
        ouvrir_session(port, nonce)
    return proc, port


def requete_brute(port, methode, chemin, corps=None, entetes=None):
    """(statut, en-têtes de réponse, contenu, en-têtes ENVOYÉS) ; aucun cookie implicite."""
    cx = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    h = {'Host': '127.0.0.1:%d' % port}
    h.update(entetes or {})
    donnees = json.dumps(corps).encode() if corps is not None else None
    if donnees is not None:
        h['Content-Type'] = 'application/json'
    cx.request(methode, chemin, body=donnees, headers=h)
    r = cx.getresponse()
    contenu = r.read()
    cx.close()
    return r.status, r.getheaders(), contenu, h


def ouvrir(port, nonce_brut):
    """GET /ouvrir?n=<nonce_brut> (déjà encodé pour l'URL), sans cookie : (statut, en-têtes, contenu)."""
    statut, entetes, contenu, _ = requete_brute(port, 'GET', '/ouvrir?n=' + nonce_brut)
    return statut, entetes, contenu


def cookie_de(entetes, port=None):
    """Valeur de `luz_mail_session_<port>` (n'importe quel port si `port` est None) et attributs (minuscules) d'après les `Set-Cookie` d'une réponse."""
    for nom, valeur in entetes:
        if nom.lower() == 'set-cookie':
            morceaux = [m.strip() for m in valeur.split(';')]
            cle, _, val = morceaux[0].partition('=')
            if (cle == nom_cookie(port)) if port is not None else cle.startswith('luz_mail_session_'):
                return val, [m.lower() for m in morceaux[1:]]
    return None, []


def ouvrir_session(port, nonce):
    statut, entetes, _ = ouvrir(port, nonce)
    if statut != 303:
        raise AssertionError('ouverture refusée : %d' % statut)
    valeur, _ = cookie_de(entetes, port)
    if not valeur:
        raise AssertionError('aucun cookie %s' % nom_cookie(port))
    _SESSIONS[port] = valeur
    return valeur


def cookie(port):
    return _SESSIONS[port]


def entete_cookie(port):
    """`nom=valeur` complet, pour un en-tête `Cookie` (ou le banc `parcours.cjs`)."""
    return nom_cookie(port) + '=' + _SESSIONS[port]


def oublier(port):
    _SESSIONS.pop(port, None)


def requete(port, methode, chemin, corps=None, entetes=None, session=True):
    """(statut, contenu) ; ajoute le cookie de session du port s'il est connu et qu'aucun `Cookie` n'est donné."""
    h = dict(entetes or {})
    if session and port in _SESSIONS and 'Cookie' not in h:
        h['Cookie'] = entete_cookie(port)
    statut, _, contenu, _ = requete_brute(port, methode, chemin, corps, h)
    return statut, contenu


def env_avec(**variables):
    return dict(os.environ, **variables)
