# SPDX-License-Identifier: MIT
"""Client réseau de l'assistant intégré (`contrats/assistant-api.md`), expérimental.

Seul fichier de Luz Mail (hors connecteurs de boîte) qui ouvre une connexion sortante :
- `http.client` seul (pas `urllib` : aucun proxy pris de l'environnement) ;
- HTTPS par `ssl.create_default_context()` : certificat ET nom d'hôte vérifiés ;
- HTTP clair permis vers 127.0.0.1 seulement (modèle sur cet ordinateur, faux service des tests) ;
- destination fermée : (schéma, hôte, port) doit être exactement le triplet permis par le fournisseur choisi (hôte fixe,
  ou hôte / port saisis pour les fournisseurs avancés) ; refus avant toute connexion ; 127.0.0.1 n'est plus permis
  d'office ;
- réponse lue à `REPONSE_MAX` octets au plus ; délai borné par l'appelant (temps restant de la demande) ;
- erreurs à message fixe par statut : jamais le corps rendu par le service,
  jamais un en-tête, sauf `retry-after` lu comme entier borné (aucune relance automatique).
"""
from __future__ import annotations

import http.client
import ssl
from urllib.parse import urlsplit

REPONSE_MAX = 1024 * 1024
DELAI = 60
LOCAL = '127.0.0.1'
ATTENTE_MAX = 3600
MESSAGES_STATUT = {
    400: 'requête refusée, ou limite de dépense atteinte',
    401: 'clé invalide ou expirée',
    402: 'problème de facturation',
    403: 'accès refusé ou pays non pris en charge',
    404: 'adresse ou modèle introuvable',
    413: 'requête trop grande',
    422: 'paramètres refusés',
    429: 'limite de débit ou crédit épuisé',
    500: 'service surchargé ou en panne',
    503: 'service surchargé ou en panne',
    529: 'service surchargé ou en panne',
}


class ErreurClient(RuntimeError):
    """Message fixe, sans donnée du service ni de la requête."""


def decouper(adresse):
    """`https://hote[:port]/chemin` -> (schema, hote, port, chemin). Refus de toute autre forme."""
    if not isinstance(adresse, str) or len(adresse) > 300 or any(c in adresse for c in ' \r\n\t\\@'):
        raise ErreurClient('Adresse du service invalide.')
    p = urlsplit(adresse)
    if p.scheme not in ('https', 'http') or not p.hostname or p.query or p.fragment or p.username or p.password:
        raise ErreurClient('Adresse du service invalide : https://hote/chemin attendu.')
    try:
        port = p.port or (443 if p.scheme == 'https' else 80)
    except ValueError:
        raise ErreurClient('Port invalide.') from None
    if p.scheme == 'http' and p.hostname != LOCAL:
        raise ErreurClient('HTTP clair refusé hors de 127.0.0.1 : utilisez https.')
    return p.scheme, p.hostname.lower(), port, p.path or '/'


def contexte_tls():
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    # Plancher explicite : sous Python 3.9 + LibreSSL, le contexte par défaut accepte encore TLS 1.0.
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def message_statut(statut, attente=None):
    texte = 'Le service a répondu %d : %s.' % (statut, MESSAGES_STATUT.get(statut, 'erreur du service'))
    if attente is not None:
        texte += ' L\'éditeur dit : réessayez dans %d s (aucune relance automatique).' % attente
    return texte


def _attente(valeur):
    """`retry-after` en secondes entières seulement (forme date ignorée), borné ; sinon None."""
    if isinstance(valeur, str) and valeur.strip().isdigit() and len(valeur.strip()) <= 6:
        return min(int(valeur.strip()), ATTENTE_MAX)
    return None


def poster(adresse, permis, entetes, corps, delai=DELAI):
    """POST `corps` (octets) ; rend (statut, octets). `permis` = (schéma, hôte, port) du fournisseur : tout autre
    triplet est refusé sans connexion."""
    schema, hote, port, chemin = decouper(adresse)
    if not isinstance(permis, tuple) or (schema, hote, port) != tuple(permis):
        raise ErreurClient('Destination refusée : seule celle du fournisseur choisi dans Luz Mail est permise.')
    delai = max(1, min(DELAI, int(delai)))
    if schema == 'https':
        cx = http.client.HTTPSConnection(hote, port, timeout=delai, context=contexte_tls())
    else:
        cx = http.client.HTTPConnection(hote, port, timeout=delai)
    try:
        try:
            cx.request('POST', chemin, body=corps, headers=dict(entetes, **{'Content-Type': 'application/json'}))
            r = cx.getresponse()
            donnees = r.read(REPONSE_MAX + 1)
        except ssl.SSLError:
            raise ErreurClient('Connexion TLS refusée (certificat non vérifié).') from None
        except (OSError, http.client.HTTPException):
            raise ErreurClient('Service injoignable ou délai dépassé.') from None
        if len(donnees) > REPONSE_MAX:
            raise ErreurClient('Réponse trop grande (plus de 1 Mio) : refusée.')
        if not 200 <= r.status < 300:
            attente = _attente(r.getheader('retry-after')) if r.status in (429, 503, 529) else None
            raise ErreurClient(message_statut(r.status, attente))
        return r.status, donnees
    finally:
        cx.close()
