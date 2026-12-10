# SPDX-License-Identifier: MIT
"""Contrat de connecteur de boîte — version_contrat = 1.

Un connecteur relie une boîte (IMAP, Bridge Proton, factice…) au format commun `MessageBrut`.
Il ne touche ni la base ni le disque : il rend des objets, le service écrit. Il ne garde aucun
secret : `contexte.secret()` le lui rend au moment de la connexion. Il n'interprète jamais le
contenu d'un message (donnée). Envoi et corbeille : seulement derrière un jeton d'action déjà
consommé par le service (clic de l'utilisateur). Détail : `contrats/connecteur-boite.md`.
"""
from __future__ import annotations

import abc
import enum
import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Tuple

VERSION_CONTRAT = 1
TEXTE_MAX = 65536
RELEVE_MAX = 500
PROTOCOLES = ('factice', 'imap', 'jmap')
ROLES = ('reception', 'envoyes', 'brouillons', 'archive', 'corbeille', 'indesirables', 'autre')
_RE_IDENTIFIANT = re.compile(r'[a-z0-9_]{2,40}')        # validé par fullmatch
_RE_ADRESSE = re.compile(r'[^@\s<>]{1,64}@[A-Za-z0-9.\-]{1,190}')


class Capacite(enum.Flag):
    AUCUNE = 0
    LIRE = 1
    MARQUER = 2
    DEPLACER = 4
    BROUILLON_SERVEUR = 8
    ENVOYER = 16      # clic seulement (jeton consommé par le service)
    CORBEILLE = 32    # clic seulement ; jamais de suppression définitive


CAPACITES_CLIC = Capacite.ENVOYER | Capacite.CORBEILLE


class ErreurConnecteur(Exception):
    """Base des erreurs d'un connecteur (jamais de secret dans le message)."""


class AuthentificationRefusee(ErreurConnecteur):
    pass


class HoteInterdit(ErreurConnecteur):
    pass


class ActionRefusee(ErreurConnecteur):
    pass


class ServeurIndisponible(ErreurConnecteur):
    pass


class OperationNonTentee(ServeurIndisponible):
    """Connexion absente ou perdue avant l'envoi de la commande : rien n'est parti au serveur."""


class UidvaliditeChangee(ErreurConnecteur):
    motif = 'releve_attendue'
    """L'UIDVALIDITY du dossier a changé : les UID connus du service ne valent plus. Le service doit oublier les
    UID de ce dossier et relever depuis 0 (rien n'est relevé par cet appel)."""

    def __init__(self, dossier, attendue, trouvee):
        super().__init__('UIDVALIDITY changée pour un dossier (%s → %s)' % (attendue, trouvee))
        self.dossier = dossier
        self.attendue = attendue
        self.trouvee = trouvee


@dataclass(frozen=True)
class Dossier:
    nom: str
    role: str = 'autre'
    uidvalidity: Optional[int] = None
    # `reel` | `tout` (attribut \All : contient tous les messages) | `virtuel` (\Flagged, \Important)
    nature: str = 'reel'
    # vrai si le rôle vient d'un attribut annoncé par le serveur (\Trash…), faux s'il est deviné
    annonce: bool = False


@dataclass(frozen=True)
class MessageBrut:
    uid: int
    dossier: str
    expediteur: str
    date_envoi: Optional[str] = None
    message_id: Optional[str] = None
    destinataires: Tuple[str, ...] = ()
    objet: str = ''
    texte: str = ''
    liste_id: Optional[str] = None
    list_unsubscribe: Optional[str] = None
    pieces_jointes: Tuple[Tuple[str, str, int], ...] = ()   # (nom, type, taille) : jamais le contenu
    lu: bool = False
    drapeau: bool = False
    empreinte_complete: Optional[str] = None   # sha256 du message entier (en-têtes d'identité, parties décodées)

    def verifier(self) -> List[str]:
        erreurs = []
        if not isinstance(self.uid, int) or isinstance(self.uid, bool) or self.uid <= 0:
            erreurs.append('uid')
        if not self.dossier:
            erreurs.append('dossier')
        if not isinstance(self.expediteur, str) or not _RE_ADRESSE.fullmatch(self.expediteur):
            erreurs.append('expediteur')
        if not isinstance(self.texte, str) or len(self.texte) > TEXTE_MAX:
            erreurs.append('texte')
        if not isinstance(self.objet, str) or len(self.objet) > 1000:
            erreurs.append('objet')
        for pj in self.pieces_jointes:
            if len(pj) != 3 or not isinstance(pj[2], int) or pj[2] < 0:
                erreurs.append('pieces_jointes')
                break
        return erreurs


@dataclass
class Contexte:
    """Fourni par le service. `secret` rend le mot de passe ou le jeton depuis le trousseau."""
    hotes_permis: Tuple[str, ...] = ()
    secret: Optional[Callable[[], str]] = None
    journal: Optional[Callable[..., None]] = None
    extra: dict = field(default_factory=dict)


class ConnecteurBoite(abc.ABC):
    identifiant = ''
    nom_affiche = ''
    version_contrat = VERSION_CONTRAT
    protocole = ''
    capacites = Capacite.AUCUNE
    rythme_max_par_minute = 30

    @abc.abstractmethod
    def dossiers(self, contexte: Contexte) -> List[Dossier]:
        """Lecture seule."""

    @abc.abstractmethod
    def relever(self, dossier: str, depuis_uid: int, contexte: Contexte) -> Iterable[MessageBrut]:
        """Lecture seule ; UID strictement supérieurs à `depuis_uid`, croissants, RELEVE_MAX au plus."""

    def appliquer(self, operation, contexte):
        raise ActionRefusee('Capacité non déclarée.')

    def envoyer(self, apercu, jeton, contexte):
        raise ActionRefusee('Capacité non déclarée.')

    def corbeille(self, message, jeton, contexte):
        raise ActionRefusee('Capacité non déclarée.')


def verifier_declaration(classe) -> List[str]:
    erreurs = []
    if not isinstance(classe, type) or not issubclass(classe, ConnecteurBoite):
        return ['pas un ConnecteurBoite']
    if not isinstance(classe.identifiant, str) or not _RE_IDENTIFIANT.fullmatch(classe.identifiant):
        erreurs.append('identifiant')
    if not isinstance(classe.nom_affiche, str) or not classe.nom_affiche.strip():
        erreurs.append('nom_affiche')
    if classe.version_contrat != VERSION_CONTRAT:
        erreurs.append('version_contrat')
    if classe.protocole not in PROTOCOLES:
        erreurs.append('protocole')
    if not isinstance(classe.capacites, Capacite) or not (classe.capacites & Capacite.LIRE):
        erreurs.append('capacites')
    r = classe.rythme_max_par_minute
    if not isinstance(r, int) or isinstance(r, bool) or not 1 <= r <= 60:
        erreurs.append('rythme_max_par_minute')
    # une capacité de clic déclarée doit être implémentée (sinon elle mentirait)
    for cap, meth in ((Capacite.ENVOYER, 'envoyer'), (Capacite.CORBEILLE, 'corbeille')):
        if isinstance(classe.capacites, Capacite) and classe.capacites & cap \
                and getattr(classe, meth) is getattr(ConnecteurBoite, meth):
            erreurs.append('capacite_sans_methode:' + meth)
    return erreurs
