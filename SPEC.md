<!-- SPDX-License-Identifier: MIT -->
# Luz Mail — spécification

Version d'essai, contrat `version_contrat = 1` (non gelé). Licence MIT (`LICENSE`). Interface en français.

## 1. But

Messagerie d'ordinateur (macOS, Windows, Linux), installée et utilisée en local, qui :
1. rassemble plusieurs boîtes mail dans une boîte de réception unifiée ;
2. trie les messages selon des règles écrites par l'utilisateur ;
3. montre chaque tri à blanc avant de l'appliquer, le journalise et sait l'annuler ;
4. prépare des brouillons et envoie un message sur clic ;
5. en option, laisse un assistant d'IA choisi par l'utilisateur proposer un classement, une règle ou un brouillon.
   Tout fonctionne sans IA.

Ce qu'elle ne fait pas : héberger quoi que ce soit, envoyer des données à l'éditeur, envoyer ou supprimer un message
sans un clic de l'utilisateur, laisser l'IA agir, tourner quand elle est fermée.

## 2. Principes vérifiables

| Principe | Règle |
|---|---|
| Local | Base SQLite et journal dans le dossier de données (droits 0700 / 0600) ; serveur sur `127.0.0.1` seulement ; aucune télémétrie |
| Secrets | Mots de passe dans le coffre (§ 8) ; jamais dans la base, le journal ni un export ; la base ne garde qu'une référence |
| Clic humain | Envoi, mise à la corbeille et application d'un tri exigent un jeton d'action à usage unique, lié à l'empreinte sha256 de ce qui est montré, valable 10 min |
| IA | Facultative, désactivée par défaut ; elle lit et propose ; aucune route d'action, aucun outil d'envoi, de suppression, d'URL, de fichier ni de commande |
| Contenu tiers | Le texte d'un mail est une donnée, jamais une instruction (§ 8) |
| Dépendances | Bibliothèque standard de Python 3.9 et plus ; aucune dépendance tierce |
| Code | Aucun code repris d'un projet tiers ; le socle est décrit dans `socle/PROVENANCE.md` |

## 3. Périmètre

Compris :
- comptes IMAP / SMTP avec mot de passe : IMAP générique, fournisseurs préréglés, Gmail par mot de passe
  d'application, Proton par son Bridge local (127.0.0.1) ;
- relève, boîte unifiée, recherche simple, étiquettes locales, dossiers, archiver (jamais vers une corbeille ou des
  indésirables), marquer lu / non lu, drapeau ; un tri ne touche pas les messages déjà en corbeille ou en indésirables ;
- règles de tri, simulation, application sur clic, journal, annulation ;
- « Proposer à la suppression » : le message va dans un dossier « Suggestions de suppression » de sa boîte, d'où
  l'utilisateur le supprime lui-même dans sa messagerie, ou le remet en place ; créé sous « Deletion suggestions » si
  l'interface est en anglais, jamais renommé ensuite, jamais doublé sous l'autre nom ;
- mise à la corbeille sur clic seulement (§ 5.4) ;
- étiquettes reportées en libellés chez un fournisseur qui en a (Gmail) : réglage par boîte, éteint par défaut,
  expérimental (§ 5.5) ;
- brouillons, enregistrés en local ; envoi SMTP sur clic, éteint par défaut ;
- assistant d'IA facultatif (§ 7).

Exclus :
- connexion par compte Google ou Microsoft (OAuth) : Outlook.com, Hotmail et Live, qui refusent le mot de passe
  simple, ne sont pas pris en charge (`MICROSOFT-A-AJOUTER.md`) ;
- JMAP, POP3, IMAP IDLE, règles côté serveur (Sieve), calendrier, contacts, PGP / S/MIME, envoi programmé,
  application mobile, installeur signé ;
- suppression définitive, transfert automatique, réponse automatique.

## 4. Modèle de données

Schéma complet : `contrats/schema.sql`, chargé tel quel par le code.

