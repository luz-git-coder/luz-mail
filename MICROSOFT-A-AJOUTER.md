<!-- SPDX-License-Identifier: MIT -->
# Ajouter la connexion Microsoft à Luz Mail

Luz Mail ne se connecte pas aux boîtes Outlook.com, Hotmail et Live. Ce fichier s'adresse à qui voudrait l'ajouter.

## Pourquoi elle manque

Depuis le 16 septembre 2024, Outlook.com, Hotmail et Live refusent la connexion IMAP par mot de passe : leur serveur
annonce `LOGINDISABLED`. Luz Mail le lit, n'envoie pas le mot de passe et met la boîte en motif
`mot_de_passe_non_accepte`. Ces comptes exigent la connexion par le compte Microsoft (OAuth 2.0). Elle demande que
l'application soit déclarée chez Microsoft, avec un compte Azure qui porte un abonnement. Cette version de Luz Mail ne
fait pas cette déclaration. Les 12 fournisseurs préréglés et tout serveur IMAP qui accepte le mot de passe
ne sont pas concernés : ils se connectent par mot de passe (aucun n'a encore été essayé avec un vrai compte).

## Ce que le connecteur doit faire

1. **Autorisation** : flux « code d'autorisation » avec PKCE (`S256`), pour un client public (application de bureau,
   sans secret client). Le navigateur de l'utilisateur ouvre la page de Microsoft ; le retour arrive sur un écouteur
   local `http://127.0.0.1:<port>` ouvert pour ce seul échange, puis fermé.
2. **Jetons** : le jeton de rafraîchissement va au coffre de Luz Mail (`socle/coffre.py` : mode session ou trousseau),
   jamais dans la base, le journal ou une réponse HTTP. Le jeton d'accès reste en mémoire et se renouvelle par le
   jeton de rafraîchissement.
3. **IMAP** : `AUTHENTICATE XOAUTH2` en TLS implicite (outlook.office365.com, port 993), jamais `LOGIN`. Le serveur
   annonce `LOGINDISABLED` : la branche XOAUTH2 passe avant le refus du mot de passe.
4. **SMTP** : STARTTLS exigé (smtp-mail.outlook.com, port 587), `AUTH XOAUTH2` seulement si le serveur l'annonce,
   jamais `login`.
5. **Chaîne XOAUTH2** : `user=<adresse>\x01auth=Bearer <jeton>\x01\x01`, brute (imaplib et smtplib l'encodent en
   base64 eux-mêmes) ; refus d'une adresse ou d'un jeton qui contient `\x01`, un caractère de contrôle, une espace
   ou du non-ASCII.

## Exigences de sécurité à tenir

- Autorité, hôtes et ports fixés dans le code, jamais lus d'un réglage ni de l'environnement ; aucun certificat saisi
  par l'utilisateur pour ces hôtes.
