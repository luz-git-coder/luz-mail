<!-- SPDX-License-Identifier: MIT -->
# Interface d'un connecteur de boîte — `version_contrat = 1`

Code de référence : `mail/connecteur.py` (classe abstraite `ConnecteurBoite`, objets `MessageBrut`, `Contexte`,
`verifier_declaration`). Implémentations : `mail/connecteurs/factice.py` (messages fictifs en
mémoire, aucun réseau) et `mail/connecteurs/imap_smtp.py` (IMAP sur TLS vérifié). Tests : `tests/contrats/test_connecteur_schema.py`.

## Déclaration (attributs de classe)

| Attribut | Règle |
|---|---|
| `identifiant` | `^[a-z0-9_]{2,40}$` ; V1 : `factice`, `imap_smtp` ; V2 : `gmail_oauth`, `microsoft_oauth` |
| `nom_affiche` | texte non vide |
| `version_contrat` | `1` |
| `protocole` | `factice`, `imap`, `jmap` (plus tard) |
| `capacites` | drapeaux `Capacite` : `LIRE` (obligatoire), `MARQUER`, `DEPLACER`, `BROUILLON_SERVEUR`, `ENVOYER`, `CORBEILLE` |
| `rythme_max_par_minute` | entier de 1 à 60 (requêtes au serveur) |

`verifier_declaration(classe)` rend la liste des erreurs ; le service refuse un connecteur dont la liste n'est pas vide.

## Méthodes

| Méthode | Rend | Règle |
|---|---|---|
| `dossiers(contexte)` | `[Dossier(nom, role, uidvalidity)]` | lecture seule |
| `relever(dossier, depuis_uid, contexte)` | itérable de `MessageBrut` | lecture seule ; `UID` strictement > `depuis_uid`, croissants ; 500 messages au plus par appel (le service rappelle tant qu'il en reçoit 500) ; si `contexte.extra['uidvalidity_attendue'][dossier]` est donnée et diffère de celle du serveur : `UidvaliditeChangee`, rien n'est relevé |
| `appliquer(operation, contexte)` | `None` ou `Emplacement` | répercute UNE opération réversible ; seulement si la capacité est déclarée ; appelée par le service APRÈS le jeton d'application ; forme de `operation` ci-dessous |
| `envoyer(apercu, jeton, contexte)` | `Preuve` | capacité `ENVOYER` ; le service vérifie et consomme le jeton AVANT l'appel |
| `copier_envoye(octets, contexte)` | `{dossier}` | `imap_smtp` seulement : `APPEND` des octets DÉJÀ envoyés dans le dossier de rôle `envoyes`, drapeau `\Seen` ; aucun dossier créé ; dossier absent = `ActionRefusee` ; appelé par le service APRÈS l'envoi accepté, jamais par une règle ni par la prise IA |
| `corbeille(message, jeton, contexte)` | `Preuve` | capacité `CORBEILLE` ; jeton déjà consommé par le service (vide : `ActionRefusee`) ; cible = `dossier_corbeille` du réglage, sinon le dossier ANNONCÉ `\Trash` par le serveur — un dossier dont le rôle n'est deviné que par son nom est refusé ; `UID MOVE` seulement (sans `MOVE` : refus) ; preuve `{dossier_origine, uid, dossier_cible, uid_cible}` (`uid_cible` = COPYUID si UIDPLUS, sinon `None`) ; jamais `EXPUNGE`, `STORE \Deleted` ni `CLOSE` |

Une méthode non déclarée par la capacité lève `ActionRefusee`.

## Opération passée à `appliquer`

Un `dict` : `{action, parametres, boite, dossier, uid, uidvalidity, message_id}`.

| Clé | Règle |
|---|---|
| `action` | `marquer_lu`, `marquer_non_lu`, `drapeau`, `retirer_drapeau` (capacité `MARQUER`) ; `deplacer`, `archiver`, `desarchiver` (capacité `DEPLACER`) ; IMAP seulement : `etiqueter`, `retirer_etiquette` (mot-clé ASCII). Toute autre action : `ActionRefusee`. `deplacer` / `desarchiver` vers un dossier de rôle `corbeille` ou `indesirables` (lu sur le serveur, ou `dossier_corbeille` du réglage) : `ActionRefusee` AVANT tout `MOVE` |
| `parametres` | `deplacer` : `{dossier}` (cible) ; `desarchiver` : `{dossier}` = dossier d'origine, tiré par le service de `etat_avant` (sert au connecteur IMAP, ignoré par le factice) ; étiquettes : `{etiquette}` |
| `boite`, `dossier` | identifiant de la boîte, dossier où le service croit le message |
| `uid` | UID connu dans ce dossier ; `None` s'il est inconnu (déplacé sans UID rendu). Le connecteur peut alors retrouver le message par `message_id` (factice) ou lève `ErreurConnecteur` (IMAP : le service relève, puis on re-simule) |
| `uidvalidity` | celle que le service a lue pour ce dossier ; inconnue : le service refuse avant d'appeler le connecteur (« relevez d'abord cette boîte »), corbeille comprise ; le connecteur IMAP la refuse aussi (`ActionRefusee`, aucune commande) ; écart avec le serveur : `UidvaliditeChangee` |
| `message_id` | en-tête Message-ID, ou `None` |

