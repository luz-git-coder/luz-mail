<!-- SPDX-License-Identifier: MIT -->
# Essayer Luz Mail

Le pas à pas pour prendre Luz Mail en main. Ce que Luz Mail fait et ne fait pas, et ce qui a été essayé, est dans
[`README.md`](README.md). Les réglages des fournisseurs et des éditeurs d'IA viennent de leur aide ; une seule vraie
boîte a été essayée (Gmail).

## 1. Lancer

Installation, lancement et arrêt : [`INSTALLER.md`](INSTALLER.md). `--donnees` est le dossier où Luz Mail range sa
base et son journal ; il est créé s'il n'existe pas. Gardez un dossier pour la démonstration et un autre pour vos
vraies boîtes.

Les autorités de certification permettent de vérifier qu'on parle au vrai serveur. Le Python de python.org n'en a
aucune tant qu'on n'a pas ouvert « Install Certificates.command » ; sur le Mac essayé, `/usr/bin/python3` (3.9) en
avait. Luz Mail ne coupe jamais cette vérification : sans autorités, toute connexion à un vrai serveur est refusée.
Le Terminal le dit au lancement (« Luz Mail : ATTENTION, … ») et la page l'affiche (`/api/etat`, champ
`certificats`). La démonstration ne se connecte à rien et n'en a pas besoin.

Avant de lancer une nouvelle version, copiez le dossier `--donnees`, Luz Mail arrêté (par exemple
`cp -R ~/LuzMail ~/LuzMail-copie`). Au lancement, une nouvelle version met la base à niveau ; elle en fait d'abord une
copie de sûreté à côté d'elle (`luz-mail.sqlite.avant-migration-<date>-<heure>`), que « Tout effacer » supprime aussi.
Les tests vérifient que les boîtes sont gardées.

## 2. Ouvrir

Copiez l'adresse affichée au lancement dans votre navigateur. Elle n'ouvre Luz Mail qu'une fois : rouverte dans le
même navigateur pendant ce lancement, elle y ramène ; ailleurs, elle affiche « Cette adresse a déjà servi ». Deux Luz
Mail lancés en même temps, sur deux ports, peuvent rester ouverts dans le même navigateur : chacun a sa session.

## 3. Essayer avec les boîtes de démonstration

