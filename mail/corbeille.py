# SPDX-License-Identifier: MIT
"""Mise à la corbeille sur clic (contrat `contrats/http-routes.md`, routes `/api/corbeille/*`).

Seul chemin vers la corbeille : aperçu (rien n'est déplacé) : jeton d'action à usage unique lié à l'empreinte des
messages montrés : `connecteur.corbeille` (`UID MOVE`). Ce n'est NI une action de règle (`regles.INTERDITES`), NI un
outil de la prise IA, NI une action d'une proposition de l'assistant, NI une action de groupe (`GROUPE_CLIC`) : la voie
`appliquer` des règles et des propositions n'a aucune action « corbeille » et refuse toujours ces dossiers.
Aucune suppression définitive : ni `EXPUNGE`, ni `STORE \\Deleted`, ni `CLOSE`. Le journal ne reçoit ni objet ni adresse."""
from __future__ import annotations

import hashlib
import json

from mail import regles
from mail.connecteur import ActionRefusee, Capacite, ErreurConnecteur, OperationNonTentee, ServeurIndisponible
from socle import stockage
from socle.http_local import ErreurHTTP

CORBEILLE_MAX = 30
PHRASE = ('%s dans %s. Votre fournisseur les efface après un temps ; Luz Mail ne supprime rien.')
SANS_CORBEILLE = ('Votre boîte n’annonce pas de corbeille : rien n’est déplacé. Réglez son nom dans les réglages '
                  'avancés de la boîte (« Dossier corbeille du serveur »).')


def _empreinte(messages):
    brut = json.dumps([[m['id'], m['dossier'], m['uid'], m['uidvalidity'], m['dossier_cible']] for m in messages],
                      ensure_ascii=False)
    return hashlib.sha256(('corbeille|' + brut).encode('utf-8')).hexdigest()


def _lieu(messages):
    """L'aperçu nomme le dossier cible."""
    cibles = sorted({m['dossier_cible'] for m in messages})
    if len(cibles) == 1:
        return '« %s », la corbeille de votre boîte' % cibles[0]
    if cibles:
        return 'la corbeille de chaque boîte (%s)' % ', '.join('« %s »' % c for c in cibles)
    return 'la corbeille de votre boîte'


def _lien(empreinte):
    return hashlib.sha256(('corbeille|clic|' + empreinte).encode('utf-8')).hexdigest()


