# SPDX-License-Identifier: MIT
"""Connecteur `imap_smtp` : IMAP en lecture et tri, avec la bibliothèque standard seule (`imaplib`, `ssl`).

TLS est obligatoire (IMAPS ou STARTTLS, certificat vérifié, TLS 1.2 au moins) : un serveur qui n'annonce pas
STARTTLS est refusé avant tout identifiant, et aucun réglage ne désactive la vérification. Les dossiers s'ouvrent
par `EXAMINE` et les messages se lisent par `BODY.PEEK` : rien n'est marqué lu. La relève reprend au dernier UID
connu et signale une UIDVALIDITY changée.

Le mot de passe est demandé au moment du LOGIN, jamais gardé ni journalisé. Pas d'envoi SMTP ici, ni `EXPUNGE`,
ni `CLOSE` (qui purge). Déplacer passe par `UID MOVE` (RFC 6851) seulement : un repli COPY + `\\Deleted`
demanderait une purge.

Proton Bridge : voir la note de son préréglage (certificat local à épingler).
"""
from __future__ import annotations

import base64
import contextlib
import dataclasses
import imaplib
import re
import socket
import ssl
import threading
import unicodedata
from dataclasses import dataclass
from typing import Optional

from mail.connecteur import (RELEVE_MAX, TEXTE_MAX, ActionRefusee, AuthentificationRefusee, Capacite, ConnecteurBoite,
                             Dossier, ErreurConnecteur, HoteInterdit, OperationNonTentee, ServeurIndisponible,
                             UidvaliditeChangee)  # noqa: F401
from mail.mime import vers_message_brut

OCTETS_LUS_MAX = 2 * 1024 * 1024   # octets lus par message au plus (lecture partielle BODY.PEEK[]<0.N>)
LOT_FETCH = 25                     # UID par commande FETCH
DOSSIERS_MAX = 300
DELAI_DEFAUT_S = 30.0


class MotDePasseNonAccepte(AuthentificationRefusee):
    """Le serveur annonce LOGINDISABLED : le mot de passe n'est jamais demandé ni envoyé."""
    motif = 'mot_de_passe_non_accepte'


class CertificatRefuse(ServeurIndisponible):
    """Le certificat présenté n'est pas vérifiable avec les autorités (ou le fichier épinglé) du réglage."""


# --- Préréglages (données) -------------------------------------------------------------------------------------
PREREGLAGES = {
    'imap_generique': {
        'nom_affiche': 'Autre (IMAP)',   # les fournisseurs connus ont leur entrée
        'hote': None,                 # à saisir : ex. imap.fournisseur.example
        'port': 993,
        'tls': 'implicite',           # IMAPS ; 'starttls' possible sur le port 143
        'fichier_ca': None,           # None = autorités du système
        'note': 'Certificat vérifié par les autorités de certification du système et le nom d\'hôte.',
    },
    'proton_bridge': {
        'nom_affiche': 'Proton Mail par Proton Mail Bridge (sur cet ordinateur)',
        'hote': '127.0.0.1',
        'port': 1143,                 # valeur par défaut du Bridge, à vérifier dans ses réglages
        'tls': 'starttls',            # le Bridge permet aussi le TLS implicite (tls='implicite')
        'fichier_ca': 'OBLIGATOIRE',  # chemin du certificat exporté depuis le Bridge
        'note': ('Le Bridge présente un certificat qu\'il a créé lui-même : aucune autorité publique ne le signe. '
                 'Ce connecteur ne désactive PAS la vérification : il faut exporter le certificat du Bridge (ses '
                 'réglages le permettent) et donner son chemin ; il devient la SEULE autorité acceptée pour cette '
                 'boîte (épinglage). Le nom d\'hôte reste vérifié : si le certificat du Bridge ne couvre pas '
                 '127.0.0.1, la connexion est refusée et il faut le dire, pas contourner (⚪ non vérifié sur un '
                 'vrai Bridge). Ce que cela suppose : le trafic ne quitte pas l\'ordinateur ; le certificat exporté '
                 'doit être celui du Bridge en service (s\'il le régénère, il faut le ré-exporter).'),
    },
    # Fournisseurs connus : valeurs reprises de leur page d'aide officielle. Une valeur absente de la page reste
    # à saisir ('a_saisir'). Toutes sont modifiables.
    **{n: dict(v, fichier_ca=None, lu_le='2026-12-08',
               note=('Réglages lus sur la page d’aide du fournisseur le 08/12/2026 et modifiables ici. Certificat '
                     'vérifié par les autorités de certification du système et le nom d’hôte. Non essayé avec un vrai '
                     'compte.'))
       for n, v in (
        ('fastmail', {'nom_affiche': 'Fastmail', 'hote': 'imap.fastmail.com', 'port': 993, 'tls': 'implicite',
                      'smtp': ('smtp.fastmail.com', 465), 'identifiant': 'adresse',
                      'consigne': ('Fastmail refuse le mot de passe habituel du compte : créez un mot de passe '
                                   'd’application chez Fastmail et saisissez-le ici.'),
                      'prerequis': 'L’offre « Basic » de Fastmail ne donne pas accès à IMAP ni à l’envoi depuis une autre application.',
                      'aide': 'https://www.fastmail.help/hc/en-us/articles/1500000278342-Server-names-and-ports'}),
        ('free', {'nom_affiche': 'Free', 'hote': 'imap.free.fr', 'port': 993, 'tls': 'implicite',
                  'smtp': ('smtp.free.fr', 587), 'identifiant': 'adresse',
                  'consigne': 'Mot de passe : celui de la boîte Free que vous ajoutez.',
                  'prerequis': None, 'aide': 'https://assistance.free.fr/articles/609'}),
        ('gandi', {'nom_affiche': 'Gandi', 'hote': 'mail.gandi.net', 'port': 993, 'tls': 'implicite',
                   'smtp': ('mail.gandi.net', 465), 'identifiant': 'adresse',
                   'consigne': 'Mot de passe : celui choisi à la création de la boîte chez Gandi.',
                   'prerequis': None,
                   'aide': 'https://docs.gandi.net/fr/gandimail/configuration_messagerie/index.html'}),
        ('gmail', {'nom_affiche': 'Gmail', 'hote': 'imap.gmail.com', 'port': 993, 'tls': 'implicite',
                   'smtp': ('smtp.gmail.com', 465), 'identifiant': 'a_saisir',
                   'consigne': ('Gmail refuse le mot de passe du compte Google : créez un mot de passe d’application '
                                'depuis votre compte Google et saisissez-le ici. Google '
                                'le dit déconseillé et propose plutôt la connexion par le compte Google, que Luz Mail '
                                'ne sait pas encore faire. Nom de connexion : la page d’aide ne dit pas sa forme ; '
                                'essayé le 08/12/2026 avec un vrai compte : adresse complète.'),
                   'prerequis': 'La validation en deux étapes doit être activée sur le compte Google.',
                   'aide': 'https://support.google.com/accounts/answer/185833?hl=fr'}),
        ('gmx', {'nom_affiche': 'GMX', 'hote': 'imap.gmx.com', 'port': 993, 'tls': 'implicite',
                 'smtp': ('mail.gmx.com', 587), 'identifiant': 'a_saisir',
                 'consigne': ('Mot de passe : la page d’aide lue ne dit pas si un mot de passe d’application est exigé. '
                              'Nom de connexion : sa forme n’y est pas dite non plus ; l’adresse complète est proposée, '
                              'modifiable (non essayé).'),
                 'prerequis': ('L’accès est désactivé par défaut : dans GMX, onglet E-mail, Paramètres, Fonctions '
                               'POP3/IMAP, cochez « Envoyer et recevoir des emails via des programmes externes » puis '
                               'Sauvegarder. GMX le désactive de lui-même après une longue période sans usage.'),
                 'aide': 'https://support.gmx.fr/pop-imap/toggle.html'}),
        ('icloud', {'nom_affiche': 'iCloud Mail', 'hote': 'imap.mail.me.com', 'port': 993, 'tls': 'implicite',
                    'smtp': ('smtp.mail.me.com', 587), 'identifiant': 'partie_locale', 'identifiant_smtp': 'adresse',
                    'consigne': ('Mot de passe : un mot de passe pour application du compte Apple. '
                                 'Nom d’utilisateur pour la lecture : en général la partie avant le @ (rempli ainsi) ; '
                                 'l’envoi utilise l’adresse complète.'),
                    'prerequis': 'Le compte Apple doit être protégé par l’identification à deux facteurs.',
                    'aide': 'https://support.apple.com/fr-fr/102525'}),
        ('infomaniak', {'nom_affiche': 'Infomaniak', 'hote': 'mail.infomaniak.com', 'port': 993, 'tls': 'implicite',
                        'smtp': ('mail.infomaniak.com', 587), 'identifiant': 'adresse',
                        'consigne': ('Mot de passe : un mot de passe d’appareil, créé pour cette adresse chez '
                                     'Infomaniak (pas celui du compte).'),
                        'prerequis': None,
                        'aide': 'https://www.infomaniak.com/fr/support/faq/2430/configurer-thunderbird-en-imap-messagerie'}),
        ('laposte', {'nom_affiche': 'La Poste (laposte.net)', 'hote': 'imap.laposte.net', 'port': 993,
                     'tls': 'implicite', 'smtp': ('smtp.laposte.net', 587), 'identifiant': 'adresse',
                     'consigne': ('Mot de passe : celui de votre adresse laposte.net. Envoi : port 587, connexion '
                                  'chiffrée exigée par Luz Mail (refus si le serveur ne la propose pas).'),
                     'prerequis': None,
                     'aide': ('https://aide.laposte.net/contents/comment-parametrer-un-logiciel-de-messagerie-pour-'
                              'envoyer-et-recevoir-mes-courriers-electroniques')}),
        ('orange', {'nom_affiche': 'Orange (orange.fr, wanadoo.fr)', 'hote': 'imap.orange.fr', 'port': 993,
                    'tls': 'implicite', 'smtp': ('smtp.orange.fr', 465), 'identifiant': 'adresse',
                    'consigne': ('Orange recommande un mot de passe dédié aux accès IMAP et envoi, à récupérer dans '
                                 'votre Espace client, rubrique Connexion et Sécurité.'),
                    'prerequis': ('Ces accès sont désactivés par défaut pour les boîtes récentes : activez l’accès '
                                  'IMAP dans les paramètres de votre boîte Orange.'),
                    'aide': ('https://assistance.orange.fr/ordinateurs-peripheriques/installer-et-utiliser/'
                             'l-utilisation-du-mail-et-services-associes/mail-orange/parametrer-la-boite-mail/'
                             'mail-orange-comment-acceder-a-sa-boite-mail-orange-depuis-une-application-ou-un-'
                             'logiciel-de-messagerie-non-fourni-par-orange_434630-964290')}),
        ('ovh_mx_plan', {'nom_affiche': 'OVHcloud (MX Plan)', 'hote': 'imap.mail.ovh.net', 'port': 993,
                         'tls': 'implicite', 'smtp': ('smtp.mail.ovh.net', 465), 'identifiant': 'adresse',
                         'consigne': 'Mot de passe : celui de l’adresse e-mail. Offres E-mail Pro et Exchange : non couvertes.',
                         'prerequis': None,
                         'aide': ('https://docs.ovhcloud.com/fr/guides/web-cloud/email-and-collaborative-solutions/'
                                  'mx-plan/email-generalities')}),
        ('yahoo', {'nom_affiche': 'Yahoo Mail', 'hote': 'imap.mail.yahoo.com', 'port': 993, 'tls': 'implicite',
                   'smtp': ('smtp.mail.yahoo.com', 465), 'identifiant': 'adresse',
                   'consigne': 'Mot de passe : un mot de passe d’application, à générer chez Yahoo.',
                   'prerequis': None, 'aide': 'https://help.yahoo.com/kb/SLN4075.html'}),
        ('zoho', {'nom_affiche': 'Zoho Mail', 'hote': 'imap.zoho.com', 'port': 993, 'tls': 'implicite',
                  'smtp': ('smtp.zoho.com', 465), 'identifiant': 'adresse',
                  'consigne': ('Mot de passe : celui du compte Zoho, ou un mot de passe d’application si la double '
                               'authentification est activée. Organisation payante (votre domaine) : serveurs '
                               'imappro.zoho.com et smtppro.zoho.com.'),
                  'prerequis': None, 'aide': 'https://www.zoho.com/fr/mail/help/imap-access.html'}),
    )},
}