- Portées : il n'existe pas de portée IMAP en lecture seule ; `IMAP.AccessAsUser.All`, la seule portée IMAP, donne
  un accès complet à la boîte (son étendue exacte, lecture, écriture, suppression, n'a pas été vérifiée). L'envoi
  (`SMTP.Send`) est une portée à part, à ne demander que si l'utilisateur active l'envoi.
- Jeton de rafraîchissement : Microsoft en donne un nouveau à chaque rafraîchissement sans révoquer l'ancien ; c'est
  à Luz Mail d'effacer l'ancien au moment où il range le nouveau.
- `state` tiré au hasard et comparé ; `redirect_uri` identique entre la demande et l'échange ; un `state` faux ne
  ferme pas l'écouteur.
- Écouteur sur 127.0.0.1 seulement, un seul `bind`, en-tête `Host` contrôlé, muet sur la sortie d'erreur, jamais une
  réponse sans en-têtes, délai borné.
- Deux connexions de suite : la réponse de la plus ancienne n'écrase jamais la plus récente.
- Changer l'identifiant d'application oublie tous les jetons ; retirer une boîte ou « Tout effacer » oublie le sien.
- Réponse de Microsoft lue avec une taille bornée (jeton de 4096 caractères au plus) ; `invalid_grant` = reconnexion
  demandée, jamais une relance automatique.
- Aucun jeton dans le journal, la base, une réponse HTTP ou une trace d'erreur (tests à « canaris »).
- Jeton envoyé une seule fois par authentification (une seconde continuation reçoit une réponse vide) ; journal de
  commandes d'imaplib vidé après l'authentification.
- Échec du rangement au coffre : la connexion est dite non conservée, rien n'est rangé à moitié.
- Les routes de connexion sont des POST sous le cookie de session, l'en-tête `X-Luz-Requete` et le contrôle
  d'origine, comme toutes les routes de Luz Mail ; aucun processus lancé.
- Le module qui parle à Microsoft est le seul fichier réseau ajouté : il doit être nommé dans l'exception réseau des
  tests de règles (`tests/regles/test_regles_du_code.py`, `tests/assistant_api/test_exigences_b.py`).

## Ce qu'il faut déclarer chez Microsoft

- Une inscription d'application (Microsoft Entra ID), faite avec un compte Azure qui porte un abonnement, avec au moins
  le rôle « Application Developer ».
- Types de comptes : comptes Microsoft personnels (seuls, ou avec les comptes d'organisation).
- Plateforme « application mobile et de bureau », adresse de retour `http://localhost`, ou `http://127.0.0.1`
  (préférée par Microsoft), qui ne s'inscrit pas par la zone de texte du portail : il faut modifier
  `replyUrlsWithType` dans le manifeste de l'application.
- Client public ; permissions `IMAP.AccessAsUser.All`, `SMTP.Send` (si l'envoi est voulu), `offline_access`.
- L'identifiant d'application obtenu est saisi par l'utilisateur dans Luz Mail ; il n'est jamais écrit dans le code.
- Microsoft devrait afficher l'application comme « non vérifiée » tant que l'éditeur n'est pas vérifié.

Rien de cette section n'a été essayé contre Microsoft.

## Conditions d'usage de Microsoft : à faire lire avant d'ajouter

Les conditions d'usage des API de Microsoft (§ 3.c) disent : « you may not use Microsoft email protocols and APIs for
any purpose other than: syncing email messages, calendar events, and contacts, or backing up ». Luz Mail trie, applique
des règles et peut confier des mails à un assistant. Que cet usage entre dans « syncing » ou « backing up » n'est pas
tranché : à faire lire par une personne compétente avant tout ajout de la connexion.

## Où se brancher dans le code

- Interface du connecteur de boîte : `contrats/connecteur-boite.md`, `mail/connecteur.py` (`Contexte.secret()` rend
  le secret au moment de la connexion : il rendrait le jeton d'accès).
- Connecteurs : `mail/connecteurs/imap_smtp.py` (préréglages `PREREGLAGES` ; champs `auth` et `fige` encore
  rendus par `GET /api/boites/prereglages`, mais la page actuelle n'en lit aucun : l'écran « Boîtes » est à adapter ;
  ouverture de connexion `_ouvrir`) et `mail/connecteurs/envoi_smtp.py` (`_authentifier`).
- Service : `mail/gestion_boites.py` (création, modification, retrait, test d'une boîte, rangement au coffre),
  `mail/brouillons.py` (envoi), `mail/routes.py` (routes).
- Base : `contrats/schema.sql`, CHECK `boite_imap.prereglage` ; une base existante est recréée au lancement par
  `services.migrer_prereglage`, après une copie de sûreté. Le préréglage `microsoft_oauth` est aujourd'hui dans
  `services.PREREGLAGES_RETIRES` : une base qui en porte un est refusée ; l'ajout le retire de cette liste.
- Page : `mail/web/app.js` et `mail/web/index.html`, écran « Boîtes ».