class GestionCorbeille:
    """Mélangée à `Services` (même base, même journal, mêmes jetons)."""

    def _corbeille_de(self, boite):
        """La même règle que le connecteur : le dossier réglé (`dossier_corbeille`), sinon le
        dossier de rôle `corbeille` annoncé par le serveur (`\\Trash`, `role_annonce` = 1 écrit à la relève) ; un rôle
        deviné par le nom seul ne compte pas (refus `pas_de_corbeille` à l'aperçu, avant tout jeton)."""
        l = self.cx.execute('SELECT dossier_corbeille FROM boite_imap WHERE boite_id = ?', (boite,)).fetchone()
        if l and l[0]:
            return l[0]
        l = self.cx.execute("SELECT nom FROM dossier WHERE boite_id = ? AND role = 'corbeille' AND role_annonce = 1 "
                            "ORDER BY nom LIMIT 1",
                            (boite,)).fetchone()
        return l[0] if l else None

    def _dans_corbeille(self, vue):
        return (self._role_interdit(vue['dossier'], vue['boite']) or regles.dossier_interdit(vue['dossier'])
                or vue['dossier'] == self._corbeille_de(vue['boite']))

    def _plan_corbeille(self, p, permis):
        if set(p) - set(permis):
            raise ErreurHTTP(422, 'champ_inconnu', 'Champs permis : ' + ', '.join(permis))
        ids = p.get('messages')
        if (not isinstance(ids, list) or not 1 <= len(ids) <= CORBEILLE_MAX or not all(isinstance(i, str) for i in ids)
                or len(set(ids)) != len(ids)):
            raise ErreurHTTP(422, 'messages_invalides', '1 à %d identifiants distincts' % CORBEILLE_MAX)
        messages, ecartes = [], []
        for mid in ids:
            vue = self._vue(mid)
            if vue is None:
                raise ErreurHTTP(404, 'message_inconnu', 'Message inconnu')
            if self._dans_corbeille(vue):
                ecartes.append({'message_id': mid, 'motif': 'deja_dans_corbeille_ou_indesirables'})
                continue
            if self._intention_restee(mid):
                ecartes.append({'message_id': mid, 'motif': 'a_rapprocher'})
                continue
            if not (isinstance(vue['_uid'], int) and vue['_uid'] > 0):
                ecartes.append({'message_id': mid, 'motif': 'releve_attendue'})
                continue
            cible = self._corbeille_de(vue['boite'])
            if cible is None:
                raise ErreurHTTP(409, 'pas_de_corbeille', SANS_CORBEILLE)
            uv = self.cx.execute('SELECT uidvalidity FROM dossier WHERE boite_id = ? AND nom = ?',
                                 (vue['boite'], vue['dossier'])).fetchone()
            messages.append({'id': mid, 'boite': vue['boite'], 'dossier': vue['dossier'], 'uid': vue['_uid'],
                             'uidvalidity': uv[0] if uv else None, 'dossier_cible': cible})
        return messages, ecartes, _empreinte(messages)

    def corbeille_apercu(self, parametres):
        messages, ecartes, empreinte = self._plan_corbeille(parametres, ('messages',))
        rendu = {'messages': [{k: m[k] for k in ('id', 'boite', 'dossier', 'dossier_cible')} for m in messages],
                 'nombre': len(messages), 'ecartes': ecartes, 'empreinte': empreinte, 'jeton': None, 'expire_le': None,
                 'phrase': PHRASE % ('1 message ira' if len(messages) == 1 else '%d messages iront' % len(messages),
                                     _lieu(messages))}
        if messages:
            rendu['jeton'], rendu['expire_le'] = self._emettre_jeton('corbeille', _lien(empreinte))
        return rendu

    def corbeille_executer(self, parametres):
        """Clic « Confirmer » : jeton consommé avant toute commande IMAP ; un message à la fois."""
        messages, _ecartes, empreinte = self._plan_corbeille(parametres, ('messages', 'jeton', 'empreinte'))
        if parametres.get('empreinte') != empreinte:
            raise ErreurHTTP(409, 'apercu_perime', 'Les messages ont changé depuis l’aperçu : rien n’est déplacé.')
        self._consommer_jeton(parametres.get('jeton'), 'corbeille', _lien(empreinte))
        jeton = parametres['jeton']
        deplaces, conflits, echecs, a_rapprocher = [], [], [], []
        with self._passes_imap():        # une connexion par boîte pour tout le clic
            for m in messages:
                connecteur = self.connecteurs.get(m['boite'])
                if connecteur is None or not getattr(connecteur, 'capacites', 0) & Capacite.CORBEILLE:
                    echecs.append({'message_id': m['id'], 'motif': 'corbeille_non_prise_en_charge'})
                    continue
                uv = m['uidvalidity']
                if uv is None and getattr(connecteur, 'protocole', '') == 'imap':
                    echecs.append({'message_id': m['id'], 'motif': 'releve_attendue'})
                    continue
                self._ecrire_intention(m['id'], m['boite'], 'corbeille')
                try:
                    preuve = connecteur.corbeille({'dossier': m['dossier'], 'uid': m['uid']}, jeton, self._contexte(
                        m['boite'], {'uidvalidity_attendue': {m['dossier']: uv}} if uv is not None else None))
                except ActionRefusee:
                    self._retirer_intention(m['id'])
                    echecs.append({'message_id': m['id'], 'motif': 'action_refusee'})
                    continue
                except OperationNonTentee:
                    self._retirer_intention(m['id'])
                    conflits.append({'message_id': m['id'], 'motif': 'serveur'})
                    continue
                except ServeurIndisponible:     # coupure pendant la commande : résultat inconnu
                    a_rapprocher.append({'message_id': m['id'], 'motif': 'a_rapprocher'})
                    continue
                except ErreurConnecteur as exc:
                    self._retirer_intention(m['id'])
                    if getattr(exc, 'motif', None) == 'releve_attendue':     # numérotation du dossier changée
                        echecs.append({'message_id': m['id'], 'motif': 'releve_attendue'})
                        continue
                    conflits.append({'message_id': m['id'], 'motif': 'serveur'})
                    continue
                except Exception:  # noqa: BLE001 — un échec n'empêche pas les autres
                    a_rapprocher.append({'message_id': m['id'], 'motif': 'a_rapprocher'})
                    continue
                cible = preuve.get('dossier_cible') if isinstance(preuve, dict) else None
                cible = cible if isinstance(cible, str) and cible else m['dossier_cible']
                nuid = preuve.get('uid_cible') if isinstance(preuve, dict) else None
                nuid = nuid if isinstance(nuid, int) and not isinstance(nuid, bool) and nuid > 0 else None
                try:
                    with stockage.transaction(self.cx):
                        self.cx.execute('UPDATE message SET dossier = ?, uid = COALESCE(?, -rowid) WHERE id = ?',
                                        (cible, nuid, m['id']))
                        self.cx.execute('INSERT OR REPLACE INTO corbeille_trace (message_id, boite_id, origine, cible, le) '
                                        'VALUES (?,?,?,?,?)', (m['id'], m['boite'], m['dossier'], cible, self._t()))
                        self.cx.execute('DELETE FROM intention WHERE message_id = ?', (m['id'],))
                except Exception:  # noqa: BLE001 — déplacé chez le fournisseur, pas en local
                    a_rapprocher.append({'message_id': m['id'], 'motif': 'a_rapprocher'})
                    continue
                self._noter('corbeille_message', message=m['id'], boite=m['boite'])
                deplaces.append(m['id'])
        for x in a_rapprocher:
            self._noter('corbeille_a_rapprocher', message=x['message_id'])
        self._noter('corbeille_clic', nombre=len(deplaces), conflits=len(conflits), echecs=len(echecs))
        return {'deplaces': deplaces, 'conflits': conflits, 'echecs': echecs, 'a_rapprocher': a_rapprocher}

    def _origine_corbeille(self, vue):
        """Dossier d'où un clic « Mettre à la corbeille » a sorti ce message, s'il y est encore ; sinon None."""
        l = self.cx.execute('SELECT origine, cible FROM corbeille_trace WHERE message_id = ?', (vue['id'],)).fetchone()
        if l and l[1] == vue['dossier'] and l[0] != vue['dossier']:
            return l[0]
        return None
