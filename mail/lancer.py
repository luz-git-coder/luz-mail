# SPDX-License-Identifier: MIT
"""Point d'entrée de Luz Mail.

    python3 -B -m mail.lancer --donnees <dossier> [--port N] [--demo [fr|en]] [--boite-imap <reglage.json> …]

`--demo` : deux boîtes factices (messages fictifs en mémoire, `mail/donnees_demo.py`), relevées au
démarrage, et les 7 règles d'exemple (`contrats/regles-exemples.json`) enregistrées inactives (à
simuler depuis la page). `--demo en` : le même jeu en anglais (`contrats/regles-exemples.en.json`). `--boite-imap` : une boîte IMAP décrite par un fichier JSON (`id`, `nom_affiche`, `adresse`,
`prereglage`, `hote`, `port`, `identifiant`, `tls`, `fichier_ca`, `dossier_archive`, `dossier_corbeille`, `delai_s`) ;
le fichier ne contient jamais de mot de passe (refusé s'il en a l'air). Ce lanceur refuse toute boîte IMAP passée
ainsi et ne lit aucun mot de passe, ni dans l'environnement ni dans un fichier : une vraie boîte s'ajoute depuis la
page. `assembler` reçoit un secret par boîte (`secrets = {id: fonction}`), jamais un secret commun.
Le serveur écoute 127.0.0.1 seulement ; les seules connexions sortantes sont celles du connecteur IMAP vers l'hôte
de son réglage.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from pathlib import Path

from mail import routes
from mail.connecteurs.factice import Factice
from mail.donnees_demo import JEUX_DEMO
from mail.services import Services
from socle.http_local import ServeurLocal

CONTRATS = Path(__file__).resolve().parent.parent / 'contrats'
# Une vraie boîte s'ajoute depuis l'écran « Boîtes » (mot de passe saisi dans la page, remis au
# coffre). `--boite-imap` reste refusé ici : un fichier ne porte jamais le mot de passe, et rien n'est lu ailleurs.
COFFRE_DISPONIBLE = False
REFUS_SANS_COFFRE = ('--boite-imap refusé : ajoutez la boîte depuis l\'écran « Boîtes » de Luz Mail (le mot de passe y est '
                     'saisi et remis au coffre des secrets). Aucun mot de passe n\'est lu dans l\'environnement ni dans un fichier.')
CLES_REGLAGE = ('prereglage', 'hote', 'port', 'identifiant', 'tls', 'fichier_ca', 'dossier_archive', 'dossier_corbeille',
                'delai_s')
_INDICES_SECRET = ('mot_de_passe', 'motdepasse', 'password', 'passwd', 'secret', 'jeton', 'token')


def boite_imap(description):
    """(id, nom_affiche, adresse, connecteur) depuis la description JSON d'une boîte (aucun secret accepté)."""
    from mail.connecteurs.imap_smtp import ImapSmtp, reglage_depuis_prereglage   # seul module réseau, chargé sur besoin
    if not isinstance(description, dict):
        raise ValueError('réglage de boîte : objet JSON attendu')
    if any(any(i in str(c).lower() for i in _INDICES_SECRET) for c in description):
        raise ValueError('réglage de boîte : aucun secret dans ce fichier')
    inconnues = set(description) - set(CLES_REGLAGE) - {'id', 'nom_affiche', 'adresse'}
    if inconnues:
        raise ValueError('réglage de boîte : clés inconnues ' + ', '.join(sorted(inconnues)))
    valeurs = {c: description[c] for c in CLES_REGLAGE if c in description and c != 'prereglage'}
    connecteur = ImapSmtp(reglage_depuis_prereglage(description.get('prereglage', 'imap_generique'), **valeurs))
    return (description['id'], description.get('nom_affiche') or description['id'], description['adresse'], connecteur)


