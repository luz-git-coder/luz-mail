# SPDX-License-Identifier: MIT
"""Serveur HTTP local. Copie généralisée de `luz-emploi/socle/http_local.py` (voir PROVENANCE.md) :
la table des routes, le dossier web, la liste des statiques et le nom du serveur sont passés au
constructeur au lieu d'être fixés. Les règles HTTP sont inchangées : écoute 127.0.0.1, contrôle de
Host et d'Origin, corps borné, en-têtes de réponse, statiques en liste fermée, routage vers les méthodes nommées
d'un objet « services ». Un seul fil (HTTPServer).
Session par cookie, à la différence de Luz Emploi. Nonce d'ouverture à usage unique
(`adresse_ouverture()`, imprimée par le lanceur seulement) échangé par `GET /ouvrir?n=` contre le cookie
`luz_mail_session_<port>` (HttpOnly, SameSite=Strict) ; cookie exigé sur toutes les autres routes (401) ; `X-Luz-Requete: 1` exigé
en plus sur toute écriture (403). Plus aucun jeton dans la page. Contrat : `contrats/http-routes.md`.
Nom du cookie propre à l'instance (port compris) ; `/ouvrir` refusé : 303 vers `/` si la session de cette
instance est déjà là, sinon page HTML claire en 403 (jamais de JSON)."""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

# Préfixe du cookie ; le nom complet est `luz_mail_session_<port>` (`ServeurLocal.nom_cookie`), propre à l'instance.
COOKIE = 'luz_mail_session_'
PAGE_SANS_SESSION = ('<!doctype html><html lang="fr"><meta charset="utf-8"><title>Luz Mail</title>'
                     '<p>Ouvrez Luz Mail depuis son lanceur.</p>'
                     '<p lang="en">Open Luz Mail from its launcher.</p></html>').encode('utf-8')
PAGE_OUVERTURE_REFUSEE = ('<!doctype html><html lang="fr"><meta charset="utf-8"><title>Luz Mail</title>'
                          '<h1>Cette adresse a déjà servi</h1>'
                          '<p>Cette adresse a déjà servi ou n’est pas la bonne : chaque adresse d’ouverture de Luz Mail ne marche '
                          'qu’une fois, pour protéger vos messages.</p>'
                          '<p>Si Luz Mail est déjà ouvert dans un autre onglet de ce navigateur, revenez-y. Sinon, relancez Luz Mail '
                          'et ouvrez la nouvelle adresse qu’il affiche.</p>'
                          '<div lang="en"><h1>This address has already been used</h1>'
                          '<p>This address has already been used or is not the right one: each Luz Mail opening address works '
                          'only once, to protect your messages.</p>'
                          '<p>If Luz Mail is already open in another tab of this browser, go back to it. Otherwise, restart Luz Mail '
                          'and open the new address it shows.</p></div></html>').encode('utf-8')