**Emplacement rendu** (`deplacer`, `archiver`, `desarchiver` quand le message change de dossier) : `{dossier, uid, uidvalidity}`,
`uid` = nouvel UID s'il est connu (IMAP : réponse `COPYUID` d'UIDPLUS), sinon `None`. Le service l'écrit en base dans le
même point de sauvegarde. Sans `uid`, la relève suivante retrouve le message par son Message-ID ; un message SANS
Message-ID ne se déplace pas par IMAP si le serveur ne rend pas d'UID (refus `ActionRefusee` avant le geste) : il serait doublé.

Sémantique d'`archiver` : drapeau local pour le factice ; déplacement vers le dossier de rôle `archive` (ou
`Reglage.dossier_archive`) pour IMAP. `desarchiver` le ramène dans `parametres.dossier`. Un dossier d'archive qui est une
corbeille ou des indésirables (nom usuel, `dossier_corbeille`, ou `\Trash` / `\Junk` annoncé) : refusé par `verifier_reglage`
pour le nom, et `ActionRefusee` avant tout `MOVE` à l'exécution.

## Une passe = une connexion

- **Méthode facultative** `passe()` : gestionnaire de contexte (`with connecteur.passe(): …`). Pendant le bloc, les
  appels `appliquer` et `corbeille` DU MÊME FIL d'exécution partagent UNE connexion : ouverte au premier appel (rien
  n'est ouvert si la passe n'a aucune opération), un seul LOGIN, LIST lu une fois puis gardé (relu une fois après un
  `CREATE`, que le dossier des suggestions exige). `relever`, `dossiers` et `copier_envoye` n'utilisent jamais la
  connexion d'une passe. Un connecteur sans `passe()` (le factice) garde une connexion par appel : le service le tolère.
- **Fermeture** : à la sortie du bloc, toujours `LOGOUT` (jamais `CLOSE`), y compris sur exception.
- **Échec d'une opération** (refus, message absent, conflit) : la connexion reste ; chaque opération garde son statut.
- **Connexion perdue** (coupure, délai, réponse illisible) **ou LOGIN refusé** : la connexion de la passe est marquée
  morte ; les appels suivants lèvent `OperationNonTentee` SANS se reconnecter (jamais un second LOGIN dans la passe,
  donc jamais 30 essais de mot de passe sur un vrai compte) ; le service note leur motif `serveur` et rien n'est noté
  appliqué. Une opération dont la commande est partie sans réponse revient en arrière en local ; la relève suivante
  dit où est le message.
- Le service ouvre une passe par boîte IMAP touchée dans `tri_appliquer`, `tri_annuler`, `corbeille_executer`.

## Libellés du fournisseur

- `libelles_annonces(contexte)` → `bool` : une connexion, `X-GM-EXT-1` dans les capacités relues APRÈS le LOGIN.
- Connecteur FACTICE (démonstration) : options du constructeur, toutes éteintes par défaut —
  `libelles` (annonce les libellés ; `etiqueter` / `retirer_etiquette` avec `libelle: true` notés en mémoire),
  `dossiers_annonces` (`((nom, rôle), …)`, par exemple corbeille et indésirables), `corbeille` (capacité `CORBEILLE`,
  `corbeille()` déplace en mémoire vers le dossier annoncé `corbeille`). Aucun réseau.