# Domaine d'adresse -> préréglage, seulement pour les domaines qui appartiennent sans doute possible au fournisseur.
# La page choisit le fournisseur seule si l'utilisateur n'a rien saisi.
DOMAINES_PREREGLAGES = {
    'gmail.com': 'gmail', 'googlemail.com': 'gmail',
    'orange.fr': 'orange', 'wanadoo.fr': 'orange',
    'free.fr': 'free', 'laposte.net': 'laposte',
    'icloud.com': 'icloud', 'me.com': 'icloud', 'mac.com': 'icloud',
    'yahoo.fr': 'yahoo', 'yahoo.com': 'yahoo',
    'gmx.com': 'gmx',   # gmx.fr retiré : le serveur imap.gmx.com n'est pas lu pour lui
    'fastmail.com': 'fastmail',
}
# Comptes Microsoft grand public : ils refusent le mot de passe depuis septembre 2024 (non pris en charge). « x.* » = le
# libellé x suivi d'une extension (outlook.fr, hotmail.co.uk…) ; sinon le domaine exact.
DOMAINES_NON_PRIS_EN_CHARGE = ('outlook.*', 'hotmail.*', 'live.*', 'msn.com')
_RE_EXTENSION = re.compile(r'[a-z]{2,6}(\.[a-z]{2})?')


def domaine_non_pris_en_charge(domaine):
    """Vrai si le domaine (minuscules attendues) est un compte Microsoft grand public."""
    d = str(domaine or '').strip().lower()
    for motif in DOMAINES_NON_PRIS_EN_CHARGE:
        if motif.endswith('.*'):
            base = motif[:-1]
            if d.startswith(base) and _RE_EXTENSION.fullmatch(d[len(base):]):
                return True
        elif d == motif:
            return True
    return False


def identifiant_envoi(reglage, adresse):
    """Identifiant passé au serveur d'envoi. `identifiant_smtp == 'adresse'` (iCloud : la page d'aide dit
    l'adresse complète pour l'envoi, la partie avant le @ pour la lecture) ; sinon l'identifiant IMAP."""
    p = PREREGLAGES.get(getattr(reglage, 'prereglage', None)) or {}
    if p.get('identifiant_smtp') == 'adresse' and isinstance(adresse, str) and adresse:
        return adresse
    return reglage.identifiant


@dataclass(frozen=True)
class Reglage:
    hote: str
    port: int
    identifiant: str               # nom d'utilisateur IMAP (pas un secret ; jamais journalisé tout de même)
    tls: str = 'implicite'         # 'implicite' | 'starttls' ; rien d'autre
    fichier_ca: Optional[str] = None
    delai_s: float = DELAI_DEFAUT_S
    dossier_archive: Optional[str] = None
    dossier_corbeille: Optional[str] = None
    prereglage: str = 'imap_generique'


