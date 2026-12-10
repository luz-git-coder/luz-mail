# SPDX-License-Identifier: MIT
"""Faux serveur IMAP MINIMAL pour les tests du bibliothèque standard seule, 127.0.0.1 seulement.

Pourquoi un vrai serveur sur une prise locale plutôt qu'un `imaplib` simulé : le connecteur passe alors par le
VRAI chemin `imaplib` + `ssl` (poignée de main TLS, vérification du certificat et du nom, STARTTLS, délais).
Le certificat est fabriqué à chaque lancement par `/usr/bin/openssl` (outil du système, rien de téléchargé), dans un
dossier temporaire, et retiré fichier par fichier à la fin.

LIMITES (dites) : sous-ensemble d'IMAP4rev1 seulement (CAPABILITY, STARTTLS, LOGIN, LIST, STATUS, SELECT, EXAMINE,
UID SEARCH/FETCH/STORE/MOVE, NOOP, LOGOUT ; EXPUNGE et CLOSE sont seulement NOTÉS) ; aucun littéral reçu du client
(mots de passe de test sans caractère spécial) ; une seule boîte d'essai ; ce n'est PAS un vrai serveur (Dovecot,
Gmail, Bridge) : la conformité à un vrai serveur reste ⚪ tant qu'aucun essai réel n'a eu lieu.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading

IDENTIFIANT = 'utilisateur-fictif'
MOT_DE_PASSE = 'MdpFictif-7Kq2-NePasJournaliser'
_RE_JETON = re.compile(r'"(?:[^"\\]|\\.)*"|\([^)]*\)|\S+')


def openssl_disponible():
    return shutil.which('openssl') is not None


def fabriquer_certificat(dossier, nom, san='IP:127.0.0.1'):
    """Certificat auto-signé de TEST (2 jours) ; rend (cert, cle). Clé jetable, jamais versionnée."""
    cert = os.path.join(dossier, nom + '.crt')
    cle = os.path.join(dossier, nom + '.key')
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', cle, '-out', cert,
                    '-days', '2', '-subj', '/CN=luz-mail-test', '-addext', 'subjectAltName=' + san],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    return cert, cle


class DossierTemporaire:
    """Dossier de test retiré fichier par fichier (aucune suppression récursive)."""

    def __init__(self):
        self.chemin = tempfile.mkdtemp(prefix='luz-mail-m2-')

    def retirer(self):
        for nom in os.listdir(self.chemin):
            os.unlink(os.path.join(self.chemin, nom))
        os.rmdir(self.chemin)


def _desguillemeter(t):
    if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
        return re.sub(r'\\(.)', r'\1', t[1:-1])
    return t


class Boite:
    def __init__(self, uidvalidity=7, attributs=(), litteral=False):
        self.uidvalidity = uidvalidity
        self.attributs = tuple(attributs)
        self.litteral = litteral          # nom envoyé en littéral {n} dans LIST
        self.messages = {}                # uid → [set(drapeaux), octets]
        self.libelles = {}                # uid → set(libellés) (X-GM-LABELS)
        self.prochain = 1

    def ajouter(self, octets, drapeaux=()):
        uid = self.prochain
        self.messages[uid] = [set(drapeaux), octets]
        self.prochain += 1
        return uid


class FauxServeurImap:
    def __init__(self, mode='implicite', cert=None, cle=None, move=True, mots_cles=True, login_desactive=False,
                 coupure_au_fetch=None, muet=False, flags_apres_litteral=(), copyuid=False, mot_de_passe=None,
                 capacites_apres_login=False, capacites_dans_login=False, coupure_au_store=None,
                 bad_au_store=None, libelles=False, libelles_illisibles=False, libelles_sans_effet=False,
                 relecture_refusee=False):
        assert mode in ('implicite', 'starttls', 'clair')
        self.mode = mode
        self.mot_de_passe = MOT_DE_PASSE if mot_de_passe is None else mot_de_passe   # un par serveur
        self.logins_refuses = 0
        self.move = move
        # Comme Gmail à l'essai réel, MOVE et UIDPLUS annoncés seulement APRÈS le LOGIN
        self.capacites_apres_login = capacites_apres_login
        # La réponse au LOGIN porte
        # la liste d'AVANT l'authentification en `* CAPABILITY …` non étiquetée. imaplib 3.13 la prend pour la liste à
        # jour (`_refresh_capabilities`) et ne relit plus ; seule la relecture explicite du connecteur voit MOVE.
        self.capacites_dans_login = capacites_dans_login
        self.copyuid = copyuid       # UIDPLUS : MOVE rend `* OK [COPYUID uv src dst]` (RFC 4315, 6851)
        self.mots_cles = mots_cles
        self.login_desactive = login_desactive
        self.coupure_au_fetch = coupure_au_fetch   # n° du FETCH (1 = premier) qui coupe la connexion
        self.coupure_au_store = coupure_au_store   # N° du UID STORE qui coupe (rien n'est posé)
        self.stores = 0
        self.libelles = libelles                   # Annonce X-GM-EXT-1, accepte ±X-GM-LABELS
        self.bad_au_store = bad_au_store           # n° du UID STORE qui reçoit un BAD (réponse incomprise)
        # `UID FETCH … (X-GM-LABELS)` répond NO (lecture de l'état d'avant impossible)
        self.libelles_illisibles = libelles_illisibles
        self.libelles_sans_effet = libelles_sans_effet   # `+X-GM-LABELS` répond OK sans rien poser
        self.relecture_refusee = relecture_refusee       # la lecture qui suit un STORE répond NO
        self.store_libelle_fait = False
        self.muet = muet
        self.flags_apres_litteral = set(flags_apres_litteral)
        self.append_refuse = False   # APPEND répond NO
        self.create_refuse = False   # CREATE répond NO
        self.libelle_refuse = None   # texte : `UID STORE ±X-GM-LABELS` répond `NO <texte>` (forme supposée, ⚪)
        self.boites = {'INBOX': Boite(uidvalidity=7)}
        self.commandes = []          # lignes reçues (après LOGIN : le mot de passe y est masqué par le serveur)
        self.connexions = 0
        self.fetchs = 0
        self._ctx = None
        if mode != 'clair':
            self._ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self._ctx.load_cert_chain(cert, cle)
        self._prise = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._prise.bind(('127.0.0.1', 0))
        self._prise.listen(8)
        self.port = self._prise.getsockname()[1]
        self._arret = threading.Event()
        self._fils = threading.Thread(target=self._accepter, daemon=True)
        self._fils.start()

    def arreter(self):
        self._arret.set()
        try:
            self._prise.close()
        except OSError:
            pass
        self._fils.join(timeout=5)

    # --- boucle -----------------------------------------------------------------------------------------------
    def _accepter(self):
        while not self._arret.is_set():
            try:
                client, _a = self._prise.accept()
            except OSError:
                return
            self.connexions += 1
            threading.Thread(target=self._servir, args=(client,), daemon=True).start()

    def _servir(self, client):
        client.settimeout(10)
        try:
            if self.muet:
                self._arret.wait(5)
                return
            if self.mode == 'implicite':
                client = self._ctx.wrap_socket(client, server_side=True)
            Session(self, client).boucle()
        except (OSError, ssl.SSLError, ValueError):
            pass
        finally:
            try:
                client.close()
            except OSError:
                pass

    def noter(self, ligne):
        self.commandes.append(ligne)

    def verbes(self):
        """Verbes reçus (« UID FETCH » compte comme « UID FETCH »)."""
        rendu = []
        for l in self.commandes:
            p = l.split()
            if len(p) >= 2:
                rendu.append(' '.join(p[1:3]).upper() if p[1].upper() == 'UID' else p[1].upper())
        return rendu


class Session:
    def __init__(self, serveur, prise):
        self.s = serveur
        self.prise = prise
        self.tampon = b''
        self.tls = serveur.mode == 'implicite'
        self.auth = False
        self.boite = None
        self.lecture_seule = True

    def ecrire(self, texte):
        self.prise.sendall(texte if isinstance(texte, bytes) else texte.encode('utf-8'))

    def ligne(self):
        while b'\r\n' not in self.tampon:
            d = self.prise.recv(65536)
            if not d:
                return None
            self.tampon += d
        l, self.tampon = self.tampon.split(b'\r\n', 1)
        return l.decode('utf-8', errors='replace')

    def capacites(self):
        c = ['IMAP4rev1']
        if self.s.mode == 'starttls' and not self.tls:
            c.append('STARTTLS')
        avant_login = self.s.capacites_apres_login and not getattr(self, 'auth', False)
        if self.s.move and not avant_login:
            c.append('MOVE')
        if self.s.copyuid and not avant_login:
            c.append('UIDPLUS')
        if self.s.libelles:
            c.append('X-GM-EXT-1')
        if self.s.login_desactive:
            c.append('LOGINDISABLED')
        return ' '.join(c)

    def boucle(self):
        self.ecrire('* OK faux IMAP de test pret\r\n')
        while True:
            l = self.ligne()
            if l is None:
                return
            jetons = _RE_JETON.findall(l)
            if len(jetons) < 2:
                self.ecrire('* BAD ligne illisible\r\n')
                continue
            tag, verbe, args = jetons[0], jetons[1].upper(), jetons[2:]
            self.s.noter(l if verbe != 'LOGIN' else '%s LOGIN %s ***' % (tag, args[0] if args else ''))
            if verbe == 'UID' and args:
                verbe, args = 'UID ' + args[0].upper(), args[1:]
            fin = getattr(self, 'c_' + verbe.replace(' ', '_'), None)
            if fin is None:
                self.ecrire('%s BAD commande inconnue\r\n' % tag)
                continue
            if fin(tag, args) == 'fin':
                return

    # --- commandes --------------------------------------------------------------------------------------------
    def c_CAPABILITY(self, tag, args):
        self.ecrire('* CAPABILITY %s\r\n%s OK fait\r\n' % (self.capacites(), tag))

    def c_NOOP(self, tag, args):
        self.ecrire('%s OK fait\r\n' % tag)

    def c_STARTTLS(self, tag, args):
        if self.s.mode != 'starttls' or self.tls:
            self.ecrire('%s BAD refuse\r\n' % tag)
            return
        self.ecrire('%s OK commencer TLS\r\n' % tag)
        self.prise = self.s._ctx.wrap_socket(self.prise, server_side=True)
        self.tls = True

    def c_LOGIN(self, tag, args):
        if self.s.login_desactive or len(args) != 2:
            self.ecrire('%s NO refuse\r\n' % tag)
            return
        if _desguillemeter(args[0]) == IDENTIFIANT and _desguillemeter(args[1]) == self.s.mot_de_passe:
            avant = self.capacites()
            self.auth = True
            if self.s.capacites_dans_login:
                self.ecrire('* CAPABILITY %s\r\n' % avant)
            self.ecrire('%s OK connecte\r\n' % tag)
        else:
            self.s.logins_refuses += 1
            self.ecrire('%s NO [AUTHENTICATIONFAILED] refuse\r\n' % tag)

    def c_LOGOUT(self, tag, args):
        self.ecrire('* BYE\r\n%s OK fait\r\n' % tag)
        return 'fin'

    def c_LIST(self, tag, args):
        for nom, b in self.s.boites.items():
            attr = ' '.join(b.attributs)
            if b.litteral:
                brut = nom.encode('ascii')
                self.ecrire(b'* LIST (' + attr.encode() + b') "/" {%d}\r\n' % len(brut) + brut + b'\r\n')
            else:
                self.ecrire('* LIST (%s) "/" "%s"\r\n' % (attr, nom))
        self.ecrire('%s OK fait\r\n' % tag)

    def c_CREATE(self, tag, args):           # RFC 3501 § 6.3.3 ; NO si le nom existe déjà
        nom = _desguillemeter(args[0]) if args else ''
        if not nom or nom in self.s.boites or self.s.create_refuse:
            self.ecrire('%s NO refuse\r\n' % tag)
            return
        self.s.boites[nom] = Boite(uidvalidity=90 + len(self.s.boites))
        self.ecrire('%s OK cree\r\n' % tag)

    def c_STATUS(self, tag, args):
        b = self.s.boites.get(_desguillemeter(args[0]) if args else '')
        if b is None:
            self.ecrire('%s NO refuse\r\n' % tag)
            return
        self.ecrire('* STATUS "%s" (UIDVALIDITY %d)\r\n%s OK fait\r\n' % (args[0].strip('"'), b.uidvalidity, tag))

    def _ouvrir(self, tag, args, lecture_seule):
        nom = _desguillemeter(args[0]) if args else ''
        b = self.s.boites.get(nom)
        if (b is None or not self.auth or any(a.lower() == '\\noselect' for a in b.attributs)
                or getattr(b, 'refuse', False)):                                                # dossier en échec
            self.ecrire('%s NO refuse\r\n' % tag)
            return
        self.boite, self.lecture_seule = nom, lecture_seule
        self.ecrire('* FLAGS (\\Seen \\Flagged)\r\n* %d EXISTS\r\n* OK [UIDVALIDITY %d]\r\n'
                    % (len(b.messages), b.uidvalidity))
        if not lecture_seule:
            self.ecrire('* OK [PERMANENTFLAGS (\\Seen \\Flagged%s)]\r\n' % (' \\*' if self.s.mots_cles else ''))
        self.ecrire('%s OK [%s]\r\n' % (tag, 'READ-ONLY' if lecture_seule else 'READ-WRITE'))

    def c_SELECT(self, tag, args):
        self._ouvrir(tag, args, False)

    def c_EXAMINE(self, tag, args):
        self._ouvrir(tag, args, True)

    def c_EXPUNGE(self, tag, args):          # noté seulement : le connecteur ne doit JAMAIS l'envoyer
        self.ecrire('%s OK fait\r\n' % tag)

    def c_CLOSE(self, tag, args):            # idem
        self.ecrire('%s OK fait\r\n' % tag)

    def _uids(self, ensemble):
        b = self.s.boites[self.boite]
        tous = sorted(b.messages)
        maxi = tous[-1] if tous else 0
        choisis = set()
        for morceau in ensemble.split(','):
            if ':' in morceau:
                a, z = morceau.split(':')
                a = maxi if a == '*' else int(a)
                z = maxi if z == '*' else int(z)
                bas, haut = min(a, z), max(a, z)           # RFC 3501 : `n:*` avec n > max rend le dernier
                choisis.update(u for u in tous if bas <= u <= haut)
            elif morceau.isdigit() and int(morceau) in b.messages:
                choisis.add(int(morceau))
        return sorted(choisis)

    def c_UID_SEARCH(self, tag, args):
        if self.boite is None:
            self.ecrire('%s NO refuse\r\n' % tag)
            return
        ensemble = args[1] if args and args[0].upper() == 'UID' else (args[0] if args else '')
        self.ecrire('* SEARCH %s\r\n%s OK fait\r\n' % (' '.join(str(u) for u in self._uids(ensemble)), tag))

    def c_UID_FETCH(self, tag, args):
        if 'X-GM-LABELS' in ' '.join(args[1:]).upper():
            # Lecture des libellés d'un message (DISPOSITIF DE TEST : forme supposée, ⚪ sur un vrai
            # serveur) ; ne compte pas dans `fetchs` (les coupures de relève gardent leur numéro)
            if not self.s.libelles or self.boite is None:
                self.ecrire('%s BAD refuse\r\n' % tag)
                return
            if self.s.libelles_illisibles or (self.s.relecture_refusee and self.s.store_libelle_fait):
                self.ecrire('%s NO lecture refusee\r\n' % tag)
                return
            b = self.s.boites[self.boite]
            for i, uid in enumerate(self._uids(args[0]), 1):
                noms = ' '.join('"%s"' % n.replace('\\', '\\\\') if n.startswith('\\') or ' ' in n else n
                                for n in sorted(b.libelles.get(uid, ())))
                self.ecrire('* %d FETCH (X-GM-LABELS (%s) UID %d)\r\n' % (i, noms, uid))
            self.ecrire('%s OK fait\r\n' % tag)
            return
        self.s.fetchs += 1
        if self.s.coupure_au_fetch == self.s.fetchs:
            self.prise.close()
            return 'fin'
        b = self.s.boites[self.boite]
        objets = ' '.join(args[1:]).upper()
        m = re.search(r'BODY(?:\.PEEK)?\[\]<0\.(\d+)>', objets)
        limite = int(m.group(1)) if m else None
        for i, uid in enumerate(self._uids(args[0]), 1):
            drapeaux, octets = b.messages[uid]
            if 'BODY[' in objets and 'BODY.PEEK' not in objets and not self.lecture_seule:
                drapeaux.add('\\Seen')
            corps = octets[:limite] if limite else octets
            fl = 'FLAGS (%s)' % ' '.join(sorted(drapeaux))
            if uid in self.s.flags_apres_litteral:
                tete = '* %d FETCH (UID %d RFC822.SIZE %d BODY[]<0> {%d}\r\n' % (i, uid, len(octets), len(corps))
                self.ecrire(tete.encode() + corps + (' %s)\r\n' % fl).encode())
            else:
                tete = '* %d FETCH (UID %d %s RFC822.SIZE %d BODY[]<0> {%d}\r\n' % (i, uid, fl, len(octets),
                                                                                    len(corps))
                self.ecrire(tete.encode() + corps + b')\r\n')
        self.ecrire('%s OK fait\r\n' % tag)

    def c_UID_STORE(self, tag, args):
        self.s.stores += 1
        if self.s.coupure_au_store == self.s.stores:
            self.prise.close()
            return 'fin'
        if self.s.bad_au_store == self.s.stores:
            self.ecrire('%s BAD incompris\r\n' % tag)
            return
        if self.lecture_seule or len(args) < 3:
            self.ecrire('%s NO lecture seule\r\n' % tag)
            return
        b = self.s.boites[self.boite]
        drapeaux = args[2].strip('()').split()
        if 'X-GM-LABELS' in args[1].upper():
            if not self.s.libelles or args[1][0] not in '+-':
                self.ecrire('%s BAD refuse\r\n' % tag)
                return
            if self.s.libelle_refuse:
                self.ecrire('%s NO %s\r\n' % (tag, self.s.libelle_refuse))
                return
            # noms reçus tels quels (forme encodée) : guillemets et échappements retirés
            drapeaux = [_desguillemeter(n) for n in re.findall(r'"(?:[^"\\]|\\.)*"|[^\s()"]+', ' '.join(args[2:]))]
            self.s.store_libelle_fait = True
            if self.s.libelles_sans_effet and args[1][0] == '+':
                self.ecrire('%s OK fait\r\n' % tag)
                return
            for uid in self._uids(args[0]):
                ens = b.libelles.setdefault(uid, set())
                ens.update(drapeaux) if args[1][0] == '+' else ens.difference_update(drapeaux)
            self.ecrire('%s OK fait\r\n' % tag)
            return
        for uid in self._uids(args[0]):
            if args[1].upper().startswith('+'):
                b.messages[uid][0].update(drapeaux)
            else:
                b.messages[uid][0].difference_update(drapeaux)
        self.ecrire('%s OK fait\r\n' % tag)

    def octets(self, n):
        while len(self.tampon) < n:
            d = self.prise.recv(65536)
            if not d:
                return None
            self.tampon += d
        o, self.tampon = self.tampon[:n], self.tampon[n:]
        return o

    def c_APPEND(self, tag, args):
        """APPEND boite [(drapeaux)] [date] {n} : littéral synchronisant (« + »), puis n octets et CRLF."""
        m = re.fullmatch(r'\{(\d+)\}', args[-1]) if args else None
        cible = self.s.boites.get(_desguillemeter(args[0])) if args else None
        if m is None or not self.auth:
            self.ecrire('%s BAD refuse\r\n' % tag)
            return
        if self.s.append_refuse or cible is None:
            self.ecrire('%s NO [TRYCREATE] refuse\r\n' % tag)
            return
        self.ecrire('+ pret\r\n')
        o = self.octets(int(m.group(1)))
        self.ligne()                                  # CRLF de fin de commande
        drapeaux = [x for x in args[1:-1] if x.startswith('(')]
        cible.ajouter(o, set(drapeaux[0].strip('()').split()) if drapeaux else set())
        self.ecrire('%s OK [APPENDUID %d %d] fait\r\n' % (tag, cible.uidvalidity, cible.prochain - 1))

    def c_UID_COPY(self, tag, args):
        """Copie ; la source garde le message. COPYUID dans la réponse étiquetée (RFC 4315)."""
        cible = self.s.boites.get(_desguillemeter(args[1]) if len(args) > 1 else '')
        if self.boite is None or cible is None:
            self.ecrire('%s NO refuse\r\n' % tag)
            return
        b = self.s.boites[self.boite]
        paires = [(uid, cible.ajouter(b.messages[uid][1], set(b.messages[uid][0]))) for uid in self._uids(args[0])]
        code = ('[COPYUID %d %s %s] ' % (cible.uidvalidity, ','.join(str(a) for a, _ in paires),
                                         ','.join(str(n) for _, n in paires))) if self.s.copyuid and paires else ''
        self.ecrire('%s OK %scopie\r\n' % (tag, code))

    def c_UID_MOVE(self, tag, args):
        if not self.s.move:
            self.ecrire('%s BAD refuse\r\n' % tag)
            return
        cible = self.s.boites.get(_desguillemeter(args[1]) if len(args) > 1 else '')
        if self.lecture_seule or cible is None:
            self.ecrire('%s NO refuse\r\n' % tag)
            return
        b = self.s.boites[self.boite]
        paires = []
        for uid in self._uids(args[0]):
            drapeaux, octets = b.messages.pop(uid)
            paires.append((uid, cible.ajouter(octets, drapeaux)))
        if self.s.copyuid and paires:
            self.ecrire('* OK [COPYUID %d %s %s] copie\r\n' % (cible.uidvalidity, ','.join(str(a) for a, _ in paires),
                                                               ','.join(str(n) for _, n in paires)))
        self.ecrire('%s OK fait\r\n' % tag)