- `appliquer({action: 'etiqueter' | 'retirer_etiquette', libelle: true, …})` : À LA PLACE du mot-clé (le service
  n'envoie aucun mot-clé pour une étiquette), `UID STORE <uid> +X-GM-LABELS (<nom>)` ou `-X-GM-LABELS (<nom>)`. Seulement les formes `+` et `-` : la forme sans
  signe (REMPLACER la liste) pourrait retirer `\Inbox`, donc déplacer : jamais envoyée. Aucun `MOVE`, `COPY`, `CREATE`
  ni `\Deleted` sur ce chemin.
-) : avant tout `+X-GM-LABELS`, lecture de l'état d'avant par
  `UID FETCH <uid> (X-GM-LABELS)` (⚪ syntaxe et forme de réponse à vérifier sur la vraie boîte ; le faux serveur de
  `tests/imap/` répond `* n FETCH (UID u X-GM-LABELS (…))`), sur la MÊME connexion que la passe. Libellé déjà présent
  (comparé SANS la casse : la casse chez le fournisseur est ⚪, on prend le choix qui ne peut rien retirer) ⇒ AUCUN
  STORE, `appliquer` rend `{libelle_deja_present: true}`. Réponse refusée, illisible ou sans ce message ⇒
  `ActionRefusee`, aucun STORE (on ne pose pas sans savoir). `-X-GM-LABELS` part sans lecture : le service ne
  l'envoie que pour un libellé que Luz Mail a réellement ajouté (trace `operation.libelle`).
- `Dossier.annonce` (bool, défaut faux) : vrai si le rôle vient d'un attribut annoncé par le
  serveur (`\Trash`, `\Junk`, …), faux s'il n'est deviné que par le nom. Le factice : vrai pour ses `dossiers_annonces`.
