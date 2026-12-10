<!-- SPDX-License-Identifier: MIT -->
# Routes du serveur local — `version_contrat = 1` (non gelé)

Serveur `socle/http_local.py` (copie généralisée du socle de Luz Emploi, `socle/PROVENANCE.md`), routes déclarées
dans `mail/routes.py`. Format : JSON UTF-8. Colonne « État » : servie = couverte par les tests (`tests/lanceur/`, `tests/stockage/`,
`tests/tri/`).

## Règles communes (identiques à Luz Emploi)

| Règle | Valeur |
|---|---|
| Écoute | `127.0.0.1` seulement, port tiré au hasard, écrit dans `<dossier de données>/port` (0600) |
| `Host` | `127.0.0.1:<port>` ou `localhost:<port>`, sinon **421** |
| `Origin` (si présent) | `http://127.0.0.1:<port>` ou `http://localhost:<port>`, sinon **403** |
| Session | voir « Session par cookie » ci-dessous : cookie `luz_mail_session_<port>` (nom propre à l'instance) exigé sur TOUTES les routes sauf `GET /ouvrir` (**401** sans lui) ; tout `POST` exige EN PLUS `X-Luz-Requete: 1` (**403** sinon) ; plus aucun jeton de session dans la page ; l'en-tête `X-Luz-Jeton` n'existe plus |
| Corps | 1 Mo au plus (**413**) ; objet JSON attendu (**400**) |
| Erreur | `{"erreur": "<code>", "detail": "<texte>"}` ; jamais de trace, jamais de secret |
| En-têtes | `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'self'; frame-ancestors 'none'`, `X-Frame-Options: DENY` (page non encadrable) ; sur TOUTES les réponses, erreurs comprises, y compris celles que la bibliothèque fabrique (`send_error`) ; `HEAD`, `OPTIONS`, `PUT`, `DELETE`, `PATCH` = **405** |
| Identifiant dans un chemin | la route se reconnaît sur le chemin BRUT ; seul le segment d'identifiant peut porter des `%XX` ; il est décodé UNE fois (UTF-8 strict) puis doit valoir en entier la regex `ID` (`fullmatch`), sinon **404** ; donc `pro%3AINBOX%3A5` = `pro:INBOX:5`, et `%2F`, `%252F` (double encodage), `%00`, `%2E%2E`, `%` isolé = **404** ; un `/` encodé ne change jamais le découpage de la route |
| Statiques | `mail/web/` seulement, liste fermée ; aucun asset externe |

## Session par cookie

| Étape | Règle |
|---|---|
| Lancement | le serveur tire un nonce (32 octets, `secrets.token_urlsafe`) ; le lanceur imprime sur sa sortie standard la SEULE ligne qui le porte : `Luz Mail : http://127.0.0.1:<port>/ouvrir?n=<nonce>` ; le nonce n'entre dans aucun journal ni aucun fichier (le fichier `port` ne contient que le port) |
| `GET /ouvrir?n=<nonce>` | contrôles `Host` / `Origin` d'abord ; `n` présent UNE fois, égal au nonce (comparaison à temps constant sur les octets) et jamais servi ⇒ **303** `Location: /` + `Set-Cookie: luz_mail_session_<port>=<32 octets aléatoires>; HttpOnly; SameSite=Strict; Path=/` ; un nonce FAUX ne consomme pas le vrai |
| `/ouvrir` refusé | nonce faux, absent, en double ou déjà servi : **si la requête porte déjà le cookie de session valide de CETTE instance** ⇒ **303** `Location: /`, sans `Set-Cookie`, rien de consommé ni d'émis (vaut aussi pour un nonce faux : la session existe déjà, l'adresse n'ouvre rien de plus) ; **sinon** ⇒ **403**, page HTML en français (`text/html`, « Cette adresse a déjà servi… », comment relancer), jamais de JSON, jamais le nonce ; mêmes en-têtes de réponse que partout |
| Nom du cookie | `luz_mail_session_<port>` : deux instances ouvertes dans le même navigateur ont deux cookies distincts et ne s'écrasent plus ; l'ancien nom `luz_mail_session` n'est plus accepté (**401**) |
| Un cookie par lancement | le nonce ne sert qu'une fois, donc un seul cookie est émis par lancement ; il vit en mémoire du processus : un nouveau lancement invalide l'ancien (**401**) |
| Toutes les autres routes | `/`, statiques, `/favicon.ico`, `GET /api/…`, `POST` : cookie `luz_mail_session_<port>` exact exigé (lu à la main dans l'en-tête `Cookie`) ; sinon **401** `session_absente` (JSON ; pour `/` : page HTML courte, sans donnée ni jeton) |
| Écritures | en plus : exactement un en-tête `X-Luz-Requete` valant `1`, sinon **403** `requete_refusee` |
| Ordre des contrôles | `Host` (**421**) → `Origin` (**403**) → cookie (**401**) → `X-Luz-Requete` (**403**, POST) → corps et route |
| Jetons d'ACTION | inchangés (appliquer, annuler : rendus par l'aperçu, à usage unique) |
| Page | annuler un tri = DEUX clics : « Annuler… » ouvre une boîte de dialogue (`<dialog>` centrée) avec le détail des opérations à défaire, « Confirmer l'annulation » défait, et le résultat (« Tri annulé : N opérations défaites ») reste affiché dans cette boîte jusqu'à « Fermer » ; `app.js` : `fetch` avec `credentials: 'same-origin'`, `X-Luz-Requete: 1` sur un POST ; une réponse 401 affiche « Session fermée : rouvrez Luz Mail depuis son lanceur » |

Limites (écrites sans les enjoliver) : un programme du même compte qui lit la sortie du lanceur avant le navigateur, ou
le cookie dans le navigateur, obtient la session ; un cookie ne tient pas compte du port : le nom propre au port règle la COLLISION entre deux instances, pas la FUITE — la valeur part toujours vers tout autre serveur de
`127.0.0.1` ouvert dans le même navigateur, quel que soit son port ; un lancement dont la sortie est redirigée dans un
fichier y écrit le nonce jusqu'à sa consommation ; ouvrir `localhost:<port>` au lieu de `127.0.0.1` n'envoie pas le
cookie (**401**).

## Lecture (GET)

| Route | Réponse | État |
|---|---|---|
| `GET /` | page servie telle quelle (aucune substitution, aucun jeton) ; sans cookie : **401**, page courte « Ouvrez Luz Mail depuis son lanceur » | servie |
| `GET /api/etat` | `{version_contrat, application: "luz-mail", demo: bool, ia_active: bool, boites: N, messages: N, regles: N, certificats}` ; `certificats` (= `{etat: "presentes"\|"absentes"\|"inconnu", autorites: N, python: "3.x.y", texte}` mesuré UNE fois au lancement par le connecteur (`imap_smtp.etat_autorites`) ; `absentes` = ce Python n'a aucune autorité de certification : toute connexion TLS réelle sera refusée (la vérification n'est JAMAIS désactivée) ; `texte` dit quoi faire ; `null` hors lanceur | servie |
| `GET /api/boites` | `{boites: [{id, nom_affiche, adresse, connecteur, etat, motif, derniere_releve}]}` (jamais `ref_secret`) | servie |
| `GET /api/messages?boite=&etiquette=&non_lus=&expediteur=&texte=&limite=` | `{messages: [{id, boite, dossier, date_envoi, expediteur, objet, extrait, lu, drapeau, archive, etiquettes, pieces_jointes}], total}` ; `total` = nombre de correspondances (avant `limite`) ; `limite` 1 à 200 (défaut 50), sinon **422** ; `texte` cherche dans expéditeur, objet et texte réduit (LIKE, jokers échappés, casse ignorée pour l'ASCII seulement, accents non repliés) ; filtre de plus de 200 caractères = **422** | servie |
| `GET /api/messages/<id>` | message complet ; texte réduit dans `contenu_tiers: {avertissement, texte}` ; inconnu = **404** | servie |
| `GET /api/etiquettes` | `{etiquettes: [{nom, messages}]}` | servie |
| `GET /api/passes` | `{passes: [{id, etat, empreinte, simulee_le, appliquee_le, annulee_le, operations}]}` (20 dernières) | servie |
| `GET /api/regles` | `{regles: [{id, nom, ordre, statut, auteur, definition}]}` | servie |
| `GET /api/passes/<id>` | `{passe, operations: [{rang, message_id, regle, action, parametres, etat_avant, etat_apres, statut}]}` | servie |
| `GET /api/brouillons` | voir « Brouillons et envoi » | servie |
| ~~`GET /api/propositions`~~ | non servie : voir `GET /api/assistant/propositions` | — |

## Écriture (POST : cookie `luz_mail_session_<port>` et `X-Luz-Requete: 1` exigés)

| Route | Corps | Réponse / règle | État |
|---|---|---|---|
| `POST /api/releve` | `{"boite": id?}` | **202**, la relève tourne à part (§ « Relève à part ») ; son `resultat` : relève les boîtes (ou une) depuis `dossier.dernier_uid` et écrit en base : `{boites: N, nouveaux: N, erreurs: [...], illisibles: N}` ; un message illisible est redemandé aux relèves suivantes (le curseur s'arrête avant lui), puis laissé et compté dans `illisibles` après 3 essais ; un dossier en échec ou une relève arrêtée à la limite de tours (`motif: releve_incomplete`, « relancez ») laisse la boîte `pret` avec `motif` `releve_partielle` ou `releve_incomplete`, et `derniere_releve` reste la date de la dernière relève complète ; les drapeaux (`lu`, `drapeau`) d'un message déjà relevé ne sont pas relus ; idempotente (même place ou même `Message-ID` dans la boîte = pas de doublon, la place est mise à jour) | servie |
| `POST /api/messages/<id>/etiquettes` | `{etiquette, retirer?: bool}` | pose ou retire une étiquette locale (`auteur = utilisateur`), 1 à 60 caractères | servie |
| `POST /api/regles/valider` | `{"definition": {...}}` | `{valide: bool, erreurs: [{code, chemin, detail}]}` ; n'enregistre rien | servie |
| `POST /api/tri/simuler` | `{"regles": [id…]?, "definitions": [{...}]?}` | `{operations, empreinte, messages_touches}` ; **aucune écriture** (simulation à blanc) ; règle invalide = **422** | servie |
| `POST /api/boites` | `{nom_affiche, adresse, hote_imap, port_imap, hote_smtp, port_smtp, chiffrement, mot_de_passe}` | mot de passe → trousseau, jamais en base ; sans trousseau sûr = **501** `trousseau_indisponible` | **périmée** : la route servie est décrite au § « Boîtes IMAP réglées depuis la page » (503 `coffre_indisponible`) |
| `POST /api/regles` | `{definition, ordre}` | enregistre (`auteur = utilisateur`, statut `inactive` jusqu'à `activer`) ; `ordre` entier de 0 à 100000, défaut 100 ; définition invalide = **422** `regle_invalide` (`detail` = les codes d'erreur ; la liste complète avec chemins : `POST /api/regles/valider`) ; `ordre` invalide = **422** `ordre_invalide` ; réponse `{regle: {id, nom, ordre, statut, auteur, definition}}` | servie |
| `POST /api/regles/<id>/activer` | `{"actif": bool}` | seul geste qui rend une règle `active` (`activee_par = utilisateur`) ; `actif: false` la rend `inactive` (désactiver) ; `actif` non booléen = **422** ; règle inconnue = **404** ; réponse `{regle}` | servie |
| `POST /api/regles/<id>/modifier` | `{definition?, ordre?}` (au moins un des deux) | remplace la définition et / ou l'ordre ; une règle modifiée **repasse `inactive`** (`activee_par` effacé) si sa définition change : elle doit être re-simulée puis réactivée ; mêmes codes que `POST /api/regles` ; réponse `{regle}` | |
| `POST /api/regles/<id>/retirer` | `{}` | retire la règle de la liste (ligne supprimée en base ; il s'agit d'une RÈGLE, jamais d'un message) ; sa définition est écrite au journal (`regle_retiree`) ; les passes déjà simulées gardent leur copie figée ; réponse `{retiree: id}` | |
| `POST /api/tri/apercu` | `{regles: [id…]?, definitions: [...]?}` | simule, enregistre la passe `simulee` (règles ET définitions figées), émet le jeton d'application : `{operations, empreinte, messages_touches, passe, jeton, expire_le}` ; 10 min, lié à `sha256(nature\|passe\|empreinte)`, seul son sha256 est stocké ; plan vide = `passe` et `jeton` nuls ; une règle de l'assistant non activée par l'utilisateur = **409** `regle_non_activee` (la simulation seule reste permise) | servie |
| `POST /api/tri/<id>/appliquer` | `{jeton, empreinte, decochees: [rang…]}` | passe non `simulee` = **409** ; consomme le jeton (absent, rejoué, expiré ou d'une autre passe = **403** `jeton_refuse`) ; empreinte envoyée différente, ou plan re-simulé sur l'état courant différent = **409** `plan_perime` (jeton perdu : nouvelle simulation) ; puis chaque opération : écrite en local puis répercutée au connecteur dans un point de sauvegarde ; refus du serveur (message déplacé ou disparu) = opération en `conflit`, base revenue en arrière, le reste continue ; journal : chaque opération avec `etat_avant` / `etat_apres` ; `{appliquees, sans_effet, decochees, conflits, echecs, a_rapprocher, passe}` ; `a_rapprocher` : opération partie au serveur sans résultat connu en local, plus aucune action sur ce message avant une relève complète de sa boîte ; une opération dont l'état demandé était déjà là est comptée `sans_effet` et ne sera pas inversée ; une proposition de l'assistant n'est `acceptee` que si au moins une opération est appliquée (sinon elle reste `proposee`, journal `assistant_proposition_sans_effet` ou `assistant_proposition_en_echec`) | servie |
| `POST /api/tri/<id>/apercu-annulation` | `{}` | passe `appliquee` seulement (**409** sinon) ; `{passe, operations: [{rang, message_id, action, inverse, conflit_prevu}], jeton, expire_le}` (jeton de nature `annuler_tri`, 10 min) | servie |
| `POST /api/tri/<id>/annuler` | `{jeton}` | consomme le jeton (**403** sinon) ; opérations inverses en ordre inverse, seulement si l'état courant vaut encore `etat_apres` sur les champs que l'action touche (une étiquette locale s'annule toujours ; `archiver` ↔ `desarchiver`, `preparer_brouillon` ↔ brouillon `abandonne`) ; sinon conflit `etat_change`, refus du serveur = conflit `serveur` ; `archiver` compare aussi le dossier ; une étiquette retirée puis reposée par l'utilisateur depuis le tri = conflit, elle reste ; seul le brouillon créé par cette passe est abandonné ; le reste continue ; une opération en conflit reste `appliquee` et la passe aussi (journal `tri_annule_en_partie`), une nouvelle annulation la reprend ; `{annulees, sans_effet, conflits, a_rapprocher, restantes, passe}` | servie |
| `POST /api/brouillons`, `POST /api/envois/…` | voir « Brouillons et envoi » | | servies |
| `POST /api/corbeille/apercu` | `{messages}` (1 à 30 identifiants distincts) | `{messages: [{id, boite, dossier, dossier_cible}], nombre, phrase, empreinte, jeton, expire_le}` ; RIEN n'est déplacé. Corbeille d'une boîte = la MÊME règle que le connecteur : le dossier réglé (`dossier_corbeille`), sinon le dossier de rôle `corbeille` ANNONCÉ par le serveur (attribut `\Trash`, colonne `dossier.role_annonce` = 1 écrite à la relève) ; un rôle deviné par le nom seul ne compte pas ; aucun : **409** `pas_de_corbeille` AVANT tout jeton (aucun émis, aucun consommé) (« Votre boîte n'annonce pas de corbeille : rien n'est déplacé. Réglez son nom dans les réglages avancés de la boîte. »), 0 commande IMAP. La `phrase` nomme le dossier cible (« … dans « <nom> », la corbeille de votre boîte … »). Message déjà dans la corbeille ou les indésirables : écarté. Jeton de nature `corbeille`, 10 min, lié à l'empreinte de (id, dossier, uid, uidvalidity) de chaque message | |
| `POST /api/corbeille/executer` | `{messages, jeton, empreinte}` (l'empreinte recalculée doit être celle de l'aperçu, sinon **409** `apercu_perime`) | `{deplaces, conflits, echecs, a_rapprocher}` ; jeton absent, déjà utilisé, expiré ou lié à une autre empreinte : **403** `jeton_refuse`, 0 commande. Chaque message : `connecteur.corbeille` (`UID MOVE` vers la corbeille, jamais `EXPUNGE`, `STORE \Deleted` ni `CLOSE`), trace d'origine (`corbeille_trace`), journal `corbeille_message` (sans objet ni adresse). Annulation : « Remettre en place » (`/api/groupe/apercu`, action `remettre_en_place`) tant que le message est dans la corbeille et que sa trace existe ; un UID inconnu (serveur sans UIDPLUS) attend la relève suivante. **Clic humain seulement** : cette route n'est ni une action de règle, ni un outil de la prise IA, ni une action de proposition de l'assistant (voies A et B) | |
| ~~`POST /api/ia/activer`~~ | non servie : voir `POST /api/assistant/activer` | — |
| `POST /api/donnees/effacer` | `{"confirmation": "EFFACER"}` (sinon **422**) | supprime les fichiers NOMMÉS : base, `-wal`, `-shm`, `-journal`, `journal*.jsonl`, `port`, et chaque copie de sûreté faite avant une mise à niveau : nom fermé `<base>.avant-migration-<AAAAMMJJ>-<HHMMSS>[-<n>][-wal\|-shm\|-journal]` (expression `services.MOTIF_COPIE_AVANT_MIGRATION`, la même que celle qui les crée), dans le dossier de la base seulement (pas de sous-dossier), fichier ordinaire seulement (un lien symbolique n'est ni suivi ni retiré, vaut aussi pour les noms fixes) ; tout autre fichier du dossier reste ; rouvre une base vide ; boîtes et connecteurs oubliés ; `{efface, fichiers, references_trousseau}` | servie |

## Routes de l'interface

| Route | Requête | Réponse / règle |
|---|---|---|
| `GET /api/journal?limite=&avant=&regrouper=&passe=&phase=` | `limite` 1 à 500 (défaut 100), sinon **422** `limite_invalide` ; **curseur** : `avant` = entier ≥ 1 (sinon **422** `curseur_invalide`), seules les lignes d'`id < avant` sont lues ; `regrouper` ∈ `0` (défaut), `1` (sinon **422** `regrouper_invalide`) ; `passe` (texte, 1 à 200 caractères) avec `phase` ∈ `application`, `annulation` (l'un sans l'autre, ou une valeur hors liste = **422** `detail_invalide`) | `{entrees: [...], suite}` : `suite` = l'`id` à passer en `avant` pour la page suivante, `null` s'il n'y a rien de plus ancien. **Sans `regrouper` ni `passe`** : toutes les lignes, comme avant. **`regrouper=1`** (vue de l'écran « Journal ») : chaque ligne d'OPÉRATION d'un tri (`operation_*`, `annulation_conflit`, avec `passe`) est REPLIÉE dans la ligne de bilan la plus proche qui la suit pour la même passe et la même phase (`tri_applique`, `tri_interrompu` pour l'application ; `tri_annule`, `annulation_interrompue` pour l'annulation), qui porte alors `regroupe: {passe, phase, nombre}` ; une ligne d'opération sans bilan après elle (processus coupé) reste visible telle quelle ; `limite` et `suite` comptent les lignes RENDUES. **`passe` + `phase`** : les seules lignes d'opération repliées sous ce tri et cette phase (le dépliage), même pagination. Rien n'est retiré de la base : c'est la lecture qui regroupe. Le filtre par catégorie de la page ne porte que sur les lignes déjà chargées ; « Plus anciens » charge la page suivante ; `entrees` = `[{id, horodatage, evenement, categorie, auteur, details, regroupe?}]`, la plus récente d'abord ; `categorie` ∈ `tri`, `operation`, `etiquette`, `releve`, `regle`, `reglage`, `groupe`, `assistant`, `envoi`, `autre` ; `auteur` ∈ `utilisateur` (vous), `regle` (une opération faite par une règle, sur votre clic), `ia` (l'assistant), `application` ; `details` = ce qui est entré au journal, DÉJÀ filtré (voir « Journal ») |
| `GET /api/reglages` | — | `{reglages: {theme}}` ; valeur par défaut si rien n'est enregistré (`theme: "systeme"`) ; gardé en base, donc d'un lancement à l'autre |
| `POST /api/reglages` | `{theme?}` | liste FERMÉE de clés : `theme` ∈ `systeme`, `clair`, `sombre`, plus `coffre` et `releve_auto` (§ « Boîtes IMAP réglées depuis la page ») ; clé inconnue = **422** `reglage_inconnu` ; valeur hors liste = **422** `reglage_invalide` ; corps vide = **422** `rien_a_modifier` ; journal `reglage_modifie` (`cles` seulement) ; réponse `{reglages}` |
| `GET /api/boites` (enrichie) | — | chaque boîte reçoit EN PLUS `messages`, `non_lus` et `dossiers: [{nom, role, role_annonce, messages, non_lus, masque}]` (`masque` : vrai pour un dossier `autre` dont le nom, en NFC sans la casse, est celui d'un libellé posé par Luz Mail alors qu'aucun dossier de ce nom n'était en base, table `libelle_reporte`, et dont tous les messages en base portent ce libellé par une opération appliquée de Luz Mail (`operation.libelle` = 1) : un seul autre message et il est montré ; la colonne ne le montre pas, il reste en base et ses messages ne bougent pas ; une base d'avant cette table est reprise une fois depuis les opérations : homonyme avec messages = antérieur, montré ; `role_annonce` : vrai si le serveur annonce ce rôle, attribut IMAP ; dossiers connus de la relève ET dossiers qui portent des messages ; tri : réception d'abord, puis par nom ; un message archivé compte dans le dossier où il se trouve : boîte factice, il reste dans « INBOX » avec `archive: true` ; IMAP, il est dans le dossier d'archive) ; champs d'avant inchangés |
| `GET /api/messages` (enrichie) | en plus : `dossier=` (texte exact, 200 caractères au plus), `tri=` ∈ `date_desc` (défaut), `date_asc`, `expediteur_asc`, `expediteur_desc`, `objet_asc`, `objet_desc` (sinon **422** `tri_invalide`), `decalage=` 0 à 100000 (défaut 0, sinon **422** `decalage_invalide`) | ajoute `limite` et `decalage` à la réponse ; `total` = toutes les correspondances (avant `limite` et `decalage`) ; `boite` et `dossier` se combinent |
| `POST /api/groupe/apercu` | `{messages: [id…], action, etiquette?}` | opérations groupées : `messages` = 1 à 200 identifiants distincts (**422** `messages_invalides`), inconnu = **404** ; `action` ∈ `etiqueter`, `retirer_etiquette` (avec `etiquette`, 1 à 60 caractères), `marquer_lu`, `marquer_non_lu`, `archiver` (**422** `action_invalide`) ; même voie que le tri : passe `simulee` enregistrée, plan (seuls les messages qui changent), jeton d'application ; réponse de la même forme que `POST /api/tri/apercu` ; on applique par `POST /api/tri/<passe>/appliquer` et on annule par `apercu-annulation` puis `annuler` (mêmes jetons, mêmes conflits) ; dans le plan `regle = "manuel"` ; au journal `auteur = utilisateur` ; à l'application, le plan est RECALCULÉ depuis la sélection et l'état courant : différent = **409** `plan_perime` |

## Journal

Les deux journaux (table `journal_action` et fichier `journal.jsonl`) ne reçoivent que des clés d'une LISTE BLANCHE
(`CLES_JOURNAL` de `mail/services.py`) ; une autre clé est retirée et seulement comptée (`cles_retirees: N`) ; une
valeur texte est coupée à 300 caractères ; sous ces clés, toute clé qui ressemble à un secret vaut `***`. Jamais de
mot de passe, de jeton, ni de corps ou de texte de message.

## Identifiant d'un message

`id` est **opaque** : ne pas le découper. Il respecte toujours `[A-Za-z0-9][A-Za-z0-9_\-:.]{0,99}` (regex `ID` du socle). Il vaut `boite:dossier:uid` quand ce texte passe la regex et n'est pas déjà pris ; sinon (dossier avec espace, « / », accent, ou place déjà occupée après un changement d'UIDVALIDITY) `boite:h<20 caractères hexadécimaux>`. Il ne change jamais quand le message est déplacé (seuls `dossier` et l'UID interne changent).

## Boîte IMAP

Une boîte IMAP est déclarée au lancement par `--boite-imap <fichier JSON>` ; `mail.lancer` REFUSE (un fichier ne porte jamais de mot de passe) toute boîte IMAP avec un message clair et ne lit aucun mot de passe (ni environnement, ni fichier). Les essais automatiques contre le FAUX serveur passent par `tests/integration/lanceur_essai.py` : mot de passe FICTIF lu dans `LUZ_MAIL_ESSAI_MDP__<id>` (une variable PAR boîte ; l'ancienne variable commune `LUZ_MAIL_ESSAI_MDP` est refusée). `assembler(…, secrets={id: fonction})`, un secret par boîte, jamais celui d'une autre ; jamais en base, jamais journalisé. `POST /api/boites` est servie (§ « Boîtes IMAP réglées depuis la page »). `GET /api/boites` la montre avec `connecteur: "imap_smtp"` ; une authentification refusée met `etat: "erreur"`. `POST /api/releve` : `erreurs` = liste de deux formes : `{boite, dossier?, erreur}` où `erreur` est le NOM du type d'exception seulement, et `{boite, uid, erreurs: [champ…]}` pour un message relevé mais refusé par `MessageBrut.verifier()` (forme du).

Aucune route ne permet à la prise IA d'appeler `appliquer`, `annuler`, `envois/*` ou `corbeille/*` : la prise IA ne
reçoit pas le cookie de session et ne passe pas par HTTP (MCP en stdio). Limite : un client
d'IA doté d'un shell, ou tout programme du même compte, qui lit la sortie du lanceur avant le navigateur ou le magasin
de cookies du navigateur, obtient la session ; le cookie rend ce contournement délibéré, il ne le rend pas impossible.

## Assistant IA

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/api/assistant` | état de la prise (`active`, boîtes confiées, version d'acceptation, garantie chemins du lanceur et des données, interpréteur) |
| POST | `/api/assistant/activer` | `{actif: true, boites: [...], acceptation: "1"}` ou `{actif: false}` ; réglage en base relu par la prise à chaque appel |
| GET | `/api/assistant/activite?limite=&depuis=` | journal `auteur = ia` (outil, ids lus, refus), avec expéditeur et objet des messages lus ; jamais leur texte |
| GET | `/api/assistant/propositions?statut=` | propositions de l'assistant ; `statut` absent = toutes (100 au plus) , champs FACULTATIFS (lus au journal, aucun changement de schéma) : `decidee_le` (horodatage de l'acceptation ou du refus, `null` si en attente), `decidee_par` (`utilisateur`), `passe` (classement accepté : la passe de tri appliquée, sinon `null`) |
| POST | `/api/assistant/propositions/<id>/accepter` | classement : APERÇU (passe simulée + jeton, puis `/api/tri/<passe>/appliquer`, la proposition devient `acceptee` après l'application) ; règle : créée `proposee` (activation = geste de l'utilisateur) ; brouillon : enregistré, destinataire = l'expéditeur, jamais envoyé |
| POST | `/api/assistant/propositions/<id>/refuser` | statut `refusee`, rien d'autre |

Mêmes règles que les autres routes : cookie de session, `X-Luz-Requete: 1` sur tout POST.

## Boîtes IMAP réglées depuis la page (`mail/gestion_boites.py`)

Tests `tests/boites/test_boites.py`. Le mot de passe voyage dans le **corps JSON d'un POST**
seulement (jamais dans un chemin ni une requête, la ligne de requête pouvant être journalisée), va au coffre
(`contrats/coffre.md`, nom `boite:<id>`), et **aucune route ne le rend**. Jamais en base, jamais au journal, jamais
dans un `detail` d'erreur (un champ inconnu est compté, pas nommé).

| Route | Corps | Réponse |
|---|---|---|
| `GET /api/boites` | — | ajout : par boîte `active`, `mot_de_passe` (`present` · `attendu` · `inconnu` (trousseau, jamais lu pour un affichage) · `null` hors coffre), `reglage` (`prereglage`, `hote`, `port`, `identifiant`, `tls`, `fichier_ca`, `delai_s` ; `null` hors coffre) ; `motif` en liste fermée (`mot_de_passe_attendu`, `authentification_refusee`, `mot_de_passe_non_accepte`, `certificat_refuse`, `hote_interdit`, `serveur_indisponible`, `erreur_connecteur`, `reglage_invalide`) ; `etat` : `pret` · `releve` · `erreur` · `desactivee` · **`jamais_relevee`** (boîte réglée depuis la page dont AUCUNE connexion n'a encore réussi, c.-à-d. `boite_imap.connexion_reussie_le` vide ; la base garde `pret`, la vue rend `jamais_relevee`) ; `reglage` porte aussi `dossier_corbeille` |
| `GET /api/boites/prereglages` | — | `prereglages` (IMAP générique, Proton Bridge : certificat obligatoire, et 12 fournisseurs aux valeurs lues ; par préréglage `id`, `nom_affiche`, `hote`, `port`, `tls`, `certificat_requis`, `note`, `auth`, `fige`, `hote_smtp`, `port_smtp`, `identifiant` (règle ou null), `consigne`, `prerequis`, `aide` (URL https ou null), `lu_le` ; contrat `connecteur-boite.md` § Préréglages), `domaines` (objet domaine → id de préréglage, `DOMAINES_PREREGLAGES`), `domaines_non_pris_en_charge` (liste : `outlook.*`, `hotmail.*`, `live.*`, `msn.com`), `aides` (Gmail, Outlook, Proton ; marquées non essayées), `motifs` (texte lisible), `coffre` (moteur en service) |
| `POST /api/boites` | `nom_affiche`, `adresse`, `prereglage`, `hote`, `port`, `identifiant`, `tls`, `fichier_ca`, `delai_s`, `dossier_corbeille` (facultatif, 1 à 200 caractères sans caractère de contrôle, vide = aucun ; nom EXACT d'un dossier du serveur, sert de corbeille au clic ET est refusé comme cible de toute règle `deplacer`), `mot_de_passe` (requis) | `{boite}` ; id tiré par le serveur (`imap-<10 hex>`) ; **422** `champ_inconnu`, `reglage_invalide` (« À corriger : <noms de champs> »), `mot_de_passe_invalide` (vide, > 4096, NUL, CR, LF) ; **503** `coffre_indisponible` |
| `POST /api/boites/tester` | `{id}` seul (boîte réglée, secret du coffre) OU le formulaire complet avec `mot_de_passe` | `{connexion: reussie, dossiers: n}` ou `{connexion: refusee, motif, detail}` ; liste des dossiers seulement (lecture) ; RIEN n'est enregistré ; mot de passe attendu ⇒ refus SANS connexion. **Tester l'envoi** : le même corps avec `envoi: true` ⇒ serveur SMTP de la boîte (`hote_smtp`, `port_smtp`, obligatoires, sinon `{connexion: refusee, motif: smtp_non_regle}`) : connexion, TLS (465 implicite, sinon STARTTLS exigé), `AUTH`, `QUIT` — **AUCUN message** (ni `MAIL`, ni `RCPT`, ni `DATA`) ; réponse `{connexion, serveur: "envoi", motif?, detail?}` ; non journalisé |
| `POST /api/boites/<id>/modifier` | sous-ensemble du formulaire ; `mot_de_passe` facultatif (absent = inchangé, SAUF changement d'hôte) | `{boite}` ; état remis à `pret` ; autre hôte IMAP ou autre identifiant : UIDVALIDITY et curseurs des dossiers oubliés, places des messages inconnues (rien supprimé ; toute action répond « relevez d'abord cette boîte » jusqu'à la relève suivante) ; **changement d'hôte IMAP ou SMTP** (sans `mot_de_passe` : le secret rangé est OUBLIÉ au coffre, état `erreur`, motif `mot_de_passe_attendu`, journal `boite_secret_oublie` (`motif: hote_change`) : aucune connexion ni authentification vers le nouvel hôte avant la ressaisie (`…/mot-de-passe`) ; avec `mot_de_passe` : le nouveau remplace l'ancien ; **404** si la boîte n'est pas réglable depuis la page ou est retirée |
| `POST /api/boites/<id>/mot-de-passe` | `{mot_de_passe}` seul | `{boite}` ; c'est la saisie du lancement en mode session |
| `POST /api/boites/<id>/retirer` | `{confirmation: "RETIRER"}` | `{retiree: true, secret_oublie}` ; secret oublié au coffre, réglage effacé, boîte `desactivee` ; la boîte sort aussi de la liste confiée à l'assistant (`ia_boites`) dans la même transaction, et si cette liste devient vide la prise est éteinte (`ia_active = 0`, journalisé) ; les copies locales des messages restent (« Tout effacer » les efface) ; RIEN sur le serveur |
| `POST /api/releve` | inchangé | une boîte au mot de passe attendu n'est PAS contactée : erreur `MotDePasseAttendu`, état `erreur`, motif `mot_de_passe_attendu` ; toute erreur de connexion pose un motif de la liste ; chaque erreur de niveau boîte (`{boite, erreur}` sans `dossier` ni `uid`) porte aussi `motif` (liste fermée) et `detail` (texte de `MOTIFS`), que la page affiche avec le nom de la boîte ; une connexion réussie (liste des dossiers lue) pose `boite_imap.connexion_reussie_le` |
| `POST /api/reglages` | ajout : `coffre` (`session` · `trousseau`, vaut au lancement suivant ; trousseau = essayé une fois à la main, pas par les tests), `releve_auto` (`0`, `5`, `15`, `30`, `60` minutes) | `GET` rend aussi `coffre_en_service` |

Relève à intervalle : c'est la PAGE ouverte qui appelle `POST /api/releve` (même chemin que le clic, § « Relève à
part »). « Tout effacer » oublie aussi les secrets des boîtes (`secrets_oublies`). `--boite-imap` du lanceur reste
refusé (un fichier ne porte jamais de mot de passe).

## Brouillons et envoi (`mail/brouillons.py`, `mail/connecteurs/envoi_smtp.py`)

Aucun changement de schéma (table `brouillon`, `jeton_action` nature `envoyer`, colonnes
`boite.hote_smtp` / `port_smtp` et table `reglage` existaient déjà). Texte brut seulement, **aucune pièce jointe sortante**.

**Brouillon** (forme rendue partout) : `{id, boite, de, en_reponse_a, destinataires, objet, texte, auteur, statut, cree_le,
destinataires_attendus, destinataire_change}`. `de` = l'adresse de la boîte (jamais lue dans une requête). `auteur` ∈
`utilisateur`, `regle`, `ia` (affiché « Vous », « Une règle », « L’assistant »). `destinataires_attendus` = `[expéditeur du
message d'origine]` pour un brouillon de règle ou de l'assistant en réponse, sinon `null` ; `destinataire_change` = vrai si
un tel brouillon n'a plus exactement ces destinataires (ni l'assistant ni une règle ne peuvent en choisir d'autres :
c'est une défense, montrée et bloquante, voir l'aperçu). Une adresse = `fullmatch` de `[^@\s<>",;()\[\]\\]{1,64}@[A-Za-z0-9.-]{1,190}`,
1 à 20 destinataires distincts ; objet ≤ 300 caractères ; texte ≤ 100 000 caractères ; `\r`, `\n`, `\0` refusés dans
l'objet et les adresses (**422** `brouillon_invalide`, `detail` = noms des champs) ; champ inconnu (dont `de`,
`pieces_jointes`, `cc`, `cci`) = **422** `champ_inconnu`.

| Route | Corps | Réponse / règle |
|---|---|---|
| `GET /api/brouillons?statut=` | `statut` ∈ `brouillon` (défaut), `envoye`, `abandonne`, `tous` (sinon **422**) | `{brouillons: [...], envoi: "desactive"\|"active"}`, 100 au plus, le plus récent d'abord |
| `GET /api/brouillons/<id>` | — | `{brouillon}` ; inconnu = **404** `brouillon_inconnu` |
| `POST /api/brouillons` | `{boite, destinataires, objet, texte}` | message neuf, `auteur = utilisateur` ; boîte inconnue ou désactivée = **422** ; `{brouillon}` |
| `POST /api/brouillons/repondre` | `{message}` | réponse pré-remplie : boîte du message, destinataire = son expéditeur, objet « Re: … » (sans doubler « Re: »), texte = ligne vide puis citation en texte (`Le <date>, <expéditeur> a écrit :` puis chaque ligne précédée de `> `, 200 lignes au plus) ; `auteur = utilisateur` ; message inconnu = **404** |
| `POST /api/brouillons/<id>/modifier` | `{boite?, destinataires?, objet?, texte?}` (au moins un) | statut `brouillon` seulement (**409** `brouillon_clos`) ; l'auteur reste celui d'origine (une règle ou l'assistant reste marqué) ; journal `brouillon_modifie` (`brouillon`, `empreinte`) ; `{brouillon}` |
| `POST /api/brouillons/<id>/abandonner` | `{}` | statut `abandonne` (rien n'est supprimé) ; **409** si déjà clos ; `{brouillon}` |
| `POST /api/brouillons/<id>/parti` | `{}` | brouillon `a_verifier` seulement (sinon **409** `pas_a_verifier`) ; statut `envoye`, `envoye_par = utilisateur`, aucun envoi ni copie ; journal `envoi_verifie_parti` ; `{brouillon}` |
| `POST /api/brouillons/<id>/pas-parti` | `{}` | brouillon `a_verifier` seulement (sinon **409** `pas_a_verifier`) ; `a_verifier` remis à 0, le brouillon redevient modifiable et envoyable ; journal `envoi_verifie_non_parti` ; `{brouillon}` |
| `POST /api/envois/apercu` | `{brouillon, destinataires_vus?: bool}` | réglage `envoi` ≠ `active` = **403** `envoi_desactive` ; brouillon clos = **409** ; sans destinataire, ou un champ qui ne passe plus la validation d'un brouillon saisi (adresse brute, liste, saut de ligne ; N5, = **422** `brouillon_invalide` ; boîte sans envoi (démonstration) = **409** `envoi_indisponible` ; boîte sans hôte SMTP = **409** `smtp_non_regle` ; `destinataire_change` vrai et `destinataires_vus` ≠ `true` = **409** `destinataire_change` (`detail` le dit) ; sinon `{brouillon, de, destinataires, objet, texte, taille, empreinte, jeton, expire_le, destinataire_change, destinataires_attendus}` ; `taille` = octets du message construit ; `empreinte` = sha256 de (boîte, de, destinataires, objet, texte, en_reponse_a) ; jeton de nature `envoyer`, 10 min, usage unique, lié à `sha256(envoyer\|brouillon\|empreinte)` |
| `POST /api/envois/<brouillon>/executer` | `{jeton, empreinte, adresse_retapee}` | ordre : réglage `envoi` (**403** `envoi_desactive`, jeton non consommé) → brouillon `brouillon` (**409**) → jeton consommé (absent, rejoué, expiré, autre brouillon ou autre empreinte = **403** `jeton_refuse`) → empreinte recalculée sur le brouillon COURANT égale à celle de l'aperçu (sinon **409** `brouillon_modifie`) → `adresse_retapee` égale au PREMIER destinataire (casse et espaces de bord ignorés ; sinon **422** `confirmation_fausse`) ; ces deux refus arrivent APRÈS la consommation : il faut un nouvel aperçu → envoi SMTP → statut `envoye`, `envoye_par = utilisateur` (seulement APRÈS l'acceptation du serveur ; échec = brouillon inchangé, journal `envoi_echec` avec `motif`, **502** `envoi_echoue`) ; destinataires revalidés juste avant l'envoi (**422** `brouillon_invalide`, rien ne part) ; **envoi refusé EN PARTIE** par le serveur (le message est parti vers les autres ⇒ statut `envoye` (le brouillon est CLOS : un nouveau clic ne renvoie rien), journal `envoi_partiel` (`refuses`: nombre), copie dans Envoyés tentée, puis **502** `envoye_en_partie` dont `detail` dit combien d'adresses ont été refusées ; `{envoye: true, brouillon, destinataires, copie_envoyes: "faite"|"non_faite", copie_dossier?, copie_motif?}` (voir « Copie dans Envoyés » : son échec ne change NI le statut `envoye` NI le code 200) |

Envoi SMTP (`mail/connecteurs/envoi_smtp.py`, SEUL fichier qui importe `smtplib` : exception déclarée dans les règles de test) : hôte et port = `boite.hote_smtp` / `port_smtp` (jamais déduits de l'hôte IMAP) ; port 465 = TLS implicite,
tout autre port = STARTTLS OBLIGATOIRE (absent = refus AVANT tout `AUTH`) ; certificat et nom vérifiés
(`ssl.create_default_context`, `fichier_ca` de la boîte s'il existe) ; identifiant = celui de la boîte IMAP, mot de passe
= la fonction de secret de la boîte (coffre), demandé au moment de `AUTH`, jamais gardé ; `MAIL`, `RCPT` (destinataires
validés), puis `DATA` (jamais `send_message`, qui relirait les en-têtes). Le brouillon passe `a_verifier` AVANT la
connexion ; refus net avant le contenu (connexion, `AUTH`, tous les `RCPT`, `DATA` sans 354, ou refus final) = `a_verifier`
remis à 0, **502** `envoi_echoue` ; coupure après le 354 = reste `a_verifier`, **502** `envoi_a_verifier`. Un brouillon
`a_verifier` refuse modifier, abandonner, aperçu et exécution (**409** `envoi_a_verifier`). 

**Copie dans « Envoyés »** : APRÈS l'acceptation SMTP ET l'écriture du statut `envoye`, le service
demande au connecteur IMAP de la boîte `copier_envoye(octets, contexte)` : le dossier de rôle `envoyes` (attribut
`\Sent`, sinon nom « Sent », « Sent Items », « Envoyés ») reçoit les MÊMES octets par `APPEND` avec le drapeau `\Seen` ;
aucun dossier n'est créé, rien n'est supprimé. Réussite ⇒ `copie_envoyes: "faite"`, `copie_dossier` ; échec ⇒
`copie_envoyes: "non_faite"`, `copie_motif` ∈ `dossier_envoyes_absent`, `mot_de_passe_attendu`,
`authentification_refusee`, `certificat_refuse`, `serveur_indisponible`, `erreur_connecteur` ; la page dit « Message
envoyé » puis, à part, « copie non faite (motif) ». Journal `envoi_copie_faite` (`brouillon`, `boite`, `dossier`) ou
`envoi_copie_echec` (`brouillon`, `boite`, `motif`). ⚪ Supposé, non mesuré : certains fournisseurs rangent déjà le
message envoyé par SMTP dans « Envoyés » (doublon possible) ; à trancher par après un essai réel.

Réglage `envoi` (`POST /api/reglages`) ∈ `desactive` (défaut, valeur absente comprise), `active` ; la page montre avant
le choix : « Luz Mail pourra envoyer un message en votre nom, seulement quand VOUS cliquez “Envoyer” puis retapez
l’adresse du destinataire. Ni l’assistant ni une règle ne peuvent envoyer. Un envoi ne se rattrape pas. »

Boîtes IMAP réglées depuis la page : `hote_smtp` (texte d'hôte) et `port_smtp` (1 à 65535) FACULTATIFS dans
`POST /api/boites` et `…/modifier` ; rendus dans `reglage`.

Journal : `brouillon_cree`, `brouillon_modifie`, `brouillon_abandonne`, `envoi_apercu`, `envoi_fait`, `envoi_refuse`,
`envoi_echec`, `envoi_copie_faite`, `envoi_copie_echec` (catégorie `envoi`, libellés français dans la page) avec les clés `brouillon`, `boite`, `destinataires`, `empreinte`, `taille`, `motif` ;
**jamais l'objet ni le texte, jamais un mot de passe ni un jeton**.

**Destinataire changé, côté page** : l'éditeur montre l'alerte ET une case « J'ai vu que le
destinataire a changé », NON cochée à l'ouverture et décochée à chaque frappe dans « À » ; la page n'envoie
`destinataires_vus: true` que si cette case est cochée (jamais d'office) ; non cochée ⇒ aucun aperçu demandé, la page le dit.
Un expéditeur relevé « Nom <adresse> » est rangé en adresse seule (`mail/mime.py`) et un brouillon de règle ou de
l'assistant prend l'ADRESSE SEULE de l'expéditeur : aucun faux « destinataire changé » (test).

Ni la prise IA (aucun outil d'envoi, test) ni une règle (`envoyer`, `repondre`, `transferer` refusés par le validateur)
n'atteignent ces routes ; un mail qui demande un transfert reste une donnée.

## Étiquettes reportées en libellés chez le fournisseur

| Route | Corps | Effet |
|---|---|---|
| `GET /api/boites/<id>/libelles` | — | `{boite, actif}` ; **404** boîte inconnue ou retirée |
| `POST /api/boites/<id>/libelles` | `{actif: bool}` | réglage PAR BOÎTE « Reporter mes étiquettes dans ma boîte », **éteint par défaut** (clé `libelles:<id>` de `reglage`) ; allumer = une connexion qui lit les capacités : serveur sans `X-GM-EXT-1` ⇒ **409** `libelles_non_pris_en_charge` (« Ce serveur ne gère pas les libellés : vos étiquettes restent dans Luz Mail. »), rien n'est enregistré ; serveur injoignable ⇒ **409** `serveur_injoignable` ; boîte sans connecteur IMAP ⇒ 409 `libelles_non_pris_en_charge` ; éteindre ne se connecte pas ; journal `boite_libelles` (`boite`, `actif`) ; `{boite, actif}` |

- Allumé : `etiqueter` / `retirer_etiquette` d'une passe (aperçu, jeton, clic — même chemin pour les étiquettes posées par
  une règle ou l'assistant) portent `libelle: true` jusqu'au connecteur ; l'annulation d'un tri (inverse
  `retirer_etiquette` / `etiqueter`) défait le mot-clé ET le libellé. Éteint : aucune commande de libellé (0).
- **Nom** : seulement une étiquette de l'utilisateur : posée par l'utilisateur (`auteur = utilisateur`), maintenant ou
  déjà sur un message ; sinon (nom venu d'une règle ou de l'assistant, donc possiblement d'un
  contenu de mail) l'étiquette reste locale, le libellé n'est PAS posé (journal `libelle_non_reporte`, motif `etiquette_neuve`).
- **Origine du nom** (remplace et précise le point ci-dessus ). Le motif `etiquette_neuve`
  existe pour qu'un nom que l'utilisateur n'a pas choisi (règle proposée par l'assistant, proposition de l'assistant,
  donc peut-être tiré d'un contenu de mail) ne crée jamais un libellé chez le fournisseur. Un seul prédicat décide,
  pour l'aperçu, l'application et « Reporter maintenant ». Reportables : (a) une étiquette posée à la main
  (route `POST /api/messages/<id>/etiquettes` ou opération groupée) ; (b) une étiquette posée par une règle dont
  `regle.auteur = utilisateur`, ou par une définition essayée depuis la page (`essai-N`, route `POST /api/tri/apercu`
  seulement), dans un tri que l'utilisateur confirme après aperçu — nom neuf compris ; pour `etiqueter` seulement (un
  `retirer_etiquette` de règle garde l'ancienne voie : nom déjà posé à la main ; précision écrite APRÈS le code). Jamais reportables : une
  proposition de l'assistant (ses opérations sont marquées `manuel` mais leur passe porte `proposition` : l'origine est
  lue sur la passe, pas sur `message_etiquette.auteur`), une règle `regle.auteur = ia` même activée par l'utilisateur,
  une étiquette `auteur = regle` dont aucune opération appliquée ne dit la règle (comptée, jamais reportée).
- **Nom refusé** : `libelle_permis` faux. Un nom accentué (« Été ») est reportable : il part encodé en UTF-7 modifié
  (`contrats/connecteur-boite.md` ; ⚪ noms accentués : à vérifier sur la vraie boîte). Nom refusé (réservé, corbeille,
  indésirables, espace, guillemet) posé par une règle ⇒ même chose, motif `nom_refuse` ; posé à la main ⇒ inchangé (opération en échec
  `action_refusee`).
- **Aperçu** d'un tri, d'un groupe ou d'une proposition, réglage allumé : champ `libelles` HORS de `operations` (l'empreinte
  ne change pas) = `{reportes: [{signe, etiquette}], non_reportes: [{etiquette, motif, operations}]}` (forme précisée APRÈS le code) ; la page dit « + libellé X dans
  votre messagerie » et « libellé non reporté : nom réservé ou non conforme (X) ». Réglage éteint : `libelles` absent.
- **Journal du connecteur** (fichier journal, jamais le contenu d'un message) : avant chaque `UID STORE ±X-GM-LABELS`,
  `imap_libelle_commande` (`commande` = `UID STORE <uid> +X-GM-LABELS (<nom tel qu'envoyé>)`) ; refus NO ou BAD d'un STORE ou de la
  lecture `UID FETCH (X-GM-LABELS)` ⇒ `imap_libelle_refuse` (`commande`, `reponse` = texte de la réponse du serveur,
  caractères de contrôle retirés, 200 caractères au plus) et l'opération n'est pas `appliquee`.
- Trace du libellé : `operation.libelle` = 1 seulement si un `±X-GM-LABELS` est
  réellement parti. Libellé déjà présent chez le fournisseur ⇒ 0 STORE, opération `appliquee`, trace 0, journal
  `libelle_deja_present` (passe, rang) ; l'annulation n'envoie donc `-X-GM-LABELS` que pour ce que Luz Mail a ajouté.
  Lecture de l'état d'avant impossible ⇒ opération en échec `action_refusee`, rien n'est posé. Libellé absent à la
  relecture qui suit la pose ⇒ opération en échec `libelle_refuse`, comptée aussi dans `libelles_refuses` du bilan
  d'application ; la page dit « N libellés refusés par votre messagerie », à part des autres refus. Vaut pour le tri ET pour
  « Reporter maintenant ». Une seule connexion par passe, lecture comprise.
- Réglage et trace :
  - `GET /api/boites` : champ `libelles` (bool) par boîte = le réglage enregistré ; lu en base, AUCUNE connexion.
  - **Trace** : chaque opération appliquée garde `libelle` (1 = le libellé a été posé ou retiré chez le fournisseur,
    colonne `operation.libelle`, migration additive). L'annulation suit CETTE trace, jamais le réglage du moment :
    réglage éteint entre-temps ⇒ le libellé est quand même retiré ; trace à 0 ⇒ aucune commande de libellé, même
    réglage allumé.
  - `POST /api/boites/<id>/libelles/reporter`, corps `{}` : aperçu de « Reporter maintenant les étiquettes déjà
    posées ». Réglage éteint ⇒ **409** `libelles_eteints`. Plan = une opération `etiqueter` (paramètres
    `{etiquette, report: true}`, état local inchangé) par couple (message de la boîte hors corbeille et indésirables,
    étiquette posée par l'utilisateur), ordre stable, **30 au plus** (`PASSE_IMAP_MAX`), le reste compté dans
    `restants`. Rend `{operations, empreinte, messages_touches, restants, passe, jeton, expire_le, phrase}` (`phrase` :
    « N messages recevront un libellé… ») ; rien à reporter ⇒ `passe: null`. Journal `libelles_report_apercu`
    (`passe`, `operations`, `empreinte`, `boite`). Confirmation = `POST /api/tri/<passe>/appliquer` (jeton,
    empreinte) ; une connexion par passe ; l'étiquette locale ne change jamais ; réglage éteint entre l'aperçu et la
    confirmation ⇒ l'opération est refusée (`action_refusee`), rien ne part. Annulation = routes du tri : retire
    les libellés posés, l'étiquette locale reste.
  - Plan de « Reporter maintenant » (précise le point ci-dessus) : couples dont l'origine
    est reportable (§ « Origine du nom »), règles de l'utilisateur comprises ; sans les couples DÉJÀ reportés (dernière
    opération appliquée et non annulée sur le couple = `etiqueter` d'une passe de report ; un tri avec trace 1 reste
    reproposable, le libellé lu déjà présent n'envoie aucun STORE ; cette exception écrite APRÈS le code) —
    sans quoi le clic suivant reprendrait les mêmes 30 ; sans les noms refusés. Champs ajoutés : `non_reportables`
    (nombre de couples écartés : nom refusé, origine assistant ou inconnue) ; la phrase dit « N restent » et le nombre
    d'écartés (« N étiquettes non reportées : nom réservé ou non conforme, ou origine non vérifiée. »).

## Suggestions de suppression

- Opérations groupées (`POST /api/groupe/apercu`, même voie que le tri : aperçu, jeton, journal, annulation) : `action`
  admet en plus `suggerer_suppression` (range dans le dossier `Suggestions de suppression`) et `remettre_en_place`
  (message de ce dossier seulement ; plan = `deplacer` vers le dossier d'où la DERNIÈRE suggestion appliquée l'a sorti,
  lu dans `operation.etat_avant`). Sans trace, le message est ÉCARTÉ (jamais envoyé
  en réception) ; l'aperçu le dit dans `ecartes: [{message_id, motif: "sans_trace_de_suggestion"}]`.
- Dossier qui existait avant le premier usage (aucune trace `dossier_suggestions` pour la boîte, dossier connu en base) :
  l'aperçu (groupe, tri, proposition) rend `avertissement: "dossier_suggestions_preexistant"` et `boites_a_confirmer`;
  `POST /api/tri/<passe>/appliquer` accepte `adopter_dossier_suggestions: true` (confirmation de l'utilisateur, une
  fois par boîte : la trace `adopte` est alors écrite). Sans elle, chaque opération concernée finit en `echec` motif
  `dossier_suggestions_preexistant` ; rien n'est déplacé. Le serveur vérifie aussi au geste (dossier apparu depuis la
  dernière relève : même refus).
- Page : un clic sur UN message (« Suggérer la suppression », « Remettre en place ») passe par le même aperçu et le
  même « Confirmer » que la sélection.
- Plafond de passe : `POST /api/tri/<passe>/appliquer` refuse (**422**
  `passe_trop_grande`, rien n'est appliqué, jeton consommé et noté) plus de 30 opérations non décochées vers une boîte
  IMAP, gardé depuis la connexion unique par passe (un LOGIN par passe). La page
  décoche d'office au-delà de 30 et le dit.
- Assistant : `suggerer_suppression` entre dans l'enum de `proposer_tri` (PROPOSE seulement) ; `remettre_en_place`
  n'y entre pas. Règles : `suggerer_suppression` entre au vocabulaire ; une règle naît inactive (inchangé).
- `GET /api/boites` : le dossier apparaît dans `dossiers` dès qu'il porte un message (règle inchangée).

## Relève à part : état et arrêt — SERVI

`POST /api/releve` ne fait plus attendre la page : la relève tourne dans un fil du serveur, les autres requêtes sont servies pendant ce temps.

| Point | Servi |
|---|---|
| Lancer | `POST /api/releve` `{boite?}` répond tout de suite **202** `{releve: "en_cours"}` ; boîte inconnue = **404** `boite_inconnue` ; une 2ᵉ demande pendant qu'une relève tourne = **409** `releve_en_cours` (une seule relève à la fois) |
| Lire l'état | `GET /api/releve/etat` → `{etat: "repos"\|"en_cours"\|"finie"\|"arretee", boite, dossier, recus, dossiers_faits, dossiers_total, debut, fin, resultat}` ; `recus` = nouveaux messages déjà écrits en base ; `dossier` = NOM du dossier en cours (jamais un objet ni un expéditeur) ; `dossiers_total` grandit à chaque boîte dont la liste des dossiers est lue ; `resultat` = la réponse d'avant (`{boites, nouveaux, erreurs, illisibles}`, plus `arretee: true` si arrêtée), `null` tant que `en_cours` |
| Arrêter | `POST /api/releve/arreter` `{}` → l'état ; le drapeau d'arrêt est lu avant chaque message, chaque dossier et chaque boîte : ce qui est écrit est gardé avec son curseur, la boîte reste `pret` avec `motif` `releve_incomplete`, `derniere_releve` n'avance pas, la relève suivante reprend au curseur (ni perte ni doublon) ; sans relève en cours : rien |
| Fil | sa PROPRE connexion SQLite (WAL, délai 5 s), ouverte et fermée par lui ; l'état de passe (natures annoncées) est propre au fil ; le lot d'un dossier est lu hors transaction, puis écrit par paquets de 25 messages, chacun avec le curseur, dans une transaction `BEGIN IMMEDIATE` : deux écritures s'attendent au lieu d'échouer (« database is locked ») ; un dossier neuf dont la première lecture échoue n'est pas gardé |
| Pendant une relève | les lectures sont servies ; `tri/<id>/appliquer`, `tri/<id>/annuler`, `corbeille/executer`, `envois/<id>/executer`, `boites` (créer, tester, modifier, mot de passe, retirer, libellés, report), `messages/<id>/etiquettes`, `assistant/propositions/<id>/accepter`, `donnees/effacer` = **409** `releve_en_cours` « Une relève est en cours : attendez sa fin ou arrêtez-la. » |
| Fermeture | signal ou Ctrl-C : `mail.lancer` demande l'arrêt et attend le fil 10 s au plus avant de fermer la base ; le connecteur ferme sa session par LOGOUT ; le secret n'est lu qu'à la connexion, comme avant |
| Page | le bandeau dit « Relève en cours : Réception, 120 messages reçus (3 dossiers sur 14) » (état relu chaque seconde), bouton « Arrêter » ; boutons « Relever » désactivés jusqu'à la fin ; la relève automatique suit le même chemin ; un 409 au lancement = la page suit la relève en cours |
| Journal | une ligne `releve` par relève (`nouveaux`, `erreurs`, et `interrompue: true` si arrêtée), jamais une ligne par message |

**Vue unifiée** : `GET /api/messages` SANS `dossier` (toutes les boîtes, ou une boîte) ne rend ni ne compte (`total`) les messages des dossiers de rôle `corbeille` / `indesirables` ni du `dossier_corbeille` réglé ; avec `dossier`, ce dossier est rendu tel quel. `GET /api/boites` : `messages` et `non_lus` de la boîte excluent ces dossiers ; le compte de chaque dossier (`dossiers[]`) est inchangé.
