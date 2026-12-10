# SPDX-License-Identifier: MIT
"""Brouillons et envoi sur clic (contrat `contrats/http-routes.md`).

Brouillons : écrits, modifiés, abandonnés par l'utilisateur (jamais supprimés) ; ceux d'une règle ou de l'assistant
gardent leur auteur. Envoi : éteint par défaut (réglage `envoi`), puis aperçu exact, jeton d'action à usage unique lié
à l'empreinte du brouillon, adresse du premier destinataire retapée, enfin SMTP (TLS vérifié, mot de passe du coffre).
Ce module n'importe aucun client réseau : l'envoi passe par `mail/connecteurs/envoi_smtp.py`, chargé au moment du clic.
Le journal ne reçoit jamais l'objet, le texte, un mot de passe ni un jeton."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid, parseaddr

from socle import stockage
from socle.http_local import ErreurHTTP

RE_ADRESSE = re.compile(r'[^@\s<>",;()\[\]\\]{1,64}@[A-Za-z0-9.\-]{1,190}')
_INTERDITS = ('\r', '\n', '\0')
DESTINATAIRES_MAX = 20
OBJET_MAX = 300
TEXTE_MAX = 100000
CITATION_LIGNES = 200
STATUTS = ('brouillon', 'envoye', 'abandonne')
CHAMPS_NEUF = ('boite', 'destinataires', 'objet', 'texte')
COLONNES = 'id, boite_id, en_reponse_a, destinataires, objet, texte, auteur, statut, cree_le'
LUES = COLONNES + ', a_verifier'
A_VERIFIER = 'Le message est peut-être parti : regardez vos messages envoyés avant de réessayer.'


def adresse_seule(texte):
    """`Nom <a@b>` -> `a@b` (le reste n'est jamais une adresse d'envoi)."""
    return parseaddr(texte or '')[1] or (texte or '')


def adresse_sure(texte):
    """L'adresse d'un en-tête `From` seulement si elle passe la validation d'une adresse saisie
    (une seule adresse, ni liste, ni saut de ligne, ni forme brute) ; sinon None. Jamais le texte brut en repli."""
    if not isinstance(texte, str) or any(c in texte for c in _INTERDITS) or len(texte) > 1000:
        return None
    a = parseaddr(texte)[1]
    return a if a and RE_ADRESSE.fullmatch(a) and not any(c in a for c in _INTERDITS) else None


def _sha(texte):
    return hashlib.sha256(texte.encode('utf-8')).hexdigest()


def empreinte_envoi(b):
    """Empreinte de ce qui part : boîte, de, destinataires, objet, texte, réponse à. Calculée sur les champs."""
    return _sha(json.dumps([b['boite'], b['de'], b['destinataires'], b['objet'], b['texte'], b['en_reponse_a']],
                           ensure_ascii=False, separators=(',', ':')))


class GestionBrouillons:
    """Mélangée à `Services` (même base, même journal, mêmes jetons)."""

    # ---- lecture ----
    def _adresse_boite(self, ident):
        l = self.cx.execute('SELECT adresse, active FROM boite WHERE id = ?', (ident,)).fetchone()
        return (l[0], bool(l[1])) if l else (None, False)

    def _brouillon_vue(self, l):
        b = dict(zip(('id', 'boite', 'en_reponse_a', 'destinataires', 'objet', 'texte', 'auteur', 'statut', 'cree_le',
                      'a_verifier'), l))
        b['a_verifier'] = bool(b['a_verifier'])
        b['destinataires'] = json.loads(b['destinataires'])
        b['de'] = self._adresse_boite(b['boite'])[0]
        attendus = None
        if b['auteur'] in ('ia', 'regle') and b['en_reponse_a']:
            m = self.cx.execute('SELECT expediteur FROM message WHERE id = ?', (b['en_reponse_a'],)).fetchone()
            a = adresse_sure(m[0]) if m else None
            attendus = [a] if a else []
        b['destinataires_attendus'] = attendus
        b['destinataire_change'] = attendus is not None and [d.lower() for d in b['destinataires']] != \
            [a.lower() for a in attendus]
        return b

    def _brouillon(self, ident):
        l = self.cx.execute('SELECT ' + LUES + ' FROM brouillon WHERE id = ?', (ident,)).fetchone()
        if l is None:
            raise ErreurHTTP(404, 'brouillon_inconnu', 'Brouillon inconnu')
        return self._brouillon_vue(l)

    def _envoi_reglage(self):
        l = self.cx.execute("SELECT valeur FROM reglage WHERE cle = 'envoi'").fetchone()
        return 'active' if l and l[0] == 'active' else 'desactive'

    def brouillons(self, parametres):
        statut = parametres.get('statut', 'brouillon')
        if statut not in STATUTS + ('tous',):
            raise ErreurHTTP(422, 'statut_invalide', 'statut : brouillon, envoye, abandonne, tous')
        where, args = ('', ()) if statut == 'tous' else (' WHERE statut = ?', (statut,))
        lignes = self.cx.execute('SELECT ' + LUES + ' FROM brouillon' + where +
                                 ' ORDER BY cree_le DESC, rowid DESC LIMIT 100', args).fetchall()
        return {'brouillons': [self._brouillon_vue(l) for l in lignes], 'envoi': self._envoi_reglage()}

    def brouillon(self, parametres, id=None):
        return {'brouillon': self._brouillon(id)}

    # ---- validation ----
    def _valider(self, v):
        fautifs = []
        adresse, active = self._adresse_boite(v.get('boite')) if isinstance(v.get('boite'), str) else (None, False)
        if adresse is None or not active:
            fautifs.append('boite')
        d = v.get('destinataires')
        if not isinstance(d, list) or len(d) > DESTINATAIRES_MAX or not all(
                isinstance(x, str) and RE_ADRESSE.fullmatch(x) and not any(c in x for c in _INTERDITS) for x in d) \
                or len({x.lower() for x in d}) != len(d):
            fautifs.append('destinataires')
        o = v.get('objet')
        if not isinstance(o, str) or len(o) > OBJET_MAX or any(c in o for c in _INTERDITS):
            fautifs.append('objet')
        t = v.get('texte')
        if not isinstance(t, str) or len(t) > TEXTE_MAX or '\0' in t:
            fautifs.append('texte')
        if fautifs:
            raise ErreurHTTP(422, 'brouillon_invalide', 'À corriger : ' + ', '.join(fautifs))

    def _brouillon_de_reponse(self, vue, texte):
        """Champs d'un brouillon de réponse créé par une règle ou l'assistant : destinataire = l'expéditeur
        seulement si son adresse est sûre (sinon aucun : l'utilisateur la saisit), objet sans saut de ligne."""
        objet = ''.join(c for c in (vue.get('objet') or '') if c not in _INTERDITS)
        objet = (objet if objet.lower().startswith('re:') else 'Re: ' + objet)[:OBJET_MAX]
        dest = adresse_sure(vue.get('expediteur'))
        return {'boite': vue['boite'], 'destinataires': [dest] if dest else [], 'objet': objet,
                'texte': (texte if isinstance(texte, str) else '').replace('\0', '')[:TEXTE_MAX]}

    def _revalider(self, b):
        """Un brouillon est revalidé au moment de l'envoi, comme s'il venait d'être saisi."""
        self._valider({c: b[c] for c in CHAMPS_NEUF})

    @staticmethod
    def _champs(parametres, permis):
        inconnues = set(parametres) - set(permis)
        if inconnues:
            raise ErreurHTTP(422, 'champ_inconnu', 'Champ inconnu (%d)' % len(inconnues))   # jamais le nom reçu

    def _inserer(self, v, en_reponse_a, auteur='utilisateur'):
        bid = 'b-' + uuid.uuid4().hex[:16]
        with stockage.transaction(self.cx):
            self.cx.execute('INSERT INTO brouillon (' + COLONNES + ') VALUES (?,?,?,?,?,?,?,?,?)',
                            (bid, v['boite'], en_reponse_a, json.dumps(v['destinataires']), v['objet'], v['texte'],
                             auteur, 'brouillon', self._t()))
            self._noter('brouillon_cree', brouillon=bid, boite=v['boite'], destinataires=len(v['destinataires']))
        return {'brouillon': self._brouillon(bid)}

    # ---- écriture ----
    def brouillon_creer(self, parametres):
        self._champs(parametres, CHAMPS_NEUF)
        v = {'boite': parametres.get('boite'), 'destinataires': parametres.get('destinataires', []),
             'objet': parametres.get('objet', ''), 'texte': parametres.get('texte', '')}
        self._valider(v)
        return self._inserer(v, None)

    def brouillon_repondre(self, parametres):
        self._champs(parametres, ('message',))
        m = self._vue(parametres.get('message')) if isinstance(parametres.get('message'), str) else None
        if m is None:
            raise ErreurHTTP(404, 'message_inconnu', 'Message inconnu')
        objet = ''.join(c for c in (m['objet'] or '') if c not in _INTERDITS)
        objet = (objet if objet.lower().startswith('re:') else 'Re: ' + objet)[:OBJET_MAX]
        lignes = (m['corps'] or '').splitlines()[:CITATION_LIGNES]
        citation = '\n'.join(['', '', 'Le %s, %s a écrit :' % (m['date_envoi'], m['expediteur'])] +
                             ['> ' + x for x in lignes])
        dest = adresse_seule(m['expediteur'])
        v = {'boite': m['boite'], 'destinataires': [dest] if RE_ADRESSE.fullmatch(dest) else [],
             'objet': objet, 'texte': citation[:TEXTE_MAX].replace('\0', '')}
        self._valider(v)
        return self._inserer(v, m['id'])

    def _ouvert(self, ident):
        b = self._brouillon(ident)
        if b['statut'] != 'brouillon':
            raise ErreurHTTP(409, 'brouillon_clos', 'Ce brouillon a déjà été envoyé ou abandonné')
        if b['a_verifier']:
            raise ErreurHTTP(409, 'envoi_a_verifier', A_VERIFIER)
        return b

    def _a_verifier(self, ident):
        b = self._brouillon(ident)
        if b['statut'] != 'brouillon' or not b['a_verifier']:
            raise ErreurHTTP(409, 'pas_a_verifier', 'Ce brouillon n’attend pas de vérification')
        return b

    def brouillon_marquer_parti(self, parametres, id=None):
        """Clic « Il est parti » : le brouillon est clos comme envoyé, rien ne repart."""
        self._champs(parametres, ())
        self._a_verifier(id)
        with stockage.transaction(self.cx):
            self.cx.execute("UPDATE brouillon SET statut = 'envoye', envoye_par = 'utilisateur', a_verifier = 0 "
                            "WHERE id = ? AND statut = 'brouillon' AND a_verifier = 1", (id,))
            self._noter('envoi_verifie_parti', brouillon=id)
        return {'brouillon': self._brouillon(id)}

    def brouillon_marquer_non_parti(self, parametres, id=None):
        """Clic « Il n'est pas parti » : le brouillon redevient modifiable et envoyable."""
        self._champs(parametres, ())
        self._a_verifier(id)
        with stockage.transaction(self.cx):
            self.cx.execute("UPDATE brouillon SET a_verifier = 0 WHERE id = ? AND statut = 'brouillon'", (id,))
            self._noter('envoi_verifie_non_parti', brouillon=id)
        return {'brouillon': self._brouillon(id)}

    def brouillon_modifier(self, parametres, id=None):
        self._champs(parametres, CHAMPS_NEUF)
        if not parametres:
            raise ErreurHTTP(422, 'rien_a_modifier', 'Aucun champ reçu')
        b = self._ouvert(id)
        v = {c: parametres.get(c, b[c]) for c in CHAMPS_NEUF}
        self._valider(v)
        with stockage.transaction(self.cx):
            self.cx.execute('UPDATE brouillon SET boite_id = ?, destinataires = ?, objet = ?, texte = ? WHERE id = ?',
                            (v['boite'], json.dumps(v['destinataires']), v['objet'], v['texte'], id))
            nouveau = self._brouillon(id)
            self._noter('brouillon_modifie', brouillon=id, empreinte=empreinte_envoi(nouveau))
        return {'brouillon': nouveau}

    def brouillon_abandonner(self, parametres, id=None):
        self._champs(parametres, ())
        self._ouvert(id)
        with stockage.transaction(self.cx):
            self.cx.execute("UPDATE brouillon SET statut = 'abandonne' WHERE id = ? AND statut = 'brouillon'", (id,))
            self._noter('brouillon_abandonne', brouillon=id)
        return {'brouillon': self._brouillon(id)}

    # ---- envoi ----
    def _exiger_envoi(self):
        if self._envoi_reglage() != 'active':
            raise ErreurHTTP(403, 'envoi_desactive', 'L’envoi depuis Luz Mail est désactivé (Réglages)')

    def _smtp(self, b):
        connecteur = self.connecteurs.get(b['boite'])
        if connecteur is None or getattr(connecteur, 'protocole', '') != 'imap':
            raise ErreurHTTP(409, 'envoi_indisponible', 'Cette boîte ne peut pas envoyer (démonstration ou retirée)')
        l = self.cx.execute('SELECT hote_smtp, port_smtp FROM boite WHERE id = ?', (b['boite'],)).fetchone()
        if not l or not l[0] or not l[1]:
            raise ErreurHTTP(409, 'smtp_non_regle', 'Serveur d’envoi (SMTP) non réglé pour cette boîte')
        return connecteur, l[0], int(l[1])

    def _construire(self, b):
        """Message texte brut, UTF-8 ; en-têtes tirés des champs validés (aucun CR/LF possible)."""
        m = EmailMessage(policy=policy.SMTP)
        m['From'] = b['de']
        m['To'] = ', '.join(b['destinataires'])
        m['Subject'] = b['objet']
        m['Date'] = format_datetime(self.horloge())
        m['Message-ID'] = make_msgid(domain=b['de'].rsplit('@', 1)[-1])
        if b['en_reponse_a']:
            v = self._vue(b['en_reponse_a'])
            mid = v and v.get('_message_id')
            if mid and not any(c in mid for c in _INTERDITS) and len(mid) <= 300:
                m['In-Reply-To'] = mid
                m['References'] = mid
        m.set_content(b['texte'])
        return m.as_bytes()

    def envoi_apercu(self, parametres):
        self._champs(parametres, ('brouillon', 'destinataires_vus'))
        self._exiger_envoi()
        b = self._ouvert(parametres.get('brouillon') if isinstance(parametres.get('brouillon'), str) else '')
        if not b['destinataires']:
            raise ErreurHTTP(422, 'brouillon_invalide', 'À corriger : destinataires')
        self._revalider(b)
        self._smtp(b)
        if b['destinataire_change'] and parametres.get('destinataires_vus') is not True:
            raise ErreurHTTP(409, 'destinataire_change', 'Les destinataires ne sont plus l’expéditeur du message '
                             'd’origine : vérifiez-les et confirmez les avoir vus')
        empreinte = empreinte_envoi(b)
        taille = len(self._construire(b))
        with stockage.transaction(self.cx):
            jeton, expire = self._emettre_jeton('envoyer', _lien_envoi(b['id'], empreinte))
            self._noter('envoi_apercu', brouillon=b['id'], boite=b['boite'], empreinte=empreinte, taille=taille,
                        destinataires=len(b['destinataires']))
        return {'brouillon': b['id'], 'de': b['de'], 'destinataires': b['destinataires'], 'objet': b['objet'],
                'texte': b['texte'], 'taille': taille, 'empreinte': empreinte, 'jeton': jeton, 'expire_le': expire,
                'destinataire_change': b['destinataire_change'], 'destinataires_attendus': b['destinataires_attendus']}

    def _refus(self, bid, motif, code, statut, detail):
        self._noter('envoi_refuse', brouillon=bid, motif=motif)
        raise ErreurHTTP(statut, code, detail)

    def envoi_executer(self, parametres, id=None):
        self._champs(parametres, ('jeton', 'empreinte', 'adresse_retapee'))
        self._exiger_envoi()
        b = self._ouvert(id)
        empreinte = parametres.get('empreinte')
        if not isinstance(empreinte, str) or len(empreinte) != 64:
            raise ErreurHTTP(403, 'jeton_refuse', 'Empreinte absente ou mal formée')
        self._consommer_jeton(parametres.get('jeton'), 'envoyer', _lien_envoi(id, empreinte))
        if empreinte_envoi(b) != empreinte:
            self._refus(id, 'brouillon_modifie', 'brouillon_modifie', 409,
                        'Le brouillon a changé depuis l’aperçu : refaites l’aperçu')
        retapee = parametres.get('adresse_retapee')
        if not isinstance(retapee, str) or retapee.strip().lower() != b['destinataires'][0].lower():
            self._refus(id, 'confirmation_fausse', 'confirmation_fausse', 422,
                        'L’adresse retapée ne correspond pas au premier destinataire : rien n’est parti')
        self._revalider(b)                                  # destinataires revérifiés juste avant l'envoi
        connecteur, hote, port = self._smtp(b)
        octets = self._construire(b)
        from mail.connecteurs import envoi_smtp            # chargé au clic seulement (seul module SMTP)
        from mail.connecteurs import imap_smtp             # identifiant d'envoi selon le fournisseur
        r = connecteur.reglage
        with stockage.transaction(self.cx):         # écrit AVANT l'appel : un arrêt au milieu laisse « à vérifier »
            self.cx.execute('UPDATE brouillon SET a_verifier = 1 WHERE id = ?', (id,))
            self._noter('envoi_commence', brouillon=id)
        try:
            envoi_smtp.envoyer(hote, port, getattr(r, 'fichier_ca', None), imap_smtp.identifiant_envoi(r, b['de']),
                               self._contexte(b['boite']).secret, b['de'], list(b['destinataires']), octets,
                               delai_s=getattr(r, 'delai_s', 30))
        except envoi_smtp.EnvoiPartiel as e:
            return self._envoi_partiel(connecteur, b, id, octets, e.refuses)
        except envoi_smtp.EnvoiIncertain:
            self._noter('envoi_a_verifier', brouillon=id)
            raise ErreurHTTP(502, 'envoi_a_verifier', A_VERIFIER) from None
        except envoi_smtp.ErreurEnvoi as e:
            with stockage.transaction(self.cx):
                self.cx.execute('UPDATE brouillon SET a_verifier = 0 WHERE id = ?', (id,))
            self._noter('envoi_echec', brouillon=id, motif=e.motif)
            raise ErreurHTTP(502, 'envoi_echoue', 'Le serveur d’envoi a refusé ou n’a pas répondu (%s) : rien '
                             'n’est marqué envoyé' % e.motif) from None
        with stockage.transaction(self.cx):
            self.cx.execute("UPDATE brouillon SET statut = 'envoye', envoye_par = 'utilisateur', a_verifier = 0 "
                            "WHERE id = ?", (id,))
            self._noter('envoi_fait', brouillon=id, boite=b['boite'], destinataires=list(b['destinataires']),
                        empreinte=empreinte, taille=len(octets))
        rendu = {'envoye': True, 'brouillon': id, 'destinataires': b['destinataires']}
        rendu.update(self._copier_envoye(connecteur, b, id, octets))   # Après le statut : son échec ne le change pas
        return rendu

    def _envoi_partiel(self, connecteur, b, bid, octets, refuses):
        """Le serveur a accepté une partie des destinataires : le message est parti vers eux. Le
        brouillon est clos (`envoye`) pour qu'un nouveau clic ne le renvoie pas en double ; 502 dit le refus partiel."""
        n = len(refuses) if isinstance(refuses, (list, tuple, set, dict)) else 0
        refusees = {str(a).lower() for a in refuses} if n else set()
        noms = [a for a in b['destinataires'] if a.lower() in refusees]
        with stockage.transaction(self.cx):
            self.cx.execute("UPDATE brouillon SET statut = 'envoye', envoye_par = 'utilisateur', a_verifier = 0 "
                            "WHERE id = ?", (bid,))
            self._noter('envoi_partiel', brouillon=bid, boite=b['boite'], destinataires=len(b['destinataires']),
                        refuses=n)
        self._copier_envoye(connecteur, b, bid, octets)
        raise ErreurHTTP(502, 'envoye_en_partie', 'Envoyé, mais le serveur a refusé %d adresse(s) sur %d%s : le brouillon '
                         'est clos, rien ne repartira ; écrivez un nouveau message aux adresses refusées'
                         % (n, len(b['destinataires']), (' (' + ', '.join(noms) + ')') if noms else ''))

    def _copier_envoye(self, connecteur, b, bid, octets):
        """Copie IMAP `APPEND` dans « Envoyés » ; tout échec est rendu et journalisé, jamais relancé (l'envoi est fait)."""
        from mail.gestion_boites import motif_de      # même liste fermée de motifs que l'écran Boîtes
        from mail.connecteur import ActionRefusee
        try:
            r = connecteur.copier_envoye(octets, self._contexte(b['boite']))
        except ActionRefusee:
            motif = 'dossier_envoyes_absent'
        except Exception as exc:  # noqa: BLE001 — seul le motif (liste fermée) sort
            motif = motif_de(exc)
        else:
            dossier = r.get('dossier') if isinstance(r, dict) else None
            with stockage.transaction(self.cx):
                self._noter('envoi_copie_faite', brouillon=bid, boite=b['boite'], dossier=dossier)
            return {'copie_envoyes': 'faite', 'copie_dossier': dossier}
        with stockage.transaction(self.cx):
            self._noter('envoi_copie_echec', brouillon=bid, boite=b['boite'], motif=motif)
        return {'copie_envoyes': 'non_faite', 'copie_motif': motif}


def _lien_envoi(bid, empreinte):
    return _sha('%s|%s|%s' % ('envoyer', bid, empreinte))