- Tout est vérifié AVANT la première commande STORE : capacité `X-GM-EXT-1` (sinon `ActionRefusee`, rien n'est posé) ;
  nom de 1 à 60 caractères : `[A-Za-z0-9_.-]` ou caractère imprimable non ASCII (ni `\`, ni guillemet, ni espace, ni
  caractère de contrôle ; `libelle_permis`), au moins une lettre ou un chiffre, pas un nom réservé du fournisseur (boîte de réception, envoyés, brouillons, important, suivis, tous les
  messages…), pas un nom de corbeille ou d'indésirables (`regles.dossier_interdit`, après NFC). Envoi : un atome ASCII
  part tel quel (forme essayée sur une vraie boîte) ; tout autre nom part en NFC, encodé en UTF-7 modifié (RFC 3501
  § 5.1.3, `mutf7_encoder`) entre guillemets, `\` et `"` échappés (`libelle_envoye`). Lecture : chaque nom rendu par
  `X-GM-LABELS` est décodé (`mutf7_decoder`) puis comparé en NFC sans la casse.
- Après chaque `+X-GM-LABELS` répondu OK : relecture `UID FETCH <uid> (X-GM-LABELS)` sur la même connexion. Libellé
  absent ⇒ journal `imap_libelle_absent` (`commande`) et `ActionRefusee` de motif `libelle_refuse` (le service compte
  l'opération en échec, `libelle_refuse`, trace 0). Relecture refusée ou illisible ⇒ `ServeurIndisponible` (résultat
  inconnu : le service la met « à rapprocher »).
- ⚪ **À vérifier sur la vraie boîte** (rien d'affirmé de
  mémoire) : syntaxe exacte acceptée par le serveur, création implicite d'un libellé absent, noms accentués (forme encodée
  acceptée et rendue par le fournisseur : à vérifier sur la vraie boîte), réponse quand le libellé n'existe pas.
- Journal : `imap_libelle_commande` (`commande`) avant chaque STORE de libellé ;
  `imap_libelle_refuse` (`commande`, `reponse` ≤ 200 caractères, sans caractère de contrôle) sur une réponse NO (le
  texte rendu) ou BAD (exception `imaplib`, son texte) d'un STORE ou de la lecture. STORE refusé ⇒ `ErreurConnecteur` ;
  lecture refusée ⇒ `ActionRefusee` (inchangé).

## Contexte

`Contexte(hotes_permis, secret, journal, extra)` est fabriqué par le service, boîte par boîte : `hotes_permis` = hôte du
réglage, `secret` = fonction injectée au lancement (jamais une valeur gardée ; essais : variable d'environnement),
`journal` = compteurs seulement, `extra['uidvalidity_attendue']` = `{dossier: entier}`.

## `MessageBrut` (ce que rend `relever`)

`uid` (entier > 0), `dossier`, `message_id`, `date_envoi` (ISO 8601 avec fuseau), `expediteur` (adresse), `destinataires`
(liste), `objet`, `texte` (texte réduit, ≤ 64 Kio, HTML déjà converti en texte), `liste_id`, `list_unsubscribe`,
`pieces_jointes` (tuple de triplets `(nom, type, taille)` : jamais le contenu ; le service les écrit en base et les sert en `{nom, type, taille}`), `lu`, `drapeau`.
`empreinte_complete` : sha256 du message lu (au plus les 2 Mio que lit la relève), calculé sur les en-têtes From,
Sender, Reply-To, To, Cc, Bcc, Subject, Date, Message-ID, In-Reply-To, References, List-Id, List-Unsubscribe (valeur
brute) et sur chaque partie décodée (type, nom, contenu, pièces jointes comprises) ; ni l'encodage de transport ni les
en-têtes de trace n'y entrent : le même message rangé dans plusieurs dossiers garde la même empreinte. `None` si le
connecteur ne la calcule pas.

Une fiche est reconnue par son Message-ID, son expéditeur, son objet, sa date, ses pièces jointes, l'empreinte de son
contenu gardé et son empreinte complète (une empreinte complète vide, d'un côté ou de l'autre, ne compte pas). Changer
l'analyse des messages (`mail/mime.py`) change ces empreintes : chaque fiche serait recréée à la prochaine relecture
depuis 0. Un tel changement se relit, et demande une migration qui fait relire les dossiers.
`MessageBrut.verifier()` rend la liste des erreurs (champs manquants, tailles).

## Ce que le connecteur NE fait PAS

- Il ne touche ni la base ni le disque : il rend des objets, le service écrit.
- Il ne lit ni n'écrit aucun secret lui-même : `contexte.secret()` lui rend le mot de passe ou le jeton depuis le
  trousseau, au moment de la connexion, et il ne le garde pas.
- Il n'ouvre aucune connexion hors des hôtes de la boîte (`contexte.hotes_permis`).
- Il n'interprète jamais le contenu d'un message (donnée, § 9 de la SPEC).

## Exceptions

- `MotDePasseNonAccepte` (sous-classe d'`AuthentificationRefusee`, `motif = 'mot_de_passe_non_accepte'`) :
  le serveur annonce `LOGINDISABLED` (lu APRÈS TLS / STARTTLS). En IMAP (RFC 3501 § 6.2.3), la commande LOGIN est permise
  sauf `LOGINDISABLED`, et le connecteur n'utilise que LOGIN : « aucun mode par mot de passe annoncé » ≡ `LOGINDISABLED`.
  Un serveur sans `AUTH=PLAIN` n'est donc PAS refusé. Levée AVANT d'appeler `contexte.secret()` : aucune commande LOGIN
  ni AUTHENTICATE ne part. Point d'entrée prévu pour une future connexion par le compte du fournisseur.

`ErreurConnecteur` (base), `AuthentificationRefusee` (mot de passe ou jeton refusé : la boîte passe en `erreur`,
aucune nouvelle tentative automatique), `HoteInterdit`, `ActionRefusee`, `ServeurIndisponible` (coupure pendant la commande : résultat inconnu), `OperationNonTentee` (sous-classe de `ServeurIndisponible` : rien n'est parti).
`UidvaliditeChangee(dossier, attendue, trouvee)` (dans `mail/connecteur.py`) : les UID connus du dossier ne valent plus ;
le service les oublie et relève depuis 0. Le service rattrape TOUTE exception d'un connecteur (pas seulement
`ErreurConnecteur`) : il n'en garde que le nom du type, l'opération passe en `echec`, la passe reste annulable.

## Préréglages des fournisseurs

Table `PREREGLAGES` de `mail/connecteurs/imap_smtp.py` = la seule source des réglages proposés. Chaque fournisseur
y porte des valeurs **lues** sur sa page d'aide officielle ; une valeur non lue n'est pas écrite : le champ reste à l'utilisateur.

- Clés d'un préréglage de fournisseur : `nom_affiche`, `hote`, `port`, `tls` (IMAP), `fichier_ca` = None, `smtp` =
  (hôte, port) du serveur d'envoi (le mode se déduit du port dans `envoi_smtp` : 465 = TLS implicite, sinon STARTTLS
  EXIGÉ), `identifiant` = règle du nom d'utilisateur IMAP (`'adresse'` | `'partie_locale'` | `'a_saisir'`),
  `identifiant_smtp` (facultatif, `'adresse'` : l'envoi s'identifie avec l'adresse entière), `consigne` (mot de
  passe), `prerequis` (ou None), `aide` (URL `https://` de la page lue), `lu_le` (`AAAA-MM-JJ`), `note`.
- Tous restent des boîtes IMAP par mot de passe (`auth` absent = `'mot_de_passe'`, `fige` absent = modifiables dans
  « Réglages avancés »). Aucun préréglage n'est figé dans cette version (`fige` reste lu par la page).
- Ids : `fastmail`, `free`, `gandi`, `gmail`, `gmx`, `icloud`, `infomaniak`, `laposte`, `orange`, `ovh_mx_plan`,
  `yahoo`, `zoho` (12). Jamais proposés : AOL, SFR, Bouygues Telecom, Zoho centre UE, OVH E-mail Pro / Exchange
  (valeurs non lues à la source) ; un test le vérifie (`tests/prereglages/`).
- Nom d'utilisateur : rempli par le serveur s'il est vide et que la règle est `adresse` ou `partie_locale` (partie
  avant le @) ; `a_saisir` (Gmail, GMX : forme non dite par la page) = l'utilisateur le saisit, sinon refus
  `reglage_invalide` (identifiant).
- Page (après le premier essai réel) : le nom de connexion n'est plus demandé à part. La page
  l'ENVOIE toujours explicitement (contrat HTTP inchangé) : adresse complète par défaut, partie avant le @ pour la
  règle `partie_locale` ; pour `a_saisir`, l'adresse complète est PROPOSÉE (modifiable dans « Réglages avancés » ;
  Gmail : adresse complète essayée avec un vrai compte ; GMX : non essayé). La règle serveur ne change
  pas (`a_saisir` reste : la page d'aide lue ne dit pas la forme).
- `DOMAINES_PREREGLAGES` (à côté de `PREREGLAGES`) : domaine d'adresse (minuscules) → id de préréglage, SEULEMENT les
  domaines rattachés sans doute : `gmail.com`, `googlemail.com` → `gmail` ; `orange.fr`, `wanadoo.fr` → `orange` ;
  `free.fr` → `free` ; `laposte.net` → `laposte` ; `icloud.com`, `me.com`, `mac.com` → `icloud` ; `yahoo.fr`,
  `yahoo.com` → `yahoo` ; `gmx.com` → `gmx` ; `fastmail.com` → `fastmail` (rattachement *déduit* : le rapport
  `PREREGLAGES-FOURNISSEURS.md` donne les serveurs, pas les domaines d'adresse ; `gmx.fr` laissé à « Autre » faute de
  source pour son serveur). Chaque id existe dans
  `PREREGLAGES` (test). `DOMAINES_NON_PRIS_EN_CHARGE` : `outlook.*`, `hotmail.*`, `live.*` (le libellé puis une
  extension de pays ou générique, ex. `outlook.fr`, `hotmail.co.uk`) et `msn.com` : la page affiche l'explication
  « non pris en charge » dès l'adresse saisie et n'envoie aucun essai ni ajout.
- `identifiant_envoi(reglage, adresse)` : identifiant passé au serveur d'envoi (iCloud : adresse entière ; sinon
  l'identifiant IMAP). Utilisé par « Tester l'envoi » ; l'envoi d'un brouillon (`mail/brouillons.py`) doit l'utiliser
  aussi (à faire).
- Base : le CHECK `boite_imap.prereglage` liste tous les ids de `PREREGLAGES` (test d'égalité) ; une base dont le CHECK
  n'en contient pas tous est recréée au lancement par `services.migrer_prereglage` (comparaison d'ENSEMBLES).

### Base existante
- (`services.Services._ouvrir`) : (1) une base dont `meta.version_contrat` n'est pas la version
  attendue est refusée (`ErreurVersion`) AVANT toute écriture (lecture seule `immutable`, ni `-wal` ni `-shm` créés,
  octets inchangés) ; (2) si la base doit être mise à niveau (colonne manquante ou CHECK `prereglage` incomplet), Luz
  Mail en fait d'abord une copie par l'API `backup` de SQLite dans `<base>.avant-migration-<AAAAMMJJ-HHMMSS>` (créée
  en 0600, jamais écrasée) et vérifie qu'elle est identique au sens « mêmes lignes dans chaque table » (`iterdump`
  comparé) ; copie impossible ⇒ lancement refusé ; (3) la recréation de `boite_imap` reste une transaction : une
  coupure simulée par exception au milieu laisse la base d'avant intacte (un vrai arrêt brutal du processus : ⚪).
- « Tout effacer » retire aussi ces copies (motif de nom fermé, contrat `http-routes.md`).
- **Type retiré** : une base qui porte une boîte au préréglage `microsoft_oauth` (connexion par le compte Microsoft,
  retirée de la version publiée) est refusée comme une base d'une autre version (`ErreurVersion`, message clair),
  dans la même lecture `immutable`, sans rien modifier. Une base dont le CHECK liste encore `microsoft_oauth` sans
  boîte de ce type s'ouvre telle quelle (le CHECK n'est recréé que s'il lui MANQUE un préréglage).
- **(journal `-wal` non intégré)** : la lecture `immutable` ignore le `-wal`. Si un `<base>-wal` non vide existe
  (arrêt brutal), la version et le type retiré sont lus dans une COPIE du fichier principal et du `-wal`, faite dans un
  dossier temporaire privé créé à côté de la base (`.verification-wal-*`, 0700, fichiers 0600) que SQLite rejoue, puis retirée fichier par fichier ; les fichiers
  d'origine (base, `-wal`, `-shm`) restent identiques octet pour octet. Une ligne fautive (version d'une autre
  version, boîte d'un type retiré) présente seulement dans le `-wal` est donc refusée comme dans le fichier principal ;
  une base saine dont le `-wal` ne porte que des lignes valides s'ouvre. Copie impossible ⇒ lancement refusé
  (`ErreurVersion`). Sans `-wal` non vide : la lecture `immutable` seule, inchangée.
- **Preuves** : `tests/stockage/test_migration_base.py`, `tests/stockage/test_effacer_copies.py`,
  `tests/integration/test_garanties.py` (plancher TLS 1.2, lien d'aide `https://`, trousseau non lu pour un
  affichage).

## Libellés façon Gmail, dossiers non sélectionnables, échecs par dossier

Constat de départ (mesuré sur une vraie boîte Gmail, 459 messages) : 458 messages rangés dans `[Gmail]/Tous les
messages`, 0 en réception ; « erreurs 1 » sans nom ; `Deleted Messages` de rôle « autre » ; 13 dossiers en base pour
« 14 dossiers vus ».

**`Dossier.nature`** (champ ajouté, défaut `reel`) : `reel` | `tout` | `virtuel`. Lu par le connecteur IMAP dans les
attributs de LIST : `\All` ⇒ `tout` (rôle `archive`) ; `\Flagged` ou `\Important` ⇒ `virtuel` (rôle `autre`) ; sinon
`reel`. La définition de ces attributs vient de la demande (RFC 6154 non relue ici, ⚪ ; `\Important` n'y est pas
sourcé). La colonne `dossier.nature` est ajoutée à une base existante par `ALTER TABLE` gardé par `PRAGMA table_info`.

**Dossier où un message est rangé** (un message = UNE ligne, clé `message_id` dans la boîte) :
- R1 un dossier `tout` ou `virtuel` ne prend JAMAIS un message déjà rangé dans un dossier `reel` ;
- R2 boîte « à libellés » (elle a au moins un dossier `tout`) : un message rangé en `reception` n'est pris par aucun
  autre dossier ; ailleurs, le dernier dossier `reel` vu l'emporte (comme avant : c'est ainsi qu'un déplacement fait
  par un autre logiciel est suivi) ;
