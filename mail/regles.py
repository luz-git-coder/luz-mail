# SPDX-License-Identifier: MIT
"""Moteur de règles de tri, format 1 (`contrats/regle-format.md`).

- `valider(definition)` : liste d'erreurs (vide = valide). Vocabulaire fermé de champs, opérateurs
  et actions ; aucune expression régulière ; envoi, transfert et suppression refusés.
- `simuler(regles, messages, maintenant)` : fonction pure, rend le plan (opérations avec état avant /
  après) et son empreinte sha256. Aucune écriture, aucun effet.

Le texte d'un message n'est jamais interprété : il n'est que comparé (casefold) aux valeurs de la
règle. Un mail qui « demande » quelque chose ne change rien au plan (test `test_injection.py`).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from datetime import datetime

FORMAT = 1
CHAMPS_TEXTE = {'expediteur', 'expediteur_domaine', 'objet', 'corps', 'liste_id', 'boite', 'dossier'}
CHAMPS_LISTE = {'destinataire': 'destinataires', 'nom_piece_jointe': 'noms_pieces_jointes', 'etiquette': 'etiquettes'}
CHAMPS_BOOL = {'a_piece_jointe', 'lu', 'drapeau'}
CHAMPS_NOMBRE = {'age_jours', 'taille_ko'}
NON_RELEVES = {'taille_ko'}     # refusé à la validation ; une règle d'avant qui le cite est dite sans effet


def champs_non_releves(c):
    if isinstance(c, dict):
        champ = c.get('champ')
        return ({champ} if isinstance(champ, str) and champ in NON_RELEVES else set()) | set().union(*(champs_non_releves(x) for x in c.values()))
    if isinstance(c, list):
        return set().union(*(champs_non_releves(x) for x in c))
    return set()
OPS_TEXTE = {'egal', 'contient', 'commence_par', 'finit_par', 'dans'}
OPS_BOOL = {'vrai', 'faux'}
OPS_NOMBRE = {'plus_de', 'moins_de'}
# action -> (paramètres exigés avec leur longueur max)
ACTIONS = {
    'etiqueter': {'etiquette': 60}, 'retirer_etiquette': {'etiquette': 60},
    'deplacer': {'dossier': 100}, 'suggerer_suppression': {}, 'archiver': {}, 'marquer_lu': {}, 'marquer_non_lu': {},
    'drapeau': {}, 'retirer_drapeau': {}, 'preparer_brouillon': {'modele': 5000},
}
INTERDITES = {'envoyer', 'repondre', 'transferer', 'supprimer', 'corbeille'}
# `deplacer` ne vise jamais la corbeille ni les indésirables. Ici, le repli par le nom (dernière
# partie, coupée sur / et ., casse ignorée) ; le service ajoute le rôle connu en base, le connecteur IMAP le rôle lu.
NOMS_DOSSIERS_INTERDITS = frozenset(unicodedata.normalize('NFC', _n).casefold() for _n in {
    'junk-e-mail', 'gelöschte elemente',
    'trash', 'corbeille', 'bin', 'deleted', 'deleted items', 'deleted messages', 'éléments supprimés',
    'elements supprimes', 'messages supprimés', 'papierkorb', 'papelera', 'cestino',
    'spam', 'junk', 'junk e-mail', 'junk email', 'junk mail', 'bulk mail', 'indésirables', 'indesirables',
    'courrier indésirable', 'courrier indesirable', 'pourriel', 'pourriels', 'courrier pourriel'})
ROLES_INTERDITS = ('corbeille', 'indesirables')
# Luz Mail ne supprime jamais ; `suggerer_suppression` range le message dans ce dossier (créé au
# premier usage, au clic), l'utilisateur supprime lui-même depuis sa messagerie. ASCII imprimable : UTF-7 modifié
# identique (RFC 3501 § 5.1.3). Jamais une corbeille (contrat `connecteur-boite.md`).
# Le nom suit la langue de l'interface au moment où le dossier est créé ; un dossier existant n'est jamais renommé.
DOSSIER_SUGGESTIONS = 'Suggestions de suppression'
DOSSIER_SUGGESTIONS_EN = 'Deletion suggestions'
DOSSIERS_SUGGESTIONS = (DOSSIER_SUGGESTIONS, DOSSIER_SUGGESTIONS_EN)
NOM_SUGGESTIONS_PAR_LANGUE = {'fr': DOSSIER_SUGGESTIONS, 'en': DOSSIER_SUGGESTIONS_EN}


def est_dossier_suggestions(nom):
    return isinstance(nom, str) and nom in DOSSIERS_SUGGESTIONS


def nom_suggestions(cx, boite):
    """Nom du dossier des suggestions pour `boite` : celui que Luz Mail a déjà utilisé, sinon celui qui existe
    (le français d'abord), sinon celui de la langue réglée."""
    try:
        trace = cx.execute('SELECT nom FROM dossier_suggestions WHERE boite_id = ?', (boite,)).fetchone()
    except Exception:
        trace = cx.execute('SELECT NULL FROM dossier_suggestions WHERE boite_id = ?', (boite,)).fetchone()
    if trace is not None:
        return trace[0] if est_dossier_suggestions(trace[0]) else DOSSIER_SUGGESTIONS
    for table in ('dossier', 'message'):
        colonne = 'nom' if table == 'dossier' else 'dossier'
        presents = {l[0] for l in cx.execute('SELECT DISTINCT %s FROM %s WHERE boite_id = ? AND %s IN (?, ?)'
                                             % (colonne, table, colonne), (boite,) + DOSSIERS_SUGGESTIONS)}
        for nom in DOSSIERS_SUGGESTIONS:
            if nom in presents:
                return nom
    langue = cx.execute("SELECT valeur FROM reglage WHERE cle = 'langue'").fetchone()
    return NOM_SUGGESTIONS_PAR_LANGUE.get(langue[0] if langue else 'fr', DOSSIER_SUGGESTIONS)


def operation_en_base(action, parametres, nom_suggestions=DOSSIER_SUGGESTIONS):
    """Forme enregistrée d'une action (table `operation`, dont le CHECK ne se migre pas) : `suggerer_suppression`
    devient `deplacer` vers le dossier des suggestions ; le service la rend au connecteur sous son nom (création permise)."""
    if action == 'suggerer_suppression':
        return 'deplacer', {'dossier': nom_suggestions}
    return action, dict(parametres)


def dossier_interdit(nom):
    """Vrai si `nom` porte un nom usuel de corbeille ou d'indésirables (repli par le nom)."""
    if not isinstance(nom, str):
        return False
    n = unicodedata.normalize('NFC', nom).strip().casefold()
    if n in NOMS_DOSSIERS_INTERDITS:
        return True
    # NFC + casefold ; un sous-dossier d'une corbeille ou des indésirables est refusé aussi
    return any(p.strip() in NOMS_DOSSIERS_INTERDITS for p in re.split(r'[/.]', n))


def dossiers_cibles(definition):
    """Dossiers visés par les actions `deplacer` d'une définition (pour le contrôle par rôle du service)."""
    alors = definition.get('alors') if isinstance(definition, dict) else None
    return [a['dossier'] for a in (alors if isinstance(alors, list) else [])
            if isinstance(a, dict) and a.get('action') == 'deplacer' and isinstance(a.get('dossier'), str)]
PROFONDEUR_MAX, FEUILLES_MAX, ACTIONS_MAX, DANS_MAX, VALEUR_MAX = 4, 20, 8, 50, 200


def _err(code, chemin, detail):
    return {'code': code, 'chemin': chemin, 'detail': detail}


def _texte_ok(v, maxi=VALEUR_MAX):
    return isinstance(v, str) and 0 < len(v) <= maxi


def _valider_condition(c, chemin, profondeur, compte, erreurs):
    if profondeur > PROFONDEUR_MAX:
        erreurs.append(_err('trop_profond', chemin, 'Imbrication de plus de %d niveaux' % PROFONDEUR_MAX))
        return
    if not isinstance(c, dict):
        erreurs.append(_err('condition_invalide', chemin, 'Objet attendu'))
        return
    if set(c) in ({'tout'}, {'un_de'}):
        cle = next(iter(c))
        if not isinstance(c[cle], list) or not c[cle]:
            erreurs.append(_err('condition_invalide', chemin + '.' + cle, 'Liste non vide attendue'))
            return
        for i, sous in enumerate(c[cle]):
            _valider_condition(sous, '%s.%s[%d]' % (chemin, cle, i), profondeur + 1, compte, erreurs)
        return
    if set(c) == {'non'}:
        _valider_condition(c['non'], chemin + '.non', profondeur + 1, compte, erreurs)
        return
    compte[0] += 1
    if compte[0] > FEUILLES_MAX:
        erreurs.append(_err('trop_de_conditions', chemin, 'Plus de %d conditions' % FEUILLES_MAX))
        return
    champ, op = c.get('champ'), c.get('op')
    cles_permises = {'champ', 'op'} if op in OPS_BOOL else {'champ', 'op', 'valeur'}
    if set(c) != cles_permises:
        erreurs.append(_err('cles_invalides', chemin, 'Clés attendues : %s' % ', '.join(sorted(cles_permises))))
        return
    if champ in CHAMPS_TEXTE or champ in CHAMPS_LISTE:
        if op not in OPS_TEXTE:
            erreurs.append(_err('operateur_invalide', chemin, 'Opérateur non permis pour ce champ'))
        elif op == 'dans':
            v = c['valeur']
            if not isinstance(v, list) or not 1 <= len(v) <= DANS_MAX or not all(_texte_ok(x) for x in v):
                erreurs.append(_err('valeur_invalide', chemin, 'Liste de 1 à %d textes attendue' % DANS_MAX))
        elif not _texte_ok(c['valeur']):
            erreurs.append(_err('valeur_invalide', chemin, 'Texte de 1 à %d caractères attendu' % VALEUR_MAX))
    elif champ in CHAMPS_BOOL:
        if op not in OPS_BOOL:
            erreurs.append(_err('operateur_invalide', chemin, 'Opérateur non permis pour ce champ'))
    elif champ in NON_RELEVES:
        erreurs.append(_err('champ_non_releve', chemin, 'Taille non relevée : cette condition ne correspondrait à aucun message'))
    elif champ in CHAMPS_NOMBRE:
        v = c.get('valeur')
        if op not in OPS_NOMBRE:
            erreurs.append(_err('operateur_invalide', chemin, 'Opérateur non permis pour ce champ'))
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            erreurs.append(_err('valeur_invalide', chemin, 'Nombre positif attendu'))
    else:
        erreurs.append(_err('champ_inconnu', chemin, 'Champ hors vocabulaire'))


def valider(definition):
    """Rend la liste des erreurs ; vide = règle valide."""
    erreurs = []
    if not isinstance(definition, dict):
        return [_err('regle_invalide', '', 'Objet attendu')]
    inconnues = set(definition) - {'format', 'nom', 'si', 'alors', 'arreter'}
    if inconnues:
        erreurs.append(_err('cles_invalides', '', 'Clés inconnues : %s' % ', '.join(sorted(map(str, inconnues)))))
    if definition.get('format') != FORMAT or isinstance(definition.get('format'), bool):
        erreurs.append(_err('format_invalide', 'format', 'format = 1 attendu'))
    if not _texte_ok(definition.get('nom'), 80):
        erreurs.append(_err('nom_invalide', 'nom', 'Nom de 1 à 80 caractères attendu'))
    if 'arreter' in definition and not isinstance(definition['arreter'], bool):
        erreurs.append(_err('arreter_invalide', 'arreter', 'Booléen attendu'))
    if 'si' not in definition:
        erreurs.append(_err('condition_absente', 'si', 'Condition attendue'))
    else:
        _valider_condition(definition['si'], 'si', 1, [0], erreurs)
    alors = definition.get('alors')
    if not isinstance(alors, list) or not 1 <= len(alors) <= ACTIONS_MAX:
        erreurs.append(_err('actions_invalides', 'alors', 'Liste de 1 à %d actions attendue' % ACTIONS_MAX))
        return erreurs
    for i, a in enumerate(alors):
        chemin = 'alors[%d]' % i
        nom = a.get('action') if isinstance(a, dict) else None
        if nom in INTERDITES:
            erreurs.append(_err('action_interdite', chemin, 'Envoi, transfert et suppression : clic seulement'))
            continue
        if nom not in ACTIONS:
            erreurs.append(_err('action_inconnue', chemin, 'Action hors vocabulaire'))
            continue
        params = ACTIONS[nom]
        if set(a) != {'action'} | set(params):
            erreurs.append(_err('parametres_invalides', chemin, 'Paramètres attendus : %s' % (', '.join(sorted(params)) or 'aucun')))
            continue
        for p, maxi in params.items():
            if not _texte_ok(a[p], maxi):
                erreurs.append(_err('parametres_invalides', chemin + '.' + p, 'Texte de 1 à %d caractères' % maxi))
            elif nom == 'deplacer' and dossier_interdit(a[p]):
                erreurs.append(_err('dossier_interdit', chemin + '.' + p,
                                    'Corbeille et indésirables : clic seulement, jamais par une règle'))
    return erreurs


def _plie(v):
    return v.casefold() if isinstance(v, str) else ''


def _compare_texte(op, valeur_msg, valeur):
    m = _plie(valeur_msg)
    if op == 'dans':
        return m in {_plie(x) for x in valeur}
    v = _plie(valeur)
    return {'egal': m == v, 'contient': v in m, 'commence_par': m.startswith(v), 'finit_par': m.endswith(v)}[op]


def _age_jours(vue, maintenant):
    try:
        d = datetime.fromisoformat(vue.get('date_envoi') or '')
    except ValueError:
        return None
    if d.tzinfo is None or maintenant is None:
        return None
    return (maintenant - d).total_seconds() / 86400.0


def evaluer(c, vue, maintenant=None):
    if 'tout' in c:
        return all(evaluer(s, vue, maintenant) for s in c['tout'])
    if 'un_de' in c:
        return any(evaluer(s, vue, maintenant) for s in c['un_de'])
    if 'non' in c:
        return not evaluer(c['non'], vue, maintenant)
    champ, op = c['champ'], c['op']
    if champ in CHAMPS_TEXTE:
        return _compare_texte(op, vue.get('corps' if champ == 'corps' else champ), c.get('valeur'))
    if champ in CHAMPS_LISTE:
        return any(_compare_texte(op, x, c['valeur']) for x in vue.get(CHAMPS_LISTE[champ], ()))
    if champ in CHAMPS_BOOL:
        return bool(vue.get(champ)) is (op == 'vrai')
    n = _age_jours(vue, maintenant) if champ == 'age_jours' else vue.get('taille_ko')
    if n is None:
        return False
    return n > c['valeur'] if op == 'plus_de' else n < c['valeur']


def _etat(vue):
    return {'lu': bool(vue.get('lu')), 'drapeau': bool(vue.get('drapeau')), 'archive': bool(vue.get('archive')),
            'dossier': vue.get('dossier'), 'etiquettes': sorted(set(vue.get('etiquettes', ()))),
            'brouillon_prepare': bool(vue.get('brouillon_prepare'))}


def _effet(etat, action, nom_suggestions=DOSSIER_SUGGESTIONS):
    e = copy.deepcopy(etat)
    nom = action['action']
    if nom == 'etiqueter':
        e['etiquettes'] = sorted(set(e['etiquettes']) | {action['etiquette']})
    elif nom == 'retirer_etiquette':
        e['etiquettes'] = sorted(set(e['etiquettes']) - {action['etiquette']})
    elif nom == 'deplacer':
        e['dossier'] = action['dossier']
    elif nom == 'suggerer_suppression':
        e['dossier'] = nom_suggestions
    elif nom == 'archiver':
        e['archive'] = True
    elif nom in ('marquer_lu', 'marquer_non_lu'):
        e['lu'] = nom == 'marquer_lu'
    elif nom in ('drapeau', 'retirer_drapeau'):
        e['drapeau'] = nom == 'drapeau'
    elif nom == 'preparer_brouillon':
        e['brouillon_prepare'] = True
    return e


def empreinte(operations):
    canon = json.dumps(operations, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(canon.encode('utf-8')).hexdigest()


def simuler(regles, messages, maintenant=None, noms_suggestions=None):
    """`regles` = [{"id": ..., "definition": {...}}] dans l'ordre ; `messages` = vues (dict) ;
    `noms_suggestions` = {boîte: nom du dossier des suggestions}.
    Lève ValueError si une règle est invalide. Ne modifie ni `regles` ni `messages`."""
    for r in regles:
        if valider(r['definition']):
            raise ValueError('regle_invalide:%s' % r['id'])
    operations = []
    touches = set()
    for vue_orig in messages:
        vue = copy.deepcopy(vue_orig)
        for r in regles:
            d = r['definition']
            if not evaluer(d['si'], vue, maintenant):
                continue
            for action in d['alors']:
                avant = _etat(vue)
                suggestions = (noms_suggestions or {}).get(vue.get('boite'), DOSSIER_SUGGESTIONS)
                apres = _effet(avant, action, suggestions)
                if apres == avant:
                    continue
                vue.update(apres)
                nom, parametres = operation_en_base(action['action'], {k: v for k, v in action.items() if k != 'action'},
                                                    suggestions)
                operations.append({'rang': len(operations) + 1, 'message_id': vue['id'], 'regle': r['id'],
                                   'action': nom, 'parametres': parametres,
                                   'etat_avant': avant, 'etat_apres': apres})
                touches.add(vue['id'])
            if d.get('arreter'):
                break
    return {'operations': operations, 'empreinte': empreinte(operations), 'messages_touches': len(touches)}
