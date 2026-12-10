# SPDX-License-Identifier: MIT
"""Boîtes IMAP gérées depuis la page : ajouter, modifier, tester, saisir le mot de passe, retirer.

Contrat : `contrats/http-routes.md` § « Boîtes IMAP ». Le mot de passe arrive dans le corps JSON d'un POST, va au
coffre (`socle/coffre.py`, nom `boite:<id>`) et n'en ressort que vers le connecteur, au moment de la connexion :
jamais rendu par une route, jamais écrit en base, jamais au journal, jamais dans un message d'erreur. Le réglage de
la boîte (sans secret) est en base, table `boite_imap`. Le connecteur IMAP (seul module réseau) est chargé à la
demande, jamais à l'import (la prise IA n'importe pas ce module).
Mixin de `mail.services.Services` : utilise `cx`, `coffre`, `connecteurs`, `_secrets`, `_du_coffre`, `_t`, `_noter`.
"""
from __future__ import annotations

import json
import os
import re
import uuid

from mail.connecteur import AuthentificationRefusee, Contexte, HoteInterdit, ServeurIndisponible
from socle import coffre as module_coffre
from socle import stockage
from socle.http_local import ErreurHTTP

MOT = 'mot_de_passe'
CHAMPS = ('nom_affiche', 'adresse', 'prereglage', 'hote', 'port', 'identifiant', 'tls', 'fichier_ca', 'delai_s',
          'hote_smtp', 'port_smtp', 'dossier_corbeille')   # serveur d'envoi facultatif, jamais déduit de l'hôte IMAP
_RE_HOTE_SMTP = re.compile(r'[A-Za-z0-9.\-:\[\]]{1,253}')
CHAMPS_REGLAGE = ('hote', 'port', 'identifiant', 'tls', 'fichier_ca', 'delai_s', 'dossier_corbeille')
CHAMPS_CONNEXION = ('prereglage', 'hote', 'port', 'identifiant', 'tls', 'fichier_ca')   # changés = connexion à refaire
CONFIRMATION_RETRAIT = 'RETIRER'
_RE_NOM_AFFICHE = re.compile(r'[^\x00-\x1f\x7f]{1,80}')             # fullmatch
_RE_ADRESSE = re.compile(r'[^@\s<>]{1,64}@[A-Za-z0-9.\-]{1,190}')   # même forme que `mail/connecteur.py`
# Motifs d'état d'une boîte : liste fermée ; la page les traduit. Aucun ne porte de donnée.
MOTIFS = {
    'mot_de_passe_attendu': 'Mot de passe attendu : saisissez-le pour relever cette boîte (mode session).',
    'authentification_refusee': 'Identifiant ou mot de passe refusé par le serveur : vérifiez-les dans l’écran Boîtes.',
    # LOGINDISABLED annoncé ; aucun mot de passe n'est parti
    'mot_de_passe_non_accepte': ('Ce serveur n’accepte pas la connexion par mot de passe (il l’annonce lui-même) ; aucun mot de passe ne lui a été envoyé. C’est le cas d’Outlook.com, Hotmail et Live depuis le 16 septembre 2024 : Microsoft exige la connexion par le compte Microsoft, qui demande de déclarer l’application chez Microsoft (compte Azure avec abonnement). Cette version de Luz Mail ne le fait pas. Les 12 fournisseurs préréglés et tout serveur IMAP qui accepte le mot de passe ne sont pas concernés.'),
    'certificat_refuse': 'Certificat du serveur refusé, car il n’a pas pu être vérifié : vérifiez l’hôte et le certificat de la boîte.',
    'hote_interdit': 'Serveur hors de la liste permise pour cette boîte.',
    'serveur_indisponible': 'Serveur injoignable, délai dépassé ou connexion coupée : réessayez plus tard.',
    'erreur_connecteur': 'Le serveur a répondu d’une façon que Luz Mail ne sait pas lire.',
    # un dossier en échec (les autres sont relevés)
    'dossier_non_releve': 'Non relevé : le serveur a refusé d’ouvrir ce dossier ou a répondu d’une façon illisible ; les autres dossiers sont relevés.',
    'message_illisible': 'Un message illisible n’a pas été relevé.',
    'releve_partielle': 'Relève partielle : un dossier ou un message n’a pas été relevé.',
    'releve_incomplete': 'Relève incomplète : il reste des messages, relancez la relève.',
    'reglage_invalide': 'Réglage de la boîte illisible : modifiez-la.',
    # « Tester l'envoi » (SMTP) et copie dans « Envoyés »
    'smtp_non_regle': 'Serveur d’envoi (SMTP) non réglé : hôte et port dans « Réglages avancés ».',
    'tls_absent': 'Le serveur d’envoi ne propose pas de connexion chiffrée : refusé.',
    'certificat_illisible': 'Fichier de certificat illisible : choisissez-en un autre.',
    'dossier_envoyes_absent': 'Aucun dossier « Envoyés » sur le serveur (aucun n’est créé).',
}
# Aides affichées sans promesse : rien de ceci n'a été essayé avec un vrai compte.
AIDES = (
    {'fournisseur': 'Gmail', 'texte': 'Gmail refuse le mot de passe du compte : choisissez le fournisseur « Gmail » '
     '(mot de passe d’application, validation en deux étapes ; l’accès IMAP est toujours activé selon Google). '
     'Non essayé avec Luz Mail.'},
    {'fournisseur': 'Outlook / Hotmail / Live', 'texte': 'Non pris en charge par cette version : depuis le 16 septembre 2024, '
     'ces comptes refusent la connexion par mot de passe et exigent la connexion par le compte Microsoft, qui '
     'demande de déclarer l’application chez Microsoft (compte Azure avec abonnement). Luz Mail ne le fait pas.'},
    {'fournisseur': 'Proton Mail', 'texte': 'Passez par Proton Mail Bridge sur cet ordinateur : son mot de passe '
     'IMAP est celui que montre le Bridge (pas celui du compte), et son certificat exporté est obligatoire.'},
)


