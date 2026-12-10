# SPDX-License-Identifier: MIT
"""Lecture sûre d'un message, avec la bibliothèque standard seule (`email`, `html.parser`).

Ce que fait ce module, et seulement cela :
- décode les en-têtes (objet, expéditeur, destinataires, date, Message-ID, List-Id, List-Unsubscribe) ;
- rend un texte réduit : `text/plain` préféré ; à défaut, le HTML réduit en texte par un analyseur qui ne charge
  Rien (aucune image, aucun lien suivi, aucun script : `script`, `style`, `head` sont jetés), les liens sont montrés
  avec leur domaine réel ;
- liste les pièces jointes (nom, type, taille) sans les ouvrir ni les interpréter ;
- borne tout : taille des octets lus, nombre de parties, profondeur, taille du HTML, taille du texte rendu.

Un message malformé ne lève jamais : `analyser()` rend toujours un dictionnaire complet (au pire, des champs vides,
une adresse de remplacement en `.invalid` (RFC 2606) et un texte qui dit que l'analyse a échoué).
Le contenu d'un message est une donnée : rien ici ne l'exécute ni ne l'interprète.
"""
from __future__ import annotations

import codecs
import datetime
import email
import email.policy
import email.utils
import hashlib
import html
import html.parser
import re
from urllib.parse import urlsplit

from mail.connecteur import MessageBrut, TEXTE_MAX, _RE_ADRESSE

OCTETS_MAX = 25 * 1024 * 1024      # au-delà, le message est coupé avant l'analyse
PARTIES_MAX = 200                  # parties MIME parcourues au plus
PROFONDEUR_MAX = 8                 # imbrication multipart au plus
HTML_MAX = 1024 * 1024             # caractères de HTML analysés au plus
PIECES_MAX = 100                   # pièces jointes listées au plus
DESTINATAIRES_MAX = 100
OBJET_MAX = 1000
ENTETE_MAX = 2000
NOM_PJ_MAX = 255
ENTETES_IDENTITE = ('From', 'Sender', 'Reply-To', 'To', 'Cc', 'Bcc', 'Subject', 'Date', 'Message-ID',
                    'In-Reply-To', 'References', 'List-Id', 'List-Unsubscribe')
EXPEDITEUR_INCONNU = 'expediteur-inconnu@adresse.invalid'
TEXTE_ILLISIBLE = '[message illisible : analyse impossible, contenu non affiché]'

# caractères de contrôle (sauf tabulation et saut de ligne) et caractères de direction (texte trompeur)
_RE_CONTROLE = re.compile('[\x00-\x08\x0b-\x1f\x7f‎‏‪-‮⁦-⁩]')
_RE_BLANCS = re.compile(r'[ \t\r\f\v]+')
_RE_LIGNES = re.compile(r'\n\s*\n(\s*\n)+')


def nettoyer(texte, maximum=None):
    """Retire les caractères de contrôle et de direction ; borne la longueur."""
    if not isinstance(texte, str):
        texte = '' if texte is None else str(texte)
    texte = _RE_CONTROLE.sub('', texte.replace('\r\n', '\n').replace('\r', '\n'))
    if maximum is not None and len(texte) > maximum:
        texte = texte[:maximum]
    return texte


def _ligne(texte, maximum):
    return nettoyer(texte, None).replace('\n', ' ').replace('\t', ' ').strip()[:maximum]


def _entete(msg, nom):
    """Valeur décodée d'un en-tête, ou '' : un en-tête malformé ne lève jamais."""
    try:
        valeur = msg.get(nom)
        if valeur is None:
            return ''
        return str(valeur)
    except Exception:  # noqa: BLE001 — en-tête illisible = vide
        try:
            for k, v in msg.raw_items():   # valeur brute, non décodée
                if k.lower() == nom.lower():
                    return str(v)
            return ''
        except Exception:  # noqa: BLE001
            return ''


def _adresses(valeurs):
    """Adresses valides au sens du contrat, en minuscules pour le domaine ; les autres sont ignorées."""
    rendu = []
    try:
        paires = email.utils.getaddresses([v for v in valeurs if v])
    except Exception:  # noqa: BLE001
        return rendu
    for _nom, adresse in paires:
        adresse = _ligne(adresse, 260)
        if '@' in adresse:
            local, _, domaine = adresse.rpartition('@')
            adresse = local + '@' + domaine.lower()
        if _RE_ADRESSE.fullmatch(adresse) and adresse not in rendu:
            rendu.append(adresse)
    return rendu


