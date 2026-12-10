<!-- SPDX-License-Identifier: MIT -->
# Contrat de l'assistant intégré par clé d'API (voie B), EXPÉRIMENTAL

Marqueurs : *lu*, *mesuré*,
*déduit*, ⚪ non essayé. **Aucun essai contre un vrai service n'a eu lieu : la voie B est affichée « expérimentale ».**

## 1. Principe

L'utilisateur choisit un FOURNISSEUR, le nom du modèle et saisit SA clé ; il discute dans le panneau de droite (onglet
« Discussion »). L'assistant LIT et PROPOSE avec les outils de la prise (`mail/prise_ia.py`, `OutilsMail`), servis en
voie B sur la SÉLECTION seule (§ 6) ; l'utilisateur accepte ou refuse chaque proposition. Rien n'est appliqué, envoyé
ni supprimé par l'assistant.

## 2. Fichiers

| Fichier | Rôle | Réseau |
|---|---|---|
| `mail/client_ia.py` | SEUL fichier qui parle à un service d'IA : `http.client` (aucun proxy de l'environnement), TLS par `ssl.create_default_context()` ; HTTP clair vers `127.0.0.1` seulement ; refus AVANT connexion si (schéma, hôte, port) diffère du triplet PERMIS par le fournisseur ; réponse lue à 1 Mio ; délai = min(60 s, temps restant de la demande) ; erreurs à message FIXE par statut, plus `retry-after` (entier borné) pour 429, 503, 529 ; jamais le corps ni un en-tête | oui |
| `mail/assistant_api.py` | fournisseurs, adaptateurs, aperçus, tour, plafonds | non |

## 3. Fournisseurs

| id | Format | Destination | Clé | Avancé |
|---|---|---|---|---|
| `anthropic` | messages | FIXE `https://api.anthropic.com/v1/messages` (*lu* sur la documentation de l'éditeur) | exigée | non |
| `mistral` | chat | FIXE `https://api.mistral.ai/v1/chat/completions` (chemin *lu* ; hôte ⚪ non relu) | exigée | non |
| `compatible` « Autre service compatible » | messages ou chat (choisi) | adresse `https://…` SAISIE (jamais http) ; « votre clé part vers l'adresse que vous saisissez » | exigée | OUI |
| `local` « Modèle sur cet ordinateur » | messages ou chat (choisi) | `http://127.0.0.1:<port SAISI>` + `/v1/messages` ou `/v1/chat/completions` ; port 1024 à 65535 | facultative (Ollama l'ignore, *lu* [L1]) | OUI |
| `openai` | chat | non proposé : conditions de l'éditeur *lues* (prêt : `max_completion_tokens`) | — | — |

- Aucune adresse saisie pour `anthropic` et `mistral` : un champ `adresse` envoyé pour eux est refusé (422).
- l'identité de destination est le triplet (fournisseur, hôte, port). S'il change, TOUTES les clés `ia:*` sont
  oubliées et la nouvelle clé est exigée dans la même requête (422 `cle_requise`), sauf `local`.
- `VERSION_LU` passe à `2` (texte de ce qui part changé) : une configuration antérieure est à refaire.
- : `local` refuse le port d'écoute de Luz Mail lui-même. Ce port est fourni
  par `mail/services.py` (`Services.port_ecoute()`). il vient de la MÉMOIRE du serveur
  (`ServeurLocal.server_port`, posé par le lanceur dans `Services.port_serveur`), plus du fichier : deux instances sur un
  même dossier refusent chacune SON port. Le fichier `port` reste écrit (sans suivre de lien, `O_NOFOLLOW`) pour les
  lecteurs extérieurs ; il n'est plus lu ici. (Avant « relu dans le fichier `port` du dossier de données ».) Deux refus :
  à la configuration, `POST /api/assistant/api/configurer` ⇒ **422 `port_luz_mail`** (« ce port est celui de Luz Mail ») ;
  à l'usage (aperçu, suite, exécution de la discussion), si le port enregistré est devenu celui de Luz Mail (`--port 0`
  tire un port neuf à chaque lancement) ⇒ **409 `port_luz_mail`**, rien ne part. Port inconnu (`port_serveur` absent :
  service sans serveur, tests) ⇒ aucun refus pour ce motif : décision écrite ; `mail.lancer.assembler` pose
  `port_serveur` dès la création du serveur, avant de servir la moindre route. Un autre port local
  reste accepté.

## 4. Routes (cookie de session et `X-Luz-Requete: 1`)

| Méthode | Route | Corps | Rendu |
|---|---|---|---|
| GET | `/api/assistant/api` | — | `{fournisseurs:[{id, nom, format, formats, destination, avance, cle_requise, conditions}], config, plafonds, plafonds_bornes, usage, en_cours, experimental: true}` — jamais la clé |
| POST | `/api/assistant/api/configurer` | `{fournisseur, modele, j_ai_lu:"2", cle?, format? (avancé), adresse? (compatible), port? (local)}` | `{config}` |
| POST | `/api/assistant/api/retirer-cle` | `{}` | `{retiree}` |
| POST | `/api/assistant/api/plafonds` | `{jetons_demande?, jetons_discussion?, jetons_jour?, jetons_mois?, max_tokens?}` | entiers bornés, `max_tokens ≤ jetons_demande` |
| POST | `/api/assistant/discussion/apercu` | `{texte, selection}` | `{jeton, empreinte, contenu, messages, octets, jetons_estimes, octets_prochain_envoi, fournisseur, destination, modele, avertissement?}` |
| POST | `/api/assistant/discussion/demander` | `{jeton, empreinte}` | UN tour (§ 5) |
| POST | `/api/assistant/discussion/continuer` | `{empreinte}` = celle de `suite_apercu` | recalcule le prochain corps ; différent ⇒ 409 `apercu_perime` ; absent ⇒ 409 `apercu_requis` |
| POST | `/api/assistant/discussion/arreter`, `/effacer` | `{}` | inchangés |

## 5. Un tour, raison d'arrêt, plafonds

Chaque adaptateur rend une raison NORMALISÉE : `fin`, `outil`, `coupe`, `refus`, `vide`, `autre`.
- Messages : `end_turn`, `stop_sequence` → `fin` ; `tool_use` → `outil` ; `max_tokens`, `model_context_window_exceeded`
  → `coupe` ; `refusal` → `refus` ; `pause_turn`, absente, inconnue → `autre` (*lu* [A2]).
- Chat : `stop` → `fin` (avec `tool_calls` : `outil`, cas Ollama ⚪) ; `tool_calls` → `outil` ; `length`, `model_length`
  → `coupe` ; `content_filter` → `refus` ; `error`, `function_call`, absente, inconnue → `autre` (*lu* [O1], [M-a]).
- Les appels d'outils ne sont exécutés QUE si la raison est `outil`. `coupe`, `refus`, `autre` : état `arrete`, motif
  fixe, AUCUN appel exécuté, le tour n'entre pas dans l'historique. `vide` : état `fini`, motif « réponse vide », rien
  dans l'historique. `fin` sans appel : `fini`. Une réponse coupée n'est jamais « finie ».

**ce qui change (ancienne → nouvelle valeur)** : `max_tokens` 1024 fixe → **4096 par défaut, réglable de 1024 à
16000** depuis la page, car « Thinking tokens count toward `max_tokens`, so set it high enough to leave room for both
the thinking and the response text » (*lu* [A4]) et la pensée est adaptative par défaut sur les modèles actuels (*lu*
[A7]) ; il est borné par la dépense : **avant chaque appel**, dépensé + entrée estimée (octets du corps / 4) +
`max_tokens` doit tenir sous `jetons_demande` (inchangé, 20 000) ET sous le NOUVEAU `jetons_discussion` (60 000 par
défaut, 1 000 à 2 000 000), sinon arrêt avant l'appel ; `max_tokens ≤ jetons_demande` imposé au réglage. Inchangés :
8 tours, 16 appels d'outils, 120 s (désormais aussi passées en délai de connexion), 1 Mio par réponse, jour 100 000,
mois 1 000 000. Usage absent de la réponse : compté au pire (entrée estimée + `max_tokens`), signalé `usage_estime`.

## 6. Ce qui part

- 1ᵉʳ envoi : aperçu exact (inchangé) + `octets_prochain_envoi` = taille du corps complet (historique compris).
- **envois suivants** : un tour `suite` rend `suite_apercu = {empreinte, resultats:[{outil, octets, refus, contenu}],
  octets_ajoutes, octets_prochain_envoi, jetons_estimes}` ; la page l'AFFICHE et attend un clic « Envoyer la suite » (plus
  de relance automatique) ; `continuer` exige cette empreinte (sha256 du corps exact qui partira).
