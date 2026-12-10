<!-- SPDX-License-Identifier: MIT -->
# Format d'une règle de tri — `format = 1` (non gelé)

Code de référence : `mail/regles.py` (`valider`, `evaluer`, `simuler`). Exemples : `regles-exemples.json` (7 règles,
toutes validées et simulées par `tests/contrats/test_regles.py`). Une règle écrite par l'utilisateur ou proposée par
l'IA passe par le MÊME validateur ; une règle invalide n'est ni enregistrée ni simulée.

## Forme

```json
{"format": 1, "nom": "…", "si": <condition>, "alors": [<action>, …], "arreter": true}
```

| Clé | Règle |
|---|---|
| `format` | entier `1` exactement |
| `nom` | texte de 1 à 80 caractères |
| `si` | une condition (ci-dessous) ; profondeur d'imbrication ≤ 4, 20 feuilles au plus |
| `alors` | liste de 1 à 8 actions |
| `arreter` | booléen, défaut `false` : si `true` et que la règle s'applique, les règles suivantes ne voient pas ce message |
| autres clés | **refusées** |

## Conditions

Combinaisons : `{"tout": [c, …]}` (toutes vraies), `{"un_de": [c, …]}` (au moins une), `{"non": c}`.
Feuille : `{"champ": <champ>, "op": <opérateur>, "valeur": <valeur>}` (`valeur` absente pour `vrai` / `faux`).

| Champ | Type | Opérateurs permis |
|---|---|---|
| `expediteur`, `destinataire`, `objet`, `corps`, `liste_id`, `nom_piece_jointe`, `boite`, `dossier`, `etiquette` | texte | `egal`, `contient`, `commence_par`, `finit_par`, `dans` |
| `expediteur_domaine` | texte (domaine en minuscules) | idem |
| `a_piece_jointe`, `lu`, `drapeau` | booléen | `vrai`, `faux` |
| `age_jours` | nombre | `plus_de`, `moins_de` |
| `taille_ko` | refusé (`champ_non_releve`) : la taille n'est pas relevée ; une règle d'avant qui le cite est rendue avec `sans_effet: "taille_non_relevee"` | — |

Comparaisons de texte **sans casse** (Unicode `casefold`), sur le texte tel que stocké (jamais interprété) ;
`destinataire`, `nom_piece_jointe`, `etiquette` : vrai si UN élément de la liste répond ; `dans` = liste de 1 à 50
textes ; valeur texte ≤ 200 caractères. **Aucune expression régulière** en V1. `corps` = texte réduit du message.

## Actions (réversibles seulement)

| Action | Paramètres | Inverse (annulation) |
|---|---|---|
| `etiqueter` / `retirer_etiquette` | `etiquette` (1 à 60 car.) | l'autre |
| `deplacer` | `dossier` (1 à 100 car.) ; **jamais la corbeille ni les indésirables** (ci-dessous) | retour au dossier d'origine (`etat_avant`) |
| `suggerer_suppression` | aucun ; range le message dans le dossier `Suggestions de suppression` de sa boîte (créé au premier usage) ; JAMAIS une suppression ni la corbeille | retour au dossier d'origine (`etat_avant`) |
| `archiver` | — | désarchiver |
| `marquer_lu` / `marquer_non_lu` | — | l'autre |
| `drapeau` / `retirer_drapeau` | — | l'autre |
| `preparer_brouillon` | `modele` (texte ≤ 5 000 car.) ; destinataire = l'adresse de l'expéditeur SEULEMENT si elle passe la validation d'une adresse saisie, sinon aucun destinataire | brouillon retiré s'il n'a pas été modifié |

**Corbeille et indésirables interdites à `deplacer`** : erreur `dossier_interdit` quand la
dernière partie du nom (coupée sur `/` et `.`, casse ignorée) est un nom usuel de corbeille ou d'indésirables
(`regles.NOMS_DOSSIERS_INTERDITS` : trash, corbeille, bin, deleted, deleted items, deleted messages, éléments supprimés,
spam, junk, junk e-mail, junk email, bulk mail, indésirables, courrier indésirable, pourriel…). Le NOM ne suffit pas :
le service refuse aussi (création, modification, essai, proposition de l'assistant) tout dossier dont le RÔLE connu
est `corbeille` ou `indesirables` dans une boîte (table `dossier`), et refuse l'action au moment de l'exécuter
(`action_refusee`, rien n'est déplacé) ; le connecteur IMAP la refuse encore d'après le rôle LU sur le serveur
(attributs `\\Trash`, `\\Junk`, nom usuel, ou `dossier_corbeille` du réglage). Une règle ancienne qui le ferait
n'agit donc jamais. La mise à la corbeille reste le clic de l'utilisateur (jeton d'action).

**Refusées** (erreur `action_interdite`) : `envoyer`, `repondre`, `transferer`, `supprimer`, `corbeille` ; toute autre
action inconnue = `action_inconnue`. L'envoi et la mise à la corbeille ne passent que par un clic de l'utilisateur
(`contrats/http-routes.md`), jamais par une règle ni par l'IA.

## Simulation

`simuler(regles, messages, maintenant)` → `{"operations": [...], "empreinte": sha256, "messages_touches": N}`.
Chaque opération : `{rang, message_id, regle, action, parametres, etat_avant, etat_apres}` ; une opération qui ne
change rien (message déjà lu, étiquette déjà posée) n'est pas listée. Fonction pure : aucune écriture.
L'empreinte = sha256 du JSON canonique (clés triées, séparateurs `,` `:`) de la liste des opérations : c'est elle que
le jeton d'application signe.

## Les 6 exemples (`regles-exemples.json`)

1. **Factures du fournisseur d'énergie** : domaine `energie.example` ET pièce jointe ⇒ étiquette « Factures », archiver, arrêt.
2. **Lettres d'information** : un `List-Id` présent OU « newsletter » dans l'objet ⇒ « Lettres », lu, dossier « Lettres », arrêt.
3. **Clients prioritaires** : domaine dans une liste ET non lu ⇒ « Clients », drapeau.
4. **Alertes d'emploi** : expéditeur finit par `@alertes.emploi.example` ET objet commence par « Nouvelles offres » ⇒ « Emploi ».
5. **Vieux messages lus** : boîte `perso`, lu, plus de 30 jours, SANS l'étiquette « Clients » ⇒ archiver.
6. **Demandes de devis** : « devis » dans l'objet, dossier `INBOX` ⇒ « Devis » + brouillon de réponse préparé (jamais envoyé), arrêt.