Avec `--demo`, Luz Mail montre « Boîte perso (fictive) » et « Boîte pro (fictive) », et sept règles d'exemple,
inactives au départ (l'une propose à la suppression). Les deux boîtes ont une corbeille et des indésirables ; la pro
accepte les libellés, la perso les refuse. Rien ne part sur Internet. `--demo en` donne le même jeu en anglais.

1. Simuler : écran « Tris proposés », « Simuler le tri ». Luz Mail montre ce que vos règles feraient, message par
   message.
2. Appliquer : cochez ce que vous gardez, puis « Appliquer ce plan » (valable 10 minutes).
3. Annuler : « Annuler le dernier tri » (écran « Tris proposés »), « Annuler ce tri » (écran « Journal ») ou
   « Annuler » juste après une action ouvre une fenêtre qui liste ce qui sera défait. « Confirmer l'annulation »
   défait et affiche le résultat (« Tri annulé : N opérations défaites ») jusqu'à « Fermer ». « Garder le tri » ou
   `Échap` ne défait rien. Les propositions de l'assistant acceptées ou refusées restent dans son panneau, section
   « Décidées » ; un classement accepté mène à son tri dans le Journal.

## 4. Ajouter une vraie boîte

1. Écran « Boîtes », « Ajouter une boîte ». Saisissez votre adresse : pour un domaine connu (gmail.com, orange.fr,
   icloud.com…), le fournisseur est choisi et les serveurs se remplissent (« Fournisseur reconnu : … »). Sinon,
   choisissez-le dans la liste, ou « Autre (IMAP) » avec le serveur IMAP de votre fournisseur.
2. Saisissez le mot de passe, de préférence un mot de passe d'application : un mot de passe à part, créé dans les
   réglages de sécurité de votre compte, qui se retire sans toucher au vrai (selon le fournisseur, non essayé).
   Gmail l'exige, avec la validation en deux étapes et l'accès IMAP activé ; si le serveur refuse l'identification, la
   page le rappelle. Si votre navigateur propose d'enregistrer le mot de passe, refusez.
3. « Tester la connexion » essaie sans rien enregistrer ; elle se connecte vraiment au serveur saisi, vérifiez son
   nom. Puis « Ajouter la boîte ».
4. « Relever maintenant » lit ses derniers messages. L'écran « Boîtes » a aussi « Relever » par boîte et « Relever
   toutes les boîtes ». Par défaut, rien n'est relevé sans un de ces clics. Le panneau « Relève automatique », sur le
   même écran, relève toutes les boîtes toutes les 5, 15, 30 ou 60 minutes tant que la page est ouverte. Une relève
   ne marque rien comme lu et ne supprime ni ne déplace rien. Pendant la relève, la page
   dit son avancement et propose « Arrêter » : ce qui est reçu est gardé, relancez pour finir. Rien ne s'écrit dans
   votre boîte tant qu'elle tourne.

Luz Mail se connecte avec votre adresse (iCloud : la partie avant le @), affichée sous le formulaire (« Connexion
avec : … »). Un nom de connexion différent, le port, le chiffrement et le certificat se règlent dans « Réglages
avancés ».

Le mot de passe part une seule fois de la page vers Luz Mail. Par défaut (mode session), il reste en mémoire le temps
du lancement : ni la base, ni le journal, ni le navigateur ne le gardent, et la page ne le réaffiche jamais. Au
lancement suivant, un message le redemande et l'écran « Boîtes » montre « Mots de passe à saisir ».

- Proton Mail : passez par Proton Mail Bridge installé sur cet ordinateur ; le mot de passe et le certificat à
  exporter sont ceux du Bridge.
- Trier une vraie boîte : « Appliquer ce plan » écrit sur le serveur (lu ou non lu, étiquette, déplacement, archive ;
  jamais de suppression définitive). Une règle ou une proposition de l'assistant ne peut jamais déplacer un message
  vers une corbeille ou des indésirables reconnus (rôle annoncé par le serveur ou nom usuel) ; une corbeille au nom
  inhabituel se déclare dans « Réglages avancés ».
  Un dossier d'archive réglé sur une corbeille est refusé. Si la boîte a changé côté serveur depuis la dernière
  relève, Luz Mail ne modifie rien : relevez d'abord cette boîte.
  Commencez par les boîtes de démonstration, puis par une simulation. Une passe ouvre une connexion par boîte (un
  seul envoi du mot de passe), fermée à la fin même en cas d'erreur ; si elle tombe en route, les opérations restantes
  sont notées en conflit (motif `serveur`) et rien n'est noté fait à tort.
- Changer de serveur (IMAP ou SMTP) dans « Modifier » : retapez le mot de passe dans le même formulaire. Sinon, Luz
  Mail l'oublie et le redemande ; l'ancien mot de passe ne part jamais vers un nouveau serveur.
- Retirer une boîte oublie son mot de passe et la retire de ce que l'assistant peut lire. Les copies de ses messages
  restent sur cet ordinateur jusqu'à « Tout effacer » (écran « Réglages ») ; rien ne change sur le serveur.

Si la page dit « Ce lancement de Luz Mail est terminé ou injoignable », relancez Luz Mail ou passez sur l'onglet du
lancement en cours ; ce qui était enregistré est gardé.

## 4 bis. Choisir son fournisseur

La liste « Fournisseur » propose, par ordre alphabétique : Fastmail, Free, Gandi, Gmail, GMX, iCloud Mail,
Infomaniak, La Poste (laposte.net), Orange (orange.fr, wanadoo.fr), OVHcloud (MX Plan), Proton Mail par Proton Mail
Bridge, Yahoo Mail, Zoho Mail, et en dernier « Autre (IMAP) », choisi par défaut.

- Domaines reconnus tout seuls, tant que la liste est sur « Autre (IMAP) » et qu'aucun serveur n'a été saisi :
  gmail.com, googlemail.com, orange.fr, wanadoo.fr, free.fr, laposte.net, icloud.com, me.com, mac.com, yahoo.fr,
  yahoo.com, gmx.com et fastmail.com. Vous pouvez revenir à « Autre (IMAP) ».
- Serveurs, ports, chiffrement et serveur d'envoi viennent de la page d'aide de chaque fournisseur, lue le
  08/12/2026 ; ils restent modifiables dans « Réglages avancés ». Sous le mot de passe s'affichent la consigne du
  fournisseur et un lien vers son aide.
- Gmail : le mot de passe du compte est refusé ; il faut la validation en deux étapes et un mot de passe
  d'application. Adresse complète essayée avec un vrai compte.
- Yahoo, iCloud, Fastmail : mot de passe d'application. Infomaniak : mot de passe d'appareil.
- Orange : mot de passe dédié recommandé ; accès IMAP désactivé par défaut sur une boîte récente.
- GMX : accès IMAP à activer dans ses paramètres ; sa page d'aide ne dit pas la forme du nom de connexion, l'adresse
  complète est proposée (non essayé).

Non proposés (valeurs non lues sur une page officielle) : AOL, SFR, Bouygues Telecom, Zoho centre
européen (zoho.eu), OVHcloud E-mail Pro et Exchange. Pour eux : « Autre (IMAP) » et les réglages de leur aide.

Seul Gmail a été essayé avec un vrai compte. Une adresse outlook.*, hotmail.*, live.* ou msn.com affiche tout de suite
l'explication du § 4 ter, et rien n'est essayé ni ajouté.

## 4 ter. Outlook.com, Hotmail, Live : pas dans cette version

Depuis le 16 septembre 2024, ces comptes refusent la connexion par mot de passe ; leur serveur l'annonce. Ils exigent
la connexion par le compte Microsoft, donc une application déclarée chez Microsoft avec un compte Azure qui porte un
abonnement. Cette version n'a pas de connexion Microsoft.

Une telle boîte ajoutée par « Autre (IMAP) » ne reçoit pas votre mot de passe : elle passe en « Connexion par mot de
passe refusée par ce serveur », avec cette explication dans l'écran « Boîtes ». Pour ajouter Microsoft :
`MICROSOFT-A-AJOUTER.md`.

## 5. Brancher son assistant d'IA (facultatif)

Écran « Assistant IA » : choisissez les boîtes confiées, lisez ce qui part chez l'éditeur, acceptez, puis copiez la
commande affichée dans votre application d'IA : l'application de bureau de Claude ou de ChatGPT, Claude Code, Codex,
ou un modèle local comme LM Studio ou Jan. Pas ChatGPT ni Claude dans le navigateur.

- Partent chez l'éditeur : les en-têtes et le texte des messages que l'assistant lit, dans les boîtes confiées
  seulement. Jamais les pièces jointes, vos mots de passe, les autres boîtes ni le journal. Ils sont traités selon
  les conditions de l'éditeur.
- Coupez d'abord l'entraînement sur vos conversations (ChatGPT : « Improve the model for everyone » ; Le Chat : dans
  ses réglages ; Claude : « Model Improvement », état par défaut non vérifié). Avec un modèle local, rien ne sort de
  l'ordinateur.
- L'assistant propose ; vous appliquez dans Luz Mail. Il ne peut ni envoyer ni supprimer.
- Voie par clé d'API (expérimentale, même écran) : Luz Mail parle elle-même au service (Anthropic, Mistral, un service
  compatible en https, ou un modèle sur cet ordinateur). La clé est gardée au coffre des mots de passe. Avant chaque
  demande, Luz Mail montre votre texte et les messages joints ; ses consignes fixes et la description de ses outils
  sont comptées, pas affichées. Rien ne part sans votre clic.
