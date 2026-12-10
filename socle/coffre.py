# SPDX-License-Identifier: MIT
"""Coffre des secrets de Luz Mail (mots de passe de boîtes, clés d'API).

Interface unique : `ranger(nom, secret)`, `lire(nom)`, `oublier(nom)`, `disponible()`.
Contrat, limites et ce qui n'a pas été essayé : `contrats/coffre.md`.

Deux moteurs, choisis au lancement :
- `trousseau-macos` : `/usr/bin/security`. Le secret n'est jamais dans un argument de commande : il part sur
  l'entrée standard du mode `-i`, en hexadécimal (`-X`). L'élément est créé avec `-T ""` (aucune application
  de confiance : chaque lecture passe par le système). Le nom (compte) et le service sont validés par une
  liste fermée de caractères, sinon un saut de ligne glisserait une 2ᵉ commande dans `-i`.
- `session` (tout autre système, ou macOS sans l'outil) : secret gardé dans la mémoire de ce seul processus,
  jamais écrit ; il est redemandé à chaque lancement (par la page, voir le contrat).

Ce module est le seul de l'application autorisé à importer `subprocess`. Il n'écrit dans aucun journal, et ses
exceptions portent un message fixe (jamais la sortie de l'outil, jamais le nom de l'entrée lue sur stdin).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading

SERVICE = 'luz-mail'
OUTIL_MACOS = '/usr/bin/security'
SECRET_MAX = 4096
DELAI_LECTURE = 60      # secondes laissées à l'humain pour répondre à la demande du système
DELAI_COURT = 15        # création, présence, effacement
# Environnement fermé de l'enfant : rien n'est hérité du serveur (ni secret, ni variable d'un profil de shell).
ENV_ENFANT = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
CODE_ABSENT = 44        # errSecItemNotFound vu par `security` 

_NOM = re.compile(r'[a-z0-9][a-z0-9:._-]{0,63}')
_SERVICE = re.compile(r'luz-mail(-essai-[0-9]{4,14})?')
_HEX = re.compile(r'(?:[0-9a-f]{2})+')


class CoffreErreur(RuntimeError):
    """Toutes les erreurs du coffre. Message fixe, jamais de donnée."""


class NomRefuse(CoffreErreur, ValueError):
    pass


class SecretRefuse(CoffreErreur, ValueError):
    pass


class SecretAbsent(CoffreErreur):
    pass


class LectureRefusee(CoffreErreur):
    """La demande du système n'a pas été acceptée (refus, délai dépassé, trousseau verrouillé…)."""


def valider_nom(nom):
    if not isinstance(nom, str) or not _NOM.fullmatch(nom):
        raise NomRefuse('Nom de secret refusé (attendu : minuscules, chiffres, « : . _ - », 64 au plus).')
    return nom


def valider_service(service):
    if not isinstance(service, str) or not _SERVICE.fullmatch(service):
        raise NomRefuse('Service refusé.')
    return service


def valider_secret(secret):
    if not isinstance(secret, str) or not secret or len(secret) > SECRET_MAX or '\x00' in secret:
        raise SecretRefuse('Secret refusé (texte non vide, 4096 caractères au plus, sans caractère nul).')
    return secret


class CoffreSession:
    """Moteur `session` : un dictionnaire en mémoire, rien sur le disque."""
    moteur = 'session'

    def __init__(self):
        self._secrets = {}
        self._verrou = threading.Lock()

    def __repr__(self):
        return f'<CoffreSession {len(self._secrets)} secret(s)>'

    def ranger(self, nom, secret):
        valider_nom(nom)
        valider_secret(secret)
        with self._verrou:
            self._secrets[nom] = secret

    def lire(self, nom):
        valider_nom(nom)
        with self._verrou:
            if nom not in self._secrets:
                raise SecretAbsent('Secret absent : à redemander (mode session).')
            return self._secrets[nom]

    def oublier(self, nom):
        valider_nom(nom)
        with self._verrou:
            return self._secrets.pop(nom, None) is not None

    def existe(self, nom):
        valider_nom(nom)
        with self._verrou:
            return nom in self._secrets


