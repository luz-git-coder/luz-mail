<!-- SPDX-License-Identifier: MIT -->
# Contrat du coffre des secrets (`socle/coffre.py`)

Marqueurs : *mesuré* (commande), *lu* (fichier), *déduit*, ⚪ non essayé.

## 1. Interface

| Appel | Effet | Erreurs (message FIXE, jamais de donnée) |
|---|---|---|
| `disponible()` | `'trousseau-macos'` ou `'session'` | — |
| `ranger(nom, secret)` | range (remplace s'il existe) | `NomRefuse`, `SecretRefuse`, `CoffreErreur` |
| `lire(nom)` | rend le secret | `SecretAbsent` (à redemander), `LectureRefusee` (refus, délai), `CoffreErreur` |
| `oublier(nom)` | efface ; `True` si présent | `CoffreErreur` |

- Noms : `boite:<id>` pour une boîte, `ia:<fournisseur>` pour une clé d'API. Liste fermée `[a-z0-9][a-z0-9:._-]{0,63}`,
  contrôlée par `fullmatch` (pas `match` + `$`, défaut du rapport) : aucun espace, guillemet, saut de ligne.
- Secret : texte non vide, 4096 caractères au plus, sans caractère nul.
- Service : `luz-mail` ; `luz-mail-essai-<4 à 14 chiffres>` réservé aux essais.
- Toutes les exceptions héritent de `CoffreErreur` ; celles qui naissent d'une erreur de l'outil sont relancées
  `from None` (la `TimeoutExpired` d'origine, qui porte la sortie, est jetée).

## 2. Moteurs

**`trousseau-macos`** (macOS, `/usr/bin/security` exécutable) — *lu* dans le code, *mesuré* par les tests avec un
FAUX outil (19 tests, 18 passés et 1 sauté, sous `/usr/bin/python3` 3.9.6 et `python3` 3.13.15) :
- `ranger` : `security -i`, la commande `add-generic-password -s <service> -a <nom> -l <service> -T "" -X <hex>` part
  sur l'ENTRÉE STANDARD ; la valeur stockée est le texte hexadécimal de l'UTF-8 du secret (relue par `-w` sans
  ambiguïté), elle-même passée en hexadécimal par `-X`. L'argv ne contient que `-i`.
- Élément existant : effacé puis recréé (pas de `-U`), pour repartir d'un accès `-T ""` connu.
- `existe` : `find-generic-password` SANS `-w` (attributs seulement ; *supposé* : pas de demande du système, ⚪).
- Après l'ajout, la présence est revérifiée : un `-i` qui rend 0 sans avoir rangé est une erreur (le code de
  sortie du mode `-i` est ⚪ sur le vrai outil).
- `lire` : `find-generic-password -s … -a … -w`, délai `DELAI_LECTURE` (60 s) laissé à l'humain ; au-delà, l'enfant
  est tué par `subprocess.run` (PID) et `LectureRefusee` est levée.
- Enfant lancé avec un environnement FERMÉ (`PATH=/usr/bin:/bin`, `LC_ALL=C`), `close_fds`, stderr jeté, stdout
  lu seulement pour `-w`.
- `garder_en_memoire=True` (défaut, C1) : une demande du système au premier usage du lancement, puis la mémoire du
  processus ; `False` : chaque `lire` repasse par le système (preuve de présence à chaque usage, SI le système la
  donne : § 4).

**`session`** (tout autre cas) : dictionnaire en mémoire du processus, rien sur le disque (*mesuré* : dossier de
travail vide après usage) ; `lire` au lancement lève `SecretAbsent`, c'est le signal pour la page de redemander.

**Windows, Linux : ⚪ non essayés, aucun code.** Pistes du rapport, non vérifiées : Windows = Gestionnaire
d'identifiants par `ctypes` (`CredWriteW`/`CredReadW`/`CredDeleteW`, persistance « machine locale ») ; Linux =
`secret-tool` (Secret Service) avec le secret sur stdin. Tant qu'ils ne sont pas écrits ET essayés sur la machine
cible, ces systèmes tournent en mode `session`.

## 3. Ce que le coffre ne protège pas (à dire à l'utilisateur)

Aucun moteur ne protège d'un code malveillant qui tourne sous le même compte (y compris un client d'IA doté d'un
shell) : il lit la mémoire du serveur ou obtient le clic. Une chaîne Python ne s'efface pas de la mémoire (*déduit*).
« Toujours autoriser » dans la demande du système rend l'élément lisible sans demande par l'outil `security`, donc
par tout processus du compte (*déduit*, rapport § 2). La demande nomme l'outil `security`, pas Luz Mail (⚪).

