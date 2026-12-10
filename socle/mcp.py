# SPDX-License-Identifier: MIT
"""Transport JSON-RPC 2.0 sur des lignes UTF-8 (MCP, transport stdio) ; aucune dépendance réseau ni HTTP.

Copie corrigée de `luz-emploi/socle/mcp.py` (voir `socle/PROVENANCE.md`) :
- motif validé par `re.fullmatch` (jamais `re.search`) ; version du protocole choisie dans une liste
  supportée, jamais renvoyée telle quelle ;
- ligne d'entrée bornée (LIGNE_MAX) : une ligne trop longue est vidée jusqu'à sa fin, une erreur JSON-RPC est
  rendue et le processus continue ; réponse bornée (REPONSE_MAX) ;
- champ `instructions` d'`initialize` fourni par les outils ;
- `ping` rend `{}` ; les notifications (`notifications/initialized`…) ne reçoivent aucune réponse ;
- lecture et écriture en octets UTF-8 (un client peut lancer la prise sous une locale C).
Un refus métier (`Refus`) devient un résultat d'outil `isError: true` lisible par le modèle."""
from __future__ import annotations

import datetime
import json
import re
import sys

LIGNE_MAX = 1024 * 1024            # 1 Mio par requête (une ligne)
REPONSE_MAX = 1024 * 1024          # 1 Mio par réponse
VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')


class ParametresInvalides(ValueError):
    pass


class Refus(Exception):
    """Refus lisible (prise éteinte, débit, boîte non confiée…) : rendu au modèle, jamais une erreur interne."""


def valider(valeur, schema):
    """Valide le sous-ensemble du schéma JSON utilisé par le contrat MCP."""
    types = {'object': dict, 'array': list, 'string': str, 'integer': int,
             'number': (int, float), 'boolean': bool, 'null': type(None)}
    genre = schema.get('type')
    if genre and (not isinstance(valeur, types[genre]) or
                  genre in ('integer', 'number') and isinstance(valeur, bool)):
        raise ParametresInvalides('type invalide')
    if 'enum' in schema and (valeur not in schema['enum'] or isinstance(valeur, bool)):
        raise ParametresInvalides('valeur hors enum')
    if isinstance(valeur, dict):
        proprietes = schema.get('properties', {})
        if any(cle not in valeur for cle in schema.get('required', [])):
            raise ParametresInvalides('parametre obligatoire absent')
        if schema.get('additionalProperties') is False and set(valeur) - set(proprietes):
            raise ParametresInvalides('parametre inconnu')
        for cle, element in valeur.items():
            if cle in proprietes:
                valider(element, proprietes[cle])
    if isinstance(valeur, list):
        if not schema.get('minItems', 0) <= len(valeur) <= schema.get('maxItems', len(valeur)):
            raise ParametresInvalides('nombre d elements hors limites')
        if 'items' in schema:
            for element in valeur:
                valider(element, schema['items'])
    if isinstance(valeur, str):
        if not schema.get('minLength', 0) <= len(valeur) <= schema.get('maxLength', len(valeur)):
            raise ParametresInvalides('longueur invalide')
        if 'pattern' in schema and not re.fullmatch(schema['pattern'], valeur):
            raise ParametresInvalides('format invalide')
        if schema.get('format') == 'date':
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', valeur):
                    raise ValueError()
                datetime.date.fromisoformat(valeur)
            except ValueError:
                raise ParametresInvalides('date invalide')
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
        if valeur < schema.get('minimum', valeur) or valeur > schema.get('maximum', valeur):
            raise ParametresInvalides('nombre hors limites')


def _refuser_constante(_):
    raise ValueError('constante JSON refusée')


class ServeurMCP:
    def __init__(self, outils):
        self.outils = outils

    def traiter(self, requete):
        if not isinstance(requete, dict) or requete.get('jsonrpc') != '2.0' or not isinstance(requete.get('method'), str):
            return self._erreur(None, -32600, 'Requete invalide')
        identifiant = requete.get('id')
        notification = 'id' not in requete
        methode = requete['method']
        params = requete.get('params', {})
        try:
            if not isinstance(params, dict):
                raise ParametresInvalides('objet attendu')
            if methode == 'initialize':
                demandee = params.get('protocolVersion')
                resultat = {'protocolVersion': demandee if demandee in VERSIONS else VERSIONS[0],
                            'capabilities': {'tools': {'listChanged': False}},
                            'serverInfo': {'name': self.outils.nom_serveur, 'version': '1'},
                            'instructions': self.outils.instructions}
            elif methode == 'ping':
                resultat = {}
            elif methode.startswith('notifications/'):
                return None
            elif methode == 'tools/list':
                if set(params) - {'cursor', '_meta'}:
                    raise ParametresInvalides('parametres inconnus')
                resultat = {'tools': self.outils.lister()}
            elif methode == 'tools/call':
                if set(params) - {'name', 'arguments', '_meta'} or not isinstance(params.get('name'), str):
                    raise ParametresInvalides('appel invalide')
                try:
                    donnees = self.outils.appeler(params['name'], params.get('arguments', {}))
                except Refus as refus:
                    resultat = {'content': [{'type': 'text', 'text': str(refus)}], 'isError': True}
                else:
                    resultat = {'content': [{'type': 'text', 'text': json.dumps(donnees, ensure_ascii=False)}],
                                'isError': False}
            else:
                return None if notification else self._erreur(identifiant, -32601, 'Methode inconnue')
        except ParametresInvalides:
            return None if notification else self._erreur(identifiant, -32602, 'Parametres invalides')
        except Exception:  # noqa: BLE001 — aucune trace ni texte interne ne sort
            return None if notification else self._erreur(identifiant, -32603, 'Erreur interne')
        return None if notification else {'jsonrpc': '2.0', 'id': identifiant, 'result': resultat}

    @staticmethod
    def _erreur(identifiant, code, message):
        return {'jsonrpc': '2.0', 'id': identifiant, 'error': {'code': code, 'message': message}}

    @staticmethod
    def lignes(flux, limite=LIGNE_MAX):
        """Lignes en octets ; une ligne de plus de `limite` octets est vidée jusqu'à sa fin et rendue comme None."""
        while True:
            ligne = flux.readline(limite + 1)
            if not ligne:
                return
            if len(ligne) > limite and not ligne.endswith(b'\n'):
                while True:
                    reste = flux.readline(65536)
                    if not reste or reste.endswith(b'\n'):
                        break
                yield None
                continue
            yield ligne

    def repondre(self, ligne):
        """Une ligne d'octets -> la réponse (dict) ou None (notification, ligne vide)."""
        if ligne is None:
            return self._erreur(None, -32600, 'Requete trop longue')
        if not ligne.strip():
            return None
        try:
            requete = json.loads(ligne.decode('utf-8'), parse_constant=_refuser_constante)
        except (ValueError, UnicodeDecodeError):
            return self._erreur(None, -32700, 'JSON invalide')
        return self.traiter(requete)

    def servir(self, entree=None, sortie=None):
        entree = entree if entree is not None else sys.stdin.buffer
        sortie = sortie if sortie is not None else sys.stdout.buffer
        for ligne in self.lignes(entree):
            reponse = self.repondre(ligne)
            if reponse is None:
                continue
            octets = (json.dumps(reponse, ensure_ascii=False) + '\n').encode('utf-8')
            if len(octets) > REPONSE_MAX:
                octets = (json.dumps(self._erreur(reponse.get('id'), -32603, 'Reponse trop volumineuse')) + '\n').encode('utf-8')
            sortie.write(octets)
            sortie.flush()