- voie B, outils servis sur la sélection seule : `lister_messages` construit à partir de la sélection (filtres
  `non_lus` et `texte` appliqués à elle seule) ; `lister_boites` sans aucun compte ; `lister_etiquettes` = étiquettes des
  messages sélectionnés ; `lister_propositions` = propositions déposées dans CETTE discussion ; `proposer_regle` rend la
  proposition SANS sa simulation (gardée pour l'utilisateur) ; identifiant hors sélection refusé ; `lire_regles`
  n'est pas offert (absent de `tools`, refusé s'il est appelé) : les règles ne portent pas sur les messages joints.
- Résultat refusé : `is_error: true` (Messages, M14) ; message `tool` avec `name` (Chat, C11 ; ⚪ accepté par OpenAI).

## 7. Formes renvoyées

- `anthropic-version: 2026-10-21` (*lu* [A6] ; ruptures listées sans effet sur notre corps, *déduit*).
- Le tour assistant est gardé TEL QUE REÇU (copie profonde) : blocs `thinking` / `redacted_thinking` et `tool_use`
  intacts (Messages) ; message complet, morceaux et `arguments` d'origine (Chat). Seule exception : un `id` d'appel
  absent (Chat) est fabriqué (`appel_<n>`) ET écrit dans la copie gardée.
- Chat : `content` en liste de morceaux → texte = morceaux `text` ; `arguments` objet accepté, chaîne JSON décodée.
- Clé vide (`local` sans clé) : aucun en-tête d'autorisation ; le masquage ne s'applique qu'à une clé non vide.
- (contenu de tiers en `tool_result` plutôt qu'en texte `user`) : NON fait, à décider (coûte un tour, change B3).

## 7 bis. Clé, journal, erreurs : inchangés (coffre `ia:<fournisseur>`, masquage, journal sans texte).

## 8. Reste ⚪

Aucun essai réel ; hôte `api.mistral.ai` non relu ; noms d'usage Anthropic ; refus d'un assistant vide ;
`name` du message `tool` chez OpenAI et Ollama ; `id` d'appel chez Ollama ; troncature d'Ollama (avertissement
au-delà de 4 000 jetons estimés en `local`) ; authentification de LM Studio ; valeurs de `effort` (non envoyé).