- Utilisez un profil dédié à Luz Mail, sans terminal, sans accès à vos fichiers ni au web : avec ces outils, la
  validation dans Luz Mail ne tient plus.
- Un pouce haut ou bas dans l'application d'IA envoie toute la conversation à l'éditeur. Ne laissez jamais l'IA
  ouvrir un lien ou une image tirés d'un mail.
- Non pris en charge : claude.ai, ChatGPT et Le Chat dans le navigateur, et l'appli Gemini, qui n'acceptent qu'un
  serveur distant ; Luz Mail ne crée aucun tunnel. L'extension en un clic (.mcpb) pour l'application de bureau de
  Claude n'est pas encore livrée. Non vérifié : le forfait gratuit de Claude, les forfaits ChatGPT qui ont MCP.
- Plafonds de la voie par clé : si l'envoi estimé et la plus longue réponse permise dépassent un plafond, Luz Mail
  n'appelle pas l'éditeur. Luz Mail n'estime pas le coût, facturé sur votre clé.

## 6. Envoyer un message (éteint par défaut)

1. Écran « Boîtes », « Modifier » la boîte, « Réglages avancés » : remplissez « Serveur d'envoi (SMTP) » et son port
   (465 = TLS ; tout autre port exige STARTTLS, sinon Luz Mail refuse). « Tester l’envoi sans message » se
   connecte, s'identifie puis se déconnecte. Retapez le mot de passe de la boîte avant d'enregistrer : un nouveau
   serveur, même un premier serveur d'envoi, fait sinon oublier le mot de passe (« Mots de passe à saisir »).