MAX_CORPS = 1024 * 1024
ID = r'(?P<id>[A-Za-z0-9][A-Za-z0-9_\-:.]{0,99})'
# Segment d'identifiant encodé (`%XX`) : reconnu sur le chemin brut, décodé une fois puis revalidé en entier par `ID`.
ID_BRUT = r'(?P<id>[A-Za-z0-9_\-:.%]{1,300})'
_ID_SEUL = re.compile(ID)
# page non encadrable (`frame-ancestors` ne retombe pas sur `default-src`).
ENTETES = (('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
           ('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'"), ('X-Frame-Options', 'DENY'))


class Reponse(dict):
    """Réponse JSON d'un service avec un statut autre que 200 (202 : travail lancé)."""
    def __init__(self, contenu, statut=200):
        super().__init__(contenu)
        self.statut = statut


class ErreurHTTP(Exception):
    """Levée par les services : statut HTTP, code court, détail lisible (jamais de secret)."""

    def __init__(self, statut, code, detail):
        super().__init__(detail)
        self.statut, self.code, self.detail = statut, code, detail


class ServeurLocal(HTTPServer):
    """N'écoute que sur 127.0.0.1. `routes` = ((méthode, motif, nom de méthode du service), ...) ;
    `statiques` = {chemin URL: (nom de fichier dans `web`, type)}."""

    def __init__(self, services, dossier_donnees, routes, web, statiques, nom_serveur='Luz', port=0):
        self.services = services
        self.routes = tuple((m, re.compile(c + r'\Z'), re.compile(c.replace(ID, ID_BRUT) + r'\Z') if ID in c else None, n)
                            for m, c, n in routes)
        self.web, self.statiques = Path(web), dict(statiques)
        self.nonce = secrets.token_urlsafe(32)   # 32 octets ; ne sort que par `adresse_ouverture()`
        self.nonce_servi = False
        self.session = None                      # valeur du cookie, émise une fois par lancement (mémoire seulement)
        Gestionnaire.server_version = nom_serveur
        super().__init__(('127.0.0.1', port), Gestionnaire)
        self.nom_cookie = COOKIE + str(self.server_port)   # deux instances = deux cookies
        chemin = Path(dossier_donnees) / 'port'
        try:
            fd = os.open(str(chemin), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)   # lien jamais suivi
            with os.fdopen(fd, 'w', encoding='ascii') as fichier:
                if hasattr(os, 'fchmod'):
                    os.fchmod(fichier.fileno(), 0o600)
                fichier.write(str(self.server_port))
        except Exception:
            self.server_close()
            raise


    def adresse_ouverture(self):
        """Seule chose qui porte le nonce : à imprimer par le lanceur, jamais à journaliser ni à écrire."""
        return 'http://127.0.0.1:%d/ouvrir?n=%s' % (self.server_port, self.nonce)


def _octets(texte):
    return texte.encode('utf-8', 'surrogateescape') if isinstance(texte, str) else b''


class Gestionnaire(BaseHTTPRequestHandler):
    timeout = 15
    server_version = 'Luz'
    sys_version = ''

    def log_message(self, format, *args):
        pass

    def end_headers(self):
        # Toutes les réponses portent ENTETES, y compris celles que la bibliothèque fabrique (`send_error`).
        for nom, valeur in ENTETES:
            self.send_header(nom, valeur)
        super().end_headers()

    def repondre(self, code, contenu, type_contenu='application/json; charset=utf-8'):
        if not isinstance(contenu, bytes):
            contenu = json.dumps(contenu, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', type_contenu)
        self.send_header('Content-Length', str(len(contenu)))
        self.end_headers()
        self.wfile.write(contenu)

    def erreur(self, statut, code, detail):
        self.close_connection = True
        self.repondre(statut, {'erreur': code, 'detail': detail})

    def controler_hote(self):
        port = self.server.server_port
        hotes = ('127.0.0.1:%s' % port, 'localhost:%s' % port)
        valeurs = self.headers.get_all('Host') or []
        if len(valeurs) != 1 or valeurs[0] not in hotes:
            raise ErreurHTTP(421, 'hote_refuse', 'Hôte refusé')
        origines = self.headers.get_all('Origin') or []
        if origines and (len(origines) != 1 or origines[0] not in ('http://' + hotes[0], 'http://' + hotes[1])):
            raise ErreurHTTP(403, 'origine_refusee', 'Origine refusée')

    def session_valide(self):
        """Cookie `luz_mail_session_<port>` lu à la main (aucun `SimpleCookie`) et comparé à temps constant sur des octets."""
        attendu = self.server.session
        if attendu is None:
            return False
        attendu = attendu.encode('ascii')
        for entete in self.headers.get_all('Cookie') or []:
            for morceau in entete.split(';'):
                nom, egal, valeur = morceau.strip().partition('=')
                if egal and nom == self.server.nom_cookie and hmac.compare_digest(_octets(valeur), attendu):
                    return True
        return False

    def autoriser(self, ecriture):
        self.controler_hote()
        if not self.session_valide():
            raise ErreurHTTP(401, 'session_absente', 'Session fermée : rouvrez Luz Mail depuis son lanceur')
        if ecriture and (self.headers.get_all('X-Luz-Requete') or []) != ['1']:
            raise ErreurHTTP(403, 'requete_refusee', 'Requête refusée')

    def ouvrir(self, requete):
        """GET /ouvrir?n=<nonce> : nonce exact, présent une fois, jamais servi : cookie + 303 vers `/`. Refus : session
        valide de cette instance déjà présente : 303 vers `/` sans rien émettre ; sinon 403, page HTML claire.
        Un nonce faux ne consomme pas le vrai."""
        valeurs = parse_qs(requete, keep_blank_values=True).get('n', [])
        serveur = self.server
        if (len(valeurs) != 1 or serveur.nonce_servi
                or not hmac.compare_digest(_octets(valeurs[0]), serveur.nonce.encode('ascii'))):
            if self.session_valide():
                self.rediriger_accueil()
                return
            self.close_connection = True
            self.repondre(403, PAGE_OUVERTURE_REFUSEE, 'text/html; charset=utf-8')
            return
        serveur.nonce_servi = True
        serveur.session = secrets.token_urlsafe(32)
        self.rediriger_accueil('%s=%s; HttpOnly; SameSite=Strict; Path=/' % (serveur.nom_cookie, serveur.session))

    def rediriger_accueil(self, cookie=None):
        """303 vers `/` ; `Set-Cookie` seulement à la première ouverture."""
        self.send_response(303)
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.send_header('Location', '/')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def router(self, methode, chemin):
        """Route reconnue sur le chemin brut. Seul le segment d'identifiant peut porter des `%XX` : décodé une fois
        (UTF-8 strict) puis revalidé EN entier par `ID` ; un `/` encodé ne change donc jamais le découpage."""
        for m, motif, brut, nom in self.server.routes:
            if m != methode:
                continue
            trouve = motif.match(chemin)
            if trouve:
                return nom, trouve.groupdict()
            trouve = brut.match(chemin) if brut is not None else None
            if trouve and '%' in trouve.group('id'):
                try:
                    ident = unquote(trouve.group('id'), encoding='utf-8', errors='strict')
                except UnicodeDecodeError:
                    continue
                if _ID_SEUL.fullmatch(ident):
                    return nom, dict(trouve.groupdict(), id=ident)
        raise ErreurHTTP(404, 'introuvable', 'Route introuvable')

    def appeler(self, nom, parametres, groupes):
        return getattr(self.server.services, nom)(parametres, **groupes)

    def do_GET(self):
        try:
            route = urlsplit(self.path)
            if route.path == '/ouvrir':
                self.controler_hote()
                self.ouvrir(route.query)
                return
            try:
                self.autoriser(ecriture=False)
            except ErreurHTTP as exc:
                if exc.statut == 401 and route.path == '/':
                    self.close_connection = True
                    self.repondre(401, PAGE_SANS_SESSION, 'text/html; charset=utf-8')
                    return
                raise
            if route.path == '/':
                self.repondre(200, (self.server.web / 'index.html').read_bytes(), 'text/html; charset=utf-8')
                return
            if route.path in self.server.statiques:
                nom, typ = self.server.statiques[route.path]
                self.repondre(200, (self.server.web / nom).read_bytes(), typ)
                return
            if route.path == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
                return
            nom, groupes = self.router('GET', route.path)
            requete = {k: v[0] for k, v in parse_qs(route.query, keep_blank_values=False).items()}
            self.repondre(200, self.appeler(nom, requete, groupes))
        except ErreurHTTP as exc:
            self.erreur(exc.statut, exc.code, exc.detail)
        except Exception:
            self.erreur(500, 'erreur_interne', 'Erreur interne')

    def do_POST(self):
        try:
            self.autoriser(ecriture=True)
            if self.headers.get_all('Transfer-Encoding'):
                raise ErreurHTTP(400, 'corps_invalide', 'Transfert non pris en charge')
            longueurs = self.headers.get_all('Content-Length') or []
            if len(longueurs) != 1 or not longueurs[0].isdigit() or not longueurs[0].isascii():
                raise ErreurHTTP(400, 'corps_invalide', 'Taille invalide')
            taille = int(longueurs[0])
            if taille > MAX_CORPS:
                raise ErreurHTTP(413, 'corps_trop_grand', 'Corps trop grand (1 Mo au plus)')
            nom, groupes = self.router('POST', urlsplit(self.path).path)
            try:
                donnees = json.loads(self.rfile.read(taille).decode('utf-8')) if taille else {}
                if not isinstance(donnees, dict):
                    raise ValueError()
            except (UnicodeError, ValueError):
                raise ErreurHTTP(400, 'json_invalide', 'Objet JSON attendu')
            resultat = self.appeler(nom, donnees, groupes)
            self.repondre(getattr(resultat, 'statut', 200), resultat)
        except ErreurHTTP as exc:
            self.erreur(exc.statut, exc.code, exc.detail)
        except Exception:
            self.erreur(500, 'erreur_interne', 'Erreur interne')

    def do_PUT(self):
        self.erreur(405, 'methode_refusee', 'Méthode non prise en charge')

    do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_PUT