def reglage_depuis_prereglage(nom, **valeurs):
    """Construit un `Reglage` depuis un préréglage ; `valeurs` complète ou remplace (hote, identifiant…)."""
    if nom not in PREREGLAGES:
        raise ErreurConnecteur('préréglage inconnu')
    p = PREREGLAGES[nom]
    champs = {'hote': p['hote'], 'port': p['port'], 'tls': p['tls'], 'prereglage': nom}
    if p['fichier_ca'] not in (None, 'OBLIGATOIRE'):
        champs['fichier_ca'] = p['fichier_ca']
    champs.update(valeurs)
    return Reglage(**champs)


def verifier_reglage(r):
    """Liste des erreurs d'un réglage ([] = acceptable). Aucun réglage sans TLS vérifié n'est acceptable."""
    erreurs = []
    if not isinstance(r.hote, str) or not re.fullmatch(r'[A-Za-z0-9.\-:\[\]]{1,253}', r.hote or ''):
        erreurs.append('hote')
    if not isinstance(r.port, int) or isinstance(r.port, bool) or not 1 <= r.port <= 65535:
        erreurs.append('port')
    if r.tls not in ('implicite', 'starttls'):
        erreurs.append('tls_obligatoire')
    if not isinstance(r.identifiant, str) or not r.identifiant or any(c in r.identifiant for c in '\r\n\0'):
        erreurs.append('identifiant')
    if r.prereglage == 'proton_bridge' and not r.fichier_ca:
        erreurs.append('certificat_bridge_requis')
    p = PREREGLAGES.get(r.prereglage)
    if p is None:
        erreurs.append('prereglage')
    elif p.get('fige') and (r.hote != p['hote'] or r.port != p['port'] or r.tls != p['tls']
                            or r.fichier_ca is not None):
        erreurs.append('prereglage_fige')      # refusé, jamais remplacé en silence
    if not isinstance(r.delai_s, (int, float)) or not 0 < r.delai_s <= 300:
        erreurs.append('delai_s')
    # nom exact d'un dossier du serveur, saisi dans la page ; None = aucun
    if r.dossier_corbeille is not None and (not isinstance(r.dossier_corbeille, str)
                                            or not re.fullmatch(r'[^\x00-\x1f\x7f]{1,200}', r.dossier_corbeille)):
        erreurs.append('dossier_corbeille')
    if r.dossier_archive is not None:
        from mail.regles import dossier_interdit
        if (not isinstance(r.dossier_archive, str) or not re.fullmatch(r'[^\x00-\x1f\x7f]{1,200}', r.dossier_archive)
                or dossier_interdit(r.dossier_archive) or r.dossier_archive == r.dossier_corbeille):
            erreurs.append('dossier_archive')
    return erreurs


# --- Noms de dossiers : UTF-7 modifié (RFC 3501 § 5.1.3) et guillemets -------------------------------------------
def mutf7_decoder(nom):
    sortie, i = [], 0
    while i < len(nom):
        c = nom[i]
        if c != '&':
            sortie.append(c)
            i += 1
            continue
        fin = nom.find('-', i)
        if fin < 0:
            sortie.append(nom[i:])
            break
        bloc = nom[i + 1:fin]
        if not bloc:
            sortie.append('&')
        else:
            b = bloc.replace(',', '/')
            b += '=' * (-len(b) % 4)
            try:
                sortie.append(base64.b64decode(b).decode('utf-16-be'))
            except Exception:  # noqa: BLE001 — nom illisible : gardé tel quel
                sortie.append(nom[i:fin + 1])
        i = fin + 1
    return ''.join(sortie)


def mutf7_encoder(nom):
    sortie, tampon = [], []

    def vider():
        if tampon:
            b = base64.b64encode(''.join(tampon).encode('utf-16-be')).decode('ascii')
            sortie.append('&' + b.rstrip('=').replace('/', ',') + '-')
            tampon.clear()

    for c in nom:
        if 0x20 <= ord(c) <= 0x7e:
            vider()
            sortie.append('&-' if c == '&' else c)
        else:
            tampon.append(c)
    vider()
    return ''.join(sortie)


def _guillemets(nom):
    if any(c in nom for c in '\r\n\0'):
        raise ActionRefusee('nom de dossier invalide')
    return '"' + mutf7_encoder(nom).replace('\\', '\\\\').replace('"', '\\"') + '"'


_RE_LIST = re.compile(r'^\((?P<attributs>[^)]*)\)\s+(?P<delim>NIL|"(?:[^"\\]|\\.)*")\s+(?P<nom>.*)\Z', re.S)
_ROLES_SPECIAUX = {'\\sent': 'envoyes', '\\drafts': 'brouillons', '\\trash': 'corbeille', '\\junk': 'indesirables',
                   '\\archive': 'archive', '\\all': 'archive'}
_ROLES_NOMS = {'sent': 'envoyes', 'sent items': 'envoyes', 'envoyés': 'envoyes', 'drafts': 'brouillons',
               'brouillons': 'brouillons', 'trash': 'corbeille', 'corbeille': 'corbeille', 'spam': 'indesirables',
               'junk': 'indesirables', 'archive': 'archive', 'archives': 'archive',
               # repli par le nom : le rôle annoncé par le serveur prime
               'deleted messages': 'corbeille', 'deleted items': 'corbeille', 'gelöschte elemente': 'corbeille',
               'éléments supprimés': 'corbeille', 'junk e-mail': 'indesirables', 'junk-e-mail': 'indesirables',
               'courrier indésirable': 'indesirables', 'indésirables': 'indesirables'}
_RE_ATOME_ETIQUETTE = re.compile(r'[A-Za-z0-9_.\-]{1,60}')
# noms que le fournisseur réserve à ses libellés système (comparés après casefold)
_LIBELLES_RESERVES = frozenset(('inbox', 'sent', 'sent mail', 'draft', 'drafts', 'trash', 'bin', 'spam', 'junk',
                                'important', 'starred', 'flagged', 'all', 'all mail', 'allmail', 'chats', 'unread',
                                'muted', 'snoozed', 'scheduled', 'outbox', 'gmail', 'googlemail'))
_NOMS_SYSTEME_FR = ('envoyés', 'brouillons', 'corbeille', 'indésirables', 'suivis')
_ECRITURES_CONFONDUES = ('LATIN', 'CYRILLIC', 'GREEK')


def _squelette(nom):
    n = ''.join(c for c in unicodedata.normalize('NFKD', nom) if not unicodedata.combining(c))
    return unicodedata.normalize('NFKC', n.casefold())


_SQUELETTES_RESERVES = frozenset(_squelette(n) for n in (*_LIBELLES_RESERVES, *_NOMS_SYSTEME_FR))


def _reponse_serveur(donnees):
    """Texte d'une réponse refusée, pour le journal : sans caractère de contrôle ni séparateur de ligne, 200 caractères au plus."""
    morceaux = []
    for x in donnees or ():
        for y in (x if isinstance(x, tuple) else (x,)):
            if isinstance(y, (bytes, bytearray)):
                y = bytes(y).decode('utf-8', 'replace')
            if isinstance(y, str):
                morceaux.append(y)
    return ''.join(c if c.isprintable() else ' ' for c in ' '.join(morceaux)).strip()[:200]


def _caractere_de_libelle(c):
    return bool(_RE_ATOME_ETIQUETTE.fullmatch(c)) or (ord(c) > 0x7e and c.isprintable() and not c.isspace())