## 4. Preuve de présence humaine — ⚪ NON ESSAYÉE

Le comportement réel du trousseau n'a pas été essayé. Protocole d'essai, à jouer à la main :

1. 1ᵉʳ passage, UNE lecture : `cd …/luz-mail && LUZ_MAIL_ESSAI_TROUSSEAU=1 LUZ_MAIL_ESSAI_LECTURES=1 LUZ_MAIL_ESSAI_DELAI=30 /usr/bin/python3 -I -B -m unittest tests.coffre.test_coffre_macos_reel -v`
   (service neuf `luz-mail-essai-<horodatage>`, vérifié absent avant ; NE PAS cliquer). Le test appelle l'outil
   environ 7 fois (présence avant ; présence, ajout, présence dans `ranger` ; lecture ; effacement et présence en
   fin) : « 1 demande par lecture » n'est vrai QUE si les appels sans `-w` et la création n'en déclenchent pas (⚪).
   Si la création ou une présence dure près du délai, ou si plus d'une demande s'affiche : ARRÊT, pas de 2ᵉ passage.
   Sinon, 2ᵉ passage avec `LUZ_MAIL_ESSAI_LECTURES=2` ; plafond de 3 demandes au total à tenir par qui lance.
2. Noter, ligne par ligne, ce que le test imprime ET ce qui s'affiche à l'écran :

| Geste | Imprimé | À l'écran (mot de passe ? empreinte ? rien ?) | Dialogue encore affiché après le délai ? |
|---|---|---|---|
| création | | | |
| lecture 1 | | | |
| lecture 2 | | | |
| effacement / présent après | | | |

3. Lecture du résultat : demande à chaque lecture sans clic ⇒ la preuve existe tant qu'on clique « Autoriser » (pas
   « Toujours ») ; un 2ᵉ passage où l'on clique « Autoriser » à la lecture 1 dit si la lecture 2 redemande (⚪ à ce
   jour). Empreinte proposée ou non : ⚪. Si aucune demande ne s'affiche : la preuve de présence n'est PAS
   faisable avec les seuls outils du système par cette voie ; il faudrait un composant signé (ex. outil compilé
   utilisant l'authentification locale du système, avec son identité de code) — hors bibliothèque standard.

## 5. Branchement

**Posé** pour les boîtes : `mail/gestion_boites.py`,
coffre INJECTÉ dans `Services` (jamais le coffre global du module) ; défaut = `CoffreSession` ; `CoffreTrousseau` seulement
si le réglage `coffre` vaut `trousseau` ET que l'outil existe (pris au lancement suivant, ⚪ jamais essayé sur le vrai
outil). Routes : `contrats/http-routes.md` § « Boîtes IMAP ». `socle/secrets.py` a été retiré
(`socle/PROVENANCE.md`). Validation par action et IA (voie B) : non posées.

Plan d'origine :

- Lanceur (`mail/lancer.py`) : `coffre.ouvrir()` une fois au démarrage ; afficher `disponible()` dans l'état de la page.
- Boîtes : le mot de passe IMAP est rangé par `ranger('boite:<id>', …)` au moment de l'ajout de la boîte (formulaire
  local), lu par `lire('boite:<id>')` à la connexion ; `SecretAbsent` ⇒ la page le redemande (mode session, ou
  élément effacé) ; `oublier` à la suppression de la boîte. Remplace la variable d'environnement d'essai et le
  mot de passe unique.
- Validation humaine par action : un élément dédié, lu avec `garder_en_memoire=False` à chaque action ; le
  défaut `True` ne prouve la présence qu'une fois par lancement. Dépend du § 4.
- IA (voie B) : `ia:<fournisseur>`, même chemin ; jamais transmis à la prise MCP, au modèle ni au journal.
- `socle/secrets.py` (`Secrets(stockage)`, signature `(service, compte)`) : soit l'adapter au coffre (service fixé à
  `luz-mail`, compte = nom), soit le retirer au profit de `coffre`.
- Règle de test à ajouter dans `tests/regles/test_regles_du_code.py` : `subprocess` et `ctypes` permis dans `socle/coffre.py` seulement.