| Table | Rôle |
|---|---|
| `meta`, `reglage` | version du contrat ; réglages (IA, envoi) |
| `boite`, `boite_imap` | une boîte : adresse, connecteur, réglages IMAP / SMTP, référence au coffre (jamais la valeur), état |
| `dossier` | dossiers d'une boîte, rôle (`reception`, `envoyes`, `brouillons`, `archive`, `corbeille`, `indesirables`, `autre`), `uidvalidity`, dernier UID |
| `message` | en-têtes utiles, texte réduit (64 Kio au plus), pièces jointes (nom, type, taille), lu, drapeau, archivé, dossier courant |
| `etiquette`, `message_etiquette` | étiquettes locales, auteur de la pose noté |
| `regle` | une règle (JSON, `contrats/regle-format.md`), ordre, auteur, statut ; une règle proposée par l'IA n'est jamais active d'office |
| `passe_tri`, `operation` | une simulation ou une application, et ses opérations avec leur état avant / après |
| `brouillon` | brouillons, statut `brouillon` → `envoye` ; `a_verifier` = envoi commencé, résultat inconnu (après le contenu, seule une réponse 4xx ou 5xx rouvre le brouillon) |
| `jeton_action` | sha256 du jeton, empreinte de ce qui est montré, expiration, consommation |
| `proposition_ia` | propositions de l'assistant, statut `proposee` / `acceptee` / `refusee` |
| `journal_action` | journal en ajout seul (déclencheurs SQL qui refusent UPDATE et DELETE) |

## 5. Règles et actions

### 5.1 Format
Une règle = `{format: 1, nom, si, alors, arreter}` (`contrats/regle-format.md`, exemples dans
`contrats/regles-exemples.json`). Conditions `tout` / `un_de` / `non` sur un vocabulaire fermé de champs et
d'opérateurs ; pas d'expression régulière (risque de lenteur). Actions réversibles seulement : `etiqueter`,
`retirer_etiquette`, `deplacer`, `archiver`, `marquer_lu`, `marquer_non_lu`, `drapeau`, `retirer_drapeau`,
`suggerer_suppression`, `preparer_brouillon` (jamais envoyé). Refusées : `envoyer`, `repondre`, `transferer`,
`supprimer`, `corbeille` et toute action inconnue ; `deplacer` vers la corbeille ou les indésirables est refusé.

### 5.2 Simulation
`simuler(regles, messages)` est une fonction pure : elle rend un plan et son empreinte sha256 sans écrire dans la base
ni toucher au serveur. La première règle qui s'applique avec `arreter = true` arrête l'examen du message.

### 5.3 Application et annulation
Appliquer = clic sur un plan affiché, avec son jeton. Chaque opération est écrite en local puis répercutée sur le
serveur (`UID STORE`, `UID MOVE`, ou `COPY` puis drapeau), une seule connexion IMAP par passe, 30 opérations au plus.
Annuler = opérations inverses en ordre inverse, seulement si l'état courant du message vaut encore l'état d'après ;
sinon l'opération est sautée, signalée et reste à défaire par une nouvelle annulation. Une opération sans effet
n'est pas inversée ; une étiquette retirée puis reposée par l'utilisateur reste.
Une action dont on ne sait pas si le serveur l'a faite (réponse perdue, écriture locale en échec, arrêt) est
« à rapprocher » : son message reste bloqué jusqu'à la prochaine relève complète de la boîte.
Un envoi au résultat inconnu est « à vérifier » : il ne repart pas d'un clic tant que l'utilisateur n'a pas dit s'il est
parti.

### 5.4 Corbeille
Sur clic seulement, jamais par une règle ni par l'assistant : aperçu (1 à 30 messages), jeton à usage unique, puis
`UID MOVE` vers la corbeille annoncée par le serveur (`\Trash`) ou réglée pour la boîte ; sans corbeille connue, refus
avant tout jeton. « Remettre en place » ramène le message tant qu'il y est. Aucune commande de suppression définitive
(`EXPUNGE`, `\Deleted`, `CLOSE`) n'est envoyée.

### 5.5 Libellés chez le fournisseur
Éteint par défaut, par boîte. Seules partent les étiquettes choisies par l'utilisateur, à la main ou par ses propres
règles ; un nom venu d'une proposition ou d'une règle de l'assistant reste local. Un nom part seulement s'il est un
atome ASCII (lettres, chiffres, `_ . -`, 60 caractères au plus), contient une lettre ou un chiffre, n'est ni `NIL`, ni
un libellé système, ni une corbeille ou des indésirables ; sinon il reste local et l'aperçu dit pourquoi. Pose et retrait
passent par l'aperçu et le jeton d'un tri, et s'annulent comme lui. Essayé sur une vraie boîte Gmail le 09/12/2026, noms accentués compris : 144 libellés posés, aucun refus ; jamais chez un autre fournisseur.

