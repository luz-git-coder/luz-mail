<!-- SPDX-License-Identifier: MIT -->
# Provenance du socle

Le dossier `socle/` est une copie du socle de Luz Emploi, une autre application du même titulaire (Luz Conseils),
sous la même licence MIT : aucun code de tiers. Empreintes sha256 au moment de la copie :

| Fichier | sha256 source (Luz Emploi) | sha256 copie | Écart |
|---|---|---|---|
| `journal.py` | `d4ecbcd8ca62d4ef1b481b93d65cd6078a7071f8b496f62a051f5715574fa1b3` | `d4ecbcd8ca62d4ef1b481b93d65cd6078a7071f8b496f62a051f5715574fa1b3` | aucun |
| `stockage.py` | `4ca4712f84ff1989a40d4ce014c93e5add9b9d9441253b670c61b47183351c18` | `3a20c140b575d92371d8f5c9d5144e6d162c1ba62394d700cc6ae20f70df2c31` | chemin du schéma et version passés en paramètre ; `effacer_base` non reprise |
| `http_local.py` | `e67f19a0a29f84a1f8216e339b4d6ee3f525783d7533075fd13eb6020f76bae0` | `b57c770404129a50da6664b57e86e3029fb818462fc956960cbaa655a93a81fd` | routes, dossier web, statiques et nom du serveur passés au constructeur ; règles HTTP inchangées |
| `__init__.py` | `e5f6b0024d86b4381af1c37f4a6c7829556ee2ce802c4c066f70741b5728d3b8` | `4307cd11004cd8027624be80dd8337a0e66ad0b7241d04337edae2a62190da97` | docstring |
| `mcp.py` | `a253c35bf7162a17bb2ac6abcd6531e46169ef59730c5a23645b64486eb1df19` | `567d15d137a208ee1ca7e73cf199ae8c4baaba4a88e42bc4cd97911dd05ff42c` | voir plus bas |

Les fichiers ont évolué depuis la copie ; les empreintes de la colonne « copie » sont celles du jour de la copie.
`secrets.py`, copié à l'origine, a été retiré : les secrets passent par `socle/coffre.py`, propre à Luz Mail.
Non repris : `connecteur.py`, `registre.py` (liés au format des offres d'emploi), `planificateur.py`, `http_client.py`,
`schema.sql`.

Pourquoi une copie et pas un paquet commun : un paquet commun obligerait à ajouter un chemin à `sys.path`, ce qui est
incompatible avec le mode isolé `python3 -I`. Une correction de sécurité faite dans un socle se reporte dans l'autre.

## Session

`http_local.py` ne suit plus Luz Emploi sur la session : nonce d'ouverture à usage unique échangé contre le cookie
`luz_mail_session_<port>` (propre à l'instance ; HttpOnly, SameSite=Strict), cookie exigé sur toutes les routes,
`X-Luz-Requete: 1` sur les écritures, aucun jeton dans la page (`contrats/http-routes.md` § « Session par cookie »).

## Prise IA : `mcp.py`

Copie corrigée : `re.fullmatch` au lieu de `re.search` ; version du protocole choisie dans une liste, jamais renvoyée
telle quelle ; ligne d'entrée et réponse bornées à 1 Mio ; `instructions`, `ping`, notifications silencieuses, `_meta`
toléré ; lecture et écriture en octets UTF-8 ; `minItems` / `maxItems` / `minLength` ; refus métier `Refus` rendu en
`isError: true`. Ces corrections ont été reportées dans Luz Emploi.
