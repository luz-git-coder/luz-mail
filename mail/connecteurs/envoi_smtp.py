# SPDX-License-Identifier: MIT
"""Envoi SMTP de Luz Mail, seul fichier de l'application qui importe `smtplib`. Appelé par `mail/brouillons.py` après la consommation d'un jeton
d'action et la confirmation retapée par l'utilisateur ; jamais par la prise IA ni par une règle.

- TLS obligatoire : port 465 = TLS implicite ; tout autre port = STARTTLS exigé (absent = refus avant tout AUTH).
- Certificat et nom vérifiés (`ssl.create_default_context`, `fichier_ca` si fourni), TLS 1.2 au moins ; aucun repli en clair. UN seul chemin de connexion (`_ouvrir`) pour `tester` et `envoyer`.
- Mot de passe demandé à `secret()` au moment de `AUTH`, jamais gardé, jamais journalisé ; `set_debuglevel` jamais.
- MAIL, RCPT, DATA envoyés un à un : les destinataires viennent de la liste validée, jamais des en-têtes. Une coupure
  après le 354 (le serveur reçoit le contenu) lève `EnvoiIncertain` : le message est peut-être parti."""
from __future__ import annotations

import re
import smtplib
import ssl

from mail.connecteur import ErreurConnecteur

PORT_TLS_IMPLICITE = 465
NOM_EHLO = '[127.0.0.1]'   # nom EHLO constant (RFC 5321) ; jamais getfqdn() ni le nom de la machine


class ErreurEnvoi(ErreurConnecteur):
    """`motif` en liste fermée ; jamais de secret ni de texte de serveur dans le message."""

    def __init__(self, motif):
        super().__init__(motif)
        self.motif = motif


class EnvoiPartiel(ErreurEnvoi):
    """Le message est parti vers une partie des destinataires ; `refuses` = adresses refusées
    (les nôtres, jamais le texte du serveur). L'appelant clôt le brouillon : aucun renvoi en double."""

    def __init__(self, refuses):
        super().__init__('destinataire_refuse_en_partie')
        self.refuses = sorted(str(a) for a in refuses)


class EnvoiIncertain(ErreurEnvoi):
    """Coupure ou réponse illisible après le début du contenu : le serveur a peut-être accepté le message."""

    def __init__(self):
        super().__init__('resultat_inconnu')


def _contexte_tls(fichier_ca):
    try:
        ctx = ssl.create_default_context(cafile=fichier_ca) if fichier_ca else ssl.create_default_context()
    except (OSError, ssl.SSLError):
        raise ErreurEnvoi('certificat_illisible') from None
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _cible(hote, port, fichier_ca, implicite):
    """(hôte, port, contexte, implicite) effectivement utilisés."""
    return hote, port, _contexte_tls(fichier_ca), (port == PORT_TLS_IMPLICITE) if implicite is None else implicite


def _ouvrir(hote, port, ctx, delai_s, implicite):
    """Connexion + TLS (465 implicite, sinon STARTTLS exigé avant tout AUTH). Seul chemin de connexion."""
    if implicite:
        conn = smtplib.SMTP_SSL(hote, port, local_hostname=NOM_EHLO, timeout=delai_s, context=ctx)
        try:
            conn.ehlo()
        except BaseException:
            conn.close()
            raise
        return conn
    conn = smtplib.SMTP(hote, port, local_hostname=NOM_EHLO, timeout=delai_s)
    try:
        conn.ehlo()
        if not conn.has_extn('starttls'):
            raise ErreurEnvoi('tls_absent')
        conn.starttls(context=ctx)
        conn.ehlo()
    except BaseException:
        conn.close()
        raise
    return conn


def _authentifier(conn, identifiant, secret):
    try:
        valeur = secret()
    except Exception:  # noqa: BLE001 — coffre fermé, mot de passe non saisi : jamais de détail
        raise ErreurEnvoi('mot_de_passe_attendu') from None
    conn.login(identifiant, valeur)


