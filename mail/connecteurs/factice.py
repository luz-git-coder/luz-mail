# SPDX-License-Identifier: MIT
"""Connecteur factice : messages fictifs fournis au constructeur, gardés en mémoire.
Aucun réseau, aucun disque, aucun secret. Sert la démo (`--demo`) et les tests.

Il tient un « serveur » en mémoire, modifiable. `appliquer` y répercute une opération
réversible (lu, drapeau, déplacement, archivage) et lève `ErreurConnecteur` si le message n'y est
plus (déplacé ou disparu entre-temps : le service le signale en conflit). `retirer` et
`deplacer_ailleurs` simulent un autre client qui touche la boîte (aides de test).

Forme de l'opération reçue : `contrats/connecteur-boite.md` (dict `action`, `parametres`, `boite`, `dossier`, `uid`,
`uidvalidity`, `message_id`). `deplacer` rend le nouvel emplacement ; `archiver` n'est ici qu'un drapeau."""
from __future__ import annotations

from dataclasses import replace

from mail.connecteur import (ActionRefusee, Capacite, ConnecteurBoite, Dossier, ErreurConnecteur,
                             RELEVE_MAX)

_BESOIN = {'marquer_lu': Capacite.MARQUER, 'marquer_non_lu': Capacite.MARQUER,
           'drapeau': Capacite.MARQUER, 'retirer_drapeau': Capacite.MARQUER,
           'deplacer': Capacite.DEPLACER, 'suggerer_suppression': Capacite.DEPLACER, 'archiver': Capacite.DEPLACER, 'desarchiver': Capacite.DEPLACER}


class Factice(ConnecteurBoite):
    identifiant = 'factice'
    nom_affiche = 'Boîte factice (démonstration)'
    protocole = 'factice'
    capacites = Capacite.LIRE | Capacite.MARQUER | Capacite.DEPLACER
    rythme_max_par_minute = 60

    def __init__(self, messages=(), libelles=False, dossiers_annonces=(), corbeille=False):
        # démonstration : options toutes éteintes par défaut ; aucun réseau dans aucun cas
        self._libelles = libelles is True
        self._annonces = dict(dossiers_annonces)      # {nom: rôle}, par exemple corbeille et indésirables
        self.libelles = {}                            # message_id -> libellés « serveur » (en mémoire)
        if corbeille is True:
            self.capacites = Factice.capacites | Capacite.CORBEILLE
        self._boite = {(m.dossier, m.uid): m for m in messages}
        self.archives = set()   # (dossier, uid) archivés côté « serveur »
        self.operations = []    # ce que `appliquer` a reçu ; rien n'est envoyé nulle part

    def dossiers(self, contexte):
        noms = sorted({d for d, _ in self._boite} | {'INBOX'} | set(self._annonces))
        return [Dossier(n, 'reception' if n == 'INBOX' else self._annonces.get(n, 'autre'), 1,
                        annonce=n in self._annonces) for n in noms]

    def libelles_annonces(self, contexte):
        return self._libelles

    def corbeille(self, message, jeton, contexte):
        """Clic « Mettre à la corbeille » (démonstration) : déplacement EN mémoire vers le dossier annoncé `corbeille`."""
        if not self.capacites & Capacite.CORBEILLE or not jeton:
            raise ActionRefusee('Corbeille non prise en charge.')
        cible = next((n for n, r in sorted(self._annonces.items()) if r == 'corbeille'), None)
        if cible is None:
            raise ActionRefusee('Aucune corbeille annoncée.')
        cle = (message.get('dossier'), message.get('uid'))
        if cle not in self._boite:
            raise ErreurConnecteur('Message introuvable sur le serveur.')
        nouveau = self._deplacer(cle, cible)
        self.operations.append({'action': 'corbeille', 'dossier': cle[0], 'uid': cle[1]})
        return {'dossier_origine': cle[0], 'uid': cle[1], 'dossier_cible': nouveau[0], 'uid_cible': nouveau[1]}

    def relever(self, dossier, depuis_uid, contexte):
        choisis = sorted((m for (d, u), m in self._boite.items() if d == dossier and u > depuis_uid),
                         key=lambda m: m.uid)
        return choisis[:RELEVE_MAX]

    def _trouver(self, operation):
        cle = (operation.get('dossier'), operation.get('uid'))
        m = self._boite.get(cle)
        mid = operation.get('message_id')
        if m is not None and (not mid or m.message_id == mid):
            return cle
        if mid:
            for k, autre in self._boite.items():
                if k[0] == operation.get('dossier') and autre.message_id == mid:
                    return k
        raise ErreurConnecteur('Message introuvable sur le serveur.')

    def _prochain_uid(self, dossier):
        return max([u for d, u in self._boite if d == dossier] + [0]) + 1

    def appliquer(self, operation, contexte):
        action = operation.get('action')
        if action in ('etiqueter', 'retirer_etiquette') and operation.get('libelle') is True and self._libelles:
            cle = self._trouver(operation)
            nom = (operation.get('parametres') or {}).get('etiquette')
            noms = self.libelles.setdefault(self._boite[cle].message_id, set())
            if action == 'etiqueter':
                noms.add(nom)
            else:
                noms.discard(nom)
            self.operations.append(dict(operation))
            return None
        besoin = _BESOIN.get(action)
        if besoin is None or not self.capacites & besoin:
            raise ActionRefusee('Action non prise en charge.')
        cle = self._trouver(operation)
        m = self._boite[cle]
        if action in ('marquer_lu', 'marquer_non_lu'):
            self._boite[cle] = replace(m, lu=action == 'marquer_lu')
        elif action in ('drapeau', 'retirer_drapeau'):
            self._boite[cle] = replace(m, drapeau=action == 'drapeau')
        elif action in ('deplacer', 'suggerer_suppression'):
            from mail.regles import DOSSIER_SUGGESTIONS, est_dossier_suggestions
            nom = operation['parametres'].get('dossier')
            nouveau = self._deplacer(cle, (nom if est_dossier_suggestions(nom) else DOSSIER_SUGGESTIONS)
                                     if action == 'suggerer_suppression' else operation['parametres']['dossier'])
            self.operations.append(dict(operation))
            return {'dossier': nouveau[0], 'uid': nouveau[1], 'uidvalidity': 1}   # emplacement rendu (contrat)
        elif action == 'archiver':
            self.archives.add(cle)
        else:
            self.archives.discard(cle)
        self.operations.append(dict(operation))
        return None

    def _deplacer(self, cle, destination):
        m = self._boite.pop(cle)
        nouveau = (destination, self._prochain_uid(destination))
        self._boite[nouveau] = replace(m, dossier=destination, uid=nouveau[1])
        if cle in self.archives:
            self.archives.discard(cle)
            self.archives.add(nouveau)
        return nouveau

    # ---- aides de test : un autre client touche la boîte ----
    def ajouter(self, message):
        self._boite[(message.dossier, message.uid)] = message

    def retirer(self, dossier, uid):
        del self._boite[(dossier, uid)]

    def deplacer_ailleurs(self, dossier, uid, destination):
        self._deplacer((dossier, uid), destination)

    def message(self, message_id):
        """Lecture de l'état « serveur » d'un message (tests)."""
        for m in self._boite.values():
            if m.message_id == message_id:
                return m
        return None