class MotDePasseAttendu(AuthentificationRefusee):
    """Le coffre n'a pas (ou plus) le mot de passe de la boîte : la page doit le redemander."""


def motif_de(exc):
    m = getattr(exc, 'motif', None)               # `envoi_smtp.ErreurEnvoi` porte déjà un motif de liste fermée
    if isinstance(m, str):
        return m if m in MOTIFS else 'erreur_connecteur'
    if isinstance(exc, MotDePasseAttendu):
        return 'mot_de_passe_attendu'
    if isinstance(exc, AuthentificationRefusee):
        return 'authentification_refusee'
    if type(exc).__name__ == 'CertificatRefuse':
        return 'certificat_refuse'
    if isinstance(exc, HoteInterdit):
        return 'hote_interdit'
    if isinstance(exc, ServeurIndisponible):
        return 'serveur_indisponible'
    return 'erreur_connecteur'


def _hote(h):
    return h.strip().rstrip('.').lower() if isinstance(h, str) else ''


def nom_secret(ident):
    return 'boite:' + ident


def _imap():
    from mail.connecteurs import imap_smtp   # seul module réseau, chargé sur besoin
    return imap_smtp


def _mot_de_passe(valeur):
    if not isinstance(valeur, str) or not 1 <= len(valeur) <= module_coffre.SECRET_MAX \
            or any(c in valeur for c in '\0\r\n'):
        raise ErreurHTTP(422, 'mot_de_passe_invalide', 'Mot de passe vide, trop long ou avec un caractère interdit')
    return valeur