2. Écran « Réglages », cochez « Autoriser l'envoi depuis Luz Mail ». Un envoi ne se rattrape pas. Décochez pour
   éteindre.
3. Dans un brouillon, « Envoyer… » montre l'aperçu exact (de, à, objet, texte, taille) ; retapez l'adresse du premier
   destinataire, puis confirmez. Si l'assistant ou une règle avait préparé le brouillon et que le destinataire a
   changé depuis, cochez d'abord « J'ai vu que le destinataire a changé », sinon rien ne part. Le destinataire proposé
   est l'adresse de l'expéditeur seulement si c'est une adresse valide ; sinon le champ reste vide. Les destinataires
   sont revérifiés au moment d'envoyer.
4. Si le serveur refuse une partie des destinataires, le message part vers les autres : Luz Mail le dit (« Message parti, mais pas vers toutes les adresses. »,
   suivi du nombre et des adresses refusées) et clôt le brouillon pour qu'un nouveau clic ne l'envoie pas deux fois.
   Écrivez un nouveau message aux adresses refusées.
5. Après l'envoi, une copie est rangée dans « Envoyés » quand le serveur a ce dossier ; un échec de cette copie est
   signalé, et le message est quand même parti.
6. Si la connexion tombe pendant l'envoi, ou si la réponse manque ou est illisible, le brouillon passe « à vérifier » : il ne repart pas d'un clic. Regardez vos
   messages envoyés, puis « Il est parti » ou « Il n'est pas parti ».

Luz Mail se présente au serveur d'envoi sous le nom `[127.0.0.1]`, jamais sous celui de votre ordinateur. Si un
serveur refusait ce nom, l'envoi échouerait. L'envoi, « Tester l'envoi » et la copie dans « Envoyés » n'ont tourné
que contre les faux serveurs des tests. Supposé, non vérifié : certains fournisseurs rangent déjà le message envoyé
dans « Envoyés » (copie en double possible) ; le port 1025 proposé pour Proton Mail Bridge est son réglage habituel, à
vérifier dans le Bridge.

## 6 bis. « Proposer à la suppression »