- R3 le résultat ne dépend pas de l'ordre de LIST pour le couple réception / « tout » (testé dans les deux ordres) ;
  entre deux libellés `reel`, le dernier vu l'emporte : l'ordre de LIST décide) ;
- R4 un message rangé dans un dossier `tout` est dit archivé (`archive` vrai dans la vue) ;
- R5 base d'avant : une ligne `dossier` sans nature (NULL, base d'une version antérieure) d'un dossier `reel` OU `tout`
  est relevée UNE fois depuis l'UID 0 ; les messages déjà connus sont reconnus par leur Message-ID et rangés selon
  R1-R2 ; 0 ligne ajoutée.) : la relève garde EN MÉMOIRE la nature annoncée de
  tous les dossiers listés (la nature ne s'écrit en base que dans la transaction de SON dossier : une relève
  interrompue laisse R5 à refaire pour les autres) ; `_peut_prendre` la lit pour un dossier encore sans nature en
  base : un message que l'ancien code avait rangé
  dans un dossier devenu `virtuel` (« Important », « Suivis ») est donc repris par la réception ou par « tout »
  (archivé), quel que soit l'ordre de LIST. Un dossier `virtuel` n'est pas relu depuis 0 (son rang l'empêche de
  prendre). Après UNE relève : aucun message à Message-ID rangé dans un `virtuel` s'il est aussi dans un `reel` ou un
  `tout`. Coût dit : la réception, les dossiers réels et « tout » sont relus une fois.