class GestionBoites:
    # ---- lecture ----
    def prereglages(self, parametres):
        p = _imap().PREREGLAGES
        rendu = [{'id': n, 'nom_affiche': v['nom_affiche'], 'hote': v['hote'], 'port': v['port'], 'tls': v['tls'],
                  'certificat_requis': v['fichier_ca'] == 'OBLIGATOIRE', 'note': v['note'],
                  # `auth` / `fige` : rendus pour un connecteur futur ; la page actuelle n'en lit aucun.
                  'auth': v.get('auth', 'mot_de_passe'), 'fige': bool(v.get('fige')),
                  'nom_court': v.get('nom_court'),     # colonne « Type » du tableau des boîtes
                  # fournisseurs connus ; None sinon
                  'hote_smtp': (v.get('smtp') or (None, None))[0], 'port_smtp': (v.get('smtp') or (None, None))[1],
                  'identifiant': v.get('identifiant'), 'consigne': v.get('consigne'), 'prerequis': v.get('prerequis'),
                  # lien d'aide en `https://` strict, sinon aucun lien
                  'aide': v.get('aide') if isinstance(v.get('aide'), str) and v['aide'].startswith('https://') else None,
                  'lu_le': v.get('lu_le')} for n, v in p.items()]
        return {'prereglages': rendu, 'aides': list(AIDES), 'motifs': dict(MOTIFS),
                'domaines': dict(_imap().DOMAINES_PREREGLAGES),
                'domaines_non_pris_en_charge': list(_imap().DOMAINES_NON_PRIS_EN_CHARGE),
                'coffre': getattr(self.coffre, 'moteur', 'session')}

    def _etat_secret(self, ident):
        """'present' | 'attendu' | 'inconnu' (trousseau : jamais lu pour un simple affichage) ; None hors coffre."""
        if ident not in self._du_coffre:
            return None
        if getattr(self.coffre, 'moteur', '') == 'session':
            return 'present' if self.coffre.existe(nom_secret(ident)) else 'attendu'
        l = self.cx.execute('SELECT motif FROM boite WHERE id = ?', (ident,)).fetchone()
        return 'attendu' if l and l[0] == 'mot_de_passe_attendu' else 'inconnu'

    def _reglage_lu(self, ident):
        l = self.cx.execute('SELECT i.prereglage, i.hote, i.port, i.identifiant, i.tls, i.fichier_ca, i.delai_s, '
                            'i.dossier_corbeille, b.hote_smtp, b.port_smtp FROM boite_imap i JOIN boite b ON b.id = i.boite_id '
                            'WHERE i.boite_id = ?', (ident,)).fetchone()
        return dict(zip(('prereglage',) + CHAMPS_REGLAGE + ('hote_smtp', 'port_smtp'), l)) if l else None

    # ---- branchement ----
    def _secret_du_coffre(self, ident):
        def lire():
            try:
                return self.coffre.lire(nom_secret(ident))
            except module_coffre.CoffreErreur:
                raise MotDePasseAttendu('mot de passe attendu') from None
        return lire

    def _connecteur(self, valeurs):
        imap = _imap()
        try:
            r = imap.reglage_depuis_prereglage(valeurs['prereglage'], **{c: valeurs[c] for c in CHAMPS_REGLAGE
                                                                          if valeurs.get(c) is not None})
        except Exception:  # noqa: BLE001 — préréglage inconnu, type inattendu : jamais la valeur dans l'erreur
            raise ErreurHTTP(422, 'reglage_invalide', 'À corriger : prereglage') from None
        erreurs = imap.verifier_reglage(r)
        if r.fichier_ca is not None and (not isinstance(r.fichier_ca, str) or not os.path.isfile(r.fichier_ca)):
            erreurs.append('fichier_ca')
        if erreurs:
            raise ErreurHTTP(422, 'reglage_invalide', 'À corriger : ' + ', '.join(sorted(set(erreurs))))
        return imap.ImapSmtp(r)

    def _brancher(self, ident, connecteur):
        self.connecteurs[ident] = connecteur
        self._secrets[ident] = self._secret_du_coffre(ident)
        self._du_coffre.add(ident)

    def _charger_boites_imap(self):
        """Au lancement : chaque boîte active réglée depuis la page est rebranchée (sans lire son secret)."""
        lignes = self.cx.execute('SELECT b.id FROM boite b JOIN boite_imap i ON i.boite_id = b.id '
                                 'WHERE b.active = 1 ORDER BY b.id').fetchall()
        for (ident,) in lignes:
            if ident in self.connecteurs:
                continue
            try:
                self._brancher(ident, self._connecteur(self._reglage_lu(ident)))
            except ErreurHTTP:
                self.cx.execute("UPDATE boite SET etat = 'erreur', motif = 'reglage_invalide' WHERE id = ?", (ident,))

    def _lire_formulaire(self, p, base=None, permis_mdp=True):
        inconnues = set(p) - set(CHAMPS) - ({MOT} if permis_mdp else set())
        if inconnues:
            raise ErreurHTTP(422, 'champ_inconnu', 'Champ inconnu (%d)' % len(inconnues))   # jamais le nom reçu
        v = dict(base or {})
        v.update({c: p[c] for c in CHAMPS if c in p})
        v.setdefault('prereglage', 'imap_generique')
        v.setdefault('identifiant', '')        # absent = vide : `verifier_reglage` nomme le bon champ
        pre = _imap().PREREGLAGES.get(v['prereglage'])
        if pre is None:
            raise ErreurHTTP(422, 'reglage_invalide', 'À corriger : prereglage')
        for c in ('hote', 'port', 'tls'):
            if v.get(c) in (None, ''):
                v[c] = pre[c]
        # nom d'utilisateur vide = règle du fournisseur ('a_saisir' ou absente : rien n'est déduit)
        if not v['identifiant'] and isinstance(v.get('adresse'), str) and '@' in v['adresse']:
            if pre.get('identifiant') == 'adresse':
                v['identifiant'] = v['adresse']
            elif pre.get('identifiant') == 'partie_locale':
                v['identifiant'] = v['adresse'].rsplit('@', 1)[0]
        if v.get('fichier_ca') == '':
            v['fichier_ca'] = None
        if v.get('dossier_corbeille') == '':
            v['dossier_corbeille'] = None
        if not isinstance(v.get('adresse'), str) or not _RE_ADRESSE.fullmatch(v['adresse']):
            raise ErreurHTTP(422, 'reglage_invalide', 'À corriger : adresse')
        if not v.get('nom_affiche'):
            v['nom_affiche'] = v['adresse']
        if not isinstance(v['nom_affiche'], str) or not _RE_NOM_AFFICHE.fullmatch(v['nom_affiche']):
            raise ErreurHTTP(422, 'reglage_invalide', 'À corriger : nom_affiche')
        if v.get('hote_smtp') in ('', None) or v.get('port_smtp') in ('', None):
            v['hote_smtp'], v['port_smtp'] = None, None
        elif not (isinstance(v['hote_smtp'], str) and _RE_HOTE_SMTP.fullmatch(v['hote_smtp'])
                  and isinstance(v['port_smtp'], int) and not isinstance(v['port_smtp'], bool)
                  and 1 <= v['port_smtp'] <= 65535):
            raise ErreurHTTP(422, 'reglage_invalide', 'À corriger : hote_smtp, port_smtp')
        connecteur = self._connecteur(v)
        mdp = _mot_de_passe(p[MOT]) if MOT in p else None
        return v, connecteur, mdp

    def _ranger(self, ident, mdp):
        try:
            self.coffre.ranger(nom_secret(ident), mdp)
        except module_coffre.CoffreErreur:
            raise ErreurHTTP(503, 'coffre_indisponible', 'Le coffre n’a pas pu ranger le mot de passe') from None

    def _boite_ou_404(self, ident):
        if ident not in self._du_coffre:
            raise ErreurHTTP(404, 'boite_inconnue', 'Boîte inconnue, retirée ou non réglable depuis la page')

    def _vue_boite(self, ident):
        return next(b for b in self.boites({})['boites'] if b['id'] == ident)

    # ---- écriture ----
    def boite_creer(self, parametres):
        v, connecteur, mdp = self._lire_formulaire(parametres)
        if mdp is None:
            raise ErreurHTTP(422, 'mot_de_passe_invalide', 'Mot de passe requis pour ajouter une boîte')
        ident = 'imap-' + uuid.uuid4().hex[:10]
        r = connecteur.reglage
        chiffrement = 'bridge_local' if r.prereglage == 'proton_bridge' else (
            'starttls' if r.tls == 'starttls' else 'tls')
        self._ranger(ident, mdp)
        try:
            with stockage.transaction(self.cx):
                self.cx.execute('INSERT INTO boite (id, nom_affiche, adresse, connecteur, hote_imap, port_imap, '
                                'hote_smtp, port_smtp, chiffrement, ref_secret, cree_le) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                                (ident, v['nom_affiche'], v['adresse'], connecteur.identifiant, r.hote, r.port,
                                 v['hote_smtp'], v['port_smtp'], chiffrement,
                                 nom_secret(ident), self._t()))
                self.cx.execute('INSERT INTO boite_imap (boite_id, prereglage, hote, port, identifiant, tls, '
                                'fichier_ca, delai_s, dossier_corbeille) VALUES (?,?,?,?,?,?,?,?,?)',
                                (ident, r.prereglage, r.hote, r.port, r.identifiant, r.tls, r.fichier_ca,
                                 float(r.delai_s), r.dossier_corbeille))
                self._noter('boite_ajoutee', boite=ident, hote=r.hote, port=r.port, tls=r.tls)
        except BaseException:
            self.coffre.oublier(nom_secret(ident))
            raise
        self._brancher(ident, connecteur)
        return {'boite': self._vue_boite(ident)}

    def boite_modifier(self, parametres, id=None):
        self._boite_ou_404(id)
        base = self._reglage_lu(id)
        base.update(dict(zip(('nom_affiche', 'adresse'), self.cx.execute(
            'SELECT nom_affiche, adresse FROM boite WHERE id = ?', (id,)).fetchone())))
        v, connecteur, mdp = self._lire_formulaire(parametres, base)
        r = connecteur.reglage
        # Un autre hôte (IMAP ou SMTP) ne reçoit jamais l'ancien secret : sans nouveau mot de
        # passe, le secret rangé est oublié et la boîte attend sa ressaisie (aucune connexion d'ici là).
        hote_change = _hote(r.hote) != _hote(base.get('hote')) or (
            v['hote_smtp'] not in (None, '') and _hote(v['hote_smtp']) != _hote(base.get('hote_smtp')))
        # un champ de connexion changé : aucune connexion réussie avec ce réglage
        connexion_changee = any(getattr(r, c) != base.get(c) for c in CHAMPS_CONNEXION)
        oublie = False
        if mdp is not None:
            self._ranger(id, mdp)
        elif hote_change:
            self.coffre.oublier(nom_secret(id))
            oublie = True
        with stockage.transaction(self.cx):
            self.cx.execute("UPDATE boite SET nom_affiche = ?, adresse = ?, hote_imap = ?, port_imap = ?, hote_smtp = ?, "
                            "port_smtp = ?, etat = 'pret', motif = NULL WHERE id = ?",
                            (v['nom_affiche'], v['adresse'], r.hote, r.port, v['hote_smtp'], v['port_smtp'], id))
            self.cx.execute('UPDATE boite_imap SET prereglage = ?, hote = ?, port = ?, identifiant = ?, tls = ?, '
                            'fichier_ca = ?, delai_s = ?, dossier_corbeille = ? WHERE boite_id = ?',
                            (r.prereglage, r.hote, r.port, r.identifiant, r.tls, r.fichier_ca, float(r.delai_s),
                             r.dossier_corbeille, id))
            if connexion_changee:
                self.cx.execute('UPDATE boite_imap SET connexion_reussie_le = NULL WHERE boite_id = ?', (id,))
            if _hote(r.hote) != _hote(base.get('hote')) or r.identifiant != base.get('identifiant'):
                # autre compte possible : les UID connus ne le désignent plus, la prochaine relève rapproche
                self.cx.execute('UPDATE dossier SET uidvalidity = NULL, dernier_uid = 0, identite_verifiee = 0 '
                                'WHERE boite_id = ?', (id,))
                self.cx.execute('UPDATE message SET uid = -rowid WHERE boite_id = ? AND uid > 0', (id,))
                self._noter('boite_identites_oubliees', boite=id)
            self._noter('boite_modifiee', boite=id, hote=r.hote, port=r.port, tls=r.tls)
            if oublie:
                self.cx.execute("UPDATE boite SET etat = 'erreur', motif = 'mot_de_passe_attendu' WHERE id = ?", (id,))
                self._noter('boite_secret_oublie', boite=id, motif='hote_change')
        self._brancher(id, connecteur)
        return {'boite': self._vue_boite(id)}

    def boite_mot_de_passe(self, parametres, id=None):
        self._boite_ou_404(id)
        if set(parametres) != {MOT}:
            raise ErreurHTTP(422, 'champ_inconnu', 'Seul le mot de passe est attendu ici')
        self._ranger(id, _mot_de_passe(parametres[MOT]))
        self.cx.execute("UPDATE boite SET etat = 'pret', motif = NULL WHERE id = ?", (id,))
        self._noter('boite_secret_saisi', boite=id)
        return {'boite': self._vue_boite(id)}

    def boite_retirer(self, parametres, id=None):
        """Retire la boîte de Luz Mail : secret oublié au coffre, réglage effacé, boîte désactivée. Les copies
        locales des messages restent (« Tout effacer » les efface) ; rien n'est touché sur le serveur."""
        self._boite_ou_404(id)
        if parametres.get('confirmation') != CONFIRMATION_RETRAIT:
            raise ErreurHTTP(422, 'confirmation_absente', 'Écrire RETIRER pour confirmer')
        oublie = bool(self.coffre.oublier(nom_secret(id)))
        with stockage.transaction(self.cx):
            self.cx.execute('DELETE FROM boite_imap WHERE boite_id = ?', (id,))
            self.cx.execute("UPDATE boite SET active = 0, etat = 'desactivee', motif = NULL, ref_secret = NULL "
                            'WHERE id = ?', (id,))
            self._noter('boite_retiree', boite=id)
            self._retirer_de_l_assistant(id)
        self.connecteurs.pop(id, None)
        self._secrets.pop(id, None)
        self._du_coffre.discard(id)
        return {'retiree': True, 'secret_oublie': oublie}

    def _retirer_de_l_assistant(self, ident):
        """La boîte retirée sort de la liste confiée à l'assistant (dans la transaction du retrait) ;
        si plus aucune boîte n'est confiée, la prise est éteinte et le journal le dit."""
        l = self.cx.execute("SELECT valeur FROM reglage WHERE cle = 'ia_boites'").fetchone()
        if l is None:
            return
        try:
            confiees = json.loads(l[0])
        except ValueError:
            confiees = []
        if not isinstance(confiees, list):
            confiees = []
        restantes = [b for b in confiees if isinstance(b, str) and b != ident]
        if restantes == confiees:
            return
        self.cx.execute("UPDATE reglage SET valeur = ? WHERE cle = 'ia_boites'", (json.dumps(restantes),))
        if not restantes:
            self.cx.execute("INSERT OR REPLACE INTO reglage (cle, valeur) VALUES ('ia_active', '0')")
            self._noter('assistant_desactive', motif='derniere_boite_retiree')
        else:
            self._noter('assistant_boites', boites=restantes)

    def boite_tester(self, parametres):
        """Essai de connexion (liste des dossiers, lecture seule) ; rien n'est enregistré. `{"id": …}` seul = la boîte
        réglée et son secret du coffre ; sinon le formulaire complet avec son mot de passe. `envoi: true` = essai du
        serveur SMTP (connexion, TLS, AUTH, QUIT : aucun message), contrat « Tester l'envoi »."""
        parametres = dict(parametres)
        envoi = parametres.pop('envoi', False)
        if envoi not in (True, False):
            raise ErreurHTTP(422, 'reglage_invalide', 'À corriger : envoi')
        if 'id' in parametres:
            if set(parametres) != {'id'}:
                raise ErreurHTTP(422, 'champ_inconnu', 'Avec « id », aucun autre champ')
            ident = parametres['id']
            self._boite_ou_404(ident if isinstance(ident, str) else '')
            if self._etat_secret(ident) == 'attendu':      # aucune connexion sans mot de passe
                return {'connexion': 'refusee', 'motif': 'mot_de_passe_attendu', 'detail': MOTIFS['mot_de_passe_attendu']}
            connecteur, secret = self.connecteurs[ident], self._secrets[ident]
            l = self.cx.execute('SELECT hote_smtp, port_smtp, adresse FROM boite WHERE id = ?', (ident,)).fetchone()
            v = {'hote_smtp': l[0], 'port_smtp': l[1], 'adresse': l[2]} if l else {}   # identifiant d'envoi (iCloud)
        else:
            v, connecteur, mdp = self._lire_formulaire(parametres)
            if mdp is None:
                raise ErreurHTTP(422, 'mot_de_passe_invalide', 'Mot de passe requis pour tester')
            secret = (lambda m: (lambda: m))(mdp)
        if envoi:
            return self._tester_envoi(v, connecteur, secret)
        contexte = Contexte(hotes_permis=(connecteur.reglage.hote,), secret=secret)
        try:
            n = len(connecteur.dossiers(contexte))
        except Exception as exc:  # noqa: BLE001 — seul le motif (liste fermée) sort, jamais le message
            m = motif_de(exc)
            return {'connexion': 'refusee', 'motif': m, 'detail': MOTIFS[m]}
        return {'connexion': 'reussie', 'dossiers': n}

    @staticmethod
    def _tester_envoi(v, connecteur, secret):
        """SMTP : connexion, TLS, AUTH, QUIT. Aucun message ; rien d'enregistré ni de journalisé."""
        if not v.get('hote_smtp') or not v.get('port_smtp'):
            return {'connexion': 'refusee', 'serveur': 'envoi', 'motif': 'smtp_non_regle', 'detail': MOTIFS['smtp_non_regle']}
        from mail.connecteurs import envoi_smtp           # seul module SMTP, chargé sur besoin
        r = connecteur.reglage
        try:
            envoi_smtp.tester(v['hote_smtp'], int(v['port_smtp']), getattr(r, 'fichier_ca', None),
                              _imap().identifiant_envoi(r, v.get('adresse')), secret,   # iCloud : l'adresse complète
                              delai_s=getattr(r, 'delai_s', 30))
        except Exception as exc:  # noqa: BLE001 — seul le motif (liste fermée) sort
            m = motif_de(exc)
            return {'connexion': 'refusee', 'serveur': 'envoi', 'motif': m, 'detail': MOTIFS[m]}
        return {'connexion': 'reussie', 'serveur': 'envoi'}
