<!-- SPDX-License-Identifier: MIT -->
# Luz Mail, version d'essai

Luz Mail est une messagerie qui tourne sur votre ordinateur : elle rassemble vos boîtes dans une seule liste et les
trie selon vos règles. Une démonstration à boîtes fictives permet de l'essayer sans rien brancher. Une seule vraie
boîte a été essayée, chez Gmail ; l'envoi n'a tourné que contre de faux serveurs.

Démonstration d'une minute sur des boîtes fictives : [en français](docs/luz-mail-demo-fr.mp4),
[in English](docs/luz-mail-demo-en.mp4).

## Ce qu'elle fait

- Lit vos boîtes en IMAP : Gmail, Proton Mail par son Bridge, onze autres fournisseurs préréglés (`ESSAYER.md`,
  § 4 bis) ou tout serveur IMAP.
- Trie selon vos règles (étiqueter, déplacer, archiver, marquer) : tri simulé, puis écrit dans votre boîte sur votre
  choix, annulable en deux clics au Journal ; il ne touche ni la corbeille ni les indésirables.
- « Proposer à la suppression » range un message dans le dossier « Suggestions de suppression », à vider depuis votre
  messagerie. Interface en anglais : « Deletion suggestions » ; un dossier déjà là garde son nom.
- « Mettre à la corbeille », après confirmation, déplace le message dans la corbeille de votre boîte, que votre
  fournisseur vide après un temps. Sans corbeille annoncée (`\Trash`) ou réglée à la main, rien n'est déplacé.
- Peut reporter vos étiquettes en libellés dans votre boîte, chez un fournisseur à libellés comme Gmail ; éteint par
  défaut.
- Prépare des brouillons ; l'envoi, éteint au départ, fait retaper l'adresse du destinataire après un aperçu.
- En option, un assistant d'IA lit les boîtes que vous lui confiez et propose un classement, une règle ou un
  brouillon, que vous acceptez ou refusez.

## Ce qu'elle ne fait pas

- Elle n'envoie et ne met à la corbeille aucun message sans votre clic ; ni l'assistant ni une règle ne le peuvent.
- Un envoi au résultat inconnu reste « à vérifier » : rien ne repart avant votre choix.
- Si Luz Mail ne sait pas si une action a réussi (réponse perdue), le message est « à rapprocher » : il reste bloqué
  jusqu'à une relève complète de sa boîte.
- Un message marqué lu ou suivi depuis une autre messagerie n'est pas mis à jour dans Luz Mail.
- Une règle ne déplace rien vers la corbeille ou les indésirables, annoncés par le serveur ou de nom usuel (Trash,
  Corbeille, Junk…). Une corbeille au nom inhabituel (« Poubelle ») se déclare dans « Dossier corbeille du serveur »,
  aux réglages avancés de la boîte, et aucune règle n'y déplace alors rien ; sinon elle n'est pas reconnue. Les
  indésirables n'ont pas ce réglage.
- Pas de pièce jointe sortante, pas de HTML à l'envoi, pas de copie cachée.
- Pas de connexion par compte Google ou Microsoft : Outlook.com, Hotmail et Live refusent le mot de passe depuis
  le 16 septembre 2024, leur serveur l'annonce, et exigent une application déclarée chez Microsoft avec un compte
  Azure abonné : cette version ne le fait pas (`ESSAYER.md`, § 4 ter ; `MICROSOFT-A-AJOUTER.md`). Les fournisseurs
  préréglés et les serveurs IMAP à mot de passe ne sont pas concernés.
- Aucun serveur en ligne : Luz Mail n'écoute que cet ordinateur (127.0.0.1) et tourne jusqu'à `Ctrl-C` dans le
  Terminal ; fermer la page ne l'arrête pas.
- Les copies des messages sont en clair dans le dossier de données ; seul le chiffrement du disque (FileVault sur
  Mac) les protège.

## Lancer

Installation pas à pas : [`INSTALLER.md`](INSTALLER.md). Python 3.9 ou plus, bibliothèque standard seulement, depuis
le dossier de Luz Mail :

Démonstration, boîtes fictives :

```
python3 -B -m mail.lancer --donnees ~/LuzMail-demo --demo
```

`--demo en` donne le même jeu en anglais.

Vos vraies boîtes :

```
python3 -B -m mail.lancer --donnees ~/LuzMail
```

Pour de vraies boîtes, Python doit connaître les autorités de certification ; la page le signale. Prise en main :
[`ESSAYER.md`](ESSAYER.md).

## Assistant d'IA (facultatif)

Écran « Assistant IA » : branchement local de votre application d'IA, ou clé d'API (expérimental). La
validation dans Luz Mail ne tient pas si votre client a aussi un terminal, vos fichiers ou le web, comme Claude Code
et Codex : utilisez un profil dédié, sans ces outils. Une clé pour un modèle local part sans chiffrement.
Détail : `ESSAYER.md`, § 5.

Tests : `python3 -B -m unittest discover -s tests -t .` Licence MIT
([`LICENSE`](LICENSE)).