- Limite : un message SANS Message-ID vu dans deux dossiers donne deux lignes (repli inchangé) ⚪ ; un message retiré
  de la réception par un autre logiciel de Gmail reste en réception chez Luz Mail (aucune détection des retraits) ⚪.

**Sortir un message d'un dossier `tout` ou `virtuel`** (`desarchiver`, `deplacer`) : `UID COPY` (RFC 3501), jamais
`UID MOVE` ni `\Deleted` : une copie ne supprime rien. L'effet exact chez Gmail (pose du libellé) ⚪ à vérifier sur
la vraie boîte. `archiver` reste un `UID MOVE` vers le dossier d'archive (depuis un dossier `reel`).

**Dossier d'un rôle** (`_dossier_de_role`) : le rôle annoncé par un attribut du serveur prime sur le rôle deviné
par le nom (`[Gmail]/Corbeille` `\Trash` avant `Trash`).

**Dossiers non sélectionnables** : `\Noselect` et `\NonExistent` ne sont pas rendus par `dossiers()` ; ils ne
comptent ni dans la relève, ni dans « dossiers vus », ni en erreur.

**Échec d'un dossier** : l'entrée d'erreur porte `{boite, dossier, erreur, motif, detail}` ; `motif` = liste fermée
(`dossier_non_releve`, ou celui de `motif_de`), `detail` = son texte ; jamais le texte de l'exception. Le journal
`releve` porte `erreurs` (nombre) et, par dossier en échec, une ligne `releve_dossier_echec` {boite, dossier, motif}.