def _traduire(travail):
    """Exécute `travail()` ; toute erreur devient une `ErreurEnvoi` à motif fermé (jamais le texte du serveur)."""
    try:
        return travail()
    except ErreurEnvoi:
        raise
    except ErreurConnecteur:
        raise ErreurEnvoi('erreur_connecteur') from None
    except smtplib.SMTPAuthenticationError:
        raise ErreurEnvoi('authentification_refusee') from None
    except smtplib.SMTPRecipientsRefused:
        raise ErreurEnvoi('destinataire_refuse') from None
    except ssl.SSLError:
        raise ErreurEnvoi('certificat_refuse') from None
    except smtplib.SMTPNotSupportedError:
        raise ErreurEnvoi('tls_absent') from None
    except (smtplib.SMTPException, OSError):
        raise ErreurEnvoi('serveur_indisponible') from None


def _fermer(conn):
    if conn is None:
        return
    try:
        conn.quit()
    except Exception:  # noqa: BLE001 — fermeture best effort
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def tester(hote, port, fichier_ca, identifiant, secret, delai_s=30, implicite=None):
    """« Tester l'envoi » : connexion, TLS, AUTH, QUIT. Aucun message : ni MAIL, ni RCPT, ni DATA (test du faux serveur)."""
    if not callable(secret):
        raise ErreurEnvoi('mot_de_passe_attendu')
    h, p, ctx, impl = _cible(hote, port, fichier_ca, implicite)
    boite = {'conn': None}

    def travail():
        boite['conn'] = conn = _ouvrir(h, p, ctx, delai_s, impl)
        _authentifier(conn, identifiant, secret)
        return True
    try:
        return _traduire(travail)
    finally:
        _fermer(boite['conn'])


def envoyer(hote, port, fichier_ca, identifiant, secret, expediteur, destinataires, octets, delai_s=30, implicite=None):
    """`implicite` None = déduit du port (465) ; True / False = imposé (tests du faux serveur, port tiré au hasard)."""
    if not callable(secret):
        raise ErreurEnvoi('mot_de_passe_attendu')
    h, p, ctx, impl = _cible(hote, port, fichier_ca, implicite)
    boite = {'conn': None}

    def connecter():
        boite['conn'] = conn = _ouvrir(h, p, ctx, delai_s, impl)
        _authentifier(conn, identifiant, secret)
        return conn
    try:
        conn = _traduire(connecter)
        destinataires = list(destinataires)
        try:
            options = ['size=%d' % len(octets)] if conn.does_esmtp and conn.has_extn('size') else []
            if conn.mail(expediteur, options)[0] != 250:
                raise ErreurEnvoi('expediteur_refuse')
            refuses = [a for a in destinataires if conn.rcpt(a)[0] not in (250, 251)]
            if len(refuses) == len(destinataires):
                raise ErreurEnvoi('destinataire_refuse')
            if conn.docmd('DATA')[0] != 354:
                raise ErreurEnvoi('serveur_indisponible')
        except ErreurEnvoi:
            raise
        except ssl.SSLError:
            raise ErreurEnvoi('certificat_refuse') from None
        except (smtplib.SMTPException, OSError):
            raise ErreurEnvoi('serveur_indisponible') from None
        contenu = re.sub(rb'(?m)^\.', b'..', octets)
        if not contenu.endswith(b'\r\n'):
            contenu += b'\r\n'
        try:
            conn.send(contenu + b'.\r\n')
            code = conn.getreply()[0]
        except Exception:  # noqa: BLE001 — le serveur a pu tout recevoir avant la coupure
            raise EnvoiIncertain() from None
        if 400 <= code <= 599:
            raise ErreurEnvoi('message_refuse')
        if code != 250:
            raise EnvoiIncertain()
        if refuses:
            raise EnvoiPartiel(refuses)       # parti vers les autres : jamais « rien n'est parti »
    finally:
        _fermer(boite['conn'])
