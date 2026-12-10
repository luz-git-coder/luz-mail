<!-- SPDX-License-Identifier: MIT -->
# Installer Luz Mail

Luz Mail n'a besoin que de Python 3.9 ou plus récent. Ce pas à pas a été suivi sur Mac. Windows et Linux n'ont
jamais été essayés.

## 1. Vérifier Python

Ouvrez l'application Terminal et tapez :

```
python3 --version
```

Vous devez voir `Python 3.9.6` ou un numéro plus élevé. Si le Mac propose d'installer les « outils de développement
en ligne de commande », acceptez : Python en fait partie. Si Python manque ou a moins de 3.9 : ouvrez l'installateur
macOS de https://www.python.org/downloads/ et suivez ses étapes, puis double-cliquez sur « Install
Certificates.command » dans le dossier « Python 3.x » des Applications (sans lui, ce Python ne se connecte à aucune
vraie boîte). Puis rouvrez Terminal.

## 2. Obtenir Luz Mail

Sur la page du dépôt, https://github.com/luz-git-coder/luz-mail, « Code » puis « Download ZIP ». Double-cliquez sur l'archive pour la décompresser. Dans le
Terminal, tapez `cd` suivi d'une espace, glissez le dossier décompressé dans la fenêtre, puis appuyez sur Entrée. Ce
dossier contient `README.md` et un dossier `mail`.

Avec git : `git clone https://github.com/luz-git-coder/luz-mail.git`, puis `cd luz-mail`.

## 3. Lancer la démonstration

Tapez dans le Terminal, puis Entrée :

```
python3 -B -m mail.lancer --donnees ~/LuzMail-demo --demo
```

Le Terminal affiche une ligne `Luz Mail : http://127.0.0.1:…/ouvrir?n=…` et reste occupé : Luz Mail tourne
tant que cette fenêtre reste ouverte. La démonstration montre deux boîtes fictives et ne se connecte à rien.
Avec `--demo en`, ses boîtes, ses messages et ses règles sont en anglais.

## 4. Ouvrir la page

Copiez l'adresse affichée dans votre navigateur. Elle n'ouvre Luz Mail qu'une fois : rouverte
dans le même navigateur pendant ce lancement, elle y ramène ; ailleurs, elle affiche « Cette adresse a déjà servi ».

## 5. Brancher une vraie boîte

Arrêtez la démonstration (étape 6), puis lancez :

```
python3 -B -m mail.lancer --donnees ~/LuzMail
```

Ouvrez la nouvelle adresse comme à l'étape 4. Écran « Boîtes », panneau « Ajouter une boîte » : votre adresse et
votre mot de passe, puis « Tester la connexion », « Ajouter la boîte » et « Relever maintenant ».

- Gmail exige un mot de passe d'application, qui demande la validation en deux étapes
  (https://support.google.com/accounts/answer/185833?hl=fr).
- Douze autres fournisseurs sont préréglés (`ESSAYER.md`, § 4 bis) ; leur consigne s'affiche sous le mot de passe.
- Outlook, Hotmail et Live ne sont pas pris en charge.

## 6. Arrêter et relancer

Dans la fenêtre du Terminal, appuyez sur `Ctrl-C`. Fermer la page n'arrête pas Luz Mail. Pour relancer, retapez la
même commande : une nouvelle adresse s'affiche, et vos boîtes et règles sont gardées. Par défaut, le mot de passe est
redemandé à chaque lancement ; pour le trousseau du Mac, lisez d'abord `ESSAYER.md`, § 7.

## 7. Où sont vos données

Dans les dossiers `LuzMail` et `LuzMail-demo` de votre dossier personnel. Pour tout effacer : écran « Réglages »,
« Tout effacer » ; vos messages restent sur le serveur de votre boîte. Les copies des messages y sont en clair : seul
le chiffrement du disque (FileVault) les protège.

## 8. Si ça ne marche pas

| Message | Solution |
|---|---|
| `No module named 'mail'` | Vous n'êtes pas dans le dossier de Luz Mail : refaites le `cd` de l'étape 2. |
| `Luz Mail : ATTENTION, Ce Python (…) n'a AUCUNE autorité de certification` | Ouvrez « Install Certificates.command », ou lancez `/usr/bin/python3 -B -m mail.lancer --donnees ~/LuzMail`. |
| « Cette adresse a déjà servi » | Arrêtez Luz Mail (`Ctrl-C`) et relancez pour avoir une nouvelle adresse. |
| « Ce lancement de Luz Mail est terminé ou injoignable » | Luz Mail a été arrêté : relancez-le, ou revenez à l'onglet du lancement en cours. |
| Le serveur refuse l'identification | Mot de passe d'application, et accès IMAP activé dans la boîte. |

La suite : [`ESSAYER.md`](ESSAYER.md).