**Noms usuels (repli seulement)** : comparés en NFC + `casefold` ; corbeille : `trash`, `corbeille`, `deleted
messages`, `deleted items`, `gelöschte elemente`, `éléments supprimés`… ; indésirables : `junk-e-mail`, `junk e-mail`,
`spam`… ; un sous-dossier d'une corbeille ou des indésirables est refusé comme cible de `deplacer`.

## Dossier « Suggestions de suppression »

Règle : Luz Mail ne supprime JAMAIS un message. L'action `suggerer_suppression` (sans paramètre) range le message dans
un dossier de la boîte, `DOSSIER_SUGGESTIONS` = `Suggestions de suppression` (constante de `mail/regles.py`) ;
le nom anglais `Deletion suggestions` (`DOSSIERS_SUGGESTIONS`) sert si l'interface est en anglais à la création ;
l'utilisateur supprime lui-même, s'il le veut, depuis sa messagerie habituelle.

- **Nom sur le fil** : le nom n'a que des caractères ASCII imprimables (0x20 à 0x7E, sans `&`) : l'UTF-7 modifié de
  RFC 3501 § 5.1.3 (déjà appliqué par `mutf7_encoder`) le laisse identique ; il contient des espaces, il part donc en
  chaîne entre guillemets (`_guillemets`) : `"Suggestions de suppression"`. Preuve : comparaison octet pour octet dans
  le journal du faux serveur, pas une citation de mémoire. Dossier au niveau racine (aucun délimiteur dans le
  nom) : ni la corbeille, ni sous elle. Un serveur qui n'accepte pas un dossier à la racine (espace de noms
  `INBOX.`) refuse le `CREATE` : l'opération échoue, rien n'est déplacé (⚪ à vérifier sur la vraie boîte).