class CoffreTrousseau:
    """Moteur `trousseau-macos`. `commande` est injectable (tests : un faux outil ; jamais le vrai)."""
    moteur = 'trousseau-macos'

    def __init__(self, service=SERVICE, commande=(OUTIL_MACOS,), delai_lecture=DELAI_LECTURE,
                 garder_en_memoire=True):
        self.service = valider_service(service)
        self.commande = tuple(commande)
        self.delai_lecture = delai_lecture
        # True : une demande du système au 1er usage du lancement, puis la mémoire.
        # False : chaque `lire` repasse par le système (preuve de présence à chaque usage, si le système la donne).
        self.garder_en_memoire = garder_en_memoire
        self._memoire = {}
        self._verrou = threading.Lock()

    def __repr__(self):
        return f'<CoffreTrousseau service={self.service}>'

    def _lancer(self, args, entree=None, delai=DELAI_COURT, sortie=False):
        """Lance l'outil. Renvoie (code, stdout ou None). Ni stdout ni stderr ne remontent dans une exception."""
        try:
            fini = subprocess.run(
                list(self.commande) + list(args),
                input=entree,
                stdout=subprocess.PIPE if sortie else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=dict(ENV_ENFANT), close_fds=True, timeout=delai, check=False)
        except subprocess.TimeoutExpired:
            # subprocess.run a déjà tué l'enfant par son PID ; l'exception d'origine (qui porte la sortie) est
            # volontairement jetée.
            raise LectureRefusee('Pas de réponse dans le délai (demande du système restée sans réponse ?).') from None
        except OSError:
            raise CoffreErreur('Outil du trousseau introuvable ou non exécutable.') from None
        return fini.returncode, (fini.stdout if sortie else None)

    def existe(self, nom):
        """Présence de l'élément, attributs seulement (sans `-w` : le secret n'est pas demandé)."""
        valider_nom(nom)
        code, _ = self._lancer(['find-generic-password', '-s', self.service, '-a', nom])
        if code == 0:
            return True
        if code == CODE_ABSENT:
            return False
        raise CoffreErreur('Trousseau illisible (présence).')

    def ranger(self, nom, secret):
        valider_nom(nom)
        valider_secret(secret)
        # Valeur stockée = texte ASCII hexadécimal de l'UTF-8 du secret (relecture par `-w` sans ambiguïté) ;
        # transmise elle-même en hexadécimal par `-X` sur l'entrée standard du mode `-i`.
        charge = secret.encode('utf-8').hex().encode('ascii').hex()
        if self.existe(nom):
            self.oublier(nom)
        ligne = (f'add-generic-password -s {self.service} -a {nom} -l {self.service} -T "" -X {charge}\n')
        code, _ = self._lancer(['-i'], entree=ligne.encode('ascii'))
        del ligne, charge
        if code != 0 or not self.existe(nom):
            raise CoffreErreur('Rangement dans le trousseau en échec.')
        with self._verrou:
            self._memoire.pop(nom, None)
            if self.garder_en_memoire:
                self._memoire[nom] = secret

    def lire(self, nom):
        valider_nom(nom)
        with self._verrou:
            if self.garder_en_memoire and nom in self._memoire:
                return self._memoire[nom]
        code, sortie = self._lancer(['find-generic-password', '-s', self.service, '-a', nom, '-w'],
                                    delai=self.delai_lecture, sortie=True)
        if code == CODE_ABSENT:
            raise SecretAbsent('Secret absent du trousseau.')
        if code != 0:
            raise LectureRefusee('Lecture refusée par le système ou impossible.')
        texte = sortie.decode('ascii', 'replace').strip()
        if not _HEX.fullmatch(texte):
            raise CoffreErreur('Élément du trousseau au format inattendu.')
        try:
            secret = bytes.fromhex(texte).decode('utf-8')
        except ValueError:
            raise CoffreErreur('Élément du trousseau au format inattendu.') from None
        with self._verrou:
            if self.garder_en_memoire:
                self._memoire[nom] = secret
        return secret

    def oublier(self, nom):
        valider_nom(nom)
        with self._verrou:
            self._memoire.pop(nom, None)
        code, _ = self._lancer(['delete-generic-password', '-s', self.service, '-a', nom])
        if code == 0:
            return True
        if code == CODE_ABSENT:
            return False
        raise CoffreErreur('Effacement dans le trousseau en échec.')


def choisir_moteur(plateforme=None, outil=OUTIL_MACOS):
    plateforme = sys.platform if plateforme is None else plateforme
    if plateforme == 'darwin' and os.path.isfile(outil) and os.access(outil, os.X_OK):
        return 'trousseau-macos'
    # Windows (Gestionnaire d'identifiants) et Linux (Secret Service) : pas encore pris en charge.
    return 'session'


def ouvrir(service=SERVICE, plateforme=None, **options):
    if choisir_moteur(plateforme) == 'trousseau-macos':
        return CoffreTrousseau(service=service, **options)
    valider_service(service)
    return CoffreSession()


_defaut = None
_verrou_defaut = threading.Lock()


def _coffre():
    global _defaut
    with _verrou_defaut:
        if _defaut is None:
            _defaut = ouvrir()
        return _defaut


def disponible():
    """Nom du moteur en service : 'trousseau-macos' ou 'session'."""
    return _coffre().moteur


def ranger(nom, secret):
    _coffre().ranger(nom, secret)


def lire(nom):
    return _coffre().lire(nom)


def oublier(nom):
    return _coffre().oublier(nom)