## 6. Connecteurs

Contrat : `contrats/connecteur-boite.md`, code `mail/connecteur.py`. Un connecteur déclare ses capacités (`LIRE`,
`MARQUER`, `DEPLACER`, `BROUILLON_SERVEUR`, `ENVOYER`, `CORBEILLE`, libellés) et rend des messages bruts ; il ne
touche ni la base ni le disque. `ENVOYER` et `CORBEILLE` n'existent que derrière un jeton consommé par le service.
Connecteurs : `factice` (démonstration, en mémoire) et `imap_smtp`.

## 7. Assistant d'IA (facultatif)

- Désactivé par défaut. À l'activation, un écran dit quel fournisseur reçoit quoi ; l'acceptation est enregistrée.
- Deux voies : une prise locale (serveur MCP en stdio, `prise-ia.py`) à brancher dans le client d'IA de l'utilisateur,
  ou la clé d'API de l'utilisateur (expérimental, `contrats/assistant-api.md`).
- Outils en liste fermée (`contrats/prise-ia-outils.json`) : lire boîtes, messages, règles, étiquettes, propositions ;
  proposer un tri, une règle, un brouillon. Aucun outil d'envoi, de suppression, d'application, d'URL, de fichier ni de
  commande.
- Part au modèle : les messages choisis, en en-têtes utiles et texte réduit (HTML converti, images retirées). Ne part
  jamais : pièces jointes, mots de passe, autres boîtes, base entière, journal.
- Une proposition passe par le même validateur qu'une règle humaine et attend le clic de l'utilisateur.
- Aucun module de l'application n'importe la prise IA.

## 8. Sécurité : menaces et réponses

| Menace | Réponse |
|---|---|
| Vol de mot de passe | Coffre `socle/coffre.py` (`contrats/coffre.md`) : mode session par défaut (en mémoire le temps d'un lancement), trousseau du système au choix, à l'essai ; jamais de stockage en clair |
| Écoute du réseau | TLS obligatoire (IMAPS, SMTPS, ou STARTTLS) avec certificat vérifié ; seule exception : le Bridge Proton sur 127.0.0.1, certificat local fourni |
| Mail piégé (injection) | Les règles ne lisent que des champs déclarés et ne font que des comparaisons de texte. Face à l'IA, le texte est passé dans un bloc « contenu tiers » ; sa sortie n'est qu'une proposition, validée comme une règle humaine ; `transferer`, `envoyer`, `supprimer` sont refusés ; l'IA n'a aucun outil d'action. Pire effet : une proposition visible et refusable |
| Contenu actif | HTML jamais rendu : texte seul, aucun chargement distant, aucun script, aucune image ; liens montrés avec leur domaine réel |
| Pièce jointe | Jamais ouverte ni exécutée ; enregistrée sur clic seulement, dans un dossier choisi |
| Page ou site tiers qui appelle le serveur local | `127.0.0.1`, `Host` et `Origin` contrôlés, cookie de session propre à l'instance ouvert par un nonce à usage unique, `X-Luz-Requete: 1` exigé sur tout POST, corps ≤ 1 Mo, CSP `default-src 'self'` (`contrats/http-routes.md`) |
| Action non voulue | Jeton à usage unique lié à l'aperçu ; corbeille sur clic seulement ; aucune suppression définitive ; annulation des tris |
| Réponse hostile d'un serveur | Texte recopié au journal sans caractère de contrôle ni séparateur de ligne, 200 caractères au plus ; jamais affiché dans la page |
| Données laissées sur l'ordinateur | « Tout effacer » supprime la base, le journal et les copies `*.avant-migration-*` créées par Luz Mail, et retire les références au trousseau |

## 9. Limites connues

- Libellés : seul Gmail a été essayé. Voie par clé d'API : jamais essayée sur un vrai service.
- Trousseau du système : à l'essai.
- Le jeton d'aperçu prouve qu'un aperçu a été demandé par la page ouverte, pas qu'un humain l'a lu.
- Pas de connexion Microsoft ni Google par compte.

## 10. Lancer et tester

```
python3 -B -m mail.lancer --donnees <dossier> --demo     # écoute 127.0.0.1, port écrit dans <dossier>/port
python3 -B -m unittest discover -s tests -t .            # depuis luz-mail/
```
Sans `--demo`, aucune boîte de démonstration : les boîtes IMAP s'ajoutent depuis l'écran Boîtes.
