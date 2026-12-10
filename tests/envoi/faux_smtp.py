# SPDX-License-Identifier: MIT
"""FAUX serveur SMTP de TEST : 127.0.0.1 seulement, TLS réel avec le certificat jetable de
`tests/imap/faux_imap.fabriquer_certificat`, mot de passe FICTIF. Il ne relaie RIEN : il garde en mémoire ce qu'il
reçoit (connexions, AUTH, enveloppes) pour que les tests le comptent. Aucun vrai serveur, aucun vrai compte.

Modes : `implicite` (TLS dès la connexion, comme le port 465), `starttls` (STARTTLS proposé), `sans_starttls`
(STARTTLS jamais proposé, AUTH proposé EN CLAIR comme un serveur rétrogradé : le client doit refuser AVANT tout AUTH)."""
from __future__ import annotations

import base64
import socket
import ssl
import threading


class FauxServeurSmtp:
    def __init__(self, cert, cle, mode='starttls', identifiant='moi', mot_de_passe='mdp-fictif-123'):
        self.mode, self.identifiant, self.mot_de_passe = mode, identifiant, mot_de_passe
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(cert, cle)
        self.connexions = 0
        self.auths = []          # [(identifiant, mot de passe)] reçus EN CLAIR APRÈS TLS (contrôle positif)
        self.enveloppes = []     # [(de, [destinataires], octets)]
        self.commandes = []      # verbes reçus (jamais l'argument d'AUTH)
        self.ecoute = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.ecoute.bind(('127.0.0.1', 0))
        self.ecoute.listen(5)
        self.ecoute.settimeout(0.2)
        self.port = self.ecoute.getsockname()[1]
        self._fin = threading.Event()
        self._fil = threading.Thread(target=self._accepter, daemon=True)
        self._fil.start()

    def arreter(self):
        self._fin.set()
        self._fil.join(5)
        self.ecoute.close()

    def _accepter(self):
        while not self._fin.is_set():
            try:
                client, _ = self.ecoute.accept()
            except (socket.timeout, OSError):
                continue
            self.connexions += 1
            threading.Thread(target=self._servir, args=(client,), daemon=True).start()

    def _servir(self, client):
        client.settimeout(5)
        try:
            if self.mode == 'implicite':
                client = self.ctx.wrap_socket(client, server_side=True)
            self._session(client)
        except (OSError, ssl.SSLError, ValueError):
            pass
        finally:
            try:
                client.close()
            except OSError:
                pass

    def _session(self, prise):
        self._enveloppees = []
        try:
            self._dialogue(prise)
        finally:
            for p in self._enveloppees:
                try:
                    p.close()
                except OSError:
                    pass

    def _dialogue(self, prise):
        f = prise.makefile('rb')
        tls = self.mode == 'implicite'

        def ecrire(t):
            prise.sendall((t + '\r\n').encode('ascii'))
        ecrire('220 faux-smtp.test ESMTP')
        authentifie, de, dest = False, None, []
        while True:
            ligne = f.readline(4096)
            if not ligne:
                return
            texte = ligne.decode('utf-8', 'replace').rstrip('\r\n')
            verbe = texte.split(' ', 1)[0].upper()
            self.commandes.append(verbe)
            if verbe in ('EHLO', 'HELO'):
                ext = ['250-faux-smtp.test']
                if not tls and self.mode == 'starttls':
                    ext.append('250-STARTTLS')
                if tls or self.mode == 'sans_starttls':
                    ext.append('250-AUTH PLAIN LOGIN')
                ext.append('250 8BITMIME')
                for e in ext:
                    ecrire(e)
            elif verbe == 'STARTTLS' and self.mode == 'starttls' and not tls:
                ecrire('220 prêt'.encode('ascii', 'replace').decode('ascii'))
                prise = self.ctx.wrap_socket(prise, server_side=True)
                self._enveloppees.append(prise)
                f = prise.makefile('rb')
                tls = True
            elif verbe == 'AUTH' and (tls or self.mode == 'sans_starttls'):
                parties = texte.split(' ')
                if len(parties) >= 3 and parties[1].upper() == 'PLAIN':
                    brut = base64.b64decode(parties[2]).split(b'\0')
                    ident, mdp = brut[1].decode(), brut[2].decode()
                else:
                    ecrire('504 mécanisme non pris'.encode('ascii', 'replace').decode('ascii'))
                    continue
                self.auths.append((ident, mdp))
                if (ident, mdp) == (self.identifiant, self.mot_de_passe):
                    authentifie = True
                    ecrire('235 ok')
                else:
                    ecrire('535 refuse')
            elif verbe == 'AUTH':
                ecrire('530 TLS exige')
            elif verbe == 'MAIL' and authentifie:
                de, dest = texte[10:].strip().strip('<>').split('>')[0], []
                ecrire('250 ok')
            elif verbe == 'RCPT' and authentifie:
                adresse = texte[8:].strip().strip('<>').split('>')[0]
                if adresse in getattr(self, 'refuser', ()):      # refus d'UNE adresse
                    ecrire('550 refuse')
                else:
                    dest.append(adresse)
                    ecrire('250 ok')
            elif verbe == 'DATA' and authentifie and getattr(self, 'refuser_data', False):
                ecrire('554 refuse')
            elif verbe == 'DATA' and authentifie:
                ecrire('354 suite')
                corps = []
                while True:
                    l = f.readline(1 << 20)
                    if not l or l in (b'.\r\n', b'.\n'):
                        break
                    corps.append(l)
                self.enveloppes.append((de, list(dest), b''.join(corps)))
                if getattr(self, 'couper_apres_data', False):
                    return
                ecrire(getattr(self, 'reponse_apres_data', None) or '250 accepte')
            elif verbe in ('RSET', 'NOOP'):
                ecrire('250 ok')
            elif verbe == 'QUIT':
                ecrire('221 au revoir')
                return
            else:
                ecrire('503 refuse')