def _date_iso(valeur):
    """Date ISO 8601 avec fuseau, ou None. Une date sans fuseau est lue en UTC."""
    if not valeur:
        return None
    try:
        d = email.utils.parsedate_to_datetime(valeur)
    except Exception:  # noqa: BLE001 — TypeError (3.9) ou ValueError (3.10+) selon la version
        return None
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    try:
        return d.isoformat()
    except Exception:  # noqa: BLE001
        return None


def _charset_sur(nom):
    try:
        return codecs.lookup(nom or 'utf-8').name
    except (LookupError, TypeError, ValueError):
        return 'utf-8'


def _decoder_partie(partie, maximum):
    """Texte d'une partie text/*, décodé avec son jeu de caractères (inconnu => utf-8, erreurs remplacées)."""
    try:
        octets = partie.get_payload(decode=True)
    except Exception:  # noqa: BLE001
        octets = None
    if octets is None:
        try:
            brut = partie.get_payload()
            return brut[:maximum] if isinstance(brut, str) else ''
        except Exception:  # noqa: BLE001
            return ''
    octets = octets[:maximum * 4]
    try:
        cs = partie.get_content_charset()
    except Exception:  # noqa: BLE001
        cs = None
    return octets.decode(_charset_sur(cs), errors='replace')[:maximum]