def assembler(dossier, port=0, demo=False, horloge=None, boites_imap=(), secrets=None, coffre=None):
    """`boites_imap` = descriptions JSON (voir `boite_imap`) ; `secrets` = {id de boîte: fonction qui rend son mot de
    passe} ; une boîte IMAP sans sa propre fonction = ValueError (jamais de repli sur le secret d'une autre)."""
    secrets = dict(secrets or {})
    imap = []
    for d in boites_imap:
        b = boite_imap(d)
        if not callable(secrets.get(b[0])):
            raise ValueError('boîte %s : aucun secret qui lui soit propre' % b[0])
        imap.append(b + (secrets[b[0]],))
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    if os.name != 'nt':
        os.chmod(str(dossier), 0o700)
    langue = ('fr' if demo is True else demo) if demo else None
    if langue and langue not in JEUX_DEMO:
        raise ValueError('démo : langue inconnue %r' % (langue,))
    boites = []
    if langue:
        boites_demo, messages, options, fichier_regles = JEUX_DEMO[langue]
        boites = [(i, n, a, Factice(messages[i], **options.get(i, {}))) for i, n, a in boites_demo]
    boites += imap
    # `coffre` : None = choix du réglage (mode session par défaut) ; jamais le coffre global du module.
    services = Services(dossier / 'luz-mail.sqlite', dossier / 'journal', boites, demo=bool(langue), horloge=horloge,
                        coffre=coffre)
    if langue:
        if langue != 'fr':
            services.reglages_modifier({'langue': langue})
        if not services.regles({})['regles']:
            exemples = (CONTRATS / fichier_regles).read_text(encoding='utf-8')
            for rang, d in enumerate(json.loads(exemples)['regles'], 1):
                services.ajouter_regle(d, ordre=rang * 10)
        services.releve({})
    # autorités de certification de ce Python, vérifiées une fois, lues par `GET /api/etat`
    from mail.connecteurs.imap_smtp import etat_autorites   # seul module réseau, chargé sur besoin
    services.certificats = etat_autorites()
    serveur = ServeurLocal(services, dossier, routes.ROUTES, routes.WEB, routes.STATIQUES, 'LuzMail', port)
    services.port_serveur = serveur.server_port   # le port vient de la mémoire, pas du fichier
    return serveur, services


def main(argv=None):
    a = argparse.ArgumentParser(prog='mail.lancer', description='Luz Mail, serveur local (127.0.0.1)')
    a.add_argument('--donnees', required=True, help='dossier de données (base, journal, port)')
    a.add_argument('--port', type=int, default=0, help='0 = port libre tiré par le système')
    a.add_argument('--demo', nargs='?', const='fr', choices=sorted(JEUX_DEMO), metavar='fr|en',
                   help='boîtes factices, messages fictifs ; langue du jeu : fr (par défaut) ou en')
    a.add_argument('--boite-imap', action='append', default=[], metavar='REGLAGE.json',
                   help='boîte IMAP (refusée tant que le coffre des secrets n\'existe pas)')
    args = a.parse_args(argv)
    if args.boite_imap and not COFFRE_DISPONIBLE:
        a.error(REFUS_SANS_COFFRE)
    serveur, services = assembler(args.donnees, args.port, args.demo)
    avertir_certificats(services.certificats)
    return servir(serveur, services)


def avertir_certificats(etat, flux=None):
    """Dit en clair, sur la sortie d'erreur du lanceur, qu'aucune connexion TLS réelle n'aboutira."""
    if isinstance(etat, dict) and etat.get('etat') == 'absentes':
        print('Luz Mail : ATTENTION, %s' % etat.get('texte', ''), file=flux or sys.stderr, flush=True)
        return True
    return False


def servir(serveur, services):
    """Sert jusqu'à SIGTERM ou Ctrl-C, puis ferme proprement (base sortie du WAL)."""
    def arreter(signum, frame):
        threading.Thread(target=serveur.shutdown, daemon=True).start()

    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, arreter)
    # la seule sortie qui porte le nonce d'ouverture (à usage unique) ; jamais journalisée ni écrite en fichier.
    print('Luz Mail : %s' % serveur.adresse_ouverture(), flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()
        services.fermer()
    return 0


if __name__ == '__main__':
    sys.exit(main())