def libelle_permis(nom):
    """Vrai si un nom d'étiquette peut devenir un libellé : lettres, chiffres, `_ . -`, et tout caractère imprimable
    non ASCII (encodé en UTF-7 modifié à l'envoi) ; ni espace, ni `\\`, ni guillemet, ni contrôle ; pas un libellé
    système, pas une corbeille ni des indésirables (comparés après normalisation NFC)."""
    from mail.regles import dossier_interdit
    if not isinstance(nom, str) or not 1 <= len(nom) <= 60 or not all(_caractere_de_libelle(c) for c in nom):
        return False
    n = unicodedata.normalize('NFC', nom)
    return (not libelle_ambigu(n) and n.casefold() not in _LIBELLES_RESERVES and not dossier_interdit(n)
            and not libelle_trompeur(n))


def libelle_trompeur(nom):
    """Vrai si le nom imite un nom système sans l'être (pleine chasse, accent ajouté, ligature) ou mêle latin,
    cyrillique et grec. Le nom système exact est refusé à part."""
    from mail.regles import dossier_interdit
    if not isinstance(nom, str) or unicodedata.normalize('NFC', nom).casefold() in _LIBELLES_RESERVES or dossier_interdit(nom):
        return False
    s = _squelette(nom)
    if s in _SQUELETTES_RESERVES or s.casefold() == 'nil' or dossier_interdit(s):
        return True
    ecritures = {unicodedata.name(c, '').split(' ')[0] for c in unicodedata.normalize('NFKC', nom) if c.isalpha()}
    return len(ecritures.intersection(_ECRITURES_CONFONDUES)) > 1


def libelle_ambigu(nom):
    """`NIL` (le nul d'IMAP) ou un nom sans lettre ni chiffre (`.`, `..`, `-`) : sens incertain chez le fournisseur."""
    return isinstance(nom, str) and (nom.casefold() == 'nil' or not any(c.isalnum() for c in nom))


def nom_de_libelle(nom):
    """Forme comparable d'un nom de libellé : NFC, sans la casse."""
    return unicodedata.normalize('NFC', nom).casefold()


def libelle_envoye(nom):
    """Nom tel qu'il part dans `X-GM-LABELS` : atome ASCII inchangé, sinon UTF-7 modifié entre guillemets."""
    return nom if _RE_ATOME_ETIQUETTE.fullmatch(nom) else _guillemets(unicodedata.normalize('NFC', nom))
_ACTIONS_MARQUER = {'marquer_lu': ('+', '\\Seen'), 'marquer_non_lu': ('-', '\\Seen'),
                    'drapeau': ('+', '\\Flagged'), 'retirer_drapeau': ('-', '\\Flagged')}


def etat_autorites(fabrique=None, chemins=None, version=None):
    """Ce Python a-t-il des autorités de certification ? Vérifié une fois au lancement. Ne change
    Rien au contexte TLS (la vérification reste exigée) : dit seulement, en clair, qu'une connexion réelle échouera."""
    import os
    import sys
    fabrique = fabrique or ssl.create_default_context
    chemins = chemins or ssl.get_default_verify_paths
    version = version or '%d.%d.%d' % sys.version_info[:3]
    try:
        n = len(fabrique().get_ca_certs())
    except Exception:  # noqa: BLE001 — mesure impossible : dit « inconnu », jamais « présentes »
        return {'etat': 'inconnu', 'autorites': None, 'python': version,
                'texte': 'Autorités de certification de ce Python non mesurées.'}
    if n > 0:
        return {'etat': 'presentes', 'autorites': n, 'python': version,
                'texte': '%d autorités de certification chargées par ce Python (%s).' % (n, version)}
    try:
        p = chemins()
        dossiers = [d for d in (getattr(p, 'capath', None), getattr(p, 'openssl_capath', None)) if d]
        a_la_demande = any(os.path.isdir(d) and os.listdir(d) for d in dossiers)
    except Exception:  # noqa: BLE001
        a_la_demande = False
    if a_la_demande:   # un dossier d'autorités se charge à la demande : get_ca_certs() ne le compte pas
        return {'etat': 'inconnu', 'autorites': 0, 'python': version,
                'texte': 'Autorités de ce Python chargées à la demande : non comptées.'}
    return {'etat': 'absentes', 'autorites': 0, 'python': version,
            'texte': SANS_AUTORITES % (version, version.rsplit('.', 1)[0])}


SANS_AUTORITES = ('Ce Python (%s) n\'a AUCUNE autorité de certification : toute connexion à un vrai serveur '
                  '(IMAP, SMTP, service d\'IA) sera refusée, car Luz Mail ne désactive jamais la vérification. '
                  'Relancez Luz Mail avec /usr/bin/python3, ou ouvrez « Install Certificates.command » dans le '
                  'dossier « Python %s » des Applications, puis relancez.')


def _desguillemeter(t):
    t = t.strip()
    if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
        return re.sub(r'\\(.)', r'\1', t[1:-1])
    return t


def _role(nom, attributs):
    for a in attributs:
        if a.lower() in _ROLES_SPECIAUX:
            return _ROLES_SPECIAUX[a.lower()]
    if nom.upper() == 'INBOX':
        return 'reception'
    feuille = unicodedata.normalize('NFC', re.split(r'[/.]', nom)[-1]).casefold()
    return _ROLES_NOMS.get(feuille, 'autre')


def _nature(attributs):
    """Nature d'un dossier : `tout` (\\All, le dossier qui contient tous les messages), `virtuel` (\\Flagged,
    \\Important), sinon `reel`."""
    a = {x.lower() for x in attributs}
    if '\\all' in a:
        return 'tout'
    if a & {'\\flagged', '\\important'}:
        return 'virtuel'
    return 'reel'


def _role_annonce(attributs, role):
    """Vrai si `role` vient d'un attribut annoncé par le serveur (et non du nom)."""
    return any(_ROLES_SPECIAUX.get(a.lower()) == role for a in attributs)


_NON_SELECTIONNABLE = ('\\noselect', '\\nonexistent')


def _texte(o):
    return o.decode('utf-8', errors='replace') if isinstance(o, (bytes, bytearray)) else str(o)


def _releve_attendue():
    refus = ActionRefusee('UIDVALIDITY attendue absente : relever d\'abord')
    refus.motif = 'releve_attendue'
    return refus