- **Création au premier usage, seulement dans ce chemin** : `appliquer({action: 'suggerer_suppression'})` lit LIST ;
  dossier absent ⇒ `CREATE "Suggestions de suppression"` (RFC 3501 § 6.3.3) UNE fois, puis nouveau LIST qui EXIGE sa
  présence (sinon `ErreurConnecteur`, rien n'est déplacé) ; dossier présent ⇒ aucun `CREATE`. `appliquer` n'est
  appelé qu'après le clic « Appliquer » (jeton) : aucun `CREATE` pendant la relève, `dossiers()`, « tester »,
  l'aperçu ou une proposition de l'assistant. `deplacer` garde sa règle : dossier absent = `ActionRefusee`, aucune
  création.
- `_refuser_role_interdit` s'applique au nom : un dossier existant de ce nom marqué `\Trash` / `\Junk`, ou
  égal au `dossier_corbeille` réglé, est refusé AVANT tout `CREATE` ou `MOVE`. Le service refuse aussi si la base
  connaît ce nom avec un rôle corbeille / indésirables.
- **Geste** : celui de `deplacer` : depuis un dossier `reel` (réception comprise), `UID MOVE` (RFC 6851) ; depuis un
  dossier `tout` (« Tous les messages ») ou `virtuel`, `UID COPY` (RFC 3501 : rien n'est retiré de la source). Sans
  `MOVE` annoncé : refus (aucun repli `COPY` + `\Deleted`). Rendu : l'emplacement `{dossier, uid, uidvalidity}`.
- **Annulation** (service) : inverse = `deplacer` vers `etat_avant.dossier` (`UID MOVE` depuis le dossier des
  suggestions, qui est `reel`) ; même chemin qu'un `deplacer` annulé. Façon Gmail, depuis « Tous » : l'aller est un
  `UID COPY`, le retour un `UID MOVE` vers « Tous » ; l'effet exact des libellés chez Gmail (le message garde-t-il
  ou non le libellé ; un doublon apparaît-il) est ⚪ à vérifier sur la vraie boîte : le faux serveur ne simule pas
  les libellés.
- **Forme en base** (le CHECK de `operation.action` ne se migre pas) : une suggestion
  s'ENREGISTRE comme `deplacer` vers `Suggestions de suppression` (`regles.operation_en_base`) ; le service la rend
  au connecteur sous le nom `suggerer_suppression` (seul chemin qui crée le dossier). Conséquence dite : un
  `deplacer` dont la cible est EXACTEMENT ce nom vaut une suggestion (même dossier, même création au premier usage) ;
  vers tout autre dossier absent, `deplacer` reste refusé sans création.
- **Dossier qui existait avant)** : trace en base, table
  `dossier_suggestions (boite_id, origine IN ('cree','adopte'), le)`. Le service passe `adoption_permise` (booléen)
  dans l'opération `suggerer_suppression` : vrai si la boîte a une trace, ou si l'utilisateur a confirmé l'adoption à
  l'application. Connecteur : dossier PRÉSENT au LIST et `adoption_permise` faux ⇒ `ActionRefusee` motif
  `dossier_suggestions_preexistant`, ni CREATE ni MOVE ; CREATE fait ⇒ la place rendue porte `cree: true`. Le service
  écrit la trace (`cree` si le connecteur l'a créé, sinon `adopte`) dans la transaction de l'opération. Aucune trace
  n'est déduite du journal : une base où une version d'avant a déjà utilisé ce dossier demandera UNE confirmation.
- **Remettre en place** : seulement un message qui porte la trace d'une suggestion appliquée (`operation.etat_avant`
  d'un `deplacer` vers ce dossier) ; sans trace, le message est écarté de l'aperçu (motif `sans_trace_de_suggestion`),
  jamais envoyé en réception.
- **Jamais une corbeille** : aucun rôle `corbeille` donné à ce dossier, aucune purge, aucun vidage, aucun bouton
  « Supprimer ». Sur TOUT le parcours (aller, retour) : 0 `EXPUNGE`, 0 `STORE … \Deleted`, 0 `CLOSE` (compte lu sur le
  journal du faux serveur, tests `tests/suggestions/`).