class _HtmlVersTexte(html.parser.HTMLParser):
    """Réduit du HTML en texte. N'ouvre rien, ne suit rien : il ne fait que lire des balises."""
    _JETES = {'script', 'style', 'head', 'title', 'template', 'noscript', 'iframe', 'object', 'embed', 'svg',
              'math'}
    _BLOCS = {'p', 'div', 'br', 'tr', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'ul', 'ol', 'blockquote',
              'section', 'article', 'header', 'footer', 'hr', 'pre'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.morceaux = []
        self._jete = 0
        self._liens = []      # pile des domaines des <a> ouverts
        self.taille = 0

    def _ajouter(self, t):
        if self.taille < TEXTE_MAX * 2:
            self.morceaux.append(t)
            self.taille += len(t)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self._JETES:
            self._jete += 1
            return
        if self._jete:
            return
        if tag in self._BLOCS:
            self._ajouter('\n')
        if tag == 'a':
            href = ''
            for k, v in attrs:
                if k and k.lower() == 'href' and v:
                    href = v
            self._liens.append(_domaine_lien(href))
        elif tag == 'img':
            alt = ''
            for k, v in attrs:
                if k and k.lower() == 'alt' and v:
                    alt = v
            self._ajouter('[image non chargée%s]' % ((' : ' + _ligne(alt, 80)) if alt else ''))

    def handle_startendtag(self, tag, attrs):
        if tag.lower() in self._JETES:
            return
        self.handle_starttag(tag, attrs)
        if tag.lower() == 'a' and self._liens:
            self.handle_endtag('a')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self._JETES:
            if self._jete:
                self._jete -= 1
            return
        if self._jete:
            return
        if tag == 'a' and self._liens:
            dom = self._liens.pop()
            if dom:
                self._ajouter(' [lien : %s]' % dom)
        if tag in self._BLOCS:
            self._ajouter('\n')

    def handle_data(self, data):
        if not self._jete:
            self._ajouter(data)


def _domaine_lien(href):
    """Domaine réel d'un lien (jamais suivi). Lien sans domaine : son schéma seul (`mailto`, `javascript`…)."""
    href = (href or '').strip()
    if not href:
        return ''
    try:
        parties = urlsplit(href)
    except Exception:  # noqa: BLE001
        return 'adresse illisible'
    hote = (parties.hostname or '').lower()
    if hote:
        return hote[:190]
    schema = (parties.scheme or '').lower()
    if schema == 'mailto':
        return 'mailto'
    return (schema[:20] + ' (non suivi)') if schema else ''


def html_vers_texte(source):
    """HTML (texte) : texte réduit. Ne lève jamais ; borné à HTML_MAX caractères d'entrée."""
    if not isinstance(source, str):
        return ''
    p = _HtmlVersTexte()
    try:
        p.feed(source[:HTML_MAX])
        p.close()
    except Exception:  # noqa: BLE001 — HTML cassé : on garde ce qui a été lu
        pass
    return _compacter(''.join(p.morceaux))   # entités déjà converties (convert_charrefs=True)


def _compacter(texte):
    texte = nettoyer(texte)
    lignes = [_RE_BLANCS.sub(' ', l).strip() for l in texte.split('\n')]
    texte = '\n'.join(lignes)
    texte = _RE_LIGNES.sub('\n\n', texte).strip()
    return texte


def _nom_piece(partie):
    try:
        nom = partie.get_filename()
    except Exception:  # noqa: BLE001
        nom = None
    nom = _ligne(nom or '', NOM_PJ_MAX)
    nom = nom.replace('/', '_').replace('\\', '_')
    return nom or 'sans-nom'


def _taille_piece(partie):
    """Taille décodée, sans interpréter le contenu ; au-delà de 10 Mio encodés, estimée (base64 ≈ 3/4)."""
    try:
        brut = partie.get_payload(decode=False)
        if isinstance(brut, list):            # message/rfc822 joint : sa taille sérialisée, sans l'ouvrir
            return sum(len(p.as_bytes()) for p in brut if hasattr(p, 'as_bytes'))
        brut = brut or ''
        if len(brut) > 10 * 1024 * 1024:
            return int(len(brut) * 3 / 4)
        octets = partie.get_payload(decode=True)
        return len(octets) if octets is not None else len(brut)
    except Exception:  # noqa: BLE001
        return 0


def _type(partie):
    try:
        return _ligne(partie.get_content_type(), 100) or 'application/octet-stream'
    except Exception:  # noqa: BLE001
        return 'application/octet-stream'


def _est_piece_jointe(partie, ctype):
    try:
        dispo = (partie.get_content_disposition() or '').lower()
    except Exception:  # noqa: BLE001
        dispo = ''
    if dispo == 'attachment':
        return True
    try:
        if partie.get_filename():
            return True
    except Exception:  # noqa: BLE001
        pass
    return not (ctype.startswith('text/') or ctype.startswith('multipart/'))


def _parcourir(racine):
    """Parcours borné : rend (textes, htmls, pieces, coupe). Un message/rfc822 joint est listé, pas ouvert."""
    textes, htmls, pieces = [], [], []
    coupe = []
    pile = [(racine, 0)]
    vues = 0
    while pile:
        partie, prof = pile.pop()
        vues += 1
        if vues > PARTIES_MAX:
            coupe.append('parties')
            break
        ctype = _type(partie)
        try:
            multi = partie.is_multipart()
        except Exception:  # noqa: BLE001
            multi = False
        if multi and ctype.startswith('multipart/'):
            if prof >= PROFONDEUR_MAX:
                coupe.append('profondeur')
                continue
            try:
                enfants = list(partie.get_payload() or [])
            except Exception:  # noqa: BLE001
                enfants = []
            for enfant in reversed(enfants):
                if hasattr(enfant, 'get_content_type'):
                    pile.append((enfant, prof + 1))
            continue
        if ctype == 'message/rfc822' or (multi and not ctype.startswith('multipart/')):
            if len(pieces) < PIECES_MAX:
                nom = _nom_piece(partie)
                pieces.append((nom if nom != 'sans-nom' else 'message-joint.eml', 'message/rfc822',
                               _taille_piece(partie)))
            continue
        if _est_piece_jointe(partie, ctype):
            if len(pieces) < PIECES_MAX:
                pieces.append((_nom_piece(partie), ctype, _taille_piece(partie)))
            else:
                coupe.append('pieces')
            continue
        if ctype == 'text/html':
            htmls.append(partie)
        elif ctype.startswith('text/'):
            textes.append(partie)
    return textes, htmls, pieces, coupe


def _vide(raison):
    return {'expediteur': EXPEDITEUR_INCONNU, 'destinataires': (), 'objet': '', 'date_envoi': None,
            'message_id': None, 'liste_id': None, 'list_unsubscribe': None, 'texte': TEXTE_ILLISIBLE,
            'pieces_jointes': (), 'anomalies': (raison,)}


def analyser(octets):
    """Octets bruts d'un message : dict des champs de `MessageBrut` (sauf uid, dossier, lu, drapeau)
    + `anomalies` (tuple de mots : 'coupe_octets', 'expediteur', 'date', 'parties', 'profondeur'…).
    Ne lève jamais."""
    try:
        champs = _analyser(octets)
    except Exception:  # noqa: BLE001 — dernier filet : la relève ne tombe jamais pour un message
        champs = _vide('analyse')
    champs['empreinte_complete'] = empreinte_complete(octets)
    return champs


def _octets(octets):
    if isinstance(octets, str):
        octets = octets.encode('utf-8', errors='replace')
    return bytes(octets[:OCTETS_MAX]) if isinstance(octets, (bytes, bytearray)) else b''


def empreinte_complete(octets):
    """sha256 de tout ce que le message porte : en-têtes d'identité (valeur brute) et chaque partie décodée (type,
    nom, contenu ; fins de ligne unifiées pour le texte). L'encodage de transport et les en-têtes de trace
    (Received, DKIM…) n'y entrent pas : le même message rangé dans plusieurs dossiers garde la même empreinte."""
    octets = _octets(octets)
    h = hashlib.sha256()

    def ajouter(valeur):
        h.update(b'%d:' % len(valeur))
        h.update(valeur)
    try:
        msg = email.message_from_bytes(octets, policy=email.policy.compat32)
        for nom in ENTETES_IDENTITE:
            for v in msg.get_all(nom) or ():
                ajouter(nom.lower().encode('ascii'))
                ajouter(re.sub(r'\r?\n(?=[ \t])', '', str(v)).strip().encode('utf-8', 'surrogateescape'))
        for i, partie in enumerate(msg.walk()):
            if i >= PARTIES_MAX * 5:
                ajouter(b'coupe')
                break
            if partie.is_multipart():
                continue
            ctype = partie.get_content_type()
            contenu = partie.get_payload(decode=True) or b''
            if ctype.startswith('text/'):
                contenu = contenu.replace(b'\r\n', b'\n')
            ajouter(ctype.encode('utf-8', 'surrogateescape'))
            ajouter(str(partie.get_filename() or '').encode('utf-8', 'surrogateescape'))
            ajouter(contenu)
        return h.hexdigest()
    except Exception:  # noqa: BLE001 — message illisible : ses octets
        return hashlib.sha256(b'brut:' + octets).hexdigest()


def _analyser(octets):
    anomalies = []
    if isinstance(octets, str):
        octets = octets.encode('utf-8', errors='replace')
    if not isinstance(octets, (bytes, bytearray)):
        return _vide('type')
    if len(octets) > OCTETS_MAX:
        octets = bytes(octets[:OCTETS_MAX])
        anomalies.append('coupe_octets')
    msg = email.message_from_bytes(bytes(octets), policy=email.policy.default)
    if getattr(msg, 'defects', None):
        anomalies.append('defauts_mime')

    exp = _adresses([_entete(msg, 'From')]) or _adresses([_entete(msg, 'Sender')])
    if exp:
        expediteur = exp[0]
    else:
        expediteur = EXPEDITEUR_INCONNU
        anomalies.append('expediteur')
    dest = _adresses([_entete(msg, 'To'), _entete(msg, 'Cc')])[:DESTINATAIRES_MAX]
    brut_date = _entete(msg, 'Date')
    date_envoi = _date_iso(brut_date)
    if brut_date and date_envoi is None:
        anomalies.append('date')
    mid = _ligne(_entete(msg, 'Message-ID'), 998) or None

    textes, htmls, pieces, coupe = _parcourir(msg)
    anomalies.extend(coupe)
    if textes:
        texte = _compacter('\n\n'.join(_decoder_partie(p, TEXTE_MAX + 1) for p in textes[:5]))
    elif htmls:
        texte = html_vers_texte(_decoder_partie(htmls[0], HTML_MAX))
    else:
        texte = ''
    if len(texte) > TEXTE_MAX:
        texte = texte[:TEXTE_MAX - 40] + '\n[texte coupé]'
        anomalies.append('coupe_texte')
    return {
        'expediteur': expediteur,
        'destinataires': tuple(dest),
        'objet': _ligne(_entete(msg, 'Subject'), OBJET_MAX),
        'date_envoi': date_envoi,
        'message_id': mid,
        'liste_id': _ligne(_entete(msg, 'List-Id'), ENTETE_MAX) or None,
        'list_unsubscribe': _ligne(_entete(msg, 'List-Unsubscribe'), ENTETE_MAX) or None,
        'texte': texte,
        'pieces_jointes': tuple(pieces),
        'anomalies': tuple(anomalies),
    }


def vers_message_brut(octets, uid, dossier, lu=False, drapeau=False):
    """Octets : `MessageBrut` conforme au contrat (`verifier()` vide), quel que soit l'état du message."""
    champs = analyser(octets)
    champs.pop('anomalies', None)
    m = MessageBrut(uid=uid, dossier=dossier, lu=bool(lu), drapeau=bool(drapeau), **champs)
    if m.verifier():  # ne devrait pas arriver ; filet : on garde l'UID, jamais le message perdu
        v = _vide('contrat')
        v.pop('anomalies')
        v['empreinte_complete'] = champs['empreinte_complete']
        m = MessageBrut(uid=uid, dossier=dossier, lu=bool(lu), drapeau=bool(drapeau), **v)
    return m