class ImapSmtp(ConnecteurBoite):
    identifiant = 'imap_smtp'
    nom_affiche = 'IMAP'
    protocole = 'imap'
    capacites = Capacite.LIRE | Capacite.MARQUER | Capacite.DEPLACER | Capacite.CORBEILLE
    rythme_max_par_minute = 20

    def __init__(self, reglage):
        erreurs = verifier_reglage(reglage)
        if erreurs:
            raise ErreurConnecteur('réglage refusé : ' + ', '.join(erreurs))
        self.reglage = reglage
        self.derniere_uidvalidity = {}   # dossier : UIDVALIDITY lue au dernier appel (le service la garde)
        self._local = threading.local()  # passe en cours, par fil (une relève d'un autre fil n'y touche jamais)

    def __repr__(self):
        return '<ImapSmtp %s:%d %s>' % (self.reglage.hote, self.reglage.port, self.reglage.tls)

    # --- connexion ----------------------------------------------------------------------------------------------
    def _contexte_tls(self):
        try:
            ctx = ssl.create_default_context(cafile=self.reglage.fichier_ca) if self.reglage.fichier_ca \
                else ssl.create_default_context()
        except (OSError, ssl.SSLError):
            raise CertificatRefuse('fichier de certificat illisible') from None
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        return ctx

    @staticmethod
    def _journal(contexte, evenement, **details):
        j = getattr(contexte, 'journal', None)
        if callable(j):
            try:
                j(evenement, **details)
            except Exception:  # noqa: BLE001 — le journal ne fait jamais tomber le connecteur
                pass

    def _ouvrir(self, contexte):
        r = self.reglage
        if r.hote not in tuple(getattr(contexte, 'hotes_permis', ()) or ()):
            raise HoteInterdit('hôte hors de la liste permise')
        ctx = self._contexte_tls()
        conn = None
        try:
            if r.tls == 'implicite':
                conn = imaplib.IMAP4_SSL(r.hote, r.port, ssl_context=ctx, timeout=r.delai_s)
            else:
                conn = imaplib.IMAP4(r.hote, r.port, timeout=r.delai_s)
                if 'STARTTLS' not in conn.capabilities:
                    raise ServeurIndisponible('le serveur n\'annonce pas STARTTLS : connexion en clair refusée')
                conn.starttls(ssl_context=ctx)
            conn.debug = 0
            if 'LOGINDISABLED' in conn.capabilities:
                raise MotDePasseNonAccepte('le serveur refuse la connexion par mot de passe (LOGINDISABLED)')
            secret = getattr(contexte, 'secret', None)
            if not callable(secret):
                raise AuthentificationRefusee('aucun secret fourni par le service')
            try:
                conn.login(r.identifiant, secret())
            except UnicodeEncodeError:
                raise AuthentificationRefusee('mot de passe non ASCII : non pris en charge (imaplib)') from None
            except imaplib.IMAP4.abort:
                raise ServeurIndisponible('connexion coupée pendant l\'authentification') from None
            except imaplib.IMAP4.error:
                raise AuthentificationRefusee('identifiant ou mot de passe refusé') from None
            finally:
                self._oublier_commandes(conn)
            # imaplib ne lit les capacités qu'avant l'authentification ; Gmail n'annonce MOVE et UIDPLUS qu'après
            # (RFC 3501 § 6.1.1). On relit donc CAPABILITY une fois connecté ; en cas d'échec, l'ancienne liste reste.
            try:
                typ, dat = conn.capability()
                if typ == 'OK' and dat and dat[-1]:
                    conn.capabilities = tuple(_texte(dat[-1]).upper().split())
            except imaplib.IMAP4.error:
                pass
        except ErreurConnecteur:
            self._fermer(conn)
            raise
        except BaseException as e:  # noqa: BLE001
            self._fermer(conn)
            raise self._traduire(e) from None
        self._journal(contexte, 'imap_connexion', hote=r.hote, port=r.port, tls=r.tls)
        return conn

    @staticmethod
    def _oublier_commandes(conn):
        """imaplib garde en mémoire les dernières commandes envoyées (dont LOGIN et son mot de passe)."""
        if conn is not None and isinstance(getattr(conn, '_cmd_log', None), dict):
            conn._cmd_log.clear()

    @staticmethod
    def _traduire(e):
        if isinstance(e, ErreurConnecteur):
            return e
        if isinstance(e, ssl.SSLCertVerificationError):
            return CertificatRefuse('certificat du serveur refusé (non vérifiable)')
        if isinstance(e, (socket.timeout, TimeoutError)):
            return ServeurIndisponible('délai dépassé')
        if isinstance(e, (ssl.SSLError, OSError, EOFError, imaplib.IMAP4.abort)):
            return ServeurIndisponible('serveur indisponible ou connexion coupée')
        if isinstance(e, imaplib.IMAP4.error):
            return ErreurConnecteur('réponse IMAP refusée')
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            return e
        return ErreurConnecteur('erreur inattendue du connecteur')

    def _fermer(self, conn):
        """LOGOUT seulement : jamais CLOSE (qui purgerait les messages marqués supprimés)."""
        if conn is None:
            return
        self._oublier_commandes(conn)
        try:
            conn.logout()
        except BaseException:  # noqa: BLE001
            try:
                conn.shutdown()
            except BaseException:  # noqa: BLE001
                pass

    @contextlib.contextmanager
    def passe(self):
        """Pendant le bloc, `appliquer`
        et `corbeille` de ce fil partagent une connexion, ouverte au premier appel, fermée par LOGOUT à la sortie
        (exception comprise). Connexion perdue ou LOGIN refusé : la passe est morte, aucune reconnexion."""
        if getattr(self._local, 'passe', None) is not None:        # passe imbriquée : l'englobante sert
            yield
            return
        etat = {'conn': None, 'morte': False}
        self._local.passe = etat
        try:
            yield
        finally:
            self._local.passe = None
            conn, etat['conn'] = etat['conn'], None
            self._fermer(conn)

    def _session_de_passe(self, contexte, travail, etat):
        if etat['morte']:
            raise OperationNonTentee('connexion de la passe perdue : opération non tentée')
        if etat['conn'] is None:
            try:
                conn = self._ouvrir(contexte)
            except BaseException as e:
                etat['morte'] = True                                # jamais un second LOGIN dans la passe
                t = self._traduire(e) if isinstance(e, Exception) else e
                if type(t) is ServeurIndisponible:
                    raise OperationNonTentee(str(t)) from None     # pas de connexion : rien n'est parti
                raise
            conn._luz_liste = None                                  # LIST gardé le temps de la passe
            etat['conn'] = conn
        try:
            return travail(etat['conn'])
        except ErreurConnecteur:
            raise                                                   # refus, conflit : la connexion reste bonne
        except BaseException as e:  # noqa: BLE001 — coupure, délai, réponse illisible : plus rien ne part
            etat['morte'] = True
            raise self._traduire(e) from None

    def _session_partagee(self, contexte, travail):
        """`appliquer` et `corbeille` : la connexion de la passe en cours sur ce fil, sinon une connexion à part."""
        etat = getattr(self._local, 'passe', None)
        if etat is not None:
            return self._session_de_passe(contexte, travail, etat)
        return self._session(contexte, travail)

    def _session(self, contexte, travail):
        conn = self._ouvrir(contexte)
        try:
            return travail(conn)
        except ErreurConnecteur:
            raise
        except BaseException as e:  # noqa: BLE001
            raise self._traduire(e) from None
        finally:
            self._fermer(conn)

    # --- lecture ------------------------------------------------------------------------------------------------
    def _lister(self, conn, avec_statut):
        garde = getattr(conn, '_luz_liste', False)                  # False : hors passe, rien n'est gardé
        if not avec_statut and garde:
            return list(garde)
        rendu = self._lister_serveur(conn, avec_statut)
        if not avec_statut and garde is not False:
            conn._luz_liste = list(rendu)
        return rendu

    def _lister_serveur(self, conn, avec_statut):
        typ, donnees = conn.list()
        if typ != 'OK':
            raise ErreurConnecteur('LIST refusé')
        rendu = []
        for item in donnees or []:
            if item is None:
                continue
            if isinstance(item, tuple):          # nom envoyé en littéral {n}
                tete, nom_brut = _texte(item[0]), _texte(item[1])
                m = _RE_LIST.match(tete.rsplit('{', 1)[0].strip() + ' X')
                nom = nom_brut
            else:
                m = _RE_LIST.match(_texte(item))
                nom = _desguillemeter(m.group('nom')) if m else None
            if not m or nom is None:
                continue
            attributs = m.group('attributs').split()
            nom_lisible = mutf7_decoder(nom)
            uidv = None
            if avec_statut and not any(a.lower() in _NON_SELECTIONNABLE for a in attributs):
                t, s = conn.status(_guillemets(nom_lisible), '(UIDVALIDITY)')
                if t == 'OK' and s and s[0]:
                    mu = re.search(r'UIDVALIDITY (\d+)', _texte(s[0]))
                    uidv = int(mu.group(1)) if mu else None
            role = _role(nom_lisible, attributs)
            rendu.append((Dossier(nom_lisible, role, uidv, _nature(attributs), _role_annonce(attributs, role)), attributs))
            if len(rendu) >= DOSSIERS_MAX:
                break
        return rendu

    def dossiers(self, contexte):
        def travail(conn):
            # un dossier non sélectionnable (`[Gmail]`) n'est ni relevé, ni compté, ni une erreur
            liste = [d for d, a in self._lister(conn, avec_statut=True)
                     if not any(x.lower() in _NON_SELECTIONNABLE for x in a)]
            for d in liste:
                if d.uidvalidity is not None:
                    self.derniere_uidvalidity[d.nom] = d.uidvalidity
            return liste
        return self._session(contexte, travail)

    @staticmethod
    def _uidvalidity_ouverte(conn):
        v = conn.untagged_responses.get('UIDVALIDITY')
        try:
            return int(_texte(v[-1])) if v else None
        except (ValueError, TypeError):
            return None

    def _ouvrir_dossier(self, conn, dossier, lecture_seule, attendue):
        typ, _d = conn.select(_guillemets(dossier), readonly=lecture_seule)
        if typ != 'OK':
            raise ErreurConnecteur('dossier introuvable ou refusé')
        trouvee = self._uidvalidity_ouverte(conn)
        if trouvee is not None:
            self.derniere_uidvalidity[dossier] = trouvee
        if attendue is not None and trouvee != attendue:
            raise UidvaliditeChangee(dossier, attendue, trouvee)
        return trouvee

    @staticmethod
    def _attendue(contexte, dossier):
        extra = getattr(contexte, 'extra', None) or {}
        v = extra.get('uidvalidity_attendue')
        if isinstance(v, dict):
            v = v.get(dossier)
        return int(v) if isinstance(v, int) and not isinstance(v, bool) else None

    def relever(self, dossier, depuis_uid, contexte):
        if not isinstance(depuis_uid, int) or isinstance(depuis_uid, bool) or depuis_uid < 0:
            raise ErreurConnecteur('depuis_uid invalide')
        attendue = self._attendue(contexte, dossier)

        def travail(conn):
            self._ouvrir_dossier(conn, dossier, True, attendue)          # EXAMINE : lecture seule
            typ, d = conn.uid('SEARCH', 'UID', '%d:*' % (depuis_uid + 1))
            if typ != 'OK':
                raise ErreurConnecteur('SEARCH refusé')
            uids = sorted({int(x) for x in _texte(d[0] if d else b'').split() if x.isdigit()})
            uids = [u for u in uids if u > depuis_uid][:RELEVE_MAX]      # `n:*` rend toujours le dernier
            messages = []
            for i in range(0, len(uids), LOT_FETCH):
                lot = uids[i:i + LOT_FETCH]
                typ, rep = conn.uid('FETCH', ','.join(str(u) for u in lot),
                                    '(UID FLAGS RFC822.SIZE BODY.PEEK[]<0.%d>)' % OCTETS_LUS_MAX)
                if typ != 'OK':
                    raise ErreurConnecteur('FETCH refusé')
                for uid, drapeaux, octets, taille in self._decouper_fetch(rep):
                    if uid in lot:
                        m = vers_message_brut(octets, uid, dossier, '\\seen' in drapeaux, '\\flagged' in drapeaux)
                        if taille is not None and taille > len(octets):
                            m = dataclasses.replace(m, texte=self._note_partielle(m.texte, len(octets), taille))
                        messages.append(m)
            messages.sort(key=lambda m: m.uid)
            self._journal(contexte, 'imap_releve', nombre=len(messages))
            return messages
        return self._session(contexte, travail)

    @staticmethod
    def _decouper_fetch(rep):
        """Réponse de FETCH (imaplib) : [(uid, {drapeaux en minuscules}, octets, RFC822.SIZE ou None)].
        Une réponse peut porter FLAGS avant OU après le littéral : on lit l'en-tête et la suite ensemble."""
        fiches = []
        for item in rep or []:
            if isinstance(item, tuple):
                fiches.append([_texte(item[0]), item[1] if isinstance(item[1], (bytes, bytearray)) else b''])
            elif isinstance(item, (bytes, bytearray)) and fiches:
                fiches[-1][0] += ' ' + _texte(item)
        rendu = []
        for meta, octets in fiches:
            mu = re.search(r'\bUID (\d+)', meta)
            if not mu:
                continue
            mf = re.search(r'\bFLAGS \(([^)]*)\)', meta)
            drapeaux = {f.lower() for f in (mf.group(1).split() if mf else [])}
            mt = re.search(r'\bRFC822\.SIZE (\d+)', meta)
            rendu.append((int(mu.group(1)), drapeaux, bytes(octets), int(mt.group(1)) if mt else None))
        return rendu

    @staticmethod
    def _note_partielle(texte, lus, taille):
        """Message plus gros que la lecture partielle : on le dit dans le texte (pièces jointes au-delà de la coupe
        non listées, la dernière peut avoir une taille partielle)."""
        note = ('[message lu en partie (%d octets sur %d) : pièces jointes au-delà de la coupe non listées]'
                % (lus, taille))
        return (texte[:TEXTE_MAX - len(note) - 2] + '\n\n' + note) if texte else note

    # --- opérations réversibles ---------------------------------------------------------------------------------
    def appliquer(self, operation, contexte):
        """`operation` = dict : `action`, `parametres` (dict), et l'emplacement IMAP que le service ajoute :
        `dossier`, `uid`, `uidvalidity` (facultatif mais conseillé). Une action non prise en charge lève
        `ActionRefusee` ; rien n'est jamais supprimé."""
        if not isinstance(operation, dict):
            raise ActionRefusee('opération illisible')
        action = operation.get('action')
        params = operation.get('parametres') or {}
        dossier = operation.get('dossier')
        uid = operation.get('uid')
        if not isinstance(dossier, str) or not dossier:
            raise ActionRefusee('emplacement IMAP manquant (dossier, uid)')
        if uid is None:
            # place inconnue depuis un déplacement sans UID rendu : le service relève, puis re-simule (conflit)
            raise ErreurConnecteur('UID inconnu depuis un déplacement : relever d\'abord')
        if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
            raise ActionRefusee('emplacement IMAP manquant (dossier, uid)')
        if action in _ACTIONS_MARQUER or action in ('etiqueter', 'retirer_etiquette'):
            if not self.capacites & Capacite.MARQUER:
                raise ActionRefusee('capacité MARQUER non déclarée')
        elif action in ('deplacer', 'archiver', 'desarchiver', 'suggerer_suppression'):
            if not self.capacites & Capacite.DEPLACER:
                raise ActionRefusee('capacité DEPLACER non déclarée')
        else:
            raise ActionRefusee('action non prise en charge par ce connecteur')
        attendue = operation.get('uidvalidity')
        attendue = attendue if isinstance(attendue, int) and not isinstance(attendue, bool) else None
        if attendue is None:
            raise _releve_attendue()

        def travail(conn):
            self._ouvrir_dossier(conn, dossier, False, attendue)
            self._exiger_message(conn, uid)
            if action in _ACTIONS_MARQUER:
                signe, drapeau = _ACTIONS_MARQUER[action]
                self._stocker(conn, uid, signe, drapeau)
            elif action in ('etiqueter', 'retirer_etiquette'):
                etiquette = params.get('etiquette')
                if not isinstance(etiquette, str):
                    raise ActionRefusee('étiquette manquante')
                signe = '+' if action == 'etiqueter' else '-'
                if operation.get('libelle') is True:      # libellé du fournisseur, vérifié avant
                    if 'X-GM-EXT-1' not in conn.capabilities:
                        raise ActionRefusee('ce serveur ne gère pas les libellés (X-GM-EXT-1 non annoncé)')
                    if not libelle_permis(etiquette):
                        raise ActionRefusee('nom refusé comme libellé (réservé, corbeille, indésirables ou caractères)')
                    # déjà posé : aucun STORE, donc rien à retirer à l'annulation
                    if signe == '+' and self._libelle_present(conn, uid, etiquette, contexte):
                        self._journal(contexte, 'imap_libelle_deja_present')
                        return {'libelle_deja_present': True}
                    # formes + et - seulement : la forme sans signe remplacerait la liste (\Inbox compris = déplacer)
                    envoye = libelle_envoye(etiquette)
                    commande = 'UID STORE %s %sX-GM-LABELS (%s)' % (uid, signe, envoye)
                    self._journal(contexte, 'imap_libelle_commande', commande=commande)
                    try:
                        typ, d = conn.uid('STORE', str(uid), signe + 'X-GM-LABELS', '(%s)' % envoye)
                    except imaplib.IMAP4.abort:
                        raise
                    except imaplib.IMAP4.error as e:    # BAD : imaplib lève au lieu de rendre la réponse
                        typ, d = 'BAD', [str(e)]
                    if typ != 'OK':
                        self._journal(contexte, 'imap_libelle_refuse', commande=commande, reponse=_reponse_serveur(d))
                        raise ErreurConnecteur('libellé refusé par le serveur')
                    if signe == '+':
                        try:
                            pose = self._libelle_present(conn, uid, etiquette, contexte)
                        except ActionRefusee:
                            raise ServeurIndisponible('libellé envoyé, relecture impossible : résultat inconnu') from None
                        if not pose:
                            self._journal(contexte, 'imap_libelle_absent', commande=commande)
                            exc = ActionRefusee('libellé absent après la pose : refusé par la messagerie')
                            exc.motif = 'libelle_refuse'
                            raise exc
                else:
                    if not _RE_ATOME_ETIQUETTE.fullmatch(etiquette):
                        raise ActionRefusee('étiquette non représentable en mot-clé IMAP (lettres ASCII, chiffres, _ . -)')
                    permanents = _texte((conn.untagged_responses.get('PERMANENTFLAGS') or [b''])[-1])
                    if '\\*' not in permanents:
                        raise ActionRefusee('le serveur n\'accepte pas de mot-clé libre (PERMANENTFLAGS sans \\*)')
                    self._stocker(conn, uid, signe, etiquette)
            else:
                if action == 'archiver':
                    cible = self._dossier_de_role(conn, 'archive', self.reglage.dossier_archive)
                    self._refuser_role_interdit(conn, cible)
                elif action == 'suggerer_suppression':
                    # créé au premier usage ; un dossier qui existait déjà demande une confirmation
                    cible, cree = self._dossier_suggestions(conn, operation.get('adoption_permise') is True,
                                                            params.get('dossier'))
                else:   # deplacer, desarchiver (retour au dossier d'origine donné par le service)
                    cible = params.get('dossier')
                    self._refuser_role_interdit(conn, cible)
                if not operation.get('message_id') and 'UIDPLUS' not in conn.capabilities:
                    # sans Message-ID ni nouvel UID, la relève suivante ne le reconnaîtrait pas : refus avant le geste
                    raise ActionRefusee('message sans Message-ID et serveur sans UIDPLUS : déplacement refusé')
                # depuis un dossier `tout` (\\All) ou `virtuel`, une copie (rien n'est retiré de là)
                source = next((_nature(a) for d, a in self._lister(conn, avec_statut=False) if d.nom == dossier), 'reel')
                if source != 'reel' and action == 'archiver':
                    self._journal(contexte, 'imap_operation', action=action)
                    return {'dossier': dossier, 'uid': uid, 'uidvalidity': attendue}   # déjà dans l'archive
                if source != 'reel':
                    nouvel_uid, validite = self._copier(conn, uid, cible)
                else:
                    nouvel_uid, validite = self._deplacer(conn, uid, cible)
                self._journal(contexte, 'imap_operation', action=action)
                place = {'dossier': cible, 'uid': nouvel_uid, 'uidvalidity': validite}
                if action == 'suggerer_suppression' and cree:
                    place['cree'] = True
                return place
            self._journal(contexte, 'imap_operation', action=action)
            return None
        return self._session_partagee(contexte, travail)

    def libelles_annonces(self, contexte):
        """Vrai si le serveur annonce `X-GM-EXT-1` (capacités relues après le LOGIN)."""
        return self._session(contexte, lambda conn: 'X-GM-EXT-1' in conn.capabilities)

    def corbeille(self, message, jeton, contexte):
        """Déplace UN message dans la corbeille du serveur (UID MOVE) ; jamais de suppression définitive.
        Le service a vérifié et consommé le jeton avant l'appel (contrat) ; ici, un jeton vide est refusé."""
        if not jeton:
            raise ActionRefusee('jeton d\'action manquant')
        dossier = getattr(message, 'dossier', None) if not isinstance(message, dict) else message.get('dossier')
        uid = getattr(message, 'uid', None) if not isinstance(message, dict) else message.get('uid')
        if not isinstance(dossier, str) or not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
            raise ActionRefusee('emplacement IMAP manquant (dossier, uid)')
        attendue = self._attendue(contexte, dossier)
        if attendue is None:
            raise _releve_attendue()

        def travail(conn):
            self._ouvrir_dossier(conn, dossier, False, attendue)
            self._exiger_message(conn, uid)
            cible = self._corbeille_annoncee(conn)
            if cible == dossier:
                raise ActionRefusee('message déjà dans la corbeille')
            nouvel_uid, _validite = self._deplacer(conn, uid, cible)
            self._journal(contexte, 'imap_corbeille')
            return {'dossier_origine': dossier, 'uid': uid, 'dossier_cible': cible, 'uid_cible': nouvel_uid}
        return self._session_partagee(contexte, travail)

    def copier_envoye(self, octets, contexte):
        """`APPEND` des octets envoyés dans le dossier de rôle `envoyes` (drapeau \\Seen) ; aucun dossier créé."""
        if not isinstance(octets, (bytes, bytearray)) or not octets:
            raise ActionRefusee('message vide')

        def travail(conn):
            cible = self._dossier_de_role(conn, 'envoyes', None)
            typ, _d = conn.append(_guillemets(cible), '(\\Seen)', None, bytes(octets))
            if typ != 'OK':
                raise ErreurConnecteur('APPEND refusé')
            self._journal(contexte, 'imap_copie_envoyes')
            return {'dossier': cible}
        return self._session(contexte, travail)

    @staticmethod
    def _exiger_message(conn, uid):
        typ, d = conn.uid('SEARCH', 'UID', str(uid))
        present = typ == 'OK' and d and str(uid) in _texte(d[0] or b'').split()
        if not present:
            raise ErreurConnecteur('message absent du dossier (déjà déplacé ?)')

    @classmethod
    def _libelle_present(cls, conn, uid, etiquette, contexte=None):
        """Lit les libellés du message par `UID FETCH <uid> (X-GM-LABELS)` et les compare sans la casse. Réponse
        refusée, illisible ou sans ce message : `ActionRefusee`, on ne pose rien sans savoir."""
        commande = 'UID FETCH %s (X-GM-LABELS)' % uid
        try:
            typ, rep = conn.uid('FETCH', str(uid), '(X-GM-LABELS)')
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error as e:
            typ, rep = 'BAD', [str(e)]
        if typ != 'OK':
            cls._journal(contexte, 'imap_libelle_refuse', commande=commande, reponse=_reponse_serveur(rep))
        morceaux = []
        for item in rep or []:
            for x in (item if isinstance(item, tuple) else (item,)):
                if isinstance(x, (bytes, bytearray, str)):
                    morceaux.append(_texte(x))
        texte = ' '.join(morceaux)
        m = re.search(r'X-GM-LABELS \(((?:"(?:[^"\\]|\\.)*"|[^()"])*)\)', texte)
        if typ != 'OK' or m is None or not re.search(r'\bUID %d\b' % uid, texte):
            raise ActionRefusee('libellés du message illisibles : rien n’est posé')
        noms = [re.sub(r'\\(.)', r'\1', q) if q else a
                for q, a in re.findall(r'"((?:[^"\\]|\\.)*)"|([^\s"]+)', m.group(1))]
        cherche = nom_de_libelle(etiquette)
        return any(nom_de_libelle(mutf7_decoder(n)) == cherche for n in noms)

    @staticmethod
    def _stocker(conn, uid, signe, drapeau):
        typ, _d = conn.uid('STORE', str(uid), signe + 'FLAGS.SILENT', '(%s)' % drapeau)
        if typ != 'OK':
            raise ErreurConnecteur('STORE refusé')

    def _dossier_de_role(self, conn, role, nom_regle):
        dossiers = [d for d, _a in self._lister(conn, avec_statut=False)]
        if nom_regle:
            if any(d.nom == nom_regle for d in dossiers):
                return nom_regle
            raise ActionRefusee('dossier « %s » absent du serveur' % role)
        liste = self._lister(conn, avec_statut=False)
        # le rôle annoncé par le serveur (attribut) prime sur le rôle deviné par le nom
        for d, a in sorted(liste, key=lambda x: not _role_annonce(x[1], role)):
            if d.role == role and not any(x.lower() in _NON_SELECTIONNABLE for x in a):
                return d.nom
        raise ActionRefusee('aucun dossier « %s » sur le serveur' % role)

    def _corbeille_annoncee(self, conn):
        """La corbeille d'un clic = le `dossier_corbeille` réglé (présent au serveur), sinon le dossier
        que le serveur annonce `\\Trash` ; un dossier dont le rôle n'est deviné que par son nom est refusé."""
        liste = self._lister(conn, avec_statut=False)
        r = self.reglage.dossier_corbeille
        if r:
            if any(d.nom == r for d, _a in liste):
                return r
            raise ActionRefusee('dossier « corbeille » réglé absent du serveur')
        for d, a in liste:
            if _role_annonce(a, 'corbeille') and not any(x.lower() in _NON_SELECTIONNABLE for x in a):
                return d.nom
        raise ActionRefusee('le serveur n\'annonce aucune corbeille (\\Trash) : rien n\'est déplacé')

    def _refuser_role_interdit(self, conn, cible):
        """Jamais `deplacer` vers la corbeille ou les indésirables, d'après le rôle lu sur le serveur (attributs
        `\\Trash`, `\\Junk`), le `dossier_corbeille` du réglage, ou un nom usuel ; refus avant tout MOVE."""
        from mail.regles import ROLES_INTERDITS, dossier_interdit
        if not isinstance(cible, str) or dossier_interdit(cible) or cible == self.reglage.dossier_corbeille:
            raise ActionRefusee('corbeille et indésirables : clic seulement')
        if any(d.nom == cible and (d.role in ROLES_INTERDITS or any(_role_annonce(a, r) for r in ROLES_INTERDITS))
               for d, a in self._lister(conn, avec_statut=False)):
            raise ActionRefusee('corbeille et indésirables : clic seulement')

    def _dossier_suggestions(self, conn, adoption_permise=False, nom=None):
        """Le dossier des suggestions sous le nom choisi par le service, créé par `CREATE` (RFC 3501 § 6.3.3)
        s'il manque, puis exigé au LIST suivant. Jamais un second dossier sous l'autre nom. Rien n'est supprimé."""
        from mail.regles import DOSSIER_SUGGESTIONS, DOSSIERS_SUGGESTIONS
        cible = DOSSIER_SUGGESTIONS if nom is None else nom
        if cible not in DOSSIERS_SUGGESTIONS:
            raise ActionRefusee('nom de dossier des suggestions inconnu')
        self._refuser_role_interdit(conn, cible)
        presents = {d.nom for d, _a in self._lister(conn, avec_statut=False)}
        if cible not in presents and presents & set(DOSSIERS_SUGGESTIONS):
            raise ActionRefusee('un dossier des suggestions existe déjà sous un autre nom : relevez la boîte')
        if cible in presents:
            if not adoption_permise:      # il existait déjà : rien n'est déplacé sans accord
                exc = ActionRefusee('dossier des suggestions déjà présent : confirmation demandée')
                exc.motif = 'dossier_suggestions_preexistant'
                raise exc
            return cible, False
        typ, _d = conn.create(_guillemets(cible))
        if getattr(conn, '_luz_liste', False) is not False:
            conn._luz_liste = None                                  # dossier créé : LIST relu une fois
        if not any(d.nom == cible for d, _a in self._lister(conn, avec_statut=False)):
            raise ErreurConnecteur('dossier des suggestions non créé (%s)' % ('refusé' if typ != 'OK' else 'absent'))
        return cible, True

    def _deplacer(self, conn, uid, cible):
        if 'MOVE' not in conn.capabilities:
            raise ActionRefusee('le serveur n\'annonce pas MOVE : déplacement refusé (pas de purge en V1)')
        if not isinstance(cible, str) or not cible:
            raise ActionRefusee('dossier cible manquant')
        if not any(d.nom == cible for d, _a in self._lister(conn, avec_statut=False)):
            raise ActionRefusee('dossier cible absent (aucune création automatique)')
        conn.untagged_responses.pop('COPYUID', None)        # imaplib la garderait d'une commande à l'autre
        typ, _d = conn.uid('MOVE', str(uid), _guillemets(cible))
        if typ != 'OK':
            raise ErreurConnecteur('MOVE refusé')
        return self._copyuid(conn, uid)

    def _copier(self, conn, uid, cible):
        """`UID COPY` (RFC 3501) : rien n'est retiré du dossier source."""
        if not isinstance(cible, str) or not cible:
            raise ActionRefusee('dossier cible manquant')
        if not any(d.nom == cible for d, _a in self._lister(conn, avec_statut=False)):
            raise ActionRefusee('dossier cible absent (aucune création automatique)')
        conn.untagged_responses.pop('COPYUID', None)
        typ, d = conn.uid('COPY', str(uid), _guillemets(cible))
        if typ != 'OK':
            raise ErreurConnecteur('COPY refusé')
        m = re.search(r'\[COPYUID (\d+) (\d+) (\d+)\]', _texte((d or [b''])[-1] or b''))
        if m and int(m.group(2)) == uid:          # COPYUID dans la réponse étiquetée (RFC 4315)
            return int(m.group(3)), int(m.group(1))
        return self._copyuid(conn, uid)

    @staticmethod
    def _copyuid(conn, uid):
        """(nouvel UID, UIDVALIDITY du dossier cible) lus dans `[COPYUID uv src dst]` (UIDPLUS, RFC 4315), ou (None, None)."""
        v = conn.untagged_responses.pop('COPYUID', None)
        try:
            uv, src, dst = _texte(v[-1]).split()[:3]
            if src.isdigit() and dst.isdigit() and int(src) == uid:
                return int(dst), int(uv)
        except (TypeError, ValueError, IndexError):
            pass
        return None, None