Sur un message (bouton de la lecture), sur une sélection ou par une règle, « Proposer à la suppression » range le
message dans le dossier « Suggestions de suppression » de sa boîte (« Deletion suggestions » s'il est créé depuis
l'interface en anglais ; un dossier existant garde son nom). Un aperçu s'affiche d'abord, même pour un seul
message ; rien n'est fait avant « Confirmer ». Le dossier est créé sur le serveur au premier usage et apparaît sous
la boîte avec son nombre de messages. S'il existait déjà (créé par vous ou par un autre logiciel), l'aperçu le dit et
« Confirmer » l'adopte, une fois par boîte ; sans cet accord, rien n'y est rangé. Une base où une version précédente
a déjà utilisé ce dossier demande aussi cet accord, une fois. Trente opérations au plus par passe sur une boîte IMAP ;
les suivantes attendent une autre passe.

- « Remettre en place », par message ou pour la sélection, ramène un message que Luz Mail a rangé là ; un message que
  vous y avez rangé vous-même ne bouge pas, et Luz Mail le dit. Si Gmail a posé entre-temps un autre libellé sur le
  message, Luz Mail peut le ranger sous ce libellé alors qu'il est encore dans « Suggestions de suppression » sur le
  serveur ; son annulation est alors un conflit, laissé tel quel. Le Journal annule aussi ce tri.
- Ce n'est pas une corbeille : Luz Mail ne vide jamais ce dossier et n'a aucun bouton « Supprimer ». Pour supprimer
  ces messages, videz ce dossier dans votre messagerie habituelle.
- Lancée depuis la lecture d'un message, la confirmation (« Confirmer » / « Renoncer ») s'affiche sous les boutons de
  la lecture ; `Échap` renonce. Lancée depuis une sélection, elle s'affiche au-dessus de la liste.

## 6 bis-2. Étiquettes reportées dans votre boîte (éteint par défaut)

Écran « Boîtes », panneau « Libellés dans votre messagerie » : un interrupteur par boîte, « Reporter mes étiquettes
dans ma boîte ». Seulement chez un fournisseur à libellés (Gmail, par exemple) ; ailleurs, le réglage est refusé et la
page dit pourquoi. Essayé sur une vraie boîte Gmail le 09/12/2026, noms accentués compris : 144 libellés posés, aucun refus ; jamais chez un autre fournisseur. Essayez d'abord sur un message sans importance et regardez le
libellé dans votre messagerie habituelle.

- Allumé, une étiquette que vous posez (aperçu, puis clic) devient aussi un libellé dans votre boîte ; le message ne
  change pas de dossier.
- Annuler le tri retire seulement les libellés posés par Luz Mail, même si vous avez éteint le réglage entre-temps :
  Luz Mail retient, tri par tri, ce qu'elle a reporté. Un libellé que le message portait déjà (lu avant la pose)
  reste ; si cette lecture échoue, rien n'est posé.
- Une étiquette posée par une règle que vous avez écrite est reportée, nom neuf compris (l'aperçu du tri le dit :
  « + libellé X dans votre messagerie »). Une règle proposée par l'assistant, même activée par vous, et une proposition
  de l'assistant n'en reportent aucune. Les noms système, corbeille et indésirables sont refusés, comme un nom avec espace ou
  guillemet. Un nom avec accent part encodé comme le veut la norme IMAP (essayé sur Gmail). Après
  chaque pose, Luz Mail relit le message : un libellé absent est dit « refusé par votre messagerie ». Un refus du
  serveur est noté au Journal avec sa réponse.
- Gmail montre chaque libellé comme un dossier. Un dossier né d'un libellé posé par Luz Mail n'apparaît pas dans la
  colonne tant qu'il ne contient que les messages que Luz Mail a libellés ; ses messages ne bougent pas. Un dossier
  du même nom que vous aviez avant reste affiché, et un dossier caché réapparaît dès qu'un autre message y est rangé.
- « Reporter maintenant les étiquettes déjà posées », y compris celles de vos règles : un aperçu dit « N messages
  recevront un libellé », sous le bouton, puis « Confirmer ». Sans réponse au bout de dix minutes, elle se ferme :
  recommencez. Pendant une relève, rien ne se prépare : attendez sa fin ou arrêtez-la. Trente opérations au plus par passe ; s'il en reste, recliquez, les
  étiquettes déjà reportées ne reviennent pas. Les étiquettes écartées sont comptées. Le report est noté au Journal
  et s'annule comme un tri : l'annulation retire les libellés, vos étiquettes restent dans Luz Mail.

## 6 ter. « Mettre à la corbeille » (sur votre clic seulement)

- Dans la lecture d'un message ou sur une sélection (30 messages au plus) : un aperçu dit « N messages iront dans la
  corbeille de votre boîte » et que votre fournisseur les efface après un temps ; rien n'est fait avant « Confirmer ».
  Luz Mail déplace le message, elle ne le supprime pas.
- La corbeille utilisée est celle que votre serveur annonce, ou le nom réglé dans « Dossier corbeille du serveur » ;
  aucune règle ne peut y déplacer un message.
  Sinon, l'aperçu le dit et rien n'est déplacé ; un dossier reconnu par son seul nom (« Trash » sans `\Trash`) ne
  compte pas. L'aperçu nomme le dossier cible. Un dossier réglé à la main est accepté même sans `\Trash`.
- « Remettre en place » (dans la lecture) ramène le message là où il était, tant qu'il est dans la corbeille ; si
  votre serveur n'a pas UIDPLUS, faites d'abord une relève.
- Ni une règle, ni l'assistant, ni le texte d'un message ne peuvent mettre un message à la corbeille.
- Si Luz Mail ne sait pas ce que le serveur a fait (déplacement, tri ou annulation : réponse perdue, base en échec,
  arrêt), le message est « à rapprocher » :
  relevez la boîte pour le débloquer.
- La boîte unifiée et ses compteurs ne comptent ni la corbeille ni les indésirables ; ouvrez ces dossiers pour les
  voir.
- Gmail : depuis « Tous les messages », le message est copié dans le libellé et rien n'est retiré ; l'effet exact
  chez Gmail n'a pas été vérifié sur une vraie boîte.

## 7. Le trousseau du Mac

Réglages, « Coffre des mots de passe » : l'option « Trousseau de cet ordinateur » a été essayée une seule fois sur un
vrai Mac (07/12 : la demande du système est apparue), pas par les tests automatiques. Quand le Mac demande l'accès, ne
choisissez jamais « Toujours autoriser » : l'autorisation porterait sur l'outil du Mac qui lit le trousseau, et tout
programme de votre session pourrait alors lire le mot de passe sans vous le demander.

Pas encore faits : la validation par empreinte (Touch ID) avant une action, et Windows ou Linux (jamais essayés).

En mode session, les mots de passe restent en mémoire jusqu'à l'arrêt de Luz Mail. Le choix du coffre vaut au
prochain lancement. Aucun coffre ne protège d'un programme malveillant qui tourne sous votre compte.

« Tout effacer » (Réglages) supprime aussi les copies de sûreté `luz-mail.sqlite.avant-migration-…`, faites avant une
mise à niveau, à côté de la base. Les autres fichiers du dossier de données et vos propres copies ne sont pas touchés.

## 8. Limites de sécurité

- Un mot de passe avec des accents ou des caractères non anglais est refusé (limite de la bibliothèque IMAP de
  Python ; le message le dit).
- Toute personne qui utilise votre session sur cet ordinateur pendant que Luz Mail tourne peut ouvrir la page déjà
  ouverte.
- Sur une vraie boîte (Gmail, 08/12) : un tri de 24 messages en une connexion et son annulation, « Mettre à la
  corbeille » puis « Remettre en place ». Ailleurs, seulement contre le faux serveur.

## 9. Gmail : un message dans plusieurs dossiers

Chez Gmail, un même message apparaît dans plusieurs dossiers IMAP (réception, « Tous les messages », « Important »,
vos libellés). Luz Mail garde une ligne par message et la range ainsi :
- présent dans la boîte de réception (`INBOX`) : rangé en réception, même s'il porte d'autres libellés ;
- présent seulement dans « Tous les messages » : dit archivé ;
- « Important » et « Suivis » ne prennent jamais un message à un autre dossier ; entre deux de vos libellés, le
  dernier relevé l'emporte (l'ordre dans lequel le serveur les liste décide) ;
- `[Gmail]`, qui ne s'ouvre pas, n'est ni relevé, ni compté, ni une erreur ; un dossier qui échoue est nommé dans le
  message de relève avec son motif.

Archiver déplace hors de la réception vers « Tous les messages » ; désarchiver copie vers la réception, sans rien
retirer de « Tous les messages ». Ce que Gmail en fait (libellé posé ou retiré) n'a été essayé qu'avec un faux serveur.
Aide de Google : « Les messages que vous supprimez dans un dossier IMAP sont disponibles sous le libellé "Tous les
messages" ».

Une base relevée avec une version précédente est corrigée à la relève suivante : la réception, vos libellés et « Tous
les messages » sont relus une fois (plus long la première fois), sans doublon. Un message laissé sous « Important » ou
« Suivis » est rangé en réception, ou dit archivé s'il n'est que dans « Tous les messages ». Essayé avec un faux
serveur seulement.

Limites : un message retiré de la réception depuis Gmail lui-même reste en réception dans Luz Mail ; un message sans
identifiant (Message-ID) présent dans deux dossiers apparaît deux fois. Deux messages différents au même Message-ID
restent deux lignes.
